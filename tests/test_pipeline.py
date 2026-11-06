"""End-to-end checks on the synthetic sample. Run: python tests/test_pipeline.py (or pytest)."""
import json
import re
import sys
from copy import deepcopy
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))

from fake_slm import FakeSLM  # noqa: E402
from navisio_parsing import SLMConfig, evaluate, run  # noqa: E402
from navisio_parsing.config import load_config  # noqa: E402
from navisio_parsing.models import Block, Prov  # noqa: E402
from navisio_parsing.rules import RuleNormalizer  # noqa: E402
from navisio_parsing.slm import SLMNormalizer  # noqa: E402

PDF = ROOT / "samples" / "sample_cga.pdf"
DJSON = ROOT / "samples" / "docling_json" / "sample_cga.json"
GOLD = json.loads((ROOT / "samples" / "gold" / "sample_cga.json").read_text(encoding="utf-8"))
KEYS = ["block_f1", "text_similarity", "heading_f1", "order_adjacent", "merge_accuracy", "table_cell_accuracy"]

GPDF = ROOT / "samples" / "sample_glossary.pdf"
GGOLD = json.loads((ROOT / "samples" / "gold" / "sample_glossary.json").read_text(encoding="utf-8"))
GKEYS = ["block_f1", "text_similarity", "heading_f1", "order_adjacent", "merge_accuracy",
         "definition_precision", "definition_recall", "definition_f1", "term_accuracy"]


def score(doc, gold=GOLD, keys=KEYS):
    res = evaluate(doc.to_dict(), gold)
    return {k: res[k] for k in keys}


def gscore(doc):
    return score(doc, GGOLD, GKEYS)


def test_rules_pymupdf():
    s = score(run(PDF, "pymupdf", "rules"))
    assert s["block_f1"] == 1.0 and s["order_adjacent"] == 1.0, s


def test_rules_docling_json_recovers_text_box():
    doc = run(DJSON, "docling", "rules", pdf=PDF)
    assert doc.report["rules_fired"].get("text_recovered") == 1
    assert score(doc)["block_f1"] == 1.0


def test_slm_constrained_and_plain():
    for constrained in (True, False):
        fake = FakeSLM()
        doc = run(PDF, "pymupdf", "slm", slm_cfg=SLMConfig(constrained=constrained), slm_client=fake)
        st = doc.report["slm"]
        assert st["text_rejected"] == 1, st                    # unfaithful rewording caught
        if not constrained:
            assert st["invalid_json"] == 1 and st["retries"] == 1, st
        assert "agevolato" not in json.dumps(doc.to_dict(), ensure_ascii=False)


def test_hybrid_only_sends_uncertain_blocks():
    fake = FakeSLM()
    doc = run(PDF, "pymupdf", "hybrid", slm_client=fake)
    st = doc.report.get("slm", {})
    assert st.get("blocks_sent", 0) <= 2, st                    # sample has almost no uncertain blocks
    assert score(doc)["block_f1"] == 1.0


# --------------------------------------------------------------------------- #
# Glossary definitions
# --------------------------------------------------------------------------- #
def _pdf_text(pdf):
    import pymupdf
    with pymupdf.open(pdf) as d:
        t = "\n".join(p.get_text("text") for p in d)
    t = re.sub(r"(\w)-[ \t]*\n[ \t]*(?=[a-zàèéìòù])", r"\1", t)     # only line-break hyphenation is fixed
    return re.sub(r"\s+", " ", t)


def test_glossary_rules_pymupdf():
    doc = run(GPDF, "pymupdf", "rules")
    s = gscore(doc)
    assert s["definition_f1"] == 1.0 and s["term_accuracy"] == 1.0, s
    assert s["block_f1"] == 1.0 and s["order_adjacent"] == 1.0 and s["merge_accuracy"] == 1.0, s
    fired = doc.report["rules_fired"]
    assert fired["definitions_found"] == 12 and fired["definitions_paired_columns"] == 4, fired
    assert fired["definitions_continued"] == 1, fired
    defs = [b for b in doc.blocks if b.type == "definition"]
    assert all(b.term and b.text for b in defs)
    # nothing after the "Art. 1" heading, and no header/footer, became a definition
    assert not any(b.page == 3 for b in defs) and not any("Condizioni" in b.term for b in defs)
    # the page checker counts the words of `term` as kept
    assert doc.report["page_check"]["text_kept"] >= 0.99, doc.report["page_check"]
    # JSON: `term` only on definitions
    assert all(("term" in d) == (d["type"] == "definition") for d in doc.to_dict()["blocks"])


