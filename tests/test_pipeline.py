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
from navisio_parsing.parsers import page_texts  # noqa: E402
from navisio_parsing.quality import _next_clause, agreement, quality  # noqa: E402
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


# ---- quality scorecard (no gold) and agreement between systems ----
def _qd(pdf, mode="rules"):
    d = run(pdf, "pymupdf", mode, slm_client=None if mode == "rules" else FakeSLM()).to_dict()
    return d, quality(d, page_texts(pdf), load_config()["quality"])


def _qb(i, typ, text, page=1, flags=(), **kw):
    return {"id": f"q{i}", "type": typ, "text": text, "prov": [{"page": page, "bbox": [0, 0, 10, 10]}],
            "flags": list(flags), **kw}


def test_quality_clean_samples():
    d, q = _qd(PDF)
    assert q["warnings"] == [] and q["metrics"]["verbatim_rate"] == 1.0, q
    d, q = _qd(GPDF)            # two-column definitions: term and text are checked apart
    assert q["metrics"]["verbatim_rate"] == 1.0 and q["metrics"]["schema_valid"] == 1.0, q["metrics"]
    assert q["metrics"]["text_kept"] >= 0.99


def test_quality_verbatim_catches_invented_text_and_bad_schema():
    d, _ = _qd(PDF)
    bad = deepcopy(d)
    next(b for b in bad["blocks"] if b["type"] == "text")["text"] += " Clausola mai scritta nel documento originale."
    q = quality(bad, page_texts(PDF), load_config()["quality"])
    assert q["metrics"]["verbatim_rate"] < 1.0 and "verbatim_rate" in q["warnings"], q["metrics"]
    bad["blocks"][0]["type"] = "paragraph"
    assert quality(bad, None, {})["metrics"]["schema_valid"] == 0.0


def test_quality_clause_sequence():
    ok = [((1, 22), (2, 1)), ((5, 9, 2), (6, 1)), ((1, 2), (1, 2, 1)), ((1, 2), (1, 3)), ((6, 10, 2), (6, 11))]
    bad = [((6, 5, 18), (6, 5, 20)), ((9, 6), (9, 61)), ((1, 2), (1, 2)), ((1, 2), (3, 1))]
    assert all(_next_clause(a, b) for a, b in ok) and not any(_next_clause(a, b) for a, b in bad)
    hint = lambda n: {"marker": "clause", "number": n}
    blocks = [_qb(i, "heading", f"{n} Titolo", heading_hint=hint(n)) for i, n in enumerate(["3.1", "3.2", "3.4", "3.5"])]
    q = quality({"blocks": blocks}, None, {})
    assert q["details"]["clause_sequence_ok"]["n_out_of_sequence"] == 1
    assert q["details"]["clause_sequence_ok"]["out_of_sequence"][0]["found"] == "3.4"


def test_quality_margin_residue_definitions_and_tables():
    foot = [_qb(i, "text", f"{i} di 52 modello X - ed. 03.2023", flags=["margin_candidate"]) for i in range(4)]
    legit = [_qb(10 + i, "text", "Firma del contraente", flags=["margin_candidate"]) for i in range(4)]
    defs = [_qb(20, "definition", "parte del danno a carico", term="Scoperto"),
            _qb(21, "definition", "altra definizione completa", term="Scoperto"),
            _qb(22, "definition", "100.000,00 Euro", term="Somma assicurata")]
    tab = _qb(30, "table", "", rows=[["a", ""], ["", ""]])
    q = quality({"blocks": foot + legit + defs + [tab]}, None, {})
    assert q["details"]["margin_residue_share"]["n_repeated"] == 4           # only the one that repeats with digits
    assert q["details"]["definitions_suspect_share"]["n_suspect"] == 3       # 2 repeated terms + numeric text
    assert q["metrics"]["table_empty_cell_share"] == 0.75


def test_agreement_between_systems():
    d, _ = _qd(GPDF)
    h, _ = _qd(GPDF, "hybrid")
    same = agreement(d, h, load_config()["quality"])
    assert all(v == 1.0 for v in same["metrics"].values()), same["metrics"]
    other = deepcopy(d)
    victim = next(b for b in other["blocks"] if b["type"] == "definition")
    victim["type"] = "text"
    victim["text"] = victim.pop("term") + " " + victim["text"]
    ag = agreement(d, other, load_config()["quality"])
    assert ag["metrics"]["type_agreement"] < 1.0 and ag["metrics"]["definition_agreement"] < 1.0
    assert ag["n_disagreements"] == 1 and ag["disagreements"][0]["type_a"] == "definition"
    assert agreement(d, d)["metrics"]["order_agreement"] == 1.0


