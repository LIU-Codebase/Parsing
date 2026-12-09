"""Measure segment_auto outputs against the segmentation silver set (silver/README.md).

    ../.venv/bin/python silver_bench.py <outputs folder> [--split dev|test|all] [-o report.json]

<outputs folder> holds one folder per PDF (named after the PDF, as main.py and segment_auto.py write them) (or the silver key),
at any depth, with segmentation/segments.json or segments.json inside. Only the gold pages are measured.
"""
import argparse
import json
import re
import sys
import unicodedata
from difflib import SequenceMatcher
from pathlib import Path

HERE = Path(__file__).resolve().parent
SILVER = HERE / "silver"
STRUCTURE = ("part", "group", "article", "clause")
TYPES = STRUCTURE + ("definition", "table")
MATCH = 0.85                        # title similarity needed for a match
PREFIX = 8                          # shortest label accepted as the start of a longer title


def norm(s):
    s = unicodedata.normalize("NFKD", s or "").lower()
    return " ".join(re.sub(r"[^\w]+", " ", s).split())


NUM_HEAD = re.compile(r"^(?:art(?:icolo)?\s*)?(?:[a-z]{1,6}\s*)?\d+(?:\s\d+)*\s*")   # "art 14", "nc 1", "rcl 2 1", "1 2"


def similarity(gold, pred):
    """Title agreement in [0, 1]: the predicted label may run longer than the gold title (title + start of the
    text), stop at the first line of a longer one, and lack the leading number."""
    g, p = norm(gold), norm(pred)
    if not g or not p:
        return 0.0
    best = 0.0
    for a, b in ((g, p), (NUM_HEAD.sub("", g), NUM_HEAD.sub("", p))):
        if a and b:
            best = max(best, SequenceMatcher(None, a, b[:len(a) + 3]).ratio(), SequenceMatcher(None, a, b).ratio())
    if len(p) >= PREFIX:            # a label cut at the first line of a longer title ("SEZIONE I" + next line)
        best = max(best, SequenceMatcher(None, p, g[:len(p) + 2]).ratio())
    return best


def number(s):
    """The unit number without its prefix: "Art. 14" -> "14", "NC. 1" -> "1", "RCL. 2.1" -> "2.1", "A.1" -> "a.1"."""
    s = norm(s)
    s = re.sub(r"^(?:art(?:icolo)?|[a-z]{2,6})\s+(?=\d)", "", s)
    return s.replace(" ", ".") or None


def role(seg):
    return "definition" if seg.get("type") == "definition" else seg.get("role")


def find_segments(folder, pdf, doc):
    """segments.json of a document: its folder is named after the PDF or the silver key (main.py writes the PDF stem,
    parsing runs write normalised names), at any depth (sets: known/, unseen/ ...)."""
    names = {Path(pdf).stem, doc}
    for cand in sorted(folder.rglob("segments.json")):
        d = cand.parent.parent if cand.parent.name == "segmentation" else cand.parent
        if d.name in names:
            data = json.loads(cand.read_text(encoding="utf-8"))
            report = cand.parent / "report.json"
            state = json.loads(report.read_text(encoding="utf-8")).get("state") if report.exists() else None
            return (data["segments"] if isinstance(data, dict) else data), state
    return None, None


def match(gold_units, segs):
    """Greedy one-to-one: best title similarity first, same start page only."""
    pairs = []
    for g in gold_units:
        for s in segs:
            if s.get("page") != g["page"]:
                continue
            title = g["title"] or ""
            score = max(similarity(title, s.get("label") or ""), similarity(title, (s.get("text") or "")[:len(title) + 40]))
            if g["type"] == "table" and role(s) == "table":
                score = max(score, MATCH)     # segments name tables by block id: any table starting on its page
            if score >= MATCH:              # the type only breaks ties: a wrong type is a type error, not a miss
                pairs.append((score + (0.05 if role(s) == g["type"] else 0), g["id"], s["id"]))
    used_g, used_s, out = set(), set(), {}
    for score, gid, sid in sorted(pairs, reverse=True):
        if gid not in used_g and sid not in used_s:
            used_g.add(gid), used_s.add(sid)
            out[gid] = sid
    return out


