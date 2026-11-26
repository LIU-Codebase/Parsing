"""Benchmark of every parser on the silver standard, in one comparable file.

    .venv/bin/python code/tools/benchmark.py            # rerun the rules for every system, then report
    .venv/bin/python code/tools/benchmark.py --no-run   # report on the outputs already in <out>/bench/
    .venv/bin/python code/tools/benchmark.py --out output/<run>   # another folder (default output/wp3)
    .venv/bin/python code/tools/benchmark.py --convert --out output/<run>   # from the PDFs: Docling first, then all

With --convert, Docling converts every PDF of data/inputs from scratch (OCR as in the carrier file), saves the
conversion in <out>/docling/json/<doc>.json and its cost in <out>/cost/docling.jsonl; without it the saved
conversions are reused.

For each system (parser + rules) and each of the 5 PDFs it writes <out>/bench/<system>/<doc>.json and the
scorecard <out>/quality/<system>/<doc>.json, then <out>/BENCHMARK.md and <out>/results.csv with:
- accuracy on the silver standard (data/silver/gold, 40 pages): blocks, types, headings, definitions, order, text;
- quality without gold on the whole PDF (quality.py): text kept, verbatim, margin residue, suspect definitions;
- cost of the parsing step from <out>/cost/<parser>.jsonl (code/tools/parser_cost.py output).
Only Docling runs as a parser (WP2 choice); PyMuPDF works inside its pipeline (text layer, recovered text, page
check). The PyMuPDF + rules baseline is in output/wp2. A new parser is one more entry in SYSTEMS (and one cost file).
"""
import argparse
import csv
import json
import subprocess
import sys
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent            # code/
from parser_cost import measure  # noqa: E402
from silver_tools import D, PDF  # noqa: E402

from navisio_parsing.config import load_config  # noqa: E402
from navisio_parsing.evaluate import evaluate  # noqa: E402
from navisio_parsing.parsers import page_texts  # noqa: E402
from navisio_parsing.paths import DATA, RUN  # noqa: E402
from navisio_parsing.pipeline import run  # noqa: E402
from navisio_parsing.quality import quality  # noqa: E402

CARRIER = {"allianz_periodical4life": "allianz", "generali_immagina_adesso": "generali",
           "italiana_risparmio": "italiana", "zurich_impresa": "zurich", "zurich_salute": "zurich"}
# (label, slug, parser, saved conversions under <out> or None for the PDF, cost file, config overrides)
SYSTEMS = [
    ("Docling + regole", "docling", "docling", "docling/json", "docling", None),
]
ACC = [("block_f1", "Blocchi F1"), ("type_accuracy", "Tipi"), ("heading_f1", "Titoli F1"),
       ("definition_f1", "Definizioni F1"), ("term_accuracy", "Termini"), ("order_kendall_tau", "Ordine"),
       ("text_similarity", "Testo"), ("table_cell_accuracy", "Celle tabelle")]
STRUCT = [("key_value_f1", "key_value F1"), ("key_accuracy", "Chiavi"), ("toc_entry_f1", "toc_entry F1"),
          ("form_field_f1", "form_field F1"), ("notice_f1", "notice F1"), ("example_f1", "example F1"),
          ("formula_f1", "formula F1"), ("children_recall", "Figli (richiamo)")]
QUAL = [("text_kept", "Testo conservato"), ("verbatim_rate", "Verbatim"), ("margin_residue_share", "Margini residui"),
        ("definitions_suspect_share", "Definizioni sospette")]


def mean(xs):
    xs = [x for x in xs if x is not None]
    return sum(xs) / len(xs) if xs else None


def fmt(v, pct=False):
    if v is None:
        return "–"
    return f"{v:.3f}".replace(".", ",")


