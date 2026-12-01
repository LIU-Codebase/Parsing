"""Rules chosen per document (pipeline steps 4-5): a local model proposes versions of the rules, the code tries
them on the document and keeps the one the document confirms best.

The model (gpt-oss through an Ollama server) gets the general rules (common.yaml with its comments, plus the
carrier file if any) and what the document shows: an outline of its headings, the margin lines left in the text,
the lines that look like numbered titles but are not recognised, and the text of a few pages (index, glossary,
conditions) picked by simple signs. It may change ANY setting it finds missing or
wrong for this document, as a carrier-file fragment: scalars replace, lists are appended, a key ending with "!"
replaces a list. It answers `samples` times; every version is checked like a carrier file (check_overrides).

Each version runs on the document and is scored without gold, aspect by aspect:
  margins      - margin lines that repeat with digits masked (headers/footers the rules missed)
  headings     titles of each kind (section, article, clause) whose numbers follow each other, minus 2 x those
               that do not (a pattern that catches list items or amounts breaks the sequences)
  definitions  definitions whose terms are in alphabetical order (a real glossary), minus those that are not,
               minus 2 x suspect definitions
  text         text kept and verbatim must not drop
A version is accepted only if no aspect gets worse and one gets better; among those, the largest gain (each
aspect's gain relative to its size) wins. The rules as they are win when no version is accepted.
"""
from __future__ import annotations

import json
import re
import urllib.request
from collections import defaultdict
from pathlib import Path

from .parsers import page_images, page_texts
from .pipeline import run
from .quality import _next_clause, quality
from .rules import RuleNormalizer

MIN_RUN = 5            # terms in alphabetical order to call a run a glossary
TOLERANCE = 0.002      # largest loss of text kept / verbatim a version may cause
MARKERS = {"section", "article", "clause"}
GROUPS = ("margins", "headings", "definitions")


# --------------------------------------------------------------------------- #
# Scores without gold
# --------------------------------------------------------------------------- #
def glossary_score(doc: dict, q: dict) -> dict:
    by_glossary: dict = {}
    for b in doc["blocks"]:
        if b["type"] == "definition":
            by_glossary.setdefault(b.get("glossary"), []).append(b.get("term") or "")
    in_run = sum(len(RuleNormalizer._alphabetical(terms, MIN_RUN)) for terms in by_glossary.values())
    n = sum(len(t) for t in by_glossary.values())
    suspect = q["details"]["definitions_suspect_share"]["n_suspect"]
    return {"definitions": n, "in_run": in_run, "out_of_run": n - in_run, "suspect": suspect,
            "score": in_run - (n - in_run) - 2 * suspect}


_ROMAN = {"I": 1, "V": 5, "X": 10, "L": 50, "C": 100}


def _number(s: str) -> tuple | None:
    """"2.4.1" -> (2, 4, 1); "IV" -> (4,); "B" -> (2,); anything else None."""
    s = (s or "").strip().rstrip(".")
    if re.fullmatch(r"\d+(?:\.\d+)*", s):
        return tuple(int(x) for x in s.split("."))
    if re.fullmatch(r"[IVXLC]+", s):
        vals = [_ROMAN[c] for c in s]
        return (sum(-v if i + 1 < len(vals) and v < vals[i + 1] else v for i, v in enumerate(vals)),)
    if re.fullmatch(r"[A-Z]", s):
        return (ord(s) - 64,)
    return None


def headings_score(doc: dict, q: dict) -> dict:
    seqs = defaultdict(list)
    for b in doc["blocks"]:
        h = b.get("heading_hint") or {}
        if b["type"] == "heading" and h.get("marker") in MARKERS and (n := _number(h.get("number"))):
            seqs[h["marker"]].append(n)
    good = bad = 0
    for s in seqs.values():
        for a, c in zip(s, s[1:]):
            if _next_clause(a, c):
                good += 1
            else:
                bad += 1
    gaps = q["details"]["clause_sequence_ok"].get("n_document_gaps", 0)    # jumps the PDF makes too
    bad = max(0, bad - gaps)
    return {"titles": sum(len(s) for s in seqs.values()), "in_sequence": good, "out_of_sequence": bad,
            "score": good - 2 * bad}


