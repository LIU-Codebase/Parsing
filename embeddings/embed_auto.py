"""Vectors and labels for the output of segment_auto.py (step 02), with no manual step.

    python embed_auto.py <segmentation out dir> -o out/ [--model bge-m3|tfidf] [--labels it|wp2]

The input is what segment_auto.py writes: one folder per document with chunks.json, segments.json and
report.json (or a folder of such folders). For each document:
  1. read the retrieval chunks (at most 1,800 characters, whole paragraphs; tables whole) and their segments
  2. a vector per chunk, from the chunk text only (no heading, no document name), as in WP2. A chunk fits the
     512 tokens the embedding model reads, so long clauses are no longer cut
  3. a label per chunk (nearest prototype; by default the 18 Italian labels, each with the WP2 label it refines),
     and a label per logical segment: the nearest prototype to the mean of its chunk vectors
  4. write vectors.npy (float32, one row per record), records.jsonl (one knowledge-base row per chunk: vector
     row, label, scores, verbatim text, pages, heading path, block ids), segment_labels.json and report.json;
     for a folder, also summary.csv

From Python: labeler = Labeler("bge-m3"); result = embed_document(chunks, segments, seg_report, labeler);
write_result(result, out_dir / name).
"""
import argparse
import collections
import csv
import json
import time
from pathlib import Path

import numpy as np

from labeler import MODELS, Labeler, l2

TOP = 3                              # label scores kept per record


def _scores(names, s):
    order = np.argsort(-s)
    return [dict(label=names[j], cosine=round(float(s[j]), 4)) for j in order[:TOP]], float(s[order[0]] - s[order[1]])


TITLE_MODES = ("off", "retrieval", "all")


def titled(c):
    """The text embedded with title on: the chunk's heading path, then its text (the stored text is unchanged)."""
    return f"{c['heading_path']}\n{c['text']}" if c.get("heading_path") else c["text"]


def embed_document(chunks, segments, seg_report, labeler, title="off"):
    """title: off = vectors from the chunk text only (WP2); retrieval = the stored (search) vectors also read the
    heading path, labels still from the text only; all = labels from those vectors too."""
    if title not in TITLE_MODES:
        raise ValueError(f"title must be one of {TITLE_MODES}")
    t0 = time.time()
    chunks = [c for c in chunks if c["text"].strip()]
    seg_by_id = {s["id"]: s for s in segments}
    X = labeler.vectors([titled(c) if title == "all" else c["text"] for c in chunks]) if chunks else np.zeros((0, 0), "float32")
    labels, S = labeler.label(X) if chunks else ([], None)
    rows = collections.defaultdict(list)                     # logical segment -> its chunk rows
    for i, c in enumerate(chunks):
        rows[c["logical_segment_id"]].append(i)
    seg_labels = {}
    for sid, ii in rows.items():
        lab, s = labeler.label(l2(X[ii].mean(0, keepdims=True)))
        top, margin = _scores(labeler.names, s[0])
        seg = seg_by_id.get(sid, {})
        seg_labels[sid] = dict(id=sid, type=seg.get("type"), path=seg.get("path"), pages=seg.get("pages"),
                               label=str(lab[0]), label_wp2=labeler.wp2[str(lab[0])], scores=top, margin=round(margin, 4), chunks=len(ii))
    if title == "retrieval" and chunks:
        X = labeler.vectors([titled(c) for c in chunks])      # search vectors; the labels above stay text-only
    records = []
    for i, c in enumerate(chunks):
        top, margin = _scores(labeler.names, S[i])
        records.append(dict(row=i, chunk_id=c["chunk_id"], logical_segment_id=c["logical_segment_id"],
                            doc_id=c["doc_id"], carrier=seg_report.get("carrier"), segment_type=c["type"],
                            heading_path=c["heading_path"], pages=c["pages"], source_block_ids=c["source_block_ids"],
                            text=c["text"], label=str(labels[i]), label_wp2=labeler.wp2[str(labels[i])], scores=top, margin=round(margin, 4),
                            segment_label=seg_labels[c["logical_segment_id"]]["label"]))
    state = "failed" if not records else seg_report.get("state", "uncertain")
    reasons = ["no chunk to embed"] if not records else list(seg_report.get("reasons", []))
    report = dict(doc_id=seg_report.get("doc_id"), carrier=seg_report.get("carrier"), model=labeler.model,
                  labels=labeler.labels, title=title,
                  examples=labeler.n_examples, dimensions=int(X.shape[1]) if records else 0, records=len(records),
                  segments_labelled=len(seg_labels),
                  segment_labels=dict(collections.Counter(v["label"] for v in seg_labels.values()).most_common()),
                  state=state, reasons=reasons, segmentation_state=seg_report.get("state"),
                  parsing_state=seg_report.get("parsing_state"), seconds=round(time.time() - t0, 1))
    return dict(vectors=X, records=records, segment_labels=list(seg_labels.values()), report=report)


def write_result(result, out_dir):
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    np.save(out_dir / "vectors.npy", result["vectors"])
    with open(out_dir / "records.jsonl", "w", encoding="utf-8") as f:
        for r in result["records"]:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    for name, obj in (("segment_labels.json", result["segment_labels"]), ("report.json", result["report"])):
        (out_dir / name).write_text(json.dumps(obj, ensure_ascii=False, indent=2), encoding="utf-8")


def read_segmentation(folder):
    """(chunks, segments, report) of one segment_auto.py output folder."""
    load = lambda name: json.loads((Path(folder) / name).read_text(encoding="utf-8"))
    return load("chunks.json"), load("segments.json"), load("report.json")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("segmentation", type=Path, help="a segment_auto.py output folder, or a folder of them")
    ap.add_argument("-o", "--output", type=Path, required=True)
    ap.add_argument("--model", default="bge-m3", choices=sorted(MODELS))
    ap.add_argument("--labels", default="it", choices=["it", "wp2"],
                    help="it: 18 Italian labels with descriptions (default); wp2: the 11 WP2 labels")
    ap.add_argument("--title", default="off", choices=TITLE_MODES,
                    help="give the chunk's heading path to the vectors: off (WP2), retrieval (search vectors only), all")
    args = ap.parse_args()
    one = (args.segmentation / "chunks.json").exists()
    folders = [args.segmentation] if one else sorted(p.parent for p in args.segmentation.glob("*/chunks.json"))
    if not folders:
        raise SystemExit(f"no segmentation output (chunks.json) in {args.segmentation}")
    labeler, rows = Labeler(args.model, labels=args.labels), []
    for folder in folders:
        result = embed_document(*read_segmentation(folder), labeler, title=args.title)
        write_result(result, args.output / folder.name)
        r = result["report"]
        rows.append(dict(name=folder.name, state=r["state"], model=r["model"], records=r["records"],
                         segments_labelled=r["segments_labelled"], seconds=r["seconds"],
                         labels="; ".join(f"{k} {v}" for k, v in r["segment_labels"].items())))
        print(f"{folder.name}: {r['state']} ({r['records']} records, {r['segments_labelled']} segments, {r['seconds']} s)")
    if not one:
        with open(args.output / "summary.csv", "w", newline="", encoding="utf-8") as f:
            w = csv.DictWriter(f, fieldnames=list(rows[0]))
            w.writeheader()
            w.writerows(rows)
    if any(r["state"] == "failed" for r in rows):
        raise SystemExit(1)


if __name__ == "__main__":
    main()