def test_quality_cli_and_bench_columns():
    import tempfile
    from navisio_parsing.cli import main
    with tempfile.TemporaryDirectory() as tmp:
        out = Path(tmp) / "g.json"
        out.write_text(json.dumps(run(GPDF, "pymupdf", "rules").to_dict()), encoding="utf-8")
        main(["quality", str(out), "--pdf", str(GPDF), "--compare", str(out), "-o", str(Path(tmp) / "q.json")])
        res = json.loads((Path(tmp) / "q.json").read_text(encoding="utf-8"))
        assert res["agreement"]["metrics"]["type_agreement"] == 1.0 and "details" in res["quality"]
        main(["bench", str(ROOT / "samples"), "--out", str(Path(tmp) / "b")])
        header = (Path(tmp) / "b" / "results.csv").read_text(encoding="utf-8").splitlines()[0]
        assert "verbatim_rate" in header and "quality_warnings" in header


def test_bench_runs_every_slm_mode_once_per_model():
    import csv
    import tempfile
    from navisio_parsing import cli
    real, seen = cli.run, []

    def fake_run(src, parser, mode, carrier, pdf, cfg, **kw):      # no server: the fake SLM answers
        seen.append((mode, cfg.model))
        return real(src, parser, mode, carrier, pdf, cfg, slm_client=FakeSLM() if mode != "rules" else None, **kw)

    cli.run = fake_run
    try:
        with tempfile.TemporaryDirectory() as tmp:
            cli.main(["bench", str(ROOT / "samples"), "--modes", "rules", "hybrid",
                      "--slm-models", "model-a", "org/model:b", "--out", tmp])
            rows = list(csv.DictReader(open(Path(tmp) / "results.csv", encoding="utf-8")))
            ag = list(csv.DictReader(open(Path(tmp) / "agreement.csv", encoding="utf-8")))
            assert (Path(tmp) / "sample_glossary__pymupdf__hybrid__org_model_b__constrained.json").exists()
    finally:
        cli.run = real
    assert {m for mode, m in seen if mode == "hybrid"} == {"model-a", "org/model:b"}
    assert sorted({(r["mode"], r["model"]) for r in rows}) == [("hybrid", "model-a"), ("hybrid", "org/model:b"), ("rules", "-")]
    assert len(ag) == 2 * 3                                            # 3 systems per PDF -> 3 pairs, 2 PDFs


def test_slm_output_budget_and_truncation():
    fake = FakeSLM(break_first_plain=False, reword_one=False)
    run(GPDF, "pymupdf", "hybrid", slm_cfg=SLMConfig(max_tokens_base=100, max_tokens_per_block=50), slm_client=fake)
    assert fake.max_tokens and all(m > 100 and (m - 100) % 50 == 0 for m in fake.max_tokens), fake.max_tokens
    free = FakeSLM(break_first_plain=False, reword_one=False)
    run(GPDF, "pymupdf", "hybrid", slm_cfg=SLMConfig(max_tokens_per_block=0), slm_client=free)
    assert free.max_tokens and all(m is None for m in free.max_tokens)       # 0 = no limit
    cut = FakeSLM(break_first_plain=False, reword_one=False)
    cut.finish_reason = "length"
    doc = run(GPDF, "pymupdf", "hybrid", slm_client=cut)
    assert doc.report["slm"]["truncated"] == cut.calls > 0, doc.report["slm"]


class DropAll(FakeSLM):
    """An SLM that answers drop=true for every block it sees."""
    def create(self, **kw):
        r = super().create(**kw)
        data = json.loads(r.choices[0].message.content)
        for o in data["blocks"]:
            o["drop"] = True
        r.choices[0].message.content = json.dumps(data)
        return r


def test_hybrid_slm_can_only_drop_margin_candidates():
    pages = {1: (595.0, 842.0)}
    title = _blk(1, 1, [50, 300, 300, 314], "Che cosa è assicurato?", bold=True)
    foot = _blk(2, 1, [50, 800, 300, 812], "3 di 52 modello X - ed. 03.2023")
    foot.flags.append("margin_candidate")
    slm = SLMNormalizer(SLMConfig(), client=DropAll())
    out = slm.run([title, foot], pages, only_ids={"x1", "x2"}, droppable={"x2"})
    assert [b.id for b in out] == ["x1"] and slm.stats["drop_ignored"] == 1 and slm.stats["blocks_dropped"] == 1
    out = SLMNormalizer(SLMConfig(), client=DropAll()).run([deepcopy(title)], pages)      # no restriction: slm mode
    assert out == []
    doc = run(GPDF, "pymupdf", "hybrid", slm_client=DropAll())                           # nothing here is a margin candidate
    assert gscore(doc)["block_f1"] == 1.0 and doc.report["slm"]["blocks_dropped"] == 0, doc.report["slm"]


def test_second_rules_pass_applies_the_slm_drops_to_the_same_text_in_the_margins():
    pages = {1: (595.0, 842.0), 2: (595.0, 842.0)}
    gone = _blk(1, 1, [50, 800, 300, 812], "3 di 52 modello X - ed. 03.2023")
    same = _blk(2, 2, [50, 801, 300, 813], "4 di 52 modello X - ed. 03.2023")             # footer the SLM never saw
    body = _blk(3, 2, [50, 400, 300, 414], "4 di 52 modello X - ed. 03.2023")             # same text, mid-page
    other = _blk(4, 2, [50, 820, 300, 832], "Firma del contraente")
    rules = RuleNormalizer(load_config())
    out = rules.propagate_drops([same, body, other], [gone], pages)
    assert [b.id for b in out] == ["x3", "x4"] and rules.report["slm_drops_propagated"] == 1


