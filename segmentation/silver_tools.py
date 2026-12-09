"""Segmentation silver set: annotate pages from the PDF's text layer, then build the gold units.

    ../.venv/bin/python silver_tools.py pages                 # the documents and pages of silver/pages.yaml
    ../.venv/bin/python silver_tools.py lines <doc> <page>    # numbered text-layer lines (size, bold, y)
    ../.venv/bin/python silver_tools.py build <doc>           # silver/specs/<doc>/*.json -> silver/gold/<doc>.json

Annotation is done on the PDF's lines, never on a segmentation output. One spec file per page,
silver/specs/<doc>/p<N>.json, is a list of the units that START on that page:

    {"id": "a1", "type": "article", "number": "1", "head": "3-4", "text": "5", "parent": "s1"}

- type: part (section, sector, glossary, annex) | group (an unnumbered title grouping articles) | article |
  clause (a numbered or lettered unit inside an article) | definition (a glossary entry) | table
- number: as printed ("1", "2.4", "A.1"), null when there is none
- head: the heading's lines ("3-4", "3,5"), or "=literal text"; for a definition, the term; for a table, its title
- text: the first line of the unit's own text (where its body starts), null when it has none
- parent: the id of the enclosing unit (on any page, or in context.json), null at the top
Units enclosing the selected pages but starting on other pages go in silver/specs/<doc>/context.json, a list of
{"id", "type", "number", "title"}: they are parents only, not measured.
"""
import json
import re
import sys
from pathlib import Path

import pymupdf
import yaml

HERE = Path(__file__).resolve().parent
SILVER = HERE / "silver"
REPO = HERE.parent
TYPES = {"part", "group", "article", "clause", "definition", "table"}


def documents():
    return yaml.safe_load((SILVER / "pages.yaml").read_text(encoding="utf-8"))["documents"]


def page_lines(doc, page):
    """[(text, 'size[B]', y)] in reading order (PyMuPDF's), empty lines dropped."""
    pg = pymupdf.open(REPO / documents()[doc]["pdf"])[page - 1]
    out = []
    # without TEXT_PRESERVE_IMAGES: with it, some PDFs (Allianz) lose most text lines in "dict" output
    for b in pg.get_text("dict", flags=pymupdf.TEXTFLAGS_TEXT)["blocks"]:
        for l in b.get("lines", []):
            t = "".join(s["text"] for s in l["spans"]).strip()
            if t:
                s = l["spans"][0]
                out.append((t, f"{s['size']:.1f}{'B' if s['flags'] & 16 else ''}", round(l["bbox"][1])))
    return out


def pick(spec, lines):
    """Text of a line spec: "3-5,9" or "=literal"."""
    if spec is None:
        return None
    if spec.startswith("="):
        return spec[1:]
    parts = []
    for tok in spec.split(","):
        a, _, b = tok.strip().partition("-")
        parts += [lines[i - 1][0] for i in range(int(a), int(b or a) + 1)]
    return " ".join(" ".join(p.split()) for p in parts)


def build(doc):
    folder = SILVER / "specs" / doc
    context = json.loads((folder / "context.json").read_text(encoding="utf-8")) if (folder / "context.json").exists() else []
    units, ids = [], {c["id"] for c in context}
    for f in sorted(folder.glob("p*.json"), key=lambda p: int(p.stem[1:])):
        page, lines = int(f.stem[1:]), page_lines(doc, int(f.stem[1:]))
        for u in json.loads(f.read_text(encoding="utf-8")):
            if u["type"] not in TYPES:
                raise ValueError(f"{f.name}: unknown type {u['type']!r}")
            if u["id"] in ids:
                raise ValueError(f"{f.name}: duplicate id {u['id']!r}")
            ids.add(u["id"])
            text = pick(u.get("text"), lines)
            units.append(dict(id=u["id"], type=u["type"], number=u.get("number"), title=pick(u["head"], lines),
                              page=page, start=text[:80] if text else None, parent=u.get("parent")))
    for u in units:
        if u["parent"] and u["parent"] not in ids:
            raise ValueError(f"unit {u['id']}: parent {u['parent']!r} not defined")
    gold = dict(doc=doc, split=documents()[doc]["split"],
                pages=sorted(p for ps in documents()[doc]["pages"].values() for p in ps), context=context, units=units)
    out = SILVER / "gold" / f"{doc}.json"
    out.parent.mkdir(exist_ok=True)
    out.write_text(json.dumps(gold, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"{out}: {len(units)} units on {len(gold['pages'])} pages")


def main():
    cmd, *args = sys.argv[1:] or ["pages"]
    if cmd == "pages":
        for doc, d in documents().items():
            print(f"{doc:32} {d['split']:5} {sorted(p for ps in d.get('pages', {}).values() for p in ps)}")
    elif cmd == "lines":
        for i, (t, f, y) in enumerate(page_lines(args[0], int(args[1])), 1):
            print(f"{i:3d} [{f:>6} y{y}] {t}")
    elif cmd == "build":
        build(args[0])
    else:
        raise SystemExit(__doc__)


if __name__ == "__main__":
    main()
