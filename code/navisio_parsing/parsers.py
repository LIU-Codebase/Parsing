"""Parser adapters: turn a PDF into raw blocks in our data model.

- pymupdf: fast, no GPU, no OCR. Also used to read the raw text layer for checks.
- docling: layout model + OCR. Accepts a PDF (needs Docling models) or a
  Docling JSON exported elsewhere (e.g. on a machine with GPU / internet).

Adding another parser (MinerU, PaddleOCR-VL, Mistral OCR...) means writing one
function that returns a Document with raw blocks.
"""
from __future__ import annotations

import re
from collections import Counter
from pathlib import Path

from rapidfuzz import fuzz

from .models import Block, Document, Prov

_DOCLING_LABELS = {
    "section_header": "heading", "title": "heading",
    "text": "text", "paragraph": "text", "reference": "text", "code": "text",
    "list_item": "list_item",
    "table": "table", "document_index": "table",
    "caption": "caption", "footnote": "footnote",
    "picture": "figure", "chart": "figure", "formula": "formula",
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


def _span_chars(blocks) -> int:
    """Non-space characters in the text spans of PyMuPDF `dict` blocks."""
    return sum(len("".join(s["text"].split())) for b in blocks if b.get("type") == 0
               for line in b["lines"] for s in line["spans"])


def _plain_blocks(page) -> list[tuple[list[float], str]]:
    """(bbox, text) of the page's text blocks from PyMuPDF's plain extraction. The `blocks` mode glues the
    fragments of a line ("Lifeè"), the `text` mode keeps them apart: the block boxes come from the first and
    their text from the second, which carries the same characters in the same order."""
    full = page.get_text()
    boxes = [b for b in page.get_text("blocks") if b[6] == 0]
    if "".join(full.split()) != "".join("".join(b[4].split()) for b in boxes):
        boxes, full = [b for b in boxes if b[4].strip()], None      # orders differ: keep the block's own text
    out, pos = [], 0
    for b in boxes:
        if full is None:
            text = "\n".join(ln.strip() for ln in b[4].splitlines() if ln.strip())
        else:
            need, start = len("".join(b[4].split())), pos
            while need and pos < len(full):
                need -= not full[pos].isspace()
                pos += 1
            text = "\n".join(ln.strip() for ln in full[start:pos].splitlines() if ln.strip())
        if text:
            out.append(([b[0], b[1], b[2], b[3]], text))
    return out


def _body_size(blocks) -> float:
    """Most common font size of the page's spans (0 if there are none)."""
    sizes = [round(s["size"], 1) for b in blocks if b.get("type") == 0
             for line in b["lines"] for s in line["spans"] if s["text"].strip()]
    return Counter(sizes).most_common(1)[0][0] if sizes else 0.0


def _font_name(font: str) -> str:
    """Font name without the subset prefix ("ABCDEF+Arial-Bold" -> "Arial-Bold")."""
    return re.sub(r"^[A-Z]{6}\+", "", font or "")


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


def parse_pymupdf(pdf_path: str | Path, find_tables: bool = True, min_text_share: float = 0.0) -> Document:
    """min_text_share: on a page where the `dict` extraction keeps less than this share of the plain-text
    characters (PyMuPDF can return a page as scattered fragments), the plain extraction is used instead:
    full text, but no font size or bold, so such blocks are never headings by style. 0 turns it off."""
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

        dict_blocks = page.get_text("dict")["blocks"]
        if min_text_share:
            plain = len("".join(page.get_text().split()))
            if plain and _span_chars(dict_blocks) / plain < min_text_share:
                size = _body_size(dict_blocks)
                for box, text in _plain_blocks(page):
                    if any(_overlap(box, tb) > 0.5 for tb in table_boxes):
                        continue
                    n += 1
                    blocks.append(Block(f"r{n}", "text", text, [Prov(pno, box)],
                                        style={"size": size, "bold": False, "n_lines": text.count("\n") + 1,
                                               "bold_prefix": "", "plain_text": True}))
                continue

        for b in dict_blocks:
            if b.get("type") != 0:          # 1 = image block
                continue
            box = list(b["bbox"])
            if any(_overlap(box, tb) > 0.5 for tb in table_boxes):
                continue
            lines, sizes, bold_chars, all_chars, fonts = [], [], 0, 0, Counter()
            for line in b["lines"]:
                txt = "".join(s["text"] for s in line["spans"])
                if txt.strip():
                    lines.append(txt)
                for s in line["spans"]:
                    k = len(s["text"].strip())
                    all_chars += k
                    sizes.append(s["size"])
                    fonts[_font_name(s["font"])] += k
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
                       "bold_prefix": _bold_prefix(b["lines"]),
                       "font": fonts.most_common(1)[0][0] if fonts else ""},
            ))
    # keep page order; within a page sort top-down as a neutral starting order
    blocks.sort(key=lambda b: (b.page, b.bbox[1], b.bbox[0]))
    return Document(doc_id=pdf_path.stem, parser="pymupdf", pages=pages, blocks=blocks)


