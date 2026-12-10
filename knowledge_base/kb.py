"""Local knowledge base of the policy conditions (step 04, demo): two SQLite files, no server.

    python kb.py build <pipeline out dir> [--db db/] [--reset]
    python kb.py search "franchigia furto" [--insurer zurich] [--label Limiti_Franchigie] [--type article] [-k 5]
    python kb.py stats

db/kb.sqlite       the structure: insurers -> documents -> segments, each segment with its position in the PDF
                   (page and bbox of every parser block it is made of)
db/vectors.sqlite  labels and embeddings: one row per retrieval chunk (vector, label, scores), one label per
                   segment, and the model that made the vectors

The two files are linked by the segment id (and the document id). The input is the output folder of
main.py: one folder per document with document.json, segmentation/ and embedding/.
Adding a document again replaces its rows. A search embeds the query with the same model as the stored vectors,
compares it with every chunk vector (one matrix product), keeps the best chunk of each segment, and returns the
segments with their document, insurer, label, pages and boxes.
"""
import argparse
import json
import sqlite3
import sys
import time
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent
EMBEDDINGS = ROOT.parent / "embeddings"     # labeler.py: the query must be embedded like the chunks
INSURERS = json.loads((ROOT / "insurers.json").read_text(encoding="utf-8"))
DB = ROOT / "db"

KB_SCHEMA = """
CREATE TABLE IF NOT EXISTS insurers (
    id    INTEGER PRIMARY KEY,
    slug  TEXT NOT NULL UNIQUE,
    name  TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS documents (
    id                  TEXT PRIMARY KEY,          -- the parser's doc_id (sha256 of the PDF)
    name                TEXT NOT NULL,
    insurer_id          INTEGER NOT NULL REFERENCES insurers(id),
    parser              TEXT,
    n_pages             INTEGER,
    state               TEXT,                      -- worst of segmentation and embedding: safe/uncertain/failed
    segmentation_state  TEXT,
    parsing_state       TEXT,
    profile             TEXT,
    reasons             TEXT,
    n_segments          INTEGER,
    added_at            TEXT
);
CREATE TABLE IF NOT EXISTS segments (
    id          TEXT PRIMARY KEY,
    document_id TEXT NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
    parent_id   TEXT,
    seq         INTEGER NOT NULL,                  -- reading order in the document
    type        TEXT,
    role        TEXT,
    level       INTEGER,
    number      TEXT,
    title       TEXT,
    path        TEXT,                              -- chain of titles, " > "
    text        TEXT,
    term        TEXT,                              -- definitions
    page_start  INTEGER,
    page_end    INTEGER,
    review      TEXT,                              -- JSON list: why a person should check it
    flags       TEXT                               -- JSON list
);
CREATE TABLE IF NOT EXISTS positions (
    segment_id  TEXT NOT NULL REFERENCES segments(id) ON DELETE CASCADE,
    block_id    TEXT NOT NULL,
    heading     INTEGER NOT NULL,                  -- 1 for a heading block
    page        INTEGER NOT NULL,
    x0 REAL, y0 REAL, x1 REAL, y1 REAL
);
CREATE INDEX IF NOT EXISTS segments_document ON segments(document_id, seq);
CREATE INDEX IF NOT EXISTS positions_segment ON positions(segment_id);
CREATE INDEX IF NOT EXISTS documents_insurer ON documents(insurer_id);
"""

VECTORS_SCHEMA = """
CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT);
CREATE TABLE IF NOT EXISTS chunks (
    id          INTEGER PRIMARY KEY,
    chunk_id    TEXT NOT NULL UNIQUE,
    segment_id  TEXT NOT NULL,                     -- kb.sqlite segments.id
    document_id TEXT NOT NULL,                     -- kb.sqlite documents.id
    text        TEXT NOT NULL,                     -- the embedded text
    label       TEXT,
    label_wp2   TEXT,
    margin      REAL,
    scores      TEXT,                              -- JSON: top 3 labels with cosine
    vector      BLOB NOT NULL                      -- float32, L2-normalised
);
CREATE TABLE IF NOT EXISTS segment_labels (
    segment_id  TEXT PRIMARY KEY,
    document_id TEXT NOT NULL,
    label       TEXT,
    label_wp2   TEXT,
    margin      REAL,
    scores      TEXT,
    n_chunks    INTEGER
);
CREATE INDEX IF NOT EXISTS chunks_document ON chunks(document_id);
CREATE INDEX IF NOT EXISTS labels_document ON segment_labels(document_id);
"""


def insurer_slug(name, carrier):
    """The parser's carrier, else the first word of the document name (files are named insurer_product)."""
    return (carrier or name.split("_")[0]).lower()


