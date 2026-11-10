"""Command line interface.

  python -m navisio_parsing parse  doc.pdf -o out.json [--parser docling] [--mode hybrid] [--carrier x]
  python -m navisio_parsing gold   doc.pdf --pages 3,4,12 -o gold/doc.json
  python -m navisio_parsing eval   out.json gold/doc.json
  python -m navisio_parsing quality out.json --pdf doc.pdf [--compare other.json]   (no gold needed)
  python -m navisio_parsing bench  pdfs/ --gold gold/ --parsers pymupdf docling --modes rules slm hybrid
  python -m navisio_parsing check-carrier zurich [--pdf sample.pdf]   (new carrier file: structure + smoke test)
"""
from __future__ import annotations

import argparse
import csv
import json
import re
import sys
from pathlib import Path

from .carrier_check import check_carrier
from .config import CONFIG_DIR, load_config
from .evaluate import evaluate, evaluate_files
from .parsers import page_texts
from .pipeline import MODES, run
from .quality import LIMITS, agreement, format_scorecard, quality, votes
from .slm import SLMConfig


def _slm_cfg(a) -> SLMConfig:
    return SLMConfig(base_url=a.slm_url, model=a.slm_model, api_key=a.slm_key,
                     constrained=not a.plain, constrained_style=a.constrained_style,
                     max_chars_per_call=a.window_chars, max_blocks_per_call=a.window_blocks,
                     max_tokens_per_block=a.max_tokens_per_block, prompt_lang=a.prompt_lang,
                     api=a.slm_api,
                     price_in_per_1k=a.price_in, price_out_per_1k=a.price_out)


def _add_common(p):
    p.add_argument("--parser", default="pymupdf", choices=["pymupdf", "docling", "granite"])
    p.add_argument("--mode", default="rules", choices=MODES)
    p.add_argument("--carrier", default=None, help="name of config/carriers/<name>.yaml")
    p.add_argument("--pdf", default=None, help="original PDF when the source is a Docling JSON")
    p.add_argument("--config-dir", default=None)
    p.add_argument("--slm-url", default="http://localhost:8000/v1")
    p.add_argument("--slm-model", default="Qwen/Qwen2.5-3B-Instruct")
    p.add_argument("--slm-key", default="EMPTY")
    p.add_argument("--plain", action="store_true", help="plain SLM (no grammar constraint)")
    p.add_argument("--constrained-style", default="response_format", choices=["response_format", "guided_json"])
    p.add_argument("--window-chars", type=int, default=6000)
    p.add_argument("--window-blocks", type=int, default=40, help="max blocks the SLM edits per call")
    p.add_argument("--slm-api", default="auto", choices=["auto", "openai", "nuextract"],
                   help="nuextract: NuExtract on Ollama's native endpoint (auto = by model name)")
    p.add_argument("--prompt-lang", default="en", choices=["en", "it"], help="language of the SLM instructions")
    p.add_argument("--max-tokens-per-block", type=int, default=90,
                   help="output budget per block (0 = no limit): stops a model that loops")
    p.add_argument("--price-in", type=float, default=0.0, help="cost per 1k input tokens")
    p.add_argument("--price-out", type=float, default=0.0, help="cost per 1k output tokens")
    p.add_argument("--debug", action="store_true", help="keep style/confidence/source in output")


def _write(obj, path):
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    Path(path).write_text(json.dumps(obj, ensure_ascii=False, indent=2), encoding="utf-8")


def cmd_parse(a):
    doc = run(a.source, a.parser, a.mode, a.carrier, a.pdf, _slm_cfg(a), config_dir=a.config_dir)
    _write(doc.to_dict(a.debug), a.output)
    print(json.dumps(doc.report, ensure_ascii=False, indent=2))


