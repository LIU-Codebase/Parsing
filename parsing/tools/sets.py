"""The PDF sets of the benchmark: `known` (the 5 PDFs of the silver standard, each with its carrier file) and any
folder of input/ (unseen, unseen2 ...: no carrier file, silver pages in parsing/data/silver_new where there are some).
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from navisio_parsing.paths import DATA, INPUT, PDF_DIR  # noqa: E402

D = str(PDF_DIR) + "/"
PDF = {"allianz_periodical4life": "Allianz Periodical4Life.pdf",
       "generali_immagina_adesso": "Generali-Immagina_Adesso-SET_INFORMATIVO-29a54c.pdf",
       "italiana_risparmio": "Italiana Risparmio&Investimento+.pdf",
       "zurich_impresa": "ZURICH-Zurich_Impresa-SET_INFORMATIVO-8435ac.pdf",
       "zurich_salute": "ZURICH-Zurich_Salute-SET_INFORMATIVO-ad05f1.pdf"}
CARRIER = {"allianz_periodical4life": "allianz", "generali_immagina_adesso": "generali",
           "italiana_risparmio": "italiana", "zurich_impresa": "zurich", "zurich_salute": "zurich"}
INPUTS = INPUT


def documents(name: str) -> list[tuple]:
    """(doc, pdf path, carrier or None, gold path or None) for each PDF of the set."""
    if name == "known":
        return [(doc, Path(D + PDF[doc]), carrier, DATA / "silver" / "gold" / f"{doc}.json")
                for doc, carrier in CARRIER.items()]
    folder = INPUTS / name
    if not folder.is_dir():
        raise SystemExit(f"no folder {folder}")
    # the silver standard of the unseen PDFs (parsing/data/silver_new, a few pages each) where there is one
    gold = lambda stem: g if (g := DATA / "silver_new" / "gold" / f"{stem}.json").exists() else None  # noqa: E731
    return [(p.stem, p, None, gold(p.stem)) for p in sorted(folder.glob("*.pdf"))]
