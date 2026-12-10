"""Segment any PDF parsed by navisio_parsing, with no manual step.

    python segment_auto.py parsed.json -o out/            # one document
    python segment_auto.py outputs_dir/ -o out/            # every *.json in a folder, plus summary.csv

For each document:
  1. check the parser JSON (schema version, blocks, provenance)
  2. choose the profile: a product profile in profiles/ whose `match` fits the document, otherwise a profile
     inferred from the document itself (infer_profile: the parser's heading markers and numbering, no
     insurer-specific patterns)
  3. segment, audit the block accounting, build the retrieval chunks
  4. give a state (safe / uncertain / failed) with its reasons
  5. write <name>/segments.json, segments_audit.json, segments_outline.txt, chunks.json, profile.yaml (the profile
     used: an inferred one is a starting point for a product profile) and report.json

From Python: result = segment_auto(load_parsed(path)); write_result(result, out_dir / name).
"""
import argparse
import collections
import csv
import json
import re
from pathlib import Path

import yaml

from segment_parsed import (check_profile, config_from_path, load_parsed, make_retrieval_chunks, outline,
                            segment_document)
from segment_rules import number_depth

PROFILES = Path(__file__).resolve().parent / "profiles"
SCHEMAS = {"1.0"}                    # navisio_parsing schema versions this code reads
INDEX_HEADINGS = 5                   # a page with this many numbered headings and almost no text is an index
INDEX_TEXT = 50                      # characters of body text per numbered heading, at most, on an index page
MATCH_PAGES = 3                      # a product profile's `match.text` is searched in the first pages
NUMBERED = ("section", "article", "clause")
# Headings that are body text, for any insurer: lead-ins ("Sono esclusi i danni:"), sentences, list items,
# lines continuing a sentence, and lines too long to be a title.
TEXT_HEADING = r"^(?:[a-z(•·\-–]|\d+\)|[a-z]\)|[a-z]\.\s)|[:.;,]$|^.{121,}$"
# A numbered heading that is a list item citing an article ('2.5 "Eventi assicurati";'), not the article
CITATION = r"^(?!(?:\S+\s+){1,3}[\"“«])(?!.*[;,]$)"
SUBHEADING = r"^(?![a-z(•·\-–]|\d+\)|[a-z]\)|[a-z]\.\s)(?!.*[:.;,]$).{1,120}$"   # any other title, not body text
GLOSSARY = r"(?i)^(?:glossario|definizioni)\b"
QUESTION = r"^[A-ZÀ-Ù][^?]{2,135}\?(?:\s.*)?$"        # IVASS layout: "Che cosa è assicurato?"
CAPITALS = r"^(?=[^a-zà-ù]*$)(?=(?:.*[A-ZÀ-Ù]){4})[A-ZÀ-Ù].{3,100}$"   # an unnumbered title in capitals
# A numbered heading that is only its number ("ART. 1", "Art. 3 -", "2.4"): its title is the next heading block
NUMBER_ONLY = r"(?i)^(?:art(?:icolo)?\.?\s*)?\d+(?:[.\-/]\d+)*[.)]?\s*[-–:.]?\s*$"
TITLE_AFTER_NUMBER = dict(heading_regex=NUMBER_ONLY, block_types=["heading"], max_blocks=1,
                          over_types=["title", "question", "subheading"])
GLOSSARY_CLOSES = ["title", "question", "article", "clause"]   # headings that end an open glossary
# State thresholds
MIN_UNITS = 5                        # fewer numbered articles/clauses: the structure was not found
MAX_GAP_SHARE = 0.10                 # numbering gaps per numbered unit
MAX_REVIEW_SHARE = 0.10              # segments flagged for review
MAX_EMPTY_SHARE = 0.10               # numbered articles/clauses with no text and no children (title split off)
MIN_BODY_SHARE = 0.80                # text of the conditions inside a heading's segment (not in front matter)


def check_schema(data):
    if str(data.get("schema_version")) not in SCHEMAS:
        raise ValueError(f"Parser schema {data.get('schema_version')!r} not supported (supported: {sorted(SCHEMAS)})")
    return data


def _first_pages_text(data, pages=MATCH_PAGES):
    return "\n".join(b["text"] for b in data["blocks"] if min(p["page"] for p in b["prov"]) <= pages)


