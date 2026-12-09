"""The document configures itself with what it says about itself (no model, same result every time).

Every PDF leaves evidence of its own structure, and none of it needs a string of a specific PDF:
  bookmarks     the PDF outline (title, level, page) a word processor writes from the document's headings
  printed toc   the entries of the table of contents ("Art. 3 Oggetto .... 12"), with the offset between the
                printed page numbers and the PDF pages learnt from the entries that match a block
  typography    the headings found with certainty (a numbering pattern, a bookmark, a toc entry) show what a title
                looks like in this PDF (font, size, bold, capitals): the other short blocks written the same way
                are titles too, with the level of their signature; a signature counts only when it is rare in the
                body text and most short blocks written that way are already sure headings
  references    "art. 3.2" in the text: an article cited but never found as a heading is reported (diagnosis only)

attach_typography gives Docling blocks the font, size and bold of the PDF spans inside their box (Docling gives none
of them; they are kept apart so that the style rule of rules.headings does not change). apply runs in the structure step, after the toc and form labels, and writes report["evidence"].
"""
from __future__ import annotations

import re
import unicodedata
from collections import Counter, defaultdict

from rapidfuzz import fuzz

from .models import Block

SOURCES = ("bookmark", "toc", "typography")


def heading_level(hint: dict | None) -> int:
    """Level of a heading on one scale: section 1, article 2, clause 2 + its depth (4.1 -> 3), any other heading 4,
    unless the evidence gave it a level."""
    hint = hint or {}
    if hint.get("level"):
        return int(hint["level"])
    m, num = hint.get("marker"), str(hint.get("number") or "")
    return {"section": 1, "article": 2}.get(m, 2 + num.count(".") if m == "clause" else 4)


# --------------------------------------------------------------------------- #
# inputs
# --------------------------------------------------------------------------- #
def pdf_bookmarks(pdf) -> list[tuple[int, str, int]]:
    """The PDF outline: (level, title, page), pages from 1; entries with no page are dropped."""
    import pymupdf
    with pymupdf.open(pdf) as d:
        return [(lv, t.strip(), p) for lv, t, p in d.get_toc(simple=True) if p > 0 and t.strip()]


def attach_typography(blocks: list[Block], pdf) -> int:
    """Font, size and bold of the PDF spans whose centre falls in each block's box (by characters: the dominant
    font and size, bold when most characters are bold). Only blocks with no size of their own (Docling) and not read
    by OCR. Returns how many blocks got them."""
    import pymupdf
    from .parsers import _font_name, _is_bold

    by_page = defaultdict(list)
    for b in blocks:
        if b.text and "font" not in b.style and "ocr_page" not in b.flags and b.type in ("text", "heading", "list_item",
                                                                                         "caption"):
            by_page[b.page].append(b)
    n = 0
    with pymupdf.open(pdf) as d:
        for pno, bl in by_page.items():
            if not 1 <= pno <= d.page_count:
                continue
            spans = []
            for blk in d[pno - 1].get_text("dict")["blocks"]:
                for line in blk.get("lines", []):
                    for s in line["spans"]:
                        k = len(s["text"].strip())
                        if k:
                            x0, y0, x1, y1 = s["bbox"]
                            spans.append(((x0 + x1) / 2, (y0 + y1) / 2, k, round(s["size"] * 2) / 2,
                                          _font_name(s["font"]), _is_bold(s)))
            for b in bl:
                x0, y0, x1, y1 = b.bbox
                sizes, fonts, bold, chars = Counter(), Counter(), 0, 0
                for cx, cy, k, size, font, is_bold in spans:
                    if x0 - 1 <= cx <= x1 + 1 and y0 - 1 <= cy <= y1 + 1:
                        sizes[size] += k
                        fonts[font] += k
                        bold += k * is_bold
                        chars += k
                if not chars:
                    continue
                # own keys: only the validated signatures use them, not the style rule of rules.headings
                b.style["layer_size"] = sizes.most_common(1)[0][0]
                b.style["layer_font"] = fonts.most_common(1)[0][0]
                b.style["layer_bold"] = bold / chars > 0.6
                n += 1
    return n


# --------------------------------------------------------------------------- #
# matching titles to blocks
# --------------------------------------------------------------------------- #
_LEAD = re.compile(r"^\s*(?:(?:art(?:icolo)?|sezione|capitolo|parte|sez)\.?\s*)?(?:[\dIVXLC]+(?:[.\-/]\d+)*|[A-Z])?\s*[-–.:)]?\s*",
                   re.I)


