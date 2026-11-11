"""Check the term references (block.term_refs) against the PDF's typography, with no gold.

    PYTHONPATH=. .venv/bin/python tools/term_refs_check.py            # outputs in out/bench/docling

Many conditions print the defined terms in italics (Zurich: "Parole in corsivo e con l'iniziale maiuscola",
Italiana: "nel testo contrattuale sono in corsivo"). So, per page:
- precision = references whose words are in italics on that page;
- recall    = italic words (letters only, 4+ characters) covered by a reference on that page.
Both are approximations by page and by word, and only meaningful for carriers that use italics this way
(the italic share of the text is printed: near 0 means the carrier does not).
"""
import json
import re
import sys
from collections import Counter
from pathlib import Path

import pymupdf

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "silver"))
from silver_tools import D, PDF  # noqa: E402

WORD = re.compile(r"[^\W\d_]{4,}")


def main(folder="out/bench/docling"):
    print(f"{'doc':26} {'refs':>6} {'blocks':>7} {'terms':>6} {'italic':>7} {'precision':>10} {'recall':>7}")
    for doc in PDF:
        out = json.loads((ROOT / folder / f"{doc}.json").read_text(encoding="utf-8"))
        pdf = pymupdf.open(D + PDF[doc])
        italic, total = {}, 0
        for pno, page in enumerate(pdf, 1):
            c = Counter()
            for b in page.get_text("dict")["blocks"]:
                for ln in b.get("lines", []):
                    for s in ln["spans"]:
                        words = [w.casefold() for w in WORD.findall(s["text"])]
                        total += len(words)
                        if s["flags"] & 2:
                            c.update(words)
            italic[pno] = c
        cell = lambda b, r: b["rows"][r["row"]][r["col"]] if "row" in r else b["text"]
        refs = [(b["prov"][0]["page"], cell(b, r)[r["start"]:r["end"]]) for b in out["blocks"] for r in b.get("term_refs", [])]
        ok = sum(any(w.casefold() in italic[p] for w in WORD.findall(s)) for p, s in refs)
        got = Counter()
        for p, s in refs:
            got.update((p, w.casefold()) for w in WORD.findall(s))
        n_it = sum(sum(c.values()) for c in italic.values())
        covered = sum(min(n, got[(p, w)]) for p, c in italic.items() for w, n in c.items())
        nb = sum(bool(b.get("term_refs")) for b in out["blocks"])
        nt = len({r["term"] for b in out["blocks"] for r in b.get("term_refs", [])})
        f = lambda a, b: f"{a / b:.3f}" if b else "-"
        print(f"{doc:26} {len(refs):6} {nb:7} {nt:6} {f(n_it, total):>7} {f(ok, len(refs)):>10} {f(covered, n_it):>7}")


if __name__ == "__main__":
    main(*sys.argv[1:])
