"""Rules chosen per document (pipeline steps 4-5): a local model proposes versions of the rules, the code tries
them on the document and keeps the one the document confirms best.

The model (gpt-oss through an Ollama server) gets the general rules (common.yaml with its comments, plus the
carrier file if any) and what the document shows: an outline of its headings, the margin lines left in the text,
the lines that look like numbered titles but are not recognised, the glossaries as read (definitions per glossary,
glossary titles with no definitions after them, runs of entry-shaped lines that are not definitions), the tables
left in the text, the pages where a glossary seems missed as the rules see them with the reasons the rules
recorded (RuleNormalizer.trace: where a glossary zone opened and closed, why a table was not read as a glossary),
and the text of a few pages (index, glossary, conditions) picked by simple signs. It may change ANY setting it finds missing or
wrong for this document, as a carrier-file fragment: scalars replace, lists are appended, a key ending with "!"
replaces a list. It answers `samples` times; every version is checked like a carrier file (check_overrides).

Each version runs on the document and is scored without gold, aspect by aspect:
  margins      - margin lines that repeat with digits masked (headers/footers the rules missed)
  headings     titles of each kind (section, article, clause) whose numbers follow each other, minus 2 x those
               that do not (a pattern that catches list items or amounts breaks the sequences)
  definitions  definitions whose terms are in alphabetical order (a real glossary), minus those that are not,
               minus 2 x suspect definitions
  text         text kept and verbatim must not drop, and no heading may disappear (unless it repeats like a
               running header)
A version is accepted only if no aspect gets worse and one gets better; among those, the largest gain (each
aspect's gain relative to its size) wins. The rules as they are win when no version is accepted.

downstream (optional, given by the caller, e.g. main.py: segmentation's structure_check): a function from a
parser output to the next step's gold-free signals {state, <share>: lower is better}. A version whose output makes
the next step's state worse, or one of its shares worse by more than DOWNSTREAM_TOLERANCE, is rejected: a better
parse by the parsing's own measures must not leave a worse structure (9 Dec, segmentation silver).
"""
from __future__ import annotations

import json
import os
import re
import time
import urllib.request
from collections import Counter, defaultdict
from pathlib import Path

import yaml

from .carrier_check import check_overrides
from .config import CONFIG_DIR, load_config
from .parsers import page_images, page_texts
from .pipeline import run
from .quality import quality, suspect_definitions
from .rules import RuleNormalizer
from .text import next_clause, not_a_clause

MIN_RUN = 5            # terms in alphabetical order to call a run a glossary
TOLERANCE = 0.002      # largest loss of text kept / verbatim a version may cause
MARKERS = {"section", "article", "clause"}
GROUPS = ("margins", "headings", "definitions")
DOWNSTREAM_TOLERANCE = 0.02   # largest rise of a downstream share (numbering gaps, empty units ...) a version may cause
STATES = {"safe": 0, "uncertain": 1, "failed": 2}


# --------------------------------------------------------------------------- #
# Scores without gold
# --------------------------------------------------------------------------- #
def glossary_score(doc: dict, q: dict) -> dict:
    by_glossary: dict = {}
    for b in doc["blocks"]:
        if b["type"] == "definition":
            by_glossary.setdefault(b.get("glossary"), []).append(b.get("term") or "")
    in_run = sum(len(RuleNormalizer._alphabetical(terms, MIN_RUN)) for terms in by_glossary.values())
    n = sum(len(t) for t in by_glossary.values())
    suspect = q["details"]["definitions_suspect_share"]["n_suspect"]
    return {"definitions": n, "in_run": in_run, "out_of_run": n - in_run, "suspect": suspect,
            "score": in_run - (n - in_run) - 2 * suspect}


_ROMAN = {"I": 1, "V": 5, "X": 10, "L": 50, "C": 100}


def _number(s: str) -> tuple | None:
    """"2.4.1" -> (2, 4, 1); "IV" -> (4,); "B" -> (2,); anything else None."""
    s = (s or "").strip().rstrip(".")
    if re.fullmatch(r"\d+(?:\.\d+)*", s):
        return tuple(int(x) for x in s.split("."))
    if re.fullmatch(r"[IVXLC]+", s):
        vals = [_ROMAN[c] for c in s]
        return (sum(-v if i + 1 < len(vals) and v < vals[i + 1] else v for i, v in enumerate(vals)),)
    if re.fullmatch(r"[A-Z]", s):
        return (ord(s) - 64,)
    return None


def headings_score(doc: dict, q: dict) -> dict:
    seqs = defaultdict(list)
    for b in doc["blocks"]:
        h = b.get("heading_hint") or {}
        if b["type"] == "heading" and h.get("marker") in MARKERS and (n := _number(h.get("number"))):
            seqs[h["marker"]].append(n)
    good = bad = 0
    for s in seqs.values():
        for a, c in zip(s, s[1:]):
            if next_clause(a, c):
                good += 1
            else:
                bad += 1
    gaps = q["details"]["clause_sequence_ok"].get("n_document_gaps", 0)    # jumps the PDF makes too
    bad = max(0, bad - gaps)
    # the document's own list of titles (bookmarks, printed toc): titles found as headings minus those not found
    ev = (doc.get("report") or {}).get("evidence") or {}
    n_src = ev.get("bookmarks", 0) + (ev.get("toc_titles", 0) if ev.get("toc_offset") is not None else 0)
    found = sum((ev.get("matched") or {}).values())
    return {"titles": sum(len(s) for s in seqs.values()), "in_sequence": good, "out_of_sequence": bad,
            "listed_titles": n_src, "listed_found": found,
            "score": good - 2 * bad + found - (n_src - found)}


