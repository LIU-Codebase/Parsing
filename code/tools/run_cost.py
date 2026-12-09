"""Cost of a run of the whole pipeline (process_set.py) per page: money and time.

    .venv/bin/python code/tools/run_cost.py output/runs/<NN>_<step>/unseen [more set folders] \\
        [--conversion-cost output/unseen/baseline/cost/docling.jsonl] [--project 100] [--gpu-watt 300 --eur-kwh 0.30]

For each PDF of the set (<set>/outputs/<doc>.json, report.process):
  time   conversion (Docling, from a cost file of parser_cost.py when given: the outputs reuse saved conversions),
         rules and versions tried (process seconds minus the model), model (seconds of its answers)
  money  the model's tokens (report.process.rules.model_usage) at the prices of code/config/prices.yaml; a local model
         costs only the electricity of its seconds when --gpu-watt and --eur-kwh are given

Runs made before the tokens were recorded (run 17 and earlier) have no model_usage: their model seconds are read from
the run's log (<set>.log next to the set folder, the lines "[4] ... proposed N versions in Xs") and their money is
unknown for a cloud model.
"""
import argparse
import json
import re
from pathlib import Path

import yaml

CODE = Path(__file__).resolve().parent.parent
PRICES = CODE / "config" / "prices.yaml"


def load_prices(path: Path = PRICES) -> dict:
    return (yaml.safe_load(path.read_text(encoding="utf-8")) or {}).get("models") or {}


def model_money(usage: dict, price: dict | None) -> float | None:
    """Dollars of a document's model calls; None when the price or the tokens are not known."""
    if not usage or not usage.get("calls"):
        return 0.0
    if price is None or usage.get("input_tokens") is None:
        return None
    if price.get("local"):
        return 0.0
    cached = usage.get("cached_tokens") or 0
    fresh = (usage.get("input_tokens") or 0) - cached
    return (fresh * price["input"] + cached * price.get("cached_input", price["input"])
            + (usage.get("output_tokens") or 0) * price["output"]) / 1e6


def _log_seconds(set_dir: Path) -> dict:
    """doc -> model seconds, from the log of process_set.py (runs without model_usage)."""
    log = set_dir.parent / f"{set_dir.name}.log"
    out, doc = {}, None
    for line in (log.read_text(encoding="utf-8", errors="replace").splitlines() if log.exists() else []):
        if line.startswith("--- "):
            doc = line[4:].strip()
        elif doc and (m := re.search(r"\[4\] .* proposed \d+ versions in (\d+)s", line)):
            out[doc] = float(m.group(1))
    return out


def _conversions(files) -> dict:
    """pdf stem (lower case, as the doc ids of the sets) -> seconds of the Docling conversion."""
    out = {}
    for f in files or []:
        for line in Path(f).read_text(encoding="utf-8").splitlines():
            c = json.loads(line)
            out[Path(c["pdf"]).stem.lower()] = c.get("wall_s") or c.get("parse_s")
    return out


def page_cost(outputs: list[tuple[str, dict]], prices: dict, conversions: dict | None = None,
              log_seconds: dict | None = None, gpu_watt: float = 0.0, eur_kwh: float = 0.0) -> list[dict]:
    """One row per document: pages, seconds per step, dollars of the model (and euros of electricity)."""
    rows = []
    for doc, out in outputs:
        rep = out.get("report") or {}
        pr = rep.get("process") or {}
        rules = pr.get("rules") or {}
        usage = rules.get("model_usage")
        model = rules.get("model")
        model_s = (usage or {}).get("seconds")
        if model_s is None:
            model_s = (log_seconds or {}).get(doc, 0.0)
        total = pr.get("seconds") or 0.0
        conv = (conversions or {}).get(doc.lower())
        price = prices.get(model) if model else None
        money = model_money(usage, price) if usage is not None else (0.0 if not model else None)
        if money is None and price and price.get("local"):
            money = 0.0
        elec = (model_s * gpu_watt / 3.6e6 * eur_kwh) if (price and price.get("local")) else 0.0
        rows.append({"doc": doc, "pages": rep.get("n_pages") or 0, "model": model, "source": rules.get("source"),
                     "conversion_s": conv, "rules_s": round(max(total - model_s, 0.0), 1), "model_s": model_s,
                     "calls": (usage or {}).get("calls"), "input_tokens": (usage or {}).get("input_tokens"),
                     "output_tokens": (usage or {}).get("output_tokens"), "usd": money, "eur_electricity": elec,
                     "cached": bool(pr.get("cache"))})
    return rows


