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

import re
import time
from pathlib import Path

from .checks import page_coverage
from .config import load_config
from .models import Document
from .parsers import PARSERS, page_texts, parse_pymupdf
from .rules import RuleNormalizer, _key
from .slm import SLMConfig, SLMNormalizer, merge_flagged

MODES = ("rules", "slm", "hybrid")


def run(source: str | Path, parser: str = "pymupdf", mode: str = "rules",
        carrier: str | None = None, pdf: str | Path | None = None,
        slm_cfg: SLMConfig | None = None, slm_client=None,
        config_dir: str | Path | None = None) -> Document:
    """source: PDF path (or Docling JSON when parser='docling').
    pdf: the original PDF when source is a Docling JSON (for checks/recovery)."""
    if mode not in MODES:
        raise ValueError(f"mode must be one of {MODES}")
    source = Path(source)
    pdf = Path(pdf) if pdf else (source if source.suffix.lower() == ".pdf" else None)
    cfg = load_config(carrier, config_dir)
    timings = {}

    t = time.perf_counter()
    doc = PARSERS[parser](source)
    timings["parse_s"] = time.perf_counter() - t
    n_raw = len(doc.blocks)

    raw_doc = parse_pymupdf(pdf, find_tables=False) if (pdf and parser != "pymupdf") else None
    rules = RuleNormalizer(cfg)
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
        blocks = slm.run(blocks, doc.pages, only_ids=uncertain, rewrite_text=False)
        rules.removed_margin_keys |= {_key(b.text) for b in slm.dropped}
        blocks = rules.post_slm(blocks)
    else:  # slm only: parser-level fixes, then the SLM does the normalisation
        blocks = rules.recover_missing_text(doc.blocks, raw_doc, doc.pages)
        blocks = rules.definitions(blocks, doc.pages, margins_removed=False)
        blocks = rules.reading_order(blocks, doc.pages, doc.parser)
        blocks = slm.run(blocks, doc.pages, rewrite_text=True)
        rules.removed_margin_keys |= {_key(b.text) for b in slm.dropped}
        blocks = merge_flagged(blocks)
        blocks = rules.values(rules.merge_tables(blocks))
    timings["normalise_s"] = time.perf_counter() - t

    for i, b in enumerate(blocks, 1):
        b.id = f"b{i}"

    report = {
        "n_pages": len(doc.pages), "n_raw_blocks": n_raw, "n_blocks": len(blocks),
        "rules_fired": dict(rules.report),
        "carrier_config_lines": cfg["_carrier_lines"],
        "timings": {k: round(v, 3) for k, v in timings.items()},
        "seconds_per_page": round(sum(timings.values()) / max(len(doc.pages), 1), 3),
    }
    if slm:
        base = dict.fromkeys(["calls", "retries", "invalid_json", "schema_invalid", "failed_windows",
                              "missing_ids", "text_rejected", "term_rejected", "blocks_sent", "blocks_dropped",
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
