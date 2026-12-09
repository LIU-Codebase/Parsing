"""Benchmark of the pipeline on a set of PDFs, in one comparable folder per run.

    .venv/bin/python code/tools/benchmark.py --set known --out output/runs/<NN>_<phase>/known
    .venv/bin/python code/tools/benchmark.py --set unseen --out output/runs/<NN>_<phase>/unseen
    .venv/bin/python code/tools/benchmark.py --set known --convert --out output/<run>   # Docling from scratch first
    .venv/bin/python code/tools/benchmark.py --no-run --out output/<run>                # rebuild the report only

Sets: `known` = the 5 PDFs of the silver standard in data/inputs, with their carrier files (accuracy + quality);
any other name = the PDFs in data/inputs/<name> (unseen, unseen2 ...), no carrier file; accuracy on the PDFs that
have pages in data/silver_new (silver standard of the unseen PDFs), quality on all.

The rules run on saved Docling conversions: --docling-json picks the folder (default <out>/docling/json), so a run
that only changes the rules reuses the conversions of the baseline (about 1 minute). With --convert, Docling converts
every PDF from scratch (OCR as in the carrier file, or common.yaml without one), saves the conversion in
<out>/docling/json/<doc>.json and its cost in <out>/cost/docling.jsonl.

For each PDF it writes <out>/bench/<system>/<doc>.json and the scorecard <out>/quality/<system>/<doc>.json, then
<out>/results.csv, <out>/BENCHMARK.md and <out>/run.json (date, commit, set, options) with:
- accuracy on the silver standard (data/silver/gold, 40 pages), when the set has gold files;
- quality without gold on the whole PDF (quality.py) and block counts (headings, definitions, tables);
- cost of the parsing step from the cost file next to the conversions (code/tools/parser_cost.py output).
code/tools/compare.py compares runs and rebuilds output/runs/PROGRESS.md.
Only Docling runs as a parser (WP2 choice); PyMuPDF works inside its pipeline (text layer, recovered text, page
check). The PyMuPDF + rules baseline is in output/wp2. A new parser is one more entry in SYSTEMS (and one cost file).
"""
import argparse
import copy
import csv
import json
import subprocess
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent            # code/
from parser_cost import measure  # noqa: E402
from silver_tools import D, PDF  # noqa: E402

import yaml  # noqa: E402

from navisio_parsing.carrier_check import check_overrides  # noqa: E402
from navisio_parsing.config import _merge, load_config  # noqa: E402
from navisio_parsing.evaluate import evaluate  # noqa: E402
from navisio_parsing.parsers import page_images, page_texts  # noqa: E402
from navisio_parsing.paths import DATA, RUN  # noqa: E402
from navisio_parsing.pipeline import run  # noqa: E402
from navisio_parsing.quality import quality  # noqa: E402

CARRIER = {"allianz_periodical4life": "allianz", "generali_immagina_adesso": "generali",
           "italiana_risparmio": "italiana", "zurich_impresa": "zurich", "zurich_salute": "zurich"}
INPUTS = DATA / "inputs"
# (label, slug, parser, cost file, config overrides)
SYSTEMS = [
    ("Docling + regole", "docling", "docling", "docling", None),
]
ACC = [("block_f1", "Blocchi F1"), ("type_accuracy", "Tipi"), ("heading_f1", "Titoli F1"),
       ("definition_f1", "Definizioni F1"), ("term_accuracy", "Termini"), ("order_kendall_tau", "Ordine"),
       ("text_similarity", "Testo"), ("table_cell_accuracy", "Celle tabelle")]
STRUCT = [("key_value_f1", "key_value F1"), ("key_accuracy", "Chiavi"), ("toc_entry_f1", "toc_entry F1"),
          ("form_field_f1", "form_field F1"), ("notice_f1", "notice F1"), ("example_f1", "example F1"),
          ("formula_f1", "formula F1"), ("children_recall", "Figli (richiamo)")]
QUAL = [("text_kept", "Testo conservato"), ("verbatim_rate", "Verbatim"), ("margin_residue_share", "Margini residui"),
        ("definitions_suspect_share", "Definizioni sospette")]
QUAL_MORE = [("clause_sequence_ok", "Numerazione"), ("headings_uncertain_share", "Titoli incerti"),
             ("ocr_only_share", "Solo OCR"), ("evidence_agreement", "Titoli dell'indice trovati")]