def test_italian_prompt_is_a_faithful_translation():
    from navisio_parsing.slm import PROMPTS, SLM_TYPES
    en, it = PROMPTS["en"], PROMPTS["it"]
    fields = lambda t: re.findall(r"^- (\w+):", t, re.M)
    assert fields(en[0]) == fields(it[0]) and fields(en[1]) == fields(it[1])        # same JSON keys, same order
    for tmpl in (en[0], it[0]):
        assert tmpl.format(types="a, b", text_rule="").count('{"blocks"') == 1
    seen = []
    class Spy(FakeSLM):
        def create(self, **kw):
            seen.append(kw["messages"][0]["content"])
            return super().create(**kw)
    doc = run(GPDF, "pymupdf", "slm", slm_cfg=SLMConfig(prompt_lang="it"), slm_client=Spy())
    assert seen and all("Normalizzi blocchi" in m and ", ".join(SLM_TYPES) in m for m in seen)
    assert gscore(doc)["definition_f1"] == 1.0 and doc.report["slm"]["text_rejected"] == 0


def test_zurich_carrier_removes_the_numbered_footer_and_the_page_check_does_not_count_it_as_lost():
    cfg = load_config("zurich")
    pages = {p: (595.0, 842.0) for p in range(1, 4)}
    foot = lambda i, p, n: _blk(i, p, [50, 800, 400, 824], f"{n} di 52 modello P.0397.DPA - ed. 03.2023\nUltimo Aggiornamento: marzo 2023")
    body = _blk(9, 2, [50, 400, 400, 414], "3 di 52 modello P.0397.DPA - ed. 03.2023 citato nel testo")
    rules = RuleNormalizer(cfg)
    out = rules.remove_margins([foot(1, 1, 1), foot(2, 2, 2), body], pages)           # only 2 of 3 pages: not "repeated"
    assert [b.id for b in out] == ["x9"] and rules.report["margin_removed_pattern"] == 2
    assert "ultimo aggiornamento: marzo #" in rules.removed_margin_keys                 # its second line too


def _nuextract_server(calls, empty_as_null=False):
    """A fake Ollama /api/chat that answers like NuExtract: the FakeSLM decisions under NuExtract's field names."""
    from navisio_parsing.nuextract import YES_NO  # noqa: F401
    fake = FakeSLM(break_first_plain=False, reword_one=False)

    def post(url, payload):
        calls.append((url, payload))
        roles = [m["role"] for m in payload["messages"]]
        assert roles == ["template", "instructions", "user"] and payload["think"] is False
        system = "- text:" if "clean_text" in payload["messages"][0]["content"] else ""
        r = fake.create(messages=[{"role": "system", "content": system}, {"role": "user", "content": payload["messages"][2]["content"]}])
        out = []
        for o in json.loads(r.choices[0].message.content)["blocks"]:
            n = {"id": o["id"], "type": o["type"], "is_running_header_footer_or_page_number": "yes" if o["drop"] else "no",
                 "heading_kind": o["heading_marker"], "heading_number": o["heading_number"],
                 "continues_previous_block": "yes" if o["continues_previous"] else "no",
                 "glossary_term": "" if o["term"] == "none" else o["term"]}
            if "text" in o:
                n["clean_text"] = o["text"]
            if empty_as_null:                              # unconstrained NuExtract leaves unknown fields null
                n = {k: (None if v in ("", "none", "no") else v) for k, v in n.items()}
            out.append(n)
        return {"message": {"content": json.dumps({"blocks": out})}, "prompt_eval_count": 10, "eval_count": 20}
    return post


def test_nuextract_adapter_speaks_ollama_native_roles_and_returns_our_shape():
    from navisio_parsing.nuextract import NuExtractClient
    calls = []
    client = NuExtractClient("http://localhost:11434/v1", post=_nuextract_server(calls))
    doc = run(GPDF, "pymupdf", "hybrid", slm_cfg=SLMConfig(model="numind/nuextract3:Q4_K_M", max_tokens_per_block=50),
              slm_client=client)
    s = gscore(doc)
    assert s["definition_f1"] == 1.0 and s["term_accuracy"] == 1.0 and s["heading_f1"] == 1.0, s
    url, payload = calls[0]
    assert url == "http://localhost:11434/api/chat" and payload["model"] == "numind/nuextract3:Q4_K_M"
    assert payload["options"]["num_predict"] > 0 and payload["format"]["properties"]["blocks"]["minItems"] >= 1
    tpl = json.loads(payload["messages"][0]["content"])["blocks"][0]
    assert tpl["is_running_header_footer_or_page_number"] == ["yes", "no"] and "definition" in tpl["type"]
    assert doc.report["slm"]["invalid_json"] == 0 and doc.report["slm"]["tokens_out"] > 0