def match_profile(data, profiles_dir=PROFILES):
    """The product profile whose `match` fits: `text` (regex searched in the first pages) and/or `carrier`
    (the parser's carrier). None when no profile, or more than one, fits."""
    text, found = _first_pages_text(data), []
    for path in sorted(Path(profiles_dir).glob("*.yaml")):
        if path.name.startswith("_"):
            continue
        cfg = config_from_path(path)
        m = cfg.get("match") or {}
        if not m:
            continue
        if "text" in m and not re.search(m["text"], text):
            continue
        if "carrier" in m and m["carrier"] != data.get("carrier"):
            continue
        found.append((path, cfg))
    return found[0] if len(found) == 1 else None


def _numbered_headings(data):
    for b in data["blocks"]:
        h = b.get("heading_hint") or {}
        if b["type"] == "heading" and h.get("marker") in NUMBERED:
            yield b, h["marker"], number_depth(h.get("number"))


def body_start_page(data):
    """First page of the conditions; earlier pages (cover, DIP, index) are front matter. It is the first of:
    a definition; a glossary heading followed by a definition within a page; a numbered heading, not on an
    index page (marked by the parser, or numbered headings with almost no text), that opens a run (3 more numbered headings within 3 pages; a stray one is not the start)."""
    page = lambda b: b["prov"][0]["page"]
    toc = {p["page"] for b in data["blocks"] if b["type"] == "toc_entry" for p in b["prov"]}
    heads, text = collections.Counter(page(b) for b, _, _ in _numbered_headings(data)), collections.Counter()
    for b in data["blocks"]:
        if b["type"] not in ("heading", "toc_entry", "page_header", "page_footer"):
            text[page(b)] += len(b["text"])
    toc |= {p for p, n in heads.items() if n >= INDEX_HEADINGS and text[p] < INDEX_TEXT * n}   # unmarked index
    defs = sorted(page(b) for b in data["blocks"] if b["type"] == "definition")
    starts = defs[:1]
    starts += [page(b) for b in data["blocks"] if b["type"] == "heading" and re.match(GLOSSARY, b["text"])
               and any(page(b) <= p <= page(b) + 1 for p in defs)]
    num = sorted(page(b) for b, _, _ in _numbered_headings(data) if page(b) not in toc)
    starts += [p for i, p in enumerate(num) if len([q for q in num[i + 1:i + 4] if q <= p + 3]) == 3][:1]
    return min(starts, default=1)


# A glossary term that is a unit number ("NC. 1", "Art. 3", "RCL. 2.1", "1.4"), optionally followed by the title
NUMBERED_TERM = r"^(?:(?i:art(?:icolo)?)|[A-Z]{1,6})?\.?\s*(\d+(?:\.\d+)*)\.?\s*(?:[-–:]\s*(.+))?$"
BULLET = r"^[»•▪►■◦]\s*"             # a glossary entry printed as a bulleted heading ("» Assicurato")
TITLE_CHARS = 150                     # a definition text this short, after a numbered term, is the unit's title
MINI_INDEX = 3                        # consecutive numbered headings with no text between: a section's own index


