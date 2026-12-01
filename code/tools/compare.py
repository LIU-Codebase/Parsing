"""Compare benchmark runs and keep the progress log.

    .venv/bin/python code/tools/compare.py output/runs/00_baseline/unseen output/runs/01_checks/unseen
    .venv/bin/python code/tools/compare.py --progress        # rebuild output/runs/PROGRESS.md

The first run is the reference. For each metric it prints the mean of every run, then the change per PDF against
the reference, and lists the regressions: a PDF that got worse by more than the tolerance (accuracy: 0.02, the noise
level of the silver standard). --progress writes one row per run found in output/runs/<NN>_<phase>/<set>/.
"""
import argparse
import csv
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from navisio_parsing.paths import OUTPUT  # noqa: E402

RUNS = OUTPUT / "runs"
# metric: (label, +1 if higher is better / -1 if lower is better / 0 for information only, tolerance)
METRICS = {
    "block_f1": ("Blocchi F1", 1, 0.02), "type_accuracy": ("Tipi", 1, 0.02), "heading_f1": ("Titoli F1", 1, 0.02),
    "definition_f1": ("Definizioni F1", 1, 0.02), "text_similarity": ("Testo", 1, 0.02),
    "text_kept": ("Testo conservato", 1, 0.002), "verbatim_rate": ("Verbatim", 1, 0.002),
    "clause_sequence_ok": ("Numerazione", 1, 0.01), "margin_residue_share": ("Margini residui", -1, 0.005),
    "definitions_suspect_share": ("Def. sospette", -1, 0.01), "headings_uncertain_share": ("Titoli incerti", -1, 0.02),
    "definitions": ("Definizioni", 0, 0), "n_warnings": ("Avvisi", -1, 0),
}
PROGRESS_COLS = ["block_f1", "heading_f1", "definition_f1", "text_kept", "verbatim_rate", "clause_sequence_ok",
                 "definitions_suspect_share", "margin_residue_share", "definitions", "n_warnings"]
SUMS = {"definitions", "n_warnings"}          # summed over the PDFs, the others are averaged


def load(run: Path) -> dict[str, dict]:
    """results.csv of a run -> {doc: {metric: float or None}}."""
    out = {}
    with open(run / "results.csv", encoding="utf-8") as f:
        for r in csv.DictReader(f):
            vals = {}
            for k in METRICS:
                v = r.get(k, "")
                vals[k] = float(v) if v not in ("", None, "None") else None
            out[r["doc"]] = vals
    return out


def summary(res: dict[str, dict], k: str):
    xs = [v[k] for v in res.values() if v[k] is not None]
    if not xs:
        return None
    return sum(xs) if k in SUMS else sum(xs) / len(xs)


def fmt(v, k: str = "") -> str:
    if v is None:
        return "–"
    return str(int(v)) if k in SUMS else f"{v:.3f}".replace(".", ",")


def signed(d: float, k: str) -> str:
    s = str(int(d)) if k in SUMS else f"{d:.3f}".replace(".", ",")
    return s if d < 0 else "+" + s


def compare(runs: list[Path]) -> str:
    res = [load(r) for r in runs]
    keys = [k for k in METRICS if any(summary(x, k) is not None for x in res)]
    L = ["| Metrica | " + " | ".join(r.parent.name + "/" + r.name for r in runs) + " |", "|---" * (len(runs) + 1) + "|"]
    for k in keys:
        L.append(f"| {METRICS[k][0]} | " + " | ".join(fmt(summary(x, k), k) for x in res) + " |")
    ref, regressions = res[0], []
    for run, cur in zip(runs[1:], res[1:]):
        L += ["", f"Per PDF, {run.parent.name}/{run.name} contro {runs[0].parent.name}/{runs[0].name} "
                  "(solo le differenze; ⚠ = peggiorato oltre la tolleranza):", "",
              "| PDF | " + " | ".join(METRICS[k][0] for k in keys) + " |", "|---" * (len(keys) + 1) + "|"]
        for doc in cur:
            if doc not in ref:
                continue
            cells, changed = [], False
            for k in keys:
                a, b = ref[doc][k], cur[doc][k]
                if a is None or b is None or a == b:
                    cells.append("")
                    continue
                changed, d = True, b - a
                _, sign, tol = METRICS[k]
                bad = sign != 0 and sign * d < -tol
                cells.append(signed(d, k) + (" ⚠" if bad else ""))
                if bad:
                    regressions.append(f"{run.parent.name}/{run.name} · {doc} · {METRICS[k][0]}: {fmt(a, k)} → {fmt(b, k)}")
            if changed:
                L.append(f"| {doc} | " + " | ".join(cells) + " |")
    L += ["", "Peggioramenti:" if regressions else "Nessun peggioramento oltre la tolleranza."]
    L += [f"- {r}" for r in regressions]
    return "\n".join(L)


def progress() -> str:
    L = ["# Avanzamento", "", "Una riga per run (`code/tools/compare.py --progress`). known = 5 PDF con silver e file "
         "carrier (accuratezza sul silver); unseen = 15 PDF mai visti, senza file carrier (solo controlli). Medie sui "
         "PDF; Definizioni e Avvisi sono somme.", "",
         "| Run | Insieme | Data | Commit | PDF | " + " | ".join(METRICS[k][0] for k in PROGRESS_COLS) + " |",
         "|---" * (len(PROGRESS_COLS) + 5) + "|"]
    for meta_f in sorted(RUNS.glob("*/*/run.json")):
        run, meta = meta_f.parent, json.loads(meta_f.read_text())
        res = load(run)
        commit = meta["commit"] + ("*" if meta.get("local_changes") else "")
        L.append(f"| {run.parent.name} | {meta['set']} | {meta['date'][:10]} | {commit} | {len(res)} | "
                 + " | ".join(fmt(summary(res, k), k) for k in PROGRESS_COLS) + " |")
    L += ["", "\\* = commit con modifiche locali non ancora committate."]
    return "\n".join(L) + "\n"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("runs", nargs="*", type=Path, help="run folders (with results.csv); the first is the reference")
    ap.add_argument("--progress", action="store_true", help="rebuild output/runs/PROGRESS.md")
    a = ap.parse_args()
    if a.runs:
        print(compare(a.runs))
    if a.progress:
        (RUNS / "PROGRESS.md").write_text(progress(), encoding="utf-8")
        print(f"written {RUNS / 'PROGRESS.md'}")
    if not a.runs and not a.progress:
        ap.print_help()


if __name__ == "__main__":
    main()