def margins_score(doc: dict, q: dict) -> dict:
    left = q["details"]["margin_residue_share"]["n_repeated"]
    return {"margin_lines_left": left, "score": -left}


SCORES = {"margins": margins_score, "headings": headings_score, "definitions": glossary_score}


def evaluate(src: Path, pdf: Path, carrier: str | None, overrides: dict | None, qc: dict, raw, images) -> dict:
    doc = run(src, "docling", carrier, pdf=pdf, cfg_overrides=overrides or None).to_dict()
    q = quality(doc, raw, qc, images)
    return {"doc": doc, "q": q, "text_kept": q["metrics"]["text_kept"], "verbatim_rate": q["metrics"]["verbatim_rate"],
            **{g: SCORES[g](doc, q) for g in GROUPS}}


def _loses_text(r: dict, base: dict) -> str | None:
    lost = [k for k in ("text_kept", "verbatim_rate")
            if base[k] is not None and r[k] is not None and r[k] < base[k] - TOLERANCE]
    return f"loses text: {', '.join(lost)}" if lost else None


def _lost_headings(doc: dict, base_doc: dict, max_repeats: int = 2) -> list[str]:
    """Headings of the general rules whose text is no longer anywhere in a version's output. A heading repeated on
    more than max_repeats pages is a running header, and removing it is the margins' job; any other heading that
    disappears is a title removed as noise (a margin pattern or a repeat threshold catching real titles)."""
    norm = lambda t: re.sub(r"\W+", " ", t or "").strip().lower()   # noqa: E731
    heads = defaultdict(int)
    for b in base_doc["blocks"]:
        if b["type"] == "heading" and norm(b.get("text")):
            heads[norm(b["text"])] += 1
    text = " " + " ".join(norm(b.get("term")) + " " + norm(b.get("text")) + " " + " ".join(norm(c) for r in b.get("rows") or [] for c in r)
                          for b in doc["blocks"]) + " "
    return [h for h, n in heads.items() if n <= max_repeats and f" {h} " not in text]


def _downstream(downstream, doc: dict) -> dict | None:
    try:
        return downstream(doc)
    except Exception as e:                           # the next step cannot work with this output
        return {"state": "failed", "error": f"{type(e).__name__}: {e}"[:200]}


def _worse_downstream(d: dict, base: dict) -> str | None:
    if STATES.get(d.get("state"), 2) > STATES.get(base.get("state"), 2):
        return f"worse downstream: state {base.get('state')} -> {d.get('state')}"
    worse = [k for k, v in d.items() if k != "state" and isinstance(v, (int, float)) and isinstance(base.get(k), (int, float))
             and v > base[k] + DOWNSTREAM_TOLERANCE]
    return f"worse downstream: {', '.join(f'{k} {base[k]:.3f} -> {d[k]:.3f}' for k in worse)}" if worse else None


def choose_version(src: Path, pdf: Path, carrier: str | None, versions: list[dict], qc: dict,
                   base: dict | None = None, downstream=None) -> dict:
    """Run every version on the document and keep the best accepted one (see the module's docstring)."""
    raw, images = page_texts(pdf), page_images(pdf)
    base = base or evaluate(src, pdf, carrier, None, qc, raw, images)
    base_down = _downstream(downstream, base["doc"]) if downstream else None
    tried = [{"overrides": {}, "reason": "the rules as they are", "rejected": None, "gain": 0.0,
              "text_kept": base["text_kept"], "verbatim_rate": base["verbatim_rate"],
              **{g: base[g] for g in GROUPS}, **({"downstream": base_down} if downstream else {})}]
    for v in versions:
        try:
            r = evaluate(src, pdf, carrier, v["overrides"], qc, raw, images)
        except Exception as e:                       # a setting the rules cannot work with: the version is out
            tried.append({"overrides": v["overrides"], "reason": v.get("reason", ""), "gain": 0.0,
                          "rejected": f"error: {type(e).__name__}: {e}"[:200]})
            continue
        t = {"overrides": v["overrides"], "reason": v.get("reason", ""), "text_kept": r["text_kept"],
             "verbatim_rate": r["verbatim_rate"], **{g: r[g] for g in GROUPS}}
        worse = [g for g in GROUPS if r[g]["score"] < base[g]["score"]]
        better = [g for g in GROUPS if r[g]["score"] > base[g]["score"]]
        t["gain"] = round(sum((r[g]["score"] - base[g]["score"]) / max(10, abs(base[g]["score"])) for g in GROUPS), 3)
        lost = _lost_headings(r["doc"], base["doc"])
        t["rejected"] = (_loses_text(r, base) or (f"removes {len(lost)} headings: {lost[:3]}" if lost else None)
                         or (f"worse on {', '.join(worse)}" if worse else None)
                         or (None if better else "no aspect better"))
        if downstream and not t["rejected"]:
            t["downstream"] = _downstream(downstream, r["doc"])
            t["rejected"] = _worse_downstream(t["downstream"], base_down)
        tried.append(t)
    best = max((t for t in tried if not t["rejected"]), key=lambda t: (t["gain"], -tried.index(t)))
    return {"overrides": best["overrides"], "chosen": tried.index(best), "tried": tried}