def repair_parser_blocks(data):
    """Parser misreadings that change the structure, undone on a copy of the blocks (inferred profiles only;
    besides the two below: section mini-indexes, _mini_indexes, and numbered paragraphs, _numbered_paragraphs):
    - a "definition" whose term is a unit number ("NC. 1 - Dichiarazioni…": a glossary the parser never closed)
      is the heading of an article/clause: one heading block "NC. 1 - Dichiarazioni…", or, when the term already
      holds the title and the text is the body, a heading (the term) followed by a text block `<id>_body`;
    - a heading starting with a bullet inside a glossary (after a glossary heading, before the next numbered,
      capitals or question heading) is a glossary entry: a definition with the bullet-less text as its term.
    Returns (data copy, counts)."""
    blocks, counts, glossary = [], collections.Counter(), None
    for b in data["blocks"]:
        text = " ".join(b["text"].split())
        m = re.match(NUMBERED_TERM, " ".join((b.get("term") or "").split())) if b["type"] == "definition" else None
        if m:
            hint = dict(marker="article", number=m.group(1), source="repaired_definition")
            base = {k: v for k, v in b.items() if k not in ("term", "glossary")}
            first, _, rest = b["text"].strip().partition("\n")
            if m.group(2) is None and not rest and len(text) <= TITLE_CHARS and text.endswith("."):
                # a reference inside a sentence ("…articolo NC.4 - Diminuzione del rischio e il premio minimo.")
                blocks.append({**base, "type": "text", "text": f"{b['term']} - {b['text']}", "heading_hint": None})
                counts["numbered_definitions_as_text"] += 1
                continue
            if m.group(2) is None and rest and len(first) <= TITLE_CHARS:  # "RCL. 8" + "Massimale\na. L'assicurazione…"
                blocks.append({**base, "type": "heading", "text": f"{b['term']} - {first}", "heading_hint": hint})
                blocks.append({**base, "id": f"{b['id']}_body", "type": "text", "text": rest, "heading_hint": None,
                               "flags": list(b.get("flags", [])) + ["split_from_definition"]})
                counts["numbered_definitions_as_headings"] += 1
                continue
            if m.group(2) is None and len(text) <= TITLE_CHARS:          # "NC. 1" + "Dichiarazioni relative…"
                blocks.append({**base, "type": "heading", "text": f"{b['term']} - {b['text']}", "heading_hint": hint})
            else:                                                       # "RCL. 1 - Che cosa si assicura" + body
                blocks.append({**base, "type": "heading", "text": b["term"], "heading_hint": hint})
                blocks.append({**base, "id": f"{b['id']}_body", "type": "text", "heading_hint": None,
                               "flags": list(b.get("flags", [])) + ["split_from_definition"]})
            counts["numbered_definitions_as_headings"] += 1
            continue
        if b["type"] == "heading":
            marker = (b.get("heading_hint") or {}).get("marker")
            if re.match(GLOSSARY, text):
                glossary = text
            elif glossary and re.match(BULLET, text):
                term = re.sub(BULLET, "", text)
                blocks.append({**b, "type": "definition", "term": term, "glossary": glossary, "heading_hint": None})
                counts["bulleted_headings_as_definitions"] += 1
                continue
            elif marker in NUMBERED or re.match(CAPITALS, text) or re.match(QUESTION, text):
                glossary = None
        blocks.append(b)
    blocks = _numbered_keys(blocks, counts)
    blocks = _toc_titles(blocks, counts)
    blocks = _long_numbered_headings(blocks, counts)
    blocks = _mini_indexes(blocks, counts)
    blocks = _numbered_paragraphs(blocks, counts)
    blocks = _running_lines(blocks, counts)
    blocks = _article_headings(blocks, counts)
    return {**data, "blocks": blocks}, dict(counts)


# The parser's numbered heading patterns (parsing/config/common.yaml heading_patterns): marker, regex
NUMBERED_HEADINGS = (
    ("section", r"^(?:SEZIONE|Sezione|SEZ\.|Sez\.|CAPITOLO|Capitolo|PARTE|Parte)\s+([IVXLC]+|\d+|[A-Z])\b"),
    ("article", r"^(?:ART\.|Art\.|ARTICOLO|Articolo)\s*(\d+(?:[.\-/]\d+)*)"),
    ("clause", r"^(\d+\.\d+(?:\.\d+)*)\.?\s+\S"))
KEY_CHARS = 120                       # a key longer than this is not a title (the parser's max_chars)


def _numbered_keys(blocks, counts):
    """A key_value whose key is a numbered heading ("1.2. Durata contrattuale": the parser paired the heading
    with a block of the other column as its value) is the heading followed by the value as text, as the
    parser's own evaluation reads a key_value."""
    out = []
    for b in blocks:
        key = _norm(b.get("key") or "") if b["type"] == "key_value" else ""
        hit = next(((mk, m) for mk, rx in NUMBERED_HEADINGS for m in [re.match(rx, key)] if m), None) \
            if key and len(key) <= KEY_CHARS else None
        if hit:
            base = {k: v for k, v in b.items() if k not in ("key", "text", "heading_hint", "children")}
            out.append({**base, "id": f"{b['id']}_key", "type": "heading", "text": b["key"],
                        "heading_hint": dict(marker=hit[0], number=hit[1].group(1), source="numbered_key")})
            out.append({**base, "type": "text", "text": b["text"], "heading_hint": None,
                        "flags": list(b.get("flags", [])) + ["split_numbered_key"]})
            counts["numbered_keys_as_headings"] = counts.get("numbered_keys_as_headings", 0) + 1
            continue
        out.append(b)
    return out


TOC_LEADER = r"\s*(?:\.{3,}|…+)\s*\d*\s*$|\s+\d+\s*$"   # dot leaders and the page number of an index line
# A top part in the index: "2. Responsabilità Civile Auto" (followed by its "2.1 …" entries), "Allegato 1 - …"
TOC_PART = r"^(?:(\d{1,2})\.\s+\S.*|(?:ALLEGATO|Allegato|APPENDICE|Appendice)\s+(\d+|[A-Z])\b.*)$"
TOC_UNIT = r"^(?:(?:ART\.|Art\.|ARTICOLO|Articolo)\s*)?(\d+(?:\.\d+)+)\.?\s+\S"   # "1.13. Obbligo …"


