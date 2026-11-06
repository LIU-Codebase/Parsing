"""Deterministic normalisation: common rules + carrier config.

Each step is a method that edits the block list and records how often it fired
in self.report, so we can see which rules matter for which carrier.

Text stays faithful to the PDF: we only fix whitespace and line-break
hyphenation. Amounts, percentages and dates are *added* as normalised values
with their character span, never rewritten in the text.
"""
from __future__ import annotations

import re
import statistics
from collections import Counter, defaultdict
from copy import deepcopy
from datetime import date

from rapidfuzz import fuzz

from .models import Block, Document, Prov


def _key(text: str) -> str:
    """Normalised key used to spot repeated headers/footers (digits ignored)."""
    t = re.sub(r"\d+", "#", text.lower())
    return re.sub(r"\s+", " ", t).strip()


def _norm_for_match(text: str) -> str:
    return re.sub(r"\W+", "", text.lower())


def clean_text(text: str, space_hyphen: bool = False) -> str:
    text = text.replace("­", "")                                # soft hyphen
    text = re.sub(r"(\w)-[ \t]*\n[ \t]*(?=[a-zàèéìòù])", r"\1", text)  # indenniz-\nzo
    if space_hyphen:  # parsers that already joined lines leave "indenniz- zo"
        text = re.sub(r"([a-zàèéìòù])- (?!(?:e|ed|o|od)\b)(?=[a-zàèéìòù])", r"\1", text)
    text = re.sub(r"\s*\n\s*", " ", text)
    return re.sub(r"[ \t]{2,}", " ", text).strip()


_SEP = " :–—-"   # what may sit between a glossary term and its definition


def split_leading_term(text: str, term: str) -> tuple[str, str] | None:
    """Split "Term: definition" into (term, definition) if `term` leads `text` verbatim."""
    term, text = clean_text(term), text.lstrip()
    if not term or not text.startswith(term):
        return None
    rest = re.sub(r"^\s*[:–—-]?\s*", "", text[len(term):])
    return (term, rest) if rest else None


# --------------------------------------------------------------------------- #
# Values (amounts, percentages, dates, days) with character spans
# --------------------------------------------------------------------------- #
_NUM = r"\d{1,3}(?:\.\d{3})+(?:,\d+)?|\d+(?:,\d+)?"
_VALUE_PATTERNS = [
    ("amount", re.compile(rf"(?:€|EUR|[Ee]uro)\s*({_NUM})")),
    ("amount", re.compile(rf"({_NUM})\s*(?:€|EUR\b|[Ee]uro\b)")),
    ("percent", re.compile(r"(\d+(?:,\d+)?)\s*%")),
    ("date", re.compile(r"\b(\d{1,2})[/.\-](\d{1,2})[/.\-](\d{4})\b")),
    ("days", re.compile(r"\b(\d+)\s+giorn[oi]\b", re.I)),
]


def _to_float(s: str) -> float:
    return float(s.replace(".", "").replace(",", "."))


def extract_values(text: str) -> list[dict]:
    found, taken = [], []
    for kind, rx in _VALUE_PATTERNS:
        for m in rx.finditer(text):
            if any(m.start() < e and m.end() > s for s, e in taken):
                continue
            try:
                if kind == "date":
                    d, mo, y = map(int, m.groups())
                    value = date(y, mo, d).isoformat()
                elif kind == "days":
                    value = int(m.group(1))
                else:
                    value = _to_float(m.group(1))
            except ValueError:
                continue
            taken.append((m.start(), m.end()))
            found.append({"kind": kind, "raw": m.group(0), "value": value,
                          "start": m.start(), "end": m.end()})
    return sorted(found, key=lambda v: v["start"])