def page_texts(pdf_path: str | Path) -> dict[int, str]:
    """Raw text layer of every page (used by the page checker)."""
    import pymupdf
    with pymupdf.open(pdf_path) as doc:
        return {p.number + 1: p.get_text("text") for p in doc}


def page_images(pdf_path: str | Path) -> dict[int, list[list[float]]]:
    """Boxes of the raster images of every page (scans, pictures of text): text there only OCR can read."""
    import pymupdf
    with pymupdf.open(pdf_path) as doc:
        return {p.number + 1: [list(i["bbox"]) for i in p.get_image_info()] for p in doc}


# Docling

# OCR engines Docling can use, and the pages that need OCR (pipeline step 2)
OCR_ENGINES = ("rapidocr", "rapidocr_full_page", "easyocr", "tesseract")


def ocr_engines_available() -> list[str]:
    """The engines installed here: RapidOCR (with Docling), EasyOCR and Tesseract only if present."""
    import importlib.util
    import shutil
    out = ["rapidocr", "rapidocr_full_page"] if importlib.util.find_spec("rapidocr") else []
    if importlib.util.find_spec("easyocr"):
        out.append("easyocr")
    if shutil.which("tesseract"):
        out.append("tesseract")
    return out


def pages_needing_ocr(pdf_path: str | Path, min_text_share: float = 0.9) -> dict[int, str]:
    """Page -> why it needs OCR: no text layer (a scan), text drawn as images over an invisible layer (the
    font-aware extraction keeps less than min_text_share of the plain text), or a page mostly covered by
    pictures with little text. Pages with a reliable layer need none."""
    import pymupdf
    out = {}
    with pymupdf.open(pdf_path) as doc:
        for page in doc:
            plain = len("".join(page.get_text().split()))
            area = page.rect.width * page.rect.height or 1
            cover = sum((i["bbox"][2] - i["bbox"][0]) * (i["bbox"][3] - i["bbox"][1]) for i in page.get_image_info()) / area
            if plain < 50:
                out[page.number + 1] = "no text layer"
            elif _span_chars(page.get_text("dict")["blocks"]) / plain < min_text_share:
                out[page.number + 1] = "text drawn as images over an invisible layer"
            elif cover >= 0.4 and plain < 200:
                out[page.number + 1] = "mostly pictures"
    return out


_WORD = re.compile(r"(?:[^\W\d_]{2,}|\d+(?:[.,/]\d+)*[%€]?|[^\W\d_])[.,;:!?)]*$")
_LINK = re.compile(r"^(?:https?://|www\.)\S+$|^[\w.+-]+@[\w-]+\.[\w.]+$", re.I)


