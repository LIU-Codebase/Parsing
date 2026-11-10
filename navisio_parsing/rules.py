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
import unicodedata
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
    def note_removed(self, text: str):
        """Remember a removed header/footer, whole and line by line: the page checker compares raw text lines,
        and a footer of two lines must not count as lost text."""
        self.removed_margin_keys.add(_key(text))
        self.removed_margin_keys.update(_key(l) for l in text.splitlines() if l.strip())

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
    def _split_plain(self, b: Block) -> list[Block]:
        """A page read with the plain text extraction is one block with no layout: cut it before every line
        that opens a section or an article (a clause number alone is too easily a decimal)."""
        if b.type != "text" or not b.style.get("plain_text"):
            return [b]
        lines = b.text.split("\n")
        cuts = [0] + [i for i, ln in enumerate(lines)
                      if i and (h := self._match_heading(ln)) and h[0] in ("section", "article")]
        if len(cuts) == 1:
            return [b]
        x0, y0, x1, y1 = b.bbox
        ys = [y0 + (y1 - y0) * c / len(lines) for c in cuts] + [y1]
        out = []
        for k, (a, z) in enumerate(zip(cuts, cuts[1:] + [len(lines)])):
            out.append(Block(f"{b.id}p{k}", "text", "\n".join(lines[a:z]), [Prov(b.page, [x0, ys[k], x1, ys[k + 1]])],
                             style={**b.style, "n_lines": z - a}))
        self.report["split_plain_page"] += 1
        return out

    def split_inline_headings(self, blocks: list[Block]) -> list[Block]:
        out = []
        max_chars = self.cfg["heading_style"]["max_chars"]
        for b in [piece for blk in blocks for piece in self._split_plain(blk)]:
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
                self.note_removed(text)
                continue
            if self.boiler_rx and any(rx.search(text) for rx in self.boiler_rx):
                self.report["boilerplate_removed"] += 1
                continue
            if text and self._in_margin(b, pages) and b.type not in ("table", "figure"):
                k = _key(text)
                if k in repeated:
                    self.report["margin_removed_repeated"] += 1
                    self.note_removed(text)
                    continue
                if any(rx.search(text.strip()) for rx in self.margin_rx):
                    self.report["margin_removed_pattern"] += 1
                    self.note_removed(text)
                    continue
                if len(text) < 120:          # short, in the margin, not repeated
                    b.flags.append("margin_candidate")
                    b.confidence = min(b.confidence, 0.5)
                    self.report["margin_candidate_kept"] += 1
            out.append(b)
        return out

    def propagate_drops(self, blocks: list[Block], dropped: list[Block], pages) -> list[Block]:
        """Second rules pass, after the SLM: a header/footer the model removed is removed everywhere it
        repeats with other digits ("3 di 52 modello X" -> "4 di 52 ..."). Only blocks in the margin bands
        are touched, so body text that happens to read the same stays.
        The page checker only forgives removed text that repeats on enough pages (what makes it a header or
        footer): a title the model dropped once is still counted as lost text."""
        keys = {_key(b.text) for b in dropped if b.text}
        if not keys:
            return blocks
        out, removed = [], list(dropped)
        for b in blocks:
            if (b.type not in ("table", "figure", "definition") and b.text and _key(b.text) in keys
                    and self._in_margin(b, pages)):
                self.report["slm_drops_propagated"] += 1
                removed.append(b)
                continue
            out.append(b)
        pages_of = defaultdict(set)
        for b in removed:
            pages_of[_key(b.text)].add(b.page)
        need = self.cfg["margins"]["repeat_min_pages"]
        for b in removed:
            if len(pages_of[_key(b.text)]) >= need:
                self.note_removed(b.text)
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
        end_markers (section and article by default) or at the next block matching end_patterns.
        With skip_margins (headers/footers not removed yet) only openers must be clear of the margin
        bands: a section title often sits in the top band of its page, and it must still close the zone."""
        open_rx = [re.compile(p) for p in dc["section_patterns"]]
        max_head = self.cfg["heading_style"]["max_chars"]
        ends = dc["end_markers"]
        end_rx = [re.compile(p) for p in dc.get("end_patterns", [])]
        zones, start = [], None
        for b in sorted(texts, key=self._pos):
            if start is not None:
                hit = self._match_heading(b.text)
                first = b.text.strip().split("\n", 1)[0].strip()
                if (hit and hit[0] in ends and len(hit[2]) <= max_head) or any(rx.match(first) for rx in end_rx):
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

    def _pair(self, term_b: Block, def_b: Block, consumed: set, how: str = "columns"):
        """Join a term and its definition (other column, next page, or the block below) into one block.
        prov keeps one entry per page; its bbox spans both parts, so reading order sees one row."""
        sh = self.cfg.get("dehyphenate_space", True)
        term, text = clean_text(term_b.text, sh), clean_text(def_b.text, sh)
        boxes: dict[int, list] = {}
        for pr in term_b.prov + def_b.prov:
            o = boxes.get(pr.page)
            boxes[pr.page] = list(pr.bbox) if o is None else [
                min(o[0], pr.bbox[0]), min(o[1], pr.bbox[1]), max(o[2], pr.bbox[2]), max(o[3], pr.bbox[3])]
        term_b.prov = [Prov(p, bb) for p, bb in sorted(boxes.items())]
        self._make_definition(term_b, term, text, f"{term} {text}", 0.7, f"definition_{how}")
        consumed.add(def_b.id)
        self.report[f"definitions_paired_{how}"] += 1

    def _is_term(self, text: str, dc: dict) -> bool:
        """A standalone glossary term: short, one line, not a sentence, a question or a list opener."""
        t = clean_text(text)
        return (self._valid_term(t, dc["term_max_chars"]) and "\n" not in text.strip()
                and not t.endswith((".", ":", "?", "!")) and t[:1].isupper()
                and not any(re.match(p, t) for p in dc.get("term_stoplist", []))
                and not self._match_heading(t))

    def _term_lines(self, zb: list[Block], dc: dict) -> list[tuple]:
        """"TERM\\ndefinition..." in one block: the first line is a term when it is in capitals or clearly
        shorter than the lines below it (a wrapped sentence fills the column). Returns (block, term, text)."""
        ratio, found = dc["term_line_max_ratio"], []
        for b in zb:
            # a bulleted line is a list item, not a term; plain-text pages have arbitrary line breaks
            if b.type != "text" or b.style.get("plain_text"):
                continue
            lines = [l for l in b.text.strip().split("\n") if l.strip()]
            if len(lines) < 2 or not self._is_term(lines[0], dc):
                continue
            first, longest = lines[0].strip(), max(len(l.strip()) for l in lines[1:])
            text = "\n".join(lines[1:])
            # a definition starts a new sentence; a wrapped sentence goes on in lower case
            if ((first.isupper() or len(first) <= ratio * longest) and len(text) > len(first)
                    and not lines[1].strip()[:1].islower()):
                found.append((b, first, text))
        return found

    def _stacked_terms(self, zb: list[Block], dc: dict, consumed: set) -> list[tuple]:
        """A term block with its definition right below it, left-aligned (the parser split them).
        Returns (term block, definition block)."""
        gap, found = dc["stacked_max_gap"], []
        items = sorted((b for b in zb if b.id not in consumed and b.type != "definition"), key=self._pos)
        for a, b in zip(items, items[1:]):
            if (a.type not in ("text", "heading") or b.type not in ("text", "list_item")
                    or a.style.get("plain_text") or b.style.get("plain_text")
                    or a.page != b.page or not self._is_term(a.text, dc) or len(b.text) <= len(a.text)
                    or abs(a.bbox[0] - b.bbox[0]) > gap or not 0 <= b.bbox[1] - a.bbox[3] <= gap
                    or (found and found[-1][1] is a)):     # a block is the definition of the term above it
                continue
            found.append((a, b))
        return found

    @staticmethod
    def _alphabetical(terms: list[str], min_run: int) -> set[int]:
        """Indices of the terms that sit in a run of at least min_run terms in alphabetical order:
        glossaries are sorted, while headings or explanations that merely look like terms are not."""
        key = lambda t: unicodedata.normalize("NFKD", t).encode("ascii", "ignore").decode().casefold()
        keep, run = set(), [0] if terms else []
        for i in range(1, len(terms) + 1):
            if i < len(terms) and key(terms[i]) >= key(terms[i - 1]):
                run.append(i)
                continue
            if len(run) >= min_run:
                keep.update(run)
            run = [i]
        return keep

    def _glossary_table(self, t: Block, dc: dict) -> list[Block] | None:
        """A two-column glossary read as a table (term | definition): one definition block per row.
        A row with an empty term continues the previous definition. The bbox is cut by row."""
        rows = [[clean_text(c) for c in r] for r in (t.rows or []) if any(c.strip() for c in r)]
        if not rows or any(len(r) != 2 for r in rows):
            return None
        # a definition is a sentence: tables of amounts, age bands or fund names in the zone are not glossaries
        terms = [r for r in rows if r[0] and self._is_term(r[0], dc) and len(re.findall(r"[^\W\d_]{3,}", r[1])) >= 3]
        if len(terms) < max(2, dc["table_min_term_rows"] * len(rows)):
            return None
        x0, y0, x1, y1 = t.bbox
        h, out = (y1 - y0) / len(rows), []
        for i, (term, text) in enumerate(rows):
            if not term and out:
                out[-1].text += " " + text
                continue
            if not (term and text):
                continue
            # a cell holds the whole entry: "definition: - item; - item." -> definition + list items
            parts = re.split(r"(?<=[:;,.])\s+(?=[-•]\s+\S)", text) if re.search(r":\s+[-•]\s+\S", text) else [text]
            k = h / len(parts)
            for j, part in enumerate(parts):
                nb = Block(f"{t.id}g{i}_{j}", "text" if j == 0 else "list_item", part,
                           [Prov(t.page, [x0, y0 + i * h + j * k, x1, y0 + i * h + (j + 1) * k])])
                if j == 0:
                    self._make_definition(nb, term, part, f"{term} {text}", 0.8, "definition_table")
                    self.report["definitions_found"] -= 1    # counted when the table is accepted
                out.append(nb)
        return out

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
        # text recovered from the raw layer inside the margin bands is a header/footer the parser dropped
        cands = [b for b in texts if (margins_removed or not self._in_margin(b, pages))
                 and not ("recovered" in b.flags and self._in_margin(b, pages))]
        zones = self._glossary_zones(texts, pages, dc, skip_margins=not margins_removed)
        patterns = [re.compile(p) for p in dc["entry_patterns"]]
        open_rx = [re.compile(p) for p in dc["section_patterns"]]
        consumed: set[str] = set()
        splits: dict[str, list[Block]] = {}
        layouts = dc.get("layouts", [])
        inside = lambda b, start, end: self._pos(b) > start and (end is None or self._pos(b) < end)
        for start, end in zones:
            zb = []
            for b in cands:
                if inside(b, start, end):
                    pieces = (self._split_entries(b, patterns, dc["term_max_chars"])
                              if b.type in ("text", "list_item") else [b])
                    if len(pieces) > 1:
                        splits[b.id] = pieces
                    zb.extend(pieces)
            # a block right below a standalone term heading is that term's definition, even if it reads
            # "Something: ..." (Allianz "Set informativo" / "Documentazione precontrattuale composto da: ...")
            under_term = set()
            if "stacked" in layouts:
                gap, srt = dc["stacked_max_gap"], sorted(zb, key=self._pos)
                under_term = {b.id for a, b in zip(srt, srt[1:])
                              if a.type == "heading" and a.page == b.page and self._is_term(a.text, dc)
                              and not any(rx.match(clean_text(a.text)) for rx in open_rx)
                              and abs(a.bbox[0] - b.bbox[0]) <= gap and 0 <= b.bbox[1] - a.bbox[3] <= gap}
            for b in zb:
                if b.id in under_term:
                    continue
                hit = self._entry(b, patterns, dc["term_max_chars"])
                if hit:
                    term, text, how = hit
                    self._make_definition(b, term, text, clean_text(b.text), 0.9, f"definition_{how}")
            # the other shapes are candidates until the alphabetical order of the zone's terms confirms them
            tables = [(t, rows) for t in blocks if "table" in layouts and t.type == "table" and inside(t, start, end)
                      and (rows := self._glossary_table(t, dc))]
            lines = self._term_lines(zb, dc) if "term_line" in layouts else []
            stacked = self._stacked_terms(zb, dc, consumed) if "stacked" in layouts else []
            seq = sorted([(self._pos(b), b.term, "def", b) for b in zb if b.type == "definition"]
                         + [(self._pos(r), r.term, "table", t) for t, rows in tables for r in rows
                            if r.type == "definition"]
                         + [(self._pos(b), term, "line", (b, term, text)) for b, term, text in lines]
                         + [(self._pos(a), clean_text(a.text), "stacked", (a, b)) for a, b in stacked],
                         key=lambda x: x[0])
            ok = self._alphabetical([s[1] for s in seq], dc["alphabetical_min_run"])
            for i, (_, _, kind, item) in enumerate(seq):
                if i not in ok:
                    self.report[f"definitions_rejected_{kind}"] += kind != "def"
                elif kind == "line":
                    b, term, text = item
                    self._make_definition(b, term, text, clean_text(b.text), 0.8, "definition_term_line")
                    self.report["definitions_term_line"] += 1
                elif kind == "stacked":
                    self._pair(*item, consumed, how="stacked")
            for t, rows in tables:          # a table is kept whole when most of its rows are in order
                idx = [i for i, s in enumerate(seq) if s[2] == "table" and s[3] is t]
                if sum(i in ok for i in idx) >= dc["table_min_term_rows"] * len(idx):
                    splits[t.id] = rows
                    self.report["definitions_from_table"] += len(idx)
                    self.report["definitions_found"] += len(idx)
            if "columns" in layouts:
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
