"""How often are the quality checks right? A sheet of alarms to judge by hand, and the false-alarm share.

    .venv/bin/python code/tools/alarm_sheet.py build output/runs/00_baseline -o data/alarms/allarmi_00_baseline.xlsx
    .venv/bin/python code/tools/alarm_sheet.py score data/alarms/allarmi_00_baseline.xlsx
    .venv/bin/python code/tools/alarm_sheet.py score data/alarms/allarmi_00_baseline.xlsx --proposals   # provisional
    .venv/bin/python code/tools/alarm_sheet.py recheck data/alarms/allarmi_00_baseline.xlsx output/runs/01_checks

build: every item the checks flag on a run (both sets: known and unseen) is collected and sorted into a category;
a sample per check and category goes in the sheet, with the output text, the closest text of the PDF page and a
proposed judgement. An alarm is "vero" when the output is really wrong there, "falso" when the output is right
and the check is wrong.
score: false-alarm share per check, on the judged rows and weighted by the size of each category; --proposals
uses the proposal where the "Giudizio" column is still empty (a provisional figure until the human review).
recheck: after a change to the checks, which judged alarms are still raised on a new run. The true ones must all
stay (a check that stops seeing real errors is worse); the false ones should be gone.
"""
import argparse
import json
import random
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

from openpyxl import Workbook, load_workbook
from openpyxl.cell.cell import ILLEGAL_CHARACTERS_RE
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.worksheet.datavalidation import DataValidation
from rapidfuzz import fuzz, process

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from benchmark import documents  # noqa: E402
from navisio_parsing.checks import _tokens  # noqa: E402
from navisio_parsing.config import load_config  # noqa: E402
from navisio_parsing.parsers import page_images, page_texts  # noqa: E402
from navisio_parsing.quality import _norm, _ocr_only, _text, _vnorm, quality  # noqa: E402

CHECKS = {"verbatim_rate": "Verbatim", "clause_sequence_ok": "Numerazione",
          "definitions_suspect_share": "Definizioni sospette", "text_kept": "Testo conservato",
          "margin_residue_share": "Margini residui"}
# minimum sample per check and category (the rest of a category is counted, not shown)
QUOTA = {"verbatim_rate": 6, "clause_sequence_ok": 8, "definitions_suspect_share": 8, "text_kept": 10,
         "margin_residue_share": 3}
COLS = [("N", 5), ("Controllo", 14), ("Categoria", 16), ("PDF", 28), ("Pagina", 7), ("Nell'output", 60),
        ("Nel PDF", 60), ("Proposta", 9), ("Motivo della proposta", 34), ("Giudizio", 10), ("Note", 30)]
HEAD = Font(name="Arial", size=10, bold=True, color="FFFFFF")
HEAD_FILL = PatternFill("solid", fgColor="1F4E78")
INPUT = PatternFill("solid", fgColor="FFFF99")
WRAP = Alignment(wrap_text=True, vertical="top")


def closest(text: str, page_raw: str) -> str:
    """The line of the PDF page closest to `text`, with the line after it."""
    lines = [l.strip() for l in page_raw.splitlines() if l.strip()]
    if not lines or not text.strip():
        return "(pagina senza testo nel PDF)" if not lines else ""
    _, _, i = process.extractOne(text[:150], lines, scorer=fuzz.partial_ratio)
    return "\n".join(lines[i:i + 2])


