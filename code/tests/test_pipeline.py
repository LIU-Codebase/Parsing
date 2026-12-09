"""End-to-end checks on the synthetic sample. Run: python tests/test_pipeline.py (or pytest)."""
import json
import re
import sys
from copy import deepcopy
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent            # code/
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))
SAMPLES = ROOT.parent / "data" / "samples"

from navisio_parsing import evaluate, run  # noqa: E402
from navisio_parsing.config import load_config  # noqa: E402
from navisio_parsing.models import Block, Document, Prov  # noqa: E402
from navisio_parsing.parsers import page_texts  # noqa: E402
from navisio_parsing.quality import _next_clause, agreement, quality  # noqa: E402
from navisio_parsing.rules import RuleNormalizer  # noqa: E402

PDF = SAMPLES / "sample_cga.pdf"
DJSON = SAMPLES / "docling_json" / "sample_cga.json"
GOLD = json.loads((SAMPLES / "gold" / "sample_cga.json").read_text(encoding="utf-8"))
KEYS = ["block_f1", "text_similarity", "heading_f1", "order_adjacent", "merge_accuracy", "table_cell_accuracy"]

GPDF = SAMPLES / "sample_glossary.pdf"
GGOLD = json.loads((SAMPLES / "gold" / "sample_glossary.json").read_text(encoding="utf-8"))
GKEYS = ["block_f1", "text_similarity", "heading_f1", "order_adjacent", "merge_accuracy",
         "definition_precision", "definition_recall", "definition_f1", "term_accuracy"]


def score(doc, gold=GOLD, keys=KEYS):
    res = evaluate(doc.to_dict(), gold)
    return {k: res[k] for k in keys}


def gscore(doc):
    return score(doc, GGOLD, GKEYS)


def test_rules_pymupdf():
    s = score(run(PDF, "pymupdf"))
    assert s["block_f1"] == 1.0 and s["order_adjacent"] == 1.0, s


def test_rules_docling_json_recovers_text_box():
    doc = run(DJSON, "docling", pdf=PDF)
    assert doc.report["rules_fired"].get("text_recovered") == 1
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
    doc = run(GPDF, "pymupdf")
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
    for b in run(GPDF, "pymupdf").blocks:
        if b.type == "definition":
            assert b.term in raw and b.text in raw, (b.term, b.text)


def test_glossary_term_at_page_bottom_gets_its_own_definition():
    doc = run(GPDF, "pymupdf")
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
    assert not any(b.type == "definition" for b in out)           # headers/footers still there: bands skipped
    out, _ = _glossary(blocks)                                    # margins already removed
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


# ---- quality scorecard (no gold) and agreement between systems ----
def _qd(pdf):
    d = run(pdf, "pymupdf").to_dict()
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


def test_quality_does_not_blame_the_output_for_the_document():
    hint = lambda n: {"marker": "clause", "number": n}
    heads = lambda ns: [_qb(i, "heading", t, heading_hint=hint(n)) for i, (n, t) in enumerate(ns)]
    # 7.1 -> 7.1.2 with no 7.1.1 in the PDF, and a typo ("9.61"): gaps of the document, not errors
    raw = {1: "7.1 Coperture\n7.1.2 Limiti\n9.6 Sinistri\n9.61 Contatti\n9.6.2 Denuncia\n"}
    q = quality({"blocks": heads([("7.1", "7.1 Coperture"), ("7.1.2", "7.1.2 Limiti"), ("9.6", "9.6 Sinistri"),
                                  ("9.61", "9.61 Contatti"), ("9.6.2", "9.6.2 Denuncia")])}, raw, {})
    assert q["details"]["clause_sequence_ok"]["n_out_of_sequence"] == 0, q["details"]["clause_sequence_ok"]
    assert q["details"]["clause_sequence_ok"]["n_document_gaps"] == 4      # 7.1.2 -> 9.6 is a gap of the text too
    # a missing title that is in the PDF, and an amount read as a clause, stay errors
    raw = {1: "31.2 Termine\n31.3 Interessi\n31.4 Pagamento\n50.000 € per danni\n2.000 € per periti\n"}
    q = quality({"blocks": heads([("31.2", "31.2 Termine"), ("31.4", "31.4 Pagamento"),
                                  ("50.000", "50.000 € per danni"), ("2.000", "2.000 € per periti")])}, raw, {})
    assert q["details"]["clause_sequence_ok"]["n_out_of_sequence"] == 3, q["details"]["clause_sequence_ok"]
    # the same term in two glossaries is not suspect; twice in one glossary it is
    defs = [_qb(1, "definition", "parte del danno a carico", term="Franchigia", glossary="GLOSSARIO"),
            _qb(2, "definition", "importo che resta a carico", term="Franchigia", glossary="Glossario cyber"),
            _qb(3, "definition", "somma massima indennizzata", term="Massimale", glossary="GLOSSARIO"),
            _qb(4, "definition", "altra somma massima indennizzata", term="Massimale", glossary="GLOSSARIO")]
    assert quality({"blocks": defs}, None, {})["details"]["definitions_suspect_share"]["n_suspect"] == 2
    # verbatim: a ligature and a list marker are not errors; an icon read by OCR is counted apart, garbage is not
    raw = {1: "L’assicurazione ha eﬀetto dalle ore 24\na. Il premio è annuale\n" + "testo della pagina " * 5}
    blocks = [_qb(1, "text", "L'assicurazione ha effetto dalle ore 24"), _qb(2, "text", "Il premio è annuale"),
              _qb(3, "text", "X"), _qb(4, "text", "自")]
    q = quality({"blocks": blocks}, raw, {})
    v = q["details"]["verbatim_rate"]
    assert v["n_not_found"] == 1 and v["n_ocr_only"] == 1 and v["not_found"][0]["id"] == "q4", v


