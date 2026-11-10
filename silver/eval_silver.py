import json, sys, re
from pathlib import Path
import pymupdf
from navisio_parsing.evaluate import evaluate
sys.path.insert(0, str(Path(__file__).parent))
from silver_tools import PDF, D  # noqa: E402
DOCS = list(PDF)
SYSTEMS = {"pymupdf/rules": "out/products", "pymupdf/hybrid": "out/products_hybrid",
           "docling/rules": "out/products_docling", "docling/hybrid": "out/products_docling_hybrid"}
KEYS = ["block_f1", "type_accuracy", "heading_f1", "definition_f1", "term_accuracy", "order_kendall_tau", "text_similarity", "table_cell_accuracy"]

# gold sanity: every gold text must be in the page text layer (whitespace ignored)
for d in DOCS:
    g = json.load(open(f"silver/gold/{d}.json"))
    doc = pymupdf.open(D + PDF[d])
    raw = {p: re.sub(r"\s+", "", doc[p - 1].get_text()) for p in {q["page"] for b in g["blocks"] for q in b["prov"]}}
    allraw = "".join(raw.values())
    bad = [b for b in g["blocks"] if b["type"] != "table" and re.sub(r"\s+", "", b["text"]) not in allraw]
    if bad: print("NOT VERBATIM", d, [b["text"][:50] for b in bad][:3])

rows = []
for sysname, folder in SYSTEMS.items():
    for d in DOCS:
        p = Path(folder) / f"{d}.json"
        if not p.exists():
            continue
        r = evaluate(json.load(open(p)), json.load(open(f"silver/gold/{d}.json")))
        rows.append({"system": sysname, "doc": d, **{k: r.get(k) for k in KEYS}, "gold": r["gold_blocks"], "pred": r["pred_blocks"]})
json.dump(rows, open("silver/results.json", "w"), indent=1)
fmt = lambda v: "  -  " if v is None else f"{v:.3f}"
print(f"{'system':16} {'doc':26} " + " ".join(f"{k[:9]:>9}" for k in KEYS))
for r in rows:
    print(f"{r['system']:16} {r['doc']:26} " + " ".join(f"{fmt(r[k]):>9}" for k in KEYS))
# macro average per system
print()
for sysname in SYSTEMS:
    rs = [r for r in rows if r["system"] == sysname]
    if len(rs) < len(DOCS): continue
    avg = {k: (sum(r[k] for r in rs if r[k] is not None) / max(1, sum(r[k] is not None for r in rs))) for k in KEYS}
    print(f"{sysname:16} {'MEDIA (5 PDF)':26} " + " ".join(f"{fmt(avg[k]):>9}" for k in KEYS))
