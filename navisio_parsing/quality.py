"""Quality scorecard without a gold file, and agreement between two outputs of the same PDF.

Everything here works on the output JSON (plus the PDF's raw text layer when given): no SLM,
no hand labels. It catches failures (lost or invented text, incoherent numbering, leftover
headers/footers, broken tables, a glossary that leaks), not whether a type is "right":
that needs the gold set (evaluate.py) or the agreement between two systems (agreement()).

Each metric is a number in 0..1 (or a count/time) with a limit from the `quality` group of
config/common.yaml; `status` is "ok", "warn" (limit crossed) or "n/a" (not computable).
"""
from __future__ import annotations

import json
import re
from collections import Counter, defaultdict
from pathlib import Path

from rapidfuzz import fuzz, process

from .evaluate import _kendall

SCHEMA = Path(__file__).resolve().parent.parent / "schema" / "parsed_document.schema.json"

# metric -> (direction, config key of its limit); "min": warn below, "max": warn above
LIMITS = {
    "schema_valid": ("min", None),
    "text_kept": ("min", "min_text_kept"),
    "verbatim_rate": ("min", "min_verbatim"),
    "clause_sequence_ok": ("min", "min_clause_sequence"),
    "headings_uncertain_share": ("max", "max_uncertain_headings"),
    "definitions_suspect_share": ("max", "max_suspect_definitions"),
    "margin_residue_share": ("max", "max_margin_residue"),
    "table_empty_cell_share": ("max", "max_empty_cells"),
}


def _norm(s: str) -> str:
    """Letters and digits only, lower case: what must survive any whitespace/hyphen fix."""
    return re.sub(r"[\W_]+", "", (s or "").lower())


def _text(b: dict) -> str:
    return ((b.get("term") or "") + " " + (b.get("text") or "")).strip()


def _share(num: int, den: int):
    return round(num / den, 4) if den else None


# --------------------------------------------------------------------------- #
# Individual checks: each returns (value, details)
# --------------------------------------------------------------------------- #
def _schema_valid(doc: dict):
    import jsonschema
    try:
        jsonschema.validate(doc, json.loads(SCHEMA.read_text(encoding="utf-8")))
        return 1.0, {}
    except jsonschema.ValidationError as e:
        return 0.0, {"error": e.message[:200], "path": list(e.absolute_path)[:6]}


def _verbatim(blocks: list[dict], raw_pages: dict[int, str], limit: int):
    """Share of blocks whose text (letters and digits only) is found in the raw text of its pages."""
    raw = {p: _norm(t) for p, t in raw_pages.items()}
    total, bad = 0, []
    for b in blocks:
        if b["type"] == "table":
            continue
        # a definition is checked as term and text apart: in a two-column glossary they are not adjacent
        for t in ([_norm(b.get("term")), _norm(b.get("text"))] if b["type"] == "definition" else [_norm(_text(b))]):
            if not t:
                continue
            total += 1
            pages = [p["page"] for p in b["prov"]]
            pool = "".join(raw.get(q, "") for q in dict.fromkeys(pages))
            # a block merged from several parts (columns, page break) has headers/footers between them in
            # the raw text: its 40-character pieces must be found, except one per junction (it straddles it)
            pieces = [t[i:i + 40] for i in range(0, len(t), 40)] if len(b["prov"]) > 1 else [t]
            if sum(x not in pool for x in pieces) > len(b["prov"]) - 1:
                bad.append({"id": b["id"], "pages": pages, "text": _text(b)[:80]})
    return _share(total - len(bad), total), {"not_found": bad[:limit], "n_not_found": len(bad)}


def _next_clause(prev: tuple, cur: tuple) -> bool:
    """cur follows prev: first child (1.2 -> 1.2.1), next sibling (1.2 -> 1.3) or the next sibling of an
    ancestor, possibly followed by first children (1.22 -> 2.1, 5.9.2 -> 6.1)."""
    for k in range(len(prev), 0, -1):
        head = prev[:k - 1] + (prev[k - 1] + 1,)
        if cur[:k] == head and all(x == 1 for x in cur[k:]):
            return True
    return cur[:len(prev)] == prev and all(x == 1 for x in cur[len(prev):]) and len(cur) > len(prev)