def test_glossary_text_is_verbatim():
    raw = _pdf_text(GPDF)
    for b in run(GPDF, "pymupdf", "rules").blocks:
        if b.type == "definition":
            assert b.term in raw and b.text in raw, (b.term, b.text)


def test_glossary_term_at_page_bottom_gets_its_own_definition():
    doc = run(GPDF, "pymupdf", "rules")
    b = next(b for b in doc.blocks if b.term == "Scoperto")
    assert [p.page for p in b.prov] == [1, 2], b.prov
    assert b.text.startswith("la parte del danno indennizzabile"), b.text
    # the first row of page 2 keeps its own definition
    assert next(b for b in doc.blocks if b.term == "Sinistro").text.startswith("il verificarsi del fatto")


def _blk(i, page, bbox, text, **style):
    return Block(f"x{i}", "text", text, [Prov(page, bbox)], style=style)


def _glossary(blocks, shuffle=False):
    pages = {1: (595.0, 842.0), 2: (595.0, 842.0)}
    if shuffle:                                    # Docling-like: document order unrelated to layout
        blocks = blocks[::-1]
    rules = RuleNormalizer(load_config())
    return rules.definitions(blocks, pages), rules.report


def test_glossary_never_pairs_a_term_with_another_row():
    for shuffle in (False, True):
        out, rep = _glossary([
            _blk(1, 1, [50, 100, 127, 114], "DEFINIZIONI", bold=True),
            _blk(2, 1, [50, 700, 100, 712], "Alfa"),                       # term with nothing beside it
            _blk(3, 2, [50, 100, 110, 112], "Beta"),                        # page 2, first row...
            _blk(4, 2, [300, 100, 500, 124], "la definizione di Beta."),    # ...complete on its own
        ], shuffle)
        by_text = {b.text: b for b in out}
        assert by_text["Alfa"].type == "text", "Alfa took Beta's definition"
        assert by_text["la definizione di Beta."].term == "Beta"
        assert rep["definitions_paired_columns"] == 1, rep


def test_glossary_pairs_across_page_break_only_when_both_sides_are_free():
    rows = [
        _blk(1, 1, [50, 100, 127, 114], "DEFINIZIONI", bold=True),
        _blk(2, 1, [50, 700, 100, 712], "Alfa"),
        _blk(3, 2, [300, 100, 500, 124], "la definizione di Alfa."),       # no term beside it
        _blk(4, 2, [50, 140, 110, 152], "Beta"),
        _blk(5, 2, [300, 140, 500, 164], "la definizione di Beta."),
    ]
    for shuffle in (False, True):
        out, rep = _glossary([deepcopy(b) for b in rows], shuffle)
        terms = {b.term: b for b in out if b.type == "definition"}
        assert set(terms) == {"Alfa", "Beta"}, terms
        assert terms["Alfa"].text == "la definizione di Alfa." and [p.page for p in terms["Alfa"].prov] == [1, 2]
        assert terms["Beta"].text == "la definizione di Beta."
    # a second term on the same row makes the definition ambiguous: nothing is paired
    amb = [_blk(1, 1, [50, 100, 127, 114], "DEFINIZIONI", bold=True),
           _blk(2, 2, [50, 100, 100, 112], "Alfa"), _blk(3, 2, [50, 114, 100, 126], "Beta"),
           _blk(4, 2, [300, 100, 500, 126], "una sola definizione.")]
    out, rep = _glossary(amb)
    assert not any(b.type == "definition" for b in out), out


def test_glossary_zone_is_closed_by_a_section_title_in_the_top_margin_band():
    blocks = [_blk(1, 1, [50, 100, 127, 114], "Glossario", bold=True),
              _blk(2, 1, [50, 130, 400, 144], "Franchigia: parte del danno a carico dell'Assicurato."),
              _blk(3, 2, [50, 30, 140, 50], "Sezione 2"),                    # y1 <= 8% of the page height
              _blk(4, 2, [50, 130, 400, 144], "Esempio: questa non è una definizione.")]
    out, _ = _glossary(blocks)
    assert [b.type for b in out if b.id in ("x2", "x4")] == ["definition", "text"]


