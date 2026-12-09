"""One command from a PDF to its rows in the knowledge base: parsing -> segmentation -> embeddings -> knowledge base.

    .venv/bin/python main.py <PDF, parser JSON, or a folder of them> [-o knowledge_base/out] [--db knowledge_base/db]
        [--carrier zurich] [--no-model] [--model gpt-oss:20b] [--provider ollama|openai] [--url ...]
        [--embed-model bge-m3|tfidf] [--labels it|wp2] [--profiles segmentation/profiles] [--no-kb]

For each document:
  01 parsing/       navisio_parsing.process.process  -> <out>/<name>/parsed.json   (skipped for a parser JSON)
  02 segmentation/  segment_auto: product profile when one matches, else a profile inferred from the document;
                    segments, audit, retrieval chunks, state safe / uncertain / failed -> <out>/<name>/segmentation/
  03 embeddings/    embed_document on the chunks of step 02: a vector and a label per chunk, a label per logical
                    segment; skipped when the segmentation failed                     -> <out>/<name>/embedding/
  04 knowledge_base/ KnowledgeBase.add_document(<out>/<name>)                          (unless --no-kb)
plus <out>/<name>/document.json (doc_id, carrier, parser, pages, state, seconds per step) and, for several
documents, <out>/summary.csv.

The document's name in the knowledge base (and its insurer, when the parser has no carrier) is the file name.
Its state is the worst of steps 02 and 03. A document whose segmentation failed is still added (structure only,
no vectors). Exit code 1 when a document failed.
From Python: labeler = Labeler("bge-m3"); result = run_document(parsed_dict, labeler); write_document(result, out_dir).
"""
import argparse
import csv
import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path[:0] = [str(ROOT / d) for d in ("parsing", "segmentation", "embeddings", "knowledge_base")]

from embed_auto import embed_document, write_result as write_embedding                # noqa: E402  03
from kb import DB, KnowledgeBase                                                      # noqa: E402  04
from labeler import MODELS, Labeler                                                   # noqa: E402  03
from segment_auto import PROFILES, segment_auto, write_result as write_segmentation   # noqa: E402  02
from segment_parsed import load_parsed                                                # noqa: E402  02

STATES = ["safe", "uncertain", "failed"]


def run_document(data, labeler, profiles_dir=PROFILES):
    """Steps 02 and 03 on a parser JSON (dict): dict(document, segmentation, embedding or None, state, seconds)."""
    t0 = time.time()
    seg = segment_auto(data, profiles_dir)
    t1 = time.time()
    emb = None
    if seg["report"]["state"] != "failed":
        emb = embed_document(seg["chunks"], seg["segments"], seg["report"], labeler)
    state = max([seg["report"]["state"]] + ([emb["report"]["state"]] if emb else []), key=STATES.index)
    report = data.get("report") or {}
    document = dict(doc_id=data["doc_id"], carrier=data.get("carrier"), parser=data.get("parser"),
                    mode=data.get("mode"), n_pages=report.get("n_pages") or len(data.get("pages") or []))
    return dict(document=document, segmentation=seg, embedding=emb, state=state,
                seconds=dict(segmentation=round(t1 - t0, 2), embedding=round(time.time() - t1, 2)))


def write_document(result, out_dir):
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    doc = dict(result["document"], state=result["state"], seconds=result["seconds"])
    (out_dir / "document.json").write_text(json.dumps(doc, ensure_ascii=False, indent=2), encoding="utf-8")
    write_segmentation(result["segmentation"], out_dir / "segmentation")
    if result["embedding"]:
        write_embedding(result["embedding"], out_dir / "embedding")