def _alnum(text):
    """Letters and digits only, lower case: "Allegato 3 – Sintesi" = "Allegato 3 - Sintesi"."""
    return re.sub(r"[\W_]+", "", text).lower()


def _toc_titles(blocks, counts):
    """The document's own index as evidence for headings the parser missed:
    - a top part of the index (TOC_PART: a "N. Title" entry followed by "N.1 …" entries, or an annex) printed in
      the body as a block (heading, text, definition, key of a key_value) with the same text, outside the index,
      is that part (a section heading) the first time (compared on letters and digits; a definition "Allegato 1"
      + "Disciplina…" reads as "Allegato 1 - Disciplina…"); the same text again is a running banner (page header);
    - a body text block that starts with a numbered index entry and goes on ("1.13. Obbligo distruzione di
      Certificato e Carta Verde In caso di modifiche…") is that heading followed by its text."""
    toc = [re.sub(TOC_LEADER, "", _norm(b["text"])) for b in blocks if b["type"] == "toc_entry"]
    parts, parts_num = {}, {}                        # letters and digits of the title -> title; title -> number
    for k, t in enumerate(toc):
        m = re.match(TOC_PART, t)
        if m and (m.group(2) or (k + 1 < len(toc) and re.match(rf"^{m.group(1)}\.\d", toc[k + 1]))):
            parts[_alnum(t)], parts_num[t] = t, m.group(1) or m.group(2)
    units = {t: re.match(TOC_UNIT, t).group(1) for t in toc if re.match(TOC_UNIT, t) and len(t) <= KEY_CHARS}
    if not parts and not units:
        return blocks
    seen, out = set(), []
    for b in blocks:
        hint = b.get("heading_hint") or {}
        if b["type"] == "toc_entry" or hint.get("marker") in NUMBERED:
            out.append(b)
            continue
        text = _norm(b["text"])
        key = _norm(b.get("key") or "") if b["type"] == "key_value" else ""
        term = f"{b['term']} - {b['text']}" if b["type"] == "definition" and b.get("term") else ""   # "Allegato 1"
        base = {k: v for k, v in b.items() if k not in ("key", "text", "heading_hint", "term", "glossary", "children")}
        title = parts.get(_alnum(text)) or parts.get(_alnum(key)) or parts.get(_alnum(term))
        if title:
            head_text = b["key"] if key and _alnum(key) in parts else term or b["text"]
            if title not in seen:
                hint = dict(marker="section", number=parts_num[title], source="toc_part")
                head = {**base, "type": "heading", "text": head_text, "heading_hint": hint}
                counts["toc_parts_as_sections"] = counts.get("toc_parts_as_sections", 0) + 1
            else:
                head = {**base, "type": "page_header", "text": head_text, "heading_hint": None}
                counts["toc_parts_repeated_as_headers"] = counts.get("toc_parts_repeated_as_headers", 0) + 1
            seen.add(title)
            if key and _alnum(key) in parts:
                out.append({**head, "id": f"{b['id']}_key"})
                out.append({**base, "type": "text", "text": b["text"], "heading_hint": None})
            else:
                out.append(head)
            continue
        unit = next((t for t in units if text.startswith(t + " ")), None) if b["type"] in ("text", "list_item") else None
        if unit:
            start = re.match(r"\s*" + r"\s+".join(map(re.escape, unit.split())), b["text"]).end()   # exact text
            out.append({**base, "id": f"{b['id']}_title", "type": "heading", "text": b["text"][:start].strip(),
                        "heading_hint": dict(marker="clause" if "." in units[unit] else "article", number=units[unit],
                                             source="toc_unit")})
            out.append({**base, "type": b["type"], "text": b["text"][start:].strip(), "heading_hint": None,
                        "flags": list(b.get("flags", [])) + ["split_toc_title"]})
            counts["toc_titles_split"] = counts.get("toc_titles_split", 0) + 1
            continue
        out.append(b)
    return out


def _long_numbered_headings(blocks, counts):
    """A heading block "1.8. Dichiarazioni inesatte … di un Sinistro" longer than the parser's numbered-heading
    limit (KEY_CHARS) and not ending as a sentence is still that numbered heading."""
    out = []
    for b in blocks:
        hint, text = b.get("heading_hint") or {}, _norm(b["text"])
        m = re.match(NUMBERED_HEADINGS[2][1], text) if b["type"] == "heading" and hint.get("marker") not in NUMBERED else None
        if m and len(text) > KEY_CHARS and not re.search(r"[.:;,]$", text):
            b = {**b, "heading_hint": dict(marker="clause", number=m.group(1), source="long_numbered_heading")}
            counts["long_numbered_headings"] = counts.get("long_numbered_headings", 0) + 1
        out.append(b)
    return out


