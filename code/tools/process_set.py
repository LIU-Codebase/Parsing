"""Run the whole pipeline (navisio_parsing.process) on a set of PDFs, one after the other with one memory, so
each document can reuse what the earlier ones taught; then benchmark the result.

    .venv/bin/python code/tools/process_set.py --set unseen --out output/runs/<NN>_<step>/unseen \\
        --memory output/runs/<NN>_<step>/memory [--no-model]

For each PDF it writes <out>/outputs/<doc>.json (the output with report.process), <out>/rules/<doc>.json (the
overrides chosen) and <out>/docling/json/<doc>.json (the conversion, with its OCR parts); then runs benchmark.py
on the set with those conversions and rules, comparable with the other runs.
"""
import argparse
import json
import shutil
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from benchmark import documents  # noqa: E402
from navisio_parsing.parsers import ocr_sidecars  # noqa: E402
from navisio_parsing.process import process  # noqa: E402
from navisio_parsing.profiles import Memory, file_hash  # noqa: E402

TOOLS = Path(__file__).resolve().parent


def insurer_of(doc: str) -> str:
    """The insurer from the file name of the sets: <insurer>_<product> (axa_valore_azienda -> axa)."""
    return doc.split("_", 1)[0].lower()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--set", required=True, help="known, or a folder of data/inputs (unseen, unseen2 ...)")
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--memory", type=Path, required=True, help="memory folder shared by the documents")
    ap.add_argument("--no-model", action="store_true")
    ap.add_argument("--model", default="gpt-oss:20b")
    ap.add_argument("--samples", type=int, default=2)
    ap.add_argument("--provider", default="ollama", choices=["ollama", "openai"],
                    help="openai = any OpenAI-compatible endpoint (--url), key in the env var NAVISIO_LLM_API_KEY")
    ap.add_argument("--url", default="http://localhost:11434", help="Ollama server, or the endpoint's base URL")
    ap.add_argument("--think", default=None, help="reasoning effort (default medium for Ollama, none for the cloud)")
    ap.add_argument("--share-pages", action=argparse.BooleanOptionalAction, default=None,
                    help="send a few pages of text to the model (default: yes locally, no to the cloud)")
    ap.add_argument("--only", nargs="*", help="only these documents (doc ids)")
    a = ap.parse_args()
    for sub in ("outputs", "rules", "docling/json"):
        (a.out / sub).mkdir(parents=True, exist_ok=True)
    for doc, pdf, carrier, _ in documents(a.set):
        if a.only and doc not in a.only:
            continue
        t0 = time.time()
        print(f"--- {doc}", flush=True)
        out = process(pdf, carrier, a.memory, use_model=not a.no_model, model=a.model, samples=a.samples,
                      provider=a.provider, url=a.url, think=a.think, share_pages=a.share_pages,
                      doc_id=doc, insurer=carrier or insurer_of(doc), log=lambda m: print("   ", m, flush=True))
        pr = out["report"]["process"]
        (a.out / "outputs" / f"{doc}.json").write_text(json.dumps(out, ensure_ascii=False, indent=1))
        (a.out / "rules" / f"{doc}.json").write_text(json.dumps(pr.get("rules", {}).get("overrides", {}),
                                                                ensure_ascii=False, indent=1))
        conv = Memory(a.memory).conversion(file_hash(pdf))
        shutil.copy(conv, a.out / "docling" / "json" / f"{doc}.json")
        for (s, e), f in ocr_sidecars(conv):
            shutil.copy(f, a.out / "docling" / "json" / f"{doc}.ocr_{s}-{e}.json")
        print(f"    {round(time.time() - t0)}s", flush=True)
    subprocess.run([sys.executable, str(TOOLS / "benchmark.py"), "--set", a.set, "--out", str(a.out),
                    "--docling-json", str(a.out / "docling" / "json"), "--rules-dir", str(a.out / "rules")],
                   check=True)


if __name__ == "__main__":
    main()
