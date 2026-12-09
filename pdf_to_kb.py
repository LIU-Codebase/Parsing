"""One command from a PDF to its rows in the knowledge base: steps 01 -> 02/03 -> 04 linked, none of them changed.

    .venv/bin/python pdf_to_kb.py <PDF or folder of PDFs> [-o out/] [--db knowledge_base/db]
        [--carrier zurich] [--no-model] [--model gpt-oss:20b] [--provider ollama|openai] [--url ...]
        [--embed-model bge-m3|tfidf] [--labels it|wp2]

For each PDF:
  01 navisio_parsing.process.process   -> out/<name>/parsed.json   (same as `python -m navisio_parsing process`)
  02/03 segmentation_embedding.pipeline -> out/<name>/document.json, segmentation/, embedding/
                                           (same as `segmentation_embedding/pipeline.py`)
  04 knowledge_base.kb.KnowledgeBase.add_document(out/<name>)      (same as `kb.py build out/<name>`)

The document's name in the knowledge base (and its insurer, when the parser has no carrier) is the PDF file name.
A document whose segmentation failed is still added (structure only, no vectors), exactly as `kb.py build` does.
Exit code 1 when a document failed at any step.
"""
import argparse
import json
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE / "code"), str(HERE / "segmentation_embedding"), str(HERE / "knowledge_base")]

from navisio_parsing.process import process                         # noqa: E402  step 01
from labeler import MODELS, Labeler                                  # noqa: E402  step 03
from pipeline import run_document, write_document                    # noqa: E402  steps 02 + 03
from segment_parsed import load_parsed                               # noqa: E402
from kb import DB, KnowledgeBase                                     # noqa: E402  step 04


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("pdf", type=Path, help="a PDF or a folder of PDFs")
    ap.add_argument("-o", "--output", type=Path, default=HERE / "out", help="one folder per PDF (default out/)")
    ap.add_argument("--db", type=Path, default=DB, help="knowledge base folder (default knowledge_base/db)")
    p = ap.add_argument_group("01 parsing (options of `navisio_parsing process`)")
    p.add_argument("--carrier", default=None)
    p.add_argument("--memory", default=None)
    p.add_argument("--no-model", action="store_true", help="only the general rules and the memory")
    p.add_argument("--model", default="gpt-oss:20b")
    p.add_argument("--provider", default="ollama", choices=["ollama", "openai"])
    p.add_argument("--url", default="http://localhost:11434")
    p.add_argument("--refresh", action="store_true")
    e = ap.add_argument_group("02/03 segmentation and embedding (options of `pipeline.py`)")
    e.add_argument("--embed-model", default="bge-m3", choices=sorted(MODELS))
    e.add_argument("--labels", default="it", choices=["it", "wp2"])
    args = ap.parse_args()

    pdfs = sorted(args.pdf.glob("*.pdf")) if args.pdf.is_dir() else [args.pdf]
    if not pdfs:
        raise SystemExit(f"no PDF in {args.pdf}")
    labeler = Labeler(args.embed_model, labels=args.labels)
    kb, failed = KnowledgeBase(args.db), []
    try:
        for pdf in pdfs:
            out_dir = args.output / pdf.stem
            t0 = time.time()
            print(f"=== {pdf.name}\n--- 01 parsing")
            doc = process(pdf, args.carrier, args.memory, use_model=not args.no_model, model=args.model,
                          provider=args.provider, url=args.url, refresh=args.refresh)
            out_dir.mkdir(parents=True, exist_ok=True)
            parsed = out_dir / "parsed.json"
            parsed.write_text(json.dumps(doc, ensure_ascii=False, indent=2), encoding="utf-8")
            t1 = time.time()
            print("--- 02/03 segmentation and embedding")
            try:
                result = run_document(load_parsed(parsed), labeler)
            except ValueError as err:                  # not a valid parser JSON: nothing to segment or store
                print(f"{pdf.stem}: failed - {err}")
                failed.append(pdf.stem)
                continue
            write_document(result, out_dir)
            t2 = time.time()
            print("--- 04 knowledge base")
            kb.add_document(out_dir)
            s = result["segmentation"]["report"]
            n_rec = result["embedding"]["report"].get("records", 0) if result["embedding"] else 0
            print(f"{pdf.stem}: {result['state']} - {s['segments']} segments, {n_rec} vectors; "
                  f"parsing {t1 - t0:.1f} s, segmentation+embedding {t2 - t1:.1f} s, kb {time.time() - t2:.1f} s"
                  + (f" - {'; '.join(s['reasons'])}" if s["reasons"] else ""))
            if result["state"] == "failed":
                failed.append(pdf.stem)
        print("knowledge base: " + ", ".join(f"{k} {v}" for k, v in kb.stats().items()))
    finally:
        kb.close()
    if failed:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