def test_nuextract_adapter_plain_mode_and_empty_fields():
    from navisio_parsing.nuextract import NuExtractClient
    calls = []
    client = NuExtractClient(post=_nuextract_server(calls, empty_as_null=True))
    doc = run(GPDF, "pymupdf", "slm", slm_cfg=SLMConfig(model="nuextract3", constrained=False), slm_client=client)
    assert all("format" not in p for _, p in calls)                    # plain: no grammar
    assert all("clean_text" in json.loads(p["messages"][0]["content"])["blocks"][0] for _, p in calls)   # slm mode rewrites text
    assert doc.report["slm"]["invalid_json"] == 0 and doc.report["slm"]["schema_invalid"] == 0, doc.report["slm"]
    # the model name selects the adapter by itself
    from navisio_parsing.slm import SLMNormalizer
    assert type(SLMNormalizer(SLMConfig(model="numind/nuextract3:Q4_K_M")).client).__name__ == "NuExtractClient"


def test_gold_template_from_the_disagreement_between_systems():
    import tempfile
    from navisio_parsing.cli import main
    from navisio_parsing.quality import label, votes
    base = run(GPDF, "pymupdf", "rules").to_dict()
    other = deepcopy(base)
    other["mode"] = "hybrid"
    other["report"]["slm"] = {"model": "m1"}
    victim = next(b for b in other["blocks"] if b["prov"][0]["page"] == 2 and b["type"] == "definition")
    victim["type"] = "text"
    gone = next(b for b in other["blocks"] if b["prov"][0]["page"] == 3 and b["type"] == "text")
    other["blocks"].remove(gone)
    v = votes(base, [other])
    assert label(other) == "hybrid:m1" and sum(x["disagree"] for x in v) == 2
    assert {t for x in v if x["disagree"] for t in x["types"].values()} == {"text", "(gone)"}
    with tempfile.TemporaryDirectory() as tmp:
        f, g = Path(tmp) / "other.json", Path(tmp) / "gold.json"
        f.write_text(json.dumps(other), encoding="utf-8")
        main(["gold", str(GPDF), "-o", str(g), "--compare", str(f), "--top-pages", "1"])
        out = json.loads(g.read_text(encoding="utf-8"))
        assert all(2 in {x["page"] for x in b["prov"]} for b in out["blocks"])            # only the page in dispute (tie: the first)
        cand = [b for b in out["blocks"] if "candidates" in b]
        assert len(cand) >= 1 and cand[0]["candidates"]["rules"] != cand[0]["candidates"]["hybrid:m1"]
        main(["gold", str(GPDF), "-o", str(g), "--compare", str(f), "--pages", "1"])    # explicit pages win
        assert all(1 in {x["page"] for x in b["prov"]} for b in json.loads(g.read_text(encoding="utf-8"))["blocks"])
        assert evaluate(base, json.loads(g.read_text(encoding="utf-8")))["block_recall"] == 1.0   # extra keys are ignored by eval


def test_glossary_end_patterns_close_the_zone_on_a_block_that_is_no_heading():
    blocks = [_blk(1, 1, [50, 100, 127, 114], "Definizioni", bold=True),
              _blk(2, 1, [50, 130, 400, 144], "Franchigia: parte del danno a carico dell'Assicurato."),
              _blk(3, 1, [50, 160, 400, 174], "MODULO DI PROPOSTA"),
              _blk(4, 1, [50, 190, 400, 204], "Nome: Mario Rossi")]
    cfg = load_config()
    cfg["definitions"]["end_patterns"] = ["^MODULO DI PROPOSTA"]
    out = RuleNormalizer(cfg).definitions(deepcopy(blocks), {1: (595.0, 842.0)})
    assert [b.type for b in out] == ["text", "definition", "text", "text"]                 # "Nome: ..." is outside the zone
    out, _ = _glossary(deepcopy(blocks))                                                    # no end pattern: it runs on
    assert [b.type for b in out] == ["text", "definition", "text", "definition"]


def test_plain_text_page_is_cut_at_section_and_article_lines_only():
    text = "Art. 1 - Oggetto\nIl contratto vale 1.500 euro.\nArt. 2 - Durata\n1.2 non è un articolo\nSEZIONE II"
    page = Block("x1", "text", text, [Prov(1, [50, 100, 500, 600])], style={"plain_text": True, "n_lines": 5})
    other = Block("x2", "text", "Premessa\nArt. 2 - Durata", [Prov(1, [0, 0, 1, 1])], style={})     # no flag: untouched
    rules = RuleNormalizer(load_config())
    out = rules.split_inline_headings([page, other])
    assert [b.text for b in out] == ["Art. 1 - Oggetto", "Il contratto vale 1.500 euro.", "Art. 2 - Durata",
                                     "1.2 non è un articolo", "SEZIONE II", "Premessa\nArt. 2 - Durata"]
    assert rules.report["split_plain_page"] == 1