def verbatim_items(byid, not_found, raw_pages):
    """The parts the verbatim check flagged (its not_found list, with the failing part of each block),
    with a category."""
    raw = {p: _vnorm(t) for p, t in raw_pages.items()}
    for x in not_found:
        b, part = byid[x["id"]], x["part"]
        t, pages = _vnorm(part), x["pages"]
        pool = "".join(raw.get(q, "") for q in dict.fromkeys(pages))
        words = part.split()
        if len(raw_pages.get(pages[0], "").strip()) < 50:
            cat, prop, why = "pagina_scansionata", "falso", "pagina senza strato di testo: il verbatim non si può verificare"
        elif any(ord(c) > 0x2000 and c not in "–—’‘“”€•…′″" for c in part):
            cat, prop, why = "simboli_ocr", "vero", "caratteri inventati dall'OCR su un'immagine"
        elif b["type"] == "toc_entry" or re.search(r"\.{4,}", part):
            dup = any(words[i] == words[i + 1] for i in range(len(words) - 1)) or \
                (len(words) > 3 and part[:len(part) // 2].strip() == part[len(part) // 2:].strip())
            cat = "indice"
            prop, why = ("vero", "testo ripetuto due volte nella voce") if dup else ("", "")
        else:
            pcs = [t[i:i + 20] for i in range(0, len(t), 20)]
            found = sum(c in pool for c in pcs) / len(pcs)
            cat = "quasi_tutto" if found >= 0.8 else "in_parte" if found >= 0.3 else "assente"
            prop, why = "", ""
        yield cat, {"page": pages[0], "out": part[:400], "pdf": closest(part, raw_pages.get(pages[0], "")),
                    "prop": prop, "why": why}


def collect(run: Path) -> list[tuple]:
    """(check, category, doc, item) for every flagged item of the run."""
    out = []
    for set_name in ("known", "unseen"):
        if not (run / set_name).exists():
            continue
        for doc, pdf, carrier, _ in documents(set_name):
            f = run / set_name / "bench" / "docling" / f"{doc}.json"
            if not f.exists():
                continue
            d = json.loads(f.read_text(encoding="utf-8"))
            raw_pages = page_texts(pdf)
            byid = {b["id"]: b for b in d["blocks"]}
            qc = {**load_config(carrier).get("quality", {}), "details_limit": 10 ** 6}
            q = quality(d, raw_pages, qc, page_images(pdf))
            det = q["details"]
            name = pdf.name
            if "verbatim_rate" in q["warnings"]:
                out += [("verbatim_rate", cat, name, it)
                        for cat, it in verbatim_items(byid, det["verbatim_rate"]["not_found"], raw_pages)]
            if "clause_sequence_ok" in q["warnings"]:
                for x in det["clause_sequence_ok"]["out_of_sequence"]:
                    text = byid[x["id"]]["text"]
                    amount = re.match(r"\d{1,3}(\.\d{3})+\b|\d+\.\d+\s*(€|euro|%)", text)
                    cat = "importo" if amount else "salto"
                    prev = byid[x["after_id"]]
                    out.append(("clause_sequence_ok", cat, name, {
                        "page": x["page"],
                        "out": f"Titolo di clausola precedente (p. {prev['prov'][0]['page']}, numero {x['after']}): "
                               f"«{prev['text'][:120]}»\nQuesto titolo (numero {x['found']}): «{text[:200]}»",
                        "pdf": closest(text, raw_pages.get(x["page"], "")),
                        "prop": "vero" if amount else "",
                        "why": "un importo letto come numero di clausola" if amount else ""}))
            if "definitions_suspect_share" in q["warnings"]:
                defs = [b for b in d["blocks"] if b["type"] == "definition"]
                glossaries = defaultdict(set)
                for b in defs:
                    glossaries[_norm(b.get("term") or "")].add(b.get("glossary"))
                for x in det["definitions_suspect_share"]["suspect"]:
                    b = byid[x["id"]]
                    term = b.get("term") or ""
                    if x["why"] != "repeated term":
                        cat, prop, why = "senza_parole", "", ""
                    elif re.search(r"\d", term) or len(term.split()) > 6:
                        cat, prop, why = "non_termine", "vero", "il termine è una frase o contiene cifre"
                    elif len(glossaries[_norm(term)]) > 1:
                        cat, prop, why = "più_glossari", "falso", "lo stesso termine in glossari diversi"
                    else:
                        cat, prop, why = "ripetuto", "", ""
                    out.append(("definitions_suspect_share", cat, name, {
                        "page": x["page"], "out": f"[{term}] {b.get('text', '')[:300]}  (glossario: {b.get('glossary')})",
                        "pdf": closest(term + " " + (b.get("text") or ""), raw_pages.get(x["page"], "")),
                        "prop": prop, "why": why}))
            if "text_kept" in q["warnings"]:
                out_tok = defaultdict(Counter)
                for b in d["blocks"]:
                    txt = (b.get("term") or "") + " " + (b.get("text") or "") + " " + \
                        " ".join(" ".join(r) for r in (b.get("rows") or []))
                    for p in {pr["page"] for pr in b["prov"]}:
                        out_tok[p] += _tokens(txt)
                per_page = d["report"]["page_check"]["per_page"]
                for p in det["text_kept"]["pages_below_threshold"]:
                    miss = [t for t, c in _tokens(raw_pages.get(p, "")).items() if c > out_tok[p][t]]
                    share = per_page.get(str(p), per_page.get(p))
                    cat = "pagina_vuota" if share is not None and share < 0.1 else "pagina_parziale"
                    out.append(("text_kept", cat, name, {
                        "page": p, "out": f"testo conservato {share}; parole mancanti: {' '.join(miss[:40])}",
                        "pdf": raw_pages.get(p, "")[:400], "prop": "", "why": ""}))
            if "margin_residue_share" in q["warnings"]:
                for x in det["margin_residue_share"]["repeated_patterns"]:
                    out.append(("margin_residue_share", "ripetuto", name, {
                        "page": x["example_page"], "out": f"{x['pattern']}  ({x['count']} volte)", "pdf": "",
                        "prop": "vero", "why": "riga dei margini che si ripete ignorando le cifre"}))
    return out


def build(run: Path, out: Path, seed: int):
    items = collect(run)
    pop = Counter((c, k) for c, k, *_ in items)
    rng = random.Random(seed)
    groups = defaultdict(list)
    for it in items:
        groups[(it[0], it[1])].append(it)
    sample = []
    for key in sorted(groups):
        g = groups[key]
        n = max(QUOTA[key[0]], min(12, round(len(g) ** 0.5)))     # large categories get a few more rows
        sample += rng.sample(g, min(n, len(g)))
    wb = Workbook()
    ws = wb.active
    ws.title = "Istruzioni"
    for line in [
        "Ogni riga è un allarme dei controlli di qualità senza gold (run " + run.name + ").",
        "Giudizio: 'vero' se l'output è davvero sbagliato in quel punto; 'falso' se l'output è giusto e sbaglia il"
        " controllo; 'non so' se non si capisce nemmeno guardando il PDF.",
        "Le colonne 'Proposta' e 'Motivo' sono una proposta automatica per regole semplici: vanno controllate,"
        " non copiate. Per un giudizio indipendente si possono nascondere.",
        "Per decidere, aprire il PDF (colonna PDF, in data/inputs o data/inputs/unseen) alla pagina indicata.",
        "Il campione è stratificato: per ogni controllo e categoria al massimo qualche riga; il foglio"
        " 'Popolazione' dice quanti allarmi ci sono in tutto per categoria (serve al calcolo pesato).",
    ]:
        ws.append([line])
    ws.column_dimensions["A"].width = 130
    ws = wb.create_sheet("Allarmi")
    for i, (c, w) in enumerate(COLS, 1):
        cell = ws.cell(row=1, column=i, value=c)
        cell.font, cell.fill, cell.alignment = HEAD, HEAD_FILL, WRAP
        ws.column_dimensions[cell.column_letter].width = w
    ws.freeze_panes = "A2"
    dv = DataValidation(type="list", formula1='"vero,falso,non so"', allow_blank=True)
    ws.add_data_validation(dv)
    for n, (check, cat, name, it) in enumerate(sample, 1):
        row = [n, CHECKS[check], cat, name, it["page"], it["out"], it["pdf"], it["prop"], it["why"], "", ""]
        ws.append([ILLEGAL_CHARACTERS_RE.sub("·", v) if isinstance(v, str) else v for v in row])   # control chars
        r = ws.max_row
        for c in ws[r]:
            c.alignment = WRAP
        ws.cell(row=r, column=10).fill = INPUT
        ws.cell(row=r, column=11).fill = INPUT
        dv.add(ws.cell(row=r, column=10))
    ws = wb.create_sheet("Popolazione")
    ws.append(["Controllo", "Categoria", "Allarmi in tutto", "Nel campione"])
    shown = Counter((s[0], s[1]) for s in sample)
    for (check, cat), n in sorted(pop.items()):
        ws.append([CHECKS[check], cat, n, shown[(check, cat)]])
    out.parent.mkdir(parents=True, exist_ok=True)
    wb.save(out)
    print(f"{len(items)} alarms, {len(sample)} in the sheet: {out}")
    for (check, cat), n in sorted(pop.items()):
        print(f"  {CHECKS[check]:22} {cat:20} {n:5}  sample {shown[(check, cat)]}")


def _key(check: str, name: str, page, out: str) -> tuple:
    """Identity of an alarm across runs (same output blocks): its text, or its page for the page check."""
    out = ILLEGAL_CHARACTERS_RE.sub("·", out or "")
    if check == "text_kept":
        return check, name, page
    if check == "margin_residue_share":
        return check, name, out.split("  (")[0]
    return check, name, page, out


def recheck(sheet: Path, run: Path, proposals: bool = False):
    now = {_key(c, name, it["page"], it["out"]) for c, _, name, it in collect(run)}
    by_label = {v: k for k, v in CHECKS.items()}
    stats = defaultdict(Counter)
    gone_true = []
    for r in load_workbook(sheet)["Allarmi"].iter_rows(min_row=2, values_only=True):
        g = (r[9] or (r[7] if proposals else "") or "").strip().lower()
        if g not in ("vero", "falso"):
            continue
        still = _key(by_label[r[1]], r[3], r[4], r[5]) in now
        stats[r[1]][(g, still)] += 1
        if g == "vero" and not still:
            gone_true.append(f"#{r[0]} {r[1]} · {r[3]} p. {r[4]}: {(r[5] or '')[:80]}")
    L = ["| Controllo | Veri ancora segnalati | Falsi ancora segnalati |", "|---|---|---|"]
    for label in CHECKS.values():
        c = stats[label]
        v, f = c[("vero", True)] + c[("vero", False)], c[("falso", True)] + c[("falso", False)]
        L.append(f"| {label} | {c[('vero', True)]} su {v} | {c[('falso', True)]} su {f} |")
    L += ["", "Allarmi veri non più segnalati:" if gone_true else "Tutti gli allarmi veri sono ancora segnalati."]
    L += [f"- {x}" for x in gone_true]
    print("\n".join(L))


def score(sheet: Path, proposals: bool = False):
    wb = load_workbook(sheet)
    pop = {(r[0], r[1]): r[2] for r in wb["Popolazione"].iter_rows(min_row=2, values_only=True)}
    judged = defaultdict(Counter)
    for r in wb["Allarmi"].iter_rows(min_row=2, values_only=True):
        g = (r[9] or (r[7] if proposals else "") or "").strip().lower()
        if g in ("vero", "falso", "non so"):
            judged[(r[1], r[2])][g] += 1
    L = ["| Controllo | Allarmi | Giudicati | Falsi | Falsi allarmi (campione) | Falsi allarmi (stima pesata) |",
         "|---|---|---|---|---|---|"]
    for check in CHECKS.values():
        cats = [k for k in pop if k[0] == check]
        if not cats:
            continue
        total = sum(pop[k] for k in cats)
        v = sum(judged[k]["vero"] for k in cats)
        f = sum(judged[k]["falso"] for k in cats)
        weighted = [(pop[k], judged[k]["falso"] / (judged[k]["vero"] + judged[k]["falso"]))
                    for k in cats if judged[k]["vero"] + judged[k]["falso"]]
        w = sum(n for n, _ in weighted)
        est = sum(n * x for n, x in weighted) / w if w else None
        L.append(f"| {check} | {total} | {v + f} | {f} | " + (f"{f / (v + f):.0%}" if v + f else "–")
                 + f" | {est:.0%} |" if est is not None else " | – |")
    L += ["", "| Controllo | Categoria | Allarmi | Vero | Falso | Non so |", "|---|---|---|---|---|---|"]
    for k in sorted(pop):
        j = judged[k]
        L.append(f"| {k[0]} | {k[1]} | {pop[k]} | {j['vero']} | {j['falso']} | {j['non so']} |")
    print("\n".join(L))


def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    b = sub.add_parser("build")
    b.add_argument("run", type=Path, help="run folder with known/ and unseen/ (e.g. output/runs/00_baseline)")
    b.add_argument("-o", "--out", type=Path, required=True)
    b.add_argument("--seed", type=int, default=0)
    s = sub.add_parser("score")
    s.add_argument("sheet", type=Path)
    s.add_argument("--proposals", action="store_true", help="use the proposal where Giudizio is empty")
    c = sub.add_parser("recheck")
    c.add_argument("sheet", type=Path)
    c.add_argument("run", type=Path, help="new run folder with known/ and unseen/")
    c.add_argument("--proposals", action="store_true", help="use the proposal where Giudizio is empty")
    a = ap.parse_args()
    if a.cmd == "build":
        build(a.run, a.out, a.seed)
    elif a.cmd == "score":
        score(a.sheet, a.proposals)
    else:
        recheck(a.sheet, a.run, a.proposals)


if __name__ == "__main__":
    main()