RUNNING_PAGES = 5                   # a line printed alone on this many pages is a running header/footer
RUNNING_CHARS = 15                    # ... and at least this long (not "-" or "Fabbricati")
# The parser's section heading pattern (parsing/config/common.yaml heading_patterns, marker section)
SECTION = r"^(?:SEZIONE|Sezione|SEZ\.|Sez\.|CAPITOLO|Capitolo|PARTE|Parte)\s+([IVXLC]+(?:\s[IVXLC]+)?|\d+|[A-Z])\b"


def _norm(text):
    return " ".join(text.split())


def _page(b):
    return min(p["page"] for p in b["prov"]) if b.get("prov") else None


def _running_lines(blocks, counts):
    """Running headers/footers the parser kept as content (OCR pages: "Allianz Global Life dac – Sede secondaria
    di Trieste" on every page):
    - a glossary definition repeated with the same term and text on RUNNING_PAGES pages is a page header;
    - a heading that starts with a running line (a text block printed alone on RUNNING_PAGES pages) and goes on
      is split: the running line (page header) and the heading after it, a section when it reads as one.
    Plain repeated text and repeated headings are left alone: lead-ins and garanzia titles repeat too."""
    alone, defs = collections.defaultdict(set), collections.defaultdict(set)
    for b in blocks:
        if b["type"] in ("text", "caption") and len(_norm(b["text"])) >= RUNNING_CHARS:
            alone[_norm(b["text"])].add(_page(b))
        elif b["type"] == "definition":
            defs[(_norm(b.get("term") or ""), _norm(b["text"]))].add(_page(b))
    running = sorted((t for t, p in alone.items() if len(p) >= RUNNING_PAGES), key=len, reverse=True)
    out = []
    for b in blocks:
        text = _norm(b["text"])
        if b["type"] == "definition" and len(defs[(_norm(b.get("term") or ""), text)]) >= RUNNING_PAGES:
            out.append({**b, "type": "page_header", "heading_hint": None})
            counts["running_definitions_as_headers"] = counts.get("running_definitions_as_headers", 0) + 1
            continue
        head = next((t for t in running if text.startswith(t + " ")), None) if b["type"] == "heading" else None
        if head:
            rest = text[len(head):].strip()
            m = re.match(SECTION, rest)
            hint = dict(marker="section", number=m.group(1).replace(" ", ""), source="split_running_line") if m \
                else b.get("heading_hint")
            base = {k: v for k, v in b.items() if k not in ("text", "heading_hint")}
            out.append({**base, "id": f"{b['id']}_running", "type": "page_header", "text": head, "heading_hint": None})
            out.append({**base, "text": rest, "heading_hint": hint,
                        "flags": list(b.get("flags", [])) + ["split_running_line"]})
            counts["running_lines_split"] = counts.get("running_lines_split", 0) + 1
            continue
        out.append(b)
    return out


# An article heading "Art. 10 – Posso recedere…" after the end of the previous sentence or stray punctuation
# in the same block ("…inviata dal Contraente. Art. 10 –…", ". Art. 3 –…"), as OCR pages give them
ART_IN_BLOCK = r"^(.*?[.;:?]|)\s*((?:ART\.|Art\.|ARTICOLO|Articolo)\s*(\d+(?:\s\d)?)\s*[-–].*)$"
SPLIT_NUMBER = r"^(?:ART\.|Art\.|ARTICOLO|Articolo)\s*(\d)\s(\d)\s*[-–]"   # "Art. 3 3 –": number 33 split by OCR
MIN_ARTICLES = 5                      # "Art. N" headings the parser found, for the document to number that way


