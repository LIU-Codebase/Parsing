"""Simulate a Docling export of the sample with Docling-like mistakes:
blocks interleaved across the two columns and the side text box dropped."""
import sys
from pathlib import Path

from docling_core.types.doc import (BoundingBox, CoordOrigin, DocItemLabel, DoclingDocument,
                                    ProvenanceItem, Size, TableCell, TableData)

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from navisio_parsing.parsers import parse_pymupdf  # noqa: E402

samples = Path(__file__).resolve().parents[2] / "data" / "samples"
raw = parse_pymupdf(samples / "sample_cga.pdf")
doc = DoclingDocument(name="sample_cga")
for p, (w, h) in raw.pages.items():
    doc.add_page(page_no=p, size=Size(width=w, height=h))

blocks = sorted(raw.blocks, key=lambda b: (b.page, round(b.bbox[1] / 40), b.bbox[0]))  # row-wise: mixes columns
for b in blocks:
    if b.text.startswith("Nota:"):
        continue                                         # dropped text box
    x0, y0, x1, y1 = b.bbox
    prov = ProvenanceItem(page_no=b.page, bbox=BoundingBox(l=x0, t=y0, r=x1, b=y1, coord_origin=CoordOrigin.TOPLEFT),
                          charspan=(0, len(b.text)))
    if b.type == "table":
        cells = [TableCell(text=c, start_row_offset_idx=i, end_row_offset_idx=i + 1,
                           start_col_offset_idx=j, end_col_offset_idx=j + 1)
                 for i, r in enumerate(b.rows) for j, c in enumerate(r)]
        doc.add_table(data=TableData(num_rows=len(b.rows), num_cols=len(b.rows[0]), table_cells=cells), prov=prov)
    elif y0 < 40:
        doc.add_text(label=DocItemLabel.PAGE_HEADER, text=b.text, prov=prov)
    elif y0 > 800:
        doc.add_text(label=DocItemLabel.PAGE_FOOTER, text=b.text, prov=prov)
    elif b.style.get("bold"):
        doc.add_heading(text=b.text, prov=prov)
    else:
        doc.add_text(label=DocItemLabel.TEXT, text=b.text.replace("\n", " "), prov=prov)
out = samples / "docling_json" / "sample_cga.json"
out.parent.mkdir(exist_ok=True)
doc.save_as_json(out)
print("written", out)
