"""Data model shared by every stage of the parsing pipeline.

All coordinates are PDF points with a top-left origin: bbox = [x0, y0, x1, y1].
"""
from __future__ import annotations

from dataclasses import dataclass, field, asdict
from typing import Any

SCHEMA_VERSION = "1.0"

# Block types of the standard (parser-independent) format.
BLOCK_TYPES = [
    "heading", "text", "list_item", "table", "caption", "footnote",
    "figure", "page_header", "page_footer", "definition",
    "key_value", "example", "notice", "toc_entry", "form_field", "formula",
]
# Types added by the structure step (rules.structure) after the SLM, which never sees them.
STRUCTURE_TYPES = ["key_value", "example", "notice", "toc_entry", "form_field", "formula"]
# Heading markers: hints for the segmentation step, which rebuilds the hierarchy.
HEADING_MARKERS = ["section", "article", "clause", "other"]


@dataclass
class Prov:
    """Where a block (or a piece of a merged block) sits in the PDF."""
    page: int
    bbox: list[float]


@dataclass
class Block:
    id: str
    type: str
    text: str
    prov: list[Prov]
    rows: list[list[str]] | None = None          # tables only
    heading_hint: dict[str, Any] | None = None   # {"marker": ..., "number": ...}
    term: str | None = None                      # definitions only: the defined term (text = its definition)
    key: str | None = None                       # key_value only: the label (text = the value)
    aliases: list[str] = field(default_factory=list)   # definitions: other names of the term, substrings of it
    children: list[str] = field(default_factory=list)  # definition / key_value / example: ids of the blocks that belong to it
    section_path: str | None = None              # titles of the headings above the block, " > " separated
    glossary: str | None = None                  # definitions: title of the glossary the entry belongs to
    term_refs: list[dict[str, Any]] = field(default_factory=list)  # defined terms used in the text:
                                                 # {"term", "definition" (block id), "start", "end"}
    values: list[dict[str, Any]] = field(default_factory=list)  # amounts, %, dates
    flags: list[str] = field(default_factory=list)              # what changed it
    style: dict[str, Any] = field(default_factory=dict)         # font size, bold, level
    confidence: float = 1.0                                     # of type/hint decision
    source: str = "parser"                                      # parser | rules | slm

    @property
    def page(self) -> int:
        return self.prov[0].page

    @property
    def bbox(self) -> list[float]:
        return self.prov[0].bbox

    def to_dict(self, debug: bool = False) -> dict[str, Any]:
        d = asdict(self)
        if not debug:
            for k in ("style", "confidence", "source"):
                d.pop(k, None)
        if d["rows"] is None:
            d.pop("rows")
        for k in ("term", "key", "section_path", "glossary"):
            if d[k] is None:
                d.pop(k)
        for k in ("aliases", "children", "term_refs"):
            if not d[k]:
                d.pop(k)
        return d


@dataclass
class Document:
    doc_id: str
    parser: str
    pages: dict[int, tuple[float, float]]   # page -> (width, height)
    blocks: list[Block]
    carrier: str | None = None
    mode: str | None = None
    report: dict[str, Any] = field(default_factory=dict)

    def to_dict(self, debug: bool = False) -> dict[str, Any]:
        return {
            "schema_version": SCHEMA_VERSION,
            "doc_id": self.doc_id,
            "carrier": self.carrier,
            "parser": self.parser,
            "mode": self.mode,
            "pages": [{"page": p, "width": w, "height": h}
                      for p, (w, h) in sorted(self.pages.items())],
            "blocks": [b.to_dict(debug) for b in self.blocks],
            "report": self.report,
        }
