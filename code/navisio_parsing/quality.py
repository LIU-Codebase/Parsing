"""Quality scorecard without a gold file, and agreement between two outputs of the same PDF.

Everything here works on the output JSON (plus the PDF's raw text layer when given): no model,
no hand labels. It catches failures (lost or invented text, incoherent numbering, leftover
headers/footers, broken tables, a glossary that leaks), not whether a type is "right":
that needs the gold set (evaluate.py) or the agreement between two systems (agreement()).

Each metric is a number in 0..1 (or a count/time) with a limit from the `quality` group of
config/common.yaml; `status` is "ok", "warn" (limit crossed) or "n/a" (not computable).
"""
from __future__ import annotations

import json
import re
import unicodedata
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


# a list marker at the start of a line ("a.", "1)", "•") and a line holding only a bullet glyph (symbol fonts
# put "l", "n" or "q" in the text layer): neither is content, and parsers keep or drop them at will
_MARKER = re.compile(r"^\s*(?:[•·▪◦‣*\-–—]|\(?[a-zA-Z]\)|[a-zA-Z][.)]|\d{1,2}[.)]|[ivxIVX]{1,4}[.)])\s+")
_BULLET_LINE = re.compile(r"\s*[•·▪◦‣*\-–—lnqüØ§]?\s*")
# an amount ("50.000 €", "2.000,00 euro") is never a clause number
_AMOUNT = re.compile(r"^\s*\d{1,3}(?:\.\d{3})+(?:,\d+)?\s*(?:€|(?:euro|eur)\b)", re.I)
_CLAUSE_START = re.compile(r"^\s*(\d+(?:\.\d+)+)\.?(?!\d)")


def _vnorm(s: str, markers: bool = True) -> str:
    """_norm for the verbatim check: ligatures unfolded (NFKC: "ﬀ" -> "ff") and soft hyphens dropped; with
    markers, also list markers at line start and bullet-only lines."""
    s = unicodedata.normalize("NFKC", s or "").replace("\xad", "")
    if not markers:
        return _norm(s)
    return _norm("\n".join(_MARKER.sub("", l) for l in s.splitlines() if not _BULLET_LINE.fullmatch(l)))


def _ocr_only(text: str, doc_raw: str) -> bool:
    """Short text that shares nothing with the text layer of the whole document: an icon or a logo read by OCR
    ("X", "youCARe"). It cannot be checked against the layer. Text found on another page is not OCR-only (a
    block on the wrong page), and text in another script stays an error (OCR garbage)."""
    t = _vnorm(text)
    if not text.isascii() or len(t) > 40:
        return False
    return len(t) <= 2 or not any(t[i:i + 5] in doc_raw for i in range(max(1, len(t) - 4)))


def _in_image(b: dict, images: dict) -> bool:
    """The block's centre lies on a raster image of its page (a scan or a picture of text)."""
    p = b["prov"][0]
    cx, cy = (p["bbox"][0] + p["bbox"][2]) / 2, (p["bbox"][1] + p["bbox"][3]) / 2
    return any(x0 <= cx <= x1 and y0 <= cy <= y1 for x0, y0, x1, y1 in images.get(p["page"], []))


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


def _verbatim(blocks: list[dict], raw_pages: dict[int, str], limit: int, images: dict | None = None):
    """Share of blocks whose text (letters and digits only) is found in the raw text of its pages.
    Text that only OCR can read is counted apart (ocr_only), not as an error: blocks on a page with no text
    layer (a scan), on a raster image, or short text with nothing in common with the layer (icons, logos)."""
    # with and without list markers: a parser may keep a marker the layer has at line start, or drop it
    raw = {p: _vnorm(t) for p, t in raw_pages.items()}
    raw_m = {p: _vnorm(t, markers=False) for p, t in raw_pages.items()}
    doc_raw = "".join(raw.values())
    no_layer = {p for p, t in raw_pages.items() if len(t.strip()) < 50}
    total, bad, ocr = 0, [], []
    for b in blocks:
        if b["type"] == "table":
            continue
        # a definition is checked as term and text apart: in a two-column glossary they are not adjacent
        parts = [b.get("term"), b.get("text")] if b["type"] == "definition" else [_text(b)]
        for part, t in ((x, _vnorm(x)) for x in parts):
            if not t:
                continue
            pages = [p["page"] for p in b["prov"]]
            if pages[0] in no_layer:
                ocr.append({"id": b["id"], "pages": pages, "text": (part or "")[:80]})
                continue
            total += 1
            # a block merged from several parts (columns, page break) has headers/footers between them in
            # the raw text: its 40-character pieces must be found, except one per junction (it straddles it)
            def found(t, pages_raw):
                pool = "".join(pages_raw.get(q, "") for q in dict.fromkeys(pages))
                pieces = [t[i:i + 40] for i in range(0, len(t), 40)] if len(b["prov"]) > 1 else [t]
                return sum(x not in pool for x in pieces) <= len(b["prov"]) - 1
            if not (found(t, raw) or found(_vnorm(part, markers=False), raw_m)):
                # text drawn as an image over an invisible layer (Allianz) is found in the layer: only text
                # that is not found and sits on an image, or looks like an icon or a logo, is OCR-only
                if (images and _in_image(b, images)) or _ocr_only(part, doc_raw):
                    total -= 1
                    ocr.append({"id": b["id"], "pages": pages, "text": part[:80]})
                else:
                    bad.append({"id": b["id"], "pages": pages, "text": _text(b)[:80], "part": part})
    n_all = total + len(ocr)
    return _share(total - len(bad), total), {"not_found": bad[:limit], "n_not_found": len(bad),
                                             "ocr_only": ocr[:limit], "n_ocr_only": len(ocr),
                                             "ocr_only_share": _share(len(ocr), n_all)}


