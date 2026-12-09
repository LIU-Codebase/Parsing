"""Parser JSON -> segments -> vectors and labels, with no manual step (steps 02 and 03 together).

    python pipeline.py <parser JSON or folder> -o out/ [--model bge-m3|tfidf] [--labels it|wp2] [--profiles DIR]

For each document:
  1. segment_auto: product profile when one matches, else a profile inferred from the document; segments,
     audit and retrieval chunks, state safe / uncertain / failed
  2. embed_document on the chunks of step 1: a vector and a label per chunk, a label per logical segment;
     skipped when the segmentation failed
  3. write out/<name>/document.json (doc_id, carrier, parser, pages, states, seconds),
     out/<name>/segmentation/ (segments.json, segments_audit.json, chunks.json, report.json,
     segments_outline.txt, profile.yaml) and out/<name>/embedding/ (vectors.npy, records.jsonl,
     segment_labels.json, report.json); for a folder, also out/summary.csv

The document's state is the worst of the two steps. Exit code 1 when a document failed.
From Python: labeler = Labeler("bge-m3"); result = run_document(load_parsed(path), labeler); write_document(result, out_dir).
"""
import argparse
import csv
import json
import time
from pathlib import Path

from embed_auto import embed_document, write_result as write_embedding
from labeler import MODELS, Labeler
from segment_auto import PROFILES, segment_auto, write_result as write_segmentation
from segment_parsed import load_parsed

STATES = ["safe", "uncertain", "failed"]


def run_document(data, labeler, profiles_dir=PROFILES):
    """dict(document, segmentation, embedding or None, state, seconds per step)."""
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


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("parsed", type=Path, help="a parser JSON or a folder of them")
    ap.add_argument("-o", "--output", type=Path, required=True)
    ap.add_argument("--model", default="bge-m3", choices=sorted(MODELS))
    ap.add_argument("--labels", default="it", choices=["it", "wp2"],
                    help="it: 18 Italian labels with descriptions (default); wp2: the 11 WP2 labels")
    ap.add_argument("--profiles", type=Path, default=PROFILES)
    args = ap.parse_args()
    files = sorted(args.parsed.glob("*.json")) if args.parsed.is_dir() else [args.parsed]
    if not files:
        raise SystemExit(f"no parser JSON in {args.parsed}")
    labeler, rows = Labeler(args.model, labels=args.labels), []
    for f in files:
        try:
            result = run_document(load_parsed(f), labeler, args.profiles)
        except ValueError as e:                               # not a parser JSON, or an unsupported schema
            rows.append(dict(name=f.stem, state="failed", reasons=str(e)))
            print(f"{f.stem}: failed - {e}")
            continue
        write_document(result, args.output / f.stem)
        s = result["segmentation"]["report"]
        e = result["embedding"]["report"] if result["embedding"] else {}
        rows.append(dict(name=f.stem, state=result["state"], profile=s["profile"], parsing_state=s["parsing_state"],
                         segmentation_state=s["state"], segments=s["segments"],
                         chunks=len(result["segmentation"]["chunks"]), records=e.get("records", 0),
                         segments_labelled=e.get("segments_labelled", 0), model=e.get("model"),
                         seconds_segmentation=result["seconds"]["segmentation"],
                         seconds_embedding=result["seconds"]["embedding"],
                         labels="; ".join(f"{k} {v}" for k, v in e.get("segment_labels", {}).items()),
                         reasons="; ".join(s["reasons"])))
        print(f"{f.stem}: {result['state']} ({s['segments']} segments, {e.get('records', 0)} records; "
              f"{result['seconds']['segmentation']} + {result['seconds']['embedding']} s)"
              + (f" - {'; '.join(s['reasons'])}" if s["reasons"] else ""))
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