def _norm(text: str) -> str:
    t = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode().casefold()
    return " ".join(re.sub(r"[^\w]+", " ", t).split())


def _bare(text: str) -> str:
    """Without its numbering ("Art. 3 - Oggetto" -> "oggetto")."""
    return _norm(_LEAD.sub("", text, count=1))


def _similar(title: str, b: Block) -> float:
    """0-100: the title against the block's first line and its first two lines; also both without numbering
    when what is left has at least two words."""
    lines = [ln.strip() for ln in b.text.split("\n") if ln.strip()]
    cands = [lines[0], " ".join(lines[:2])] if lines else []
    nt, bt = _norm(title), _bare(title)
    best = 0.0
    for c in cands:
        best = max(best, fuzz.ratio(nt, _norm(c)))
        bc = _bare(c)
        if len(bt.split()) >= 2 and len(bc.split()) >= 2:
            best = max(best, fuzz.ratio(bt, bc))
    return best


_BULLET = re.compile(r"^\s*[•·▪◦●■□\-–*]\s")


def _eligible(b: Block, max_chars: int) -> bool:
    """A short text or heading block; never a list item (a bookmark may point at a bullet, which is no title) nor
    text written sideways in the margin (a box much taller than wide)."""
    x0, y0, x1, y1 = b.bbox
    return (b.type in ("text", "heading") and bool(b.text.strip()) and len(b.text) <= max_chars
            and b.text.count("\n") < 3 and not _BULLET.match(b.text) and (y1 - y0) <= 3 * max(x1 - x0, 1))


def _match(entries, blocks, ev, max_chars, offset=0):
    """entries: (title, page, level). Each entry takes the most similar block on its page (± tolerance) not taken by
    another entry of the same source (another source may have taken it: then both agree on it).
    Returns the matches (block, level, title) and the entries matched to no block (title, page)."""
    used, missed = set(), []
    by_page = defaultdict(list)
    for b in blocks:
        if _eligible(b, max_chars):
            by_page[b.page].append(b)
    tol, need = ev["page_tolerance"], ev["match_min_ratio"] * 100
    out = []
    for title, page, level in entries:
        best, score = None, need
        for p in range(page + offset - tol, page + offset + tol + 1):
            for b in by_page.get(p, []):
                if id(b) in used:
                    continue
                s = _similar(title, b) - (0.5 if p != page + offset else 0)   # the exact page wins a tie
                if s >= score:
                    best, score = b, s
        if best is not None:
            used.add(id(best))
            out.append((best, level, title))
        else:
            missed.append((title, page + offset))
    return out, missed


_TOC_LINE = re.compile(r"^(?P<title>.*?\w.*?)[\s.·…_\-–|]*(?<![\d.,])(?P<page>\d{1,3})\s*$", re.S)


def _toc_entries(blocks) -> list[tuple[str, int]]:
    out = []
    for b in blocks:
        if b.type != "toc_entry":
            continue
        m = _TOC_LINE.match(" ".join(b.text.split()))
        if m and len(re.sub(r"\W", "", m["title"])) >= 3:
            out.append((m["title"].strip(" .·…_-–|"), int(m["page"])))
    return out


def _toc_offset(entries, blocks, ev, max_chars):
    """PDF page - printed page: the most common offset among the entries that match a block anywhere."""
    cands = [b for b in blocks if _eligible(b, max_chars)]
    need = ev["match_min_ratio"] * 100
    offsets = Counter()
    for title, page in entries:
        seen = {b.page - page for b in cands if _similar(title, b) >= need}
        offsets.update(seen)
    if not offsets:
        return None
    off, n = offsets.most_common(1)[0]
    return off if n >= max(2, ev["toc_offset_min_share"] * len(entries)) else None