def test_note_in_brackets_before_an_article_is_split_off_so_the_heading_is_found():
    note = "(Disciplina valida se la durata è maggiore o uguale a due anni)"
    head = "Art. 1.2 – Durata e proroga dell’assicurazione"
    body = "Il contratto ha la durata indicata nella Polizza e si rinnova tacitamente di anno in anno."
    same_line = Block("x1", "text", f"{note} {head}\n{body}", [Prov(1, [50, 100, 500, 160])], style={"n_lines": 2})
    own_line = Block("x2", "text", f"{note}\n{head}\n{body}", [Prov(1, [50, 200, 500, 290])], style={"n_lines": 3})
    xref = Block("x3", "text", "(vedi sopra) ai sensi dell’Art. 1892 del Codice Civile la dichiarazione è nulla.",
                 [Prov(1, [50, 300, 500, 320])], style={})                       # no heading after the note
    plain = Block("x4", "text", f"Premessa del contratto.\n{note} {head}\n{body}", [Prov(1, [50, 400, 500, 460])],
                  style={"plain_text": True, "n_lines": 3})
    rules = RuleNormalizer(load_config())
    out = rules.headings(rules.split_inline_headings([same_line, own_line, xref, plain]))
    got = [(b.type, b.text, (b.heading_hint or {}).get("number"), "pre_note" in b.flags) for b in out]
    triple = [("text", note, None, True), ("heading", head, "1.2", False), ("text", body, None, False)]
    assert got[:3] == triple and got[3:6] == triple
    assert got[6] == ("text", xref.text, None, False)
    assert got[7][1] == "Premessa del contratto." and got[8:] == triple
    assert rules.report["split_pre_note"] == 3
    assert out[0].bbox[1] == 100 and out[0].bbox[3] == out[1].bbox[1] < out[2].bbox[3] == 160


def test_pymupdf_plain_text_fallback_keeps_the_text_the_fonts_extraction_lost():
    class Page:
        def get_text(self, mode="text"):
            if mode == "blocks":                    # fragments of a line come back glued
                return [(50, 100, 500, 140, "Allianz Periodical4Lifeè un prodotto\n", 0, 0), (0, 0, 1, 1, "", 1, 1)]
            return " \nAllianz Periodical4Life\nè un prodotto\n"
    from navisio_parsing.parsers import _plain_blocks
    assert _plain_blocks(Page()) == [([50, 100, 500, 140], "Allianz Periodical4Life\nè un prodotto")]


def test_glossary_term_on_its_own_line_inside_the_block():
    """Italiana with PyMuPDF: "ADEGUATEZZA\\ndefinition"; a short first line that is no term stays text."""
    blocks = [_blk(1, 1, [43, 57, 158, 80], "GLOSSARIO"),
              _blk(2, 1, [43, 127, 555, 170], "ADEGUATEZZA \nCaratteristica individuata dalla normativa in base\nalla quale"),
              _blk(3, 1, [43, 189, 537, 210], "ANNO ASSICURATIVO \nPeriodo che intercorre tra due ricorrenze anniversarie."),
              _blk(4, 1, [43, 222, 392, 240], "APPENDICE \nDocumento che forma parte integrante del contratto."),
              _blk(5, 1, [43, 255, 555, 290], "Il contratto vale\nper tutta la durata indicata in polizza e si rinnova.")]
    out, rep = _glossary(blocks)
    assert [(b.type, b.term) for b in out] == [("text", None), ("definition", "ADEGUATEZZA"),
                                               ("definition", "ANNO ASSICURATIVO"), ("definition", "APPENDICE"),
                                               ("text", None)]
    assert out[1].text == "Caratteristica individuata dalla normativa in base alla quale"
    assert rep["definitions_term_line"] == 3


def test_glossary_term_block_above_its_definition_and_alphabetical_check():
    """Docling: term heading, definition text below. The same shape out of alphabetical order is rejected."""
    def page(terms):
        bl = [Block("h", "heading", "Glossario", [Prov(1, [43, 60, 150, 75])])]
        for k, t in enumerate(terms):
            y = 100 + 50 * k
            bl += [Block(f"t{k}", "heading", t, [Prov(1, [43, y, 150, y + 12])]),
                   Block(f"d{k}", "text", f"Definizione numero {k} del termine.", [Prov(1, [43, y + 15, 500, y + 40])])]
        return bl
    out, rep = _glossary(page(["Appendice", "Beneficiario", "Carenza"]))
    assert [b.term for b in out if b.type == "definition"] == ["Appendice", "Beneficiario", "Carenza"]
    assert len(out) == 4 and rep["definitions_paired_stacked"] == 3
    out, rep = _glossary(page(["Dove vale la copertura", "Area Clienti", "Altre informazioni"]))
    assert all(b.type != "definition" for b in out) and rep["definitions_rejected_stacked"] == 3


def test_glossary_read_as_a_two_column_table_gives_one_definition_per_row():
    """Generali: the parser reads term | definition as a table; a list inside the cell becomes list items,
    and a table of fund names in the same zone is left alone."""
    gloss = Block("g", "table", "", [Prov(1, [20, 100, 576, 400])], rows=[
        ["Documenti", "Documenti, registri, schede, dischi, nastri, memorie esterne."],
        ["Esplosione", "Sviluppo di gas o vapori ad alta temperatura e pressione."],
        ["Franchigia", "Importo prestabilito che viene detratto dall'ammontare: - dell'Indennizzo; - del danno."],
        ["", "Continua la definizione precedente."]])
    funds = Block("f", "table", "", [Prov(1, [20, 450, 576, 500])], rows=[["Forza Bilanciata", "1,50%"],
                                                                            ["Forza Dinamica", "1,80%"]])
    head = _blk(1, 1, [20, 60, 200, 80], "Definizioni")
    out, rep = _glossary([head, gloss, funds])
    assert [(b.type, b.term) for b in out] == [("text", None), ("definition", "Documenti"), ("definition", "Esplosione"),
                                               ("definition", "Franchigia"), ("list_item", None), ("list_item", None),
                                               ("table", None)]
    assert out[3].text == "Importo prestabilito che viene detratto dall'ammontare:"
    assert out[5].text == "- del danno. Continua la definizione precedente."
    assert rep["definitions_from_table"] == 3


