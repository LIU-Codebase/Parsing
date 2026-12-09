"""Annotation helper for the embeddings silver set (silver/README.md).

The units are the articles and clauses of the segmentation silver (../segmentation/silver/gold/<doc>.json);
their text is read from the PDF, never from a pipeline output.

    python embed_silver_tools.py units <doc> [--chars 400]   # each article/clause: id, title, start of its text
    python embed_silver_tools.py check [<doc>]               # labels and questions valid against the gold units
"""
import argparse
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
SILVER = HERE / "silver"
SEG = HERE.parent / "segmentation"
sys.path.insert(0, str(SEG))
import silver_tools as seg  # noqa: E402

LABELS = [x["label"] for x in json.loads((HERE / "labels" / "taxonomy_it.json").read_text(encoding="utf-8"))]
UNIT_TYPES = ("article", "clause")


def gold_units(doc):
    return json.loads((SEG / "silver" / "gold" / f"{doc}.json").read_text(encoding="utf-8"))


def unit_texts(doc):
    """unit id -> its text on the selected pages: from its first text line to the next unit's heading (across a
    page break onto the next selected page). Units whose heading is a literal (unusable text layer) get None."""
    folder = SEG / "silver" / "specs" / doc
    pages = sorted(int(f.stem[1:]) for f in folder.glob("p*.json"))
    flow = []                                     # (kind, unit id or None, text) over the pages in order
    for p in pages:
        lines = seg.page_lines(doc, p)
        starts = {}
        for u in json.loads((folder / f"p{p}.json").read_text(encoding="utf-8")):
            for key in ("head", "text"):
                s = u.get(key)
                if s and not s.startswith("="):
                    i = int(s.split(",")[0].split("-")[0])
                    starts.setdefault(i, []).append((key, u["id"]))
        for i, (t, _, _) in enumerate(lines, 1):
            for key, uid in starts.get(i, []):
                flow.append((key, uid, None))
            flow.append(("line", None, t))
    out, current, heads = {}, None, set()
    for kind, uid, t in flow:
        if kind == "head":
            current = None
            heads.add(uid)
        elif kind == "text":
            current = uid
            out.setdefault(uid, [])
        elif current is not None:
            out[current].append(t)
    return {k: " ".join(v) for k, v in out.items()}


def units(doc, chars):
    g = gold_units(doc)
    texts = unit_texts(doc)
    for u in g["units"]:
        if u["type"] in UNIT_TYPES:
            text = texts.get(u["id"]) or u.get("start") or ""
            print(f"[{u['id']}] p{u['page']} {u['type']} {u['title'][:110]}\n    {text[:chars]}")


def check(docs):
    ok = True
    for doc in docs:
        ids = {u["id"]: u for u in gold_units(doc)["units"]}
        lf, qf = SILVER / "labels" / f"{doc}.json", SILVER / "questions" / f"{doc}.json"
        labels = json.loads(lf.read_text(encoding="utf-8")) if lf.exists() else {}
        questions = json.loads(qf.read_text(encoding="utf-8")) if qf.exists() else []
        todo = [i for i, u in ids.items() if u["type"] in UNIT_TYPES and i not in labels]
        errs = [f"label of unknown unit {k}" for k in labels if k not in ids]
        errs += [f"{k}: labels {v}" for k, v in labels.items() if not (1 <= len(v) <= 2 and all(x in LABELS for x in v))]
        errs += [f"{q.get('id')}: answer {a} unknown" for q in questions for a in q.get("answers", []) if a not in ids]
        errs += [f"{q.get('id')}: no answer" for q in questions if not q.get("answers")]
        errs += [f"duplicate question id {i}" for i in {q["id"] for q in questions if [x["id"] for x in questions].count(q["id"]) > 1}]
        print(f"{doc:32} labels {len(labels):3} (missing {len(todo)})  questions {len(questions):2}  "
              + ("ok" if not errs and not todo else f"{len(errs)} errors"))
        for e in errs:
            print("   ", e)
        ok &= not errs and not todo
    return ok


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    u = sub.add_parser("units")
    u.add_argument("doc")
    u.add_argument("--chars", type=int, default=400)
    c = sub.add_parser("check")
    c.add_argument("doc", nargs="?")
    a = ap.parse_args()
    if a.cmd == "units":
        units(a.doc, a.chars)
    else:
        sys.exit(0 if check([a.doc] if a.doc else list(seg.documents())) else 1)
