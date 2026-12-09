"""write_labels.py <doc> < lines "id Primary [Secondary]": writes silver/labels/<doc>.json (merging)."""
import json, sys
from pathlib import Path
doc = sys.argv[1]; f = Path(__file__).parent / "labels" / f"{doc}.json"
cur = json.loads(f.read_text(encoding="utf-8")) if f.exists() else {}
for line in sys.stdin:
    p = line.split()
    if p and not p[0].startswith("#"):
        cur[p[0]] = p[1:]
f.write_text(json.dumps(cur, ensure_ascii=False, indent=1), encoding="utf-8")