def measure(gold, segs):
    pages = set(gold["pages"])
    units = [u for u in gold["units"] if u["type"] in TYPES]
    segs = [s for s in segs if s.get("page") in pages and role(s) in TYPES and s.get("type") != "preamble"]
    by_id = {s["id"]: s for s in segs}
    pairs = match(units, segs)
    context = {c["id"]: c for c in gold.get("context", [])}
    gold_of = {sid: gid for gid, sid in pairs.items()}
    counts = {t: dict(gold=0, pred=0, tp=0) for t in TYPES + ("boundary",)}
    num = dict(n=0, ok=0)
    par = dict(n=0, ok=0)
    misses, extra, wrong_type = [], [], []
    for u in units:
        counts[u["type"]]["gold"] += 1
        if u["type"] in STRUCTURE:
            counts["boundary"]["gold"] += 1
        sid = pairs.get(u["id"])
        if sid is None:
            misses.append(f"p{u['page']} {u['type']} {u['title']!r}")
            continue
        s = by_id[sid]
        if role(s) == u["type"]:
            counts[u["type"]]["tp"] += 1
        else:
            wrong_type.append(f"p{u['page']} {u['type']} as {role(s)} {u['title']!r}")
        if u["type"] in STRUCTURE and role(s) in STRUCTURE:
            counts["boundary"]["tp"] += 1
        if u["type"] in ("article", "clause") and u["number"]:
            num["n"] += 1
            num["ok"] += number(u["number"]) == number(s.get("number") or "")
        # parent: the predicted parent must be the match of the gold parent (or, for a context parent, carry its title)
        par["n"] += 1
        p = s.get("parent")
        if u["parent"] is None:
            par["ok"] += p is None or (p not in by_id and p not in gold_of)
        elif u["parent"] in context:
            ps = next((x for x in segs if x["id"] == p), None)
            par["ok"] += bool(p) and (ps is None or similarity(context[u["parent"]]["title"], ps.get("label") or "") >= MATCH)
        else:
            par["ok"] += p is not None and pairs.get(u["parent"]) == p
    for s in segs:
        r = role(s)
        counts[r]["pred"] += 1
        if r in STRUCTURE:
            counts["boundary"]["pred"] += 1
        if s["id"] not in gold_of:
            extra.append(f"p{s.get('page')} {r} {(s.get('label') or '')[:70]!r}")
    return dict(counts=counts, number=num, parent=par, missed=misses, extra=extra, wrong_type=wrong_type)


def prf(c):
    p = c["tp"] / c["pred"] if c["pred"] else None
    r = c["tp"] / c["gold"] if c["gold"] else None
    f = 2 * p * r / (p + r) if p and r else (0.0 if c["gold"] else None)   # nothing found of a gold type: 0
    return p, r, f


def fmt(x):
    return "  -  " if x is None else f"{x:.3f}"


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("outputs", type=Path)
    ap.add_argument("--split", default="dev", choices=["dev", "test", "all"])
    ap.add_argument("-o", "--output", type=Path)
    args = ap.parse_args()
    import yaml
    docs = yaml.safe_load((SILVER / "pages.yaml").read_text(encoding="utf-8"))["documents"]
    report, total = {}, {t: dict(gold=0, pred=0, tp=0) for t in TYPES + ("boundary",)}
    tnum, tpar = dict(n=0, ok=0), dict(n=0, ok=0)
    for doc, d in docs.items():
        gold_file = SILVER / "gold" / f"{doc}.json"
        if args.split != "all" and d["split"] != args.split or not gold_file.exists():
            continue
        segs, state = find_segments(args.outputs, d["pdf"], doc)
        if segs is None:
            print(f"{doc}: no segments.json under {args.outputs}", file=sys.stderr)
            continue
        r = measure(json.loads(gold_file.read_text(encoding="utf-8")), segs)
        r["state"] = state
        report[doc] = r
        for t, c in r["counts"].items():
            for k in c:
                total[t][k] += c[k]
        for k in ("n", "ok"):
            tnum[k] += r["number"][k]
            tpar[k] += r["parent"][k]
        p, rc, f = prf(r["counts"]["article"])
        print(f"{doc:32} state={state or '-':9} article F1 {fmt(f)}  boundary F1 {fmt(prf(r['counts']['boundary'])[2])}  "
              f"definition F1 {fmt(prf(r['counts']['definition'])[2])}  missed {len(r['missed'])}  extra {len(r['extra'])}  wrong type {len(r['wrong_type'])}")
    print(f"\n{'type':11} {'gold':>5} {'pred':>5} {'tp':>5}   P      R      F1")
    for t, c in total.items():
        p, r, f = prf(c)
        print(f"{t:11} {c['gold']:5} {c['pred']:5} {c['tp']:5}   {fmt(p)}  {fmt(r)}  {fmt(f)}")
    print(f"number accuracy {fmt(tnum['ok'] / tnum['n'] if tnum['n'] else None)} ({tnum['n']})   "
          f"parent accuracy {fmt(tpar['ok'] / tpar['n'] if tpar['n'] else None)} ({tpar['n']})")
    if args.output:
        args.output.write_text(json.dumps(dict(total=total, number=tnum, parent=tpar, documents=report),
                                          ensure_ascii=False, indent=1), encoding="utf-8")


if __name__ == "__main__":
    main()
