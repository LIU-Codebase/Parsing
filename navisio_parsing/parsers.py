"""Parser adapters: turn a PDF into raw blocks in our data model.

- pymupdf: fast, no GPU, no OCR. Also used to read the raw text layer for checks.
- docling: layout model + OCR. Accepts a PDF (needs Docling models) or a
  Docling JSON exported elsewhere (e.g. on a machine with GPU / internet).

Adding another parser (MinerU, PaddleOCR-VL, Mistral OCR...) means writing one
function that returns a Document with raw blocks.
"""
from __future__ import annotations

from pathlib import Path

from .models import Block, Document, Prov

_DOCLING_LABELS = {
    "section_header": "heading", "title": "heading",
    "text": "text", "paragraph": "text", "reference": "text", "code": "text",
    "list_item": "list_item",
    "table": "table", "document_index": "table",
    "caption": "caption", "footnote": "footnote",
    "picture": "figure", "chart": "figure", "formula": "text",
    "page_header": "page_header", "page_footer": "page_footer",
}


# PyMuPDF
 
def _overlap(inner, outer) -> float:
    """Share of `inner`'s area that lies inside `outer`."""
    w = min(inner[2], outer[2]) - max(inner[0], outer[0])
    h = min(inner[3], outer[3]) - max(inner[1], outer[1])
    area = max((inner[2] - inner[0]) * (inner[3] - inner[1]), 1e-6)
    return max(w, 0) * max(h, 0) / area


def _cell_text(page, rect) -> str:
    """Rebuild a cell's text from words: keeps the spaces table.extract() can lose."""
    if rect is None:
        return ""
    words = page.get_text("words", clip=rect)
    words.sort(key=lambda w: (round(w[1]), w[0]))
    return " ".join(w[4] for w in words).strip()


def _table_rows(page, table) -> list[list[str]]:
    """Cell texts of a PyMuPDF table. A cell the finder could not outline (merged, borderless) comes
    back as None: its area is rebuilt from the column bounds and the row's box, so its text is kept."""
    cols: dict[int, list[float]] = {}
    for r in table.rows:
        for j, c in enumerate(r.cells):
            if c is not None:
                x = cols.setdefault(j, [c[0], c[2]])
                x[0], x[1] = min(x[0], c[0]), max(x[1], c[2])
    rows = []
    for r in table.rows:
        out = []
        for j, c in enumerate(r.cells):
            if c is None and j in cols:
                c = (cols[j][0], r.bbox[1], cols[j][1], r.bbox[3])
            out.append(_cell_text(page, c))
        rows.append(out)
    return rows


def _is_bold(span) -> bool:
    return bool(span["flags"] & 16 or "bold" in span["font"].lower())


def _bold_prefix(lines) -> str:
    """Leading run of bold spans of the first non-empty line ('' if it does not start bold)."""
    for line in lines:
        if not "".join(s["text"] for s in line["spans"]).strip():
            continue
        run = []
        for s in line["spans"]:
            if s["text"].strip() and not _is_bold(s):
                break
            if s["text"].strip() or run:        # skip blanks before the first bold span
                run.append(s["text"])
        return "".join(run).strip()
    return ""


def parse_pymupdf(pdf_path: str | Path, find_tables: bool = True) -> Document:
    import pymupdf

    pdf_path = Path(pdf_path)
    doc = pymupdf.open(pdf_path)
    pages, blocks = {}, []
    n = 0
    for page in doc:
        pno = page.number + 1
        pages[pno] = (page.rect.width, page.rect.height)

        table_boxes = []
        if find_tables:
            try:
                for t in page.find_tables().tables:
                    rows = _table_rows(page, t)
                    if not rows:
                        continue
                    n += 1
                    box = list(t.bbox)
                    table_boxes.append(box)
                    blocks.append(Block(f"r{n}", "table", "", [Prov(pno, box)], rows=rows))
            except Exception:  # table finder is best effort
                pass

        for b in page.get_text("dict")["blocks"]:
            if b.get("type") != 0:          # 1 = image block
                continue
            box = list(b["bbox"])
            if any(_overlap(box, tb) > 0.5 for tb in table_boxes):
                continue
            lines, sizes, bold_chars, all_chars = [], [], 0, 0
            for line in b["lines"]:
                txt = "".join(s["text"] for s in line["spans"])
                if txt.strip():
                    lines.append(txt)
                for s in line["spans"]:
                    k = len(s["text"].strip())
                    all_chars += k
                    sizes.append(s["size"])
                    if _is_bold(s):
                        bold_chars += k
            text = "\n".join(lines).strip()
            if not text:
                continue
            n += 1
            blocks.append(Block(
                f"r{n}", "text", text, [Prov(pno, box)],
                style={"size": max(sizes) if sizes else 0,
                       "bold": all_chars > 0 and bold_chars / all_chars > 0.6,
                       "n_lines": len(lines),
                       "bold_prefix": _bold_prefix(b["lines"])},
            ))
    # keep page order; within a page sort top-down as a neutral starting order
    blocks.sort(key=lambda b: (b.page, b.bbox[1], b.bbox[0]))
    return Document(doc_id=pdf_path.stem, parser="pymupdf", pages=pages, blocks=blocks)


def page_texts(pdf_path: str | Path) -> dict[int, str]:
    """Raw text layer of every page (used by the page checker)."""
    import pymupdf
    with pymupdf.open(pdf_path) as doc:
        return {p.number + 1: p.get_text("text") for p in doc}


# Docling

def _load_docling(source: str | Path):
    source = Path(source)
    if source.suffix.lower() == ".json":
        from docling_core.types.doc import DoclingDocument
        return DoclingDocument.load_from_json(source)
    from docling.document_converter import DocumentConverter
    return DocumentConverter().convert(str(source)).document


def parse_docling(source: str | Path, doc_id: str | None = None) -> Document:
    from docling_core.types.doc import ContentLayer

    ddoc = _load_docling(source)
    pages = {int(no): (p.size.width, p.size.height) for no, p in ddoc.pages.items()}
    blocks, n = [], 0
    layers = {ContentLayer.BODY, ContentLayer.FURNITURE}
    for item, _level in ddoc.iterate_items(included_content_layers=layers):
        label = getattr(item, "label", None)
        if label is None or not getattr(item, "prov", None):
            continue
        btype = _DOCLING_LABELS.get(str(label.value), "text")
        provs = []
        for pr in item.prov:
            h = pages.get(pr.page_no, (0, 0))[1]
            bb = pr.bbox.to_top_left_origin(page_height=h)
            provs.append(Prov(pr.page_no, [bb.l, bb.t, bb.r, bb.b]))
        rows = None
        text = getattr(item, "text", "") or ""
        if btype == "table":
            rows = [[(c.text or "").strip() for c in r] for r in item.data.grid]
            text = ""
        elif btype == "figure":
            text = ""
        n += 1
        style = {}
        if hasattr(item, "level"):
            style["level"] = item.level
        if getattr(item, "formatting", None) is not None and item.formatting.bold:
            style["bold"] = True
        blocks.append(Block(f"r{n}", btype, text.strip(), provs, rows=rows, style=style))
    name = doc_id or Path(source).stem
    return Document(doc_id=name, parser="docling", pages=pages, blocks=blocks)


PARSERS = {"pymupdf": parse_pymupdf, "docling": parse_docling}