def _level_map(matched) -> dict[int, int]:
    """Source level (bookmark depth) -> level on heading_level's scale, from the matched blocks that already have
    a numbered marker; the levels with no such block are placed next to the nearest mapped one."""
    votes = defaultdict(Counter)
    for b, lv, _ in matched:
        if lv and b.heading_hint and b.heading_hint.get("marker") in ("section", "article", "clause"):
            votes[lv][heading_level(b.heading_hint)] += 1
    known = {lv: c.most_common(1)[0][0] for lv, c in votes.items()}
    out = {}
    for lv in sorted({lv for _, lv, _ in matched if lv}):
        if lv in known:
            out[lv] = known[lv]
        elif known:
            near = min(known, key=lambda k: (abs(k - lv), k))
            out[lv] = max(1, known[near] + lv - near)
        else:
            out[lv] = lv
    return out


# --------------------------------------------------------------------------- #
# typography
# --------------------------------------------------------------------------- #
def _caps(text: str) -> bool:
    letters = [c for c in text if c.isalpha()]
    return len(letters) >= 3 and sum(c.isupper() for c in letters) >= 0.8 * len(letters)


def signature(b: Block):
    """(font, size to half a point, bold, capitals): from the block's own style (PyMuPDF) or the PDF spans in its box
    (attach_typography)."""
    s = b.style
    size, font = s.get("size") or s.get("layer_size"), s.get("font") or s.get("layer_font")
    if not size or not font:
        return None
    return (font, round(float(size) * 2) / 2, bool(s.get("bold") or s.get("layer_bold")), _caps(b.text))


def _title_like(b: Block) -> bool:
    t = b.text.strip()
    return (bool(re.search(r"[^\W\d_]{2}", t)) and not t.endswith((".", ";", ",")) and t.count("\n") <= 1
            and not re.fullmatch(r"[\d\s.,€%/-]+", t))


# --------------------------------------------------------------------------- #
# the step
# --------------------------------------------------------------------------- #
def apply(rn, blocks: list[Block]) -> list[Block]:
    """rn: the RuleNormalizer (cfg, report, bookmarks). Changes block types and heading hints in place."""
    ev = rn.cfg.get("evidence") or {}
    if not ev.get("enabled"):
        return blocks
    max_chars = rn.cfg["heading_style"]["max_chars"]
    rep = {"bookmarks": 0, "toc_titles": 0, "matched": {}, "added": Counter(), "confirmed": Counter()}
    matched, missed = [], []                   # missed: listed titles found as no block (report, model prompt)

    def mark(found, source):
        lmap = _level_map(found) if source == "bookmark" else {}
        for b, lv, _ in found:
            if any(f"heading_{s}" in b.flags for s in SOURCES):      # an earlier source already marked it
                continue
            hint = b.heading_hint or {}
            numbered = hint.get("marker") in ("section", "article", "clause")
            level = lmap.get(lv) if lv else None
            if b.type == "heading":
                rep["confirmed"][source] += 1
                b.confidence = max(b.confidence, 0.9)
                b.flags.append(f"heading_{source}")
                if not numbered:
                    b.heading_hint = {"marker": "other", "number": None,
                                      **({"level": level} if level else {}), "source": source}
            else:
                rep["added"][source] += 1
                b.type, b.confidence, b.source = "heading", 0.9, "rules"
                b.heading_hint = {"marker": "other", "number": None, **({"level": level} if level else {}),
                                  "source": source}
                b.flags.append(f"heading_{source}")
            rn.report[f"heading_evidence_{source}"] += 1
        matched.extend(found)

    # 1. bookmarks: real PDF pages, levels
    bms = getattr(rn, "bookmarks", None) or []
    if ev.get("bookmarks") and bms:
        rep["bookmarks"] = len(bms)
        found, miss = _match([(t, p, lv) for lv, t, p in bms], blocks, ev, max_chars)
        missed += miss
        rep["matched"]["bookmark"] = len(found)
        mark(found, "bookmark")

    # 2. printed table of contents: printed pages, offset learnt
    toc = _toc_entries(blocks) if ev.get("printed_toc") else []
    if toc:
        rep["toc_titles"] = len(toc)
        off = _toc_offset(toc, blocks, ev, max_chars)
        rep["toc_offset"] = off
        if off is not None:
            found, miss = _match([(t, p, None) for t, p in toc], blocks, ev, max_chars, offset=off)
            missed += miss
            rep["matched"]["toc"] = len(found)
            mark(found, "toc")

    # 3. typography learnt from the sure headings
    if ev.get("typography"):
        _typography(rn, blocks, ev, max_chars, rep)

    # 4. references to articles
    _references(rn, blocks, ev, rep)

    n_src = rep["bookmarks"] + (rep["toc_titles"] if rep.get("toc_offset") is not None else 0)
    n_hit = sum(rep["matched"].values())
    rep["agreement"] = round(n_hit / n_src, 3) if n_src else None
    rep["added"], rep["confirmed"] = dict(rep["added"]), dict(rep["confirmed"])
    rep["not_found"] = [{"title": t[:80], "page": p} for t, p in missed[:30]]
    rn.evidence_report = rep
    return blocks