def totals(rows: list[dict]) -> dict:
    pages = sum(r["pages"] for r in rows) or 1
    known = [r for r in rows if r["usd"] is not None]
    conv = [r for r in rows if r["conversion_s"] is not None]
    t = {"pdfs": len(rows), "pages": pages,
         "conversion_s_per_page": sum(r["conversion_s"] for r in conv) / max(sum(r["pages"] for r in conv), 1) if conv else None,
         "rules_s_per_page": sum(r["rules_s"] for r in rows) / pages,
         "model_s_per_page": sum(r["model_s"] for r in rows) / pages,
         "usd": sum(r["usd"] for r in known) if known else None,
         "usd_per_page": sum(r["usd"] for r in known) / max(sum(r["pages"] for r in known), 1) if known else None,
         "usd_unknown_pdfs": len(rows) - len(known),
         "eur_electricity_per_page": sum(r["eur_electricity"] for r in rows) / pages}
    t["s_per_page"] = (t["conversion_s_per_page"] or 0) + t["rules_s_per_page"] + t["model_s_per_page"]
    return t


def _f(v, nd=3):
    return "–" if v is None else f"{v:.{nd}f}".replace(".", ",")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("sets", nargs="+", type=Path, help="set folders of a run (with outputs/)")
    ap.add_argument("--prices", type=Path, default=PRICES)
    ap.add_argument("--conversion-cost", nargs="*", help="parser_cost.py files (cost/docling.jsonl) of the same PDFs")
    ap.add_argument("--project", type=int, default=100, help="projection for this many PDFs of the same mean size")
    ap.add_argument("--gpu-watt", type=float, default=0.0, help="power of the GPU while the local model runs")
    ap.add_argument("--eur-kwh", type=float, default=0.0, help="price of electricity")
    a = ap.parse_args()
    prices, conv = load_prices(a.prices), _conversions(a.conversion_cost)
    rows = []
    for s in a.sets:
        outs = [(f.stem, json.loads(f.read_text(encoding="utf-8"))) for f in sorted((s / "outputs").glob("*.json"))]
        rows += page_cost(outs, prices, conv, _log_seconds(s), a.gpu_watt, a.eur_kwh)
    missing = sorted({r["model"] for r in rows if r["model"] and r["model"] not in prices})
    print("| PDF | Pagine | Regole da | Conversione s | Regole s | Modello s | Token in | Token out | $ | $/pagina |")
    print("|---|---|---|---|---|---|---|---|---|---|")
    for r in rows:
        per = r["usd"] / r["pages"] if r["usd"] is not None and r["pages"] else None
        print(f"| {r['doc']} | {r['pages']} | {r['source']} | {_f(r['conversion_s'], 1)} | {_f(r['rules_s'], 1)} | "
              f"{_f(r['model_s'], 1)} | {r['input_tokens'] or '–'} | {r['output_tokens'] or '–'} | {_f(r['usd'], 4)} | "
              f"{_f(per, 5)} |")
    t = totals(rows)
    print(f"\n{t['pdfs']} PDF, {t['pages']} pagine")
    print(f"tempo per pagina: {_f(t['s_per_page'], 2)} s = conversione {_f(t['conversion_s_per_page'], 2)} + regole "
          f"{_f(t['rules_s_per_page'], 2)} + modello {_f(t['model_s_per_page'], 2)}")
    print(f"soldi: {_f(t['usd'], 3)} $ in tutto, {_f(t['usd_per_page'], 5)} $ per pagina"
          + (f" ({t['usd_unknown_pdfs']} PDF senza token o prezzo)" if t["usd_unknown_pdfs"] else ""))
    if a.gpu_watt and a.eur_kwh:
        print(f"elettricità del modello locale: {_f(t['eur_electricity_per_page'], 6)} € per pagina")
    mean_pages = t["pages"] / max(t["pdfs"], 1)
    print(f"proiezione per {a.project} PDF (media {mean_pages:.0f} pagine): "
          f"{_f(t['s_per_page'] * mean_pages * a.project / 3600, 1)} ore"
          + (f", {_f((t['usd_per_page'] or 0) * mean_pages * a.project, 2)} $" if t["usd_per_page"] is not None else ""))
    if missing:
        print(f"prezzo mancante in {a.prices.relative_to(CODE.parent) if a.prices.is_relative_to(CODE.parent) else a.prices}: "
              + ", ".join(missing))


if __name__ == "__main__":
    main()