def _article_headings(blocks, counts):
    """In a document whose articles are "Art. N –" headings (MIN_ARTICLES found by the parser): a heading the
    parser did not mark as an article because the article heading follows the end of a sentence or stray
    punctuation in the same block is split (the sentence as text, then the article heading); an article number
    split by a space ("Art. 3 3 –") is joined."""
    arts = sum(1 for b in blocks if b["type"] == "heading" and (b.get("heading_hint") or {}).get("marker") == "article"
               and re.match(r"(?i)^art", _norm(b["text"])))
    if arts < MIN_ARTICLES:
        return blocks
    out = []
    for b in blocks:
        hint, text = b.get("heading_hint") or {}, _norm(b["text"])
        if b["type"] == "heading" and hint.get("marker") == "article" and re.match(SPLIT_NUMBER, text):
            m = re.match(SPLIT_NUMBER, text)
            if str(hint.get("number")) == m.group(1):
                b = {**b, "heading_hint": {**hint, "number": m.group(1) + m.group(2), "source": "joined_number"}}
                counts["article_numbers_joined"] = counts.get("article_numbers_joined", 0) + 1
            out.append(b)
            continue
        m = re.match(ART_IN_BLOCK, text) if b["type"] == "heading" and hint.get("marker") not in NUMBERED else None
        if m:
            pre, head, num = m.group(1).strip(), m.group(2), m.group(3).replace(" ", "")
            base = {k: v for k, v in b.items() if k not in ("text", "heading_hint")}
            if re.search(r"\w", pre):                             # the end of the previous paragraph
                out.append({**base, "id": f"{b['id']}_pre", "type": "text", "text": pre, "heading_hint": None,
                            "flags": list(b.get("flags", [])) + ["split_article_heading"]})
            out.append({**base, "text": head,
                        "heading_hint": dict(marker="article", number=num, source="split_article_heading"),
                        "flags": list(b.get("flags", [])) + ["split_article_heading"]})
            counts["article_headings_split"] = counts.get("article_headings_split", 0) + 1
            continue
        out.append(b)
    return out


# A paragraph numbered inside its article ("2.3 La sussistenza del requisito…"): number, then the sentence
NUMBERED_PARAGRAPH = r"^[.\s]*\d+\s*\.\s*\d+(?:\s*\.\s*\d+)*\.?\s+(\S.*)$"
SENTENCE_WORDS = 8                    # a heading text after its number this long, or ending in . : ;, is a sentence
MIN_PARAGRAPHS = 5                    # numbered paragraphs in the body text needed to call it the document's style


def _numbered_paragraphs(blocks, counts):
    """A document that numbers the paragraphs of its articles ("Art. 2 - …", then "2.1 Il Contratto…", "2.2 …"
    in the body text) has no clauses there: the few such paragraphs the parser marked as clause headings are text
    of their article. The style is the document's: more numbered paragraphs in the body text (MIN_PARAGRAPHS at
    least) than clause headings that read as titles. Only clause headings that read as sentences are changed."""
    def sentence(b):
        m = re.match(NUMBERED_PARAGRAPH, " ".join(b["text"].split()))
        return bool(m) and (len(m.group(1).split()) >= SENTENCE_WORDS or bool(re.search(r"[.:;]$", m.group(1))))
    clause = lambda b: b["type"] == "heading" and (b.get("heading_hint") or {}).get("marker") == "clause" \
        and (number_depth((b.get("heading_hint") or {}).get("number")) or 0) >= 2
    body = sum(1 for b in blocks if b["type"] in ("text", "list_item")
               and re.match(NUMBERED_PARAGRAPH, " ".join(b["text"].split())))
    titles = sum(1 for b in blocks if clause(b) and not sentence(b))
    if body < MIN_PARAGRAPHS or body <= titles:
        return blocks
    out = []
    for b in blocks:
        if clause(b) and sentence(b):
            b = {**b, "type": "text", "heading_hint": None,
                 "flags": list(b.get("flags", [])) + ["numbered_paragraph"]}
            counts["numbered_paragraphs_as_text"] = counts.get("numbered_paragraphs_as_text", 0) + 1
        out.append(b)
    return out


def _mini_indexes(blocks, counts):
    """A section's own index printed under its title (AXA: "1.1 Dichiarazioni…", "1.2 Recesso", … then the
    articles): a run of MINI_INDEX or more numbered headings with nothing between them, most of whose numbers are
    headings again later in the document, is a list of index entries (toc_entry), not empty articles."""
    numbered = lambda b: b["type"] == "heading" and (b.get("heading_hint") or {}).get("marker") in NUMBERED[1:] \
        and (b.get("heading_hint") or {}).get("number")
    out, i = list(blocks), 0
    while i < len(out):
        j = i
        while j < len(out) and numbered(out[j]):
            j += 1
        nums = [str(out[k]["heading_hint"]["number"]) for k in range(i, j)]
        end = next((k for k in range(1, len(nums)) if nums[k] in nums[:k]), len(nums))  # a repeated number: the
        later = lambda e: {str(b["heading_hint"]["number"]) for b in out[i + e:] if numbered(b)}  # real units begin
        while end and nums[end - 1] not in later(end):          # the first real unit right after the index
            end -= 1
        if end >= MINI_INDEX and sum(n in later(end) for n in nums[:end]) >= 0.8 * end:
            for k in range(i, i + end):
                out[k] = {**out[k], "type": "toc_entry"}
            counts["mini_index_entries"] = counts.get("mini_index_entries", 0) + end
            j = i + end
        i = max(j, i + 1)
    return out


