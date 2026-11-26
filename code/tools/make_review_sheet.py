"""Build the human review sheet for the silver standard: 2 pages per PDF, one row per gold block.

    .venv/bin/python code/tools/make_review_sheet.py                              # the 10 pages below
    .venv/bin/python code/tools/make_review_sheet.py zurich_salute:45 italiana_risparmio:5 -o scheda_2.xlsx

Writes output/revisione/<name> (default scheda_revisione.xlsx) and the page images in output/revisione/pagine/.
"""
import sys
import json
from pathlib import Path

import pymupdf
from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.worksheet.datavalidation import DataValidation

from silver_tools import D, OUTPUT, PDF, ROOT

OUT = OUTPUT / "revisione"
PAGES = {"allianz_periodical4life": [15, 51], "generali_immagina_adesso": [30, 44],
         "italiana_risparmio": [5, 66], "zurich_impresa": [72, 155], "zurich_salute": [4, 45]}
TYPES = ["heading", "text", "list_item", "definition", "table", "caption", "footnote"]
BOUNDS = ["Sì", "Da unire al precedente", "Da dividere", "Non è contenuto"]

FONT, BOLD = Font(name="Arial", size=10), Font(name="Arial", size=10, bold=True)
HEAD = Font(name="Arial", size=10, bold=True, color="FFFFFF")
HEAD_FILL = PatternFill("solid", fgColor="1F4E78")
INPUT = PatternFill("solid", fgColor="FFFF00")
WRAP = Alignment(wrap_text=True, vertical="top")
THIN = Border(*(Side(style="thin", color="BFBFBF"),) * 4)


def header(ws, cols, widths):
    for i, (c, w) in enumerate(zip(cols, widths), 1):
        cell = ws.cell(row=1, column=i, value=c)
        cell.font, cell.fill, cell.alignment = HEAD, HEAD_FILL, WRAP
        ws.column_dimensions[cell.column_letter].width = w
    ws.freeze_panes = "A2"


def block_text(b):
    if b["type"] == "table":
        return "\n".join(" | ".join(r) for r in b["rows"])
    return b["text"]