def cost(run_dir, name):
    f = run_dir / "cost" / f"{name}.jsonl"
    if not f.exists():
        return None
    rows = [json.loads(l) for l in f.read_text().splitlines() if l.startswith("{")]
    pages = sum(r["pages"] for r in rows)
    return {"pages": pages, "s_per_page": sum(r["wall_s"] for r in rows) / pages,
            "gpu_mb": max(r["peak_gpu_mb"] for r in rows), "ram_mb": max(r["peak_ram_mb_max_so_far"] for r in rows)}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--no-run", action="store_true", help="use the outputs already in <out>/bench/")
    ap.add_argument("--out", type=Path, default=RUN, help="folder of the run (default output/wp3)")
    ap.add_argument("--convert", action="store_true", help="convert the PDFs with Docling first (and measure the cost)")
    a = ap.parse_args()
    if a.convert:
        costs = []
        for doc, carrier in CARRIER.items():
            ocr = load_config(carrier).get("docling", {}).get("ocr", True)
            costs.append(measure("docling-ocr" if ocr else "docling", D + PDF[doc],
                                 save_json=a.out / "docling" / "json" / f"{doc}.json"))
            print(f"converted {doc}: {costs[-1]['pages']} pages, {costs[-1]['s_per_page']} s/page")
        (a.out / "cost").mkdir(parents=True, exist_ok=True)
        (a.out / "cost" / "docling.jsonl").write_text("".join(json.dumps(c) + "\n" for c in costs))
    bench_dir = a.out / "bench"
    rows = []
    for label, slug, parser, folder, cost_name, overrides in SYSTEMS:
        for doc, carrier in CARRIER.items():
            pdf = D + PDF[doc]
            out = bench_dir / slug / f"{doc}.json"
            if not a.no_run:
                src = (a.out / folder / f"{doc}.json") if folder else Path(pdf)
                if not src.exists():
                    print(f"skip {slug}/{doc}: no {src}")
                    continue
                out.parent.mkdir(parents=True, exist_ok=True)
                out.write_text(json.dumps(run(src, parser, carrier, pdf=pdf, cfg_overrides=overrides).to_dict(),
                                           ensure_ascii=False))
            if not out.exists():
                continue
            pred = json.loads(out.read_text(encoding="utf-8"))
            ev = evaluate(pred, json.loads((DATA / "silver" / "gold" / f"{doc}.json").read_text(encoding="utf-8")))
            scorecard = quality(pred, page_texts(pdf), load_config(carrier).get("quality", {}))
            q = scorecard["metrics"]
            qf = a.out / "quality" / slug / f"{doc}.json"      # full scorecard (metrics + warnings)
            qf.parent.mkdir(parents=True, exist_ok=True)
            qf.write_text(json.dumps(scorecard, ensure_ascii=False, indent=1), encoding="utf-8")
            rows.append({"system": label, "doc": doc, **{k: ev.get(k) for k, _ in ACC}, **{k: q.get(k) for k, _ in QUAL},
                         **{k: ev.get(k) for k, _ in STRUCT}})
            print(f"{slug:8} {doc:26} blocks {fmt(ev['block_f1'])} defs {fmt(ev['definition_f1'])}")

    bdir = a.out
    bdir.mkdir(parents=True, exist_ok=True)
    with open(bdir / "results.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)

    commit = subprocess.run(["git", "rev-parse", "--short", "HEAD"], capture_output=True, text=True, cwd=ROOT).stdout.strip()
    labels = [s[0] for s in SYSTEMS if any(r["system"] == s[0] for r in rows)]
    by = lambda s, d=None: [r for r in rows if r["system"] == s and (d is None or r["doc"] == d)]
    L = [f"# Benchmark dei parser", "",
         f"Generato da `tools/benchmark.py` il {date.today():%d/%m/%Y} (commit {commit} più modifiche locali). "
         "Docling con le regole e i file carrier; PyMuPDF lavora dentro la pipeline (strato di testo, testo "
         "recuperato, page check). Il confronto con PyMuPDF come parser è in `output/wp2`.", "",
         "## Accuratezza sul silver standard (media sui 5 PDF, 40 pagine)", "",
         "| Sistema | " + " | ".join(h for _, h in ACC) + " |", "|---" * (len(ACC) + 1) + "|"]
    for s in labels:
        L.append(f"| {s} | " + " | ".join(fmt(mean([r[k] for r in by(s)])) for k, _ in ACC) + " |")
    L += ["", "## Per PDF: blocchi F1 / titoli F1 / definizioni F1", "",
          "| Sistema | " + " | ".join(CARRIER) + " |", "|---" * (len(CARRIER) + 1) + "|"]
    for s in labels:
        cells = []
        for d in CARRIER:
            r = by(s, d)
            cells.append(" / ".join(fmt(r[0][k]) for k in ("block_f1", "heading_f1", "definition_f1")) if r else "–")
        L.append(f"| {s} | " + " | ".join(cells) + " |")
    L += ["", "## Qualità senza gold (PDF interi, media sui 5)", "",
          "| Sistema | " + " | ".join(h for _, h in QUAL) + " |", "|---" * (len(QUAL) + 1) + "|"]
    for s in labels:
        L.append(f"| {s} | " + " | ".join(fmt(mean([r[k] for r in by(s)])) for k, _ in QUAL) + " |")
    L += ["", "## Etichette strutturali sul silver standard (media sui PDF che le contengono)", "",
          "Nel gold (dopo la revisione umana di 5 pagine): key_value 21 (4 PDF), toc_entry 26 e form_field 129 "
          "(Allianz), notice 9, example 4, formula 1, collegamenti definizione → riquadro 9 (Generali). Le voci di "
          "elenco e i paragrafi di una voce di glossario fanno parte della definizione.", "",
          "| Sistema | " + " | ".join(h for _, h in STRUCT) + " |", "|---" * (len(STRUCT) + 1) + "|"]
    for s in labels:
        L.append(f"| {s} | " + " | ".join(fmt(mean([r[k] for r in by(s)])) for k, _ in STRUCT) + " |")
    new = ["key_value", "example", "notice", "toc_entry", "form_field", "formula"]
    L += ["", "## Etichette strutturali (somma sui 5 PDF interi)", "",
          "| Sistema | " + " | ".join(new) + " | legal_emphasis | alias | figli | con section_path |",
          "|---" * (len(new) + 5) + "|"]
    for label, slug, *_ in SYSTEMS:
        if label not in labels:
            continue
        bl = [b for d in CARRIER for b in json.loads((bench_dir / slug / f"{d}.json").read_text(encoding="utf-8"))["blocks"]]
        cnt = {t: sum(b["type"] == t for b in bl) for t in new}
        L.append(f"| {label} | " + " | ".join(str(cnt[t]) for t in new)
                 + f" | {sum('legal_emphasis' in b['flags'] for b in bl)} | {sum(len(b.get('aliases', [])) for b in bl)}"
                 + f" | {sum(len(b.get('children', [])) for b in bl)} | {fmt(sum(bool(b.get('section_path')) for b in bl) / len(bl))} |")
    L += ["", "## Costo del parsing (5 PDF, 560 pagine, RTX 5070 Ti 16 GB)", "",
          "| Sistema | Secondi per pagina | Memoria GPU (picco) | RAM (picco) |", "|---|---|---|---|"]
    for label, _, _, _, cost_name, _ in SYSTEMS:
        c = cost(bdir, cost_name)
        if c and label in labels:
            L.append(f"| {label} | {fmt(c['s_per_page'])} | {c['gpu_mb'] / 1024:.1f} GB | {c['ram_mb'] / 1024:.1f} GB |"
                     .replace(".", ","))
    L += ["", "Le regole aggiungono circa 0,01 s per pagina. Il costo è misurato con `tools/parser_cost.py`, un processo "
          "per PDF (avvio a freddo incluso). Dettagli per PDF in `results.csv`.", ""]
    notes = bdir / "NOTE.md"
    if notes.exists():
        L += [notes.read_text(encoding="utf-8")]
    (bdir / "BENCHMARK.md").write_text("\n".join(L), encoding="utf-8")
    print(f"written {bdir / 'BENCHMARK.md'}")


if __name__ == "__main__":
    main()