def cmd_gold(a):
    """Write a gold template from the rules output, limited to some pages, to correct by hand."""
    doc = run(a.source, a.parser, "rules", a.carrier, a.pdf, config_dir=a.config_dir).to_dict()
    pages = {int(x) for x in a.pages.split(",")} if a.pages else None
    vote = [None] * len(doc["blocks"])
    if a.compare:        # outputs of other systems: label the pages where they disagree most, and show their votes
        others = [json.loads(Path(f).read_text(encoding="utf-8")) for f in a.compare]
        vote = votes(doc, others, load_config(a.carrier, a.config_dir).get("quality", {}), a.min_votes)
        if pages is None:
            per_page = {}
            for b, v in zip(doc["blocks"], vote):
                for p in {x["page"] for x in b["prov"]}:
                    per_page[p] = per_page.get(p, 0) + v["disagree"]
            pages = set(sorted(per_page, key=lambda p: (-per_page[p], p))[:a.top_pages])
    blocks = []
    for b, v in zip(doc["blocks"], vote):
        if pages and not ({p["page"] for p in b["prov"]} & pages):
            continue
        g = {"type": b["type"], "text": b.get("text", ""), "heading_hint": b.get("heading_hint"),
             "prov": b["prov"]}
        if v and v["disagree"]:
            g["candidates"] = {"rules": b["type"], **v["types"]}      # ignored by `eval`; delete after labelling
        if b.get("rows"):
            g["rows"] = b["rows"]
        if b.get("term"):
            g["term"] = b["term"]
        blocks.append(g)
    _write({"doc_id": doc["doc_id"], "annotator": a.annotator,
            "note": "Fix type, text, order, heading_hint, rows and prov pages; delete headers/footers.",
            "blocks": blocks}, a.output)
    print(f"Gold template with {len(blocks)} blocks written to {a.output}")


def cmd_eval(a):
    print(json.dumps(evaluate_files(a.pred, a.gold), indent=2))


def cmd_quality(a):
    doc = json.loads(Path(a.output_json).read_text(encoding="utf-8"))
    qc = load_config(doc.get("carrier"), a.config_dir).get("quality", {})
    q = quality(doc, page_texts(a.pdf) if a.pdf else None, qc)
    print(format_scorecard(q))
    result = {"quality": q}
    if q["warnings"]:
        print("  warn:", ", ".join(q["warnings"]), "(details: -o file.json)")
    if a.compare:
        other = json.loads(Path(a.compare).read_text(encoding="utf-8"))
        ag = agreement(doc, other, qc)
        result["agreement"] = ag
        print(f"agreement {ag['a']} vs {ag['b']}: matched {ag['n_matched']} of {ag['n_a']}/{ag['n_b']} blocks, "
              + ", ".join(f"{k}={v}" for k, v in ag["metrics"].items())
              + f", {ag['n_disagreements']} blocks with a different type")
    if a.output:
        _write(result, a.output)
        print(f"Details written to {a.output}")


def cmd_check_carrier(a):
    cdir = Path(a.config_dir) if a.config_dir else CONFIG_DIR
    errors, warnings = check_carrier(cdir / "carriers" / f"{a.carrier}.yaml", cdir)
    for e in errors:
        print("  error:", e)
    for w in warnings:
        print("  warn: ", w)
    print(f"{a.carrier}: {len(errors)} errors, {len(warnings)} warnings, "
          f"{load_config(a.carrier, cdir)['_carrier_lines'] if not errors else '?'} rule lines")
    if errors:
        sys.exit(1)
    for pdf in a.pdf or []:                # smoke test: rules only, scorecard without gold
        doc = run(pdf, a.parser, "rules", a.carrier, config_dir=a.config_dir).to_dict()
        q = quality(doc, page_texts(pdf), load_config(a.carrier, cdir).get("quality", {}))
        print(f"\n{Path(pdf).name}")
        print(format_scorecard(q))
        if q["warnings"]:
            print("  warn:", ", ".join(q["warnings"]))