def parse_pdf(pdf, out_dir, args):
    """Step 01: the parser's full pipeline (as `python -m navisio_parsing process`); returns the parsed.json path."""
    from navisio_parsing.process import process
    doc = process(pdf, args.carrier, args.memory, use_model=not args.no_model, model=args.model,
                  provider=args.provider, url=args.url, refresh=args.refresh)
    out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / "parsed.json"
    path.write_text(json.dumps(doc, ensure_ascii=False, indent=2), encoding="utf-8")
    return path


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("source", type=Path, help="a PDF, a parser JSON, or a folder of them")
    ap.add_argument("-o", "--output", type=Path, default=ROOT / "knowledge_base" / "out",
                    help="one folder per document (default knowledge_base/out)")
    ap.add_argument("--db", type=Path, default=DB, help="knowledge base folder (default knowledge_base/db)")
    ap.add_argument("--no-kb", action="store_true", help="stop after the embeddings")
    p = ap.add_argument_group("01 parsing (options of `navisio_parsing process`)")
    p.add_argument("--carrier", default=None)
    p.add_argument("--memory", default=None)
    p.add_argument("--no-model", action="store_true", help="only the general rules and the memory")
    p.add_argument("--model", default="gpt-oss:20b")
    p.add_argument("--provider", default="ollama", choices=["ollama", "openai"])
    p.add_argument("--url", default="http://localhost:11434")
    p.add_argument("--refresh", action="store_true")
    e = ap.add_argument_group("02 segmentation, 03 embeddings")
    e.add_argument("--profiles", type=Path, default=PROFILES)
    e.add_argument("--embed-model", default="bge-m3", choices=sorted(MODELS))
    e.add_argument("--labels", default="it", choices=["it", "wp2"],
                   help="it: 18 Italian labels with descriptions (default); wp2: the 11 WP2 labels")
    args = ap.parse_args()

    src = args.source
    files = sorted([*src.glob("*.pdf"), *src.glob("*.json")]) if src.is_dir() else [src]
    if not files:
        raise SystemExit(f"no PDF or parser JSON in {src}")
    labeler = Labeler(args.embed_model, labels=args.labels)
    kb = None if args.no_kb else KnowledgeBase(args.db)
    rows = []
    try:
        for f in files:
            out_dir = args.output / f.stem
            t0 = time.time()
            print(f"=== {f.name}")
            parsed = parse_pdf(f, out_dir, args) if f.suffix.lower() == ".pdf" else f
            t_parse = round(time.time() - t0, 2)
            try:
                result = run_document(load_parsed(parsed), labeler, args.profiles)
            except ValueError as err:                 # not a parser JSON, or an unsupported schema
                rows.append(dict(name=f.stem, state="failed", reasons=str(err)))
                print(f"{f.stem}: failed - {err}")
                continue
            write_document(result, out_dir)
            if kb:
                kb.add_document(out_dir)
            s = result["segmentation"]["report"]
            e = result["embedding"]["report"] if result["embedding"] else {}
            rows.append(dict(name=f.stem, state=result["state"], profile=s["profile"], parsing_state=s["parsing_state"],
                             segmentation_state=s["state"], segments=s["segments"],
                             chunks=len(result["segmentation"]["chunks"]), records=e.get("records", 0),
                             segments_labelled=e.get("segments_labelled", 0), model=e.get("model"),
                             seconds_parsing=t_parse, seconds_segmentation=result["seconds"]["segmentation"],
                             seconds_embedding=result["seconds"]["embedding"],
                             labels="; ".join(f"{k} {v}" for k, v in e.get("segment_labels", {}).items()),
                             reasons="; ".join(s["reasons"])))
            print(f"{f.stem}: {result['state']} ({s['segments']} segments, {e.get('records', 0)} vectors; parsing "
                  f"{t_parse} s, segmentation {result['seconds']['segmentation']} s, embeddings "
                  f"{result['seconds']['embedding']} s)" + (f" - {'; '.join(s['reasons'])}" if s["reasons"] else ""))
        if kb:
            print("knowledge base: " + ", ".join(f"{k} {v}" for k, v in kb.stats().items()))
    finally:
        if kb:
            kb.close()
    if len(files) > 1:
        args.output.mkdir(parents=True, exist_ok=True)
        with open(args.output / "summary.csv", "w", newline="", encoding="utf-8") as fh:
            w = csv.DictWriter(fh, fieldnames=list(dict.fromkeys(k for r in rows for k in r)))
            w.writeheader()
            w.writerows(rows)
    if any(r["state"] == "failed" for r in rows):
        raise SystemExit(1)


if __name__ == "__main__":
    main()
