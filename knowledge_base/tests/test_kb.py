"""Run: python -m unittest discover -s tests -v"""
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from kb import PIPELINE, KnowledgeBase, build, insurer_slug  # noqa: E402


class Tests(unittest.TestCase):
    def test_insurer_from_carrier_or_document_name(self):
        self.assertEqual(insurer_slug("zurich_impresa", None), "zurich")
        self.assertEqual(insurer_slug("anything", "Generali"), "generali")


class Pipeline(unittest.TestCase):
    """A real parser JSON through segmentation_embedding (TF-IDF), then into the knowledge base."""

    @classmethod
    def setUpClass(cls):
        assert (PIPELINE / "pipeline.py").exists(), f"segmentation_embedding not found at {PIPELINE}"
        sys.path.insert(0, str(PIPELINE))
        from labeler import Labeler
        from pipeline import run_document, write_document
        from segment_parsed import load_parsed
        cls.tmp = tempfile.TemporaryDirectory()
        out = Path(cls.tmp.name) / "out"
        cls.result = run_document(load_parsed(PIPELINE / "examples" / "docling_generali.json"), Labeler("tfidf"))
        write_document(cls.result, out / "generali_immagina_adesso")
        cls.kb = KnowledgeBase(Path(cls.tmp.name) / "db")
        build(cls.kb, out)
        cls.out = out

    @classmethod
    def tearDownClass(cls):
        cls.kb.close()
        cls.tmp.cleanup()

    def test_tables_link_insurer_document_segments_and_vectors(self):
        seg = self.result["segmentation"]
        st = self.kb.stats()
        self.assertEqual((st["insurers"], st["documents"], st["segments"]), (1, 1, len(seg["segments"])))
        self.assertEqual(st["chunks"], len(self.result["embedding"]["records"]))
        self.assertEqual((st["model"], st["labels"]), ("tfidf", "it"))
        self.assertEqual(self.kb.documents()[0]["insurer"], "Generali")
        con = sqlite3.connect(self.kb.dir / "kb.sqlite")
        con.execute(f"ATTACH '{self.kb.dir / 'vectors.sqlite'}' AS v")
        orphans = con.execute("SELECT count(*) FROM v.chunks c LEFT JOIN segments s ON s.id = c.segment_id "
                              "WHERE s.id IS NULL").fetchone()[0]
        self.assertEqual(orphans, 0)                    # every vector belongs to a stored segment
        unplaced = con.execute("SELECT count(*) FROM segments s WHERE s.type != 'preamble' AND NOT EXISTS "
                               "(SELECT 1 FROM positions p WHERE p.segment_id = s.id)").fetchone()[0]
        self.assertEqual(unplaced, 0)                   # every segment has a position in the PDF
        con.close()

    def test_search_returns_segments_with_position_and_filters(self):
        hits = self.kb.search("denuncia del sinistro entro tre giorni", k=3)
        self.assertEqual(len(hits), 3)
        self.assertEqual(len({h["segment_id"] for h in hits}), 3)
        self.assertGreaterEqual(hits[0]["score"], hits[-1]["score"])
        for h in hits:
            self.assertTrue(h["positions"] and h["label"] and h["insurer"] == "Generali")
            self.assertIn(" ".join(h["chunk"].split())[:40], " ".join(h["text"].split()))
        only = self.kb.search("sinistro", k=50, label="Esclusioni", type="article")
        self.assertTrue(all(h["label"] == "Esclusioni" and h["type"] == "article" for h in only))
        self.assertEqual(self.kb.search("sinistro", insurer="zurich"), [])

    def test_adding_a_document_again_replaces_it(self):
        before = self.kb.stats()
        build(self.kb, self.out)
        self.assertEqual(self.kb.stats(), before)
        self.kb.delete_document(self.result["document"]["doc_id"])
        self.assertEqual((self.kb.stats()["documents"], self.kb.stats()["chunks"], self.kb.stats()["insurers"]),
                         (0, 0, 0))
        build(self.kb, self.out)


if __name__ == "__main__":
    unittest.main()
