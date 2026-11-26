"""Build a synthetic 3-page CGA with the typical layout problems, plus its gold file.

Problems included: running header/footer, two columns, line-break hyphenation,
a paragraph split across columns, a paragraph split across pages, a table
continued on the next page with a repeated header, a side text box.
"""
import json
from pathlib import Path

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.pdfgen import canvas
from reportlab.platypus import Table, TableStyle

OUT = Path(__file__).resolve().parents[2] / "data" / "samples"
W, H = A4
L, R, COLW = 50, 310, 235

HEADER = "Condizioni di Assicurazione - Ed. 01/2026 - Compagnia Alfa"


def frame(c, n):
    c.setFont("Helvetica", 8)
    c.drawString(L, H - 25, HEADER)
    c.drawCentredString(W / 2, 22, f"Pag. {n} di 3")


def lines(c, x, y, rows, font="Helvetica", size=10, lead=13):
    c.setFont(font, size)
    for r in rows:
        c.drawString(x, y, r)
        y -= lead
    return y - 8


def table(c, data, x, y_top):
    t = Table(data, colWidths=[220, 275])
    t.setStyle(TableStyle([("GRID", (0, 0), (-1, -1), 0.5, colors.black),
                           ("FONT", (0, 0), (-1, 0), "Helvetica-Bold", 9),
                           ("FONT", (0, 1), (-1, -1), "Helvetica", 9)]))
    _, h = t.wrapOn(c, W, H)
    t.drawOn(c, x, y_top - h)
    return y_top - h - 20


def build():
    OUT.mkdir(exist_ok=True)
    c = canvas.Canvas(str(OUT / "sample_cga.pdf"), pagesize=A4)

    # ---- page 1: two columns
    frame(c, 1)
    lines(c, L, H - 80, ["SEZIONE 2 - DANNI AI BENI"], "Helvetica-Bold", 13)
    y = lines(c, L, H - 120, ["Art. 4 - Franchigia"], "Helvetica-Bold", 11)
    y = lines(c, L, y, ["La Società corrisponde l'indenniz-", "zo previa deduzione della franchi-",
                        "gia indicata per ciascuna garanzia.", "La franchigia si applica per sinistro."])
    y = lines(c, L, y, ["Art. 5 - Esclusioni"], "Helvetica-Bold", 11)
    lines(c, L, y, ["Sono esclusi dall'assicurazione i", "danni causati da"])
    y = lines(c, R, H - 120, ["usura, corrosione o difetti di", "manutenzione."])
    y = lines(c, R, y, ["5.1 Esclusioni specifiche"], "Helvetica-Bold", 10)
    y = lines(c, R, y, ["Sono altresì esclusi i danni derivanti", "da terremoto, salvo quanto previsto",
                        "dalla garanzia Eventi catastrofali."])
    y = lines(c, R, y, ["Art. 6 - Limiti di indennizzo"], "Helvetica-Bold", 11)
    lines(c, R, y, ["Per ciascun sinistro la Società non", "pagherà somma superiore ai limiti", "indicati"])
    c.showPage()

    # ---- page 2: continuation + table start
    frame(c, 2)
    y = lines(c, L, H - 80, ["nella tabella seguente, per anno assicurativo."])
    head = ["Garanzia", "Limite / Franchigia"]
    table(c, [head, ["Incendio", "€ 500"], ["Alluvione", "10% min. € 5.000"],
              ["Terremoto", "50% della somma assicurata"]], L, y)
    c.showPage()

    # ---- page 3: table continues + article + side box
    frame(c, 3)
    y = table(c, [head, ["Furto", "2.500,00 euro"], ["Eventi atmosferici", "€ 1.000"]], L, H - 80)
    y = lines(c, L, y, ["Art. 7 - Durata e disdetta"], "Helvetica-Bold", 11)
    y = lines(c, L, y, ["Il contratto ha durata annuale dal 01/01/2026 e si rinnova tacitamente",
                        "salvo disdetta inviata almeno 30 giorni prima della scadenza."])
    c.rect(L, y - 45, 300, 45)
    lines(c, L + 8, y - 15, ["Nota: per le PMI con fatturato inferiore a 2 milioni",
                             "di euro si applica lo scoperto ridotto del 5%."], size=9, lead=12)
    c.save()

    # ---- gold
    P = lambda *ps: [{"page": p, "bbox": [0, 0, 0, 0]} for p in ps]
    H_ = lambda m, n: {"marker": m, "number": n}
    gold = {"doc_id": "sample_cga", "blocks": [
        {"type": "heading", "text": "SEZIONE 2 - DANNI AI BENI", "heading_hint": H_("section", "2"), "prov": P(1)},
        {"type": "heading", "text": "Art. 4 - Franchigia", "heading_hint": H_("article", "4"), "prov": P(1)},
        {"type": "text", "text": "La Società corrisponde l'indennizzo previa deduzione della franchigia indicata "
                                 "per ciascuna garanzia. La franchigia si applica per sinistro.", "prov": P(1)},
        {"type": "heading", "text": "Art. 5 - Esclusioni", "heading_hint": H_("article", "5"), "prov": P(1)},
        {"type": "text", "text": "Sono esclusi dall'assicurazione i danni causati da usura, corrosione o "
                                 "difetti di manutenzione.", "prov": P(1)},
        {"type": "heading", "text": "5.1 Esclusioni specifiche", "heading_hint": H_("clause", "5.1"), "prov": P(1)},
        {"type": "text", "text": "Sono altresì esclusi i danni derivanti da terremoto, salvo quanto previsto "
                                 "dalla garanzia Eventi catastrofali.", "prov": P(1)},
        {"type": "heading", "text": "Art. 6 - Limiti di indennizzo", "heading_hint": H_("article", "6"), "prov": P(1)},
        {"type": "text", "text": "Per ciascun sinistro la Società non pagherà somma superiore ai limiti indicati "
                                 "nella tabella seguente, per anno assicurativo.", "prov": P(1, 2)},
        {"type": "table", "text": "", "rows": [head, ["Incendio", "€ 500"], ["Alluvione", "10% min. € 5.000"],
                                               ["Terremoto", "50% della somma assicurata"],
                                               ["Furto", "2.500,00 euro"], ["Eventi atmosferici", "€ 1.000"]],
         "prov": P(2, 3)},
        {"type": "heading", "text": "Art. 7 - Durata e disdetta", "heading_hint": H_("article", "7"), "prov": P(3)},
        {"type": "text", "text": "Il contratto ha durata annuale dal 01/01/2026 e si rinnova tacitamente salvo "
                                 "disdetta inviata almeno 30 giorni prima della scadenza.", "prov": P(3)},
        {"type": "text", "text": "Nota: per le PMI con fatturato inferiore a 2 milioni di euro si applica lo "
                                 "scoperto ridotto del 5%.", "prov": P(3)},
    ]}
    (OUT / "gold").mkdir(exist_ok=True)
    (OUT / "gold" / "sample_cga.json").write_text(json.dumps(gold, ensure_ascii=False, indent=2), encoding="utf-8")
    print("written", OUT / "sample_cga.pdf")


if __name__ == "__main__":
    build()