def cmd_bench(a):
    folder = Path(a.folder)
    sources = sorted(folder.glob("*.pdf"))
    out_dir = Path(a.out)
    rows, agree_rows = [], []
    for pdf in sources:
        raw_pages, outputs = page_texts(pdf), []
        gold_path = Path(a.gold) / f"{pdf.stem}.json" if a.gold else None
        gold = json.loads(gold_path.read_text(encoding="utf-8")) if gold_path and gold_path.exists() else None
        for parser in a.parsers:
            src = pdf
            saved = {"docling": a.docling_json, "granite": a.granite_json}.get(parser)
            if saved and (Path(saved) / f"{pdf.stem}.json").exists():
                src = Path(saved) / f"{pdf.stem}.json"
            for mode in a.modes:
                if mode == "rules":
                    variants = [("-", False, "-")]
                else:        # every SLM mode runs once per model, plain and/or constrained
                    styles = ([("constrained", False), ("plain", True)] if a.both_slm
                              else [("plain" if a.plain else "constrained", a.plain)])
                    langs = a.prompt_langs or [a.prompt_lang]
                    variants = [(lb, pl, m, lg) for m in (a.slm_models or [a.slm_model])
                                for lg in langs for lb, pl in styles]
                for label, plain, model, *lang in variants:
                    cfg = _slm_cfg(a)
                    cfg.constrained = not plain
                    if model != "-":
                        cfg.model = model
                    if lang:
                        cfg.prompt_lang = lang[0]
                    show_lang = lang[0] if lang and a.prompt_langs else "-"
                    tag = "__".join(x for x in (mode, re.sub(r"[^\w.-]+", "_", model), show_lang, label) if x != "-")
                    try:
                        doc = run(src, parser, mode, a.carrier, pdf, cfg, config_dir=a.config_dir)
                    except Exception as e:  # keep the benchmark going
                        print(f"[fail] {pdf.name} {parser} {tag}: {e}", file=sys.stderr)
                        continue
                    d = doc.to_dict()
                    _write(d, out_dir / f"{pdf.stem}__{parser}__{tag}.json")
                    rep = doc.report
                    row = {"doc": pdf.stem, "parser": parser, "mode": mode, "model": model, "prompt": show_lang, "slm": label,
                           "pages": rep["n_pages"], "blocks": rep["n_blocks"],
                           "sec_per_page": rep["seconds_per_page"],
                           "text_kept": rep.get("page_check", {}).get("text_kept"),
                           "pages_low_coverage": len(rep.get("page_check", {}).get("pages_below_threshold", [])),
                           "carrier_config_lines": rep["carrier_config_lines"]}
                    s = rep.get("slm", {})
                    row.update({f"slm_{k}": s.get(k) for k in
                                ("calls", "retries", "invalid_json", "schema_invalid", "text_rejected",
                                 "tokens_in", "tokens_out", "estimated_cost")})
                    qc = load_config(a.carrier, a.config_dir).get("quality", {})
                    q = quality(d, raw_pages, qc)
                    row.update({k: v for k, v in q["metrics"].items() if k in LIMITS and k != "text_kept"})
                    row["quality_warnings"] = len(q["warnings"])
                    if gold:
                        row.update(evaluate(d, gold))
                        row.pop("gold_pages", None)
                    rows.append(row)
                    outputs.append((f"{parser}/{tag}", d, qc))
                    print(f"[ok] {pdf.name} {parser} {tag}")
        for i, (la, da, qc) in enumerate(outputs):          # every pair of systems on the same PDF
            for lb, db, _ in outputs[i + 1:]:
                ag = agreement(da, db, qc)
                agree_rows.append({"doc": pdf.stem, "a": la, "b": lb, "n_matched": ag["n_matched"],
                                   **ag["metrics"], "n_disagreements": ag["n_disagreements"]})
    if agree_rows:
        out_dir.mkdir(parents=True, exist_ok=True)
        with open(out_dir / "agreement.csv", "w", newline="", encoding="utf-8") as f:
            w = csv.DictWriter(f, fieldnames=list(agree_rows[0]))
            w.writeheader()
            w.writerows(agree_rows)
        print(f"Agreement: {out_dir / 'agreement.csv'}")
    if rows:
        keys = list(dict.fromkeys(k for r in rows for k in r))
        out_dir.mkdir(parents=True, exist_ok=True)
        with open(out_dir / "results.csv", "w", newline="", encoding="utf-8") as f:
            w = csv.DictWriter(f, fieldnames=keys)
            w.writeheader()
            w.writerows(rows)
        print(f"Results: {out_dir / 'results.csv'}")


