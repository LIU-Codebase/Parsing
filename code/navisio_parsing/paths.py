"""Folders of the repository: code/ (this package, config, schema, tests, tools), data/ (inputs and gold
sets) and output/ (everything the code writes). The PDFs to parse go in data/inputs/ (ignored by git)."""
import os
from pathlib import Path

CODE = Path(__file__).resolve().parent.parent
REPO = CODE.parent
DATA = REPO / "data"
OUTPUT = REPO / "output"
# folder of the input PDFs (the 5 benchmark PDFs included): data/inputs unless NAVISIO_PDF_DIR says otherwise
PDF_DIR = Path(os.environ.get("NAVISIO_PDF_DIR", DATA / "inputs"))
