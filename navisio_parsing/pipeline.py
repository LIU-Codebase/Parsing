"""End-to-end parsing: parser -> parser-level fixes -> normalisation -> standard JSON.

Three normalisation modes, as suggested by the tutor:
- rules : deterministic rules only (common + carrier config)
- slm   : the SLM alone does cleaning, typing, headings, header/footer removal
          and paragraph continuation
- hybrid: rules first; only low-confidence blocks go to the SLM

Parser-level fixes run in every mode (layout must be fixed at parsing stage):
reading order, glossary definitions (term + definition pairing), recovery of text
the parser dropped, tables split across pages, value extraction.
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
from .slm import SLMConfig, SLMNormalizer, merge_flagged

MODES = ("rules", "slm", "hybrid")


def run(source: str | Path, parser: str = "pymupdf", mode: str = "rules",
        carrier: str | None = None, pdf: str | Path | None = None,
        slm_cfg: SLMConfig | None = None, slm_client=None,
        config_dir: str | Path | None = None, cfg_overrides: dict | None = None) -> Document:
    """source: PDF path (or Docling JSON when parser='docling').
    pdf: the original PDF when source is a Docling JSON (for checks/recovery)."""
    if mode not in MODES:
        raise ValueError(f"mode must be one of {MODES}")
    source = Path(source)
    pdf = Path(pdf) if pdf else (source if source.suffix.lower() == ".pdf" else None)
    cfg = load_config(carrier, config_dir)
    if cfg_overrides:                          # e.g. a benchmark variant: {"granite": {"text_from_layer": "off"}}
        cfg = _merge(cfg, copy.deepcopy(cfg_overrides))
    timings = {}

    t = time.perf_counter()
    extract = {"min_text_share": cfg.get("pymupdf", {}).get("min_text_share", 0.0)}
    opts = extract if parser == "pymupdf" else {"ocr": cfg.get("docling", {}).get("ocr", True)}
    doc = PARSERS[parser](source, **opts)
    n_layer = 0
    # text_from_layer: failing (pages whose font extraction fails), all (every page), off
    tfl = (cfg.get(parser) or {}).get("text_from_layer", "off") if parser != "pymupdf" else "off"
    tfl = {True: "failing", False: "off"}.get(tfl, tfl)
    if pdf and tfl in ("failing", "all"):
        doc, n_layer = text_from_layer(doc, pdf, extract["min_text_share"], all_pages=tfl == "all")
    timings["parse_s"] = time.perf_counter() - t
    n_raw = len(doc.blocks)

    raw_doc = parse_pymupdf(pdf, find_tables=False, **extract) if (pdf and parser != "pymupdf") else None
    rules = RuleNormalizer(cfg)
    if n_layer:
        rules.report["text_from_layer"] = n_layer
    slm = None
    if mode in ("slm", "hybrid"):
        slm = SLMNormalizer(slm_cfg or SLMConfig(), client=slm_client)

    t = time.perf_counter()
    if mode == "rules":
        blocks = rules.post_slm(rules.pre_slm(doc, raw_doc))
    elif mode == "hybrid":
        blocks = rules.pre_slm(doc, raw_doc)
        thr = cfg["hybrid"]["confidence_threshold"]
        uncertain = {b.id for b in blocks if b.confidence < thr}
        # the SLM may only remove what the rules flagged as an uncertain header/footer; its drops are then
        # applied to the same text elsewhere (second rules pass) before the merges
        margin_ids = {b.id for b in blocks if "margin_candidate" in b.flags}
        blocks = slm.run(blocks, doc.pages, only_ids=uncertain, rewrite_text=False, droppable=margin_ids)
        blocks = rules.propagate_drops(blocks, slm.dropped, doc.pages)
        blocks = rules.post_slm(blocks)
    else:  # slm only: parser-level fixes, then the SLM does the normalisation
        blocks = rules.recover_missing_text(doc.blocks, raw_doc, doc.pages)
        blocks = rules.definitions(blocks, doc.pages, margins_removed=False)
        blocks = rules.reading_order(blocks, doc.pages, doc.parser)
        blocks = slm.run(blocks, doc.pages, rewrite_text=True)
        blocks = rules.propagate_drops(blocks, slm.dropped, doc.pages)
        blocks = merge_flagged(blocks)
        blocks = rules.values(rules.merge_tables(blocks))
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
    if slm:
        base = dict.fromkeys(["calls", "retries", "invalid_json", "schema_invalid", "failed_windows",
                              "missing_ids", "text_rejected", "term_rejected", "truncated", "drop_ignored", "blocks_sent", "blocks_dropped",
                              "tokens_in", "tokens_out", "latency_s"], 0)
        base.update(slm.stats)
        report["slm"] = {"model": slm.cfg.model, "constrained": slm.cfg.constrained,
                         **{k: (round(v, 3) if isinstance(v, float) else v) for k, v in base.items()},
                         "estimated_cost": round(slm.cost(), 5)}
    if pdf:
        margin_rx = [re.compile(p, re.I) for p in cfg.get("margin_patterns", [])]
        report["page_check"] = page_coverage(blocks, page_texts(pdf), rules.removed_margin_keys,
                                             margin_rx, cfg["page_check"]["min_coverage"])

    return Document(doc_id=doc.doc_id, parser=doc.parser, pages=doc.pages, blocks=blocks,
                    carrier=carrier, mode=mode, report=report)
