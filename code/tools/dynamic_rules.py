"""Choose the rules of each PDF: the model proposes versions, the code tries them on the PDF and keeps the best
ones; then benchmark the result.

    OLLAMA_CONTEXT_LENGTH=16384 ollama serve        # once, in another terminal
    .venv/bin/python code/tools/dynamic_rules.py --set unseen \\
        --docling-json output/unseen/baseline/docling/json --out output/runs/<NN>_<step>/unseen

The model (gpt-oss:20b by default) answers --samples times (default 2) with versions that may change any setting
of the rules; each version is tried on the PDF and kept only if no aspect gets worse and one gets better (see
navisio_parsing/dynamic.py). --model-cache <run> [<run> ...] reuses
the answers the model gave in earlier runs of this tool (several runs: all their versions are tried). For each PDF it writes:
  <out>/rules/<doc>.json     the chosen overrides (a carrier-file fragment; empty: the rules as they are)
  <out>/variants/<doc>.json  every version tried with its scores, and the model's answers: the data a later bandit
                             or RL step learns from
then runs benchmark.py on the set with those rules (--rules-dir).
"""
import argparse
import json
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from benchmark import documents  # noqa: E402
from navisio_parsing.config import load_config  # noqa: E402
from navisio_parsing.dynamic import GROUPS, choose_version, evaluate, model_versions, parse_answer  # noqa: E402
from navisio_parsing.parsers import page_images, page_texts  # noqa: E402

TOOLS = Path(__file__).resolve().parent


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--set", required=True, help="known, or a folder of data/inputs (unseen, unseen2 ...)")
    ap.add_argument("--docling-json", type=Path, required=True)
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--model", default="gpt-oss:20b")
    ap.add_argument("--think", default="medium", help="reasoning effort of gpt-oss: low | medium | high")
    ap.add_argument("--samples", type=int, default=2, help="answers of the model per PDF (versions are pooled)")
    ap.add_argument("--model-cache", type=Path, nargs="+",
                    help="earlier runs whose variants/ hold the model's answers (several: their versions are pooled)")
    ap.add_argument("--only", nargs="*", help="only these documents (doc ids)")
    a = ap.parse_args()
    (a.out / "rules").mkdir(parents=True, exist_ok=True)
    (a.out / "variants").mkdir(parents=True, exist_ok=True)
    for doc, pdf, carrier, _ in documents(a.set):
        if a.only and doc not in a.only:
            continue
        src, t0 = a.docling_json / f"{doc}.json", time.time()
        cfg = load_config(carrier)
        qc = cfg.get("quality", {})
        base = evaluate(src, pdf, carrier, None, qc, page_texts(pdf), page_images(pdf))
        cached = [c / "variants" / f"{doc}.json" for c in a.model_cache or []]
        if cached and all(c.exists() for c in cached):
            answers, versions = [x for c in cached for x in json.loads(c.read_text())["answers"]], []
            for ans in answers:
                versions += [v for v in parse_answer(ans["content"])[0] if v not in versions]
        else:
            versions, answers = model_versions(src, base["doc"], carrier, samples=a.samples, model=a.model,
                                               think=a.think, pdf=pdf)
        res = choose_version(src, pdf, carrier, versions, qc, base=base)
        (a.out / "rules" / f"{doc}.json").write_text(json.dumps(res["overrides"], ensure_ascii=False, indent=1))
        (a.out / "variants" / f"{doc}.json").write_text(json.dumps(
            {"doc": doc, "seconds": round(time.time() - t0, 1), **res, "answers": answers},
            ensure_ascii=False, indent=1))
        best, base_t = res["tried"][res["chosen"]], res["tried"][0]
        gains = {g: best[g]["score"] - base_t[g]["score"] for g in GROUPS}
        rejected = sum(1 for t in res["tried"][1:] if t["rejected"])
        print(f"{doc:34} {round(time.time() - t0)}s {len(versions)} versions ({rejected} rejected), chosen "
              f"#{res['chosen']} gain {gains} {json.dumps(best['overrides'], ensure_ascii=False)[:120]}", flush=True)
    subprocess.run([sys.executable, str(TOOLS / "benchmark.py"), "--set", a.set, "--docling-json", str(a.docling_json),
                    "--out", str(a.out), "--rules-dir", str(a.out / "rules")], check=True)


if __name__ == "__main__":
    main()
