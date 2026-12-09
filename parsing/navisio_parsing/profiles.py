"""Memory of the documents already processed (pipeline steps 1 and 8).

Step 1, signature: the same file (sha256) with the same rules gives the same output, so its output is kept in a
cache and returned as is. A new edition of a known document is a different file with the same layout: its
fingerprint (the running headers and footers with digits masked, and the body font) is close to the stored one,
so the rules accepted for that document are tried first as versions, and the model is asked only when none of
them is accepted.

Step 8, learning: every document leaves a profile (fingerprint, the overrides chosen, the quality state). The
profiles are the candidate versions of later documents; each one counts how often it was accepted when reused
(wins) or rejected (losses), and similar profiles are tried in order of similarity and win rate. The settings
changed most often by accepted versions are given to the model as a hint.

Layout of the memory folder:
  profiles/<doc_id>.json   one profile per document
  cache/<sha256>.json      the output of a file, with the rules hash it was made with
  conversions/<sha256>.json (+ .ocr_<a>-<b>.json)   Docling conversions, made once per file
"""
from __future__ import annotations

import hashlib
import json
import re
import time
from collections import Counter
from pathlib import Path

import pymupdf

from .config import CONFIG_DIR

MEMORY_DIR = Path(__file__).resolve().parents[1] / "output" / "memory"      # parsing/output/memory
BAND = 0.08            # share of the page height at the top and bottom where running headers and footers sit
HISTORY = 10           # earlier versions kept in a profile
MIN_PAGES = 3          # a margin line is part of the layout when it repeats on at least this many pages


