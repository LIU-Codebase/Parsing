"""Command line interface.

  python -m navisio_parsing parse  doc.pdf -o out.json [--parser docling] [--mode hybrid] [--carrier x]
  python -m navisio_parsing gold   doc.pdf --pages 3,4,12 -o gold/doc.json
  python -m navisio_parsing eval   out.json gold/doc.json
  python -m navisio_parsing bench  pdfs/ --gold gold/ --parsers pymupdf docling --modes rules slm hybrid
"""
from __future__ import annotations

import argparse
import csv
import json
import sys
from pathlib import Path

from .evaluate import evaluate, evaluate_files
from .pipeline import MODES, run
from .slm import SLMConfig


def _slm_cfg(a) -> SLMConfig:
    return SLMConfig(base_url=a.slm_url, model=a.slm_model, api_key=a.slm_key,
                     constrained=not a.plain, constrained_style=a.constrained_style,
                     max_chars_per_call=a.window_chars,
                     price_in_per_1k=a.price_in, price_out_per_1k=a.price_out)


def _add_common(p):
    p.add_argument("--parser", default="pymupdf", choices=["pymupdf", "docling"])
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
    blocks = []
    for b in doc["blocks"]:
        if pages and not ({p["page"] for p in b["prov"]} & pages):
            continue
        g = {"type": b["type"], "text": b.get("text", ""), "heading_hint": b.get("heading_hint"),
             "prov": b["prov"]}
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


def cmd_bench(a):
    folder = Path(a.folder)
    sources = sorted(folder.glob("*.pdf"))
    out_dir = Path(a.out)
    rows = []
    for pdf in sources:
        gold_path = Path(a.gold) / f"{pdf.stem}.json" if a.gold else None
        gold = json.loads(gold_path.read_text(encoding="utf-8")) if gold_path and gold_path.exists() else None
        for parser in a.parsers:
            src = pdf
            if parser == "docling" and a.docling_json:
                cand = Path(a.docling_json) / f"{pdf.stem}.json"
                if cand.exists():
                    src = cand
            for mode in a.modes:
                if mode == "rules":
                    variants = [("-", False)]
                elif a.both_slm:
                    variants = [("constrained", False), ("plain", True)]
                else:
                    variants = [("plain" if a.plain else "constrained", a.plain)]
                for label, plain in variants:
                    cfg = _slm_cfg(a)
                    cfg.constrained = not plain
                    try:
                        doc = run(src, parser, mode, a.carrier, pdf, cfg, config_dir=a.config_dir)
                    except Exception as e:  # keep the benchmark going
                        print(f"[fail] {pdf.name} {parser} {mode} {label}: {e}", file=sys.stderr)
                        continue
                    d = doc.to_dict()
                    _write(d, out_dir / f"{pdf.stem}__{parser}__{mode}__{label}.json")
                    rep = doc.report
                    row = {"doc": pdf.stem, "parser": parser, "mode": mode, "slm": label,
                           "pages": rep["n_pages"], "blocks": rep["n_blocks"],
                           "sec_per_page": rep["seconds_per_page"],
                           "text_kept": rep.get("page_check", {}).get("text_kept"),
                           "pages_low_coverage": len(rep.get("page_check", {}).get("pages_below_threshold", [])),
                           "carrier_config_lines": rep["carrier_config_lines"]}
                    s = rep.get("slm", {})
                    row.update({f"slm_{k}": s.get(k) for k in
                                ("calls", "retries", "invalid_json", "schema_invalid", "text_rejected",
                                 "tokens_in", "tokens_out", "estimated_cost")})
                    if gold:
                        row.update(evaluate(d, gold))
                        row.pop("gold_pages", None)
                    rows.append(row)
                    print(f"[ok] {pdf.name} {parser} {mode} {label}")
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
    p.add_argument("--annotator", default="")
    _add_common(p)
    p.set_defaults(func=cmd_gold)

    p = sub.add_parser("eval", help="score one output against its gold file")
    p.add_argument("pred")
    p.add_argument("gold")
    p.set_defaults(func=cmd_eval)

    p = sub.add_parser("bench", help="run parsers x modes on a folder of PDFs")
    p.add_argument("folder")
    p.add_argument("--gold", default=None, help="folder of gold files named <pdf stem>.json")
    p.add_argument("--docling-json", default=None, help="folder of Docling JSON named <pdf stem>.json")
    p.add_argument("--parsers", nargs="+", default=["pymupdf"])
    p.add_argument("--modes", nargs="+", default=["rules"])
    p.add_argument("--both-slm", action="store_true", help="run SLM modes both plain and constrained")
    p.add_argument("--out", default="bench_out")
    _add_common(p)
    p.set_defaults(func=cmd_bench)

    a = ap.parse_args(argv)
    a.func(a)


if __name__ == "__main__":
    main()