def _next_clause(prev: tuple, cur: tuple) -> bool:
    """cur follows prev: first child (1.2 -> 1.2.1), next sibling (1.2 -> 1.3) or the next sibling of an
    ancestor, possibly followed by first children (1.22 -> 2.1, 5.9.2 -> 6.1)."""
    for k in range(len(prev), 0, -1):
        head = prev[:k - 1] + (prev[k - 1] + 1,)
        if cur[:k] == head and all(x == 1 for x in cur[k:]):
            return True
    return cur[:len(prev)] == prev and all(x == 1 for x in cur[len(prev):]) and len(cur) > len(prev)


def _clause_sequence(blocks: list[dict], limit: int, raw_pages: dict[int, str] | None = None):
    """Clause headings must follow each other. With the PDF's text, a jump that the document makes too (the
    same two numbers one after the other at the start of lines: 7.1 -> 7.1.2, or a typo like 9.61 -> 9.6.2)
    is not an error of the output: it goes to document_gaps. An amount read as a clause number always counts."""
    seq = []
    for b in blocks:
        h = b.get("heading_hint") or {}
        if b["type"] == "heading" and h.get("marker") == "clause" and re.fullmatch(r"\d+(\.\d+)*", h.get("number") or ""):
            seq.append((tuple(int(x) for x in h["number"].split(".")), b["prov"][0]["page"], b["id"], h["number"],
                        b.get("text") or ""))
    starts = [m.group(1) for _, t in sorted((raw_pages or {}).items()) for l in t.splitlines()
              if (m := _CLAUSE_START.match(l))]
    pairs = set(zip(starts, starts[1:]))
    bad, gaps = [], []
    for a, c in zip(seq, seq[1:]):
        if _next_clause(a[0], c[0]):
            continue
        # numbers as written in the text ("50.000", not the parsed 50.0)
        item = {"page": c[1], "id": c[2], "after": a[3], "found": c[3], "after_id": a[2]}
        amount = _AMOUNT.match(a[4]) or _AMOUNT.match(c[4])
        (gaps if not amount and (a[3], c[3]) in pairs else bad).append(item)
    n = len(seq) - 1 - len(gaps)
    return _share(n - len(bad), n) if n > 0 else None, \
        {"n_clauses": len(seq), "out_of_sequence": bad[:limit], "n_out_of_sequence": len(bad),
         "document_gaps": gaps[:limit], "n_document_gaps": len(gaps)}


def _uncertain_headings(blocks: list[dict]):
    heads = [b for b in blocks if b["type"] == "heading"]
    unc = [b for b in heads if "heading_style" in b.get("flags", [])]   # found only by font/bold
    return _share(len(unc), len(heads)), {"n_headings": len(heads), "n_style_only": len(unc)}


