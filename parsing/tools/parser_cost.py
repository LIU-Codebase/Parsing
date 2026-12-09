"""Resource cost of the parsing step alone: seconds per page, peak RAM, peak GPU memory.

    .venv/bin/python code/tools/parser_cost.py pymupdf doc1.pdf doc2.pdf ...
    .venv/bin/python code/tools/parser_cost.py docling doc1.pdf ...       (CUDA_VISIBLE_DEVICES= for CPU only)
    parsers: pymupdf | docling | docling-ocr | docling-auto (OCR only on the pages that need it)

Each PDF runs in a fresh process (cold start included, as in a batch job) while nvidia-smi is polled for that
process's GPU memory. Prints one JSON line per PDF. With SAVE_JSON_DIR set, the Docling conversion is
also saved there as <pdf stem>.json (SAVE_JSON_NAME overrides the name for a single PDF).
"""
import json
import os
import resource
import subprocess
import sys
import threading
import time
from pathlib import Path

CODE = str(Path(__file__).resolve().parent.parent)    # code/: where the worker imports navisio_parsing from

WORKER = r"""
import sys, time
parser, pdf = sys.argv[1], sys.argv[2]
t0 = time.time()
if parser == "pymupdf":
    from navisio_parsing.parsers import parse_pymupdf
    doc = parse_pymupdf(pdf, min_text_share=0.9)
    pages = len(doc.pages)
else:
    import os
    from pathlib import Path
    from navisio_parsing.parsers import convert_pdf, save_conversion
    ocr = {"docling-ocr": True, "docling-auto": "auto"}.get(parser, False)
    d, parts = convert_pdf(pdf, ocr, os.environ.get("OCR_ENGINE", "rapidocr"))
    pages = len(d.pages)
    if os.environ.get("SAVE_JSON_DIR"):        # keep the conversion: the rules can then run on the JSON
        out = Path(os.environ["SAVE_JSON_DIR"]) / os.environ.get("SAVE_JSON_NAME", Path(pdf).stem + ".json")
        save_conversion(d, parts, out)         # OCR pages of "auto" next to it as <stem>.ocr_<a>-<b>.json
t1 = time.time()
print(f"{pages} {t1 - t0:.2f}")
"""


def gpu_peak(pid, stop, out):
    peak = 0
    while not stop.is_set():
        try:
            q = subprocess.run(["nvidia-smi", "--query-compute-apps=pid,used_memory", "--format=csv,noheader,nounits"],
                               capture_output=True, text=True, timeout=5).stdout
            for line in q.splitlines():
                p, mem = [x.strip() for x in line.split(",")]
                if int(p) == pid:
                    peak = max(peak, int(mem))
        except Exception:
            pass
        time.sleep(0.2)
    out.append(peak)


def measure(parser: str, pdf: str, save_json: Path | None = None) -> dict:
    """Parse one PDF in a fresh process and return its cost; save_json keeps the Docling conversion."""
    t0 = time.time()
    env = {**os.environ, "PYTHONPATH": os.pathsep.join(filter(None, [CODE, os.environ.get("PYTHONPATH")]))}
    if save_json:
        env.update(SAVE_JSON_DIR=str(save_json.parent), SAVE_JSON_NAME=save_json.name)
    proc = subprocess.Popen([sys.executable, "-c", WORKER, parser, str(pdf)], stdout=subprocess.PIPE,
                            stderr=subprocess.DEVNULL, text=True, env=env)
    stop, peak = threading.Event(), []
    th = threading.Thread(target=gpu_peak, args=(proc.pid, stop, peak))
    th.start()
    out, _ = proc.communicate()
    wall = time.time() - t0
    stop.set()
    th.join()
    pages, parse_s = out.strip().splitlines()[-1].split()   # libraries may print to stdout first
    rss = resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss // 1024   # MB, max over children so far
    return {"parser": parser, "pdf": Path(pdf).name, "pages": int(pages), "wall_s": round(wall, 1),
            "parse_s": float(parse_s), "s_per_page": round(wall / int(pages), 3), "peak_ram_mb_max_so_far": rss,
            "peak_gpu_mb": peak[0]}


def main():
    parser, pdfs = sys.argv[1], sys.argv[2:]
    for pdf in pdfs:
        print(json.dumps(measure(parser, pdf)), flush=True)


if __name__ == "__main__":
    main()
