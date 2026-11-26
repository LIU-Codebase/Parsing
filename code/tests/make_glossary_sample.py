"""Build a synthetic 3-page glossary ("DEFINIZIONI") plus its gold file.

Cases included: "Term: definition" entries (plain, bold term, en dash, line-break
hyphenation), a two-column glossary (terms left, definitions right) that crosses a
page break (page 1: separate blocks per column; page 2: rows PyMuPDF reads as one block), a definition that continues in a second block, and an "Art. 1" heading
that ends the glossary (followed by a text that would look like an entry if it did not).
"""
import json
from pathlib import Path

from reportlab.lib.pagesizes import A4
from reportlab.lib.utils import simpleSplit
from reportlab.pdfbase.pdfmetrics import stringWidth
from reportlab.pdfgen import canvas

OUT = Path(__file__).resolve().parents[2] / "data" / "samples"
W, H = A4
L, DEF_X = 50, 300
HEADER = "Condizioni di Assicurazione - Ed. 01/2026 - Compagnia Alfa"


def frame(c, n):
    c.setFont("Helvetica", 8)
    c.drawString(L, H - 25, HEADER)
    c.drawCentredString(W / 2, 22, f"Pag. {n} di 3")


def text(c, y, rows, x=L, font="Helvetica", size=10, lead=13):
    """Draw lines top-down from baseline y; returns the baseline for the next block."""
    c.setFont(font, size)
    for r in rows:
        c.drawString(x, y, r)
        y -= lead
    return y


def entry(c, y, term, rows, bold_term=False):
    """"Term: definition" in one block. With bold_term the term is bold and the rest plain."""
    if bold_term:
        c.setFont("Helvetica-Bold", 10)
        c.drawString(L, y, term)
        c.setFont("Helvetica", 10)
        c.drawString(L + stringWidth(term, "Helvetica-Bold", 10), y, rows[0])
        return text(c, y - 13, rows[1:]) - 8
    return text(c, y, rows) - 8


def wrap(definition):
    return simpleSplit(definition, "Helvetica", 10, W - 50 - DEF_X)


def columns(c, y, rows):
    """Two-column glossary drawn column by column, terms then definitions: the parser
    returns separate blocks, which the rules pair by vertical overlap."""
    placed = []
    for term, definition in rows:
        placed.append((y, term, wrap(definition)))
        y -= 12 * len(placed[-1][2]) + 10
    for ry, term, _ in placed:
        text(c, ry, [term], font="Helvetica-Bold")
    for ry, _, lines in placed:
        text(c, ry, lines, x=DEF_X, lead=12)
    return y


def row(c, y, term, definition):
    """Two-column glossary row drawn left to right on the same baseline: PyMuPDF reads
    it as ONE block "Term\ndefinition" whose first line is bold (the bold_prefix rule)."""
    text(c, y, [term], font="Helvetica-Bold")
    return text(c, y, wrap(definition), x=DEF_X, lead=12) - 10


ROWS_P1 = [
    ("Indennizzo", "la somma dovuta dalla Società all'Assicurato in caso di sinistro."),
    ("Massimale", "la somma massima per la quale la Società presta l'assicurazione per ciascun sinistro."),
    ("Polizza", "il documento che prova l'assicurazione."),
]   # at most 3 rows: PyMuPDF's table finder takes 4 aligned rows for a table
LAST_TERM = ("Scoperto", "la parte del danno indennizzabile espressa in percentuale, "
                         "che resta a carico dell'Assicurato.")
ROWS_P2 = [
    ("Sinistro", "il verificarsi del fatto per il quale è prestata l'assicurazione."),
    ("Società", "l'impresa assicuratrice."),
    ("Valore a nuovo", "il costo di rimpiazzo del bene con uno nuovo uguale o equivalente."),
]


