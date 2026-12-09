"""Command line interface.

  python -m navisio_parsing process doc.pdf -o out.json [--carrier x] [--no-model] [--provider openai ...]
                                   (every step: cache, OCR per page, memory, model, state; see process.py)
  python -m navisio_parsing parse  doc.pdf -o out.json [--parser pymupdf] [--carrier x]
  python -m navisio_parsing eval   out.json gold/doc.json
  python -m navisio_parsing quality out.json --pdf doc.pdf   (no gold needed)
  python -m navisio_parsing check-carrier zurich [--pdf sample.pdf]   (new carrier file: structure + smoke test)
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from .carrier_check import check_carrier
from .config import CONFIG_DIR, load_config
from .evaluate import evaluate_files
from .parsers import page_images, page_texts
from .pipeline import run
from .quality import format_scorecard, quality

PARSER_CHOICES = ["docling", "pymupdf"]


def _add_common(p):
    p.add_argument("--parser", default="docling", choices=PARSER_CHOICES)
    p.add_argument("--carrier", default=None, help="name of config/carriers/<name>.yaml")
    p.add_argument("--pdf", default=None, help="original PDF when the source is a Docling JSON")
    p.add_argument("--config-dir", default=None)
    p.add_argument("--debug", action="store_true", help="keep style/confidence/source in output")


def _write(obj, path):
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    Path(path).write_text(json.dumps(obj, ensure_ascii=False, indent=2), encoding="utf-8")


def cmd_parse(a):
    doc = run(a.source, a.parser, a.carrier, a.pdf, config_dir=a.config_dir)
    _write(doc.to_dict(a.debug), a.output)
    print(json.dumps(doc.report, ensure_ascii=False, indent=2))


def cmd_process(a):
    from .process import process
    doc = process(a.pdf_file, a.carrier, a.memory, use_model=not a.no_model, model=a.model, provider=a.provider,
                  url=a.url, think=a.think, samples=a.samples, share_pages=a.share_pages, ocr_engine=a.ocr_engine,
                  refresh=a.refresh, insurer=a.insurer)
    _write(doc, a.output)
    print(f"Output written to {a.output}")


def cmd_eval(a):
    print(json.dumps(evaluate_files(a.pred, a.gold), indent=2))


def cmd_quality(a):
    doc = json.loads(Path(a.output_json).read_text(encoding="utf-8"))
    cfg = load_config(doc.get("carrier"), a.config_dir)
    qc = {**cfg.get("quality", {}), "state": cfg.get("quality_state")}
    q = quality(doc, page_texts(a.pdf) if a.pdf else None, qc, page_images(a.pdf) if a.pdf else None)
    print(format_scorecard(q))
    result = {"quality": q}
    if q["warnings"]:
        print("  warn:", ", ".join(q["warnings"]), "(details: -o file.json)")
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
        doc = run(pdf, a.parser, a.carrier, config_dir=a.config_dir).to_dict()
        q = quality(doc, page_texts(pdf), load_config(a.carrier, cdir).get("quality", {}), page_images(pdf))
        print(f"\n{Path(pdf).name}")
        print(format_scorecard(q))
        if q["warnings"]:
            print("  warn:", ", ".join(q["warnings"]))


def main(argv=None):
    ap = argparse.ArgumentParser(prog="navisio_parsing")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("parse", help="parse one document")
    p.add_argument("source", help="PDF, or Docling JSON with --parser docling")
    p.add_argument("-o", "--output", required=True)
    _add_common(p)
    p.set_defaults(func=cmd_parse)

    p = sub.add_parser("process", help="one PDF to its JSON with every step of the pipeline")
    p.add_argument("pdf_file")
    p.add_argument("-o", "--output", required=True)
    p.add_argument("--carrier", default=None, help="name of config/carriers/<name>.yaml (optional)")
    p.add_argument("--memory", default=None, help="memory folder (default output/memory)")
    p.add_argument("--no-model", action="store_true", help="only the general rules and the memory")
    p.add_argument("--model", default="gpt-oss:20b")
    p.add_argument("--provider", default="ollama", choices=["ollama", "openai"],
                   help="openai = any OpenAI-compatible endpoint (--url), key in the env var NAVISIO_LLM_API_KEY")
    p.add_argument("--url", default="http://localhost:11434", help="Ollama server, or the endpoint's base URL")
    p.add_argument("--think", default=None, help="reasoning effort (default medium for Ollama, none for the cloud)")
    p.add_argument("--samples", type=int, default=2, help="answers of the model (versions are pooled)")
    p.add_argument("--share-pages", action=argparse.BooleanOptionalAction, default=None,
                   help="send a few pages of text to the model (default: yes locally, no to the cloud)")
    p.add_argument("--ocr-engine", default=None, help="convert again with this OCR engine (see the flagged pages)")
    p.add_argument("--refresh", action="store_true", help="ignore the cache and the saved conversion")
    p.add_argument("--insurer", default=None, help="who issued the PDF, kept in the memory (default: --carrier)")
    p.set_defaults(func=cmd_process)

    p = sub.add_parser("eval", help="score one output against its gold file")
    p.add_argument("pred")
    p.add_argument("gold")
    p.set_defaults(func=cmd_eval)

    p = sub.add_parser("quality", help="scorecard of an output without gold")
    p.add_argument("output_json", help="JSON written by `parse`")
    p.add_argument("--pdf", default=None, help="original PDF: enables the verbatim check")
    p.add_argument("-o", "--output", default=None, help="write the details (lists of suspect blocks) as JSON")
    p.add_argument("--config-dir", default=None)
    p.set_defaults(func=cmd_quality)

    p = sub.add_parser("check-carrier", help="validate config/carriers/<name>.yaml; with --pdf also run the rules")
    p.add_argument("carrier")
    p.add_argument("--pdf", nargs="+", default=None, help="sample PDFs of the carrier: parse and print the scorecard")
    p.add_argument("--parser", default="docling", choices=PARSER_CHOICES)
    p.add_argument("--config-dir", default=None)
    p.set_defaults(func=cmd_check_carrier)

    a = ap.parse_args(argv)
    a.func(a)


if __name__ == "__main__":
    main()