def main():
    args = sys.argv[1:]
    name = args[args.index("-o") + 1] if "-o" in args else "scheda_revisione.xlsx"
    picked = [a for i, a in enumerate(args) if ":" in a and (i == 0 or args[i - 1] != "-o")]
    pages = PAGES
    if picked:
        pages = {}
        for a in picked:
            d, pg = a.split(":")
            pages.setdefault(d, []).append(int(pg))
    (OUT / "pagine").mkdir(parents=True, exist_ok=True)
    wb = Workbook()

    # instructions
    ws = wb.active
    ws.title = "Istruzioni"
    lines = [
        ("Scheda di revisione del silver standard", BOLD),
        ("Ogni riga del foglio Revisione è un blocco del gold annotato da Claude. Apri l'immagine della pagina "
         "(colonna Immagine, o il PDF originale) e controlla il blocco.", FONT),
        ("Compila solo le celle gialle del foglio Revisione (non questo foglio): il foglio Riepilogo si aggiorna da solo.", BOLD),
        ("Tipo giusto?  Sì / No. Se No, scegli il tipo corretto nella colonna accanto.", FONT),
        ("Confini giusti?  Sì; 'Da unire al precedente' se il blocco è la continuazione del blocco sopra; "
         "'Da dividere' se contiene due paragrafi, voci o titoli; 'Non è contenuto' se è intestazione, piè di pagina "
         "o altro da escludere.", FONT),
        ("Testo giusto?  Sì / No: il testo deve essere quello del PDF, senza parole mancanti o in più. "
         "Spazi e a capo non contano.", FONT),
        ("Blocchi mancanti: se nella pagina c'è contenuto che il gold non ha, aggiungi una riga nel foglio "
         "'Blocchi mancanti'.", FONT),
        ("Tipi: heading = titolo; text = paragrafo; list_item = voce di elenco; definition = voce di glossario "
         "(termine + definizione); table = tabella; footnote = nota.", FONT),
        ("Le regole seguite nell'annotazione sono in silver/CONVENZIONI.md (tag wp2): un errore è un blocco che le viola, "
         "non una scelta diversa ma ugualmente ragionevole (in quel caso scrivilo in Note).", FONT),
        ("", FONT),
        ("Esempio di riga compilata (non fa parte della revisione):", BOLD),
        ("Doc: zurich_salute | Pagina: 45 | N.: 3 | Tipo: text | Testo giusto?: Sì | Tipo giusto?: No → heading | "
         "Confini giusti?: Sì | Note: è il titolo della clausola 4.4", FONT),
    ]
    for r, (text, font) in enumerate(lines, 1):
        c = ws.cell(row=r, column=1, value=text)
        c.font, c.alignment = font, WRAP
    ws.column_dimensions["A"].width = 120

    # one row per block
    rv = wb.create_sheet("Revisione")
    cols = ["Doc", "Pagina", "N.", "Immagine", "Tipo (gold)", "Termine", "Testo (gold)",
            "Tipo giusto?", "Tipo corretto", "Confini giusti?", "Testo giusto?", "Note", "Blocco corretto"]
    header(rv, cols, [24, 8, 5, 12, 12, 18, 80, 10, 13, 20, 10, 30, 10])
    yes_no = DataValidation(type="list", formula1='"Sì,No"', allow_blank=True)
    types = DataValidation(type="list", formula1='"' + ",".join(TYPES) + '"', allow_blank=True)
    bounds = DataValidation(type="list", formula1='"' + ",".join(BOUNDS) + '"', allow_blank=True)
    for dv in (yes_no, types, bounds):
        rv.add_data_validation(dv)

    row = 2
    for doc, doc_pages in pages.items():
        gold = json.loads((ROOT / "gold" / f"{doc}.json").read_text(encoding="utf-8"))
        pdf = pymupdf.open(D + PDF[doc])
        for page in doc_pages:
            png = OUT / "pagine" / f"{doc}_p{page}.png"
            pdf[page - 1].get_pixmap(dpi=130).save(png)
            blocks = [b for b in gold["blocks"] if b["prov"][0]["page"] == page]
            for n, b in enumerate(blocks, 1):
                values = [doc, page, n, "apri", b["type"], b.get("term") or b.get("key", ""), block_text(b)]
                for col, v in enumerate(values, 1):
                    c = rv.cell(row=row, column=col, value=v)
                    c.font, c.alignment, c.border = FONT, WRAP, THIN
                rv.cell(row=row, column=4).hyperlink = f"pagine/{png.name}"
                rv.cell(row=row, column=4).font = Font(name="Arial", size=10, color="0563C1", underline="single")
                for col in range(8, 13):
                    c = rv.cell(row=row, column=col)
                    c.fill, c.font, c.alignment, c.border = INPUT, FONT, WRAP, THIN
                yes_no.add(f"H{row}")
                types.add(f"I{row}")
                bounds.add(f"J{row}")
                yes_no.add(f"K{row}")
                # 1 when type, boundaries and text are all right; empty until the three checks are filled
                c = rv.cell(row=row, column=13,
                            value=f'=IF(COUNTA(H{row},J{row},K{row})<3,"",'
                                  f'IF(AND(H{row}="Sì",J{row}="Sì",K{row}="Sì"),1,0))')
                c.font, c.border = FONT, THIN
                row += 1
    last = row - 1

    # blocks the gold misses
    ms = wb.create_sheet("Blocchi mancanti")
    header(ms, ["Doc", "Pagina", "Dopo il blocco N.", "Tipo", "Testo (dal PDF)", "Note"], [24, 8, 14, 12, 80, 30])
    ms_types = DataValidation(type="list", formula1='"' + ",".join(TYPES) + '"', allow_blank=True)
    ms.add_data_validation(ms_types)
    for r in range(2, 102):
        for col in range(1, 7):
            c = ms.cell(row=r, column=col)
            c.fill, c.font, c.alignment, c.border = INPUT, FONT, WRAP, THIN
        ms_types.add(f"D{r}")

    # summary per PDF and overall
    sm = wb.create_sheet("Riepilogo")
    header(sm, ["Doc", "Blocchi", "Revisionati", "Tipo giusto", "Confini giusti", "Testo giusto",
                "Blocco corretto", "Blocchi mancanti"], [26, 10, 12, 12, 14, 12, 15, 16])
    R = f"Revisione!$A$2:$A${last}"
    rng = lambda col: f"Revisione!${col}$2:${col}${last}"
    share = lambda col, r: (f'=IF(C{r}=0,"",COUNTIFS({R},$A{r},{rng(col)},"Sì")/C{r})')
    docs = list(pages)
    for i, doc in enumerate(docs, 2):
        sm.cell(row=i, column=1, value=doc)
        sm.cell(row=i, column=2, value=f"=COUNTIF({R},A{i})")
        sm.cell(row=i, column=3, value=f'=COUNTIFS({R},A{i},{rng("M")},1)+COUNTIFS({R},A{i},{rng("M")},0)')
        sm.cell(row=i, column=4, value=share("H", i))
        sm.cell(row=i, column=5, value=share("J", i))
        sm.cell(row=i, column=6, value=share("K", i))
        sm.cell(row=i, column=7, value=f'=IF(C{i}=0,"",SUMIFS({rng("M")},{R},A{i})/C{i})')
        sm.cell(row=i, column=8, value=f"=COUNTIF('Blocchi mancanti'!$A$2:$A$101,A{i})")
    t = len(docs) + 2
    sm.cell(row=t, column=1, value="Totale")
    for col, letter in ((2, "B"), (3, "C"), (8, "H")):
        sm.cell(row=t, column=col, value=f"=SUM({letter}2:{letter}{t - 1})")
    for col, src in ((4, "H"), (5, "J"), (6, "K")):
        sm.cell(row=t, column=col, value=f'=IF(C{t}=0,"",COUNTIF({rng(src)},"Sì")/C{t})')
    sm.cell(row=t, column=7, value=f'=IF(C{t}=0,"",SUM({rng("M")})/C{t})')
    for r in range(2, t + 1):
        for col in range(1, 9):
            c = sm.cell(row=r, column=col)
            c.font, c.border = (BOLD if r == t else FONT), THIN
            if col in (4, 5, 6, 7):
                c.number_format = "0.0%"
    sm.cell(row=t + 2, column=1,
            value="Revisionati = righe con le tre verifiche compilate. Blocco corretto = tipo, confini e testo giusti. "
                  "La quota sul totale è l'affidabilità del silver standard.").font = FONT

    wb.move_sheet("Riepilogo", offset=-2)
    path = OUT / name
    wb.save(path)
    print(f"{path}: {last - 1} blocks on {sum(len(p) for p in pages.values())} pages")


if __name__ == "__main__":
    main()