def ocr_text_quality(text: str) -> float | None:
    """Share of the tokens of an OCR text that look like words or numbers: letters with at least one vowel, or
    digits with separators. Broken OCR gives mixed letters, digits and symbols ("l1x#q", "rn0d"). None if empty."""
    toks = [t.strip("(\"'«»") for t in text.split()]
    toks = [t for t in toks if t and not (len(t) <= 2 and not any(c.isalnum() for c in t))]   # "€", "-", "%"
    if not toks:
        return None
    def ok(t):
        if _LINK.match(t):
            return True
        return bool(_WORD.match(t)) and (not t[0].isalpha() or len(t) < 3 or any(c in "aeiouàèéìòùAEIOUÀÈÉÌÒÙyY" for c in t))
    return round(sum(map(ok, toks)) / len(toks), 3)


def _runs(pages) -> list[tuple[int, int]]:
    runs = []
    for p in sorted(pages):
        if runs and p == runs[-1][1] + 1:
            runs[-1][1] = p
        else:
            runs.append([p, p])
    return [tuple(r) for r in runs]


_CONVERTERS: dict = {}


def _converter(ocr: bool, engine: str = "rapidocr"):
    """One Docling converter per OCR setting, kept for the whole run (the models load once)."""
    key = (ocr, engine)
    if key not in _CONVERTERS:
        from docling.datamodel.base_models import InputFormat
        from docling.datamodel import pipeline_options as po
        from docling.document_converter import DocumentConverter, PdfFormatOption
        opts = {"rapidocr": lambda: po.RapidOcrOptions(), "rapidocr_full_page": lambda: po.RapidOcrOptions(force_full_page_ocr=True),
                "easyocr": lambda: po.EasyOcrOptions(), "tesseract": lambda: po.TesseractCliOcrOptions()}
        pipe = po.PdfPipelineOptions(do_ocr=ocr, **({"ocr_options": opts[engine]()} if ocr and engine in opts else {}))
        _CONVERTERS[key] = DocumentConverter(format_options={InputFormat.PDF: PdfFormatOption(pipeline_options=pipe)})
    return _CONVERTERS[key]


def convert_pdf(pdf_path: str | Path, ocr="auto", engine: str = "rapidocr", min_text_share: float = 0.9):
    """Docling conversion. ocr True/False: one pass with or without OCR. ocr "auto" (step 2): the whole PDF
    without OCR, then only the pages that need it (pages_needing_ocr) with OCR, run by run of pages.
    Returns the main DoclingDocument and a list of (page range, DoclingDocument) for the OCR pages."""
    if ocr != "auto":
        return _converter(bool(ocr), engine).convert(str(pdf_path)).document, []
    base = _converter(False).convert(str(pdf_path)).document
    parts = [((a, b), _converter(True, engine).convert(str(pdf_path), page_range=(a, b)).document)
             for a, b in _runs(pages_needing_ocr(pdf_path, min_text_share))]
    return base, parts


def ocr_sidecars(json_path: Path) -> list[tuple[tuple[int, int], Path]]:
    """The OCR conversions saved next to a Docling JSON: <stem>.ocr_<a>-<b>.json."""
    out = []
    for f in sorted(json_path.parent.glob(f"{json_path.stem}.ocr_*.json")):
        a, b = f.stem.rsplit(".ocr_", 1)[1].split("-")
        out.append(((int(a), int(b)), f))
    return out


def save_conversion(base, parts, out: Path):
    """The main conversion as <stem>.json and each OCR run as <stem>.ocr_<a>-<b>.json."""
    out.parent.mkdir(parents=True, exist_ok=True)
    for _, old in ocr_sidecars(out):
        old.unlink()
    base.save_as_json(out)
    for (a, b), d in parts:
        d.save_as_json(out.with_name(f"{out.stem}.ocr_{a}-{b}.json"))


def _load_docling(source: str | Path, ocr=True):
    """Docling's standard pipeline (layout model + text cells from the PDF); a saved JSON is loaded as is, with
    its OCR sidecars. Returns the main DoclingDocument and the OCR parts."""
    source = Path(source)
    if source.suffix.lower() == ".json":
        from docling_core.types.doc import DoclingDocument
        return DoclingDocument.load_from_json(source), [(r, DoclingDocument.load_from_json(f))
                                                        for r, f in ocr_sidecars(source)]
    return convert_pdf(source, ocr)