COUNTS = [("blocks", "Blocchi"), ("headings", "Titoli"), ("definitions", "Definizioni"), ("tables", "Tabelle"),
          ("n_warnings", "Avvisi")]


def documents(name: str) -> list[tuple]:
    """(doc, pdf path, carrier or None, gold path or None) for each PDF of the set."""
    if name == "known":
        return [(doc, Path(D + PDF[doc]), carrier, DATA / "silver" / "gold" / f"{doc}.json")
                for doc, carrier in CARRIER.items()]
    folder = INPUTS / name
    if not folder.is_dir():
        raise SystemExit(f"no folder {folder}")
    # the silver standard of the unseen PDFs (data/silver_new, a few pages each) where there is one
    gold = lambda stem: g if (g := DATA / "silver_new" / "gold" / f"{stem}.json").exists() else None
    return [(p.stem, p, None, gold(p.stem)) for p in sorted(folder.glob("*.pdf"))]


def mean(xs):
    xs = [x for x in xs if x is not None]
    return sum(xs) / len(xs) if xs else None


def fmt(v):
    if v is None:
        return "–"
    return f"{v:.3f}".replace(".", ",")


def cost(cost_dir, name):
    f = cost_dir / f"{name}.jsonl"
    if not f.exists():
        return None
    rows = [json.loads(l) for l in f.read_text().splitlines() if l.startswith("{")]
    pages = sum(r["pages"] for r in rows)
    return {"pages": pages, "s_per_page": sum(r["wall_s"] for r in rows) / pages,
            "gpu_mb": max(r["peak_gpu_mb"] for r in rows), "ram_mb": max(r["peak_ram_mb_max_so_far"] for r in rows)}