def _connect(path, schema):
    con = sqlite3.connect(path)
    con.execute("PRAGMA foreign_keys = ON")
    con.executescript(schema)
    return con


def _load(folder, name):
    return json.loads((folder / name).read_text(encoding="utf-8"))


class KnowledgeBase:
    def __init__(self, db_dir=DB):
        self.dir = Path(db_dir)
        self.dir.mkdir(parents=True, exist_ok=True)
        self.kb = _connect(self.dir / "kb.sqlite", KB_SCHEMA)
        self.vec = _connect(self.dir / "vectors.sqlite", VECTORS_SCHEMA)
        self._matrix = None                             # chunk vectors in memory, loaded at the first search
        self._encoder = None

    def close(self):
        self.kb.close()
        self.vec.close()

    # ---- writing -------------------------------------------------------------------------------------------
    def meta(self):
        return dict(self.vec.execute("SELECT key, value FROM meta"))

    def add_document(self, folder):
        """Add (or replace) one document from a pipeline output folder. Returns its id."""
        folder = Path(folder)
        doc = _load(folder, "document.json")
        seg_dir, emb_dir = folder / "segmentation", folder / "embedding"
        segments, seg_report = _load(seg_dir, "segments.json"), _load(seg_dir, "report.json")
        doc_id, name = doc["doc_id"], folder.name
        self.delete_document(doc_id)
        slug = insurer_slug(name, doc.get("carrier"))
        with self.kb:
            self.kb.execute("INSERT OR IGNORE INTO insurers(slug, name) VALUES (?, ?)",
                            (slug, INSURERS.get(slug, slug.capitalize())))
            insurer_id = self.kb.execute("SELECT id FROM insurers WHERE slug = ?", (slug,)).fetchone()[0]
            self.kb.execute("INSERT INTO documents VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                            (doc_id, name, insurer_id, doc.get("parser"), doc.get("n_pages"), doc["state"],
                             seg_report["state"], seg_report.get("parsing_state"), seg_report.get("profile"),
                             "; ".join(seg_report.get("reasons", [])), len(segments),
                             time.strftime("%Y-%m-%d %H:%M:%S")))
            self.kb.executemany("INSERT INTO segments VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", [
                (s["id"], doc_id, s.get("parent"), i, s.get("type"), s.get("role"), s.get("level"),
                 None if s.get("number") is None else str(s["number"]), s.get("label"), s.get("path"),
                 s.get("text"), s.get("term"), min(s["pages"]) if s.get("pages") else None,
                 max(s["pages"]) if s.get("pages") else None, json.dumps(s.get("review", []), ensure_ascii=False),
                 json.dumps(s.get("flags", []), ensure_ascii=False)) for i, s in enumerate(segments)])
            self.kb.executemany("INSERT INTO positions VALUES (?, ?, ?, ?, ?, ?, ?, ?)", [
                (s["id"], p["block_id"], int(p["block_id"] in set(s.get("heading_block_ids", []))), pr["page"],
                 *pr["bbox"]) for s in segments for p in s.get("provenance", []) for pr in p.get("prov", [])])
        if (emb_dir / "records.jsonl").exists():
            self._add_vectors(doc_id, emb_dir)
        self._matrix = None
        return doc_id

    def _add_vectors(self, doc_id, emb_dir):
        report = _load(emb_dir, "report.json")
        X = np.load(emb_dir / "vectors.npy").astype("float32")
        records = [json.loads(x) for x in (emb_dir / "records.jsonl").read_text(encoding="utf-8").splitlines()]
        seg_labels = _load(emb_dir, "segment_labels.json")
        stored = self.meta()
        here = dict(model=report["model"], labels=report.get("labels", "wp2"), dimensions=str(X.shape[1]))
        if stored and {k: stored.get(k) for k in here} != here:
            raise ValueError(f"vectors of {doc_id} made with {here}, the knowledge base has {stored}: "
                             "rebuild with --reset or embed again with the same model")
        dumps = lambda v: json.dumps(v, ensure_ascii=False)
        with self.vec:
            self.vec.executemany("INSERT OR REPLACE INTO meta VALUES (?, ?)", here.items())
            self.vec.executemany(
                "INSERT INTO chunks(chunk_id, segment_id, document_id, text, label, label_wp2, margin, scores, vector)"
                " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                [(r["chunk_id"], r["logical_segment_id"], doc_id, r["text"], r["label"], r.get("label_wp2"),
                  r["margin"], dumps(r["scores"]), X[r["row"]].tobytes()) for r in records])
            self.vec.executemany("INSERT INTO segment_labels VALUES (?, ?, ?, ?, ?, ?, ?)", [
                (s["id"], doc_id, s["label"], s.get("label_wp2"), s["margin"], dumps(s["scores"]), s["chunks"])
                for s in seg_labels])

    def delete_document(self, doc_id):
        with self.kb:
            self.kb.execute("DELETE FROM documents WHERE id = ?", (doc_id,))   # segments, positions by cascade
            self.kb.execute("DELETE FROM insurers WHERE id NOT IN (SELECT insurer_id FROM documents)")
        with self.vec:
            self.vec.execute("DELETE FROM chunks WHERE document_id = ?", (doc_id,))
            self.vec.execute("DELETE FROM segment_labels WHERE document_id = ?", (doc_id,))
        self._matrix = None

    # ---- reading -------------------------------------------------------------------------------------------
    def _load_matrix(self):
        rows = self.vec.execute("SELECT id, segment_id, vector FROM chunks ORDER BY id").fetchall()
        dim = int(self.meta().get("dimensions", 0))
        X = np.frombuffer(b"".join(r[2] for r in rows), dtype="float32").reshape(len(rows), dim)
        self._matrix = (X, np.array([r[1] for r in rows]), np.array([r[0] for r in rows]))

    def _embed(self, texts):
        if self._encoder is None:
            sys.path.insert(0, str(EMBEDDINGS))
            from labeler import Labeler                  # same model and label set as the stored vectors
            m = self.meta()
            self._encoder = Labeler(m["model"], labels=m["labels"])
        return self._encoder.vectors(texts)

    def search(self, query, k=5, insurer=None, document=None, label=None, type=None, demote=()):
        """The k segments closest to the query (best chunk per segment), with document, insurer, label and position.
        demote: segment types ranked after all the others (e.g. preamble, definition): they fill the k places
        only when the other types do not."""
        if self._matrix is None:
            self._load_matrix()
        X, seg_of, chunk_of = self._matrix
        if not len(X):
            return []
        keep = np.ones(len(X), bool)
        filters = []                                     # SQL filters on the structure and the labels
        if insurer or document or type:
            where, args = [], []
            if insurer:
                where.append("(i.slug = ? OR lower(i.name) = lower(?))"); args += [insurer, insurer]
            if document:
                where.append("(d.name = ? OR d.id = ?)"); args += [document, document]
            if type:
                where.append("s.type = ?"); args.append(type)
            filters.append({r[0] for r in self.kb.execute(
                "SELECT s.id FROM segments s JOIN documents d ON d.id = s.document_id "
                "JOIN insurers i ON i.id = d.insurer_id WHERE " + " AND ".join(where), args)})
        if label:
            filters.append({r[0] for r in self.vec.execute(
                "SELECT segment_id FROM segment_labels WHERE label = ? OR label_wp2 = ?", (label, label))})
        for ids in filters:
            keep &= np.isin(seg_of, list(ids))
        idx = np.where(keep)[0]
        if not len(idx):
            return []
        sims = X[idx] @ self._embed([query])[0]
        low = {r[0] for r in self.kb.execute(
            f"SELECT id FROM segments WHERE type IN ({','.join('?' * len(demote))})", list(demote))} if demote else set()
        best, later = {}, {}                             # segment -> (cosine, chunk id); later = demoted types
        for j in np.argsort(-sims):
            sid = seg_of[idx[j]]
            into = later if sid in low else best
            if sid not in best and sid not in later:
                into[sid] = (float(sims[j]), int(chunk_of[idx[j]]))
                if len(best) == k:
                    break
        best.update(list(later.items())[:k - len(best)])
        return [self.segment(sid, score=score, chunk_id=c) for sid, (score, c) in best.items()]

    def segment(self, segment_id, score=None, chunk_id=None):
        """One segment with its document, insurer, label and position (page and bbox of each block)."""
        cur = self.kb.execute(
            "SELECT s.id, s.type, s.number, s.title, s.path, s.text, s.page_start, s.page_end, s.review, "
            "d.id, d.name, d.state, i.name FROM segments s JOIN documents d ON d.id = s.document_id "
            "JOIN insurers i ON i.id = d.insurer_id WHERE s.id = ?", (segment_id,))
        r = cur.fetchone()
        if r is None:
            return None
        out = dict(segment_id=r[0], type=r[1], number=r[2], title=r[3], path=r[4], text=r[5], pages=[r[6], r[7]],
                   review=json.loads(r[8]), document_id=r[9], document=r[10], document_state=r[11], insurer=r[12],
                   positions=[dict(block_id=b, heading=bool(h), page=p, bbox=[x0, y0, x1, y1])
                              for b, h, p, x0, y0, x1, y1 in self.kb.execute(
                                  "SELECT block_id, heading, page, x0, y0, x1, y1 FROM positions WHERE segment_id = ?",
                                  (segment_id,))])
        lab = self.vec.execute("SELECT label, label_wp2, margin, scores FROM segment_labels WHERE segment_id = ?",
                               (segment_id,)).fetchone()
        if lab:
            out.update(label=lab[0], label_wp2=lab[1], label_margin=lab[2], label_scores=json.loads(lab[3]))
        if score is not None:
            out["score"] = round(score, 4)
            out["chunk"] = self.vec.execute("SELECT text FROM chunks WHERE id = ?", (chunk_id,)).fetchone()[0]
        return out

    def documents(self, insurer=None):
        q = ("SELECT d.id, d.name, i.name, d.n_pages, d.state, d.n_segments FROM documents d "
             "JOIN insurers i ON i.id = d.insurer_id")
        rows = self.kb.execute(q + " WHERE i.slug = ? ORDER BY d.name" if insurer else q + " ORDER BY i.name, d.name",
                               (insurer,) if insurer else ())
        return [dict(id=a, name=b, insurer=c, pages=n, state=s, segments=g) for a, b, c, n, s, g in rows]

    def segments_of(self, document):
        """Segments of a document (name or id) in reading order: id, type, number, title, pages."""
        return [dict(id=a, type=b, number=c, title=d, pages=[e, f]) for a, b, c, d, e, f in self.kb.execute(
            "SELECT s.id, s.type, s.number, s.title, s.page_start, s.page_end FROM segments s "
            "JOIN documents d ON d.id = s.document_id WHERE d.name = ? OR d.id = ? ORDER BY s.seq",
            (document, document))]

    def stats(self):
        one = lambda con, q: con.execute(q).fetchone()[0]
        return dict(insurers=one(self.kb, "SELECT count(*) FROM insurers"),
                    documents=one(self.kb, "SELECT count(*) FROM documents"),
                    segments=one(self.kb, "SELECT count(*) FROM segments"),
                    positions=one(self.kb, "SELECT count(*) FROM positions"),
                    chunks=one(self.vec, "SELECT count(*) FROM chunks"),
                    labelled_segments=one(self.vec, "SELECT count(*) FROM segment_labels"), **self.meta())


