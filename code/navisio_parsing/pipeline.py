"""End-to-end parsing: parser -> text from the PDF layer -> rules -> structure -> standard JSON.

Docling gives the blocks, their types and order; PyMuPDF reads the PDF's text layer, which gives the exact
text where the layout parser fails (text_from_layer), the text the parser dropped (recover_missing_text) and
the reference of the page check. The rules (common + carrier config) do the normalisation: margins,
headings, glossary definitions, reading order, cleaning, paragraph and table merges, values; the structure
step adds the insurance labels and the links between blocks.
"""
from __future__ import annotations

import copy
import re
import time
from pathlib import Path

from . import evidence
from .checks import page_coverage
from .config import _merge, load_config
from .models import Document
from .parsers import (PARSERS, ocr_engines_available, ocr_text_quality, page_images, page_texts, pages_needing_ocr,
                      parse_pymupdf, text_from_layer)
from .rules import RuleNormalizer


def run(source: str | Path, parser: str = "docling", carrier: str | None = None, pdf: str | Path | None = None,
        config_dir: str | Path | None = None, cfg_overrides: dict | None = None) -> Document:
    """source: PDF path (or Docling JSON when parser='docling').
    pdf: the original PDF when source is a Docling JSON (for checks/recovery)."""
    source = Path(source)
    pdf = Path(pdf) if pdf else (source if source.suffix.lower() == ".pdf" else None)
    cfg = load_config(carrier, config_dir)
    if cfg_overrides:                          # e.g. a benchmark variant: {"docling": {"text_from_layer": "off"}}
        cfg = _merge(cfg, copy.deepcopy(cfg_overrides))
    timings = {}

    t = time.perf_counter()
    extract = {"min_text_share": cfg.get("pymupdf", {}).get("min_text_share", 0.0)}
    dcfg = cfg.get("docling", {})
    opts = extract if parser == "pymupdf" else {"ocr": dcfg.get("ocr", True)}
    doc = PARSERS[parser](source, **opts)
    ocr_pages = _ocr_pages(doc, pdf, dcfg, extract["min_text_share"] or 0.9) if parser == "docling" else {}
    n_layer = 0
    # text_from_layer: failing (pages whose font extraction fails), all (every page, line by line), bbox (every
    # page, word by word in each block's box), off
    tfl = (cfg.get(parser) or {}).get("text_from_layer", "off") if parser != "pymupdf" else "off"
    tfl = {True: "failing", False: "off"}.get(tfl, tfl)
    if pdf and tfl in ("failing", "all", "bbox"):
        doc, n_layer = text_from_layer(doc, pdf, extract["min_text_share"], all_pages=tfl in ("all", "bbox"),
                                       words=tfl == "bbox")
    ev = cfg.get("evidence") or {}
    n_typo = evidence.attach_typography(doc.blocks, pdf) if (pdf and parser != "pymupdf" and ev.get("typography_from_layer")) else 0
    timings["parse_s"] = time.perf_counter() - t
    n_raw = len(doc.blocks)

    raw_doc = parse_pymupdf(pdf, find_tables=False, **extract) if (pdf and parser != "pymupdf") else None
    rules = RuleNormalizer(cfg)
    rules.bookmarks = evidence.pdf_bookmarks(pdf) if (pdf and ev.get("enabled") and ev.get("bookmarks")) else []
    if n_typo:
        rules.report["typography_from_layer"] = n_typo
    if n_layer:
        rules.report["text_from_layer"] = n_layer

    t = time.perf_counter()
    blocks = rules.normalise(doc, raw_doc)
    blocks = rules.structure(blocks, doc.pages, raw_doc)     # insurance labels, links, emphasis, section paths
    timings["normalise_s"] = time.perf_counter() - t

    for i, b in enumerate(blocks, 1):
        b.id = f"b{i}"
    kept = {id(b) for b in blocks}
    for b in blocks:                                           # links become ids once the blocks are numbered
        b.children = [c.id for c in b.style.pop("_children", []) if id(c) in kept]
        b.term_refs = [{"term": t, "definition": d.id, "start": s, "end": e,
                        **({"row": i, "col": j} if i is not None else {})}
                       for t, d, s, e, i, j in b.style.pop("_term_refs", []) if id(d) in kept]

    report = {
        "n_pages": len(doc.pages), "n_raw_blocks": n_raw, "n_blocks": len(blocks),
        "rules_fired": dict(rules.report),
        "rules_trace": rules.trace,                # why the rules left something out (dynamic.py shows it)
        "carrier_config_lines": cfg["_carrier_lines"],
        **({"evidence": rules.evidence_report} if rules.evidence_report else {}),
        "timings": {k: round(v, 3) for k, v in timings.items()},
        "seconds_per_page": round(sum(timings.values()) / max(len(doc.pages), 1), 3),
    }
    if ocr_pages:
        report["ocr_pages"] = ocr_pages
    if pdf:
        margin_rx = [re.compile(p, re.I) for p in cfg.get("margin_patterns", [])]
        report["page_check"] = page_coverage(blocks, page_texts(pdf), rules.removed_margin_keys,
                                             margin_rx, cfg["page_check"]["min_coverage"],
                                             rules.removed_margin_tokens)

    return Document(doc_id=doc.doc_id, parser=doc.parser, pages=doc.pages, blocks=blocks,
                    carrier=carrier, mode="rules", report=report)


def _ocr_pages(doc: Document, pdf: Path | None, dcfg: dict, min_text_share: float) -> dict:
    """Pipeline step 2: the pages read by OCR, each with why, how much its text looks like words, and, when that
    is below ocr_min_quality, flagged with the other engines installed here (the user picks one and converts
    again with docling.ocr_engine)."""
    pages = {b.page for b in doc.blocks if "ocr_page" in b.flags}
    if not pages:
        return {}
    why = pages_needing_ocr(pdf, min_text_share) if pdf else {}
    images = page_images(pdf) if pdf else {}
    engine = dcfg.get("ocr_engine", "rapidocr")
    others = [e for e in ocr_engines_available() if e != engine]
    out = {}
    for p in sorted(pages):
        text = " ".join(b.text for b in doc.blocks if b.page == p and b.text)
        q = ocr_text_quality(text)
        w, h = doc.pages.get(p, (1, 1))
        pictures = sum((x1 - x0) * (y1 - y0) for x0, y0, x1, y1 in images.get(p, [])) >= 0.3 * w * h
        # broken text, or an image over 30% of the page (a scan) from which OCR read almost nothing; no text and
        # no image: a blank page or vector drawings
        flagged = (q is not None and q < dcfg.get("ocr_min_quality", 0.85)) or (pictures and len(text.split()) < 20)
        out[p] = {"reason": why.get(p, "ocr"), "engine": engine, "text_quality": q, "flagged": flagged,
                  **({"alternatives": others} if flagged else {})}
    return out