def main(argv=None):
    ap = argparse.ArgumentParser(prog="navisio_parsing")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("parse", help="parse one document")
    p.add_argument("source", help="PDF, or Docling JSON with --parser docling")
    p.add_argument("-o", "--output", required=True)
    _add_common(p)
    p.set_defaults(func=cmd_parse)

    p = sub.add_parser("gold", help="write a gold template to correct by hand")
    p.add_argument("source")
    p.add_argument("-o", "--output", required=True)
    p.add_argument("--pages", default=None, help="e.g. 3,4,12")
    p.add_argument("--compare", nargs="+", default=None,
                   help="outputs of other systems on the same PDF: pick the pages where they disagree most "
                        "and add each system's type to the blocks in dispute")
    p.add_argument("--top-pages", type=int, default=12, help="with --compare and no --pages: how many pages")
    p.add_argument("--min-votes", type=int, default=1,
                   help="with --compare: a block is in dispute when at least this many systems give another type")
    p.add_argument("--annotator", default="")
    _add_common(p)
    p.set_defaults(func=cmd_gold)

    p = sub.add_parser("eval", help="score one output against its gold file")
    p.add_argument("pred")
    p.add_argument("gold")
    p.set_defaults(func=cmd_eval)

    p = sub.add_parser("quality", help="scorecard of an output without gold; optional agreement with another output")
    p.add_argument("output_json", help="JSON written by `parse`")
    p.add_argument("--pdf", default=None, help="original PDF: enables the verbatim check")
    p.add_argument("--compare", default=None, help="another output of the same PDF (other parser/mode)")
    p.add_argument("-o", "--output", default=None, help="write the details (lists of suspect blocks) as JSON")
    p.add_argument("--config-dir", default=None)
    p.set_defaults(func=cmd_quality)

    p = sub.add_parser("check-carrier", help="validate config/carriers/<name>.yaml; with --pdf also run the rules")
    p.add_argument("carrier")
    p.add_argument("--pdf", nargs="+", default=None, help="sample PDFs of the carrier: parse and print the scorecard")
    p.add_argument("--parser", default="pymupdf", choices=["pymupdf", "docling", "granite"])
    p.add_argument("--config-dir", default=None)
    p.set_defaults(func=cmd_check_carrier)

    p = sub.add_parser("bench", help="run parsers x modes on a folder of PDFs")
    p.add_argument("folder")
    p.add_argument("--gold", default=None, help="folder of gold files named <pdf stem>.json")
    p.add_argument("--docling-json", default=None, help="folder of Docling JSON named <pdf stem>.json")
    p.add_argument("--granite-json", default=None, help="folder of Granite-Docling JSON named <pdf stem>.json")
    p.add_argument("--parsers", nargs="+", default=["pymupdf"])
    p.add_argument("--modes", nargs="+", default=["rules"])
    p.add_argument("--both-slm", action="store_true", help="run SLM modes both plain and constrained")
    p.add_argument("--slm-models", nargs="+", default=None,
                   help="run every SLM mode once per model (default: only --slm-model)")
    p.add_argument("--prompt-langs", nargs="+", default=None, choices=["en", "it"],
                   help="run every SLM mode once per prompt language (default: only --prompt-lang)")
    p.add_argument("--out", default="bench_out")
    _add_common(p)
    p.set_defaults(func=cmd_bench)

    a = ap.parse_args(argv)
    a.func(a)


if __name__ == "__main__":
    main()