def git(*args) -> str:
    return subprocess.run(["git", *args], capture_output=True, text=True, cwd=ROOT).stdout.strip()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--set", default="known",
                    help="known = 5 PDFs with silver and carrier files; any other name = data/inputs/<name>")
    ap.add_argument("--out", type=Path, default=RUN, help="folder of the run (default output/wp3)")
    ap.add_argument("--docling-json", type=Path, help="saved Docling conversions (default <out>/docling/json)")
    ap.add_argument("--convert", action="store_true", help="convert the PDFs with Docling first (and measure the cost)")
    ap.add_argument("--no-run", action="store_true", help="use the outputs already in <out>/bench/")
    ap.add_argument("--rules-dir", type=Path, help="per-document overrides, a carrier-file fragment "
                                                   "(<doc>.json, written by dynamic_rules.py)")
    ap.add_argument("--extra-rules", type=Path, help="a carrier-file fragment (YAML) applied to every PDF on top of "
                                                     "the rules: to measure a proposal before merging it into common.yaml")
    a = ap.parse_args()
    docs = documents(a.set)
    extra = yaml.safe_load(a.extra_rules.read_text(encoding="utf-8")) if a.extra_rules else None
    if extra:
        errors, _ = check_overrides(extra)
        if errors:
            raise SystemExit(f"{a.extra_rules}: {errors}")
    conv_dir = a.out / "docling" / "json" if a.convert else (a.docling_json or a.out / "docling" / "json")
    cost_dir = conv_dir.parent.parent / "cost"          # parser_cost.py output next to the conversions
    if a.convert:
        costs = []
        for doc, pdf, carrier, _ in docs:
            ocr = load_config(carrier).get("docling", {}).get("ocr", True)
            parser = "docling-auto" if ocr == "auto" else "docling-ocr" if ocr else "docling"
            costs.append(measure(parser, str(pdf), save_json=conv_dir / f"{doc}.json"))
            print(f"converted {doc}: {costs[-1]['pages']} pages, {costs[-1]['s_per_page']} s/page")
        cost_dir.mkdir(parents=True, exist_ok=True)
        (cost_dir / "docling.jsonl").write_text("".join(json.dumps(c) + "\n" for c in costs))
    bench_dir = a.out / "bench"
    rows = []
    for label, slug, parser, cost_name, overrides in SYSTEMS:
        for doc, pdf, carrier, gold in docs:
            out = bench_dir / slug / f"{doc}.json"
            if not a.no_run:
                src = conv_dir / f"{doc}.json"
                if not src.exists():
                    print(f"skip {slug}/{doc}: no {src}")
                    continue
                out.parent.mkdir(parents=True, exist_ok=True)
                ov = _merge(copy.deepcopy(overrides or {}), copy.deepcopy(extra)) if extra else overrides
                rf = a.rules_dir / f"{doc}.json" if a.rules_dir else None
                if rf and rf.exists() and (chosen := json.loads(rf.read_text())):
                    # a carrier-file fragment; the first runs of dynamic_rules.py wrote the definitions group alone
                    if set(chosen) & {"section_patterns", "end_markers", "end_patterns", "zone_from_headers"}:
                        chosen = {"definitions": chosen}
                    ov = _merge(copy.deepcopy(overrides or {}), chosen)
                out.write_text(json.dumps(run(src, parser, carrier, pdf=str(pdf), cfg_overrides=ov).to_dict(),
                                           ensure_ascii=False))
            if not out.exists():
                continue
            pred = json.loads(out.read_text(encoding="utf-8"))
            ev = evaluate(pred, json.loads(gold.read_text(encoding="utf-8"))) if gold else {}
            cfg = load_config(carrier)
            scorecard = quality(pred, page_texts(pdf), {**cfg.get("quality", {}), "state": cfg.get("quality_state")},
                                page_images(pdf))
            q = scorecard["metrics"]
            qf = a.out / "quality" / slug / f"{doc}.json"      # full scorecard (metrics + warnings)
            qf.parent.mkdir(parents=True, exist_ok=True)
            qf.write_text(json.dumps(scorecard, ensure_ascii=False, indent=1), encoding="utf-8")
            types = [b["type"] for b in pred["blocks"]]
            counts = {"blocks": len(types), "headings": types.count("heading"),
                      "definitions": types.count("definition"), "tables": types.count("table"),
                      "n_warnings": len(scorecard["warnings"])}
            rows.append({"system": label, "doc": doc, **{k: ev.get(k) for k, _ in ACC}, **{k: q.get(k) for k, _ in QUAL},
                         **{k: ev.get(k) for k, _ in STRUCT}, **{k: q.get(k) for k, _ in QUAL_MORE}, **counts,
                         "warnings": " ".join(scorecard["warnings"]), "state": scorecard["state"]["state"],
                         "doubtful_pages": " ".join(map(str, scorecard["state"]["doubtful_pages"]))})
            acc = f"blocks {fmt(ev['block_f1'])} defs {fmt(ev['definition_f1'])}" if gold else \
                f"{counts['definitions']} definitions, warn: {' '.join(scorecard['warnings']) or '-'}"
            print(f"{slug:8} {doc:34} {acc}")

    bdir = a.out
    bdir.mkdir(parents=True, exist_ok=True)
    with open(bdir / "results.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)

    commit, dirty = git("rev-parse", "--short", "HEAD"), bool(git("status", "--porcelain", "--untracked-files=no"))
    (bdir / "run.json").write_text(json.dumps({
        "date": datetime.now().isoformat(timespec="minutes"), "commit": commit, "local_changes": dirty,
        "set": a.set, "n_docs": len(rows), "docling_json": str(conv_dir), "convert": a.convert,
        "rules_dir": str(a.rules_dir) if a.rules_dir else None,
        "extra_rules": extra}, indent=1))
    labels = [s[0] for s in SYSTEMS if any(r["system"] == s[0] for r in rows)]
    by = lambda s, d=None: [r for r in rows if r["system"] == s and (d is None or r["doc"] == d)]
    names = [d for d, *_ in docs if any(r["doc"] == d for r in rows)]
    has_gold = any(g for *_, g in docs)
    L = [f"# Benchmark: {a.set} ({len(names)} PDF)", "",
         f"Generato da `tools/benchmark.py` il {datetime.now():%d/%m/%Y} (commit {commit}"
         + (" più modifiche locali" if dirty else "") + "). "
         + ("Docling con le regole e i file carrier" if a.set == "known" else "Docling con le sole regole comuni")
         + "; PyMuPDF lavora dentro la pipeline (strato di testo, testo recuperato, page check).", ""]
    if has_gold:
        n_gold = sum(1 for d, *_, g in docs if g and d in names)
        L += [f"## Accuratezza sul silver standard (media sui {n_gold} PDF che hanno pagine annotate)", "",
              "| Sistema | " + " | ".join(h for _, h in ACC) + " |", "|---" * (len(ACC) + 1) + "|"]
        for s in labels:
            L.append(f"| {s} | " + " | ".join(fmt(mean([r[k] for r in by(s)])) for k, _ in ACC) + " |")
        L += ["", "## Per PDF: blocchi F1 / titoli F1 / definizioni F1", "",
              "| Sistema | " + " | ".join(names) + " |", "|---" * (len(names) + 1) + "|"]
        for s in labels:
            cells = []
            for d in names:
                r = by(s, d)
                cells.append(" / ".join(fmt(r[0][k]) for k in ("block_f1", "heading_f1", "definition_f1")) if r else "–")
            L.append(f"| {s} | " + " | ".join(cells) + " |")
    L += ["", f"## Qualità senza gold (PDF interi, media sui {len(names)})", "",
          "| Sistema | " + " | ".join(h for _, h in QUAL + QUAL_MORE) + " |", "|---" * (len(QUAL + QUAL_MORE) + 1) + "|"]
    for s in labels:
        L.append(f"| {s} | " + " | ".join(fmt(mean([r[k] for r in by(s)])) for k, _ in QUAL + QUAL_MORE) + " |")
    L += ["", "## Qualità per PDF", "",
          "| PDF | " + " | ".join(h for _, h in QUAL + QUAL_MORE + COUNTS) + " | Avvisi su | Stato |",
          "|---" * (len(QUAL + QUAL_MORE + COUNTS) + 3) + "|"]
    for s in labels[:1]:
        for r in by(s):
            L.append(f"| {r['doc']} | " + " | ".join(fmt(r[k]) for k, _ in QUAL + QUAL_MORE)
                     + " | " + " | ".join(str(r[k]) for k, _ in COUNTS) + f" | {r['warnings'] or '–'} | {r['state']} |")
    if has_gold:
        L += ["", "## Etichette strutturali sul silver standard (media sui PDF che le contengono)", "",
              "Nel gold (dopo la revisione umana di 5 pagine): key_value 21 (4 PDF), toc_entry 26 e form_field 129 "
              "(Allianz), notice 9, example 4, formula 1, collegamenti definizione → riquadro 9 (Generali). Le voci di "
              "elenco e i paragrafi di una voce di glossario fanno parte della definizione.", "",
              "| Sistema | " + " | ".join(h for _, h in STRUCT) + " |", "|---" * (len(STRUCT) + 1) + "|"]
        for s in labels:
            L.append(f"| {s} | " + " | ".join(fmt(mean([r[k] for r in by(s)])) for k, _ in STRUCT) + " |")
    new = ["key_value", "example", "notice", "toc_entry", "form_field", "formula"]
    L += ["", f"## Etichette strutturali (somma sui {len(names)} PDF interi)", "",
          "| Sistema | " + " | ".join(new) + " | legal_emphasis | alias | figli | con section_path |",
          "|---" * (len(new) + 5) + "|"]
    for label, slug, *_ in SYSTEMS:
        if label not in labels:
            continue
        bl = [b for d in names for b in json.loads((bench_dir / slug / f"{d}.json").read_text(encoding="utf-8"))["blocks"]]
        cnt = {t: sum(b["type"] == t for b in bl) for t in new}
        L.append(f"| {label} | " + " | ".join(str(cnt[t]) for t in new)
                 + f" | {sum('legal_emphasis' in b['flags'] for b in bl)} | {sum(len(b.get('aliases', [])) for b in bl)}"
                 + f" | {sum(len(b.get('children', [])) for b in bl)} | {fmt(sum(bool(b.get('section_path')) for b in bl) / len(bl))} |")
    costs = [(label, c) for label, _, _, cost_name, _ in SYSTEMS if label in labels and (c := cost(cost_dir, cost_name))]
    if costs:
        L += ["", f"## Costo del parsing ({len(names)} PDF, {costs[0][1]['pages']} pagine, RTX 5070 Ti 16 GB)", "",
              "| Sistema | Secondi per pagina | Memoria GPU (picco) | RAM (picco) |", "|---|---|---|---|"]
        for label, c in costs:
            L.append(f"| {label} | {fmt(c['s_per_page'])} | {c['gpu_mb'] / 1024:.1f} GB | {c['ram_mb'] / 1024:.1f} GB |"
                     .replace(".", ","))
        L += ["", f"Conversioni e costo da `{cost_dir.parent}`. Le regole aggiungono circa 0,01 s per pagina. Il costo è "
              "misurato con `tools/parser_cost.py`, un processo per PDF (avvio a freddo incluso).", ""]
    notes = bdir / "NOTE.md"
    if notes.exists():
        L += [notes.read_text(encoding="utf-8")]
    (bdir / "BENCHMARK.md").write_text("\n".join(L), encoding="utf-8")
    print(f"written {bdir / 'BENCHMARK.md'}")


if __name__ == "__main__":
    main()