def test_glossary_block_with_several_entries_is_split():
    one = ("Alfa: prima definizione.\nBeta: seconda\ndefinizione su due righe.\n"
           "Gamma: terza senza punto\nNota: resta nella terza voce")
    out, rep = _glossary([_blk(1, 1, [50, 100, 127, 114], "Glossario", bold=True),
                          _blk(2, 1, [50, 130, 400, 190], one)])
    got = [(b.term, b.text) for b in out if b.type == "definition"]
    assert got == [("Alfa", "prima definizione."),
                   ("Beta", "seconda definizione su due righe."),
                   ("Gamma", "terza senza punto Nota: resta nella terza voce")], got
    assert rep["definition_blocks_split"] == 2, rep      # "Nota:" follows an unfinished sentence: no split
    boxes = [b.bbox for b in out if b.type == "definition"]
    assert [bb[1] for bb in boxes] == sorted(bb[1] for bb in boxes) and boxes[0][1] == 130 and boxes[-1][3] == 190


def test_zurich_carrier_closes_glossary_at_a_numbered_clause():
    blocks = [_blk(1, 1, [50, 100, 127, 114], "Definizioni", bold=True),
              _blk(2, 1, [50, 130, 400, 144], "Alfa: prima voce."),
              _blk(3, 1, [50, 160, 300, 174], "2.10 Denuncia di Sinistro"),
              _blk(4, 1, [50, 190, 400, 204], "Esempio: questa non è una voce.")]
    for carrier, expect in ((None, "definition"), ("zurich", "text")):
        rules = RuleNormalizer(load_config(carrier))
        out = rules.definitions([deepcopy(b) for b in blocks], {1: (595.0, 842.0)})
        assert next(b for b in out if b.id == "x4").type == expect, carrier


def test_glossary_entries_at_the_top_of_a_page_and_dotted_acronyms():
    blocks = [_blk(1, 1, [50, 100, 127, 114], "Glossario", bold=True),
              _blk(2, 2, [50, 33, 400, 60], "Estorsione: la costrizione di qualcuno.\nI.N.P.S.: l'Istituto Nazionale.")]
    pages = {1: (595.0, 842.0), 2: (595.0, 842.0)}
    out = RuleNormalizer(load_config()).definitions(deepcopy(blocks), pages, margins_removed=False)
    assert not any(b.type == "definition" for b in out)           # slm mode: headers/footers still there
    out, _ = _glossary(blocks)                                    # rules/hybrid: margins already removed
    assert [b.term for b in out if b.type == "definition"] == ["Estorsione", "I.N.P.S."]


def test_glossary_entry_patterns():
    blocks = [_blk(1, 1, [50, 100, 127, 114], "Definizioni", bold=True),
              _blk(2, 1, [50, 130, 400, 144], "Franchigia: parte del danno – a carico dell'Assicurato."),
              _blk(3, 1, [50, 150, 400, 164], "Scoperto – percentuale del danno: a carico dell'Assicurato."),
              _blk(4, 1, [50, 170, 400, 184], "Questa frase è lunga ed è seguita da due punti, ma non è una voce, perché: no"),
              _blk(5, 1, [50, 190, 400, 204], "Art. 2 - Altro"),
              _blk(6, 1, [50, 210, 400, 224], "Esempio: dopo l'articolo non è più una definizione.")]
    out, _ = _glossary(blocks)
    got = {b.id: (b.type, b.term, b.text) for b in out}
    assert got["x2"] == ("definition", "Franchigia", "parte del danno – a carico dell'Assicurato.")
    assert got["x3"] == ("definition", "Scoperto", "percentuale del danno: a carico dell'Assicurato.")
    assert got["x4"][0] == "text" and got["x6"][0] == "text"


def test_glossary_term_and_verb_without_separator():
    # "Term indica ..." has no separator: the term is cut before the verb, which stays in the text
    blocks = [_blk(1, 1, [50, 100, 127, 114], "Definizioni", bold=True),
              _blk(2, 1, [50, 130, 400, 144], "Dati indica informazioni e fatti."),
              _blk(3, 1, [50, 150, 400, 164], "Incidente Cyber significa\n• qualsiasi errore.", bold_prefix="Incidente Cyber significa"),
              _blk(4, 1, [50, 170, 400, 184], "Franchigia: parte del danno.", bold_prefix="Franchigia:")]
    out, _ = _glossary(blocks)
    got = {b.id: (b.type, b.term, b.text) for b in out}
    assert got["x2"] == ("definition", "Dati", "indica informazioni e fatti.")
    assert got["x3"] == ("definition", "Incidente Cyber", "significa • qualsiasi errore.")
    assert got["x4"] == ("definition", "Franchigia", "parte del danno.")