def file_hash(pdf: str | Path) -> str:
    h = hashlib.sha256()
    with open(pdf, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def rules_hash(carrier: str | None, config_dir: Path | None = None) -> str:
    """The rules a cached output was made with: common.yaml, the carrier file and the code of this package."""
    cdir = Path(config_dir) if config_dir else CONFIG_DIR
    h = hashlib.sha256((cdir / "common.yaml").read_bytes())
    for f in sorted(Path(__file__).parent.glob("*.py")):
        h.update(f.read_bytes())
    if carrier and (f := cdir / "carriers" / f"{carrier}.yaml").exists():
        h.update(f.read_bytes())
    return h.hexdigest()[:16]


def fingerprint(pdf: str | Path) -> list[str]:
    """The layout of a document: margin lines repeated on MIN_PAGES pages (digits masked, lowercase; "m:") and
    the most common body font with its size ("f:"). The text of the conditions is not part of it, so a new
    edition keeps the fingerprint of the old one."""
    margins, fonts = Counter(), Counter()
    with pymupdf.open(pdf) as doc:
        for page in doc:
            h = page.rect.height or 1
            seen = set()
            for b in page.get_text("dict")["blocks"]:
                for line in b.get("lines", []):
                    text = "".join(s["text"] for s in line["spans"]).strip()
                    if not text:
                        continue
                    y0, y1 = line["bbox"][1], line["bbox"][3]
                    if y1 < BAND * h or y0 > (1 - BAND) * h:
                        key = re.sub(r"\d+", "#", re.sub(r"\s+", " ", text.lower()))[:80]
                        if re.search(r"[a-zà-ú]{3}", key):
                            seen.add(key)
                    else:
                        for s in line["spans"]:
                            fonts[(re.sub(r"^[A-Z]{6}\+", "", s["font"]), round(s["size"]))] += len(s["text"])
            margins.update(seen)
    out = sorted(f"m:{k}" for k, n in margins.items() if n >= MIN_PAGES)
    if fonts:
        (font, size), _ = fonts.most_common(1)[0]
        out.append(f"f:{font}@{size}")
    return out


def similarity(a: list[str], b: list[str], df: Counter | None = None) -> float:
    """Weighted Jaccard of two fingerprints: each entry weighs 1 / the number of stored documents that have it, so
    lines every insurer prints ("pagina # di #") count little. 0 without a margin line in common (the body font
    alone is shared by many documents)."""
    a, b = set(a), set(b)
    if not any(x.startswith("m:") for x in a & b):
        return 0.0
    w = lambda x: 1 / max(1, (df or {}).get(x, 1))   # noqa: E731
    return round(sum(map(w, a & b)) / sum(map(w, a | b)), 3)


def _keys(d: dict, prefix: str = "") -> list[str]:
    """Dotted keys of an overrides fragment: {"headings": {"patterns": [..]}} -> ["headings.patterns"]."""
    out = []
    for k, v in d.items():
        k = k.rstrip("!")
        if isinstance(v, dict) and v:
            out += _keys(v, f"{prefix}{k}.")
        else:
            out.append(prefix + k)
    return out


class Memory:
    def __init__(self, folder: str | Path | None = None):
        self.dir = Path(folder) if folder else MEMORY_DIR
        self.profiles = {}
        for f in sorted((self.dir / "profiles").glob("*.json")):
            p = json.loads(f.read_text(encoding="utf-8"))
            self.profiles[p["doc_id"]] = p

    # step 1: same file
    def cached(self, sha: str, rules: str) -> dict | None:
        f = self.dir / "cache" / f"{sha}.json"
        if f.exists():
            c = json.loads(f.read_text(encoding="utf-8"))
            if c.get("rules_hash") == rules:
                return c["output"]
        return None

    def store_output(self, sha: str, rules: str, output: dict):
        f = self.dir / "cache" / f"{sha}.json"
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(json.dumps({"rules_hash": rules, "output": output}, ensure_ascii=False), encoding="utf-8")

    def conversion(self, sha: str) -> Path:
        return self.dir / "conversions" / f"{sha}.json"

    # step 1: same layout, and step 8: what was learnt
    def similar(self, fp: list[str], min_similarity: float = 0.10, exclude: str | None = None,
                k: int = 3) -> list[tuple[float, dict]]:
        """Profiles whose layout is close to fp and whose overrides change something, best first: similarity,
        then the share of reuses where they were accepted (a profile never reused counts as 0.5).
        min_similarity 0.10: on 27 PDFs of 20 insurers, documents of different insurers stay below 0.05, products
        of the same insurer reach 0.1-0.25, a new edition of the same document is near 1."""
        others = [p for p in self.profiles.values() if p["doc_id"] != exclude]
        df = Counter(x for p in others for x in set(p.get("fingerprint", [])))
        df.update(set(fp))
        out = []
        for p in others:
            if not p.get("overrides"):
                continue
            s = similarity(fp, p.get("fingerprint", []), df)
            if s >= min_similarity:
                out.append((s, p))
        rate = lambda p: (p.get("wins", 0) + 1) / (p.get("wins", 0) + p.get("losses", 0) + 2)   # noqa: E731
        return sorted(out, key=lambda sp: (-sp[0], -rate(sp[1])))[:k]

    def key_stats(self, top: int = 8) -> list[tuple[str, int]]:
        """The settings changed most often by the accepted versions of all documents."""
        c = Counter(k for p in self.profiles.values() if p.get("overrides") and p.get("state") != "failed"
                    for k in set(_keys(p["overrides"])))
        return c.most_common(top)

    def hint(self) -> str:
        stats = self.key_stats()
        if not stats:
            return ""
        return ("In earlier documents the versions the code accepted most often changed: "
                + ", ".join(f"{k} ({n})" for k, n in stats) + ".")

    def remember(self, doc_id: str, sha: str, fp: list[str], overrides: dict, source: str, state: str | None,
                 reused: list[tuple[str, bool]] = (), insurer: str | None = None, gain: float | None = None):
        """Store the profile of a document; reused: (profile doc_id, accepted) of the profiles tried on it.
        The document's own stored version is always among the versions tried (process.py), so what is stored here
        won against it: it is replaced only by a better one. history keeps the earlier versions, newest last."""
        for other, accepted in reused:
            if other in self.profiles and other != doc_id:
                p = self.profiles[other]
                p["wins" if accepted else "losses"] = p.get("wins" if accepted else "losses", 0) + 1
                self._write(p)
        old = self.profiles.get(doc_id, {})
        history = old.get("history", [])
        if old and old.get("overrides") != overrides:
            history = (history + [{k: old.get(k) for k in ("date", "source", "overrides", "gain", "state")}])[-HISTORY:]
        p = {"doc_id": doc_id, "insurer": insurer or old.get("insurer"), "sha256": sha, "fingerprint": fp,
             "overrides": overrides, "source": source, "gain": gain, "state": state, "date": time.strftime("%Y-%m-%d"),
             "wins": old.get("wins", 0), "losses": old.get("losses", 0), "history": history}
        self.profiles[doc_id] = p
        self._write(p)

    def _write(self, p: dict):
        f = self.dir / "profiles" / f"{p['doc_id']}.json"
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(json.dumps(p, ensure_ascii=False, indent=1), encoding="utf-8")