def infer_profile(data):
    """A profile built from the document: sections from the parser's section marker; articles at the most
    common shallow numbering depth ("Art. 3" or "2.4"), clauses below it by depth; glossaries; IVASS questions
    and titles in capitals as groups; other headings as sub-headings of the unit they are in. A heading that is
    only a number takes the next heading as its title; a title, question, article or clause ends a glossary."""
    start = body_start_page(data)
    depths = collections.Counter(d for b, m, d in _numbered_headings(data)
                                 if m != "section" and d and b["prov"][0]["page"] >= start)
    total = sum(depths.values())
    base = min((d for d, n in depths.items() if n >= max(3, 0.1 * total)), default=1)
    glossaries = sorted({b["glossary"] for b in data["blocks"] if b["type"] == "definition" and b.get("glossary")})
    titles = [re.escape(" ".join(g.split())) + "$" for g in glossaries]    # the parser's glossary titles
    on = dict(min_page=start)
    rules = [dict(type="glossary", role="part", level=1, regex=GLOSSARY, **on)]
    if titles:                       # the parser's glossary titles, also when the title block is not a heading
        rules.append(dict(type="glossary", role="part", level=1, regex="^(?:" + "|".join(titles) + ")",
                          block_types=["heading", "text"], **on))
    rules.append(dict(type="section", role="part", level=1, markers=["section"], number_from_hint=True, **on))
    deepest = max([base] + list(depths))
    for d in sorted(depths):
        level = 4 + max(0, d - base)
        rules.append(dict(type="article" if d <= base else "clause", role="article" if d <= base else "clause",
                          level=level, markers=["article", "clause"], depth=[d], number_from_hint=True,
                          regex=CITATION, title_continuation=TITLE_AFTER_NUMBER, **on,
                          **({"parent_by_number": True} if d > base else {})))
    rules += [dict(type="title", role="group", level=2, regex=CAPITALS, **on),    # after the numbered rules:
              dict(type="question", role="group", level=3, regex=QUESTION, **on)]  # "ART. 1 - OGGETTO" is numbered
    rules.append(dict(type="subheading", role="clause", level=5 + deepest - base, regex=SUBHEADING, **on))
    return check_profile(dict(document=data.get("doc_id"), long_chars=5000, title_joiner=" ", body_start_page=start,
                              text_heading_regex=TEXT_HEADING, glossary_from_parser=True,
                              glossary_closes=GLOSSARY_CLOSES, rules=rules))


def structure_signals(segments, audit, cfg):
    """Gold-free signs of a wrong structure, as shares (lower is better): numbering gaps and numbered units with no
    text among the numbered articles/clauses, segments to review, conditions' text under no heading."""
    units = [s for s in segments if s["role"] in ("article", "clause") and s["number"]]
    gaps = sum(any(f.startswith("numbering_gap") for f in s["flags"]) and s["number"].split(".")[-1] != "1"
               for s in units)                    # numbering that restarts from 1 is a new part, not a gap
    kids = collections.Counter(s["parent"] for s in segments)
    empty = sum(1 for s in units if not s["text"].strip() and not kids[s["id"]])
    start = cfg.get("body_start_page", 1)
    body = [s for s in segments if s["page"] and s["page"] >= start and s["type"] not in ("toc", "table")]
    chars = sum(len(s["text"]) for s in body)
    loose = sum(len(s["text"]) for s in body if s["type"] == "preamble")
    n = len(units)
    return dict(units=n, gaps=gaps, empty=empty, review=audit["review_segments"], segments=len(segments),
                gap_share=gaps / n if n else 1.0, empty_share=empty / n if n else 1.0,
                review_share=audit["review_segments"] / len(segments) if segments else 1.0,
                loose_share=loose / chars if chars else 0.0)


def state(segments, audit, cfg):
    """safe / uncertain / failed, with the reasons."""
    if not audit["complete_block_accounting"]:
        return "failed", ["blocks missing or duplicated in the segments"]
    g = structure_signals(segments, audit, cfg)
    if g["units"] < MIN_UNITS:
        return "failed", [f"{g['units']} numbered articles/clauses found (< {MIN_UNITS})"]
    reasons = []
    if g["gap_share"] > MAX_GAP_SHARE:
        reasons.append(f"numbering gaps in {g['gaps']}/{g['units']} articles/clauses")
    if g["empty_share"] > MAX_EMPTY_SHARE:
        reasons.append(f"{g['empty']}/{g['units']} numbered articles/clauses with no text")
    if g["review_share"] > MAX_REVIEW_SHARE:
        reasons.append(f"{g['review']}/{g['segments']} segments to review")
    if 1 - g["loose_share"] < MIN_BODY_SHARE:
        reasons.append(f"{g['loose_share']:.0%} of the conditions' text is under no heading")
    return ("uncertain" if reasons else "safe"), reasons