def test_text_layer_lines_are_cut_at_glued_terms_and_aligned_to_the_layout_blocks():
    """Allianz pp. 50-84: Docling (OCR) gives the blocks, the invisible text layer gives the text."""
    from navisio_parsing.parsers import _align, _cut_terms
    shorts = ["Capitale Assicurato", "Beneficiario", "Appendice"]
    assert _cut_terms("AppendiceDocumento", shorts) == [("Appendice", None), ("Documento", "Appendice")]
    assert _cut_terms("le Prestazioni Assicurative.Capitale Assicurato È l’importo", shorts) == [
        ("le Prestazioni Assicurative.", None), ("Capitale Assicurato", None), ("È l’importo", "Capitale Assicurato")]
    assert _cut_terms("Appendice del contratto", shorts) == [("Appendice del contratto", None)]   # goes on in lower case
    blocks = [Block("h1", "heading", "Appendice", [Prov(1, [64, 117, 112, 127])]),
              Block("t1", "text", "Do n so o t n s modificare alcuni aspetti", [Prov(1, [63, 135, 540, 158])]),  # OCR garbage
              Block("h2", "heading", "Beneficiario", [Prov(1, [63, 368, 118, 379])]),
              Block("t2", "text", "Ogni persona fisica o altro soggetto", [Prov(1, [63, 388, 539, 411])])]
    lines = [("Appendice", [[64, 118, 64, 130]], None), ("Documento", [], "Appendice"),
             ("che forma parte integrante", [[117, 137, 134, 150]], None), ("per", [[64, 390, 64, 402]], None),
             ("modificare alcuni aspetti", [], None), ("Beneficiario", [], None),
             ("Ogni persona", [], "Beneficiario"), ("fisica o altro soggetto", [], None)]
    # "per" is found at the wrong place (y 390, inside t2): order and words keep it in t1
    assert _align(lines, blocks) == [0, 1, 1, 1, 1, 2, 3, 3]


def test_text_from_layer_on_every_page_replaces_vlm_text_by_the_pdf_lines_inside_each_block():
    """Granite-Docling: blocks and types from the VLM, text from the PDF; a title taken for a picture becomes text,
    a block with nothing behind it is dropped, a table keeps its rows."""
    import tempfile
    import pymupdf
    from navisio_parsing.models import Document
    from navisio_parsing.parsers import text_from_layer
    with tempfile.TemporaryDirectory() as tmp:
        pdf = Path(tmp) / "p.pdf"
        d = pymupdf.open()
        pg = d.new_page(width=595, height=842)
        pg.insert_text((50, 60), "Glossario", fontsize=24)
        pg.insert_text((50, 120), "Assicurato - il soggetto il cui interesse", fontsize=10)
        pg.insert_text((50, 134), "è protetto dall'Assicurazione.", fontsize=10)   # base-14 font: no ’
        pg.insert_text((50, 300), "Cella A", fontsize=10)
        d.save(pdf)
        doc = Document("p", "granite", {1: (595.0, 842.0)}, [
            Block("f", "figure", "", [Prov(1, [45, 35, 200, 66])]),
            Block("t", "text", "Assicurato - il soggetto il cui interese e protetto dall'Assicurazione.",
                  [Prov(1, [45, 108, 400, 140])]),
            Block("x", "text", "testo inventato", [Prov(1, [45, 500, 300, 520])]),
            Block("tb", "table", "", [Prov(1, [45, 290, 300, 305])], rows=[["Cella A"]])])
        out, n = text_from_layer(doc, pdf, 0.9, all_pages=True)
    assert [(b.type, b.text) for b in out.blocks] == [
        ("text", "Glossario"),
        ("text", "Assicurato - il soggetto il cui interesse\nè protetto dall'Assicurazione."),
        ("table", "")]
    assert n == 2


def test_pattern_entry_below_a_term_heading_is_that_terms_definition():
    blocks = [Block("g", "heading", "Glossario", [Prov(1, [63, 60, 150, 72])]),
              Block("a", "heading", "Scheda di polizza", [Prov(1, [64, 140, 150, 152])]),
              Block("b", "text", "Documento che fornisce la prova del Contratto.", [Prov(1, [64, 162, 326, 172])]),
              Block("c", "heading", "Set informativo", [Prov(1, [64, 187, 139, 198])]),
              Block("d", "text", "Documentazione precontrattuale composto da: il KID e il DIP.", [Prov(1, [63, 208, 540, 231])]),
              Block("e", "heading", "SICAV", [Prov(1, [63, 246, 97, 258])]),
              Block("f", "text", "Società di Investimento a Capitale Variabile.", [Prov(1, [63, 267, 540, 316])])]
    out, _ = _glossary(blocks)
    assert [(b.term, b.text[:20]) for b in out if b.type == "definition"] == [
        ("Scheda di polizza", "Documento che fornis"), ("Set informativo", "Documentazione preco"),
        ("SICAV", "Società di Investime")]