def test_page_check_ignores_soft_hyphens_removed_footers_and_empty_pages():
    from collections import Counter
    from navisio_parsing.checks import page_coverage
    blk = Block("b1", "text", "Il danno indirettamente causato al terzo " * 3, [Prov(1, [0, 0, 10, 10])])
    raw = {1: ("Il danno indiret\xad\ntamente causato al terzo " * 3) + "\nPagina 22 di\n122\n", 2: "NOTES\n"}
    pc = page_coverage([blk], raw, set(), [], 0.95, {1: Counter({"pagina": 1, "22": 1, "di": 1, "122": 1})})
    assert pc["per_page"][1] == 1.0 and pc["pages_below_threshold"] == [], pc


def test_general_rules_for_new_layouts():
    from navisio_parsing.rules import _not_a_clause
    # an amount or a decimal is not a clause number; 2.10 and 9.61 are
    assert _not_a_clause("50.000", " € per danni") and _not_a_clause("2.05", " Titolo") and _not_a_clause("6.5", " % annuo")
    assert not _not_a_clause("2.10", " Oggetto") and not _not_a_clause("9.61", " Contatti")
    rn = RuleNormalizer(load_config())
    # a table split over two pages: each toc entry keeps its page; a spanning cell repeated is kept once
    t1 = Block("t", "table", "", [Prov(13, [50, 100, 500, 700])], rows=[["Art. 1 Oggetto", "3", "3"], ["Art. 2 Durata", "4", "4"]])
    t2 = Block("u", "table", "", [Prov(14, [50, 80, 500, 600])], rows=[["Art. 9 Recesso", "46", "46"]])
    merged = rn.merge_tables([t1, t2])
    merged[0].style["document_index"] = True
    toc = rn._toc(merged, {13: (595, 842), 14: (595, 842)}, rn.cfg["structure"])
    assert [(b.text, b.page) for b in toc] == [("Art. 1 Oggetto 3", 13), ("Art. 2 Durata 4", 13), ("Art. 9 Recesso 46", 14)], \
        [(b.text, b.page) for b in toc]
    # a footer whose digits change, on a run of consecutive pages of a long document, is removed
    pages = {p: (595, 842) for p in range(1, 101)}
    foot = [Block(f"f{p}", "text", f"Via Po,{p} - Roma Capitale Sociale Euro {p}", [Prov(p, [50, 820, 500, 835])])
            for p in range(40, 47)]
    body = [Block(f"b{p}", "text", "Testo del contratto", [Prov(p, [50, 300, 500, 320])]) for p in range(40, 47)]
    assert all(b.id.startswith("b") for b in rn.remove_margins(foot + body, pages))
    # stray OCR symbols absent from the text layer are dropped, text is not
    raw = Document("d", "pymupdf", {1: (595, 842)}, [Block("r", "text", "Che cosa è assicurato", [Prov(1, [0, 0, 9, 9])])])
    kept = rn.drop_ocr_symbols([Block("x", "text", "自", [Prov(1, [0, 0, 9, 9])]),
                                Block("y", "text", "Che cosa è assicurato", [Prov(1, [0, 9, 9, 18])])], raw)
    assert [b.id for b in kept] == ["y"]


