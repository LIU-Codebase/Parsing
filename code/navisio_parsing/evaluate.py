"""Compare a parsed document with a hand-corrected gold file (same JSON format).

Only the pages present in the gold file are scored, so you can annotate a few
hard pages per document. Metrics:
- text_similarity     : 1 - normalised edit distance of the full page text
- block P / R / F1    : output blocks matched to gold blocks by text similarity
- type_accuracy       : on matched blocks
- heading P / R / F1  : is it a heading? + marker / number accuracy
- order_adjacent      : share of consecutive gold blocks kept in the same order
- order_kendall_tau   : rank correlation of the matched blocks' order
- merge_accuracy      : matched blocks spanning the same pages as in the gold
- definition P / R / F1 : is it a definition (glossary entry)? (None if neither side has any)
- term_accuracy       : on matched definitions, same term after whitespace/case normalisation
- table_shape / table_cell_accuracy
- <label>_precision / _recall / _f1 for key_value, example, notice, toc_entry, form_field, formula; key_accuracy;
  children_precision / _recall: parent -> child links (definition -> notice / formula / example) on matched blocks
  (only when the gold has these labels; otherwise the output is compared through legacy_view)
"""
from __future__ import annotations

import json
import re
from pathlib import Path

from rapidfuzz import fuzz
from rapidfuzz.distance import Levenshtein


def _norm(s: str) -> str:
    return re.sub(r"\s+", " ", (s or "").lower()).strip()


def _btext(b: dict) -> str:
    if b.get("rows"):
        return " | ".join(" ".join(r) for r in b["rows"])
    return b.get("text", "")


def _pages(b: dict) -> set[int]:
    return {p["page"] for p in b.get("prov", [])}


def _prf(tp, n_pred, n_gold):
    p = tp / n_pred if n_pred else 0.0
    r = tp / n_gold if n_gold else 0.0
    return p, r, (2 * p * r / (p + r) if p + r else 0.0)


def _kendall(seq: list[int]) -> float | None:
    n = len(seq)
    if n < 2:
        return None
    conc = disc = 0
    for i in range(n):
        for j in range(i + 1, n):
            conc += seq[i] < seq[j]
            disc += seq[i] > seq[j]
    return (conc - disc) / (conc + disc) if conc + disc else None


_STRUCTURE = {"key_value", "example", "notice", "toc_entry", "form_field", "formula"}


def legacy_view(doc: dict) -> dict:
    """The output as a gold file without the structure types sees it: key_value -> heading (key) + text (value),
    toc_entry -> list_item, form_field / notice / formula -> text, example -> heading when a one-line title, else text."""
    blocks = []
    for b in doc["blocks"]:
        t = b["type"]
        if t == "key_value":
            blocks += [{**b, "type": "heading", "text": b.get("key", ""), "heading_hint": {"marker": "other", "number": None}},
                       {**b, "type": "text"}]
            continue
        if t in _STRUCTURE:
            title = t == "example" and "\n" not in b["text"].strip() and len(b["text"]) <= 80
            t = {"toc_entry": "list_item"}.get(t, "heading" if title else "text")
        blocks.append({**b, "type": t})
    return {**doc, "blocks": blocks}


