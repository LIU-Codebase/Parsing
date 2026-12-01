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

from .checks import page_coverage
from .config import _merge, load_config
from .models import Document
from .parsers import PARSERS, page_texts, parse_pymupdf, text_from_layer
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
    opts = extract if parser == "pymupdf" else {"ocr": cfg.get("docling", {}).get("ocr", True)}
    doc = PARSERS[parser](source, **opts)
    n_layer = 0
    # text_from_layer: failing (pages whose font extraction fails), all (every page, line by line), bbox (every
    # page, word by word in each block's box), off
    tfl = (cfg.get(parser) or {}).get("text_from_layer", "off") if parser != "pymupdf" else "off"
    tfl = {True: "failing", False: "off"}.get(tfl, tfl)
    if pdf and tfl in ("failing", "all", "bbox"):
        doc, n_layer = text_from_layer(doc, pdf, extract["min_text_share"], all_pages=tfl in ("all", "bbox"),
                                       words=tfl == "bbox")
    timings["parse_s"] = time.perf_counter() - t
    n_raw = len(doc.blocks)

    raw_doc = parse_pymupdf(pdf, find_tables=False, **extract) if (pdf and parser != "pymupdf") else None
    rules = RuleNormalizer(cfg)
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
        "carrier_config_lines": cfg["_carrier_lines"],
        "timings": {k: round(v, 3) for k, v in timings.items()},
        "seconds_per_page": round(sum(timings.values()) / max(len(doc.pages), 1), 3),
    }
    if pdf:
        margin_rx = [re.compile(p, re.I) for p in cfg.get("margin_patterns", [])]
        report["page_check"] = page_coverage(blocks, page_texts(pdf), rules.removed_margin_keys,
                                             margin_rx, cfg["page_check"]["min_coverage"],
                                             rules.removed_margin_tokens)

    return Document(doc_id=doc.doc_id, parser=doc.parser, pages=doc.pages, blocks=blocks,
                    carrier=carrier, mode="rules", report=report)
