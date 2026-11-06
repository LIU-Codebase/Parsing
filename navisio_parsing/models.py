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
]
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
        if d["term"] is None:
            d.pop("term")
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