def test_glossary_slm_constrained_and_plain():
    for constrained in (True, False):
        doc = run(GPDF, "pymupdf", "slm", slm_cfg=SLMConfig(constrained=constrained), slm_client=FakeSLM())
        s = gscore(doc)
        assert s["definition_f1"] == 1.0 and s["term_accuracy"] == 1.0, s
        if not constrained:
            assert doc.report["slm"]["invalid_json"] == 1, doc.report["slm"]


def test_glossary_hybrid_sends_only_uncertain_definitions():
    doc = run(GPDF, "pymupdf", "hybrid", slm_client=FakeSLM())
    st = doc.report["slm"]
    assert 0 < st["blocks_sent"] <= 6, st        # 4 column pairs (0.7) + the style-only heading (0.6)
    s = gscore(doc)
    assert s["definition_f1"] == 1.0 and s["term_accuracy"] == 1.0, s


def test_glossary_slm_can_veto_a_definition_without_changing_the_text():
    doc = run(GPDF, "pymupdf", "hybrid", slm_client=FakeSLM(veto_definitions=True))
    vetoed = [b for b in doc.blocks if "slm_definition_rejected" in b.flags]
    assert len(vetoed) == 4 and all(b.type == "text" and b.term is None for b in vetoed)
    # the column pairs go back to "term definition", with both parts exactly as they were
    gold = {f"{g['term']} {g['text']}" for g in GGOLD["blocks"] if g["type"] == "definition"}
    assert all(b.text in gold for b in vetoed), [b.text for b in vetoed]


def test_slm_term_must_lead_the_text():
    slm = SLMNormalizer(SLMConfig(), client=FakeSLM())
    ok = Block("a", "definition", "Fabbricato: l'intera costruzione.", [Prov(1, [0, 0, 1, 1])])
    bad = Block("b", "definition", "Fabbricato: l'intera costruzione.", [Prov(1, [0, 0, 1, 1])])
    slm._apply_term(ok, "Fabbricato")
    slm._apply_term(bad, "Edificio")
    assert (ok.type, ok.term, ok.text) == ("definition", "Fabbricato", "l'intera costruzione.")
    assert (bad.type, bad.term) == ("text", None) and slm.stats["term_rejected"] == 1


if __name__ == "__main__":
    for name in ("pymupdf", "docling"):
        src, kw = (PDF, {}) if name == "pymupdf" else (DJSON, {"pdf": PDF})
        print(f"rules  / {name:8s}", score(run(src, name, "rules", **kw)))
    for constrained in (True, False):
        d = run(PDF, "pymupdf", "slm", slm_cfg=SLMConfig(constrained=constrained), slm_client=FakeSLM())
        tag = "constrained" if constrained else "plain"
        st = {k: d.report["slm"].get(k) for k in ("calls", "retries", "invalid_json", "text_rejected")}
        print(f"slm    / {tag:11s}", score(d), st)
    d = run(PDF, "pymupdf", "hybrid", slm_client=FakeSLM())
    print("hybrid /", score(d), {"blocks_sent": d.report.get("slm", {}).get("blocks_sent", 0)})
    print("-- glossary (sample_glossary.pdf)")
    print("rules  / pymupdf ", gscore(run(GPDF, "pymupdf", "rules")))
    for constrained in (True, False):
        tag = "constrained" if constrained else "plain"
        d = run(GPDF, "pymupdf", "slm", slm_cfg=SLMConfig(constrained=constrained), slm_client=FakeSLM())
        print(f"slm    / {tag:11s}", gscore(d))
    d = run(GPDF, "pymupdf", "hybrid", slm_client=FakeSLM())
    print("hybrid /", gscore(d), {"blocks_sent": d.report.get("slm", {}).get("blocks_sent", 0)})
    for t in [v for k, v in dict(globals()).items() if k.startswith("test_")]:
        t()
    print("all tests passed")