def _parsing_state(data):
    return (((data.get("report") or {}).get("process") or {}).get("state") or {}).get("state")


def segment_auto(data, profiles_dir=PROFILES):
    check_schema(data)
    found = match_profile(data, profiles_dir)
    if found:
        path, cfg = found
        cfg = {**cfg, "doc_id": data["doc_id"]}               # ids of this PDF, not of the product edition
        source = f"product profile {path.name}"
        repairs = {}
    else:
        data, repairs = repair_parser_blocks(data)
        cfg, source = infer_profile(data), "inferred from the document"
    segments, audit = segment_document(data, cfg)
    st, reasons = state(segments, audit, cfg)
    if _parsing_state(data) == "failed" and st == "safe":     # segments of a text the parser got wrong
        st, reasons = "uncertain", ["the parsing state is failed"]
    report = dict(doc_id=data["doc_id"], carrier=data.get("carrier"), profile=source, state=st, reasons=reasons,
                  parsing_state=_parsing_state(data), segments=len(segments), types=audit["segment_types"],
                  review_segments=audit["review_segments"], body_start_page=cfg.get("body_start_page", 1),
                  parser_repairs=repairs, signals=structure_signals(segments, audit, cfg))
    return dict(segments=segments, audit=audit, chunks=make_retrieval_chunks(segments), profile=cfg, report=report)


def structure_check(data):
    """For the parsing's choice between rule versions (navisio_parsing.process, downstream=): the segmentation
    state and signals of a parser output, no gold. Lower shares are better."""
    r = segment_auto(data)["report"]
    return dict(state=r["state"], **{k: r["signals"][k] for k in SIGNALS})


SIGNALS = ("gap_share", "empty_share", "review_share", "loose_share")


def write_result(result, out_dir):
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    dump = lambda name, obj: (out_dir / name).write_text(json.dumps(obj, ensure_ascii=False, indent=2), encoding="utf-8")
    dump("segments.json", result["segments"])
    dump("segments_audit.json", result["audit"])
    dump("chunks.json", result["chunks"])
    dump("report.json", result["report"])
    (out_dir / "segments_outline.txt").write_text(outline(result["segments"]), encoding="utf-8")
    (out_dir / "profile.yaml").write_text(yaml.safe_dump(result["profile"], allow_unicode=True, sort_keys=False,
                                                         width=120), encoding="utf-8")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("parsed", type=Path, help="a parser JSON or a folder of them")
    ap.add_argument("-o", "--output", type=Path, required=True)
    ap.add_argument("--profiles", type=Path, default=PROFILES)
    args = ap.parse_args()
    files = sorted(args.parsed.glob("*.json")) if args.parsed.is_dir() else [args.parsed]
    rows = []
    for f in files:
        try:
            result = segment_auto(load_parsed(f), args.profiles)
        except ValueError as e:                               # not a parser JSON, or an unsupported schema
            rows.append(dict(name=f.stem, state="failed", reasons=str(e)))
            print(f"{f.stem}: failed - {e}")
            continue
        write_result(result, args.output / f.stem)
        r = result["report"]
        t = r["types"]
        rows.append(dict(name=f.stem, state=r["state"], profile=r["profile"], parsing_state=r["parsing_state"],
                         segments=r["segments"], sections=t.get("section", 0),
                         articles=t.get("article", 0), clauses=t.get("clause", 0),
                         review=r["review_segments"], chunks=len(result["chunks"]),
                         body_start_page=r["body_start_page"], reasons="; ".join(r["reasons"])))
        print(f"{f.stem}: {r['state']} ({r['profile']}; {r['segments']} segments)"
              + (f" - {'; '.join(r['reasons'])}" if r["reasons"] else ""))
    if len(files) > 1:
        args.output.mkdir(parents=True, exist_ok=True)
        with open(args.output / "summary.csv", "w", newline="", encoding="utf-8") as fh:
            w = csv.DictWriter(fh, fieldnames=list(dict.fromkeys(k for r in rows for k in r)))
            w.writeheader()
            w.writerows(rows)
    if any(r["state"] == "failed" for r in rows):
        raise SystemExit(1)


if __name__ == "__main__":
    main()