def _clause_sequence(blocks: list[dict], limit: int):
    seq = []
    for b in blocks:
        h = b.get("heading_hint") or {}
        if b["type"] == "heading" and h.get("marker") == "clause" and re.fullmatch(r"\d+(\.\d+)*", h.get("number") or ""):
            seq.append((tuple(int(x) for x in h["number"].split(".")), b["prov"][0]["page"], b["id"]))
    bad = [{"page": c[1], "id": c[2], "after": ".".join(map(str, a[0])), "found": ".".join(map(str, c[0]))}
           for a, c in zip(seq, seq[1:]) if not _next_clause(a[0], c[0])]
    return _share(len(seq) - 1 - len(bad), len(seq) - 1) if len(seq) > 1 else None, \
        {"n_clauses": len(seq), "out_of_sequence": bad[:limit], "n_out_of_sequence": len(bad)}


def _uncertain_headings(blocks: list[dict]):
    heads = [b for b in blocks if b["type"] == "heading"]
    unc = [b for b in heads if "heading_style" in b.get("flags", [])]   # found only by font/bold
    return _share(len(unc), len(heads)), {"n_headings": len(heads), "n_style_only": len(unc)}


def _suspect_definitions(blocks: list[dict], limit: int):
    """A glossary that leaked into worked examples shows repeated terms and numeric "definitions"."""
    defs = [b for b in blocks if b["type"] == "definition"]
    seen = Counter(_norm(b["term"]) for b in defs if b.get("term"))
    sus = []
    for b in defs:
        words = re.findall(r"[^\W\d_]{3,}", b.get("text") or "")
        why = ("repeated term" if seen[_norm(b.get("term") or "")] > 1 else
               "no words in the definition" if len(words) < 2 else None)
        if why:
            sus.append({"id": b["id"], "page": b["prov"][0]["page"], "term": b.get("term"), "why": why})
    by_page = Counter(b["prov"][0]["page"] for b in defs)
    return _share(len(sus), len(defs)), {"n_definitions": len(defs), "n_suspect": len(sus),
                                         "suspect": sus[:limit], "definitions_per_page": dict(sorted(by_page.items()))}


def _margin_residue(blocks: list[dict], min_repeat: int, limit: int):
    """Margin text that was kept because it differs from page to page, but repeats once digits are
    ignored ("3 di 52 modello ..."), is a footer/header the rules missed. Headings are not counted."""
    kept = [b for b in blocks if "margin_candidate" in b.get("flags", [])]
    groups = defaultdict(list)
    for b in kept:
        if b["type"] != "heading":
            groups[re.sub(r"\d+", "#", re.sub(r"\s+", " ", b["text"]).strip().lower())].append(b)
    rep = {k: v for k, v in groups.items() if "#" in k and len(v) >= min_repeat}
    n_rep = sum(len(v) for v in rep.values())
    top = sorted(rep.items(), key=lambda kv: -len(kv[1]))[:limit]
    return _share(n_rep, len(blocks)), {
        "n_margin_kept": len(kept), "n_repeated": n_rep,
        "repeated_patterns": [{"pattern": k[:100], "count": len(v), "example_page": v[0]["prov"][0]["page"]}
                              for k, v in top]}


def _tables(blocks: list[dict], limit: int):
    cells = empty = 0
    bad = []
    for b in blocks:
        if b["type"] != "table" or not b.get("rows"):
            continue
        n = sum(len(r) for r in b["rows"])
        e = sum(1 for r in b["rows"] for c in r if not c.strip())
        cells, empty = cells + n, empty + e
        if n and e / n > 0.5:
            bad.append({"id": b["id"], "page": b["prov"][0]["page"], "empty_share": round(e / n, 2)})
    return _share(empty, cells), {"n_tables": sum(b["type"] == "table" for b in blocks),
                                  "mostly_empty_tables": bad[:limit]}