# --------------------------------------------------------------------------- #
# What the model sees
# --------------------------------------------------------------------------- #
def outline(docling_json: Path, max_lines: int = 220) -> str:
    """Headings, titles and running headers of a Docling conversion, one line each; a running header repeated
    on consecutive pages is one line with its page range."""
    d = json.loads(docling_json.read_text(encoding="utf-8"))
    rows, last_header = [], {}               # running header text -> its row (other headers may come in between)
    for t in d.get("texts", []):
        if t.get("label") not in ("title", "section_header", "page_header") or not t.get("prov"):
            continue
        text = re.sub(r"\s+", " ", t["text"]).strip()[:90]
        page = t["prov"][0]["page_no"]
        if t["label"] == "page_header" and text in last_header and page <= rows[last_header[text]][0][1] + 1:
            rows[last_header[text]][0][1] = page
            continue
        rows.append(([page, page], t["label"], text))
        if t["label"] == "page_header":
            last_header[text] = len(rows) - 1
    lines = [f"p{a}{'-' + str(b) if b != a else ''} [{label}] {text}" for (a, b), label, text in rows]
    if len(lines) > max_lines:                   # keep the beginning, where glossaries usually are, and the end
        lines = lines[:max_lines * 2 // 3] + ["..."] + lines[-max_lines // 3:]
    return "\n".join(lines)


def _pages(ps) -> str:
    ps = sorted(set(ps))
    return f"{len(ps)} pages ({ps[0]}-{ps[-1]})" if len(ps) > 1 else f"page {ps[0]}"


def margin_lines(doc: dict, limit: int = 40) -> str:
    """Short text kept in the top/bottom bands (flag margin_candidate), digits masked, with its pages."""
    groups = defaultdict(list)
    for b in doc["blocks"]:
        if "margin_candidate" in b.get("flags", []):
            groups[re.sub(r"\d+", "#", re.sub(r"\s+", " ", b["text"]).strip())[:100]].append(b["prov"][0]["page"])
    rows = sorted(groups.items(), key=lambda kv: -len(kv[1]))[:limit]
    return "\n".join(f"- {_pages(p)}: {t}" for t, p in rows) or "(none)"


_TITLE_LIKE = re.compile(r"^([A-Za-zÀ-ú]{1,8}\.?\s*)?(\d+(?:\.\d+)*|[IVX]+)[.)]?\s*[-–:]?\s+\S")


def _title_reason(rn: RuleNormalizer, text: str) -> str:
    """Why the heading rules did not mark this block as a section, article or clause."""
    first = text.split("\n", 1)[0].strip()
    for marker, rx, max_chars in rn.heading_rx:
        if not (m := rx.match(first)):
            continue
        if max_chars is not None and len(first) > max_chars:
            return f"matches the {marker} pattern but the line is longer than its max_chars {max_chars}"
        number = m.group(1).strip() if m.groups() else None
        if marker == "clause" and number and not_a_clause(number, first[m.end(1):]):
            return "matches the clause pattern but the number looks like an amount or a decimal"
        if len(text) > rn.cfg["heading_style"]["max_chars"]:
            return f"matches the {marker} pattern but the block is longer than heading_style.max_chars"
        return f"matches the {marker} pattern"
    return "no heading pattern matches"


def title_lines(doc: dict, limit: int = 30, cfg: dict | None = None) -> tuple[str, str]:
    """Recognised titles (marker, number, text) and lines that look like numbered titles but are not recognised,
    grouped by their shape (letters kept, digits masked), with the reason of the first one (cfg given)."""
    rn = RuleNormalizer(cfg) if cfg else None
    known = defaultdict(list)
    other = defaultdict(list)
    for b in doc["blocks"]:
        first = b["text"].split("\n", 1)[0].strip()
        h = b.get("heading_hint") or {}
        if b["type"] == "heading" and h.get("marker") in MARKERS:
            known[h["marker"]].append(first[:80])
        elif b["type"] in ("text", "heading", "list_item") and len(first) <= 100 and (m := _TITLE_LIKE.match(first)):
            shape = re.sub(r"\d+", "#", first[:m.end(2)])
            other[shape].append((b["prov"][0]["page"], first[:80], b["text"]))
    rec = "\n".join(f"- {k}: {len(v)} titles, e.g. {' | '.join(v[:3])}" for k, v in known.items()) or "(none)"
    rows = sorted(other.items(), key=lambda kv: -len(kv[1]))[:limit]
    unrec = "\n".join(f"- shape '{s}': {len(v)} lines, e.g. p{v[0][0]} \"{v[0][1]}\"" + (f", p{v[1][0]} \"{v[1][1]}\"" if len(v) > 1 else "")
                      + (f" ({_title_reason(rn, v[0][2])})" if rn else "")
                      for s, v in rows) or "(none)"
    return rec, unrec


# a line shaped like a glossary entry: "Term: text", "Term – text", "TERM text" (a term in capitals, then lowercase)
_ENTRY_SHAPES = [("Term: text", re.compile(r"^[A-ZÀ-Ú][^:\n]{1,60}:\s+\S")),
                 ("Term – text", re.compile(r"^[A-ZÀ-Ú][^\n]{1,60}?\s+[–—-]\s+\S")),
                 ("TERM text", re.compile(r"^[A-ZÀ-Ú][A-ZÀ-Ú'’ ]{2,40}\s+[a-zà-ú]"))]


def _short(t: str, n: int) -> str:
    t = re.sub(r"\s+", " ", t or "").strip()
    return t if len(t) <= n else t[:n - 1] + "…"


def glossary_lines(doc: dict, cfg: dict, texts: bool = True, limit: int = 8) -> tuple[str, str, str]:
    """What the rules made of the glossaries: (definitions found per glossary, glossary titles with the
    definitions after them, runs of pages with lines shaped like entries that are not definitions).
    texts False: terms and titles only, no definition text (for a model in the cloud)."""
    dc = cfg.get("definitions", {})
    blocks = doc["blocks"]
    page = lambda b: b["prov"][0]["page"]                       # noqa: E731
    defs = [b for b in blocks if b["type"] == "definition"]
    by_gl = defaultdict(list)
    for b in defs:
        by_gl[b.get("glossary")].append(b)
    found = []
    for gl, ds in by_gl.items():
        terms = [b.get("term") or "" for b in ds]
        in_run = len(RuleNormalizer._alphabetical(terms, MIN_RUN))
        how = Counter(next((f[len("definition_"):] for f in b.get("flags", []) if f.startswith("definition_")), "pattern")
                      for b in ds)
        ex = " | ".join(f"\"{_short(b.get('term'), 40)}\"" + (f" → \"{_short(b['text'], 60)}\"" if texts else "")
                        for b in ds[:2])
        found.append(f"- glossary \"{_short(gl, 60) if gl else '(no title)'}\" {_pages([page(b) for b in ds])}: "
                     f"{len(ds)} definitions, {in_run} in alphabetical order, read as "
                     + ", ".join(f"{k} {n}" for k, n in how.most_common()) + f"; e.g. {ex}")
    _, sus = suspect_definitions(blocks, 5)
    if sus["n_suspect"]:
        found.append(f"- suspect definitions: {sus['n_suspect']}, e.g. "
                     + " | ".join(f"p{x['page']} \"{_short(x['term'], 40)}\" ({x['why']})" for x in sus["suspect"][:5]))
    # glossary titles (the heading patterns that open a zone) and how many definitions follow on the next pages
    open_rx = [re.compile(x) for x in dc.get("section_patterns", [])]
    max_chars = dc.get("section_max_chars", 80)
    per_page = Counter(page(b) for b in defs)
    titles = []
    for b in blocks:
        first = (b.get("text") or "").split("\n", 1)[0].strip()
        if b["type"] in ("heading", "text") and len(first) <= max_chars and any(rx.match(first) for rx in open_rx):
            n = sum(per_page[p] for p in range(page(b), page(b) + 3))
            zone = [t["why"] for t in doc.get("report", {}).get("rules_trace", [])
                    if t["what"] == "glossary zone" and t["page"] == page(b)]
            titles.append(f"- p{page(b)} \"{_short(first, 60)}\": {n} definitions on this page and the next two"
                          + (f"; zone {zone[0]}" if zone else "; no glossary zone opened here"))
    # entry-shaped lines that are not definitions, by runs of pages (a glossary is a dense run; a few lines on a
    # page of conditions are notes or lists)
    stop = [re.compile(x) for x in dc.get("term_stoplist", [])]
    hits = defaultdict(list)
    for b in blocks:
        first = (b.get("text") or "").split("\n", 1)[0].strip()
        if b["type"] not in ("text", "list_item") or any(rx.match(first) for rx in stop):
            continue
        shape = next((name for name, rx in _ENTRY_SHAPES if rx.match(first)), None)
        if shape:
            hits[page(b)].append((shape, first))
    dense = sorted(p for p, h in hits.items() if len(h) >= 3)
    runs = []
    for p in dense:
        if runs and p == runs[-1][-1] + 1:
            runs[-1].append(p)
        else:
            runs.append([p])
    runs = sorted(runs, key=lambda r: -sum(len(hits[p]) for p in r))[:limit]
    entries = []
    for r in sorted(runs):
        lines = [h for p in r for h in hits[p]]
        shape = Counter(s for s, _ in lines).most_common(1)[0][0]
        ex = " | ".join(f"\"{_short(t, 70 if texts else 30)}\"" for _, t in lines[:3])
        entries.append(f"- {_pages(r)}: {len(lines)} lines, mostly '{shape}', e.g. {ex}")
    return ("\n".join(found) or "(no definitions)", "\n".join(titles) or "(no glossary title found)",
            "\n".join(entries) or "(none)")


def table_lines(doc: dict, cfg: dict, texts: bool = True, limit: int = 15) -> str:
    """Tables left in the output: size, first row, and how much the first column looks like glossary terms
    (short, not a sentence, capital first) in alphabetical order. Most terms in alphabetical order first."""
    dc = cfg.get("definitions", {})
    rows_out = []
    for b in doc["blocks"]:
        rows = [r for r in (b.get("rows") or []) if any((c or "").strip() for c in r)]
        if b["type"] != "table" or not rows:
            continue
        firsts = [(r[0] or "").strip() for r in rows]
        terms = [t for t in firsts if t[:1].isupper() and RuleNormalizer._valid_term(t, dc.get("term_max_chars", 60))
                 and not re.search(r"\d", t)]
        share = len(terms) / len(rows)
        alpha = len(RuleNormalizer._alphabetical(terms, MIN_RUN))
        head = " | ".join(_short(c, 25) for c in rows[0][:4]) if texts else ""
        rows_out.append(((alpha, share), f"- {_pages([p['page'] for p in b['prov']])}: {len(rows)}x{max(len(r) for r in rows)}, "
                                f"terms in the first column {share:.0%} ({alpha} in alphabetical order)"
                                + (f", first row [{head}]" if head else "")))
    rows_out.sort(key=lambda x: x[0], reverse=True)
    return "\n".join(r for _, r in rows_out[:limit]) or "(no tables)"



_FLAGS = ("margin_candidate", "heading_style", "heading_regex", "recovered", "pre_note")


def _block_line(b: dict, texts: bool) -> str:
    h = b.get("heading_hint") or {}
    kind = b["type"] + (f" {h['marker']} {h.get('number') or ''}".rstrip() if b["type"] == "heading" and h else "")
    flags = [f for f in b.get("flags", []) if f in _FLAGS or f.startswith("definition_")]
    head = f"  {kind}" + (f" [{', '.join(flags)}]" if flags else "")
    if b.get("rows"):
        rows = [r for r in b["rows"] if any((c or "").strip() for c in r)]
        size = f" {len(rows)}x{max((len(r) for r in rows), default=0)}"
        return head + size + ((": " + " ".join("[" + " | ".join(_short(c, 22) for c in r[:3]) + "]" for r in rows[:3]))
                              if texts else "")
    if not texts:
        return head
    if b["type"] == "definition":
        return head + f": \"{_short(b.get('term'), 40)}\" → \"{_short(b['text'], 60)}\""
    return head + f": \"{_short(b['text'], 90)}\""


def header_glossary_pages(docling_json: Path, cfg: dict) -> list[int]:
    """Pages whose running header (Docling's page_header, removed with the margins) is a glossary title."""
    open_rx = [re.compile(x) for x in cfg.get("definitions", {}).get("section_patterns", [])]
    d = json.loads(Path(docling_json).read_text(encoding="utf-8"))
    return sorted({t["prov"][0]["page_no"] for t in d.get("texts", []) if t.get("label") == "page_header"
                   and t.get("prov") and any(rx.match(re.sub(r"\s+", " ", t["text"]).strip()) for rx in open_rx)})


def problem_pages(doc: dict, cfg: dict, texts: bool = True, header_pages: list[int] = (), max_pages: int = 3,
                  max_blocks: int = 30) -> str:
    """The pages where a glossary seems missed, as the rules see them: every block of the page after the general
    rules (type, flags, start of the text, first rows of a table) and why the rules left things out there. The
    pages: a glossary title with no definitions after it, the table that looks most like a glossary and was not
    read as one, the first page named "Glossario" by its running header with no definitions on it, the densest
    run of entry-shaped lines that are not definitions."""
    dc = cfg.get("definitions", {})
    blocks = doc["blocks"]
    page = lambda b: b["prov"][0]["page"]                       # noqa: E731
    defs = Counter(page(b) for b in blocks if b["type"] == "definition")
    picks = []                                                  # (page, why it was picked)
    open_rx = [re.compile(x) for x in dc.get("section_patterns", [])]
    for b in blocks:
        first = (b.get("text") or "").split("\n", 1)[0].strip()
        if (b["type"] in ("heading", "text") and len(first) <= dc.get("section_max_chars", 80)
                and any(rx.match(first) for rx in open_rx) and not sum(defs[p] for p in range(page(b), page(b) + 3))):
            picks.append((page(b), f"glossary title \"{_short(first, 40)}\" with no definitions after it"))
    if hp := [p for p in header_pages if not defs[p]]:
        picks.append((hp[0], "running header names a glossary, no definitions on the page "
                             f"(definitions.zone_from_headers is {dc.get('zone_from_headers')})"))
    tables = []
    for b in blocks:
        rows = [r for r in (b.get("rows") or []) if any((c or "").strip() for c in r)]
        if b["type"] == "table" and rows and max(len(r) for r in rows) == 2:     # a glossary table: term | text
            terms = [(r[0] or "").strip() for r in rows]
            alpha = len(RuleNormalizer._alphabetical([t for t in terms if t[:1].isupper()], MIN_RUN))
            if alpha >= MIN_RUN:
                tables.append((alpha, page(b), len(rows)))
    if tables:
        alpha, p, n = max(tables)
        picks.append((p, f"a table of {n} rows with {alpha} first cells in alphabetical order, not read as a glossary"))
    entry = Counter()
    for b in blocks:
        first = (b.get("text") or "").split("\n", 1)[0].strip()
        if b["type"] in ("text", "list_item") and any(rx.match(first) for _, rx in _ENTRY_SHAPES):
            entry[page(b)] += 1
    if entry and (p := max(entry, key=entry.get)) and entry[p] >= 5:
        picks.append((p, f"{entry[p]} lines shaped like glossary entries that are not definitions"))
    seen, out = set(), []
    trace = doc.get("report", {}).get("rules_trace", [])
    for p, why in picks:
        if p in seen or len(seen) >= max_pages:
            continue
        seen.add(p)
        pb = [b for b in blocks if page(b) == p]
        lines = [_block_line(b, texts) for b in pb[:max_blocks]] + (
            [f"  ... {len(pb) - max_blocks} more blocks"] if len(pb) > max_blocks else [])
        reasons = [f"  - {t['what']}: {t['why']}" for t in trace if t["page"] == p]
        out.append(f"--- page {p} ({why}) ---\n" + "\n".join(lines)
                   + ("\n  why the rules left things out on this page:\n" + "\n".join(reasons) if reasons else ""))
    return "\n\n".join(out) or "(none)"


_TOC_LINE = re.compile(r"(?:\.{3,}|\s)\s*(?:pag\.?\s*)?\d{1,3}(?:\s*/\s*\d+)?\s*$", re.I)
_GLOSSARY_TITLE = re.compile(r"^\s*(?:(?:\d+(?:\.\d+)*|[A-Z]|art\.?\s*\d+)\s*[-–.:)]?\s*)?(?:glossario|definizioni)\b", re.I)
_NUMBERED = re.compile(r"^\s*(?:[A-Za-z]{1,6}\.?\s*)?\d+(?:\.\d+)*[.)]?\s+[A-ZÀ-Ú]")


def sample_pages(pdf: Path, max_chars: int = 2200) -> list[tuple[str, int, str]]:
    """A few pages of the PDF's text layer, picked by simple signs, for the model to read the real text:
    the index (most lines ending with a page number, among the first pages), the first page of the glossary
    and the page after it, and the page of conditions with the most numbered titles (not the index)."""
    texts = page_texts(pdf)
    lines = {p: [l.strip() for l in t.splitlines() if l.strip()] for p, t in texts.items()}
    picks = []
    # an index page: an index title, or many lines ending with a page number or made of the number alone
    refs = lambda p: sum(bool(_TOC_LINE.search(l) or re.fullmatch(r"\d{1,3}", l)) for l in lines[p])
    is_toc = lambda p: (refs(p) >= 0.3 * max(len(lines[p]), 1)
                        or any(re.fullmatch(r"(?i)indice|sommario|contenuti", l) for l in lines[p][:6]))
    first = [p for p in sorted(lines) if p <= max(10, len(lines) // 5)]
    toc = max(first, key=lambda p: (is_toc(p), refs(p)), default=None)
    if toc and is_toc(toc):
        picks.append(("index", toc))
    # the glossary title as a line of its own, not an index line ("GLOSSARIO ....... 9") on an index page
    gl = next((p for p in sorted(lines) if p != toc and not is_toc(p)
               and any(_GLOSSARY_TITLE.match(l) and len(l) < 60 and not _TOC_LINE.search(l) for l in lines[p])), None)
    if gl:
        picks += [("glossary, first page", gl)] + ([("glossary, next page", gl + 1)] if gl + 1 in lines else [])
    taken = {p for _, p in picks}
    cond = max((p for p in lines if p not in taken and not is_toc(p)),
               key=lambda p: sum(bool(_NUMBERED.match(l)) for l in lines[p]), default=None)
    if cond:
        picks.append(("conditions", cond))
    return [(what, p, "\n".join(lines[p])[:max_chars]) for what, p in picks]


PROMPT = """You configure a rule-based parser for Italian insurance policies (PDF). Docling finds the blocks;
these rules clean them (margins), mark titles (headings), turn glossaries into term/definition pairs (definitions)
and more. The rules are general; for THIS document you may change ANY setting you find missing or wrong.

The general rules (common.yaml, with comments explaining each setting):
```yaml
{common}
```
{carrier}
How a change is written (like a carrier file): a fragment of the same YAML keys. A scalar replaces the value;
a list is APPENDED to the general one; a key ending with "!" replaces a list ("end_markers!": [section]).
docling.ocr cannot change here (the conversion is already done).

What the document shows:

Margin lines still in the text (digits shown as #, with the pages where they are):
{margin_lines}

Titles recognised now:
{titles}

Lines that look like numbered titles but are NOT recognised (shape = letters kept, digits as #; in brackets, why the
heading rules did not mark the first one):
{unrecognised}

Glossaries as read now (definitions per glossary, how many are in alphabetical order, how they were read:
pattern = entry_patterns, table / term_line / stacked / columns = definitions.layouts):
{glossaries}

Glossary titles and the definitions after them (a title with no definitions after it: a glossary the rules missed):
{glossary_titles}

Runs of pages with lines shaped like glossary entries that are NOT definitions now:
{entry_lines}

Tables left in the text (pages, rows x columns, how much the first column looks like glossary terms; a glossary read
as a table needs the table layout and definitions.table_min_term_rows):
{tables}

Pages where a glossary seems missed, as the rules see them (every block after the general rules: type, heading
marker and number, flags, start of the text; a table with its size and first rows) and why the rules left things out
there. A reason "fixed in the code" cannot be changed by a setting: do not propose one for it.
{problem_pages}

Outline of headings (page, label, text; [page_header] = running header, removed from the text; a glossary title
seen only as [page_header] needs definitions.zone_from_headers):
{outline}

What the document says about its own structure (its bookmarks and printed index matched to the blocks, the look of
its sure titles, articles cited in the text but never found as a title):
{evidence}

Some pages of the PDF's text as it is (picked by simple signs: the index, the start of the glossary, a page of
conditions), to see the real numbering of titles and the shape of glossary entries:
{pages}

Titles have a kind: "section" for a part of the document (SEZIONE, CAPITOLO, PARTE, or a part letter "C -"),
"article" for a title with one number (Art. 5, "5. TITOLO", "RCL. 5 - Titolo": a prefix and one number), "clause"
for a title with two or more numbers (5.1, 5.1.2). Use the index to see which level each numbering is. A heading
pattern must capture the number in group 1 (e.g. "^RCL\\.\\s*(\\d+)\\s*-").

The code will try every version on the document: a version is kept only if no aspect gets worse (margins left,
titles in sequence, glossary terms in alphabetical order, text kept) and one gets better. So propose up to {k}
DIFFERENT versions, each a complete fragment with only the settings that should change, testing different
hypotheses (one about margins, one about titles, one about glossaries or tables, or combined).{memory} Only propose patterns for
what is really in this document (not list items, amounts or references inside sentences). Answer with JSON: each
version has "overrides_yaml" (the fragment as YAML text) and "reason"."""

SCHEMA = {"type": "object", "properties": {"versions": {"type": "array", "items": {
    "type": "object", "properties": {"overrides_yaml": {"type": "string"}, "reason": {"type": "string"}},
    "required": ["overrides_yaml", "reason"]}}}, "required": ["versions"]}


_DOUBLE_ESCAPE = re.compile(r"\\\\(?=[dDsSwWbBntrfv.()\[\]{}+*?|^$/:-])")


def _unescape(x):
    """A regex escaped twice ("\\\\d", "[^\\\\n]": the model escaped it for JSON and again for YAML) looks for a
    backslash, which the text of a policy never has: one backslash is meant."""
    if isinstance(x, str):
        return _DOUBLE_ESCAPE.sub(lambda m: "\\", x)
    if isinstance(x, list):
        return [_unescape(v) for v in x]
    if isinstance(x, dict):
        return {k: _unescape(v) for k, v in x.items()}
    return x


def parse_answer(content: str, k: int = 4) -> tuple[list[dict], list[dict]]:
    """Valid, distinct versions of one answer, and the discarded ones with the reason."""
    try:
        data = json.loads(content or "{}")
    except json.JSONDecodeError:
        return [], [{"error": "answer is not JSON"}]
    ok, bad = [], []
    for v in (data.get("versions") or [])[:k]:
        text = v.get("overrides_yaml") or ""
        if "\\n" in text and "\n" not in text:          # newlines written as "\n" inside the JSON string
            text = text.replace("\\n", "\n")
        try:
            ov = yaml.safe_load(text) or {}
        except yaml.YAMLError as e:
            bad.append({"version": v, "error": f"not YAML: {e}"[:200]})
            continue
        if isinstance(ov, list) and all(isinstance(x, dict) for x in ov):     # a fragment written as a list
            merged = {}
            for x in ov:
                merged.update(x)
            ov = merged
        if isinstance(ov, dict):
            ov.pop("meta", None)
            if isinstance(ov.get("docling"), dict):
                ov["docling"].pop("ocr", None)
                ov = {k_: x for k_, x in ov.items() if x != {}}
        ov = _unescape(ov)
        errors, _ = check_overrides(ov)
        if errors or not ov:
            bad.append({"version": v, "error": "; ".join(errors) or "empty"})
        elif ov not in [x["overrides"] for x in ok]:
            ok.append({"overrides": ov, "reason": v.get("reason", "")})
    return ok, bad


def evidence_lines(doc: dict) -> str:
    """report["evidence"] in a few lines (evidence.py)."""
    ev = (doc.get("report") or {}).get("evidence") or {}
    if not ev:
        return "(none)"
    m = ev.get("matched") or {}
    out = [f"bookmarks: {ev.get('bookmarks', 0)}, found as blocks: {m.get('bookmark', 0)}",
           f"printed index entries: {ev.get('toc_titles', 0)}, page offset {ev.get('toc_offset')}, found: {m.get('toc', 0)}"]
    for t in ev.get("not_found", [])[:15]:
        out.append(f"  listed title not found as a block: p.{t['page']} {t['title']!r}")
    for g in ev.get("signatures", []):
        out.append(f"title look: {g['font']} {g['size']}pt{' bold' if g['bold'] else ''}{' capitals' if g['caps'] else ''}"
                   f" = level {g['level']} ({g['sure']} sure titles, {g['added']} titles added)")
    if ev.get("missing_refs"):
        out.append("articles cited but not found as titles: "
                   + ", ".join(f"{r['number']} (p.{r['pages'][0]})" for r in ev["missing_refs"][:15]))
    return "\n".join(out)


def build_prompt(docling_json: Path, base_doc: dict, carrier: str | None, k: int = 4, pdf: Path | None = None,
                 memory_hint: str = "", share_pages: bool = True) -> str:
    """share_pages False: no page text and no definition or table text, only the outline, titles, terms and
    margin lines (for a model in the cloud)."""
    cfg = load_config(carrier)
    titles, unrec = title_lines(base_doc, cfg=cfg)
    glossaries, gl_titles, entries = glossary_lines(base_doc, cfg, texts=share_pages)
    common = (CONFIG_DIR / "common.yaml").read_text(encoding="utf-8")
    carrier_text = ""
    if carrier and (f := CONFIG_DIR / "carriers" / f"{carrier}.yaml").exists():
        carrier_text = f"\nThe carrier file of this insurer, already applied:\n```yaml\n{f.read_text(encoding='utf-8')}\n```\n"
    pages = "\n\n".join(f"--- page {p} ({what}) ---\n{text}" for what, p, text in (sample_pages(pdf) if pdf and share_pages else [])) or "(none)"
    return PROMPT.format(common=common.strip(), carrier=carrier_text, margin_lines=margin_lines(base_doc),
                         titles=titles, unrecognised=unrec, glossaries=glossaries, glossary_titles=gl_titles,
                         entry_lines=entries, tables=table_lines(base_doc, cfg, texts=share_pages),
                         problem_pages=problem_pages(base_doc, cfg, texts=share_pages,
                                                     header_pages=header_glossary_pages(docling_json, cfg)),
                         outline=outline(docling_json), evidence=evidence_lines(base_doc), pages=pages, k=k,
                         memory=f" {memory_hint}" if memory_hint else "")


API_KEY_ENV = "NAVISIO_LLM_API_KEY"     # the key of a model in the cloud: set by the user, never stored here


def ask_model(prompt: str, model: str = "gpt-oss:20b", url: str = "http://localhost:11434",
              think: str = "medium", temperature: float = 0.5, num_ctx: int = 24576, provider: str = "ollama") -> dict:
    """One answer of a model with JSON schema output. provider "ollama": a local Ollama server (/api/chat).
    provider "openai": any OpenAI-compatible endpoint (url = its base, e.g. https://api.openai.com/v1), with the
    API key read from the environment variable NAVISIO_LLM_API_KEY."""
    if provider == "openai":
        return _ask_openai(prompt, model, url, think)
    body = {"model": model, "messages": [{"role": "user", "content": prompt}], "stream": False,
            "format": SCHEMA, "think": think, "options": {"temperature": temperature, "num_ctx": num_ctx}}
    req = urllib.request.Request(f"{url}/api/chat", data=json.dumps(body).encode(),
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=1800) as r:
        resp = json.loads(r.read())
    return {"content": resp.get("message", {}).get("content", ""),
            "thinking": resp.get("message", {}).get("thinking", "")[:3000],
            "seconds": round(resp.get("total_duration", 0) / 1e9, 1),
            "input_tokens": resp.get("prompt_eval_count"), "output_tokens": resp.get("eval_count")}


def _ask_openai(prompt: str, model: str, url: str, think: str) -> dict:
    key = os.environ.get(API_KEY_ENV)
    if not key:
        raise RuntimeError(f"set {API_KEY_ENV} to the API key of the endpoint to use a model in the cloud")
    body = {"model": model, "messages": [{"role": "user", "content": prompt}],
            "response_format": {"type": "json_schema", "json_schema": {"name": "versions", "schema": SCHEMA}}}
    if think:
        body["reasoning_effort"] = think
    req = urllib.request.Request(f"{url.rstrip('/')}/chat/completions", data=json.dumps(body).encode(),
                                 headers={"Content-Type": "application/json", "Authorization": f"Bearer {key}"})
    t = time.time()
    with urllib.request.urlopen(req, timeout=600) as r:
        resp = json.loads(r.read())
    msg = (resp.get("choices") or [{}])[0].get("message", {})
    return {"content": msg.get("content") or "", "thinking": (msg.get("reasoning_content") or "")[:3000],
            "seconds": round(time.time() - t, 1), **usage_openai(resp.get("usage") or {})}


def usage_openai(u: dict) -> dict:
    """Tokens of an OpenAI-compatible answer: input (of which cached), output (reasoning included)."""
    return {"input_tokens": u.get("prompt_tokens"), "output_tokens": u.get("completion_tokens"),
            "cached_tokens": (u.get("prompt_tokens_details") or {}).get("cached_tokens"),
            "reasoning_tokens": (u.get("completion_tokens_details") or {}).get("reasoning_tokens")}


def model_versions(docling_json: Path, base_doc: dict, carrier: str | None, samples: int = 2, k: int = 4,
                   pdf: Path | None = None, memory_hint: str = "", share_pages: bool = True,
                   **kw) -> tuple[list[dict], list[dict]]:
    """The model answers `samples` times; the valid versions of all answers are pooled."""
    prompt = build_prompt(docling_json, base_doc, carrier, k, pdf, memory_hint, share_pages)
    pooled, answers = [], []
    for _ in range(samples):
        a = ask_model(prompt, **kw)
        ok, bad = parse_answer(a["content"], k)
        answers.append({**a, "prompt_chars": len(prompt), "discarded": bad})
        pooled += [v for v in ok if v["overrides"] not in [x["overrides"] for x in pooled]]
    return pooled, answers
