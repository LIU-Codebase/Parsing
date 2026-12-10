"""Run: python -m unittest discover -s tests -v"""
import json
import sys
import tempfile
import unittest
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from segment_parsed import check_profile, config_from_path, load_parsed, make_retrieval_chunks, segment_document  # noqa: E402
from segment_auto import infer_profile, match_profile, segment_auto, write_result  # noqa: E402

DOCS = {"zurich": "zurich_impresa", "allianz": "allianz_impresa_sicura", "generali": "generali_immagina_adesso"}
WP2 = ROOT / "profiles" / "wp2"          # the WP2 profiles, for the PyMuPDF fixtures parsed_*.json


def block(bid, kind, text, page=1, **kw):
    return dict(id=bid, type=kind, text=text, prov=[dict(page=page, bbox=[10, 10, 100, 30])], **kw)


class Tests(unittest.TestCase):
    def test_a_new_format_needs_only_a_profile(self):
        data = {"doc_id": "custom", "schema_version": "1.0", "pages": [], "blocks": [
            block("b1", "heading", "PART IV: Property"),
            block("b2", "heading", "COVERAGE X1 - Fire"),
            block("b3", "text", "Coverage condition"),
            block("b4", "heading", "X1-a - Exception"),
            block("b5", "text", "Limit 123 euros", 2),
            block("b6", "table", "", 2, rows=[["Limit", "Amount"], ["Fire", "123"]]),
            block("b7", "text", "Exception condition", 3),
            block("b8", "page_footer", "Footer", 3)]}
        cfg = {"doc_id": "custom", "rules": [
            dict(type="division", role="part", level=1, regex=r"^PART ([IVX]+): (.+)$"),
            dict(type="coverage", role="article", level=2, regex=r"^COVERAGE ([A-Z]\d+) - (.+)$"),
            dict(type="exception", role="clause", level=3, regex=r"^([A-Z]\d+-[a-z]) - (.+)$",
                 parent_by_number=True, number_separator="-")]}
        segs, a = segment_document(data, check_profile(cfg))
        self.assertTrue(a["complete_block_accounting"])
        self.assertEqual(a["excluded_header_footer_blocks"], ["b8"])
        by = {x["type"]: x for x in segs}
        self.assertEqual(by["division"]["number"], "IV")
        self.assertEqual(by["exception"]["parent"], by["coverage"]["id"])
        self.assertEqual(by["table"]["parent"], by["exception"]["id"])
        self.assertEqual(by["exception"]["pages"], [1, 2, 3])
        self.assertIn("Exception condition", by["exception"]["text"])
        self.assertEqual(by["table"]["rows"][1][1], "123")
        self.assertTrue(any(c["logical_segment_id"] == by["exception"]["id"] for c in make_retrieval_chunks(segs)))

    def test_a_profile_typo_is_an_error(self):
        rule = dict(type="article", role="article", level=1, regex=r"^Art\. (\d+)")
        with self.assertRaisesRegex(ValueError, "unknown keys.*min_pag"):
            check_profile({"rules": [{**rule, "min_pag": 3}]})
        with self.assertRaisesRegex(ValueError, "Unknown profile keys"):
            check_profile({"rules": [rule], "first_page": 3})
        with self.assertRaisesRegex(ValueError, "Invalid rule"):
            check_profile({"rules": [{**rule, "role": "chapter"}]})

    def test_front_matter_and_body_text_headings_are_not_flagged(self):
        data = {"doc_id": "custom", "schema_version": "1.0", "pages": [], "blocks": [
            block("b1", "heading", "Che cosa è assicurato?", 1),
            block("b2", "heading", "Art. 1 - Oggetto", 3),
            block("b3", "heading", "Sono esclusi i danni:", 3),
            block("b4", "heading", "Premessa", 3)]}
        cfg = {"rules": [dict(type="article", role="article", level=1, regex=r"^Art\. (\d+) - (.+)$")]}
        segs, _ = segment_document(data, check_profile(cfg))
        self.assertEqual(sum(len(s["review"]) for s in segs), 3)
        segs, _ = segment_document(data, check_profile({**cfg, "body_start_page": 2, "text_heading_regex": ":$"}))
        self.assertEqual([q["text"] for s in segs for q in s["review"]], ["Premessa"])
        self.assertIn("Sono esclusi i danni:", next(s for s in segs if s["type"] == "article")["text"])

    def test_docling_profiles(self):
        """The parser chosen at WP2: the same articles and clauses as the PyMuPDF fixtures, far fewer doubts."""
        checks = {"zurich": dict(section=10, article=136, clause=192, review=24),
                  "generali": dict(section=8, article=209, clause=19, review=8)}
        for n, want in checks.items():
            with self.subTest(n=n):
                d = load_parsed(ROOT / "examples" / f"docling_{n}.json")
                segs, a = segment_document(d, config_from_path(ROOT / "profiles" / f"{DOCS[n]}.yaml"))
                self.assertTrue(a["complete_block_accounting"])
                got = {k: a["segment_types"].get(k, 0) for k in ("section", "article", "clause")}
                self.assertEqual({**got, "review": a["review_segments"]}, want)
                self.assertFalse([s for s in segs if s["type"] == "article" and s["label"].split(" ", 1)[1][:1] in '"“«'])
        segs, _ = segment_document(load_parsed(ROOT / "examples" / "docling_zurich.json"),
                                   config_from_path(ROOT / "profiles" / "zurich_impresa.yaml"))
        self.assertEqual(next(s for s in segs if s["number"] == "2.4.1")["path"],
                         "Sezione 2 Incendio e Danni ai beni > Che cosa è assicurato e come? > 2.4 Cose assicurate > 2.4.1 Fabbricato")
        self.assertIn("Sezione 5 Responsabilità Civile della proprietà del fabbricato", [s["label"] for s in segs])

    def test_any_document_without_a_profile(self):
        """segment_auto infers the profile: front matter, numbering depth, parser glossary, body-text headings."""
        h = lambda bid, text, page, marker="other", number=None: block(
            bid, "heading", text, page, heading_hint=dict(marker=marker, number=number))
        blocks = [h("b1", "Che cosa è assicurato?", 1), block("b2", "text", "DIP summary", 1),
                  block("b3", "definition", "the insured person", 2, term="Assicurato", glossary="GLOSSARIO"),
                  h("b4", "SEZIONE 1 - INCENDIO", 3, "section", "1"),
                  h("b5", "Art. 1 - Oggetto", 3, "article", "1"), block("b6", "text", "Covered.", 3),
                  h("b7", "1.1 Fabbricato", 3, "clause", "1.1"), h("b8", "Sono esclusi i danni:", 3),
                  block("b9", "list_item", "- da guerra", 3), h("b10", "Art. 2 - Esclusioni", 4, "article", "2"),
                  h("b11", '2.1 "Eventi assicurati";', 4, "clause", "2.1"), h("b12", "Art. 3 - Foro", 4, "article", "3"),
                  block("b15", "text", "Roma.", 4), h("b13", "Art. 4 - Recesso", 4, "article", "4"),
                  block("b16", "text", "30 giorni.", 4), h("b14", "Art. 5 - Proroga", 4, "article", "5"),
                  block("b17", "text", "Un anno.", 4)]                 # articles with text: none is empty
        data = {"doc_id": "x", "schema_version": "1.0", "pages": [], "blocks": blocks}
        cfg = infer_profile(data)
        self.assertEqual(cfg["body_start_page"], 2)
        r = segment_auto(data, profiles_dir=ROOT / "tests")           # no product profile there
        self.assertEqual(r["report"]["profile"], "inferred from the document")
        by = {bid: s for s in r["segments"] for bid in s["heading_block_ids"] + s["source_block_ids"]}
        seg = {s["id"]: s for s in r["segments"]}
        self.assertEqual(by["b1"]["type"], "preamble")                # DIP page: front matter, not flagged
        self.assertEqual(by["b3"]["type"], "definition")
        self.assertEqual(seg[by["b3"]["parent"]]["label"], "GLOSSARIO")   # the parser's glossary, no heading
        self.assertEqual((by["b5"]["type"], by["b7"]["type"], by["b7"]["parent"]), ("article", "clause", by["b5"]["id"]))
        self.assertIn("Sono esclusi i danni:", by["b7"]["text"])     # a lead-in is body text
        self.assertEqual(by["b11"]["id"], by["b10"]["id"])           # a citation is not a clause
        self.assertEqual(r["report"]["state"], "safe")
        self.assertEqual(sum(len(s["review"]) for s in r["segments"]), 0)
        with tempfile.TemporaryDirectory() as tmp:
            write_result(r, tmp)
            self.assertEqual(check_profile(yaml.safe_load((Path(tmp) / "profile.yaml").read_text())), cfg)
        with self.assertRaisesRegex(ValueError, "schema"):
            segment_auto({**data, "schema_version": "9"})
        empty = segment_auto({**data, "blocks": blocks[:2]}, profiles_dir=ROOT / "tests")
        self.assertEqual(empty["report"]["state"], "failed")

    def test_a_number_heading_takes_the_next_heading_as_title_and_a_glossary_ends(self):
        """'ART. 1' and its title in two heading blocks are one article; the conditions after the glossary are not in
        it; numbered articles with no text make the state uncertain."""
        h = lambda bid, text, page, marker="other", number=None: block(
            bid, "heading", text, page, heading_hint=dict(marker=marker, number=number))
        blocks = [h("g", "GLOSSARIO", 1), block("d", "definition", "the insured person", 1, term="Assicurato"),
                  h("n", "NORME CHE REGOLANO L'ASSICURAZIONE", 2)]
        for k in range(1, 6):
            blocks += [h(f"a{k}", f"ART. {k}", 2, "article", str(k)), h(f"t{k}", f"TITOLO DELL'ARTICOLO {k}", 2),
                       block(f"x{k}", "text", f"Testo dell'articolo {k}.", 2)]
        blocks += [h("a6", "ART. 6 - FORO COMPETENTE", 3, "article", "6"), block("y6", "text", "Roma.", 3),
                   h("t6", "SEZIONE NON COLLEGATA", 3), block("x6", "text", "Testo.", 3)]
        data = {"doc_id": "x", "schema_version": "1.0", "pages": [], "blocks": blocks}
        r = segment_auto(data, profiles_dir=ROOT / "tests")
        by = {bid: s for s in r["segments"] for bid in s["heading_block_ids"] + s["source_block_ids"]}
        seg = {s["id"]: s for s in r["segments"]}
        for k in range(1, 6):
            art = by[f"a{k}"]
            self.assertIs(by[f"t{k}"], art)                                    # the title is the article's
            self.assertEqual((art["type"], art["label"]), ("article", f"ART. {k} TITOLO DELL'ARTICOLO {k}"))
            self.assertEqual(art["text"], f"Testo dell'articolo {k}.")
            self.assertEqual(seg[art["parent"]]["label"], "NORME CHE REGOLANO L'ASSICURAZIONE")
        self.assertEqual(seg[by["n"]["id"]]["parent"], None)                  # the glossary was closed
        self.assertEqual(seg[by["d"]["parent"]]["type"], "glossary")
        self.assertIsNot(by["t6"], by["a6"])                                   # a title on the line: no continuation
        self.assertEqual(r["report"]["state"], "safe")
        bare = [b for b in blocks if not b["id"].startswith(("t", "x"))]      # numbered headings with no text
        rs = segment_auto({**data, "blocks": bare}, profiles_dir=ROOT / "tests")
        self.assertEqual(rs["report"]["state"], "uncertain")
        self.assertTrue(any("with no text" in x for x in rs["report"]["reasons"]))

    def test_parser_misreadings_are_repaired_before_inferring(self):
        """A glossary the parser never closed turns 'NC. 1 - Title' into definitions: they are articles again (a
        reference ending a sentence is text); bulleted headings in a glossary are its entries; a section's own
        index (numbered headings with nothing between, repeated later) is index entries, not empty articles."""
        h = lambda bid, text, page, marker="other", number=None: block(
            bid, "heading", text, page, heading_hint=dict(marker=marker, number=number))
        d = lambda bid, term, text, page: block(bid, "definition", text, page, term=term, glossary="GLOSSARIO")
        blocks = [h("g", "GLOSSARIO", 1), h("b1", "» Assicurato", 1), block("v1", "text", "Il soggetto assicurato.", 1),
                  h("b2", "» Polizza", 1), block("v2", "text", "Il documento.", 1), d("t", "Premio", "La somma dovuta.", 1),
                  h("s", "NORME GENERALI", 2)]
        blocks += [h(f"i{k}", f"1.{k} Titolo {k}", 2, "article", f"1.{k}") for k in range(1, 4)]   # the mini-index
        for k in range(1, 6):
            blocks += [d(f"n{k}", f"NC. {k}", f"Titolo dell'articolo {k}", 2), block(f"x{k}", "text", f"Testo {k}.", 2)]
        blocks += [h(f"j{k}", f"1.{k} Titolo {k}", 3, "article", f"1.{k}") for k in range(1, 4)]   # the real 1.1-1.3
        blocks += [block("y", "text", "Testo della sezione, che rinvia all'articolo", 3),
                   d("r", "NC. 4", "Titolo dell'articolo 4.", 3),
                   d("m", "NC. 6", "Massimale\na. L'assicurazione è prestata fino al massimale.", 3)]
        data = {"doc_id": "x", "schema_version": "1.0", "pages": [], "blocks": blocks}
        r = segment_auto(data, profiles_dir=ROOT / "tests")
        by = {bid: s for s in r["segments"] for bid in s["heading_block_ids"] + s["source_block_ids"]}
        for k in range(1, 6):
            self.assertEqual((by[f"n{k}"]["type"], by[f"n{k}"]["label"]), ("article", f"NC. {k} - Titolo dell'articolo {k}"))
            self.assertEqual(by[f"n{k}"]["text"], f"Testo {k}.")
        self.assertEqual(by["r"]["type"], by["y"]["type"])                     # the reference stays in the text
        self.assertIs(by["r"], by["y"])
        self.assertEqual((by["m"]["label"], by["m_body"]["text"]), ("NC. 6 - Massimale", "a. L'assicurazione è prestata fino al massimale."))
        self.assertIs(by["m_body"], by["m"])
        for b in ("b1", "b2", "t"):
            self.assertEqual(by[b]["type"], "definition")
        self.assertEqual((by["b1"]["term"], by["b1"]["text"]), ("Assicurato", "» Assicurato\n\nIl soggetto assicurato."))
        self.assertEqual({by[f"i{k}"]["type"] for k in range(1, 4)}, {"toc"})
        self.assertEqual({by[f"j{k}"]["role"] for k in range(1, 4)}, {"clause"})   # real units (below NC. k), not index
        self.assertEqual(r["report"]["parser_repairs"], dict(bulleted_headings_as_definitions=2, numbered_definitions_as_headings=6,
                                                             numbered_definitions_as_text=1, mini_index_entries=3))
        self.assertTrue(r["audit"]["complete_block_accounting"])

    def test_layout_and_ocr_misreadings_are_repaired(self):
        """Numbered paragraphs marked as clause headings are text where the document numbers its paragraphs; a
        running line is a page header when repeated as a definition or at the head of a heading; an article
        heading after the end of a sentence is split off; 'Art. 1 2' is article 12; a key_value whose key is a
        numbered heading is that heading; the index's parts and unit titles are found in the body; a long numbered
        heading is still numbered."""
        h = lambda bid, text, page, marker="other", number=None: block(
            bid, "heading", text, page, heading_hint=dict(marker=marker, number=number))
        run = "Compagnia Esempio – Sede secondaria"
        blocks = [block("t1", "toc_entry", "1. Norme generali ....... 3", 1), block("t2", "toc_entry", "1.1 Oggetto ....... 3", 1),
                  block("t3", "toc_entry", "1.3. Obbligo di distruzione dei documenti ....... 4", 1),
                  block("t4", "toc_entry", "Allegato 1 - Tabelle ....... 9", 1)]
        for k in range(1, 7):                                       # running line, and a definition repeated on every page
            blocks += [block(f"r{k}", "text", run, k + 1),
                       block(f"d{k}", "definition", "Sede di Trieste", k + 1, term="Esempio Vita", glossary="GLOSSARIO")]
        blocks += [h("p1", "1. Norme generali", 2), h("a1", "Art. 1 – Che cosa assicuro?", 2, "article", "1")]
        blocks += [block(f"q{k}", "text", f"1.{k} Il Contratto prevede che la Società paghi la somma {k}.", 2) for k in range(1, 6)]
        blocks += [h("c1", "1.6 Non è ammesso il versamento di premi aggiuntivi.", 2, "clause", "1.6"),
                   h("a2", "Art. 2 – Quanto dura?", 3, "article", "2"),
                   h("x", "inviata dal Contraente. Art. 3 – Posso recedere?", 3), block("x1", "text", "3.1 Puoi recedere entro 30 giorni.", 3),
                   h("a4", "Art. 4 – Chi paga?", 4, "article", "4"), h("a5", "Art. 5 – Quando?", 4, "article", "5"),
                   h("a12", "Art. 1 2 – Come?", 4, "article", "1"),
                   block("k", "key_value", "testo dell'altra colonna", 5, key="1.2. Durata contrattuale"),
                   block("u", "text", "1.3. Obbligo di distruzione dei documenti In caso di modifiche il Contraente distrugge.", 5),
                   h("p1b", "1. Norme generali", 6), h("hr", f"{run} SEZIONE II CLAUSOLE", 6),
                   block("an", "definition", "Tabelle", 7, term="Allegato 1", glossary="GLOSSARIO")]
        data = {"doc_id": "x", "schema_version": "1.0", "pages": [], "blocks": blocks}
        r = segment_auto(data, profiles_dir=ROOT / "tests")
        by = {bid: s for s in r["segments"] for bid in s["heading_block_ids"] + s["source_block_ids"]}
        self.assertEqual(by["r1"]["type"], "preamble")               # repeated text alone stays (clauses repeat too)
        self.assertNotIn("d1", by)                                   # page headers are left out of the segments
        self.assertIs(by["c1"], by["a1"])                            # 1.6 is a paragraph of Art. 1
        self.assertEqual((by["x"]["number"], by["x"]["label"]), ("3", "Art. 3 – Posso recedere?"))
        self.assertIs(by["x_pre"], by["a2"])                         # the sentence ends Art. 2
        self.assertEqual(by["a12"]["number"], "12")
        self.assertEqual((by["k_key"]["number"], by["k_key"]["label"]), ("1.2", "1.2. Durata contrattuale"))
        self.assertEqual((by["u_title"]["label"], by["u_title"]["text"]),
                         ("1.3. Obbligo di distruzione dei documenti", "In caso di modifiche il Contraente distrugge."))
        self.assertEqual((by["p1"]["type"], by["p1"]["number"]), ("section", "1"))
        self.assertNotIn("p1b", by)                                  # the part's title again: a running banner
        self.assertEqual((by["hr"]["type"], by["hr"]["label"]), ("section", "SEZIONE II CLAUSOLE"))
        self.assertEqual((by["an"]["type"], by["an"]["label"]), ("section", "Allegato 1 - Tabelle"))
        self.assertEqual(r["report"]["parser_repairs"], dict(
            numbered_keys_as_headings=1, toc_parts_as_sections=2, toc_parts_repeated_as_headers=1, toc_titles_split=1,
            numbered_paragraphs_as_text=1, running_definitions_as_headers=6,
            running_lines_split=1, article_numbers_joined=1, article_headings_split=1))
        self.assertTrue(r["audit"]["complete_block_accounting"])
        long = "1.4. Dichiarazioni inesatte o non veritiere scoperte successivamente alla stipula ma prima " \
               "dell'accadimento di un Sinistro"                     # in a document without numbered paragraphs
        blocks = [h(f"c{k}", f"1.{k} Titolo {k}", 1, "clause", f"1.{k}") for k in range(1, 4)] + [h("l", long, 1)]
        r = segment_auto({"doc_id": "y", "schema_version": "1.0", "pages": [], "blocks": blocks}, profiles_dir=ROOT / "tests")
        self.assertEqual(next(s["number"] for s in r["segments"] if "l" in s["heading_block_ids"]), "1.4")

    def test_auto_chooses_the_product_profile_or_infers_the_same_units(self):
        for n in ("zurich", "generali"):
            with self.subTest(n=n):
                d = load_parsed(ROOT / "examples" / f"docling_{n}.json")
                self.assertEqual(match_profile(d)[0].name, f"{DOCS[n]}.yaml")
                auto = segment_auto(d)
                self.assertEqual(auto["report"]["state"], "safe")
                inferred = segment_auto(d, profiles_dir=ROOT / "tests")["segments"]
                units = lambda segs: [(s["role"], s["number"], s["page"]) for s in segs if s["role"] in ("article", "clause")
                                      and s["number"] and s["type"] in ("article", "clause")]
                self.assertEqual(units(inferred), units(auto["segments"]))

    def test_real_documents(self):
        checks = [("zurich", "2.4.1", 76, ["20%", "100.000 Euro"], "Incendio e Danni ai beni"),
                  ("allianz", "2.2", 22, ["Edilizia", "Unione Europea"], "SEZIONE INCENDIO"),
                  ("generali", "1.1", 54, ["Immobile", "Contenuto"], "CASA START")]
        for n, num, pg, terms, path in checks:
            with self.subTest(n=n):
                d = load_parsed(ROOT / "examples" / f"parsed_{n}.json")
                segs, a = segment_document(d, config_from_path(WP2 / f"{DOCS[n]}.yaml"))
                self.assertTrue(a["complete_block_accounting"])
                self.assertEqual(a["included_blocks"] + len(a["excluded_header_footer_blocks"]), len(d["blocks"]))
                s = next(x for x in segs if x["number"] == num and x["page"] == pg)
                for term in terms:
                    self.assertIn(term, s["text"])
                self.assertIn(path, s["path"])
                self.assertEqual(sum(x["type"] == "table" for x in segs), sum(b["type"] == "table" for b in d["blocks"]))
                self.assertEqual(sum(x["type"] == "definition" for x in segs),
                                 sum(b["type"] == "definition" for b in d["blocks"]))
                if n == "zurich":
                    self.assertEqual(next(x for x in segs if x["id"] == s["parent"])["number"], "2.4")
                if n == "allianz":
                    self.assertTrue(any("Possible embedded heading" in q["text"] for x in segs for q in x["review"]))

    def test_same_segments_and_chunks_as_presented_at_wp2(self):
        """examples/expected = the output of the original repository (WP2 slide 8: 673 / 389 / 472 segments)."""
        for n, profile in DOCS.items():
            with self.subTest(n=n):
                segs, _ = segment_document(load_parsed(ROOT / "examples" / f"parsed_{n}.json"),
                                           config_from_path(WP2 / f"{profile}.yaml"))
                exp = ROOT / "examples" / "expected"
                self.assertEqual(segs, json.loads((exp / f"{n}_segments.json").read_text(encoding="utf-8")))
                self.assertEqual(make_retrieval_chunks(segs),
                                 json.loads((exp / f"{n}_chunks.json").read_text(encoding="utf-8")))


if __name__ == "__main__":
    unittest.main()
