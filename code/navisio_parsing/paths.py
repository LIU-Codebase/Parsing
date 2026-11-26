"""Folders of the repository: code/ (this package, config, schema, tests, tools), data/ (inputs and gold
sets) and output/ (everything the code writes). The 5 PDFs of the benchmark live outside the repository."""
import os
from pathlib import Path

CODE = Path(__file__).resolve().parent.parent
REPO = CODE.parent
DATA = REPO / "data"
OUTPUT = REPO / "output"
# folder of the 5 benchmark PDFs: next to the repository unless NAVISIO_PDF_DIR says otherwise
PDF_DIR = Path(os.environ.get("NAVISIO_PDF_DIR", REPO.parent / "Products_polito" / "Products_polito"))
