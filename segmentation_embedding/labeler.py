"""Clause vectors and topic labels by nearest centroid (pipeline step 03, WP2 slides 9-11).

Each label's centroid is the mean vector of ALL its labelled example clauses; a clause gets the label of the
closest centroid by cosine similarity. Nothing is trained. The model reads the clause text only (no heading,
no document name). Two vector models, the two WP2 kept:
  bge-m3  BAAI/bge-m3, the strongest embedding model, "the first one to try in the full pipeline"
  tfidf   TF-IDF fitted on the example clauses, the reference: as good on new policies, hundreds of times cheaper

Two label sets:
  it      (default) 18 Italian labels with a description each (labels/taxonomy_it.json). Every Italian label
          refines one WP2 label; the prototype is normalise(mean of its examples + its description vector), the
          hybrid declared in advance in WP2, or the description vector alone for a label without examples. An
          example of a WP2 label split in several Italian labels goes to the one whose description is closest.
  wp2     the 11 WP2 labels, centroids of the examples only (the WP2 numbers)
"""
import csv
import hashlib
import json
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent
EXAMPLES = [ROOT / "labels" / "zurich_labelled_v3.csv", ROOT / "labels" / "others_labelled_v3.csv"]
LABELS = ["Coverage", "Extensions", "Exclusions", "Limits_Deductibles", "Definitions", "Duration_cancellation",
          "Claims", "Obligations", "Premium", "Territory", "Other"]
TAXONOMY = ROOT / "labels" / "taxonomy_it.json"
MODELS = {"bge-m3": "BAAI/bge-m3", "tfidf": None}
MAX_TOKENS = 512                     # what the WP2 runs used; longer texts are cut by the model
CACHE = ROOT / "cache"               # BGE-M3 vectors of the example clauses, computed once


def read_labelled(paths):
    """Rows with a label from the labelling sheets (columns id, doc, text, label, ...)."""
    rows = []
    for p in paths:
        with open(p, encoding="utf-8-sig") as f:
            rows += [r for r in csv.DictReader(f) if r["label"].strip()]
    for r in rows:
        r["label"] = r["label"].strip()
        if r["label"] not in LABELS:
            raise ValueError(f"{r['id']}: unknown label {r['label']!r}")
    return rows


def read_taxonomy(path=TAXONOMY):
    """[{label, wp2, description}]: every Italian label refines one WP2 label, every WP2 label is refined."""
    tax = json.loads(Path(path).read_text(encoding="utf-8"))
    names = [t["label"] for t in tax]
    if len(set(names)) != len(names) or not all(t["description"].strip() for t in tax):
        raise ValueError(f"{path}: duplicate label or empty description")
    if {t["wp2"] for t in tax} != set(LABELS):
        raise ValueError(f"{path}: the wp2 labels must be exactly {LABELS}")
    return tax


def l2(X):
    return X / (np.linalg.norm(X, axis=1, keepdims=True) + 1e-9)


class Encoder:
    """Texts -> L2-normalised float32 vectors. fit() only matters for TF-IDF (vocabulary of the examples)."""

    def __init__(self, model):
        if model not in MODELS:
            raise ValueError(f"model {model!r}: choose one of {sorted(MODELS)}")
        self.model, self._st, self._tfidf = model, None, None

    def fit(self, texts):
        if self.model == "tfidf":
            from sklearn.feature_extraction.text import TfidfVectorizer
            self._tfidf = TfidfVectorizer(sublinear_tf=True, ngram_range=(1, 2), min_df=2).fit(texts)
        return self

    def encode(self, texts):
        if self.model == "tfidf":
            return l2(self._tfidf.transform(texts).toarray().astype("float32"))
        if self._st is None:
            try:
                import torch
                from sentence_transformers import SentenceTransformer
            except ImportError as e:
                raise RuntimeError("bge-m3 needs sentence-transformers (pip install -r requirements.txt)") from e
            self._st = SentenceTransformer(MODELS[self.model], model_kwargs={"torch_dtype": torch.float32})
            self._st.max_seq_length = MAX_TOKENS
        return np.asarray(self._st.encode(list(texts), batch_size=8, normalize_embeddings=True,
                                          show_progress_bar=False), dtype="float32")

    def encode_cached(self, texts):
        """encode() with the vectors kept on disk (for the fixed example clauses; TF-IDF is not cached)."""
        if self.model == "tfidf":
            return self.encode(texts)
        key = hashlib.sha256("\x00".join([self.model, str(MAX_TOKENS), *texts]).encode()).hexdigest()[:16]
        path = CACHE / f"{self.model}_{key}.npy"
        if path.exists():
            return np.load(path)
        X = self.encode(texts)
        CACHE.mkdir(exist_ok=True)
        np.save(path, X)
        return X


def centroids(X, y):
    """(label names, L2-normalised mean vector of each label's examples)."""
    y = np.asarray(y)
    names = sorted(set(y))
    return names, l2(np.stack([X[y == c].mean(0) for c in names]))


def prototypes(X, y, D, tax):
    """(Italian label names, prototypes) from examples X with WP2 labels y and description vectors D."""
    y, names = np.asarray(y), [t["label"] for t in tax]
    parent = np.array([t["wp2"] for t in tax])
    sims = np.where(parent[None, :] == y[:, None], X @ D.T, -np.inf)   # only the children of the example's label
    child = sims.argmax(1)
    P = [D[j] + l2(X[child == j].mean(0, keepdims=True))[0] if np.any(child == j) else D[j]
         for j in range(len(tax))]
    return names, l2(np.stack(P))


def predict(X, names, C):
    """Best label, cosine of every label (rows: clauses, columns: names)."""
    S = X @ C.T
    return np.array(names)[S.argmax(1)], S


class Labeler:
    """Prototypes from labelled example clauses (and label descriptions), then label and vector for any text."""

    def __init__(self, model="bge-m3", examples=EXAMPLES, labels="it"):
        if labels not in ("it", "wp2"):
            raise ValueError(f"labels {labels!r}: choose it or wp2")
        rows = read_labelled(examples)
        texts, y = [r["text"] for r in rows], [r["label"] for r in rows]
        self.model, self.labels, self.n_examples = model, labels, len(rows)
        if labels == "wp2":
            self.encoder = Encoder(model).fit(texts)
            self.names, self.C = centroids(self.encoder.encode_cached(texts), y)
            self.wp2 = {n: n for n in self.names}
            return
        tax = read_taxonomy()
        desc = [t["description"] for t in tax]
        self.encoder = Encoder(model).fit(texts + desc)
        self.names, self.C = prototypes(self.encoder.encode_cached(texts), y, self.encoder.encode_cached(desc), tax)
        self.wp2 = {t["label"]: t["wp2"] for t in tax}

    def vectors(self, texts):
        return self.encoder.encode(texts)

    def label(self, X):
        return predict(X, self.names, self.C)
