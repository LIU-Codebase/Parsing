"""main.run_document: steps 02 and 03 chained. Run: python -m unittest discover -s tests -v"""
import importlib.util
import json
import sys
import tempfile
import unittest
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[2]              # the repository: main.py
sys.path.insert(0, str(ROOT))
from main import load_parsed, run_document, write_document  # noqa: E402

EXAMPLES = ROOT / "segmentation" / "examples"
NO_PROFILES = ROOT / "segmentation" / "tests"            # a folder without product profiles: the profile is inferred

HAS_SKLEARN = importlib.util.find_spec("sklearn") is not None


@unittest.skipUnless(HAS_SKLEARN, "needs scikit-learn")
class Tests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from labeler import Labeler
        cls.labeler = Labeler("tfidf")

    def test_parser_json_becomes_segments_and_vectors(self):
        data = load_parsed(EXAMPLES / "docling_generali.json")
        result = run_document(data, self.labeler)
        seg, emb = result["segmentation"], result["embedding"]
        self.assertEqual(result["state"], seg["report"]["state"])
        self.assertEqual(len(emb["records"]), sum(bool(c["text"].strip()) for c in seg["chunks"]))
        chunk_ids = {c["chunk_id"] for c in seg["chunks"]}
        seg_ids = {s["id"] for s in seg["segments"]}
        for r in emb["records"]:                      # every vector comes from a chunk of this segmentation
            self.assertIn(r["chunk_id"], chunk_ids)
            self.assertIn(r["logical_segment_id"], seg_ids)
            self.assertEqual(r["doc_id"], data["doc_id"])
        with tempfile.TemporaryDirectory() as tmp:
            write_document(result, tmp)
            names = {p.relative_to(tmp).as_posix() for p in Path(tmp).rglob("*") if p.is_file()}
            self.assertTrue({"document.json", "segmentation/segments.json", "segmentation/chunks.json",
                             "embedding/vectors.npy", "embedding/records.jsonl", "embedding/report.json"} <= names)
            self.assertEqual(np.load(Path(tmp) / "embedding" / "vectors.npy").shape[0], len(emb["records"]))
            report = json.loads((Path(tmp) / "embedding" / "report.json").read_text(encoding="utf-8"))
            self.assertEqual(report["segmentation_state"], seg["report"]["state"])

    def test_no_embedding_when_the_segmentation_failed(self):
        data = load_parsed(EXAMPLES / "docling_generali.json")
        result = run_document({**data, "blocks": data["blocks"][:2]}, self.labeler, profiles_dir=NO_PROFILES)
        self.assertEqual(result["segmentation"]["report"]["state"], "failed")
        self.assertIsNone(result["embedding"])
        self.assertEqual(result["state"], "failed")


    def test_the_parsing_state_counts_in_the_document_state(self):
        data = load_parsed(EXAMPLES / "docling_generali.json")
        report = {**data.get("report", {}), "process": {"state": {"state": "uncertain", "reasons": ["doubtful pages 8 of 59"]}}}
        result = run_document({**data, "report": report}, self.labeler)
        self.assertEqual(result["segmentation"]["report"]["state"], "safe")
        self.assertEqual(result["state"], "uncertain")
        self.assertEqual(result["reasons"], ["parsing: doubtful pages 8 of 59"])

if __name__ == "__main__":
    unittest.main()