def evaluate(pred: dict, gold: dict, match_threshold: float = 80.0) -> dict:
    if not any(b["type"] in _STRUCTURE for b in gold["blocks"]):   # gold written before the structure types
        pred = legacy_view(pred)
    gold_pages = {p for b in gold["blocks"] for p in _pages(b)}
    G = [b for b in gold["blocks"]]
    P = [b for b in pred["blocks"] if _pages(b) & gold_pages]

    # greedy one-to-one matching, best scores first
    cands = []
    for gi, g in enumerate(G):
        gt = _norm(_btext(g))
        for pi, p in enumerate(P):
            if g.get("type") == "table" and p.get("type") != "table":
                continue
            s = fuzz.ratio(gt, _norm(_btext(p)))
            if s >= match_threshold:
                cands.append((s, gi, pi))
    cands.sort(reverse=True)
    g2p, used = {}, set()
    for s, gi, pi in cands:
        if gi not in g2p and pi not in used:
            g2p[gi] = pi
            used.add(pi)

    tp = len(g2p)
    bp, br, bf = _prf(tp, len(P), len(G))

    # text similarity per page (order-sensitive)
    sims = []
    for page in sorted(gold_pages):
        gt = _norm(" ".join(_btext(b) for b in G if min(_pages(b)) == page))
        pt = _norm(" ".join(_btext(b) for b in P if min(_pages(b)) == page))
        sims.append(1 - Levenshtein.normalized_distance(gt, pt))

    # types and headings
    type_ok = sum(G[g]["type"] == P[p]["type"] for g, p in g2p.items())
    gold_h = {i for i, b in enumerate(G) if b["type"] == "heading"}
    pred_h = {i for i, b in enumerate(P) if b["type"] == "heading"}
    h_tp = sum(1 for g in gold_h if g in g2p and g2p[g] in pred_h)
    hp, hr, hf = _prf(h_tp, len(pred_h), len(gold_h))
    marker_ok = number_ok = n_h = 0
    for g in gold_h:
        if g in g2p and g2p[g] in pred_h:
            gh = G[g].get("heading_hint") or {}
            ph = P[g2p[g]].get("heading_hint") or {}
            n_h += 1
            marker_ok += gh.get("marker") == ph.get("marker")
            number_ok += str(gh.get("number")) == str(ph.get("number"))

    # definitions (glossary entries) and their terms
    gold_d = {i for i, b in enumerate(G) if b["type"] == "definition"}
    pred_d = {i for i, b in enumerate(P) if b["type"] == "definition"}
    d_hit = [g for g in gold_d if g in g2p and g2p[g] in pred_d]
    if gold_d or pred_d:
        dp, dr, df = _prf(len(d_hit), len(pred_d), len(gold_d))
    else:
        dp = dr = df = None
    term_ok = sum(_norm(G[g].get("term")) == _norm(P[g2p[g]].get("term")) for g in d_hit)

    # reading order
    order = [g2p[g] for g in sorted(g2p)]
    adj_pairs = [(g, g + 1) for g in range(len(G) - 1) if g in g2p and g + 1 in g2p]
    adj_ok = sum(g2p[a] < g2p[b] for a, b in adj_pairs)

    # merges across pages/columns
    merge_ok = sum(_pages(G[g]) == _pages(P[p]) for g, p in g2p.items())

    # tables
    t_pairs = [(G[g], P[p]) for g, p in g2p.items() if G[g]["type"] == "table" and P[p].get("rows")]
    shape_ok = cells_ok = cells = 0
    for g, p in t_pairs:
        gr, pr = g["rows"], p["rows"]
        shape_ok += (len(gr) == len(pr) and all(len(a) == len(b) for a, b in zip(gr, pr)))
        for i, row in enumerate(gr):
            for j, cell in enumerate(row):
                cells += 1
                if i < len(pr) and j < len(pr[i]) and _norm(pr[i][j]) == _norm(cell):
                    cells_ok += 1

    # structure labels (only when the gold has them): is it a key_value / toc_entry / ...? and the key of key_value
    structure = {}
    if any(b["type"] in _STRUCTURE for b in G):
        for t in sorted(_STRUCTURE):
            gt = {i for i, b in enumerate(G) if b["type"] == t}
            pt = {i for i, b in enumerate(P) if b["type"] == t}
            hit = [g for g in gt if g in g2p and g2p[g] in pt]
            prf = _prf(len(hit), len(pt), len(gt)) if gt or pt else (None, None, None)
            structure.update({f"{t}_precision": prf[0], f"{t}_recall": prf[1], f"{t}_f1": prf[2]})
            if t == "key_value":
                ok = sum(_norm(G[g].get("key")) == _norm(P[g2p[g]].get("key")) for g in hit)
                structure["key_accuracy"] = ok / len(hit) if hit else None
        # parent -> child links (gold: indices in its block list; output: block ids), on matched blocks
        pid = {b.get("id"): i for i, b in enumerate(P)}
        gl = {(g, c) for g, b in enumerate(G) for c in b.get("children", [])}
        pl = {(i, pid[c]) for i, b in enumerate(P) for c in b.get("children", []) if c in pid}
        p2g = {p: g for g, p in g2p.items()}
        gl_m = {(g, c) for g, c in gl if g in g2p and c in g2p}
        pl_m = {(a, c) for a, c in pl if a in p2g and c in p2g}
        hit = sum((g2p[g], g2p[c]) in pl for g, c in gl_m)
        if gl:
            structure["children_recall"] = hit / len(gl)
            structure["children_precision"] = (sum((p2g[a], p2g[c]) in gl for a, c in pl_m) / len(pl_m)) if pl_m else None

    r = lambda x: round(x, 4) if isinstance(x, float) else x
    return {k: r(v) for k, v in {**structure,
        "gold_pages": sorted(gold_pages), "gold_blocks": len(G), "pred_blocks": len(P), "matched": tp,
        "text_similarity": sum(sims) / len(sims) if sims else None,
        "block_precision": bp, "block_recall": br, "block_f1": bf,
        "type_accuracy": type_ok / tp if tp else None,
        "heading_precision": hp, "heading_recall": hr, "heading_f1": hf,
        "heading_marker_accuracy": marker_ok / n_h if n_h else None,
        "heading_number_accuracy": number_ok / n_h if n_h else None,
        "definition_precision": dp, "definition_recall": dr, "definition_f1": df,
        "term_accuracy": term_ok / len(d_hit) if d_hit else None,
        "order_adjacent": adj_ok / len(adj_pairs) if adj_pairs else None,
        "order_kendall_tau": _kendall(order),
        "merge_accuracy": merge_ok / tp if tp else None,
        "tables_matched": len(t_pairs),
        "table_shape_accuracy": shape_ok / len(t_pairs) if t_pairs else None,
        "table_cell_accuracy": cells_ok / cells if cells else None,
    }.items()}


def evaluate_files(pred_path: str | Path, gold_path: str | Path) -> dict:
    pred = json.loads(Path(pred_path).read_text(encoding="utf-8"))
    gold = json.loads(Path(gold_path).read_text(encoding="utf-8"))
    return evaluate(pred, gold)
