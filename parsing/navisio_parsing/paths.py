"""Folders of the parsing step: parsing/ (this package, config, schema, tests, tools), parsing/data/ (test samples;
the silver and gold sets are in branch main) and parsing/output/ (everything the parsing code writes: memory,
cache, conversions; ignored by git). The PDFs to parse go in input/ at the repository root (ignored by git)."""
import os
from pathlib import Path

CODE = Path(__file__).resolve().parent.parent
REPO = CODE.parent
DATA = CODE / "data"
OUTPUT = CODE / "output"
INPUT = REPO / "input"
# results of the current work package (benchmark, Docling conversions, costs); output/wp2 keeps the WP2 results
RUN = OUTPUT / "wp3"
# folder of the input PDFs (the 5 benchmark PDFs included): input/ unless NAVISIO_PDF_DIR says otherwise
PDF_DIR = Path(os.environ.get("NAVISIO_PDF_DIR", INPUT))
