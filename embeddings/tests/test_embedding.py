"""Run: python -m unittest discover -s tests -v"""
import importlib.util
import json
import sys
import tempfile
import unittest
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from labeler import EXAMPLES, LABELS, centroids, l2, predict, prototypes, read_labelled, read_taxonomy  # noqa: E402

HAS_SKLEARN = importlib.util.find_spec("sklearn") is not None
SEGMENTATION = ROOT / "tests" / "fixtures" / "vittoria_touring_assistenza"   # written by segment_auto.py


class Tests(unittest.TestCase):
    def test_nearest_centroid(self):
        X = l2(np.array([[1, 0], [0.9, 0.1], [0, 1], [0.1, 0.9]], dtype="float32"))
        names, C = centroids(X, ["Claims", "Claims", "Premium", "Premium"])
        lab, S = predict(l2(np.array([[0.8, 0.3], [0.2, 1.0]], dtype="float32")), names, C)
        self.assertEqual(list(lab), ["Claims", "Premium"])
        self.assertEqual(S.shape, (2, 2))

    def test_italian_labels_refine_the_wp2_labels(self):
        tax = read_taxonomy()
        self.assertEqual(len(tax), 18)
        self.assertEqual({t["wp2"] for t in tax}, set(LABELS))
        self.assertTrue(all(len(t["description"]) > 100 for t in tax))

    def test_prototypes_from_examples_and_descriptions(self):
        """An example goes to the closest child of its WP2 label; a child without examples is its description."""
        tax = [dict(label="A1", wp2="Claims"), dict(label="A2", wp2="Claims"), dict(label="B", wp2="Premium"),
               dict(label="C", wp2="Other")]
        D = l2(np.array([[1, 0, 0], [0, 1, 0], [0, 0, 1], [1, 1, 1]], dtype="float32"))
        X = l2(np.array([[0.9, 0.1, 0], [0.1, 0.9, 0], [0, 0.2, 1]], dtype="float32"))
        names, P = prototypes(X, ["Claims", "Claims", "Premium"], D, tax)
        self.assertEqual(names, ["A1", "A2", "B", "C"])
        np.testing.assert_allclose(P[0], l2((D[0] + X[0])[None])[0], atol=1e-6)
        np.testing.assert_allclose(P[1], l2((D[1] + X[1])[None])[0], atol=1e-6)
        np.testing.assert_allclose(P[3], D[3], atol=1e-6)

    def test_examples_are_the_wp2_training_set(self):
        rows = read_labelled(EXAMPLES)
        self.assertEqual((len(rows), len({r["doc"] for r in rows})), (180, 9))
        self.assertEqual({r["label"] for r in rows}, set(LABELS))

    @unittest.skipUnless(HAS_SKLEARN, "needs scikit-learn")
    def test_segmentation_output_becomes_knowledge_base_rows(self):
        from embed_auto import embed_document, read_segmentation, write_result
        from labeler import Labeler
        chunks, segments, report = read_segmentation(SEGMENTATION)
        labeler = Labeler("tfidf")
        self.assertEqual(len(labeler.names), 18)
        result = embed_document(chunks, segments, report, labeler)
        recs, X = result["records"], result["vectors"]
        self.assertEqual(len(recs), sum(bool(c["text"].strip()) for c in chunks))
        self.assertEqual(X.shape[0], len(recs))
        np.testing.assert_allclose(np.linalg.norm(X[np.linalg.norm(X, axis=1) > 0], axis=1), 1, atol=1e-5)
        seg_ids = {s["id"] for s in segments}
        blocks = {b for s in segments for b in s["source_block_ids"]}
        for r in recs:
            self.assertIn(r["logical_segment_id"], seg_ids)        # every vector points to its segment ...
            self.assertTrue(set(r["source_block_ids"]) <= blocks)   # ... and to the parser blocks (PDF position)
            self.assertIn(r["label"], labeler.names)
            self.assertEqual(r["label_wp2"], labeler.wp2[r["label"]])
            self.assertEqual(r["scores"][0]["label"], r["label"])
        self.assertEqual(result["report"]["state"], report["state"])
        self.assertEqual(len(result["segment_labels"]), len({r["logical_segment_id"] for r in recs}))
        with tempfile.TemporaryDirectory() as tmp:
            write_result(result, tmp)
            self.assertEqual(np.load(Path(tmp) / "vectors.npy").shape, X.shape)
            rows = [json.loads(x) for x in (Path(tmp) / "records.jsonl").read_text(encoding="utf-8").splitlines()]
            self.assertEqual([r["row"] for r in rows], list(range(len(recs))))
        self.assertEqual(Labeler("tfidf", labels="wp2").names, sorted(LABELS))
        empty = embed_document([], [], {"state": "safe"}, labeler)
        self.assertEqual(empty["report"]["state"], "failed")


if __name__ == "__main__":
    unittest.main()


class LLMLabelTests(unittest.TestCase):
    def test_model_labels_definitions_by_type_and_fallback_to_the_prototype(self):
        from llm_labeler import LLMLabeler
        llm = LLMLabeler()
        answers = {"a1": "Premio", "a2": None}                     # a2: the model fails
        llm.ask = lambda seg: answers[seg["id"]]
        segs = [dict(id="a1", type="article", text="Il premio si paga in rate semestrali."),
                dict(id="a2", type="article", text="Testo di un articolo qualsiasi del contratto."),
                dict(id="d1", type="definition", text="Contraente: chi stipula il contratto."),
                dict(id="t1", type="title", text="")]
        sl = [dict(id=s["id"], label="Oggetto_Garanzia", label_wp2="Coverage", margin=0.01, scores=[], chunks=1) for s in segs]
        rec = [dict(logical_segment_id=s["id"], label="Esclusioni", label_wp2="Exclusions", segment_label="Oggetto_Garanzia")
               for s in segs]
        source = llm.relabel(segs, sl, rec)
        self.assertEqual([s["label"] for s in sl], ["Premio", "Oggetto_Garanzia", "Definizioni", "Oggetto_Garanzia"])
        self.assertEqual([s["label_source"] for s in sl], ["llm", "centroid", "type", "centroid"])
        self.assertEqual(dict(source), {"llm": 1, "centroid": 2, "type": 1})
        self.assertEqual(rec[0]["label"], "Premio")
        self.assertEqual(rec[1]["label"], "Esclusioni")             # a chunk keeps its prototype label on fallback
        self.assertEqual(sl[0]["label_centroid"], "Oggetto_Garanzia")
        self.assertTrue(all(s["label_wp2"] for s in sl))

    def test_altro_is_the_residual_label(self):
        altro = next(t for t in read_taxonomy() if t["label"] == "Altro")["description"]
        self.assertIn("residua", altro)
        self.assertNotIn("note legali", altro)
