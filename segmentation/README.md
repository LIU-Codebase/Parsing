# Segmentation (step 02)

From the parser's JSON (`../parsing`) to logical segments (part > group > article > clause; definitions, tables)
and retrieval chunks for `../embeddings`. A cleaned copy of
[LIU-Codebase/segmentation](https://github.com/LIU-Codebase/segmentation) (commit `5e44075`), reduced to what the
WP2 evidence chose. The whole chain runs with `../main.py`.

```bash
../.venv/bin/python segment_auto.py <parser JSON or folder> -o out/       # any PDF: profile chosen or inferred
../.venv/bin/python -m unittest discover -s tests -v
```

One shared engine, one profile per product (WP2, slides 7-8). With an explicit product profile:

```bash
python segment_parsed.py examples/docling_zurich.json --profile profiles/zurich_impresa.yaml \
    -o out/zurich_segments.json --retrieval-output out/zurich_chunks.json
```

Profiles for the Docling output of `navisio_parsing` (the parser chosen at WP2): `zurich_impresa.yaml` (Zurich
Impresa, ed. 03.2023) and `generali_immagina_adesso.yaml`. `profiles/wp2/` keeps the three WP2 profiles, written
for the PyMuPDF fixtures `examples/parsed_*.json` (also `allianz_impresa_sicura.yaml`: its PDF is not in
`navisio_parsing`, so it has no Docling profile yet). They are profiles of a product edition, not of an insurer.
A new product: copy `profiles/_template.yaml`; the code does not change. Unknown keys in a profile are an error.

## Output

Each segment: `id`, `type` (the profile's label), `role`, `level`, `parent`, `number`, `label`, `path` (the
chain of titles), `text`, `pages`, `bbox` (on the first page), `source_block_ids`, `heading_block_ids`,
`provenance`, `values`, `parser_flags`, `review`, `flags`. Tables keep their `rows`, definitions their `term`.
`segments_audit.json` checks that every parser block is in exactly one segment (headers and footers are left
out and listed); it does not check that boundaries are right. Retrieval chunks (at most 1,800 characters, whole
paragraphs, tables never split) point to their whole logical segment.

## Results (WP2, slide 8)

| Policy | Blocks | Segments | Articles | Clauses | For review |
|---|---|---|---|---|---|
| Zurich Impresa | 3,429 | 673 | 136 | 192 | 56 |
| Allianz Impresa Sicura | 1,750 | 389 | 197 | 47 | 90 |
| Generali Immagina Adesso | 2,033 | 472 | 209 | 19 | 116 |

`tests/test_segmentation.py` checks that this code with `profiles/wp2/` gives exactly these segments and chunks
(`examples/expected/`, the output of the original repository).

## What was removed, and why

| Removed | Why |
|---|---|
| PDF mode (`segment_rules.py <profile> <pdf>`: reading PyMuPDF lines, header/footer removal by repetition, paragraphs from line gaps, `wrap_title`, `title_lines_min_size`, `first_page`) and `segment_rules_original.py` | the pipeline reads the parser's blocks (slide 7, "Read the blocks"); headers, footers and text come from parsing (Docling + rules, slide 6). The slide-8 numbers come from the JSON mode (`method: rules_json`) |
| PDF profiles `zurich.yaml`, `allianz.yaml` (Allianz Enterprise Property 2025, another product), `_template.yaml` | only usable in PDF mode |
| font size / font name / bold filters (`min_size`, `max_size`, `font`, `bold`), `min_x` / `max_x` | the parser's JSON has no style, no profile used them; the JSON profiles use regex, parser markers and pages |
| mention of an SLM fallback | WP2: the SLMs add cost, not quality; doubts are flagged for review, not sent to a model |
| `results/` | the same files as `examples/results/`, now `examples/expected/` |

Unchanged: the rules and their order, the hierarchy stack, numbered parents, title continuation, pre-notes,
tables and definitions as child segments, ids, audit, outline, retrieval chunks.

## Docling profiles

The fixtures in `examples/parsed_*.json` came from the parser's PyMuPDF path; WP2 chose Docling. With the WP2
profiles, the Docling output of `navisio_parsing` (run 10, `examples/docling_*.json`) already gave the same
clauses and nearly the same articles, but many more segments to review. The Docling profiles fix that:

| Policy | Parser / profile | Blocks | Segments | Sections | Articles | Clauses | For review |
|---|---|---|---|---|---|---|---|
| Zurich Impresa | PyMuPDF / WP2 | 3,429 | 673 | 10 | 136 | 192 | 56 |
| Zurich Impresa | Docling / WP2 | 4,791 | 601 | 1 | 144 | 192 | 76 |
| Zurich Impresa | Docling / Docling | 4,791 | 610 | 10 | 136 | 192 | 24 |
| Generali Immagina Adesso | PyMuPDF / WP2 | 2,033 | 472 | 8 | 209 | 19 | 116 |
| Generali Immagina Adesso | Docling / WP2 | 3,654 | 401 | 8 | 209 | 19 | 206 |
| Generali Immagina Adesso | Docling / Docling | 3,654 | 924 | 8 | 209 | 19 | 8 |

Articles and clauses are the same numbers as in the WP2 results; every block is accounted for. What changed:

| Docling output | Profile change |
|---|---|
| a title in one block ("Sezione 2 Incendio e Danni ai beni"; PyMuPDF split it) or split elsewhere ("Sezione 6" + title, "CASA START" + "(SEZIONE SEMPRE PRESENTE)") | section regex with an optional title; `title_continuation` for the rest; `title_joiner: " "` |
| list items that cite articles marked as headings (`2.5 "Eventi assicurati";`) became duplicate articles | an article title does not start with a quote |
| more lines marked as headings: lead-ins ("Sono esclusi i danni:"), list items ("1. Fabbricato", "h. fumo"), sentences | new key `text_heading_regex`: such headings stay in the current segment, not flagged |
| headings of the DIP, DIP aggiuntivo and index before the conditions (Zurich pp. 1-60, Generali pp. 1-25) | new key `body_start_page`: front matter is kept (audited) but its headings are not flagged |
| Zurich: the annex of claim forms | `annex` part and `form` groups |
| Generali: the IVASS questions inside each article ("Che cosa è assicurato", "Che cosa NON è assicurato", "Ci sono limiti di copertura"), unnumbered headings in the theft sections | child segments of the article (`aspect`, `subheading`, `condition`, `point`): an article is split into what is covered, excluded and limited, hence more segments; glossary groups own their definitions |

The two new keys are off by default, so the WP2 results are unchanged. What is still flagged is a real doubt:
unnumbered headings no rule knows ("Premessa", "Assicurazione a Primo Rischio assoluto", "Esclusione Cyber
Risk"), definitions inside an exclusion article (Zurich 2.9), the product name on each claim form.
`tests/test_segmentation.py` checks these counts.

## Any PDF: `segment_auto.py`

For each parser JSON:

1. **check** it: blocks with provenance, a supported `schema_version` (`SCHEMAS`, now `1.0`);
2. **choose the profile**: the product profile in `profiles/` whose `match` fits (`text`: a regex searched in
   the first 3 pages; `carrier`: the parser's carrier), otherwise a profile **inferred from the document**;
3. **segment**, audit the block accounting, build the retrieval chunks;
4. **state** `safe` / `uncertain` / `failed` with its reasons;
5. **write** `<name>/segments.json`, `segments_audit.json`, `segments_outline.txt`, `chunks.json`, `report.json`
   and `profile.yaml`, the profile used (segment ids start with the parser's `doc_id`, also with a product
   profile, so two editions of a product never share ids). An inferred profile is the starting point of a product profile: copy
   it to `profiles/`, add `match`, correct it. For a folder, also `summary.csv`.

Before inferring, `repair_parser_blocks` undoes, on a copy of the blocks, parser misreadings that change
the structure (counted in `report.json` → `parser_repairs`; a product profile gets the blocks as they are):

- a definition whose **term is a unit number** ("NC. 1", "Art. 3", "RCL. 2.1": a glossary the parser never
  closed swallows every "code - title" line after it) is an article heading again: "NC. 1 - <text>" when the text
  is a short title; term + first line as heading and the rest as a text block `<id>_body` when the parser joined
  title and body; text when it is a short line ending with a period (a reference inside a sentence);
- a **heading starting with a bullet** ("» Assicurato") inside a glossary, before the next numbered, capitals or
  question heading, is a glossary entry;
- a section's **own index**: 3 or more numbered headings with nothing between them, whose numbers are headings
  again later (the run is cut where a number repeats, and the first real unit right after it is left out), are
  index entries (`toc`), not empty articles.

Since 10 Dec 2026, layout and OCR misreadings (found on the dev split, Verti and Allianz; each rule is triggered by
the document's own evidence, and on the 8 silver PDFs fires only where the misreading is):

- a **key_value whose key is a numbered heading** ("1.2. Durata contrattuale" paired with a block of the other
  column) is that heading followed by the value as text, as the parser's own evaluation reads a key_value;
- the **document's index as evidence**: a top part of the index ("2. Responsabilità Civile Auto" followed by its
  "2.1" entries, "Allegato 1 - …") printed in the body as a heading, text, definition ("Allegato 1" + "Disciplina…")
  or key is that section the first time, a running banner (page header) when repeated; a text block starting with
  a numbered index entry ("1.13. Obbligo distruzione di Certificato e Carta Verde In caso di…") is that heading +
  its text;
- a heading "1.8. …" longer than the parser's 120-character limit, not ending as a sentence, is still numbered;
- **numbered paragraphs**: where the body text numbers the paragraphs of its articles ("2.3 La sussistenza…", at
  least 5, more than the clause headings that read as titles), clause headings that read as sentences (8 words
  or more, or ending in . : ;) are text of their article (Allianz: no clauses, the gold's convention);
- **running lines**: a definition repeated with the same term and text on 5 pages, and the running line (a text
  block printed alone on 5 pages) at the head of a heading are page headers; the rest of such a heading is a section
  when it reads as one. Repeated text alone is left as it is: lead-ins and clauses repeat too;
- where articles are "Art. N –" headings, an article heading after the end of a sentence or stray punctuation in
  one block is split off, and a number split by OCR ("Art. 3 3 –") is joined.

The inferred profile uses only what the parser gives and general layout facts, nothing of an insurer:

| What | How |
|---|---|
| start of the conditions (`body_start_page`) | the first definition, glossary heading followed by a definition, or run of numbered headings (4 within 3 pages), not on an index page. Index pages: marked by the parser (`toc_entry`), or many numbered headings with almost no text. Earlier pages (cover, DIP, index) are front matter: kept and audited, their headings not flagged |
| sections | the parser's `section` marker |
| articles and clauses | the parser's `article` / `clause` markers and the depth of their number: the shallowest depth used by at least 10% of the numbered headings is the article ("Art. 3" or "2.4"), deeper ones are clauses nested by number. A numbered list item citing an article (`2.5 "Eventi assicurati";`) is not one. A heading that is only its number ("ART. 1", "Art. 3 -", "2.4") takes the next heading block on the page as its title ("ART. 1" + "DICHIARAZIONI …" → "ART. 1 DICHIARAZIONI …"), even when that block looks like a title in capitals |
| glossaries | a heading "Glossario" / "Definizioni", the parser's glossary titles, and, with no heading at all, the glossary the parser assigned each definition to (new key `glossary_from_parser`). A title, question, article or clause ends an open glossary (key `glossary_closes`), so the conditions after it are not its children; definitions after a heading inside the glossary go back to it |
| groups | titles in capitals; IVASS questions ("Che cosa è assicurato?") |
| other headings | sub-headings of the unit they are in; lead-ins, list items, sentences and lines over 120 characters stay body text |

New engine keys, off by default (the WP2 results do not change): rule `depth` (the number of parts of the hint
number), `number_from_hint` also with a regex without groups, profile `match`, `glossary_from_parser`,
`glossary_closes` (rule types that end an open glossary) and, in `title_continuation`, `over_types` (rule types
the next block may match and still be taken as the title).
Index entries (`toc_entry`) are now child segments of type `toc`, kept out of the retrieval chunks; a
`key_value` block keeps its label in the text.

**Signals.** `structure_signals` gives the same checks as shares (`report.json` → `signals`: `gap_share`,
`empty_share`, `review_share`, `loose_share`, lower is better); `structure_check(parser JSON)` returns them with the
state, for the parsing's choice between rule versions (`main.py` passes it as `process(downstream=...)`).

**State.** `failed`: blocks missing or duplicated, or fewer than 5 numbered articles/clauses (no structure
found). `uncertain`: numbering gaps in over 10% of the articles/clauses (a restart from 1 is a new part, not a
gap), over 10% of the numbered articles/clauses with no text and no children (a title split from its
number, or index entries read as articles), over 10% of the segments to review, over 20% of the conditions' text
under no heading, or a failed parsing. Otherwise `safe`. `../main.py` gives the document the worst of this state,
the parsing's own state and the embedding's. It checks the structure, not that boundaries are right: there is no segmentation
gold for these PDFs.

**9 Dec, after the end-to-end test on Groupama Protezione Fabbricati** (titles split from "ART. n", every
article under the glossary): with the number-title join and the glossary end, Groupama goes from 88 empty
articles and 128 loose titles to 0 and 40; no segment is under a glossary any more in the 16 documents where some
were (Reale Casamia 237, Reale Protetti 136, Linear 113 ...); the other counts and the two product profiles are
unchanged. AXA Valore Azienda becomes `uncertain`: 9 of 39 articles are empty (each chapter opens with an index of
its articles, read as articles). The numbers below are from before.

**On the 28 PDFs parsed in run 10** (known, unseen, unseen2): 2 with a product profile, 26 with an inferred
one; 25 `safe`, 3 `uncertain` (numbering gaps: Allianz Periodical4Life 17/58, Verti 7/29, Sara 13/94 with
numbering restarting per sub-section prefix); no `failed`, every block accounted for. On the two documents
with a product profile, the inferred profile finds the same start page, sections, articles and clauses
(Zurich 61 / 10 / 136 / 192, Generali 26 / 8 / 209 / 19); a test checks it.

## Silver set (Dec 2026)

`silver/` is the benchmark of this step: 5 dev + 3 test PDFs, a dozen pages each, units annotated from the PDF
(conventions and how it was made: `silver/README.md`). `silver_tools.py lines|build` to annotate,
`silver_bench.py <outputs>` to measure `segment_auto` outputs (article/boundary/definition F1, number and parent
accuracy). Do not change the gold to fit a result.

Dev split, current parsing (gpt-oss local, 9 Dec): article F1 0.794 → **0.915** with the three repairs above
(Sara 0.000 → 0.913: the unclosed glossary; AXA 0.767 → 0.885: the section indexes), definitions 0.657 → 0.877,
boundary 0.674 → 0.829. On the 28 PDFs of run 10 the repairs change 5 documents (Allianz, AXA, Sara, UniSalute,
Verti; the index entries checked to repeat later as headings); the other 23 give identical segments. Still weak
(see `silver/README.md` → Results): parts typed as groups (recall 0.48), clauses (F1 0.37), articles the parsing
never gave as headings (Verti 1.2, 1.13, 1.18; Allianz Art. 10, 22).

## Layout

```
segment_auto.py    any PDF: profile choice or inference, state
segment_parsed.py  with an explicit profile; reading the parser JSON, retrieval chunks
segment_rules.py   the engine: rules, hierarchy, flags
profiles/          product profiles (Docling), profiles/wp2/ (PyMuPDF), _template.yaml
examples/          parser JSON fixtures and the expected WP2 segments
tests/             test_segmentation.py
```