# --------------------------------------------------------------------------- #
def quality(doc: dict, raw_pages: dict[int, str] | None = None, qc: dict | None = None) -> dict:
    """Scorecard of one output. `raw_pages` (page -> raw text) enables the verbatim check."""
    qc = qc or {}
    limit = qc.get("details_limit", 20)
    blocks, rep = doc["blocks"], doc.get("report", {})
    m, det = {}, {}

    m["schema_valid"], det["schema_valid"] = _schema_valid(doc)
    pc = rep.get("page_check") or {}
    m["text_kept"], det["text_kept"] = pc.get("text_kept"), {"pages_below_threshold": pc.get("pages_below_threshold", [])}
    if raw_pages:
        m["verbatim_rate"], det["verbatim_rate"] = _verbatim(blocks, raw_pages, limit)
    else:
        m["verbatim_rate"], det["verbatim_rate"] = None, {"note": "needs the PDF"}
    m["clause_sequence_ok"], det["clause_sequence_ok"] = _clause_sequence(blocks, limit)
    m["headings_uncertain_share"], det["headings_uncertain_share"] = _uncertain_headings(blocks)
    m["definitions_suspect_share"], det["definitions_suspect_share"] = _suspect_definitions(blocks, limit)
    m["margin_residue_share"], det["margin_residue_share"] = _margin_residue(
        blocks, qc.get("margin_residue_min_repeat", 3), limit)
    m["table_empty_cell_share"], det["table_empty_cell_share"] = _tables(blocks, limit)

    # cost and SLM behaviour (informative: no limit)
    slm = rep.get("slm") or {}
    m["sec_per_page"] = rep.get("seconds_per_page")
    m["slm_blocks_sent_share"] = _share(slm.get("blocks_sent", 0), len(blocks)) if slm else None
    for k in ("calls", "text_rejected", "term_rejected", "invalid_json", "missing_ids", "estimated_cost"):
        m[f"slm_{k}"] = slm.get(k) if slm else None

    status = {}
    for name, (direction, key) in LIMITS.items():
        v, lim = m.get(name), (qc.get(key) if key else 1.0)
        if v is None or lim is None:
            status[name] = "n/a"
        else:
            status[name] = "warn" if (v < lim if direction == "min" else v > lim) else "ok"
    return {"doc_id": doc.get("doc_id"), "parser": doc.get("parser"), "mode": doc.get("mode"),
            "carrier": doc.get("carrier"), "metrics": m, "status": status, "details": det,
            "warnings": [k for k, s in status.items() if s == "warn"]}


def format_scorecard(q: dict) -> str:
    """Plain-text table of a scorecard."""
    lines = [f"{q['doc_id']}  parser={q['parser']} mode={q['mode']} carrier={q['carrier']}"]
    for name in LIMITS:
        v = q["metrics"].get(name)
        lines.append(f"  {name:28s} {'-' if v is None else v:>8}  {q['status'][name]}")
    cost = {k: v for k, v in q["metrics"].items() if k not in LIMITS and v is not None}
    if cost:
        lines.append("  info: " + ", ".join(f"{k}={v}" for k, v in cost.items()))
    return "\n".join(lines)


# --------------------------------------------------------------------------- #
# Agreement between two outputs of the same PDF
# --------------------------------------------------------------------------- #
def _align(A: list[dict], B: list[dict], min_score: float) -> list[tuple[int, int]]:
    """Pairs (i, j) of blocks with the same text: exact key first, then fuzzy on a shared page."""
    key = lambda b: _norm(_text(b) if b["type"] != "table" else " ".join(" ".join(r) for r in b.get("rows") or []))
    by_key = defaultdict(list)
    for j, b in enumerate(B):
        by_key[key(b)].append(j)
    pairs, used, rest = [], set(), []
    for i, a in enumerate(A):
        js = [j for j in by_key.get(key(a), []) if j not in used]
        if js and key(a):
            pairs.append((i, js[0]))
            used.add(js[0])
        else:
            rest.append(i)
    by_page = defaultdict(list)
    for j, b in enumerate(B):
        if j not in used:
            for p in {x["page"] for x in b["prov"]}:
                by_page[p].append(j)
    for i in rest:
        ka = key(A[i])
        cand = {j for p in {x["page"] for x in A[i]["prov"]} for j in by_page.get(p, []) if j not in used}
        if not ka or not cand:
            continue
        hit = process.extractOne(ka, {j: key(B[j]) for j in cand}, scorer=fuzz.ratio, score_cutoff=min_score)
        if hit:
            pairs.append((i, hit[2]))
            used.add(hit[2])
    return sorted(pairs)