def _typography(rn, blocks, ev, max_chars, rep):
    sure = [b for b in blocks if b.type == "heading" and ("heading_regex" in b.flags
                                                         or any(f"heading_{s}" in b.flags for s in ("bookmark", "toc")))]
    if len(sure) < ev["min_sure_headings"]:
        rep["signatures"] = []
        return
    sure_ids = {id(b) for b in sure}
    n_sure, levels, n_short, n_long = Counter(), defaultdict(Counter), Counter(), Counter()
    total_long = 0
    for b in blocks:
        sig = signature(b)
        if sig is None:
            continue
        if id(b) in sure_ids:
            n_sure[sig] += 1
            levels[sig][heading_level(b.heading_hint)] += 1
        if b.type in ("text", "heading", "list_item") and b.text.strip():
            if len(b.text) > max_chars:
                n_long[sig] += 1
                total_long += 1
            else:
                n_short[sig] += 1
    valid = {}
    for sig, k in n_sure.items():
        if (k >= ev["min_signature_support"] and k / max(n_short[sig], 1) >= ev["min_signature_precision"]
                and n_long[sig] <= ev["max_body_share"] * max(total_long, 1)):
            valid[sig] = levels[sig].most_common(1)[0][0]
    added = Counter()
    for b in blocks:
        if id(b) in sure_ids or not b.text.strip() or len(b.text) > max_chars:
            continue
        sig = signature(b)
        lv = valid.get(sig)
        if b.type == "heading" and "heading_style" in b.flags:
            if lv:
                b.confidence = max(b.confidence, 0.8)
                b.heading_hint = {"marker": "other", "number": None, "level": lv, "source": "typography"}
                b.flags.append("heading_typography")
                rep["confirmed"]["typography"] += 1
            elif valid and ev.get("demote_style_only"):
                b.type, b.heading_hint, b.confidence = "text", None, 0.7
                b.flags.append("heading_demoted_typography")
                rn.report["heading_evidence_demoted"] += 1
        elif b.type == "text" and lv and _title_like(b):
            b.type, b.confidence, b.source = "heading", 0.8, "rules"
            b.heading_hint = {"marker": "other", "number": None, "level": lv, "source": "typography"}
            b.flags.append("heading_typography")
            rep["added"]["typography"] += 1
            added[sig] += 1
            rn.report["heading_evidence_typography"] += 1
    rep["signatures"] = [{"font": s[0], "size": s[1], "bold": s[2], "caps": s[3], "level": lv,
                          "sure": n_sure[s], "short_blocks": n_short[s], "added": added[s]}
                         for s, lv in sorted(valid.items(), key=lambda kv: (kv[1], -n_sure[kv[0]]))]


def _references(rn, blocks, ev, rep):
    rx = [re.compile(p) for p in ev.get("ref_patterns", [])]
    skip = [re.compile(p) for p in ev.get("ref_exclude_patterns", [])]
    numbers = {str(b.heading_hint.get("number")) for b in blocks
               if b.type == "heading" and b.heading_hint and b.heading_hint.get("marker") in ("article", "clause")
               and b.heading_hint.get("number")}
    if len(numbers) < 3 or not rx:
        return
    numbers |= {n.split()[0] for n in numbers}
    cited = defaultdict(set)
    for b in blocks:
        if b.type not in ("text", "list_item", "definition", "notice", "example", "key_value"):
            continue
        for r in rx:
            for m in r.finditer(b.text):
                after = b.text[m.end():m.end() + 40]
                if any(s.match(after) for s in skip):
                    continue
                cited[m.group(1)].add(b.page)
    missing = sorted((n for n in cited if n not in numbers), key=lambda n: [int(x) for x in re.findall(r"\d+", n)])
    rep["references"] = sum(len(v) for v in cited.values())
    rep["missing_refs"] = [{"number": n, "pages": sorted(cited[n])[:5]} for n in missing[:30]]
