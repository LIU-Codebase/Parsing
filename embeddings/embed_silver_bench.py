"""Measure main.py outputs against the embeddings silver set (silver/README.md).

    python embed_silver_bench.py <folder of main.py outputs> [--split dev|test|all] [-o report.json]

Labels: each gold article/clause matched to a segment (same matching as ../segmentation/silver_bench.py) is
compared with the segment's label: strict = the gold primary label, loose = the primary or the secondary.
Retrieval: the questions go through the knowledge base's own search (kb.KnowledgeBase.search) on a temporary
database built from the outputs; a question is answered when one of its answer units' segments is in the top k.
  in the document  search filtered on the question's PDF (the main measure)
  over all         search over every PDF of the folder
An answer unit the segmentation did not produce (no matching segment) makes its question unanswerable: reported.
"""
import argparse
import collections
import json
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path[:0] = [str(ROOT / "segmentation"), str(ROOT / "knowledge_base"), str(HERE)]
import silver_bench as seg_bench  # noqa: E402
import silver_tools as seg_tools  # noqa: E402
from kb import KnowledgeBase, build  # noqa: E402

SILVER = HERE / "silver"
K = 5
DEMOTE = ()                              # segment types ranked last by the search (--demote)


def load(doc):
    gold = json.loads((ROOT / "segmentation" / "silver" / "gold" / f"{doc}.json").read_text(encoding="utf-8"))
    labels = json.loads((SILVER / "labels" / f"{doc}.json").read_text(encoding="utf-8"))
    questions = json.loads((SILVER / "questions" / f"{doc}.json").read_text(encoding="utf-8"))
    return gold, labels, questions


def doc_folder(folder, pdf, doc):
    for cand in sorted(folder.rglob("document.json")):
        if cand.parent.name in (Path(pdf).stem, doc):
            return cand.parent
    return None


def measure_doc(kb, folder, doc, info):
    gold, labels, questions = load(doc)
    out_dir = doc_folder(folder, info["pdf"], doc)
    if out_dir is None:
        return None
    segs = json.loads((out_dir / "segmentation" / "segments.json").read_text(encoding="utf-8"))
    pred_labels = {s["id"]: s["label"] for s in json.loads((out_dir / "embedding" / "segment_labels.json").read_text(encoding="utf-8"))}
    m = seg_bench.match(gold["units"], segs)
    lab = dict(units=0, matched=0, strict=0, loose=0, confusion=collections.Counter(), wrong=[])
    for uid, gl in labels.items():
        lab["units"] += 1
        sid = m.get(uid)
        if sid is None or sid not in pred_labels:
            continue
        lab["matched"] += 1
        p = pred_labels[sid]
        lab["strict"] += p == gl[0]
        lab["loose"] += p in gl
        lab["confusion"][(gl[0], p)] += 1
        if p not in gl:
            lab["wrong"].append(f"{uid}: gold {'/'.join(gl)}, predicted {p}")
    ret = dict(questions=len(questions), unanswerable=0, doc_hits=0, all_hits=0, misses=[])
    for q in questions:
        targets = {m[a] for a in q["answers"] if a in m}
        if not targets:
            ret["unanswerable"] += 1
            ret["misses"].append(f"{q['id']} (no segment for {q['answers']}): {q['question']}")
            continue
        in_doc = [h["segment_id"] for h in kb.search(q["question"], K, document=out_dir.name, demote=DEMOTE)]
        over_all = [h["segment_id"] for h in kb.search(q["question"], K, demote=DEMOTE)]
        ret["doc_hits"] += bool(targets & set(in_doc))
        ret["all_hits"] += bool(targets & set(over_all))
        if not targets & set(in_doc):
            ret["misses"].append(f"{q['id']}: {q['question']}")
    return dict(labels=lab, retrieval=ret)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("folder", type=Path)
    ap.add_argument("--split", default="dev", choices=["dev", "test", "all"])
    ap.add_argument("-o", "--output", type=Path)
    ap.add_argument("--demote", default="", help="comma-separated segment types the search ranks last (kb.search demote)")
    a = ap.parse_args()
    global DEMOTE
    DEMOTE = tuple(t for t in a.demote.split(",") if t)
    docs = {d: i for d, i in seg_tools.documents().items() if a.split == "all" or i["split"] == a.split}
    with tempfile.TemporaryDirectory() as tmp:
        kb = KnowledgeBase(Path(tmp))
        build(kb, a.folder)                     # every document of the folder: "over all" searches all of them
        res = {d: measure_doc(kb, a.folder, d, i) for d, i in docs.items()}
        kb.close()
    tot = collections.Counter()
    conf = collections.Counter()
    for d, r in res.items():
        if r is None:
            print(f"{d:32} no output")
            continue
        L, R = r["labels"], r["retrieval"]
        conf.update(L["confusion"])
        for k in ("units", "matched", "strict", "loose"):
            tot["l_" + k] += L[k]
        for k in ("questions", "unanswerable", "doc_hits", "all_hits"):
            tot["r_" + k] += R[k]
        mt = L["matched"] or 1
        print(f"{d:32} labels strict {L['strict'] / mt:.3f} loose {L['loose'] / mt:.3f} ({L['matched']}/{L['units']} units matched)"
              f"   recall@{K} in doc {R['doc_hits'] / R['questions']:.2f} over all {R['all_hits'] / R['questions']:.2f}"
              f" ({R['unanswerable']} unanswerable)")
    mt, nq = tot["l_matched"] or 1, tot["r_questions"] or 1
    print(f"\nlabels   strict {tot['l_strict'] / mt:.3f}   loose {tot['l_loose'] / mt:.3f}   "
          f"on {tot['l_matched']} of {tot['l_units']} units (the others have no matching segment)")
    print(f"retrieval recall@{K}   in the document {tot['r_doc_hits'] / nq:.3f}   over all {tot['r_all_hits'] / nq:.3f}   "
          f"({tot['r_questions']} questions, {tot['r_unanswerable']} unanswerable: answer not segmented)")
    errors = collections.Counter({k: v for k, v in conf.items() if k[0] != k[1]})
    if errors:
        print("most frequent label errors (gold primary -> predicted): "
              + ", ".join(f"{g}->{p} {n}" for (g, p), n in errors.most_common(6)))
    if a.output:
        for r in res.values():
            if r:
                r["labels"]["confusion"] = {f"{g}->{p}": n for (g, p), n in r["labels"]["confusion"].items()}
        a.output.write_text(json.dumps(dict(totals=tot, documents=res), ensure_ascii=False, indent=1), encoding="utf-8")


if __name__ == "__main__":
    main()