# --------------------------------------------------------------------------- #
class RuleNormalizer:
    def __init__(self, cfg: dict):
        self.cfg = cfg
        self.report: Counter = Counter()
        self.margin_rx = [re.compile(p, re.I) for p in cfg.get("margin_patterns", [])]
        self.boiler_rx = [re.compile(p, re.I | re.S) for p in cfg.get("boilerplate_patterns", [])]
        self.heading_rx = [(h["marker"], re.compile(h["regex"]), h.get("max_chars"))
                           for h in cfg.get("heading_patterns", [])]
        self.removed_margin_keys: set[str] = set()

    # ---------------- helpers ----------------
    def _in_margin(self, b: Block, pages) -> bool:
        h = pages[b.page][1] or 1
        m = self.cfg["margins"]
        return b.bbox[3] <= h * m["top"] + 1 or b.bbox[1] >= h * (1 - m["bottom"]) - 1

    def _match_heading(self, text: str):
        first = text.split("\n", 1)[0].strip()
        for marker, rx, max_chars in self.heading_rx:
            m = rx.match(first)
            if m and (max_chars is None or len(first) <= max_chars):
                return marker, (m.group(1).strip() if m.groups() else None), first
        return None

    # ---------------- 1. split "Art. 4 - Title\nbody..." ----------------
    def split_inline_headings(self, blocks: list[Block]) -> list[Block]:
        out = []
        max_chars = self.cfg["heading_style"]["max_chars"]
        for b in blocks:
            if b.type == "text" and "\n" in b.text:
                hit = self._match_heading(b.text)
                head, rest = b.text.split("\n", 1)
                if hit and len(head) <= max_chars and rest.strip():
                    n = max(b.style.get("n_lines", b.text.count("\n") + 1), 2)
                    x0, y0, x1, y1 = b.bbox
                    ys = y0 + (y1 - y0) / n
                    out.append(Block(b.id + "h", "text", head.strip(),
                                     [Prov(b.page, [x0, y0, x1, ys])], style=dict(b.style)))
                    out.append(Block(b.id, "text", rest.strip(),
                                     [Prov(b.page, [x0, ys, x1, y1])],
                                     style={**b.style, "bold": False, "bold_prefix": ""}))
                    self.report["split_inline_heading"] += 1
                    continue
            out.append(b)
        return out

    # ---------------- 2. headers, footers, boilerplate ----------------
    def remove_margins(self, blocks: list[Block], pages) -> list[Block]:
        m = self.cfg["margins"]
        n_pages = len(pages)
        seen = defaultdict(set)
        for b in blocks:
            if b.type not in ("table", "figure") and b.text and self._in_margin(b, pages):
                seen[_key(b.text)].add(b.page)
        need = max(m["repeat_min_pages"], m["repeat_min_ratio"] * n_pages)
        repeated = {k for k, p in seen.items() if len(p) >= need}

        out = []
        for b in blocks:
            text = b.text or ""
            if b.type in ("page_header", "page_footer"):
                self.report["margin_removed_parser_label"] += 1
                self.removed_margin_keys.add(_key(text))
                continue
            if self.boiler_rx and any(rx.search(text) for rx in self.boiler_rx):
                self.report["boilerplate_removed"] += 1
                continue
            if text and self._in_margin(b, pages) and b.type not in ("table", "figure"):
                k = _key(text)
                if k in repeated:
                    self.report["margin_removed_repeated"] += 1
                    self.removed_margin_keys.add(k)
                    continue
                if any(rx.search(text.strip()) for rx in self.margin_rx):
                    self.report["margin_removed_pattern"] += 1
                    self.removed_margin_keys.add(k)
                    continue
                if len(text) < 120:          # short, in the margin, not repeated
                    b.flags.append("margin_candidate")
                    b.confidence = min(b.confidence, 0.5)
                    self.report["margin_candidate_kept"] += 1
            out.append(b)
        return out

    # ---------------- 3. text the parser dropped (e.g. text boxes) ----------------
    def recover_missing_text(self, blocks, raw_doc: Document | None, pages) -> list[Block]:
        rc = self.cfg["recover_missing_text"]
        if not rc["enabled"] or raw_doc is None:
            return blocks
        by_page = defaultdict(list)
        for b in blocks:
            for p in b.prov:
                by_page[p.page].append(b)
        added = []
        for rb in raw_doc.blocks:
            if rb.type != "text" or len(rb.text) < rc["min_chars"]:
                continue
            if self._in_margin(rb, pages) and (
                    _key(rb.text) in self.removed_margin_keys
                    or any(rx.search(rb.text.strip()) for rx in self.margin_rx)):
                continue
            page_text = " ".join(
                (b.text or "") + " " + " ".join(" ".join(r) for r in (b.rows or []))
                for b in by_page[rb.page])
            if fuzz.partial_ratio(_norm_for_match(rb.text), _norm_for_match(page_text)) < rc["min_similarity"]:
                nb = deepcopy(rb)
                nb.id = rb.id + "rec"
                nb.flags.append("recovered")
                nb.source = "rules"
                nb.confidence = 0.7
                added.append(nb)
        self.report["text_recovered"] += len(added)
        return blocks + added

    # ---------------- 3b. glossary entries -> definition blocks ----------------
    @staticmethod
    def _pos(b: Block) -> tuple:
        return (b.page, b.bbox[1])

    @staticmethod
    def _v_overlap(a: Block, b: Block) -> float:
        """Vertical overlap of two blocks, as a share of the shorter one's height."""
        h = min(a.bbox[3] - a.bbox[1], b.bbox[3] - b.bbox[1])
        o = min(a.bbox[3], b.bbox[3]) - max(a.bbox[1], b.bbox[1])
        return o / h if h > 0 and o > 0 else 0.0

    @staticmethod
    def _valid_term(term: str, max_chars: int) -> bool:
        """Short, and not a sentence: no final ; , or . (but "I.N.P.S." is fine)."""
        return (0 < len(term) <= max_chars and not term.endswith((";", ","))
                and (not term.endswith(".") or re.search(r"\w\.\w", term) is not None))

    def _glossary_zones(self, texts: list[Block], pages, dc: dict, skip_margins: bool) -> list[tuple]:
        """(start, end) positions of glossary zones; end is None if it runs to the document end.
        A zone opens at a section_patterns heading and closes at the next heading whose marker is in
        end_markers (section and article by default).
        With skip_margins (headers/footers not removed yet) only openers must be clear of the margin
        bands: a section title often sits in the top band of its page, and it must still close the zone."""
        open_rx = [re.compile(p) for p in dc["section_patterns"]]
        max_head = self.cfg["heading_style"]["max_chars"]
        ends = dc["end_markers"]
        zones, start = [], None
        for b in sorted(texts, key=self._pos):
            if start is not None:
                hit = self._match_heading(b.text)
                if hit and hit[0] in ends and len(hit[2]) <= max_head:
                    zones.append((start, self._pos(b)))
                    start = None
            first = b.text.strip().split("\n", 1)[0].strip()
            if start is None and len(b.text.strip()) <= dc["section_max_chars"] \
                    and any(rx.match(first) for rx in open_rx) \
                    and not (skip_margins and self._in_margin(b, pages)):
                start = self._pos(b)
        if start is not None:
            zones.append((start, None))
        return zones

    def _entry(self, b: Block, patterns: list, max_chars: int):
        """(term, definition, how) if the block reads "Term: definition", else None."""
        text = b.text.strip()
        prefix = b.style.get("bold_prefix") or ""
        hit = self._pattern_entry(text, patterns, max_chars)
        if prefix and not b.style.get("bold") and text.startswith(prefix):   # bold term, plain definition
            term = prefix.rstrip(_SEP)
            rest = re.sub(r"^\s*[:–—-]?\s*", "", text[len(prefix):])
            # the earliest separator wins: a pattern that ends inside the bold run
            # ("Term significa" in bold) cuts the term there and keeps the rest in the text
            if self._valid_term(term, max_chars) and rest and not (hit and len(hit[0]) < len(term)):
                return term, rest, "bold"
        return (*hit, "pattern") if hit else None

    def _pattern_entry(self, text: str, patterns: list, max_chars: int):
        """(term, definition) if `text` starts with "Term: definition" (or with a dash), else None."""
        hits = [m for m in (rx.match(text) for rx in patterns)
                if m and self._valid_term(m.group("term").strip(), max_chars) and text[m.end():].strip()]
        if not hits:
            return None
        m = min(hits, key=lambda m: m.end("term"))          # the earliest separator wins
        return m.group("term").strip(), text[m.end():]

    def _split_entries(self, b: Block, patterns: list, max_chars: int) -> list[Block]:
        """The parser may put several entries in one block. A line that starts a new entry
        (after a line that ends a sentence) starts a new block; its bbox is cut by line count."""
        lines = b.text.strip().split("\n")
        terminal = tuple(self.cfg["paragraph_merge"]["terminal_chars"])
        starts = [0] + [i for i in range(1, len(lines))
                        if lines[i - 1].rstrip().endswith(terminal)
                        and self._pattern_entry("\n".join(lines[i:]).lstrip(), patterns, max_chars)]
        if len(starts) == 1:
            return [b]
        x0, y0, x1, y1 = b.bbox
        h, page = (y1 - y0) / len(lines), b.page
        pieces = []
        for k, a in enumerate(starts):
            z = starts[k + 1] if k + 1 < len(starts) else len(lines)
            box, text = [x0, y0 + a * h, x1, y0 + z * h], "\n".join(lines[a:z])
            if k == 0:
                b.text, b.prov[0] = text, Prov(page, box)
                b.style["n_lines"] = z - a
                pieces.append(b)
            else:           # the bold prefix is the first line's: it says nothing about later pieces
                pieces.append(Block(f"{b.id}e{k}", b.type, text, [Prov(page, box)],
                                    style={**b.style, "bold_prefix": "", "n_lines": z - a}))
        self.report["definition_blocks_split"] += len(starts) - 1
        return pieces

    def _make_definition(self, b: Block, term: str, text: str, source: str, conf: float, flag: str):
        sh = self.cfg.get("dehyphenate_space", True)
        b.style["definition_source"] = source        # full text, to undo the split if the SLM disagrees
        b.term, b.text = clean_text(term, sh).rstrip(_SEP), clean_text(text, sh)
        b.type, b.heading_hint, b.source, b.confidence = "definition", None, "rules", conf
        b.flags.append(flag)
        self.report["definitions_found"] += 1

    def _pair(self, term_b: Block, def_b: Block, consumed: set):
        """Join a term and its definition (other column or next page) into one block.
        prov keeps one entry per page; its bbox spans both parts, so reading order sees one row."""
        sh = self.cfg.get("dehyphenate_space", True)
        term, text = clean_text(term_b.text, sh), clean_text(def_b.text, sh)
        boxes: dict[int, list] = {}
        for pr in term_b.prov + def_b.prov:
            o = boxes.get(pr.page)
            boxes[pr.page] = list(pr.bbox) if o is None else [
                min(o[0], pr.bbox[0]), min(o[1], pr.bbox[1]), max(o[2], pr.bbox[2]), max(o[3], pr.bbox[3])]
        term_b.prov = [Prov(p, bb) for p, bb in sorted(boxes.items())]
        self._make_definition(term_b, term, text, f"{term} {text}", 0.7, "definition_columns")
        consumed.add(def_b.id)
        self.report["definitions_paired_columns"] += 1

    def _pair_columns(self, zb: list[Block], pages, dc: dict, consumed: set):
        """Two-column glossaries (terms left, definitions right), also across a page break."""
        max_chars, thr = dc["term_max_chars"], dc["pair_min_vertical_overlap"]
        left = lambda b: (b.bbox[0] + b.bbox[2]) / 2 < pages[b.page][0] / 2

        def is_term(b: Block) -> bool:
            t = clean_text(b.text)
            return b.type != "definition" and left(b) and 0 < len(t) <= max_chars and not t.endswith(".")

        # same page: the term and the definition must be each other's only vertical neighbour
        pairs = []
        for l in (b for b in zb if is_term(b)):
            right = [r for r in zb if r.page == l.page and not left(r) and self._v_overlap(l, r) >= thr]
            if len(right) != 1 or right[0].type == "definition" or l.bbox[0] >= right[0].bbox[0]:
                continue
            if any(x is not l and left(x) and self._v_overlap(x, right[0]) >= thr
                   for x in zb if x.page == l.page):
                continue
            pairs.append((l, right[0]))
        for l, r in pairs:
            self._pair(l, r, consumed)

        # page break: the last block of a page is a term with no definition beside it, and the
        # first block of the next page is a definition with no term beside it
        items = [b for b in zb if b.id not in consumed]
        by_page = defaultdict(list)
        for b in items:
            by_page[b.page].append(b)
        for p in sorted(by_page):
            if p + 1 not in by_page:
                continue
            last = max(by_page[p], key=lambda b: b.bbox[3])
            first = min(by_page[p + 1], key=lambda b: b.bbox[1])
            if not is_term(last) or first.type == "definition" or left(first) or last.bbox[0] >= first.bbox[0]:
                continue
            if any(x is not last and not left(x) and self._v_overlap(last, x) >= thr for x in by_page[p]):
                continue
            if any(x is not first and left(x) and self._v_overlap(x, first) >= thr for x in by_page[p + 1]):
                continue
            self._pair(last, first, consumed)

    def definitions(self, blocks: list[Block], pages, margins_removed: bool = True) -> list[Block]:
        """Glossary entries become one "definition" block each (term + text).
        Runs before reading_order: on a two-column glossary page, reading order alone
        would put every term first and every definition after.
        margins_removed: remove_margins already ran, so what is left in the margin bands is content
        (a glossary page often starts there). Otherwise headers and footers are still in the list
        and the bands are skipped."""
        dc = self.cfg.get("definitions") or {}
        if not dc.get("enabled"):
            return blocks
        texts = [b for b in blocks if b.type in ("text", "heading", "list_item") and b.text.strip()]
        cands = [b for b in texts if margins_removed or not self._in_margin(b, pages)]
        zones = self._glossary_zones(texts, pages, dc, skip_margins=not margins_removed)
        patterns = [re.compile(p) for p in dc["entry_patterns"]]
        consumed: set[str] = set()
        splits: dict[str, list[Block]] = {}
        for start, end in zones:
            zb = []
            for b in cands:
                if self._pos(b) > start and (end is None or self._pos(b) < end):
                    pieces = (self._split_entries(b, patterns, dc["term_max_chars"])
                              if b.type in ("text", "list_item") else [b])
                    if len(pieces) > 1:
                        splits[b.id] = pieces
                    zb.extend(pieces)
            for b in zb:
                hit = self._entry(b, patterns, dc["term_max_chars"])
                if hit:
                    term, text, how = hit
                    self._make_definition(b, term, text, clean_text(b.text), 0.9, f"definition_{how}")
            self._pair_columns(zb, pages, dc, consumed)
        return [x for b in blocks for x in splits.get(b.id, [b]) if x.id not in consumed]

    # ---------------- 4. reading order (two columns) ----------------
    def reading_order(self, blocks: list[Block], pages, parser: str) -> list[Block]:
        ro = self.cfg["reading_order"]
        if parser not in ro["apply_to"]:
            return blocks
        by_page = defaultdict(list)
        for b in blocks:
            by_page[b.page].append(b)
        out = []
        for p in sorted(by_page):
            pb = by_page[p]
            w = pages[p][0]
            mid = w / 2

            def full(b):
                x0, _, x1, _ = b.bbox
                return (x1 - x0) > ro["full_width_ratio"] * w or (x0 < mid - 0.05 * w and x1 > mid + 0.05 * w)

            def center(b):
                return (b.bbox[0] + b.bbox[2]) / 2

            cols = [b for b in pb if not full(b)]
            left = [b for b in cols if center(b) < mid]
            right = [b for b in cols if center(b) >= mid]
            k = ro["min_blocks_per_column"]
            if len(left) < k or len(right) < k:
                ordered = sorted(pb, key=lambda b: (round(b.bbox[1]), b.bbox[0]))
            else:
                self.report["pages_two_column"] += 1
                ordered, band = [], []

                def flush():
                    ordered.extend(sorted([b for b in band if center(b) < mid], key=lambda b: b.bbox[1]))
                    ordered.extend(sorted([b for b in band if center(b) >= mid], key=lambda b: b.bbox[1]))
                    band.clear()

                for b in sorted(pb, key=lambda b: b.bbox[1]):
                    if full(b):
                        flush()
                        ordered.append(b)
                    else:
                        band.append(b)
                flush()
            moved = sum(1 for a, b in zip(pb, ordered) if a is not b)
            self.report["blocks_reordered"] += moved
            out.extend(ordered)
        return out

    # ---------------- 5. whitespace and hyphenation ----------------
    def clean(self, blocks: list[Block]) -> list[Block]:
        for b in blocks:
            if b.text:
                new = clean_text(b.text, self.cfg.get("dehyphenate_space", True))
                if new.replace(" ", "") != b.text.replace(" ", "").replace("\n", ""):
                    self.report["dehyphenated_blocks"] += 1
                b.text = new
            if b.rows:
                b.rows = [[clean_text(c) for c in r] for r in b.rows]
        return blocks

    # ---------------- 6. headings ----------------
    def headings(self, blocks: list[Block]) -> list[Block]:
        hs = self.cfg["heading_style"]
        sizes = [b.style["size"] for b in blocks
                 if b.type == "text" and b.style.get("size") and len(b.text) > hs["max_chars"]]
        body = statistics.median(sizes) if sizes else None
        for b in blocks:
            if b.type not in ("text", "heading", "list_item") or not b.text:
                continue
            short = len(b.text) <= hs["max_chars"]
            hit = self._match_heading(b.text) if short else None
            if hit:
                marker, number, _ = hit
                b.type, b.heading_hint, b.confidence = "heading", {"marker": marker, "number": number}, 0.95
                b.flags.append("heading_regex")
                self.report[f"heading_{marker}"] += 1
                continue
            if b.type == "heading":
                if not short:
                    b.type, b.heading_hint = "text", None
                    self.report["heading_demoted_too_long"] += 1
                else:
                    b.heading_hint = {"marker": "other", "number": None}
                    b.confidence = min(b.confidence, 0.7)
                    self.report["heading_parser_only"] += 1
                continue
            big = body and b.style.get("size", 0) >= hs["size_ratio"] * body
            if short and (big or b.style.get("bold")) and not b.text.rstrip().endswith((".", ";", ",")) \
                    and b.style.get("n_lines", 1) <= 2:
                b.type, b.heading_hint = "heading", {"marker": "other", "number": None}
                b.confidence = hs["style_only_confidence"]
                b.flags.append("heading_style")
                self.report["heading_style_only"] += 1
        return blocks

    # ---------------- 7. paragraphs split by page/column breaks ----------------
    def merge_paragraphs(self, blocks: list[Block]) -> list[Block]:
        pm = self.cfg["paragraph_merge"]
        if not pm["enabled"]:
            return blocks
        out = []
        for b in blocks:
            prev = out[-1] if out else None
            if (prev is not None and b.type == "text" and prev.type in ("text", "definition") and b.text and prev.text
                    and not prev.text.rstrip().endswith(tuple(pm["terminal_chars"]))
                    and re.match(r"^[a-zàèéìòù]", b.text)):
                prev.text = prev.text.rstrip() + " " + b.text.lstrip()
                prev.prov.extend(b.prov)
                if "merged" not in prev.flags:
                    prev.flags.append("merged")
                self.report["definitions_continued" if prev.type == "definition" else "paragraphs_merged"] += 1
                continue
            out.append(b)
        return out

    # ---------------- 8. tables continued on the next page ----------------
    def merge_tables(self, blocks: list[Block]) -> list[Block]:
        if not self.cfg["table_merge"]["enabled"]:
            return blocks
        out = []
        for b in blocks:
            prev = out[-1] if out else None
            if (prev is not None and b.type == "table" and prev.type == "table" and b.rows and prev.rows
                    and b.page == prev.prov[-1].page + 1
                    and len(b.rows[0]) == len(prev.rows[0])):
                rows = b.rows[1:] if [c.lower() for c in b.rows[0]] == [c.lower() for c in prev.rows[0]] else b.rows
                prev.rows.extend(rows)
                prev.prov.extend(b.prov)
                if "merged" not in prev.flags:
                    prev.flags.append("merged")
                self.report["tables_merged"] += 1
                continue
            out.append(b)
        return out

    # ---------------- 9. values ----------------
    def values(self, blocks: list[Block]) -> list[Block]:
        if not self.cfg["values"]["enabled"]:
            return blocks
        for b in blocks:
            if b.text:
                b.values = extract_values(b.text)
            if b.rows:
                b.values = [{**v, "row": i, "col": j}
                            for i, r in enumerate(b.rows) for j, c in enumerate(r)
                            for v in extract_values(c)]
            self.report["values_found"] += len(b.values)
        return blocks

    # ---------------- full chain ----------------
    def pre_slm(self, doc: Document, raw_doc: Document | None = None) -> list[Block]:
        """Steps that run before the (optional) SLM look at uncertain blocks."""
        blocks = self.split_inline_headings(doc.blocks)
        blocks = self.remove_margins(blocks, doc.pages)
        blocks = self.recover_missing_text(blocks, raw_doc, doc.pages)
        blocks = self.definitions(blocks, doc.pages)
        blocks = self.reading_order(blocks, doc.pages, doc.parser)
        blocks = self.clean(blocks)
        return self.headings(blocks)

    def post_slm(self, blocks: list[Block]) -> list[Block]:
        blocks = self.merge_paragraphs(blocks)
        blocks = self.merge_tables(blocks)
        return self.values(blocks)
