"""One PDF to its JSON with every step of the pipeline:

  1 signature   the same file with the same rules: the cached output; a known layout: its profile's rules
  2 conversion  Docling once per file, OCR only on the pages that need it (docling.ocr: auto), flagged pages
  3 rules       the general rules (common.yaml + carrier file)
  4 versions    the rules of similar documents (memory), then the model (local, or in the cloud) when none of
                them is accepted
  5 choice      every version runs on the document; the best one the document confirms is kept (dynamic.py)
  6 state       safe / uncertain / failed with the doubtful pages (quality.quality_state)
  7 output      the standard JSON, with a report of what was done
  8 memory      the profile of the document (fingerprint, rules chosen, state) for the next ones
"""
from __future__ import annotations

import copy
import time
from pathlib import Path

from .config import load_config, merge
from .dynamic import GROUPS, choose_version, evaluate, model_versions
from .parsers import convert_pdf, ocr_sidecars, page_images, page_texts, save_conversion
from .pipeline import run
from .profiles import Memory, file_hash, fingerprint, rules_hash
from .quality import quality


def process(pdf: str | Path, carrier: str | None = None, memory_dir: str | Path | None = None,
            use_model: bool = True, model: str = "gpt-oss:20b", provider: str = "ollama",
            url: str = "http://localhost:11434", think: str | None = None, samples: int = 2,
            share_pages: bool | None = None, ocr_engine: str | None = None, refresh: bool = False,
            doc_id: str | None = None, insurer: str | None = None, downstream=None, log=print) -> dict:
    """Returns the output document (dict) with report["process"]: what each step did.
    insurer: who issued the PDF (default: the carrier), kept in the profile so that the versions that win on several
    products of one insurer can be proposed as its carrier file (code/tools/promote.py).
    downstream: a function from a parser output to the next step's gold-free signals; a version that makes them
    worse is rejected (dynamic.choose_version)."""
    pdf = Path(pdf)
    t0 = time.time()
    mem = Memory(memory_dir)
    cfg = load_config(carrier)
    doc_id = doc_id or pdf.stem
    steps = {}

    # 1 signature
    sha, rh = file_hash(pdf), rules_hash(carrier)
    if not refresh and (out := mem.cached(sha, rh)):
        out["report"]["process"] = {**out["report"].get("process", {}), "cache": True}
        log(f"[1] same file and rules as before: cached output ({sha[:12]})")
        return out
    fp = fingerprint(pdf)
    similar = mem.similar(fp, exclude=doc_id)
    steps["signature"] = {"sha256": sha, "similar": [{"doc_id": p["doc_id"], "similarity": s} for s, p in similar]}
    log(f"[1] new file; similar documents in memory: {steps['signature']['similar'] or 'none'}")

    # 2 conversion
    dcfg = dict(cfg.get("docling", {}))
    if ocr_engine:
        dcfg["ocr_engine"] = ocr_engine
    conv = mem.conversion(sha)
    if refresh or ocr_engine or not conv.exists():
        t = time.time()
        base, parts = convert_pdf(pdf, dcfg.get("ocr", "auto"), dcfg.get("ocr_engine", "rapidocr"),
                                  cfg.get("pymupdf", {}).get("min_text_share") or 0.9)
        save_conversion(base, parts, conv)
        where = {True: "every page", False: "no page"}.get(dcfg.get("ocr", "auto"), [r for r, _ in parts] or "no page")
        log(f"[2] Docling conversion in {time.time() - t:.0f}s, OCR on {where}")
    else:
        log(f"[2] Docling conversion of this file reused ({len(ocr_sidecars(conv))} OCR parts)")
    overrides0 = {"docling": {"ocr_engine": ocr_engine}} if ocr_engine else None

    # 3 general rules
    qc = cfg.get("quality", {})
    raw, images = page_texts(pdf), page_images(pdf)
    base_eval = evaluate(conv, pdf, carrier, overrides0, qc, raw, images)
    log("[3] general rules: " + ", ".join(f"{g} {base_eval[g]['score']}" for g in GROUPS))

    # 4-5 versions and choice: first the memory (this document's best version so far, the version to beat, then the
    # profiles of similar documents), then the model if nothing from the memory is accepted
    with_base = lambda o: _merge_overrides(overrides0, o)   # noqa: E731
    own = mem.profiles.get(doc_id) or {}
    versions = ([{"overrides": with_base(own["overrides"]), "reason": "this document's best version so far",
                  "profile": doc_id}] if own.get("overrides") else [])
    versions += [{"overrides": with_base(p["overrides"]), "reason": f"profile of {p['doc_id']} (similarity {s})",
                  "profile": p["doc_id"]} for s, p in similar]
    res = choose_version(conv, pdf, carrier, versions, qc, base=base_eval, downstream=downstream) if versions else None
    reused = [(v["profile"], res["chosen"] == i + 1) for i, v in enumerate(versions)] if res else []
    source = "memory" if res and res["chosen"] else "general"
    answers = []
    if not (res and res["chosen"]) and use_model:
        hint = mem.hint()
        cloud = provider != "ollama"
        share = (not cloud) if share_pages is None else share_pages
        t = time.time()
        try:
            mv, answers = model_versions(conv, base_eval["doc"], carrier, samples=samples, pdf=pdf, memory_hint=hint,
                                         share_pages=share, model=model, url=url, provider=provider,
                                         think=think if think is not None else ("medium" if not cloud else None))
        except Exception as e:                 # no server, no key: the general rules (or the memory) stay
            log(f"[4] model not available ({type(e).__name__}: {e}); rules without the model")
            mv = []
        if mv:
            log(f"[4] {model} ({provider}) proposed {len(mv)} versions in {time.time() - t:.0f}s")
            res = choose_version(conv, pdf, carrier, versions + [{**v, "overrides": with_base(v["overrides"])}
                                                                 for v in mv], qc, base=base_eval, downstream=downstream)
            reused = [(v["profile"], res["chosen"] == i + 1) for i, v in enumerate(versions)]
            source = ("memory" if res["chosen"] <= len(versions) else "model") if res["chosen"] else "general"
    if res and res["chosen"] and source == "memory" and versions[res["chosen"] - 1]["profile"] == doc_id:
        source = "own"                         # the stored version is still the best one
    chosen = res["tried"][res["chosen"]] if res else None
    overrides = chosen["overrides"] if chosen else (overrides0 or {})
    rejected = sum(1 for t in res["tried"][1:] if t["rejected"]) if res else 0
    log(f"[5] rules: {source}" + (f" ({chosen['reason']})" if chosen and res["chosen"] else "")
        + (f"; {len(res['tried']) - 1} versions tried, {rejected} rejected" if res else ""))

    # 6-7 final output and state
    doc = run(conv, "docling", carrier, pdf=pdf, cfg_overrides=overrides or None).to_dict()
    q = quality(doc, raw, {**qc, "state": cfg.get("quality_state")}, images)
    state = q["state"]
    flagged = {p: x for p, x in doc["report"].get("ocr_pages", {}).items() if x.get("flagged")}
    log(f"[6] state: {state['state']}" + (f" ({'; '.join(state['reasons'])})" if state["reasons"] else "")
        + (f", doubtful pages {state['doubtful_pages']}" if state["doubtful_pages"] else ""))
    if flagged:
        log(f"    OCR pages to check: {sorted(flagged)}; other engines: {next(iter(flagged.values())).get('alternatives')}"
            " (--ocr-engine)")
    steps.update({
        "rules": {"source": source, "overrides": _without(overrides, overrides0),
                  "versions_tried": len(res["tried"]) - 1 if res else 0, "rejected": rejected,
                  "tried": [{"reason": t["reason"][:200], "rejected": t["rejected"], "gain": t["gain"],
                             "overrides": t["overrides"], **({"downstream": t["downstream"]} if "downstream" in t else {})}
                            for t in res["tried"][1:]] if res else [],
                  "downstream_base": res["tried"][0].get("downstream") if res else None,
                  "model": model if answers else None, "provider": provider if answers else None,
                  "model_usage": _usage(answers)},
        "state": state, "quality": q["metrics"], "seconds": round(time.time() - t0, 1), "cache": False})
    doc["report"]["process"] = steps

    # 8 memory
    mem.remember(doc_id, sha, fp, _without(overrides, overrides0), source, state["state"], reused,
                 insurer=insurer or carrier, gain=chosen["gain"] if chosen and res["chosen"] else None)
    mem.store_output(sha, rh, doc)
    log(f"[8] profile stored in {mem.dir / 'profiles'}")
    return doc


def _usage(answers: list[dict]) -> dict:
    """What the model calls of this document took: calls, tokens, seconds (run_cost.py prices them)."""
    tot = lambda k: sum(a.get(k) or 0 for a in answers)   # noqa: E731
    return {"calls": len(answers), "input_tokens": tot("input_tokens"), "cached_tokens": tot("cached_tokens"),
            "output_tokens": tot("output_tokens"), "seconds": round(tot("seconds"), 1)}


def _merge_overrides(a: dict | None, b: dict) -> dict:
    return merge(copy.deepcopy(a), copy.deepcopy(b)) if a else b


def _without(overrides: dict, extra: dict | None) -> dict:
    """The overrides without the ones the user gave on the command line (the OCR engine)."""
    if not extra:
        return overrides
    out = {k: v for k, v in overrides.items() if k != "docling"}
    d = {k: v for k, v in overrides.get("docling", {}).items() if k not in extra["docling"]}
    return {**out, **({"docling": d} if d else {})}