def _structure(blocks, pages=None, raw=None):
    rules = RuleNormalizer(load_config())
    out = rules.structure(blocks, pages or {1: (595.0, 842.0), 2: (595.0, 842.0)}, raw)
    return out, rules.report


def test_structure_toc_entries_after_the_index_title_and_from_a_document_index_table():
    blocks = [_blk(1, 1, [30, 40, 120, 70], "Indice"),
              _blk(2, 1, [30, 90, 500, 100], "Glossario 4 di 46"),
              _blk(3, 1, [30, 110, 500, 120], "Sezione 1 - Norme comuni 8 di 46"),
              Block("t", "table", "", [Prov(2, [30, 50, 500, 90])], rows=[["Art. 1 Oggetto", "5"], ["Art. 2 Durata", "6"]],
                    style={"document_index": True})]
    out, rep = _structure(blocks)
    assert [(b.type, b.text) for b in out] == [("text", "Indice"), ("toc_entry", "Glossario 4 di 46"),
                                               ("toc_entry", "Sezione 1 - Norme comuni 8 di 46"),
                                               ("toc_entry", "Art. 1 Oggetto 5"), ("toc_entry", "Art. 2 Durata 6")]
    assert rep["toc_entries"] == 4


def test_structure_form_fields_on_a_page_dense_with_labels_only():
    labels = ["COGNOME E NOME", "CODICE FISCALE", "PARTITA IVA", "DATA DI NASCITA", "COMUNE DI NASCITA",
              "PROV.", "INDIRIZZO", "CAP", "Estero (specificare) ________"]
    form = [_blk(i, 1, [30, 50 + 20 * i, 200, 60 + 20 * i], t) for i, t in enumerate(labels)]
    normal = [_blk(20 + i, 2, [30, 50 + 20 * i, 200, 60 + 20 * i], t) for i, t in enumerate(["PREMIO", "Il premio si paga in rate."])]
    out, rep = _structure(form + normal)
    assert [b.type for b in out] == ["form_field"] * 9 + ["text", "text"] and rep["form_pages"] == 1


def test_structure_notice_formula_and_example_are_one_block_each():
    """Generali "Valore intero": the explanation box is a notice with its text, then a formula, then the example
    with its lines; all three are children of the definition."""
    d = Block("d", "definition", "Forma di assicurazione che copre la totalità delle cose.", [Prov(1, [30, 80, 500, 100])],
              term="Valore intero")
    blocks = [_blk(1, 1, [30, 40, 500, 60], "Avvertenza: la modifica dei beneficiari deve essere comunicata."), d,
              Block("n", "heading", "Come funziona la regola proporzionale?", [Prov(1, [30, 110, 300, 120])]),
              _blk(2, 1, [30, 125, 500, 135], "In caso di Assicurazione parziale si applica la seguente formula:"),
              _blk(3, 1, [30, 140, 500, 150], "Danno liquidabile = Danno accertato * (Somma assicurata/Valore)"),
              _blk(4, 1, [30, 155, 120, 165], "ESEMPIO:"),
              Block("l1", "list_item", "- Somma assicurata: 20.000,00 euro", [Prov(1, [30, 170, 500, 180])]),
              _blk(5, 1, [30, 185, 500, 195], "DANNO ACCERTATO: 3.000,00 euro"),
              Block("h", "heading", "Villa isolata", [Prov(1, [30, 210, 300, 220])])]
    out, rep = _structure(blocks)
    assert [b.type for b in out] == ["notice", "definition", "notice", "formula", "example", "heading"]
    assert out[2].text == "Come funziona la regola proporzionale?\nIn caso di Assicurazione parziale si applica la seguente formula:"
    assert out[4].text == "ESEMPIO:\n- Somma assicurata: 20.000,00 euro\nDANNO ACCERTATO: 3.000,00 euro"
    assert [c.type for c in out[1].style["_children"]] == ["notice", "formula", "example"]