def _suspect_definitions(blocks: list[dict], limit: int):
    """A glossary that leaked into worked examples shows repeated terms and numeric "definitions".
    A term repeated in different glossaries of the document is normal (Allianz, Sara): only a repeat inside the
    same glossary counts."""
    defs = [b for b in blocks if b["type"] == "definition"]
    seen = Counter((b.get("glossary"), _norm(b["term"])) for b in defs if b.get("term"))
    sus = []
    for b in defs:
        words = re.findall(r"[^\W\d_]{3,}", b.get("text") or "")
        why = ("repeated term" if seen[(b.get("glossary"), _norm(b.get("term") or ""))] > 1 else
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
def quality(doc: dict, raw_pages: dict[int, str] | None = None, qc: dict | None = None,
            images: dict | None = None) -> dict:
    """Scorecard of one output. `raw_pages` (page -> raw text) enables the verbatim check and tells a
    numbering gap of the document from an error; `images` (page -> raster image boxes, parsers.page_images)
    marks the text that only OCR can read."""
    qc = qc or {}
    limit = qc.get("details_limit", 20)
    blocks, rep = doc["blocks"], doc.get("report", {})
    m, det = {}, {}

    m["schema_valid"], det["schema_valid"] = _schema_valid(doc)
    pc = rep.get("page_check") or {}
    m["text_kept"], det["text_kept"] = pc.get("text_kept"), {"pages_below_threshold": pc.get("pages_below_threshold", [])}
    if raw_pages:
        m["verbatim_rate"], det["verbatim_rate"] = _verbatim(blocks, raw_pages, limit, images)
        m["ocr_only_share"] = det["verbatim_rate"]["ocr_only_share"]
    else:
        m["verbatim_rate"], det["verbatim_rate"] = None, {"note": "needs the PDF"}
    m["clause_sequence_ok"], det["clause_sequence_ok"] = _clause_sequence(blocks, limit, raw_pages)
    m["headings_uncertain_share"], det["headings_uncertain_share"] = _uncertain_headings(blocks)
    m["definitions_suspect_share"], det["definitions_suspect_share"] = _suspect_definitions(blocks, limit)
    m["margin_residue_share"], det["margin_residue_share"] = _margin_residue(
        blocks, qc.get("margin_residue_min_repeat", 3), limit)
    m["table_empty_cell_share"], det["table_empty_cell_share"] = _tables(blocks, limit)

    # information (no limit): cost, and above the share of text only OCR could read
    m["sec_per_page"] = rep.get("seconds_per_page")
    # share of the titles the document lists itself (bookmarks, printed toc) found as headings (evidence.py)
    m["evidence_agreement"] = (rep.get("evidence") or {}).get("agreement")

    status = {}
    for name, (direction, key) in LIMITS.items():
        v, lim = m.get(name), (qc.get(key) if key else 1.0)
        if v is None or lim is None:
            status[name] = "n/a"
        else:
            status[name] = "warn" if (v < lim if direction == "min" else v > lim) else "ok"
    out = {"doc_id": doc.get("doc_id"), "parser": doc.get("parser"), "mode": doc.get("mode"),
           "carrier": doc.get("carrier"), "metrics": m, "status": status, "details": det,
           "warnings": [k for k, s in status.items() if s == "warn"]}
    if qc.get("state"):                       # the quality_state group, passed by the caller
        out["state"] = quality_state(out, pc, qc["state"], rep.get("n_pages"), rep.get("ocr_pages"))
    return out


_STATE_KEYS = {"min_text_kept": ("text_kept", "min"), "min_verbatim": ("verbatim_rate", "min"),
               "min_clause_sequence": ("clause_sequence_ok", "min"),
               "max_suspect_definitions": ("definitions_suspect_share", "max"),
               "max_margin_residue": ("margin_residue_share", "max"), "max_ocr_only_share": ("ocr_only_share", "max")}


def quality_state(q: dict, page_check: dict | None, sc: dict, n_pages: int | None = None,
                  ocr_pages: dict | None = None) -> dict:
    """Pipeline step 6: "safe" (enters the knowledge base), "uncertain" (enters, its doubtful pages flagged) or
    "failed" (not without a review), from the scorecard and the thresholds of the quality_state group.
    Doubtful pages: below the page check, with several blocks not found verbatim, read only by OCR, holding
    suspect definitions, or read by an OCR whose text looks broken (report ocr_pages, flagged). They are always listed; they make the document uncertain when they are more than
    doubtful_pages_max_share of its pages."""
    m, det = q["metrics"], q["details"]

    def crossed(limits):
        out = []
        for key, lim in (limits or {}).items():
            metric, kind = _STATE_KEYS[key]
            v = m.get(metric)
            if v is not None and (v < lim if kind == "min" else v > lim):
                out.append(f"{metric} {v} {'<' if kind == 'min' else '>'} {lim}")
        return out
    if m.get("schema_valid") == 0.0:
        failed = ["schema not valid"]
    else:
        failed = crossed(sc.get("failed"))
    uncertain = crossed(sc.get("uncertain"))
    pages = Counter()
    for x in det.get("verbatim_rate", {}).get("not_found", []):
        pages[x["pages"][0]] += 1
    doubtful = {p for p, n in pages.items() if n >= sc.get("doubtful_page_min_not_found", 2)}
    doubtful |= set((page_check or {}).get("pages_below_threshold", []))
    doubtful |= {x["pages"][0] for x in det.get("verbatim_rate", {}).get("ocr_only", [])}
    doubtful |= {x["page"] for x in det.get("definitions_suspect_share", {}).get("suspect", [])}
    doubtful |= {int(p) for p, x in (ocr_pages or {}).items() if x.get("flagged")}
    if n_pages and len(doubtful) > sc.get("doubtful_pages_max_share", 0.05) * n_pages:
        uncertain.append(f"doubtful pages {len(doubtful)} of {n_pages}")
    state = "failed" if failed else "uncertain" if uncertain else "safe"
    return {"state": state, "reasons": failed or uncertain, "doubtful_pages": sorted(int(p) for p in doubtful)}


def format_scorecard(q: dict) -> str:
    """Plain-text table of a scorecard."""
    lines = [f"{q['doc_id']}  parser={q['parser']} mode={q['mode']} carrier={q['carrier']}"]
    if q.get("state"):
        st = q["state"]
        lines.append(f"  state: {st['state']}" + (f" ({'; '.join(st['reasons'])})" if st["reasons"] else "")
                     + (f", doubtful pages {st['doubtful_pages']}" if st["doubtful_pages"] else ""))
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
    """Short name of a system: its parser."""
    return str(doc.get("parser"))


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
