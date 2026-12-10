"""Segment labels chosen by a local language model (gpt-oss via Ollama) instead of the nearest prototype.

    python llm_labeler.py <main.py or embed_auto.py output folder, or a folder of them> [--model gpt-oss:20b]

Why: on the embeddings silver set (silver/README.md, dev, 9 Dec) the nearest prototype gets 0.515 of the
articles/clauses right and gpt-oss:20b 0.657, with the same 18 labels and descriptions. Run after the vectors
(embed_auto.py): BGE-M3 and gpt-oss do not fit together on a 16 GB card, so main.py frees the first one before.

For each segment: definitions and glossary entries get Definizioni from their type; a segment with at least
MIN_CHARS of text gets the label the model picks (enum of the 18 labels) from its heading path, title and text
(first MAX_CHARS characters); any other segment, or a model failure, keeps the prototype's label. Nothing leaves
the machine. The vectors, margins and scores stay those of the prototypes; segment_labels.json gets
label_centroid and label_source (llm, type, centroid), records.jsonl the new segment label, report.json the
counts. The labels of the knowledge base are then the model's.
"""
import argparse
import collections
import json
import time
import urllib.request
from pathlib import Path

from labeler import read_taxonomy

DEFAULT_MODEL = "gpt-oss:20b"
DEFAULT_URL = "http://localhost:11434"
BY_TYPE = {"definition": "Definizioni", "glossary": "Definizioni"}
MIN_CHARS = 20
MAX_CHARS = 3000


def prompt(seg, tax):
    labs = "\n".join(f"- {t['label']}: {t['description']}" for t in tax)
    return (f"Sei un esperto di contratti assicurativi italiani. Assegna a questa parte del contratto l'etichetta "
            f"che ne descrive il tema principale.\n\nEtichette:\n{labs}\n\n"
            f"Titoli in cui si trova: {seg.get('path') or ''}\nTitolo: {seg.get('label') or ''}\n"
            f"Testo:\n{(seg.get('text') or '')[:MAX_CHARS]}\n\nRispondi con l'etichetta.")


class LLMLabeler:
    def __init__(self, model=DEFAULT_MODEL, url=DEFAULT_URL, think="low", timeout=300):
        self.tax = read_taxonomy()
        self.names = [t["label"] for t in self.tax]
        self.wp2 = {t["label"]: t["wp2"] for t in self.tax}
        self.model, self.url, self.think, self.timeout = model, url.rstrip("/"), think, timeout

    def available(self):
        """True when the Ollama server answers and has the model."""
        try:
            with urllib.request.urlopen(f"{self.url}/api/tags", timeout=10) as r:
                return any(m.get("name") == self.model for m in json.loads(r.read()).get("models", []))
        except OSError:
            return False

    def _chat(self, text, think, temperature):
        body = {"model": self.model, "messages": [{"role": "user", "content": text}], "stream": False,
                "format": {"type": "object", "properties": {"label": {"type": "string", "enum": self.names}},
                           "required": ["label"]},
                "think": think, "options": {"temperature": temperature, "num_ctx": 8192}}
        req = urllib.request.Request(f"{self.url}/api/chat", data=json.dumps(body).encode(),
                                     headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=self.timeout) as r:
            return json.loads(r.read())["message"].get("content") or ""

    def ask(self, seg):
        """The model's label for one segment, or None. An empty or broken answer is retried once with more thinking."""
        for think, temperature in ((self.think, 0), ("medium", 0.2)):
            try:
                label = json.loads(self._chat(prompt(seg, self.tax), think, temperature)).get("label")
            except (OSError, ValueError, KeyError):
                continue
            if label in self.names:
                return label
        return None

    def relabel(self, segments, seg_labels, records):
        """New label per segment (in place); returns the counts by source."""
        by_id = {s["id"]: s for s in segments}
        source = collections.Counter()
        for sl in seg_labels:
            seg = by_id.get(sl["id"], {})
            sl.setdefault("label_centroid", sl["label"])
            label, src = None, "centroid"
            if seg.get("type") in BY_TYPE:
                label, src = BY_TYPE[seg["type"]], "type"
            elif len((seg.get("text") or "").strip()) >= MIN_CHARS:
                label = self.ask(seg)
                src = "llm" if label else "centroid"
            label = label or sl["label_centroid"]
            sl["label"], sl["label_wp2"] = label, self.wp2[label]
            sl["label_source"] = src
            source[src] += 1
        new = {sl["id"]: sl for sl in seg_labels}
        for r in records:                     # a chunk carries its segment's label
            sl = new.get(r["logical_segment_id"])
            if sl:
                r.setdefault("label_centroid", r["label"])
                if sl["label_source"] == "centroid":
                    r["label"] = r["label_centroid"]; r["label_wp2"] = self.wp2.get(r["label"], r.get("label_wp2"))
                else:
                    r["label"], r["label_wp2"] = sl["label"], sl["label_wp2"]
                r["segment_label"] = sl["label"]
        return source


def relabel_folder(folder, llm):
    """Relabel one output folder in place (its embedding/ files); returns its report."""
    folder = Path(folder)
    emb = folder / "embedding" if (folder / "embedding").is_dir() else folder
    seg_dir = folder / "segmentation" if (folder / "segmentation").is_dir() else folder
    t0 = time.time()
    segments = json.loads((seg_dir / "segments.json").read_text(encoding="utf-8"))
    seg_labels = json.loads((emb / "segment_labels.json").read_text(encoding="utf-8"))
    records = [json.loads(line) for line in (emb / "records.jsonl").read_text(encoding="utf-8").splitlines() if line]
    report = json.loads((emb / "report.json").read_text(encoding="utf-8"))
    source = llm.relabel(segments, seg_labels, records)
    report.update(label_model=llm.model, label_source=dict(source), label_seconds=round(time.time() - t0, 1),
                  segment_labels=dict(collections.Counter(s["label"] for s in seg_labels).most_common()))
    (emb / "segment_labels.json").write_text(json.dumps(seg_labels, ensure_ascii=False, indent=2), encoding="utf-8")
    (emb / "records.jsonl").write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in records), encoding="utf-8")
    (emb / "report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    return report


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("folder", type=Path)
    ap.add_argument("--model", default=DEFAULT_MODEL)
    ap.add_argument("--url", default=DEFAULT_URL)
    a = ap.parse_args()
    llm = LLMLabeler(a.model, a.url)
    if not llm.available():
        raise SystemExit(f"Ollama at {a.url} has no model {a.model}")
    folders = [a.folder] if any((a.folder / d / "segment_labels.json").exists() for d in ("", "embedding")) else \
        sorted(p.parent.parent if p.parent.name == "embedding" else p.parent for p in a.folder.glob("*/**/segment_labels.json"))
    for f in folders:
        r = relabel_folder(f, llm)
        print(f"{f.name}: {r['label_source']} in {r['label_seconds']} s")


if __name__ == "__main__":
    main()