def parse_docling(source: str | Path, doc_id: str | None = None, ocr=True) -> Document:
    """ocr: True/False runs Docling's OCR on a PDF source or not; "auto" only on the pages that need it.
    The blocks of an OCR part replace the main conversion's blocks of its pages (flag "ocr_page")."""
    base, parts = _load_docling(source, ocr)
    doc = _docling_blocks(base, doc_id or Path(source).stem)
    for (a, b), d in parts:
        part = _docling_blocks(d, doc.doc_id, prefix=f"o{a}_")
        for blk in part.blocks:
            blk.flags.append("ocr_page")
        doc.blocks = [blk for blk in doc.blocks if not a <= blk.page <= b] + \
                     [blk for blk in part.blocks if a <= blk.page <= b]
    doc.blocks.sort(key=lambda blk: blk.page)            # stable: keeps Docling's order inside a page
    return doc


def _docling_blocks(ddoc, doc_id: str, prefix: str = "r") -> Document:
    from docling_core.types.doc import ContentLayer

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
        if str(label.value) == "document_index":          # a table of contents: its rows become toc entries
            style["document_index"] = True
        blocks.append(Block(f"{prefix}{n}", btype, text.strip(), provs, rows=rows, style=style))
    return Document(doc_id=doc_id, parser="docling", pages=pages, blocks=blocks)


# Structure from one parser, text from the PDF's text layer

_LAYER_KINDS = ("text", "heading", "list_item", "caption", "footnote", "page_header", "page_footer")


def _layer_lines(page) -> list[tuple[str, list]]:
    """Lines of the plain text layer in reading order, each with the rects where search_for finds it.
    On pages whose text is drawn as images over an invisible layer, the font-aware extraction misses most of the
    text but the plain extraction and the search still see it. A plain line can run over several visual lines
    ("AppendiceDocumento": the term and the first word of its definition): its rects are the hits that follow
    each other within 30 points. Lines that are not found get no rect."""
    out, last = [], -1e9
    for line in (ln.strip() for ln in page.get_text().splitlines()):
        if not line:
            continue
        hits = page.search_for(line)
        i = next((k for k, r in enumerate(hits) if r.y0 >= last - 2), None)
        if i is None:
            out.append((line, []))
            continue
        rects = [hits[i]]
        for r in hits[i + 1:]:
            if not rects[-1].y0 < r.y0 <= rects[-1].y0 + 30:
                break
            rects.append(r)
        last = rects[-1].y0
        out.append((line, [[r.x0, r.y0, r.x1, r.y1] for r in rects]))
    return out


def _prefix_cut(line: str, guide: str) -> int | None:
    """Index in `line` right after the characters that spell `guide` (letters and digits only, any case)."""
    g = re.sub(r"\W", "", guide).lower()
    if not g:
        return None
    k = 0
    for i, ch in enumerate(line):
        if ch.isalnum():
            if k >= len(g) or ch.lower() != g[k]:
                return None
            k += 1
            if k == len(g):
                return i + 1
    return None


def _words(text: str) -> set[str]:
    return set(re.findall(r"\w+", text.lower()))