def test_glossary_named_by_running_header_and_version_choice():
    from navisio_parsing.dynamic import glossary_score
    cfg = load_config()
    cfg["definitions"]["zone_from_headers"] = True
    rn = RuleNormalizer(cfg)
    pages = {p: (595, 842) for p in range(1, 21)}
    heads = [Block(f"h{p}", "page_header", "Glossario", [Prov(p, [50, 20, 200, 35])]) for p in (7, 8)]
    terms = ["ASSICURATO", "ASSICURAZIONE", "FRANCHIGIA", "MASSIMALE", "SINISTRO"]
    body = [b for i, t in enumerate(terms) for b in (
        Block(f"t{i}", "heading", t, [Prov(7 + i // 3, [50, 100 + 60 * (i % 3), 300, 115 + 60 * (i % 3)])]),
        Block(f"d{i}", "text", f"La definizione del termine {t.lower()} nel contratto.",
              [Prov(7 + i // 3, [50, 120 + 60 * (i % 3), 500, 140 + 60 * (i % 3)])]))]
    out = rn.definitions(rn.remove_margins(heads + body, pages), pages)
    defs = [b for b in out if b.type == "definition"]
    assert [b.term for b in defs] == terms and all(b.glossary == "Glossario" for b in defs), [(b.term, b.glossary) for b in out]
    # the score rewards terms in alphabetical order
    doc = {"blocks": [{"type": "definition", "term": t, "glossary": "G"} for t in terms]}
    q = {"details": {"definitions_suspect_share": {"n_suspect": 0}}}
    assert glossary_score(doc, q)["score"] == 5


def test_model_answers_are_checked_and_titles_scored():
    from navisio_parsing.dynamic import headings_score, parse_answer
    ans = json.dumps({"versions": [
        {"overrides_yaml": "margins:\n  top: 0.1\nmargin_patterns: ['^Copia per il Cliente$']\n", "reason": "a"},
        {"overrides_yaml": "margins:\n  topp: 0.1\n", "reason": "typo in a key"},
        {"overrides_yaml": "heading_patterns:\n- {marker: article, regex: '^(RCL\\\\. \\\\d+'}\n", "reason": "bad regex"},
        {"overrides_yaml": "definitions:\n  end_markers!: [section]\ndocling:\n  ocr: false\n", "reason": "b"}]})
    ok, bad = parse_answer(ans)
    assert [v["overrides"] for v in ok] == [{"margins": {"top": 0.1}, "margin_patterns": ["^Copia per il Cliente$"]},
                                           {"definitions": {"end_markers!": ["section"]}}], ok   # docling.ocr dropped
    assert len(bad) == 2
    hint = lambda m, n: {"marker": m, "number": n}
    doc = {"blocks": [_qb(i, "heading", "t", heading_hint=hint(m, n)) for i, (m, n) in
                      enumerate([("article", "1"), ("article", "2"), ("article", "3"), ("article", "1"), ("section", "II"), ("section", "III")])]}
    q = {"details": {"clause_sequence_ok": {"n_document_gaps": 0}}}
    assert headings_score(doc, q) == {"titles": 6, "in_sequence": 3, "out_of_sequence": 1, "listed_titles": 0,
                                      "listed_found": 0, "score": 1}
    # the titles the document lists itself (bookmarks, printed toc): found ones count, missing ones count against
    doc["report"] = {"evidence": {"bookmarks": 4, "toc_titles": 3, "toc_offset": None, "matched": {"bookmark": 3}}}
    assert headings_score(doc, q)["score"] == 1 + 3 - 1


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
    same = agreement(d, deepcopy(d), load_config()["quality"])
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
        out.write_text(json.dumps(run(GPDF, "pymupdf").to_dict()), encoding="utf-8")
        main(["quality", str(out), "--pdf", str(GPDF), "--compare", str(out), "-o", str(Path(tmp) / "q.json")])
        res = json.loads((Path(tmp) / "q.json").read_text(encoding="utf-8"))
        assert res["agreement"]["metrics"]["type_agreement"] == 1.0 and "details" in res["quality"]
        main(["bench", str(SAMPLES), "--out", str(Path(tmp) / "b")])
        header = (Path(tmp) / "b" / "results.csv").read_text(encoding="utf-8").splitlines()[0]
        assert "verbatim_rate" in header and "quality_warnings" in header


def test_zurich_carrier_removes_the_numbered_footer_and_the_page_check_does_not_count_it_as_lost():
    cfg = load_config("zurich")
    pages = {p: (595.0, 842.0) for p in range(1, 4)}
    foot = lambda i, p, n: _blk(i, p, [50, 800, 400, 824], f"{n} di 52 modello P.0397.DPA - ed. 03.2023\nUltimo Aggiornamento: marzo 2023")
    body = _blk(9, 2, [50, 400, 400, 414], "3 di 52 modello P.0397.DPA - ed. 03.2023 citato nel testo")
    rules = RuleNormalizer(cfg)
    out = rules.remove_margins([foot(1, 1, 1), foot(2, 2, 2), body], pages)           # only 2 of 3 pages: not "repeated"
    assert [b.id for b in out] == ["x9"] and rules.report["margin_removed_pattern"] == 2
    assert "ultimo aggiornamento: marzo #" in rules.removed_margin_keys                 # its second line too


def test_gold_template_from_the_disagreement_between_systems():
    import tempfile
    from navisio_parsing.cli import main
    from navisio_parsing.quality import label, votes
    base = run(GPDF, "pymupdf").to_dict()
    other = deepcopy(base)
    other["parser"] = "docling"
    victim = next(b for b in other["blocks"] if b["prov"][0]["page"] == 2 and b["type"] == "definition")
    victim["type"] = "text"
    gone = next(b for b in other["blocks"] if b["prov"][0]["page"] == 3 and b["type"] == "text")
    other["blocks"].remove(gone)
    v = votes(base, [other])
    assert label(other) == "docling" and sum(x["disagree"] for x in v) == 2
    assert {t for x in v if x["disagree"] for t in x["types"].values()} == {"text", "(gone)"}
    with tempfile.TemporaryDirectory() as tmp:
        f, g = Path(tmp) / "other.json", Path(tmp) / "gold.json"
        f.write_text(json.dumps(other), encoding="utf-8")
        main(["gold", str(GPDF), "--parser", "pymupdf", "-o", str(g), "--compare", str(f), "--top-pages", "1"])
        out = json.loads(g.read_text(encoding="utf-8"))
        assert all(2 in {x["page"] for x in b["prov"]} for b in out["blocks"])            # only the page in dispute (tie: the first)
        cand = [b for b in out["blocks"] if "candidates" in b]
        assert len(cand) >= 1 and cand[0]["candidates"]["rules"] != cand[0]["candidates"]["docling"]
        main(["gold", str(GPDF), "--parser", "pymupdf", "-o", str(g), "--compare", str(f), "--pages", "1"])    # explicit pages win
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


def test_text_from_layer_on_every_page_replaces_the_parser_text_by_the_pdf_lines_inside_each_block():
    """all_pages: blocks and types from the layout parser, text from the PDF; a title taken for a picture becomes
    text, a block with nothing behind it is dropped, a table keeps its rows."""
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
        doc = Document("p", "docling", {1: (595.0, 842.0)}, [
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


def test_ocr_only_on_the_pages_that_need_it_and_broken_ocr_text_is_flagged(tmp_path=None):
    import shutil
    import tempfile
    import pymupdf
    from navisio_parsing.parsers import ocr_text_quality, pages_needing_ocr, parse_docling
    from navisio_parsing.quality import quality_state
    assert ocr_text_quality("Il contratto è stipulato per 1.000,00 € (art. 5).") == 1.0
    assert ocr_text_quality("l1x#q rn0d qwrtp zzk 3a4b") < 0.5 and ocr_text_quality("  ") is None
    tmp = Path(tmp_path or tempfile.mkdtemp())
    assert pages_needing_ocr(PDF) == {}                      # a text layer on every page
    with pymupdf.open(PDF) as d:
        d.new_page()                                         # a page without a text layer, like a scan
        d.save(tmp / "scan.pdf")
        n = len(d)
    assert pages_needing_ocr(tmp / "scan.pdf") == {n: "no text layer"}
    # an OCR part (here the same conversion saved as <stem>.ocr_1-1.json) replaces the blocks of its pages
    shutil.copy(DJSON, tmp / "s.json")
    shutil.copy(DJSON, tmp / "s.ocr_1-1.json")
    base = parse_docling(DJSON)
    doc = parse_docling(tmp / "s.json")
    assert len(doc.blocks) == len(base.blocks)
    assert all(("ocr_page" in b.flags) == (b.page == 1) for b in doc.blocks)
    rep = run(tmp / "s.json", "docling", pdf=PDF).report
    assert rep["ocr_pages"][1]["text_quality"] > 0.85 and not rep["ocr_pages"][1]["flagged"]
    q = {"metrics": {"text_kept": 1.0}, "details": {}}
    st = quality_state(q, None, {"doubtful_pages_max_share": 0.5}, 4, {2: {"flagged": True}, 3: {"flagged": False}})
    assert st["doubtful_pages"] == [2] and st["state"] == "safe"


def test_memory_cache_fingerprint_profiles_and_statistics(tmp_path=None):
    import tempfile
    from navisio_parsing.profiles import Memory, _keys, fingerprint, similarity
    fp = fingerprint(PDF)
    assert fp and fp[-1].startswith("f:")
    a = ["m:zeta assicurazioni", "m:pagina # di #", "f:Arial@10"]
    assert similarity(a, a) == 1.0 and similarity(a, ["f:Arial@10"]) == 0.0     # the font alone is not a layout
    assert _keys({"headings": {"patterns": ["x"]}, "definitions": {"end_markers!": []}}) == \
        ["headings.patterns", "definitions.end_markers"]
    mem = Memory(tempfile.mkdtemp())
    mem.remember("old", "s1", a, {"margins": {"repeat_min_run": 3}}, "model", "safe")
    mem.remember("other", "s2", ["m:altro", "f:Arial@10"], {"headings": {"patterns": ["^x(\\d)"]}}, "model", "safe")
    new_edition = ["m:zeta assicurazioni", "m:pagina # di #", "m:edizione #/#", "f:Arial@10"]
    assert [p["doc_id"] for _, p in mem.similar(new_edition)] == ["old"]
    mem.remember("new", "s3", new_edition, {}, "general", "safe", reused=[("old", False)])
    assert Memory(mem.dir).profiles["old"]["losses"] == 1                       # stored on disk
    assert dict(mem.key_stats()) == {"margins.repeat_min_run": 1, "headings.patterns": 1}
    assert "margins.repeat_min_run" in mem.hint()
    mem.store_output("s3", "r1", {"x": 1})
    assert mem.cached("s3", "r1") == {"x": 1} and mem.cached("s3", "r2") is None   # other rules: no cache


def test_process_runs_every_step_and_returns_the_cached_output_the_second_time():
    import shutil
    import tempfile
    from navisio_parsing.process import process
    from navisio_parsing.profiles import Memory, file_hash, fingerprint
    mem = Memory(tempfile.mkdtemp())
    sha = file_hash(PDF)
    mem.conversion(sha).parent.mkdir(parents=True)
    shutil.copy(DJSON, mem.conversion(sha))                  # the Docling conversion, done once per file
    mem.remember("same_layout", "x", fingerprint(PDF), {"margins": {"repeat_min_run": 4}}, "model", "safe")
    logs = []
    doc = process(PDF, memory_dir=mem.dir, use_model=False, log=logs.append)
    pr = doc["report"]["process"]
    assert pr["signature"]["similar"][0]["doc_id"] == "same_layout"
    assert pr["rules"]["versions_tried"] == 1 and pr["rules"]["source"] in ("memory", "general")
    assert pr["state"]["state"] in ("safe", "uncertain", "failed") and not pr["cache"]
    assert Memory(mem.dir).profiles["sample_cga"]["sha256"] == sha
    again = process(PDF, memory_dir=mem.dir, use_model=False, log=logs.append)
    assert again["report"]["process"]["cache"] and again["blocks"] == doc["blocks"]


def test_model_regex_escaped_twice_is_repaired_and_a_version_may_not_remove_real_headings():
    from navisio_parsing.dynamic import _lost_headings, _unescape
    assert _unescape({"p": ["^Art\\\\.\\\\s*(\\\\d+)", "[^\\\\n]"]}) == {"p": ["^Art\\.\\s*(\\d+)", "[^\\n]"]}
    h = lambda t, p: {"type": "heading", "text": t, "prov": [{"page": p}]}   # noqa: E731
    base = {"blocks": [h("Come presentare reclami?", 3)] + [h("Polizza Casa", p) for p in range(1, 6)]}
    assert _lost_headings({"blocks": []}, base) == ["come presentare reclami"]    # the running title may go
    assert _lost_headings({"blocks": [{"type": "definition", "term": "Come presentare reclami?", "text": "x"}]},
                          base) == []


def test_prompt_shows_glossaries_and_tables_as_read():
    from navisio_parsing.dynamic import glossary_lines, table_lines
    terms = ["Assicurato", "Contraente", "Franchigia", "Indennizzo", "Polizza", "Sinistro"]
    doc = {"blocks": [_qb(0, "heading", "GLOSSARIO", page=2),
                      _qb(1, "heading", "Definizioni", page=9),
                      *[_qb(i + 2, "definition", f"il significato di {t.lower()} nel contratto", page=9, term=t,
                            glossary="Definizioni", flags=["definition_stacked"]) for i, t in enumerate(terms)],
                      *[_qb(i + 20, "text", f"{t}: il significato di {t.lower()}", page=3) for i, t in enumerate(terms)],
                      _qb(40, "table", "", page=4, rows=[[t + ":", "il significato"] for t in terms]),
                      _qb(41, "table", "", page=5, rows=[["10%", "500 euro"], ["20%", "1.000 euro"]])]}
    cfg = load_config()
    found, titles, entries = glossary_lines(doc, cfg)
    assert "6 definitions, 6 in alphabetical order, read as stacked 6" in found, found
    assert "p2 \"GLOSSARIO\": 0 definitions" in titles and "p9 \"Definizioni\": 6 definitions" in titles, titles
    assert "page 3: 6 lines, mostly 'Term: text'" in entries, entries
    tables = table_lines(doc, cfg).splitlines()
    assert tables[0].startswith("- page 4: 6x2") and "100% (6 in alphabetical order)" in tables[0], tables
    assert tables[1].startswith("- page 5: 2x2") and "0%" in tables[1], tables
    assert "il significato" not in glossary_lines(doc, cfg, texts=False)[0]       # no definition text to the cloud


def test_glossary_table_terms_and_why_a_table_was_not_read_and_the_prompt_shows_that_page():
    from navisio_parsing.dynamic import problem_pages
    from navisio_parsing.rules import RuleNormalizer
    terms = ["Assicurato", "Contraente", "Franchigia", "Indennizzo", "Polizza", "Sinistro"]
    table = lambda first: [Block("h", "heading", "GLOSSARIO", [Prov(1, [50, 50, 200, 60])]),
                           Block("t", "table", "", [Prov(1, [50, 80, 500, 400])],
                                 rows=[[first(t), f"il soggetto o la cosa che il contratto chiama {t.lower()}"]
                                       for t in terms]),
                           Block("a", "text", "Art. 1 - Oggetto", [Prov(2, [50, 50, 200, 60])])]
    pages_wh = {1: (595, 842), 2: (595, 842)}
    # "Term:" in the first cell of a glossary table is a term: the colon is its separator
    out = RuleNormalizer(load_config()).definitions(table(lambda t: t + ":"), pages_wh)
    assert [b.term for b in out if b.type == "definition"] == terms
    # first cells in lower case are no terms: the table stays a table, and the rules say why
    rn = RuleNormalizer(load_config())
    out = rn.definitions(table(str.lower), pages_wh)
    assert not [b for b in out if b.type == "definition"]
    why = {t["what"]: t["why"] for t in rn.trace}
    assert 'opened by "GLOSSARIO", closed on page 2 by a article heading' in why["glossary zone"], why
    assert ("0 of 6 rows have a term" in why["table in a glossary zone"]
            and "does not start with a capital 6" in why["table in a glossary zone"]), why
    assert rn._term_problem("Assicurato:", load_config()["definitions"]).startswith("ends with ':' (fixed in the code")
    assert rn._term_problem("Assicurato", load_config()["definitions"]) is None
    doc = {"blocks": [b.to_dict() for b in out], "report": {"rules_trace": rn.trace}}
    pages = problem_pages(doc, load_config())
    assert pages.startswith("--- page 1 (glossary title \"GLOSSARIO\" with no definitions after it)"), pages
    assert "table 6x2: [assicurato |" in pages and "0 of 6 rows have a term" in pages, pages
    assert "assicurato" not in problem_pages(doc, load_config(), texts=False)    # no document text to the cloud


def test_cloud_model_needs_the_users_key_in_the_environment():
    import os
    from navisio_parsing.dynamic import API_KEY_ENV, ask_model
    old = os.environ.pop(API_KEY_ENV, None)
    try:
        ask_model("x", model="m", url="https://example.invalid/v1", provider="openai")
        raise AssertionError("no key: the call must not start")
    except RuntimeError as e:
        assert API_KEY_ENV in str(e)
    finally:
        if old is not None:
            os.environ[API_KEY_ENV] = old


# --------------------------------------------------------------------------- #
# The document's own evidence (evidence.py)
# --------------------------------------------------------------------------- #
def _evidence_pdf(path):
    """Index on page 1; articles in a bold 14 pt font; two titles with no number in the same font; bookmarks."""
    import pymupdf
    body = ("Il presente contratto disciplina le condizioni di assicurazione, le garanzie prestate e gli obblighi "
            "delle parti, come richiamato all'art. 7 e ai sensi dell'art. 1341 c.c. per le clausole vessatorie.")
    pages = [
        [("Indice", "hebo", 14), ("Art. 1 Oggetto dell'assicurazione ........ 2", "helv", 10),
         ("Premessa generale ........ 2", "helv", 10), ("Art. 3 Esclusioni ........ 3", "helv", 10),
         ("Note finali ........ 3", "helv", 10)],
        [("Art. 1 Oggetto dell'assicurazione", "hebo", 14), (body, "helv", 10), ("Art. 2 Durata del contratto", "hebo", 14),
         (body, "helv", 10), ("Premessa generale", "hebo", 14), (body, "helv", 10)],
        [("Art. 3 Esclusioni", "hebo", 14), (body, "helv", 10), ("Art. 4 Denuncia del sinistro", "hebo", 14),
         (body, "helv", 10), ("Art. 5 Pagamento del premio", "hebo", 14), (body, "helv", 10),
         ("Note finali", "hebo", 14), (body, "helv", 10)],
    ]
    d = pymupdf.open()
    for lines in pages:
        page, y = d.new_page(), 80
        for text, font, size in lines:
            if len(text) > 80:
                page.insert_textbox(pymupdf.Rect(60, y, 535, y + 60), text, fontname=font, fontsize=size)
                y += 80
            else:
                page.insert_text((60, y), text, fontname=font, fontsize=size)
                y += 40
    d.set_toc([[1, "Art. 1 Oggetto dell'assicurazione", 2], [1, "Art. 2 Durata del contratto", 2],
               [2, "Premessa generale", 2], [1, "Art. 3 Esclusioni", 3], [1, "Note finali", 3]])
    d.save(path)


def test_document_evidence_bookmarks_toc_typography_and_references():
    import tempfile
    with tempfile.TemporaryDirectory() as tmp:
        pdf = Path(tmp) / "ev.pdf"
        _evidence_pdf(pdf)
        doc = run(pdf, "pymupdf")
        heads = {b.text.split("\n")[0]: b for b in doc.blocks if b.type == "heading"}
        assert {"Premessa generale", "Note finali", "Art. 4 Denuncia del sinistro"} <= set(heads), list(heads)
        # a bookmark gives its title the level of its depth, placed against the numbered articles (level 2)
        assert heads["Premessa generale"].heading_hint.get("source") == "bookmark", heads["Premessa generale"].heading_hint
        assert heads["Premessa generale"].heading_hint.get("level") == 3
        assert heads["Note finali"].heading_hint.get("level") == 2
        assert heads["Art. 1 Oggetto dell'assicurazione"].heading_hint["marker"] == "article"   # the number stays
        ev = doc.report["evidence"]
        assert ev["bookmarks"] == 5 and ev["matched"]["bookmark"] == 5 and ev["agreement"] == 1.0, ev
        assert ev["toc_titles"] == 4 and ev["toc_offset"] == 0, ev
        # art. 7 is cited and missing; art. 1341 c.c. is a law
        assert [r["number"] for r in ev["missing_refs"]] == ["7"], ev["missing_refs"]
        assert "Premessa generale" in (heads["Art. 2 Durata del contratto"].section_path or "") or \
            (next(b for b in doc.blocks if b.type == "text" and b.page == 2 and b.bbox[1] > heads["Premessa generale"].bbox[1])
             .section_path.endswith("Premessa generale"))
        # without bookmarks and toc, the signature of the articles still finds the titles with no number
        doc2 = run(pdf, "pymupdf", cfg_overrides={"evidence": {"bookmarks": False, "printed_toc": False},
                                                   "heading_style": {"size_ratio": 9.0}})
        h2 = {b.text.split("\n")[0]: b for b in doc2.blocks if b.type == "heading"}
        sig = doc2.report["evidence"]["signatures"]
        assert sig and sig[0]["bold"] and sig[0]["size"] == 14.0, sig
        assert h2["Note finali"].heading_hint.get("source") == "typography", h2.get("Note finali")
        doc3 = run(pdf, "pymupdf", cfg_overrides={"evidence": {"enabled": False}})
        assert "evidence" not in doc3.report


def test_memory_keeps_the_documents_best_version_and_proposes_recurring_settings():
    import tempfile
    sys.path.insert(0, str(ROOT / "tools"))
    from promote import carriers, collect, common
    from navisio_parsing.profiles import Memory
    with tempfile.TemporaryDirectory() as tmp:
        mem = Memory(tmp)
        fp = ["m:x"]
        pat = {"margin_patterns": ["^Pagina \\d+ di \\d+ Modello X$"]}
        mem.remember("axa_a", "s1", fp, pat, "model", "safe", insurer="axa", gain=0.3)
        mem.remember("axa_a", "s1", fp, {}, "general", "safe", insurer="axa")
        p = Memory(tmp).profiles["axa_a"]
        assert p["insurer"] == "axa" and p["history"][-1]["overrides"] == pat, p
        mem.remember("axa_a", "s1", fp, pat, "own", "safe", insurer="axa", gain=0.3)
        mem.remember("axa_b", "s2", fp, {**pat, "definitions": {"enabled": True}}, "model", "safe", insurer="axa")
        mem.remember("reale_c", "s3", fp, pat, "model", "uncertain", insurer="reale")
        mem.remember("sara_d", "s4", fp, pat, "model", "failed", insurer="sara")       # failed: left out
        found = collect(Path(tmp))
        assert all(v != "true" for (_, v) in found), found          # definitions.enabled is already in common.yaml
        out = carriers(found, 2, Path(tmp) / "prop")
        assert [o.name for o in out] == ["axa.yaml"]
        from navisio_parsing.carrier_check import check_carrier
        assert check_carrier(out[0])[0] == []
        assert common(found, 3, Path(tmp) / "prop") is None          # 2 insurers only (sara failed)
        assert common(found, 2, Path(tmp) / "prop").exists()


def test_model_tokens_are_recorded_and_priced_per_page():
    sys.path.insert(0, str(ROOT / "tools"))
    from run_cost import page_cost, totals
    from navisio_parsing.dynamic import usage_openai
    from navisio_parsing.process import _usage
    u = usage_openai({"prompt_tokens": 20000, "completion_tokens": 3000,
                      "prompt_tokens_details": {"cached_tokens": 10000},
                      "completion_tokens_details": {"reasoning_tokens": 2000}})
    assert u == {"input_tokens": 20000, "output_tokens": 3000, "cached_tokens": 10000, "reasoning_tokens": 2000}
    usage = _usage([{**u, "seconds": 10.0}, {**u, "seconds": 5.0}])
    assert usage == {"calls": 2, "input_tokens": 40000, "cached_tokens": 20000, "output_tokens": 6000, "seconds": 15.0}
    out = lambda model, usage, secs: {"report": {"n_pages": 100, "process": {    # noqa: E731
        "seconds": secs, "rules": {"model": model, "source": "model", "model_usage": usage}}}}
    prices = {"m": {"input": 1.0, "cached_input": 0.5, "output": 10.0}, "gpt-oss:20b": {"local": True}}
    rows = page_cost([("a", out("m", usage, 40.0)), ("b", out("gpt-oss:20b", {**usage, "seconds": 36.0}, 60.0))],
                     prices, conversions={"a": 20.0, "b": 30.0}, gpu_watt=1000, eur_kwh=1.0)
    # 20000 fresh x 1 + 20000 cached x 0.5 + 6000 x 10 = 90000 per million = 0.09 $
    assert abs(rows[0]["usd"] - 0.09) < 1e-9 and rows[0]["rules_s"] == 25.0 and rows[0]["model_s"] == 15.0
    assert rows[1]["usd"] == 0.0 and abs(rows[1]["eur_electricity"] - 0.01) < 1e-9     # 36 s x 1 kW = 0.01 kWh
    t = totals(rows)
    assert abs(t["usd_per_page"] - 0.09 / 200) < 1e-12 and abs(t["s_per_page"] - (50 + 49 + 51) / 200) < 1e-9, t
    # a cloud model with no price: the money is unknown, not zero
    assert page_cost([("c", out("x", usage, 40.0))], prices)[0]["usd"] is None


if __name__ == "__main__":
    for name in ("pymupdf", "docling"):
        src, kw = (PDF, {}) if name == "pymupdf" else (DJSON, {"pdf": PDF})
        print(f"rules  / {name:8s}", score(run(src, name, **kw)))
    print("-- glossary (sample_glossary.pdf)")
    print("rules  / pymupdf ", gscore(run(GPDF, "pymupdf")))
    for t in [v for k, v in dict(globals()).items() if k.startswith("test_")]:
        t()
    print("all tests passed")
