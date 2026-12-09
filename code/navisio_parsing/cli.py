"""Command line interface.

  python -m navisio_parsing process doc.pdf -o out.json [--carrier x] [--no-model] [--provider openai ...]
                                   (every step: cache, OCR per page, memory, model, state; see process.py)
  python -m navisio_parsing parse  doc.pdf -o out.json [--parser pymupdf] [--carrier x]
  python -m navisio_parsing gold   doc.pdf --pages 3,4,12 -o gold/doc.json
  python -m navisio_parsing eval   out.json gold/doc.json
  python -m navisio_parsing quality out.json --pdf doc.pdf [--compare other.json]   (no gold needed)
  python -m navisio_parsing bench  pdfs/ --gold gold/ --parsers pymupdf docling
  python -m navisio_parsing check-carrier zurich [--pdf sample.pdf]   (new carrier file: structure + smoke test)
"""
from __future__ import annotations

import argparse
import csv
import json
import sys
from pathlib import Path

from .carrier_check import check_carrier
from .config import CONFIG_DIR, load_config
from .evaluate import evaluate, evaluate_files
from .parsers import page_images, page_texts
from .pipeline import run
from .quality import LIMITS, agreement, format_scorecard, quality, votes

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


def cmd_gold(a):
    """Write a gold template from the rules output, limited to some pages, to correct by hand."""
    doc = run(a.source, a.parser, a.carrier, a.pdf, config_dir=a.config_dir).to_dict()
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
    cfg = load_config(doc.get("carrier"), a.config_dir)
    qc = {**cfg.get("quality", {}), "state": cfg.get("quality_state")}
    q = quality(doc, page_texts(a.pdf) if a.pdf else None, qc, page_images(a.pdf) if a.pdf else None)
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
        doc = run(pdf, a.parser, a.carrier, config_dir=a.config_dir).to_dict()
        q = quality(doc, page_texts(pdf), load_config(a.carrier, cdir).get("quality", {}), page_images(pdf))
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
            if parser == "docling" and a.docling_json and (Path(a.docling_json) / f"{pdf.stem}.json").exists():
                src = Path(a.docling_json) / f"{pdf.stem}.json"
            try:
                doc = run(src, parser, a.carrier, pdf, config_dir=a.config_dir)
            except Exception as e:  # keep the benchmark going
                print(f"[fail] {pdf.name} {parser}: {e}", file=sys.stderr)
                continue
            d = doc.to_dict()
            _write(d, out_dir / f"{pdf.stem}__{parser}.json")
            rep = doc.report
            row = {"doc": pdf.stem, "parser": parser,
                   "pages": rep["n_pages"], "blocks": rep["n_blocks"],
                   "sec_per_page": rep["seconds_per_page"],
                   "text_kept": rep.get("page_check", {}).get("text_kept"),
                   "pages_low_coverage": len(rep.get("page_check", {}).get("pages_below_threshold", [])),
                   "carrier_config_lines": rep["carrier_config_lines"]}
            qc = load_config(a.carrier, a.config_dir).get("quality", {})
            q = quality(d, raw_pages, qc, page_images(pdf))
            row.update({k: v for k, v in q["metrics"].items() if k in LIMITS and k != "text_kept"})
            row["quality_warnings"] = len(q["warnings"])
            if gold:
                row.update(evaluate(d, gold))
                row.pop("gold_pages", None)
            rows.append(row)
            outputs.append((parser, d, qc))
            print(f"[ok] {pdf.name} {parser}")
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
    p.add_argument("--compare", default=None, help="another output of the same PDF (other parser or config)")
    p.add_argument("-o", "--output", default=None, help="write the details (lists of suspect blocks) as JSON")
    p.add_argument("--config-dir", default=None)
    p.set_defaults(func=cmd_quality)

    p = sub.add_parser("check-carrier", help="validate config/carriers/<name>.yaml; with --pdf also run the rules")
    p.add_argument("carrier")
    p.add_argument("--pdf", nargs="+", default=None, help="sample PDFs of the carrier: parse and print the scorecard")
    p.add_argument("--parser", default="docling", choices=PARSER_CHOICES)
    p.add_argument("--config-dir", default=None)
    p.set_defaults(func=cmd_check_carrier)

    p = sub.add_parser("bench", help="run the parsers (+ rules) on a folder of PDFs")
    p.add_argument("folder")
    p.add_argument("--gold", default=None, help="folder of gold files named <pdf stem>.json")
    p.add_argument("--docling-json", default=None, help="folder of Docling JSON named <pdf stem>.json")
    p.add_argument("--parsers", nargs="+", default=["pymupdf"], choices=PARSER_CHOICES)
    p.add_argument("--out", default="bench_out")
    p.add_argument("--carrier", default=None, help="name of config/carriers/<name>.yaml")
    p.add_argument("--config-dir", default=None)
    p.set_defaults(func=cmd_bench)

    a = ap.parse_args(argv)
    a.func(a)


if __name__ == "__main__":
    main()