def _align(lines: list[tuple[str, list, str | None]], blocks: list[Block]) -> list[int]:
    """Monotone assignment of the layer lines (in order) to the blocks (in reading order) that maximises
    word overlap with each block's own (OCR) text, plus 0.3 when the line's position from search_for falls
    inside the block. Positions alone are unreliable (a short line like "per" is found in many places), OCR text
    alone is sometimes garbage: together, and in order, they place every line. A line cut off a term (third
    element: that term) never goes back to the term's block."""
    def score(line, rects, banned, b):
        if banned is not None and b.text.strip() == banned:
            return -5.0
        w = _words(line)
        s = len(w & _words(b.text)) / len(w) if w else 0.0
        if rects:
            y = (rects[0][1] + rects[0][3]) / 2
            s += 0.3 * (b.bbox[1] - 2 <= y <= b.bbox[3] + 2)
        return s
    n, m = len(lines), len(blocks)
    best = [[0.0] * m for _ in range(n)]
    back = [[0] * m for _ in range(n)]
    for i, (line, rects, banned) in enumerate(lines):
        run, arg = float("-inf"), 0
        for j in range(m):
            if i:
                if best[i - 1][j] >= run:          # ties go to the later block
                    run, arg = best[i - 1][j], j
            best[i][j] = score(line, rects, banned, blocks[j]) + (run if i else 0.0)
            back[i][j] = arg
    j = max(range(m), key=lambda k: best[n - 1][k])
    out = [0] * n
    for i in range(n - 1, -1, -1):
        out[i] = j
        j = back[i][j]
    return out


def _cut_terms(line: str, shorts: list[str]) -> list[tuple[str, str | None]]:
    """Cut a layer line around the whole text of a short block (a term) when it sits at the start of the line or
    right after a sentence end, and what follows starts with a capital: "AppendiceDocumento",
    "...Assicurative.Capitale Assicurato È l'importo". Returns (piece, term it was cut off, if any)."""
    for s in shorts:
        for m in re.finditer(r"(?:^|(?<=[.;:]))\s*", line):
            start = m.end()
            cut = _prefix_cut(line[start:], s)
            if cut and line[start + cut:].strip()[:1].isupper():
                head, rest = line[:start].strip(), line[start + cut:].strip()
                tail = _cut_terms(rest, shorts)
                return ([(head, None)] if head else []) + [(line[start:start + cut], None),
                                                          (tail[0][0], tail[0][1] or s)] + tail[1:]
    return [(line, None)]


