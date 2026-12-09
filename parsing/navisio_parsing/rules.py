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

from . import evidence
from .models import Block, Document, Prov
from .text import margin_key, not_a_clause, tokens


def _norm_for_match(text: str) -> str:
    return re.sub(r"\W+", "", text.lower())


def clean_text(text: str, space_hyphen: bool = False) -> str:
    text = re.sub(r"\xad\s*", "", text)                          # soft hyphen: a word broken at a line end
    # Docling writes the glyph name of a no-break space it cannot map ("10%nobreakspace"): a parser artifact
    text = re.sub(r"[ \t]*nobreakspace[ \t]*", " ", text)
    text = re.sub(r"(\w)-[ \t]*\n[ \t]*(?=[a-zàèéìòù])", r"\1", text)  # indenniz-\nzo
    if space_hyphen:  # parsers that already joined lines leave "indenniz- zo"
        text = re.sub(r"([a-zàèéìòù])- (?!(?:e|ed|o|od)\b)(?=[a-zàèéìòù])", r"\1", text)
    text = re.sub(r"\s*\n\s*", " ", text)
    return re.sub(r"[ \t]{2,}", " ", text).strip()


_SEP = " :–—-"   # what may sit between a glossary term and its definition
TRACE_MAX = 200  # entries of RuleNormalizer.trace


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
        # a pattern with only_if_no: <marker> is used only in documents where no block matches a pattern of that
        # marker ("1. TITOLO IN MAIUSCOLO" is an article only where articles are not written "Art. 1")
        self.only_if_no = {i: h["only_if_no"] for i, h in enumerate(cfg.get("heading_patterns", [])) if h.get("only_if_no")}
        self.heading_off: set[int] = set()
        self.pre_note_rx = [re.compile(p) for p in cfg.get("pre_note_patterns", [])]
        self.removed_margin_keys: set[str] = set()
        self.removed_margin_tokens: dict[int, Counter] = defaultdict(Counter)   # page -> words removed there
        self.removed_margin_blocks: list[Block] = []      # the headers/footers themselves (a glossary may be named there)
        self.zone_titles: dict[tuple, str] = {}       # glossary zone start -> title of its opening block
        self.trace: list[dict] = []        # why a rule left something out (glossary zones, tables), for the model
        self.bookmarks: list[tuple] = []   # the PDF outline (level, title, page), set by pipeline.run
        self.evidence_report: dict = {}    # what the document's own evidence did (evidence.apply)

    def _trace(self, page: int, what: str, why: str):
        if len(self.trace) < TRACE_MAX:
            self.trace.append({"page": page, "what": what, "why": why})

    # ---------------- helpers ----------------
    def note_removed(self, text: str, page: int | None = None, block: Block | None = None):
        """Remember a removed header/footer, whole and line by line: the page checker compares raw text lines,
        and a footer of two lines must not count as lost text. Its words are kept per page too, for the raw
        layers that split it into other lines ("Pagina 22 di" / "122")."""
        self.removed_margin_keys.add(margin_key(text))
        self.removed_margin_keys.update(margin_key(l) for l in text.splitlines() if l.strip())
        if page is not None:
            self.removed_margin_tokens[page] += tokens(text)
        if block is not None:
            self.removed_margin_blocks.append(block)

    def _in_margin(self, b: Block, pages) -> bool:
        h = pages[b.page][1] or 1
        m = self.cfg["margins"]
        if m.get("band", "inside") == "starts":     # starts in the band, ends within 1.5 bands
            return (b.bbox[1] <= h * m["top"] + 1 and b.bbox[3] <= h * m["top"] * 1.5 + 1) or \
                (b.bbox[3] >= h * (1 - m["bottom"]) - 1 and b.bbox[1] >= h * (1 - m["bottom"] * 1.5) - 1)
        return b.bbox[3] <= h * m["top"] + 1 or b.bbox[1] >= h * (1 - m["bottom"]) - 1

    def _match_heading(self, text: str):
        first = text.split("\n", 1)[0].strip()
        for i, (marker, rx, max_chars) in enumerate(self.heading_rx):
            if i in self.heading_off:
                continue
            m = rx.match(first)
            if m and (max_chars is None or len(first) <= max_chars):
                number = m.group(1).strip() if m.groups() else None
                if marker == "clause" and number and not_a_clause(number, first[m.end(1):]):
                    continue
                return marker, number, first
        return None

    def _document_patterns(self, blocks) -> None:
        """Turn off the only_if_no patterns whose marker some block of this document matches with another pattern."""
        self.heading_off = set(self.only_if_no)
        found = set()
        for b in blocks:
            if b.text:
                hit = self._match_heading(b.text)
                if hit:
                    found.add(hit[0])
        self.heading_off = {i for i, marker in self.only_if_no.items() if marker in found}
        if self.only_if_no:
            self.report["heading_patterns_off_by_document"] += len(self.heading_off)

    def _pre_note(self, text: str) -> int | None:
        """End of a leading note in brackets that hides a section/article heading right after it
        ("(Disciplina valida se la durata è ...) Art. 1.2 – Durata ..."), else None."""
        for rx in self.pre_note_rx:
            m = rx.match(text)
            if m and (h := self._match_heading(text[m.end():].lstrip())) and h[0] in ("section", "article"):
                return m.end()
        return None

    # ---------------- 1. split "Art. 4 - Title\nbody..." ----------------
    def _split_plain(self, b: Block) -> list[Block]:
        """A page read with the plain text extraction is one block with no layout: cut it before every line
        that opens a section or an article (a clause number alone is too easily a decimal)."""
        if b.type != "text" or not b.style.get("plain_text"):
            return [b]
        lines = b.text.split("\n")
        cuts = [0] + [i for i, ln in enumerate(lines)
                      if i and ((h := self._match_heading(ln)) and h[0] in ("section", "article")
                                or self._pre_note(ln) is not None)]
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

    def _split_pre_note(self, b: Block) -> list[Block]:
        """The note in brackets before a heading becomes a text block of its own (flag pre_note), so the heading
        starts the next block and is found like any other."""
        end = self._pre_note(b.text) if b.type == "text" else None
        if end is None:
            return [b]
        note, rest = b.text[:end].strip(), b.text[end:].strip()
        n = max(b.style.get("n_lines", b.text.count("\n") + 1), 2)
        k = min(note.count("\n") + 1, n - 1)                  # lines of the note (bbox cut by line count)
        x0, y0, x1, y1 = b.bbox
        ys = y0 + (y1 - y0) * k / n
        self.report["split_pre_note"] += 1
        return [Block(b.id + "n", "text", note, [Prov(b.page, [x0, y0, x1, ys])],
                      style={**b.style, "bold": False, "bold_prefix": "", "n_lines": k}, flags=["pre_note"]),
                Block(b.id, "text", rest, [Prov(b.page, [x0, ys, x1, y1])],
                      style={**b.style, "n_lines": max(n - k, 1)})]

    def split_inline_headings(self, blocks: list[Block]) -> list[Block]:
        out = []
        max_chars = self.cfg["heading_style"]["max_chars"]
        for b in [p for blk in blocks for piece in self._split_plain(blk) for p in self._split_pre_note(piece)]:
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
        # a header/footer repeats with its digits changing ("Pagina 3 di 140", a footer glued to the page number):
        # repetition is counted with digits masked. It is repeated when it is on enough of the document, or on a
        # run of consecutive pages (the running header of one section is on few pages of a long document)
        mask = lambda t: re.sub(r"\d+", "#", margin_key(t))
        seen = defaultdict(set)
        for b in blocks:
            if b.type not in ("table", "figure") and b.text and self._in_margin(b, pages):
                seen[mask(b.text)].add(b.page)
        need = max(m["repeat_min_pages"], m["repeat_min_ratio"] * n_pages)

        def longest_run(ps):
            ps, best, run = sorted(ps), 1, 1
            for a, b in zip(ps, ps[1:]):
                run = run + 1 if b == a + 1 else 1
                best = max(best, run)
            return best
        repeated = {k for k, p in seen.items()
                    if len(p) >= need or (len(p) >= m["repeat_min_pages"] and longest_run(p) >= m.get("repeat_min_run", 10 ** 6))}

        out = []
        for b in blocks:
            text = b.text or ""
            if b.type in ("page_header", "page_footer"):
                self.report["margin_removed_parser_label"] += 1
                self.note_removed(text, b.page, b)
                continue
            if self.boiler_rx and any(rx.search(text) for rx in self.boiler_rx):
                self.report["boilerplate_removed"] += 1
                continue
            if text and self._in_margin(b, pages) and b.type not in ("table", "figure"):
                k = mask(text)
                if k in repeated:
                    self.report["margin_removed_repeated"] += 1
                    self.note_removed(text, b.page, b)
                    continue
                if any(rx.search(text.strip()) for rx in self.margin_rx):
                    self.report["margin_removed_pattern"] += 1
                    self.note_removed(text, b.page, b)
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
                    margin_key(rb.text) in self.removed_margin_keys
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

    # ---------------- 3a. symbols invented by OCR ----------------
    def drop_ocr_symbols(self, blocks, raw_doc: Document | None) -> list[Block]:
        """OCR run over a logo or a picture returns stray symbols ("自", "厂", "Oo"-like noise in another script):
        a block of at most 3 characters, with no Latin letter or digit, none of which is in the page's text layer,
        is dropped. Without the layer (raw_doc None) nothing is dropped."""
        if raw_doc is None:
            return blocks
        layer = defaultdict(str)
        for rb in raw_doc.blocks:
            layer[rb.page] += rb.text or ""
        out = []
        for b in blocks:
            t = (b.text or "").strip()
            if (b.type in ("text", "heading", "list_item", "caption") and 0 < len(t) <= 3
                    and not re.search(r"[A-Za-z0-9À-ÿ]", t) and layer[b.page].strip()
                    and not any(c in layer[b.page] for c in t if not c.isspace())):
                self.report["ocr_symbols_dropped"] += 1
                continue
            out.append(b)
        return out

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
                    self._trace(start[0], "glossary zone",
                                f"opened by \"{self.zone_titles[start][:60]}\", closed on page {b.page} by "
                                + (f"a {hit[0]} heading (definitions.end_markers)" if hit and hit[0] in ends
                                   else "definitions.end_patterns") + f": \"{first[:60]}\"")
                    start = None
            first = b.text.strip().split("\n", 1)[0].strip()
            if len(b.text.strip()) <= dc["section_max_chars"] \
                    and any(rx.match(first) for rx in open_rx) \
                    and not (skip_margins and self._in_margin(b, pages)):
                if start is not None:          # another glossary title inside a zone starts a zone of its own
                    zones.append((start, self._pos(b)))
                    self._trace(start[0], "glossary zone", f"opened by \"{self.zone_titles[start][:60]}\", "
                                f"closed on page {b.page} by another glossary title: \"{first[:60]}\"")
                start = self._pos(b)
                self.zone_titles[start] = clean_text(b.text)
        if start is not None:
            zones.append((start, None))
            self._trace(start[0], "glossary zone",
                        f"opened by \"{self.zone_titles[start][:60]}\", runs to the end of the document")
        if dc.get("zone_from_headers"):
            zones += self._header_zones(zones, open_rx, dc)
        return zones

    def _header_zones(self, zones: list[tuple], open_rx: list, dc: dict) -> list[tuple]:
        """Glossary pages named by their running header ("Glossario" at the top of each page, removed with the
        margins): each run of consecutive such pages is a zone, unless a zone already covers it."""
        titles = {b.page: b.text for b in self.removed_margin_blocks
                  if len(b.text.strip()) <= dc["section_max_chars"]
                  and any(rx.match(b.text.strip().split("\n", 1)[0].strip()) for rx in open_rx)}
        pages = sorted(titles)
        covered = lambda p: any(s[0] <= p and (e is None or p < e[0] or (p == e[0] and e[1] > 0)) for s, e in zones)
        runs, out = [], []
        for p in pages:
            if runs and p == runs[-1][-1] + 1:
                runs[-1].append(p)
            else:
                runs.append([p])
        for run in runs:
            if not any(covered(p) for p in run):
                start = (run[0], -1.0)
                out.append((start, (run[-1] + 1, -1.0)))
                self.zone_titles[start] = clean_text(titles[run[0]])
                self.report["glossary_zones_from_headers"] += 1
        return out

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

    def _make_definition(self, b: Block, term: str, text: str, conf: float, flag: str):
        sh = self.cfg.get("dehyphenate_space", True)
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
        self._make_definition(term_b, term, text, 0.7, f"definition_{how}")
        consumed.add(def_b.id)
        self.report[f"definitions_paired_{how}"] += 1

    def _is_term(self, text: str, dc: dict) -> bool:
        """A standalone glossary term: short, one line, not a sentence, a question or a list opener."""
        return self._term_problem(text, dc) is None

    def _term_problem(self, text: str, dc: dict) -> str | None:
        """Why `text` is not a standalone glossary term (None: it is one)."""
        t = clean_text(text)
        if not t:
            return "empty"
        if len(t) > dc["term_max_chars"]:
            return "longer than definitions.term_max_chars"
        if not self._valid_term(t, dc["term_max_chars"]):
            return f"ends with '{t[-1]}'"
        if "\n" in text.strip():
            return "more than one line"
        if t.endswith((".", ":", "?", "!")):
            return f"ends with '{t[-1]}' (fixed in the code: a list opener or a sentence)"
        if not t[:1].isupper():
            return "does not start with a capital"
        if any(re.match(p, t) for p in dc.get("term_stoplist", [])):
            return "in definitions.term_stoplist"
        if self._match_heading(t):
            return "matches a heading pattern"
        return None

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
        # in a cell the term may end with its separator ("Anno assicurativo:" | "periodo di un anno ..."): the colon
        # belongs to the term cell, not to a list opener as on a line of its own, so it is dropped
        rows = [[re.sub(r"\s*:$", "", c) if j == 0 else c for j, c in enumerate(clean_text(c) for c in r)]
                for r in (t.rows or []) if any(c.strip() for c in r)]
        if not rows or any(len(r) != 2 for r in rows):
            if rows:
                self._trace(t.page, "table in a glossary zone", "not read as a glossary: rows with "
                            + ", ".join(sorted({str(len(r)) for r in rows})) + " columns, a glossary table has 2")
            return None
        # a definition is a sentence: tables of amounts, age bands or fund names in the zone are not glossaries
        terms = [r for r in rows if r[0] and self._is_term(r[0], dc) and len(re.findall(r"[^\W\d_]{3,}", r[1])) >= 3]
        if len(terms) < max(2, dc["table_min_term_rows"] * len(rows)):
            why = Counter(self._term_problem(r[0], dc) or "definition with fewer than 3 words"
                          for r in rows if r not in terms)
            self._trace(t.page, "table in a glossary zone",
                        f"not read as a glossary: {len(terms)} of {len(rows)} rows have a term in the first column "
                        f"(definitions.table_min_term_rows {dc['table_min_term_rows']}); the others: "
                        + ", ".join(f"{k} {n}" for k, n in why.most_common(4)))
            return None
        x0, y0, x1, y1 = t.bbox
        h, out = (y1 - y0) / len(rows), []
        entries = []                          # a row with an empty term continues the entry above it
        for i, (term, text) in enumerate(rows):
            if not term and entries:
                entries[-1][2] = (entries[-1][2] + " " + text).strip()
                entries[-1][3] = i + 1
            else:
                entries.append([i, term, text, i + 1])
        for i, term, text, end in entries:
            if not (term and text):
                continue
            h_entry = h * (end - i)
            # a cell holds the whole entry: "definition: - item; - item." -> definition + list items, and a worked
            # example after it ("... Come si applica la Franchigia? ...") starts a block of its own
            parts = re.split(r"(?<=[:;,.])\s+(?=[-•]\s+\S)", text) if re.search(r":\s+[-•]\s+\S", text) else [text]
            # cut before an explanation box ("Come funziona ...?", after a sentence end), a formula ("...formula:
            # Danno liquidabile = ...") and a worked example ("Esempio", "ESEMPIO", which starts a box wherever it is)
            cut = re.compile(r"(?<=[.:;?!])\s+(?=Come (?:si applica|funziona)\b)"
                             r"|(?<=:)\s+(?=[A-ZÀ-Ú][^=:]{2,60}\s=\s)"
                             r"|\s+(?=(?:ESEMPI[OI]?|Esempi[oi]?)\b)")
            parts = [q for part in parts for q in cut.split(part) if q.strip()]
            k = h_entry / len(parts)
            for j, part in enumerate(parts):
                kind = "text" if j == 0 or not part.lstrip().startswith(("-", "•")) else "list_item"
                nb = Block(f"{t.id}g{i}_{j}", kind, part,
                           [Prov(t.page, [x0, y0 + i * h + j * k, x1, y0 + i * h + (j + 1) * k])])
                if j == 0:
                    self._make_definition(nb, term, part, 0.8, "definition_table")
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
                    self._make_definition(b, term, text, 0.9, f"definition_{how}")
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
                    self._make_definition(b, term, text, 0.8, "definition_term_line")
                    self.report["definitions_term_line"] += 1
                elif kind == "stacked":
                    self._pair(*item, consumed, how="stacked")
            for t, rows in tables:          # a table is kept whole when most of its rows are in order
                idx = [i for i, s in enumerate(seq) if s[2] == "table" and s[3] is t]
                if sum(i in ok for i in idx) < dc["table_min_term_rows"] * len(idx):
                    self._trace(t.page, "table in a glossary zone",
                                f"not read as a glossary: {sum(i in ok for i in idx)} of {len(idx)} terms in "
                                f"alphabetical order (definitions.table_min_term_rows {dc['table_min_term_rows']}, "
                                f"runs of definitions.alphabetical_min_run {dc['alphabetical_min_run']})")
                else:
                    splits[t.id] = rows
                    self.report["definitions_from_table"] += len(idx)
                    self.report["definitions_found"] += len(idx)
                    # Docling may also emit the cells' text as loose blocks over the table: drop those copies
                    cells = _norm_for_match(" ".join(c for r in t.rows for c in r))
                    x0, y0, x1, y1 = t.bbox
                    for b in blocks:
                        cx, cy = (b.bbox[0] + b.bbox[2]) / 2, (b.bbox[1] + b.bbox[3]) / 2
                        if (b.page == t.page and b.type in ("text", "list_item", "heading") and b.text.strip()
                                and x0 <= cx <= x1 and y0 <= cy <= y1 and _norm_for_match(b.text) in cells):
                            consumed.add(b.id)
                            self.report["table_text_copies_dropped"] += 1
            if "columns" in layouts:
                self._pair_columns(zb, pages, dc, consumed)
        out = [x for b in blocks for x in splits.get(b.id, [b]) if x.id not in consumed]
        for x in out:                          # which glossary each entry belongs to (a document can have several)
            if x.type == "definition" and x.glossary is None:
                x.glossary = next((self.zone_titles.get(s) for s, e in zones if inside(x, s, e)), None)
        return out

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
            if b.type not in ("text", "heading", "list_item") or not b.text or "pre_note" in b.flags:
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
                # which part (prov entry) each row comes from: a table split over pages is one block, but a row
                # of it (a toc entry, say) must keep its own page
                parts = prev.style.setdefault("row_parts", [0] * len(prev.rows))
                parts.extend([len(prev.prov)] * len(rows))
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

    # ---------------- steps 1-9 in order ----------------
    def normalise(self, doc: Document, raw_doc: Document | None = None) -> list[Block]:
        """Every normalisation rule, in order (the structure step runs after, see pipeline.run)."""
        self._document_patterns(doc.blocks)
        blocks = self.split_inline_headings(doc.blocks)
        blocks = self.remove_margins(blocks, doc.pages)
        blocks = self.recover_missing_text(blocks, raw_doc, doc.pages)
        blocks = self.drop_ocr_symbols(blocks, raw_doc)
        blocks = self.definitions(blocks, doc.pages)
        blocks = self.reading_order(blocks, doc.pages, doc.parser)
        blocks = self.clean(blocks)
        blocks = self.headings(blocks)
        blocks = self.merge_paragraphs(blocks)
        blocks = self.merge_tables(blocks)
        return self.values(blocks)

    # ---------------- 10. structure: toc, forms, notices, examples, key/value, glossary extras, emphasis, path ----
    def structure(self, blocks: list[Block], pages, raw_doc: Document | None = None) -> list[Block]:
        """Insurance-specific labels on top of the generic types; runs last. Links to other blocks are kept as objects in style["_children"] and become ids once the
        pipeline numbers the blocks."""
        sc = self.cfg.get("structure") or {}
        if not sc.get("enabled"):
            return blocks
        blocks = self._toc(blocks, pages, sc)
        self._forms(blocks, pages, sc)
        blocks = self._notices_examples(blocks, sc)
        blocks = self._key_values(blocks, pages, sc)
        blocks = evidence.apply(self, blocks)    # bookmarks, printed toc, typography of the sure headings
        self._definition_extras(blocks, sc)
        self._legal_emphasis(blocks, raw_doc, sc)
        self._section_paths(blocks, sc)
        self._term_refs(blocks, sc)
        return blocks

    @staticmethod
    def _first_line(b: Block) -> str:
        return (b.text or "").strip().split("\n", 1)[0].strip()

    @staticmethod
    def _row_text(row: list[str]) -> str:
        """The cells of a table row as one line. A spanning cell comes back repeated in every column it covers
        ("25 | 25 | 25 | 25"), or a column holds part of its neighbour: a cell equal to a kept one, or a longer
        cell contained in one, is dropped (a short cell, a page number, may well sit inside a title)."""
        kept = []
        for c in (c.strip() for c in row):
            n = _norm_for_match(c)
            if c and not any(n == _norm_for_match(k) or (len(n) >= 8 and n in _norm_for_match(k)) for k in kept):
                kept.append(c)
        return " ".join(kept)

    def _toc(self, blocks, pages, sc) -> list[Block]:
        """A page opened by "Indice"/"Sommario": the blocks after the title are toc entries; a table there (or one
        Docling labels document_index) gives one entry per row. The next page goes on if most of its blocks end
        with a page number."""
        open_rx = [re.compile(p) for p in sc["toc_patterns"]]
        inline_rx = [re.compile(p) for p in sc["toc_inline_patterns"]]
        pageref = re.compile(sc["toc_pageref"])
        toc_pages, start = {}, {}
        for b in blocks:
            t = b.text.strip()
            # the title alone, or in capitals inside a short block (a header the parser glued to it)
            if b.type in ("text", "heading") and ((len(t) <= 40 and any(rx.match(self._first_line(b)) for rx in open_rx))
                                                  or (len(t) <= 200 and any(rx.search(t) for rx in inline_rx))):
                if b.page not in start:
                    start[b.page] = b.bbox[1]
                    toc_pages[b.page] = b
        for p in list(start):
            nxt = [b for b in blocks if b.page == p + 1 and b.type in ("text", "list_item", "heading")]
            if nxt and sum(bool(pageref.search(b.text)) for b in nxt) >= 0.6 * len(nxt):
                start[p + 1] = -1.0
        out = []
        for b in blocks:
            in_zone = b.page in start and b.bbox[1] > start[b.page] and b is not toc_pages.get(b.page)
            if b.type == "table" and b.rows and (in_zone or b.style.get("document_index")):
                parts = b.style.get("row_parts") or [0] * len(b.rows)
                rows = [(r, k) for r, k in zip(b.rows, parts) if any(c.strip() for c in r)]
                by_part = defaultdict(list)
                for i, (_, k) in enumerate(rows):
                    by_part[k].append(i)
                for i, (r, k) in enumerate(rows):
                    pr, idx = b.prov[k], by_part[k]          # rows of one part share its bbox, one slice each
                    x0, y0, x1, y1 = pr.bbox
                    h, j = (y1 - y0) / len(idx), idx.index(i)
                    out.append(Block(f"{b.id}t{i}", "toc_entry", self._row_text(r),
                                     [Prov(pr.page, [x0, y0 + j * h, x1, y0 + (j + 1) * h])], flags=["toc_from_table"],
                                     source="rules", confidence=0.85))
                self.report["toc_entries"] += len(rows)
                continue
            if in_zone and b.type in ("text", "list_item", "heading") and b.text.strip():
                b.type, b.heading_hint, b.source, b.confidence = "toc_entry", None, "rules", 0.85
                self.report["toc_entries"] += 1
            out.append(b)
        return out

    def _forms(self, blocks, pages, sc):
        """Pages of a form to fill in (proposal forms): many short capital labels and blank lines. On such pages
        the field labels are form_field; headings (section bars) stay headings."""
        blank = re.compile(r"_{3,}")
        def fieldlike(b):
            t = b.text.strip()
            letters = [c for c in t if c.isalpha()]
            caps = sum(c.isupper() for c in letters) / len(letters) if letters else 0
            return bool(blank.search(t)) or (0 < len(t) <= sc["form_max_chars"] and len(letters) >= 2 and caps >= 0.7)
        by_page = defaultdict(list)
        for b in blocks:
            if b.type in ("text", "list_item"):
                by_page[b.page].append(b)
        for p, pb in by_page.items():
            fields = [b for b in pb if fieldlike(b) and b.type == "text"]   # bulleted questions stay list items
            if len(fields) >= sc["form_min_fields"] and len(fields) >= sc["form_min_share"] * len(pb):
                for b in fields:
                    b.type, b.source, b.confidence = "form_field", "rules", 0.8
                self.report["form_fields"] += len(fields)
                self.report["form_pages"] += 1

    def _absorb(self, b: Block, blocks: list[Block], i: int, sc, kinds, stop_rx) -> set:
        """Append to b the blocks that follow it (of the given kinds) up to a stop; returns their ids."""
        stop = ("definition", "example", "notice", "formula", "key_value", "toc_entry", "form_field", "table", "heading")
        taken = set()
        for c in blocks[i + 1:i + 1 + sc["max_children"]]:
            if c.type == "figure":                   # an icon inside the box
                continue
            if (c.type in stop or c.type not in kinds or c.page > b.page + 1
                    or any(rx.match(self._first_line(c)) for rx in stop_rx)):
                break
            b.text = b.text.rstrip() + "\n" + c.text.strip()
            b.prov = b.prov + [pr for pr in c.prov if pr.page != b.page]
            taken.add(c.id)
        if taken:
            b.flags.append("merged")
        return taken

    def _notices_examples(self, blocks, sc) -> list[Block]:
        """Warnings and explanation boxes ("Avvertenza", the KID comprehension alert, "Come funziona ...?") become
        notice, formulas ("Danno liquidabile = ...") formula, worked examples ("Esempio", "ESEMPIO:") example.
        A one-line notice title ending in "?" takes the plain text that follows it (its explanation); a one-line
        example title takes the text and list items that follow it: the box is one block, as in the silver standard."""
        notice_rx = [re.compile(p) for p in sc["notice_patterns"]]
        example_rx = [re.compile(p) for p in sc["example_patterns"]]
        formula_rx = [re.compile(p) for p in sc["formula_patterns"]]
        title = lambda b: "\n" not in b.text.strip() and len(b.text.strip()) <= sc["title_max_chars"]
        taken = set()
        for i, b in enumerate(blocks):
            if b.id in taken or b.type not in ("text", "list_item", "heading") or not b.text.strip():
                continue
            first = self._first_line(b)
            if any(rx.match(first) for rx in example_rx):
                b.type, b.heading_hint, b.source, b.confidence = "example", None, "rules", 0.8
                self.report["examples"] += 1
                if title(b):
                    taken |= self._absorb(b, blocks, i, sc, ("text", "list_item"), example_rx + notice_rx + formula_rx)
            elif any(rx.match(first) for rx in notice_rx):
                b.type, b.heading_hint, b.source, b.confidence = "notice", None, "rules", 0.8
                self.report["notices"] += 1
                if title(b) and b.text.rstrip().endswith("?"):
                    taken |= self._absorb(b, blocks, i, sc, ("text",), example_rx + notice_rx + formula_rx)
            elif b.type == "text" and len(b.text) <= sc["formula_max_chars"] and any(rx.search(b.text) for rx in formula_rx):
                b.type, b.source, b.confidence = "formula", "rules", 0.8
                self.report["formulas"] += 1
        return [b for b in blocks if b.id not in taken]

    def _key_values(self, blocks, pages, sc) -> list[Block]:
        """DIP boxes: a short label in a narrow left column, its content on the right. Each right-hand block goes to
        the label nearest to it vertically; the label becomes key_value (key = label, text = the first content
        block) and the other content blocks are its children, placed right after it. Only on pages with at least
        two such labels, so an ordinary page with a short title beside a paragraph is left alone."""
        out_order = {}
        consumed = set()
        by_page = defaultdict(list)
        for b in blocks:
            by_page[b.page].append(b)
        for p, pb in by_page.items():
            w = pages[p][0] or 1
            def is_label(b):
                t = clean_text(b.text)
                return (b.type in ("text", "heading") and 0 < len(t) <= sc["key_max_chars"]
                        and len(re.findall(r"[^\W\d_]", t)) >= 3          # not a scale cell ("1" ... "7")
                        and b.text.strip().count("\n") < 4 and not t.endswith((".", ";", ",", ":"))
                        and (b.bbox[2] - b.bbox[0]) <= sc["key_max_width"] * w and b.bbox[2] <= 0.5 * w)
            labels = [b for b in pb if is_label(b)]
            if len(labels) < 2:
                continue
            edge = min(l.bbox[2] for l in labels)
            # in a label grid the left column holds labels only; a two-column page has paragraphs there too
            left = [b for b in pb if b.bbox[0] < edge - 5 and b.bbox[2] <= 0.55 * w
                    and b.type not in ("figure", "page_header", "page_footer") and b.text.strip()]
            if len(labels) < sc["key_min_label_share"] * len(left):
                continue
            values = [b for b in pb if b not in labels and b.bbox[0] >= edge - 5
                      and b.type in ("text", "list_item", "notice", "example")
                      and (b.bbox[2] - b.bbox[0]) < 0.95 * w]
            gap = lambda l, v: max(0.0, l.bbox[1] - v.bbox[3], v.bbox[1] - l.bbox[3])
            assigned = defaultdict(list)
            for v in values:
                beside = [l for l in labels if l.bbox[2] <= v.bbox[0] + 5]     # the content starts right of its label
                if not beside:
                    continue
                l = min(beside, key=lambda l: (gap(l, v), l.bbox[1]))
                if gap(l, v) <= sc["key_max_gap"]:
                    assigned[l.id].append(v)
            pairs = [(l, sorted(assigned[l.id], key=lambda v: (v.bbox[1], v.bbox[0]))) for l in labels if assigned[l.id]]
            if len(pairs) < 2:
                continue
            for l, vs in pairs:
                first, rest = vs[0], vs[1:]
                l.key, l.text = clean_text(l.text), first.text
                l.type, l.heading_hint, l.source, l.confidence = "key_value", None, "rules", 0.75
                l.prov = l.prov + [pr for pr in first.prov if pr.page != l.page] or l.prov
                box = [min(l.bbox[0], first.bbox[0]), min(l.bbox[1], first.bbox[1]),
                       max(l.bbox[2], first.bbox[2]), max(l.bbox[3], first.bbox[3])]
                l.prov[0] = Prov(l.page, box)
                l.style["_children"] = rest
                consumed.add(first.id)
                out_order[l.id] = rest
                self.report["key_values"] += 1
        if not out_order:
            return blocks
        moved = {c.id for kids in out_order.values() for c in kids}
        out = []
        for b in blocks:
            if b.id in consumed or b.id in moved:
                continue
            out.append(b)
            out.extend(out_order.get(b.id, []))
        return out

    def _definition_extras(self, blocks, sc):
        """Aliases of a term ("Carenza - Termini di Carenza", "Appaltatore/Subappaltatore", "(c.d. NAV)"), each a
        substring of it; children = the lists, notes and paragraphs right after a definition, up to the next
        definition or heading on the same or next page."""
        alias_rx = re.compile(r"\((?:o|c\.\s?d\.|cd|detta anche|detto anche|anche detta|anche detto|ovvero)\s+[“\"«]?(.+?)[”\"»]?\s*\)")
        stop = ("definition", "heading", "key_value", "toc_entry", "form_field", "table", "figure")
        boxes = ("notice", "example", "formula")
        taken = set()
        for i, b in enumerate(blocks):
            if b.type != "definition" or not b.term or b.id in taken:
                continue
            t, aliases = b.term, []
            parts = [x.strip() for x in re.split(r"\s+[-–]\s+", t)]
            aliases += parts[1:] if len(parts) > 1 else []
            if "/" in t and " " not in t.strip():
                aliases += [x for x in t.split("/") if len(x) >= 3]
            aliases += [m.group(1).strip() for m in alias_rx.finditer(t)]
            m = re.search(r"\(([A-ZÀ-Ú][^()]{2,40})\)\s*$", t)         # "Danno Indennizzabile (Indennizzo)"
            aliases += [m.group(1).strip()] if m else []
            prep = r"(?:di|del|della|dei|degli|delle|a|al|da|in|per|con)"
            weak = lambda a: (re.match(rf"(?i){prep}\b", a) or re.search(rf"(?i)\b{prep}$", a)   # "(Spese di)"
                              or (" " not in a and a[:1].islower()))     # "di performance", "amministrativi"
            b.aliases = [a for a in dict.fromkeys(aliases) if a and a != t and a in t and not weak(a)]
            self.report["definition_aliases"] += len(b.aliases)
            kids, boxed = [], False
            for c in blocks[i + 1:i + 1 + sc["max_children"]]:
                if c.type in stop or c.page > b.page + 1:
                    break
                if c.type in boxes:                  # explanation, formula, worked example of the entry
                    kids.append(c)
                    boxed = True
                    continue
                # a list or a paragraph of the entry is part of its text; a paragraph only when the entry
                # announces it or it goes on in lower case (otherwise it may be an entry the rules missed)
                if boxed or (c.type == "text" and not (b.text.rstrip().endswith(":") or c.text.strip()[:1].islower())):
                    break
                b.text = b.text.rstrip() + "\n" + c.text.strip()
                b.prov = b.prov + [pr for pr in c.prov if pr.page != b.page]
                taken.add(c.id)
                self.report["definition_parts_merged"] += 1
            if kids:
                b.style["_children"] = kids
                self.report["definition_children"] += len(kids)
        blocks[:] = [b for b in blocks if b.id not in taken]

    def _legal_emphasis(self, blocks, raw_doc, sc):
        """Body text set in bold: the conditions mark that way the clauses on forfeiture, nullity and limits of
        cover (flag legal_emphasis). Bold comes from the block's own style (PyMuPDF) or, for other parsers, from the
        PyMuPDF blocks of the same PDF that overlap it."""
        raw_bold = defaultdict(list)
        for r in (raw_doc.blocks if raw_doc else []):
            if r.style.get("bold") and len(r.text.strip()) >= sc["emphasis_min_chars"]:
                raw_bold[r.page].append(r)
        def overlap(a, b):
            ix = min(a[2], b[2]) - max(a[0], b[0])
            iy = min(a[3], b[3]) - max(a[1], b[1])
            area = (b[2] - b[0]) * (b[3] - b[1])
            return ix * iy / area if ix > 0 and iy > 0 and area > 0 else 0.0
        for b in blocks:
            if b.type not in ("text", "list_item", "definition", "key_value", "notice") or len(b.text.strip()) < sc["emphasis_min_chars"]:
                continue
            bold = b.style.get("bold") or any(overlap(b.bbox, r.bbox) >= 0.5 for r in raw_bold.get(b.page, []))
            if bold:
                b.flags.append("legal_emphasis")
                self.report["legal_emphasis"] += 1

    def _section_paths(self, blocks, sc):
        """section_path of every block: the titles of the headings above it. Level: section 1, article 2, clause
        2 + its depth (4.1 -> 3), any other heading 4 (a sub-title that the next numbered heading closes), or the
        level the document's own evidence gave it (evidence.heading_level)."""
        def level(h):
            return evidence.heading_level(h.heading_hint)
        stack, cut = [], sc["path_title_chars"]
        for b in blocks:
            if b.type == "heading":
                lv = level(b)
                stack = [(l, t) for l, t in stack if l < lv]
                b.section_path = " > ".join(t for _, t in stack) or None
                stack.append((lv, clean_text(b.text)[:cut]))
            else:
                b.section_path = " > ".join(t for _, t in stack) or None

    @staticmethod
    def _term_pattern(term: str) -> str:
        """Regex for a term and its plural / gender forms: the last vowel of each word may change
        (Sinistro/Sinistri, Franchigia/Franchigie, Intervento chirurgico/Interventi chirurgici, Premio/Premi)."""
        words = []
        for k, w in enumerate(term.split()):
            if len(w) >= 4 and w.isalpha() and w[-1].lower() in "aeio":
                stem = w[:-1]
                body = (re.escape(stem) + ("h?" if stem[-1].lower() in "cg" else "")
                        + ("[aeio]?" if stem[-1].lower() == "i" else "[aeio]"))
            else:
                stem, body = w, re.escape(w)
            # the initial of the term keeps its case; the rest does not ("Limite di indennizzo" / "Limite di Indennizzo")
            if k == 0 and stem[:1].isalpha():
                n = len(re.escape(stem[:1]))
                words.append(body[:n] + (f"(?i:{body[n:]})" if body[n:] else ""))
            else:
                words.append(f"(?i:{body})")
        return r"(?<!\w)" + r"\s+".join(words) + r"(?!\w)"

    def _term_refs(self, blocks, sc):
        """Defined terms used in the text of every block (and of other definitions: cross-references).
        A term written with a capital in the glossary must appear with it; a glossary in capitals (ADEGUATEZZA)
        matches any case. When several glossaries define the term, the one whose title names the block's section
        ("Glossario valido per la sezione Assistenza") wins, else the first. Links are kept as objects in
        style["_term_refs"] until the pipeline numbers the blocks."""
        tc = sc.get("term_refs") or {}
        if not tc.get("enabled"):
            return
        stop = {x.casefold() for x in tc.get("stoplist", [])}
        entries = defaultdict(list)                    # surface (term or alias) -> definitions, in document order
        for b in blocks:
            if b.type == "definition" and b.term:
                for name in [b.term] + list(b.aliases):
                    name = clean_text(name)
                    if len(name) >= tc["min_chars"] and name.casefold() not in stop:
                        entries[name].append(b)
        if not entries:
            return
        names = sorted(entries, key=len, reverse=True)              # longest first: "Intervento chirurgico ambulatoriale"
        groups = {}
        for upper in (False, True):
            part = [n for n in names if n.isupper() == upper]
            if part:
                rx = "|".join(f"(?P<t{names.index(n)}>{self._term_pattern(n)})" for n in part)
                groups[upper] = re.compile(rx, re.I if upper else 0)

        def scope(d: Block) -> str | None:
            m = re.search(r"(?i)\bsezione\s+(.+)$", d.glossary or "")
            return m.group(1).strip().casefold() if m else None

        def find(b: Block, text: str) -> list[tuple]:
            hits = []
            for rx in groups.values():
                for m in rx.finditer(text):
                    hits.append((m.start(), m.end(), names[int(m.lastgroup[1:])]))
            refs, last = [], -1
            path = (b.section_path or "").casefold()
            for start, end, name in sorted(hits, key=lambda h: (h[0], -(h[1] - h[0]))):
                cands = [d for d in entries[name] if d is not b]
                if start < last or not cands:
                    continue
                d = next((d for d in cands if scope(d) and scope(d) in path), None) \
                    or next((d for d in cands if not scope(d)), cands[0])
                refs.append((d.term, d, start, end))
                last = end
            return refs

        for b in blocks:
            if b.type in ("heading", "toc_entry", "form_field", "figure"):
                continue
            if b.rows:                                 # tables: per cell, with its row and column (like values)
                refs = [(*ref, i, j) for i, row in enumerate(b.rows) for j, cell in enumerate(row)
                        for ref in find(b, cell)]
            else:
                refs = [(*ref, None, None) for ref in find(b, b.text or "")]
            if refs:
                b.style["_term_refs"] = refs
                self.report["term_refs"] += len(refs)
                self.report["blocks_with_term_refs"] += 1