def label(doc: dict) -> str:
    """Short name of a system: mode and, for an SLM run, its model."""
    model = (doc.get("report", {}).get("slm") or {}).get("model")
    return f"{doc.get('mode')}:{model}" if model else str(doc.get("mode"))


def votes(base: dict, others: list[dict], qc: dict | None = None, min_votes: int = 1) -> list[dict]:
    """For each block of `base`, the type every other system gives to the same block ("(gone)" if it has none).
    A block is in disagreement when at least `min_votes` systems differ from base. Used to pick what to label."""
    qc = qc or {}
    out = [{"types": {}, "disagree": False} for _ in base["blocks"]]
    for o in others:
        matched = dict(_align(base["blocks"], o["blocks"], qc.get("agreement_min_score", 90)))
        name = label(o)
        for i, b in enumerate(base["blocks"]):
            t = o["blocks"][matched[i]]["type"] if i in matched else "(gone)"
            out[i]["types"][name] = t
    for b, v in zip(base["blocks"], out):
        v["disagree"] = sum(t != b["type"] for t in v["types"].values()) >= min_votes
    return out


def agreement(a: dict, b: dict, qc: dict | None = None) -> dict:
    """How much two systems agree on the same PDF: coverage of each other's blocks, types, headings,
    definitions and order. The blocks they disagree on are the best candidates to label by hand."""
    qc = qc or {}
    A, B = a["blocks"], b["blocks"]
    pairs = _align(A, B, qc.get("agreement_min_score", 90))
    n = len(pairs)
    same_type = [(i, j) for i, j in pairs if A[i]["type"] == B[j]["type"]]
    head = lambda blk: blk["type"] == "heading"
    h_both = sum(1 for i, j in pairs if head(A[i]) and head(B[j]))
    h_any = sum(1 for i, j in pairs if head(A[i]) or head(B[j]))
    d_both = sum(1 for i, j in pairs if A[i]["type"] == B[j]["type"] == "definition"
                 and _norm(A[i].get("term")) == _norm(B[j].get("term")))
    d_any = sum(1 for i, j in pairs if "definition" in (A[i]["type"], B[j]["type"]))
    tau = _kendall([j for _, j in pairs])
    prec, rec = _share(n, len(A)), _share(n, len(B))
    limit = qc.get("details_limit", 20)
    diff = [{"page": A[i]["prov"][0]["page"], "text": _text(A[i])[:70], "type_a": A[i]["type"],
             "type_b": B[j]["type"]} for i, j in pairs if A[i]["type"] != B[j]["type"]]
    in_a, in_b = {i for i, _ in pairs}, {j for _, j in pairs}
    metrics = {
        "block_overlap_f1": round(2 * prec * rec / (prec + rec), 4) if prec and rec else 0.0,
        "type_agreement": _share(len(same_type), n),
        "heading_agreement": _share(h_both, h_any),
        "definition_agreement": _share(d_both, d_any),
        "order_agreement": None if tau is None else round((tau + 1) / 2, 4),
    }
    return {"a": f"{a.get('parser')}/{a.get('mode')}", "b": f"{b.get('parser')}/{b.get('mode')}",
            "n_a": len(A), "n_b": len(B), "n_matched": n, "metrics": metrics,
            "disagreements": diff[:limit], "n_disagreements": len(diff),
            "only_in_a": [_text(A[i])[:70] for i in range(len(A)) if i not in in_a][:limit],
            "only_in_b": [_text(B[j])[:70] for j in range(len(B)) if j not in in_b][:limit]}