def build(kb, out_dir):
    """Add every document of a pipeline output folder (or of a folder of them)."""
    out_dir = Path(out_dir)
    folders = [out_dir] if (out_dir / "document.json").exists() else sorted(
        p.parent for p in out_dir.glob("**/document.json"))
    if not folders:
        raise SystemExit(f"no pipeline output (document.json) in {out_dir}")
    for f in folders:
        kb.add_document(f)
    return len(folders)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--db", type=Path, default=DB)
    sub = ap.add_subparsers(dest="cmd", required=True)
    b = sub.add_parser("build", help="add the documents of a pipeline output folder")
    b.add_argument("pipeline_out", type=Path)
    b.add_argument("--reset", action="store_true", help="start from empty databases")
    s = sub.add_parser("search", help="segments closest to a question")
    s.add_argument("query", nargs="+", help="one or more questions")
    s.add_argument("-k", type=int, default=5)
    s.add_argument("--insurer")
    s.add_argument("--document")
    s.add_argument("--label", help="Italian or WP2 label of the segment")
    s.add_argument("--type", help="segment type: article, clause, definition, ...")
    sub.add_parser("stats", help="counts and the model of the vectors")
    args = ap.parse_args()
    if args.cmd == "build" and args.reset:
        for name in ("kb.sqlite", "vectors.sqlite"):
            (args.db / name).unlink(missing_ok=True)
    kb = KnowledgeBase(args.db)
    if args.cmd == "build":
        t0 = time.time()
        n = build(kb, args.pipeline_out)
        print(f"{n} documents added in {time.time() - t0:.1f} s; "
              + ", ".join(f"{k} {v}" for k, v in kb.stats().items()))
    elif args.cmd == "stats":
        for k, v in kb.stats().items():
            print(f"{k}: {v}")
        for d in kb.documents():
            print(f"  {d['insurer']:24} {d['name']:34} {d['state']:9} {d['segments']:4} segments, {d['pages']} pages")
    else:
        for q in args.query:
            t0 = time.time()
            hits = kb.search(q, args.k, args.insurer, args.document, args.label, args.type)
            print(f"\n=== {q}  ({len(hits)} segments, {time.time() - t0:.2f} s)")
            for h in hits:
                print(f"{h['score']:.3f}  {h['insurer']} / {h['document']}  p. {h['pages'][0]}-{h['pages'][1]}  "
                      f"[{h.get('label')}]  {h['type']}\n       {h['path']}\n       "
                      + " ".join(h["chunk"].split())[:220])
    kb.close()


if __name__ == "__main__":
    main()