def test_structure_key_value_grid_of_a_dip_box_but_not_a_two_column_page():
    grid = [Block("k1", "heading", "Premio", [Prov(1, [40, 100, 150, 112])]),
            _blk(1, 1, [190, 95, 560, 120], "Il premio si paga alla firma."),
            Block("k2", "heading", "Rimborso", [Prov(1, [40, 200, 150, 212])]),
            _blk(2, 1, [190, 195, 560, 215], "Il rimborso spetta in caso di recesso."),
            Block("li", "list_item", "• entro 30 giorni", [Prov(1, [190, 218, 560, 228])])]
    out, rep = _structure(grid)
    assert [(b.type, b.key, b.text) for b in out] == [
        ("key_value", "Premio", "Il premio si paga alla firma."),
        ("key_value", "Rimborso", "Il rimborso spetta in caso di recesso."), ("list_item", None, "• entro 30 giorni")]
    assert [c.id for c in out[1].style["_children"]] == ["li"] and rep["key_values"] == 2
    two_col = [Block("h1", "heading", "SEZIONE A", [Prov(1, [40, 100, 150, 112])]),
               _blk(3, 1, [40, 115, 280, 200], "Un paragrafo lungo nella colonna sinistra che continua per molte righe."),
               Block("h2", "heading", "SEZIONE B", [Prov(1, [40, 210, 150, 222])]),
               _blk(4, 1, [300, 100, 560, 220], "La colonna destra con il suo testo.")]
    out, rep = _structure(two_col)
    assert all(b.type != "key_value" for b in out) and not rep["key_values"]


def test_structure_aliases_children_emphasis_and_section_path():
    d1 = Block("d1", "definition", "il periodo iniziale:", [Prov(1, [30, 100, 500, 110])], term="Carenza - Termini di Carenza")
    li = Block("li", "list_item", "- per le malattie;", [Prov(1, [30, 112, 500, 120])])
    d2 = Block("d2", "definition", "la persona assicurata.", [Prov(1, [30, 130, 500, 140])], term="Assicurato (c.d. Insured)")
    d3 = Block("d3", "definition", "contratto.", [Prov(1, [30, 150, 500, 160])], term="Commissioni (o di performance)")
    sec = Block("s", "heading", "Sezione 4 Tutela", [Prov(1, [30, 200, 300, 210])], heading_hint={"marker": "section", "number": "4"})
    cl = Block("c", "heading", "4.1 Oggetto", [Prov(1, [30, 220, 300, 230])], heading_hint={"marker": "clause", "number": "4.1"})
    body = Block("b", "text", "Sono esclusi i danni causati da dolo dell'Assicurato o del Contraente.",
                 [Prov(1, [30, 240, 500, 260])], style={"bold": True})
    out, _ = _structure([d1, li, d2, d3, sec, cl, body])
    assert out[0].aliases == ["Termini di Carenza"] and out[1].aliases == ["Insured"] and out[2].aliases == []
    assert out[0].text == "il periodo iniziale:\n- per le malattie;"      # the list of an entry is part of it
    assert all("_children" not in b.style for b in out)
    assert "legal_emphasis" in body.flags
    assert (sec.section_path, cl.section_path, body.section_path) == (None, "Sezione 4 Tutela", "Sezione 4 Tutela > 4.1 Oggetto")


def test_evaluation_sees_structure_types_as_the_old_ones_when_the_gold_has_none():
    from navisio_parsing.evaluate import legacy_view
    doc = {"blocks": [{"type": "key_value", "key": "Premio", "text": "Si paga alla firma.", "prov": []},
                      {"type": "toc_entry", "text": "Art. 1 5", "prov": []},
                      {"type": "example", "text": "Esempio", "prov": []},
                      {"type": "notice", "text": "Avvertenza: leggere.", "prov": []}]}
    assert [(b["type"], b["text"]) for b in legacy_view(doc)["blocks"]] == [
        ("heading", "Premio"), ("text", "Si paga alla firma."), ("list_item", "Art. 1 5"), ("heading", "Esempio"),
        ("text", "Avvertenza: leggere.")]


def test_carrier_check_accepts_the_template_and_every_carrier_and_catches_typos():
    import tempfile
    from navisio_parsing.carrier_check import check_carrier
    for f in (ROOT / "config" / "carriers").glob("*.yaml"):
        assert check_carrier(f)[0] == [], f
    bad = ("meta: {name: X, products: [P], documents: [p.pdf], text_layer: true, onboarded: 2026-11-10}\n"
           "margin_pattern: ['x']\n"                                 # typo: margin_patterns
           "margins: {repeat_min_ratio: low}\n"                       # string instead of number
           "boilerplate_patterns: ['(unclosed']\n"
           "definitions: {entry_patterns: ['^(\\w+):'], end_markers: [chapter]}\n")
    with tempfile.TemporaryDirectory() as tmp:
        p = Path(tmp) / "x.yaml"
        p.write_text(bad, encoding="utf-8")
        errors, _ = check_carrier(p)
    assert any("unknown key 'margin_pattern'" in e for e in errors)
    assert any("margins.repeat_min_ratio" in e for e in errors)
    assert any("boilerplate_patterns[0]" in e for e in errors)
    assert any("(?P<term>" in e for e in errors)
    assert any("end_markers: 'chapter'" in e for e in errors)
    assert len(errors) == 5


def test_carrier_meta_block_is_not_counted_as_rule_lines():
    from navisio_parsing.config import _rule_lines
    text = "# comment\nmeta:\n  name: X\n  notes: y\n\nmargins:\n  repeat_min_ratio: 0.1\ndocling: {ocr: false}\n"
    assert _rule_lines(text) == 3
    assert "meta" not in load_config("zurich") and load_config("zurich")["_meta"]["products"]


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