def text_from_layer(doc: Document, pdf_path: str | Path, min_text_share: float,
                    all_pages: bool = False, words: bool = False) -> tuple[Document, int]:
    """Keep the blocks, types and order of a layout parser and take their text from the PDF's text layer: on the
    pages where the font-aware extraction keeps less than min_text_share of the plain text (Docling with OCR on
    text drawn as images), or on every page with all_pages (for a parser whose text is not always verbatim).
    A layer line that starts with the whole text of a short block and goes on with a capital ("AppendiceDocumento":
    term glued to the first word of its definition) is cut there first; then the lines are aligned to the blocks
    (_align). Lines inside a table are left to the table. A text block that gets no line is dropped (its text has
    nothing behind it in the PDF); a figure that gets lines becomes text (a title drawn big enough to be taken for
    a picture). Returns the document and the number of blocks whose text now comes from the layer.
    With words (and all_pages), the pages with reliable positions work word by word: each word of the layer goes to
    the block whose box holds its centre (the smallest, if boxes overlap), so a block's text is exactly the PDF's
    words in its box, in reading order; a word in no box is left to recover_missing_text, and a block with no word
    keeps the parser's text (OCR of an image: nothing behind it in the layer)."""
    import pymupdf
    n_fused = 0
    inside = lambda r, b: b.bbox[0] - 2 <= (r[0] + r[2]) / 2 <= b.bbox[2] + 2 and b.bbox[1] - 2 <= (r[1] + r[3]) / 2 <= b.bbox[3] + 2
    with pymupdf.open(pdf_path) as pdf:
        for pno in sorted(doc.pages):
            page = pdf[pno - 1]
            plain = len("".join(page.get_text().split()))
            failing = bool(plain) and _span_chars(page.get_text("dict")["blocks"]) / plain < min_text_share
            if not plain or not (failing or all_pages):
                continue
            pb = [b for b in doc.blocks if b.page == pno and (b.type in _LAYER_KINDS or b.type == "figure")]
            tables = [b for b in doc.blocks if b.page == pno and b.type == "table"]
            if not any(b.type != "figure" for b in pb):
                continue
            got = {b.id: [] for b in pb}
            if failing:     # no reliable positions: monotone alignment of the plain lines (_align)
                shorts = sorted({b.text.strip() for b in pb if 3 <= len(b.text.strip()) <= 60}, key=len, reverse=True)
                lines = []
                for line, rects in _layer_lines(page):
                    if rects and any(inside(rects[0], t) for t in tables):
                        continue
                    pieces = _cut_terms(line, shorts)
                    # the first piece keeps the line's position; the others have none (the alignment uses words)
                    lines += [(p, rects[:1] if k == 0 else [], banned) for k, (p, banned) in enumerate(pieces)]
                for (line, _, _), j in zip(lines, _align(lines, pb) if lines else []):
                    got[pb[j].id].append(line)
            elif words:     # exact word boxes: each word goes to the smallest block holding its centre
                area = lambda b: (b.bbox[2] - b.bbox[0]) * (b.bbox[3] - b.bbox[1])
                lines_of = {k: {} for k in got}           # block -> PDF line -> words, in the layer's own order
                for x0, y0, x1, y1, w, bno, lno, wno in page.get_text("words"):
                    r = (x0, y0, x1, y1)
                    if any(inside(r, t) for t in tables):
                        continue
                    hits = [b for b in pb if b.type != "figure" and inside(r, b)]
                    if hits:
                        lines_of[min(hits, key=area).id].setdefault((bno, lno), []).append((wno, w))
                for b in pb:
                    if b.type == "figure" or not lines_of[b.id]:
                        continue
                    # lines joined by a space, as Docling joins them: the rules read a Docling block as one line
                    text = " ".join(" ".join(w for _, w in sorted(ws)) for _, ws in sorted(lines_of[b.id].items()))
                    # the layer's words replace the parser's only when they are the same words (a box drawn too
                    # narrow, or over a neighbour, would lose or add text): else the parser's text stays
                    same = fuzz.token_set_ratio(text, b.text) >= 90 and 0.8 <= len(text) / max(len(b.text), 1) <= 1.25
                    if same:
                        got[b.id] = [text]
                    else:
                        del got[b.id]           # not counted as taken from the layer
            else:           # exact line boxes: each line goes to the smallest block that contains it
                area = lambda b: (b.bbox[2] - b.bbox[0]) * (b.bbox[3] - b.bbox[1])
                loose = []
                for blk in page.get_text("dict")["blocks"]:
                    for ln in blk.get("lines", []):
                        text = "".join(s["text"] for s in ln["spans"]).strip()
                        r = ln["bbox"]
                        if not text or any(inside(r, t) for t in tables):
                            continue
                        hits = [b for b in pb if inside(r, b)]
                        if hits:
                            got[min(hits, key=area).id].append((r[1], r[0], text))
                        else:
                            loose.append((r, text))
                for k in got:      # reading order inside a block: top to bottom, left to right
                    got[k] = [t for _, _, t in sorted(got[k])]
                for r, text in loose:    # text the parser did not place in any block
                    nb = Block(f"L{pno}_{len(doc.blocks)}", "text", text, [Prov(pno, list(r))], flags=["text_from_layer"])
                    doc.blocks.append(nb)
            # failing pages: layer lines break anywhere; elsewhere they are the visual lines
            sep = " " if failing or words else "\n"
            keep = []
            for b in doc.blocks:
                if b.page != pno or b.id not in got:
                    keep.append(b)
                elif got[b.id]:
                    b.text = sep.join(got[b.id])
                    if b.type == "figure":
                        b.type = "text"
                    b.flags.append("text_from_layer")
                    keep.append(b)
                    n_fused += 1
                elif b.type == "figure" or (words and not failing):     # no word in the box: the parser's text
                    keep.append(b)
            doc.blocks = keep
    return doc, n_fused


PARSERS = {"pymupdf": parse_pymupdf, "docling": parse_docling}
