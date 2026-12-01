"""Silver gold helpers.

lines <doc> <page>   : print the page's text-layer lines, numbered, with font size/bold when available,
                       and render the page to PNG for visual checking.
build <doc>          : turn data/silver/specs/<doc>/*.json (one file per page) into data/silver/gold/<doc>.json.
--root <folder>      : another silver set (data/silver_new for the PDFs of data/inputs/unseen, unseen2 ...);
                       a doc that is not one of the 5 benchmark PDFs is looked up in data/inputs/*/<doc>.pdf.

Spec format (one JSON list per page), each block:
  {"t": "text|heading|list_item|definition|table|caption|footnote|key_value|example|notice|toc_entry|form_field", "l": "3-5,9", "k": "1-2",
   "h": ["article", "1.2"], "term": "Assicurato", "rows": [["1", "2-3"], ["=literal cell", "4"]],
   "cont": true}
"l" picks lines in reading order; "=..." anywhere gives literal PDF text instead of lines.
"cont": true appends the block to the previous page's last block (paragraph across pages).
"child": true links the block to the last definition (gold "children" = indices in the gold block list).
"""
import json, re, sys
from pathlib import Path
import pymupdf

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from navisio_parsing.paths import DATA, OUTPUT, PDF_DIR  # noqa: E402

D = str(PDF_DIR) + "/"
PDF = {"allianz_periodical4life": "Allianz Periodical4Life.pdf",
       "generali_immagina_adesso": "Generali-Immagina_Adesso-SET_INFORMATIVO-29a54c.pdf",
       "italiana_risparmio": "Italiana Risparmio&Investimento+.pdf",
       "zurich_impresa": "ZURICH-Zurich_Impresa-SET_INFORMATIVO-8435ac.pdf",
       "zurich_salute": "ZURICH-Zurich_Salute-SET_INFORMATIVO-ad05f1.pdf"}
SCRATCH = OUTPUT / "silver_pages"
ROOT = DATA / "silver"


def pdf_of(doc) -> str:
    if doc in PDF:
        return D + PDF[doc]
    hits = sorted((DATA / "inputs").glob(f"*/{doc}.pdf"))
    if not hits:
        raise SystemExit(f"no PDF for {doc}")
    return str(hits[0])


def page_lines(doc, page):
    """Text-layer lines: from the fonts extraction when it is complete, else from plain text."""
    pg = pymupdf.open(pdf_of(doc))[page - 1]
    plain = pg.get_text()
    out = []
    for b in pg.get_text("dict")["blocks"]:
        for ln in b.get("lines", []):
            spans = [s for s in ln["spans"] if s["text"].strip()]
            if spans:
                text = "".join(s["text"] for s in ln["spans"]).strip()
                size = max(s["size"] for s in spans)
                bold = all(s["flags"] & 16 or "Bold" in s["font"] for s in spans)
                out.append((text, f"{size:.1f}{'B' if bold else ''}", round(ln["bbox"][1])))
    got = len("".join(t for t, _, _ in out).split())
    if len("".join(plain.split())) and len("".join("".join(t for t, _, _ in out).split())) / len("".join(plain.split())) < 0.9:
        out = [(t.strip(), "?", None) for t in plain.splitlines() if t.strip()]
    return out


def cmd_lines(doc, page):
    for i, (t, f, y) in enumerate(page_lines(doc, page), 1):
        print(f"{i:3d} [{f:>5} y{y}] {t}")
    SCRATCH.mkdir(parents=True, exist_ok=True)
    pg = pymupdf.open(pdf_of(doc))[page - 1]
    png = SCRATCH / f"{doc}_p{page}.png"
    pg.get_pixmap(dpi=110).save(png)
    print("IMAGE", png)


def _pick(spec, lines):
    # a list mixes line ranges and literals; a string is either one literal ("=...") or "3-5,9"
    toks = spec if isinstance(spec, list) else ([spec] if spec.startswith("=") else spec.split(","))
    parts = []
    for tok in toks:
        tok = tok.strip()
        if tok.startswith("="):
            parts.append(tok[1:])
        elif "-" in tok:
            a, b = map(int, tok.split("-"))
            parts += [lines[i - 1][0] for i in range(a, b + 1)]
        else:
            parts.append(lines[int(tok) - 1][0])
    return " ".join(p.strip() for p in parts if p.strip())


def cmd_build(doc):
    blocks = []
    for f in sorted((ROOT / "specs" / doc).glob("p*.json"), key=lambda p: int(p.stem[1:])):
        page = int(f.stem[1:])
        lines = page_lines(doc, page)
        for s in json.loads(f.read_text()):
            text = _pick(s["l"], lines) if "l" in s else ""
            if s.get("cont") and blocks:
                prev = blocks[-1]
                prev["text"] = (prev["text"] + " " + text).strip()
                prev["prov"].append({"page": page, "bbox": [0, 0, 0, 0]})
                continue
            b = {"type": s["t"], "text": text, "prov": [{"page": page, "bbox": [0, 0, 0, 0]}]}
            if s["t"] == "heading":
                m, n = (s.get("h") or ["other", None])
                b["heading_hint"] = {"marker": m, "number": n}
            if s["t"] == "key_value":                  # "k": lines of the label; "l": lines of the first content block
                b["key"] = _pick(s["k"], lines)
            if s["t"] == "definition":
                term = s["term"]
                if not text.startswith(term):
                    raise SystemExit(f"{f}: term {term!r} is not the start of {text[:60]!r}")
                b["term"] = term
                b["text"] = re.sub(r"^[\s:\-–—]+", "", text[len(term):])
            if s["t"] == "table":
                b["rows"] = [[_pick(c, lines) if c else "" for c in row] for row in s["rows"]]
                b["text"] = ""
            if s.get("child"):                         # belongs to the last definition: its index goes in "children"
                parent = next(i for i in range(len(blocks) - 1, -1, -1) if blocks[i]["type"] == "definition")
                blocks[parent].setdefault("children", []).append(len(blocks))
            blocks.append(b)
    note = ("corrected after human review of 10 pages (10-11/11/2026)" if ROOT == DATA / "silver"
            else "not reviewed by a human yet")
    out = {"doc_id": doc, "annotator": f"claude-opus-5-5 (silver standard, from page images and text layer); {note}",
           "note": "Headers, footers and page numbers excluded. bbox not annotated (evaluation uses pages only).",
           "blocks": blocks}
    (ROOT / "gold").mkdir(parents=True, exist_ok=True)
    (ROOT / "gold" / f"{doc}.json").write_text(json.dumps(out, ensure_ascii=False, indent=1))
    pages = sorted({p["page"] for b in blocks for p in b["prov"]})
    print(f"{doc}: {len(blocks)} blocks on pages {pages}")


if __name__ == "__main__":
    if "--root" in sys.argv:
        i = sys.argv.index("--root")
        ROOT = Path(sys.argv[i + 1])
        del sys.argv[i:i + 2]
    if sys.argv[1] == "lines":
        cmd_lines(sys.argv[2], int(sys.argv[3]))
    else:
        cmd_build(sys.argv[2])