def margins_score(doc: dict, q: dict) -> dict:
    left = q["details"]["margin_residue_share"]["n_repeated"]
    return {"margin_lines_left": left, "score": -left}


SCORES = {"margins": margins_score, "headings": headings_score, "definitions": glossary_score}


def evaluate(src: Path, pdf: Path, carrier: str | None, overrides: dict | None, qc: dict, raw, images) -> dict:
    doc = run(src, "docling", carrier, pdf=pdf, cfg_overrides=overrides or None).to_dict()
    q = quality(doc, raw, qc, images)
    return {"doc": doc, "q": q, "text_kept": q["metrics"]["text_kept"], "verbatim_rate": q["metrics"]["verbatim_rate"],
            **{g: SCORES[g](doc, q) for g in GROUPS}}


def _loses_text(r: dict, base: dict) -> str | None:
    lost = [k for k in ("text_kept", "verbatim_rate")
            if base[k] is not None and r[k] is not None and r[k] < base[k] - TOLERANCE]
    return f"loses text: {', '.join(lost)}" if lost else None


def choose_version(src: Path, pdf: Path, carrier: str | None, versions: list[dict], qc: dict,
                   base: dict | None = None) -> dict:
    """Run every version on the document and keep the best accepted one (see the module's docstring)."""
    raw, images = page_texts(pdf), page_images(pdf)
    base = base or evaluate(src, pdf, carrier, None, qc, raw, images)
    tried = [{"overrides": {}, "reason": "the rules as they are", "rejected": None, "gain": 0.0,
              "text_kept": base["text_kept"], "verbatim_rate": base["verbatim_rate"],
              **{g: base[g] for g in GROUPS}}]
    for v in versions:
        try:
            r = evaluate(src, pdf, carrier, v["overrides"], qc, raw, images)
        except Exception as e:                       # a setting the rules cannot work with: the version is out
            tried.append({"overrides": v["overrides"], "reason": v.get("reason", ""), "gain": 0.0,
                          "rejected": f"error: {type(e).__name__}: {e}"[:200]})
            continue
        t = {"overrides": v["overrides"], "reason": v.get("reason", ""), "text_kept": r["text_kept"],
             "verbatim_rate": r["verbatim_rate"], **{g: r[g] for g in GROUPS}}
        worse = [g for g in GROUPS if r[g]["score"] < base[g]["score"]]
        better = [g for g in GROUPS if r[g]["score"] > base[g]["score"]]
        t["gain"] = round(sum((r[g]["score"] - base[g]["score"]) / max(10, abs(base[g]["score"])) for g in GROUPS), 3)
        t["rejected"] = (_loses_text(r, base) or (f"worse on {', '.join(worse)}" if worse else None)
                         or (None if better else "no aspect better"))
        tried.append(t)
    best = max((t for t in tried if not t["rejected"]), key=lambda t: (t["gain"], -tried.index(t)))
    return {"overrides": best["overrides"], "chosen": tried.index(best), "tried": tried}