def build():
    OUT.mkdir(exist_ok=True)
    c = canvas.Canvas(str(OUT / "sample_glossary.pdf"), pagesize=A4)

    # ---- page 1: heading, entries with a separator, two-column glossary
    frame(c, 1)
    y = text(c, H - 90, ["DEFINIZIONI"], font="Helvetica-Bold", size=13, lead=13) - 14
    y = text(c, y, ["Ai fini del presente contratto si intende per:"]) - 8
    y = entry(c, y, "", ["Assicurato: il soggetto il cui interesse è protetto dall'assicurazione."])
    y = entry(c, y, "Contraente", [": la persona che stipula l'assicurazione per proprio conto o altrui."],
              bold_term=True)
    y = entry(c, y, "", ["Franchigia – la parte del danno indennizzabile che rimane a carico dell'Assicurato."])
    y = entry(c, y, "", ["Fabbricato: l'intera costruzione edile, compresi fissi, infissi e im-", "pianti."])
    y -= 6
    y = columns(c, y, ROWS_P1)
    last_y = 745                                   # the last term sits at the very bottom of the page
    text(c, H - last_y, [LAST_TERM[0]], font="Helvetica-Bold")
    c.showPage()

    # ---- page 2: the definition of the last term, more rows, a definition in two blocks
    frame(c, 2)
    y = text(c, H - 100, wrap(LAST_TERM[1]), x=DEF_X, lead=12) - 10
    for term, definition in ROWS_P2:
        y = row(c, y, term, definition)
    y -= 6
    y = text(c, y, ["Sinistro in serie: più sinistri originati dalla stessa causa"]) - 22
    text(c, y, ["e verificatisi nello stesso periodo di assicurazione."])
    c.showPage()

    # ---- page 3: Art. 1 ends the glossary; the colon sentence below must stay plain text
    frame(c, 3)
    y = text(c, H - 90, ["Art. 1 - Oggetto dell'assicurazione"], font="Helvetica-Bold", size=11) - 8
    y = text(c, y, ["La Società presta l'assicurazione nei limiti indicati in polizza."]) - 8
    text(c, y, ["Le parti convengono quanto segue: il contratto è regolato dalla legge italiana."])
    c.save()

    # ---- gold
    P = lambda *ps: [{"page": p, "bbox": [0, 0, 0, 0]} for p in ps]
    D = lambda term, txt, *pages: {"type": "definition", "term": term, "text": txt, "prov": P(*pages)}
    gold_rows = lambda rows, page: [D(t, d, page) for t, d in rows]
    blocks = [
        {"type": "heading", "text": "DEFINIZIONI", "heading_hint": {"marker": "other", "number": None}, "prov": P(1)},
        {"type": "text", "text": "Ai fini del presente contratto si intende per:", "prov": P(1)},
        D("Assicurato", "il soggetto il cui interesse è protetto dall'assicurazione.", 1),
        D("Contraente", "la persona che stipula l'assicurazione per proprio conto o altrui.", 1),
        D("Franchigia", "la parte del danno indennizzabile che rimane a carico dell'Assicurato.", 1),
        D("Fabbricato", "l'intera costruzione edile, compresi fissi, infissi e impianti.", 1),
        *gold_rows(ROWS_P1, 1),
        D(LAST_TERM[0], LAST_TERM[1], 1, 2),
        *gold_rows(ROWS_P2, 2),
        D("Sinistro in serie", "più sinistri originati dalla stessa causa e verificatisi nello stesso "
                               "periodo di assicurazione.", 2),
        {"type": "heading", "text": "Art. 1 - Oggetto dell'assicurazione",
         "heading_hint": {"marker": "article", "number": "1"}, "prov": P(3)},
        {"type": "text", "text": "La Società presta l'assicurazione nei limiti indicati in polizza.", "prov": P(3)},
        {"type": "text", "text": "Le parti convengono quanto segue: il contratto è regolato dalla legge italiana.",
         "prov": P(3)},
    ]
    (OUT / "gold").mkdir(exist_ok=True)
    (OUT / "gold" / "sample_glossary.json").write_text(
        json.dumps({"doc_id": "sample_glossary", "blocks": blocks}, ensure_ascii=False, indent=2), encoding="utf-8")
    print("written", OUT / "sample_glossary.pdf")


if __name__ == "__main__":
    build()