# --------------------------------------------------------------------------- #
# What the model sees
# --------------------------------------------------------------------------- #
def outline(docling_json: Path, max_lines: int = 220) -> str:
    """Headings, titles and running headers of a Docling conversion, one line each; a running header repeated
    on consecutive pages is one line with its page range."""
    d = json.loads(docling_json.read_text(encoding="utf-8"))
    rows, last_header = [], {}               # running header text -> its row (other headers may come in between)
    for t in d.get("texts", []):
        if t.get("label") not in ("title", "section_header", "page_header") or not t.get("prov"):
            continue
        text = re.sub(r"\s+", " ", t["text"]).strip()[:90]
        page = t["prov"][0]["page_no"]
        if t["label"] == "page_header" and text in last_header and page <= rows[last_header[text]][0][1] + 1:
            rows[last_header[text]][0][1] = page
            continue
        rows.append(([page, page], t["label"], text))
        if t["label"] == "page_header":
            last_header[text] = len(rows) - 1
    lines = [f"p{a}{'-' + str(b) if b != a else ''} [{label}] {text}" for (a, b), label, text in rows]
    if len(lines) > max_lines:                   # keep the beginning, where glossaries usually are, and the end
        lines = lines[:max_lines * 2 // 3] + ["..."] + lines[-max_lines // 3:]
    return "\n".join(lines)


def _pages(ps) -> str:
    ps = sorted(set(ps))
    return f"{len(ps)} pages ({ps[0]}-{ps[-1]})" if len(ps) > 1 else f"page {ps[0]}"


def margin_lines(doc: dict, limit: int = 40) -> str:
    """Short text kept in the top/bottom bands (flag margin_candidate), digits masked, with its pages."""
    groups = defaultdict(list)
    for b in doc["blocks"]:
        if "margin_candidate" in b.get("flags", []):
            groups[re.sub(r"\d+", "#", re.sub(r"\s+", " ", b["text"]).strip())[:100]].append(b["prov"][0]["page"])
    rows = sorted(groups.items(), key=lambda kv: -len(kv[1]))[:limit]
    return "\n".join(f"- {_pages(p)}: {t}" for t, p in rows) or "(none)"


_TITLE_LIKE = re.compile(r"^([A-Za-zÀ-ú]{1,8}\.?\s*)?(\d+(?:\.\d+)*|[IVX]+)[.)]?\s*[-–:]?\s+\S")


def title_lines(doc: dict, limit: int = 30) -> tuple[str, str]:
    """Recognised titles (marker, number, text) and lines that look like numbered titles but are not recognised,
    grouped by their shape (letters kept, digits masked)."""
    known = defaultdict(list)
    other = defaultdict(list)
    for b in doc["blocks"]:
        first = b["text"].split("\n", 1)[0].strip()
        h = b.get("heading_hint") or {}
        if b["type"] == "heading" and h.get("marker") in MARKERS:
            known[h["marker"]].append(first[:80])
        elif b["type"] in ("text", "heading", "list_item") and len(first) <= 100 and (m := _TITLE_LIKE.match(first)):
            shape = re.sub(r"\d+", "#", first[:m.end(2)])
            other[shape].append((b["prov"][0]["page"], first[:80]))
    rec = "\n".join(f"- {k}: {len(v)} titles, e.g. {' | '.join(v[:3])}" for k, v in known.items()) or "(none)"
    rows = sorted(other.items(), key=lambda kv: -len(kv[1]))[:limit]
    unrec = "\n".join(f"- shape '{s}': {len(v)} lines, e.g. p{v[0][0]} \"{v[0][1]}\"" + (f", p{v[1][0]} \"{v[1][1]}\"" if len(v) > 1 else "")
                      for s, v in rows) or "(none)"
    return rec, unrec


_TOC_LINE = re.compile(r"(?:\.{3,}|\s)\s*(?:pag\.?\s*)?\d{1,3}(?:\s*/\s*\d+)?\s*$", re.I)
_GLOSSARY_TITLE = re.compile(r"^\s*(?:(?:\d+(?:\.\d+)*|[A-Z]|art\.?\s*\d+)\s*[-–.:)]?\s*)?(?:glossario|definizioni)\b", re.I)
_NUMBERED = re.compile(r"^\s*(?:[A-Za-z]{1,6}\.?\s*)?\d+(?:\.\d+)*[.)]?\s+[A-ZÀ-Ú]")


def sample_pages(pdf: Path, max_chars: int = 2200) -> list[tuple[str, int, str]]:
    """A few pages of the PDF's text layer, picked by simple signs, for the model to read the real text:
    the index (most lines ending with a page number, among the first pages), the first page of the glossary
    and the page after it, and the page of conditions with the most numbered titles (not the index)."""
    texts = page_texts(pdf)
    lines = {p: [l.strip() for l in t.splitlines() if l.strip()] for p, t in texts.items()}
    picks = []
    # an index page: an index title, or many lines ending with a page number or made of the number alone
    refs = lambda p: sum(bool(_TOC_LINE.search(l) or re.fullmatch(r"\d{1,3}", l)) for l in lines[p])
    is_toc = lambda p: (refs(p) >= 0.3 * max(len(lines[p]), 1)
                        or any(re.fullmatch(r"(?i)indice|sommario|contenuti", l) for l in lines[p][:6]))
    first = [p for p in sorted(lines) if p <= max(10, len(lines) // 5)]
    toc = max(first, key=lambda p: (is_toc(p), refs(p)), default=None)
    if toc and is_toc(toc):
        picks.append(("index", toc))
    # the glossary title as a line of its own, not an index line ("GLOSSARIO ....... 9") on an index page
    gl = next((p for p in sorted(lines) if p != toc and not is_toc(p)
               and any(_GLOSSARY_TITLE.match(l) and len(l) < 60 and not _TOC_LINE.search(l) for l in lines[p])), None)
    if gl:
        picks += [("glossary, first page", gl)] + ([("glossary, next page", gl + 1)] if gl + 1 in lines else [])
    taken = {p for _, p in picks}
    cond = max((p for p in lines if p not in taken and not is_toc(p)),
               key=lambda p: sum(bool(_NUMBERED.match(l)) for l in lines[p]), default=None)
    if cond:
        picks.append(("conditions", cond))
    return [(what, p, "\n".join(lines[p])[:max_chars]) for what, p in picks]


PROMPT = """You configure a rule-based parser for Italian insurance policies (PDF). Docling finds the blocks;
these rules clean them (margins), mark titles (headings), turn glossaries into term/definition pairs (definitions)
and more. The rules are general; for THIS document you may change ANY setting you find missing or wrong.

The general rules (common.yaml, with comments explaining each setting):
```yaml
{common}
```
{carrier}
How a change is written (like a carrier file): a fragment of the same YAML keys. A scalar replaces the value;
a list is APPENDED to the general one; a key ending with "!" replaces a list ("end_markers!": [section]).
docling.ocr cannot change here (the conversion is already done).

What the document shows:

Margin lines still in the text (digits shown as #, with the pages where they are):
{margin_lines}

Titles recognised now:
{titles}

Lines that look like numbered titles but are NOT recognised (shape = letters kept, digits as #):
{unrecognised}

Outline of headings (page, label, text; [page_header] = running header, removed from the text; a glossary title
seen only as [page_header] needs definitions.zone_from_headers):
{outline}

Some pages of the PDF's text as it is (picked by simple signs: the index, the start of the glossary, a page of
conditions), to see the real numbering of titles and the shape of glossary entries:
{pages}

Titles have a kind: "section" for a part of the document (SEZIONE, CAPITOLO, PARTE, or a part letter "C -"),
"article" for a title with one number (Art. 5, "5. TITOLO", "RCL. 5 - Titolo": a prefix and one number), "clause"
for a title with two or more numbers (5.1, 5.1.2). Use the index to see which level each numbering is. A heading
pattern must capture the number in group 1 (e.g. "^RCL\\.\\s*(\\d+)\\s*-").

The code will try every version on the document: a version is kept only if no aspect gets worse (margins left,
titles in sequence, glossary terms in alphabetical order, text kept) and one gets better. So propose up to {k}
DIFFERENT versions, each a complete fragment with only the settings that should change, testing different
hypotheses (one about margins, one about titles, one about glossaries, or combined). Only propose patterns for
what is really in this document (not list items, amounts or references inside sentences). Answer with JSON: each
version has "overrides_yaml" (the fragment as YAML text) and "reason"."""

SCHEMA = {"type": "object", "properties": {"versions": {"type": "array", "items": {
    "type": "object", "properties": {"overrides_yaml": {"type": "string"}, "reason": {"type": "string"}},
    "required": ["overrides_yaml", "reason"]}}}, "required": ["versions"]}


def parse_answer(content: str, k: int = 4) -> tuple[list[dict], list[dict]]:
    """Valid, distinct versions of one answer, and the discarded ones with the reason."""
    import yaml
    from .carrier_check import check_overrides
    try:
        data = json.loads(content or "{}")
    except json.JSONDecodeError:
        return [], [{"error": "answer is not JSON"}]
    ok, bad = [], []
    for v in (data.get("versions") or [])[:k]:
        text = v.get("overrides_yaml") or ""
        if "\\n" in text and "\n" not in text:          # newlines written as "\n" inside the JSON string
            text = text.replace("\\n", "\n")
        try:
            ov = yaml.safe_load(text) or {}
        except yaml.YAMLError as e:
            bad.append({"version": v, "error": f"not YAML: {e}"[:200]})
            continue
        if isinstance(ov, list) and all(isinstance(x, dict) for x in ov):     # a fragment written as a list
            merged = {}
            for x in ov:
                merged.update(x)
            ov = merged
        if isinstance(ov, dict):
            ov.pop("meta", None)
            if isinstance(ov.get("docling"), dict):
                ov["docling"].pop("ocr", None)
                ov = {k_: x for k_, x in ov.items() if x != {}}
        errors, _ = check_overrides(ov)
        if errors or not ov:
            bad.append({"version": v, "error": "; ".join(errors) or "empty"})
        elif ov not in [x["overrides"] for x in ok]:
            ok.append({"overrides": ov, "reason": v.get("reason", "")})
    return ok, bad


def build_prompt(docling_json: Path, base_doc: dict, carrier: str | None, k: int = 4, pdf: Path | None = None) -> str:
    from .config import CONFIG_DIR
    titles, unrec = title_lines(base_doc)
    common = (CONFIG_DIR / "common.yaml").read_text(encoding="utf-8")
    carrier_text = ""
    if carrier and (f := CONFIG_DIR / "carriers" / f"{carrier}.yaml").exists():
        carrier_text = f"\nThe carrier file of this insurer, already applied:\n```yaml\n{f.read_text(encoding='utf-8')}\n```\n"
    pages = "\n\n".join(f"--- page {p} ({what}) ---\n{text}" for what, p, text in (sample_pages(pdf) if pdf else [])) or "(none)"
    return PROMPT.format(common=common.strip(), carrier=carrier_text, margin_lines=margin_lines(base_doc),
                         titles=titles, unrecognised=unrec, outline=outline(docling_json), pages=pages, k=k)


def ask_model(prompt: str, model: str = "gpt-oss:20b", url: str = "http://localhost:11434",
              think: str = "medium", temperature: float = 0.5, num_ctx: int = 24576) -> dict:
    """One answer of a local model (Ollama /api/chat, JSON schema output)."""
    body = {"model": model, "messages": [{"role": "user", "content": prompt}], "stream": False,
            "format": SCHEMA, "think": think, "options": {"temperature": temperature, "num_ctx": num_ctx}}
    req = urllib.request.Request(f"{url}/api/chat", data=json.dumps(body).encode(),
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=1800) as r:
        resp = json.loads(r.read())
    return {"content": resp.get("message", {}).get("content", ""),
            "thinking": resp.get("message", {}).get("thinking", "")[:3000],
            "seconds": round(resp.get("total_duration", 0) / 1e9, 1)}


def model_versions(docling_json: Path, base_doc: dict, carrier: str | None, samples: int = 2, k: int = 4,
                   pdf: Path | None = None, **kw) -> tuple[list[dict], list[dict]]:
    """The model answers `samples` times; the valid versions of all answers are pooled."""
    prompt = build_prompt(docling_json, base_doc, carrier, k, pdf)
    pooled, answers = [], []
    for _ in range(samples):
        a = ask_model(prompt, **kw)
        ok, bad = parse_answer(a["content"], k)
        answers.append({**a, "prompt_chars": len(prompt), "discarded": bad})
        pooled += [v for v in ok if v["overrides"] not in [x["overrides"] for x in pooled]]
    return pooled, answers
