# Segmentation and embedding (steps 02 and 03)

From the JSON of `navisio_parsing` to the rows of the knowledge base, with no manual step: the output of the
segmentation is the input of the embedding. Cleaned copies of
[LIU-Codebase/segmentation](https://github.com/LIU-Codebase/segmentation) (commit `5e44075`) and
[LIU-Codebase/Embedding](https://github.com/LIU-Codebase/Embedding) (commit `27484ec`), reduced to what the
WP2 evidence chose. Linked to the parsing and the knowledge base by `../pdf_to_kb.py` (one command from a PDF).

```
parser JSON (blocks: type, text, page, bbox, heading_hint)
  02 segment_auto.py   product profile, or one inferred from the document
                       → segments (part > group > article > clause; definitions, tables), audit, state
                       → retrieval chunks (at most 1,800 characters, whole paragraphs, tables whole)
  03 embed_auto.py     a vector per chunk, from the chunk text only (BGE-M3, or TF-IDF)
                       → label = nearest prototype of the 18 Italian labels by cosine
                       → label per logical segment = nearest prototype to the mean of its chunk vectors
  → out/<name>/segmentation/ + out/<name>/embedding/ (vectors.npy, records.jsonl: one knowledge-base row per chunk)
```

## Run

```bash
pip install -r requirements.txt          # pyyaml, scikit-learn, numpy; sentence-transformers for bge-m3
python pipeline.py ../output/runs/10_process/unseen/outputs -o out/unseen      # BGE-M3
python pipeline.py parsed.json -o out/ --model tfidf --labels wp2
python -m unittest discover -s tests -v
```

For each document `out/<name>/` gets `document.json` (doc_id, carrier, parser, pages, state, seconds per step) and:

- `segmentation/`: `segments.json`, `segments_audit.json`, `chunks.json`, `report.json`,
  `segments_outline.txt`, `profile.yaml` (the profile used);
- `embedding/`: `vectors.npy` (float32, one row per record, L2-normalised), `records.jsonl` (one row per chunk:
  vector row, Italian label and its WP2 label, top 3 labels with cosine, margin, verbatim text, pages, heading
  path, segment id, parser block ids), `segment_labels.json`, `report.json`.

`tests/test_pipeline.py` checks the chain: every record comes from a chunk of the same segmentation, and a
failed segmentation is not embedded.

A folder also gets `summary.csv` (state, profile, segments, chunks, records, seconds per step, labels). The
document's state is the worst of the two steps: the segmentation's `safe` / `uncertain` / `failed`, and
`failed` when there is no chunk to embed. When the segmentation fails, the embedding is skipped. The steps
also run alone: `segment_auto.py <parser JSON or folder> -o out/`, `embed_auto.py <segment_auto output> -o out/`,
and `segment_parsed.py` with an explicit product profile (see step 02).

**From Python** (this is what `../pdf_to_kb.py` does after the parser's JSON is written; this folder on `sys.path`):

```python
from labeler import Labeler
from pipeline import run_document, write_document
labeler = Labeler("bge-m3")                     # once: encodes examples and descriptions (cached in cache/)
result = run_document(parsed_dict, labeler)     # the JSON the parser just wrote, as a dict
write_document(result, out_dir / doc_name)      # result["state"]: safe / uncertain / failed
```

**On the 28 PDFs parsed in run 10** (known, unseen, unseen2), BGE-M3 with the Italian labels: 25 `safe`,
3 `uncertain` (numbering gaps: Allianz Periodical4Life, Sara, Verti), 0 `failed`; 7,380 segments labelled,
8,899 records. Segmentation takes hundredths of a second per document; embedding 77 s in all on the GPU
(RTX 5070 Ti), 0.5 to 7.5 s per document.

## Step 02: segmentation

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

### Output

Each segment: `id`, `type` (the profile's label), `role`, `level`, `parent`, `number`, `label`, `path` (the
chain of titles), `text`, `pages`, `bbox` (on the first page), `source_block_ids`, `heading_block_ids`,
`provenance`, `values`, `parser_flags`, `review`, `flags`. Tables keep their `rows`, definitions their `term`.
`segments_audit.json` checks that every parser block is in exactly one segment (headers and footers are left
out and listed); it does not check that boundaries are right. Retrieval chunks (at most 1,800 characters, whole
paragraphs, tables never split) point to their whole logical segment.

### Results (WP2, slide 8)

| Policy | Blocks | Segments | Articles | Clauses | For review |
|---|---|---|---|---|---|
| Zurich Impresa | 3,429 | 673 | 136 | 192 | 56 |
| Allianz Impresa Sicura | 1,750 | 389 | 197 | 47 | 90 |
| Generali Immagina Adesso | 2,033 | 472 | 209 | 19 | 116 |

`tests/test_segmentation.py` checks that this code with `profiles/wp2/` gives exactly these segments and chunks
(`examples/expected/`, the output of the original repository).

### What was removed, and why

| Removed | Why |
|---|---|
| PDF mode (`segment_rules.py <profile> <pdf>`: reading PyMuPDF lines, header/footer removal by repetition, paragraphs from line gaps, `wrap_title`, `title_lines_min_size`, `first_page`) and `segment_rules_original.py` | the pipeline reads the parser's blocks (slide 7, "Read the blocks"); headers, footers and text come from parsing (Docling + rules, slide 6). The slide-8 numbers come from the JSON mode (`method: rules_json`) |
| PDF profiles `zurich.yaml`, `allianz.yaml` (Allianz Enterprise Property 2025, another product), `_template.yaml` | only usable in PDF mode |
| font size / font name / bold filters (`min_size`, `max_size`, `font`, `bold`), `min_x` / `max_x` | the parser's JSON has no style, no profile used them; the JSON profiles use regex, parser markers and pages |
| mention of an SLM fallback | WP2: the SLMs add cost, not quality; doubts are flagged for review, not sent to a model |
| `results/` | the same files as `examples/results/`, now `examples/expected/` |

Unchanged: the rules and their order, the hierarchy stack, numbered parents, title continuation, pre-notes,
tables and definitions as child segments, ids, audit, outline, retrieval chunks.

### Docling profiles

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

### Any PDF: `segment_auto.py`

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

The inferred profile uses only what the parser gives and general layout facts, nothing of an insurer:

| What | How |
|---|---|
| start of the conditions (`body_start_page`) | the first definition, glossary heading followed by a definition, or run of numbered headings (4 within 3 pages), not on an index page. Index pages: marked by the parser (`toc_entry`), or many numbered headings with almost no text. Earlier pages (cover, DIP, index) are front matter: kept and audited, their headings not flagged |
| sections | the parser's `section` marker |
| articles and clauses | the parser's `article` / `clause` markers and the depth of their number: the shallowest depth used by at least 10% of the numbered headings is the article ("Art. 3" or "2.4"), deeper ones are clauses nested by number. A numbered list item citing an article (`2.5 "Eventi assicurati";`) is not one |
| glossaries | a heading "Glossario" / "Definizioni", the parser's glossary titles, and, with no heading at all, the glossary the parser assigned each definition to (new key `glossary_from_parser`) |
| groups | titles in capitals; IVASS questions ("Che cosa è assicurato?") |
| other headings | sub-headings of the unit they are in; lead-ins, list items, sentences and lines over 120 characters stay body text |

New engine keys, off by default (the WP2 results do not change): rule `depth` (the number of parts of the hint
number), `number_from_hint` also with a regex without groups, profile `match` and `glossary_from_parser`.
Index entries (`toc_entry`) are now child segments of type `toc`, kept out of the retrieval chunks; a
`key_value` block keeps its label in the text.

**State.** `failed`: blocks missing or duplicated, or fewer than 5 numbered articles/clauses (no structure
found). `uncertain`: numbering gaps in over 10% of the articles/clauses (a restart from 1 is a new part, not a
gap), over 10% of the segments to review, over 20% of the conditions' text under no heading, or a failed
parsing. Otherwise `safe`. It checks the structure, not that boundaries are right: there is no segmentation
gold for these PDFs.

**On the 28 PDFs parsed in run 10** (known, unseen, unseen2): 2 with a product profile, 26 with an inferred
one; 25 `safe`, 3 `uncertain` (numbering gaps: Allianz Periodical4Life 17/58, Verti 7/29, Sara 13/94 with
numbering restarting per sub-section prefix); no `failed`, every block accounted for. On the two documents
with a product profile, the inferred profile finds the same start page, sections, articles and clauses
(Zurich 61 / 10 / 136 / 192, Generali 26 / 8 / 209 / 19); a test checks it.

## Step 03: embedding

Clause vectors and topic labels (WP2, slides 2 and 9-11). Examples: the 180 example clauses of 9 documents (`labels/`, v3 labels, reviewed by a second team member).
Nothing is trained.

### Labels

`labels/taxonomy_it.json`: 18 Italian labels, each with a description and the WP2 label it refines. The 11
WP2 labels are translated; 7 are new, chosen from the article titles most frequent across the 28 PDFs parsed
in run 10 (for example "Pagamento dell'indennizzo" in 10 documents, "Foro competente" in 8, "Rinuncia alla
rivalsa" in 5, the life products' "Riscatto" and "Switch"). The descriptions were written before any result
and not changed after (the WP2 rule).

| Label | WP2 label | Examples | New |
|---|---|---|---|
| Oggetto_Garanzia | Coverage | 18 | |
| Persone_Assicurate | Coverage | 1 | yes |
| Assistenza | Coverage | 0 | yes |
| Vita_Investimento | Coverage | 2 | yes |
| Estensioni | Extensions | 38 | |
| Esclusioni | Exclusions | 22 | |
| Limiti_Franchigie | Limits_Deductibles | 20 | |
| Definizioni | Definitions | 15 | |
| Durata_Recesso | Duration_cancellation | 8 | |
| Validita_Temporale | Duration_cancellation | 3 | yes |
| Denuncia_Sinistro | Claims | 6 | |
| Liquidazione_Danno | Claims | 4 | yes |
| Dichiarazioni_Rischio | Obligations | 10 | |
| Premio | Premium | 8 | |
| Territorialita | Territory | 6 | |
| Norme_Legali | Other | 11 | yes |
| Rivalsa_Surrogazione | Other | 2 | yes |
| Altro | Other | 6 | |

The examples keep their WP2 label: an example of a WP2 label refined by several Italian labels goes to the one
whose description is closest (BGE-M3 counts above). A label's prototype is normalise(mean of its examples +
its description vector), the hybrid declared in advance in WP2; a label without examples (Assistenza) uses its
description alone, which in WP2 gave 0.48 accuracy with BGE-M3 against 0.51 for the examples. Each record keeps
the Italian label and its WP2 label (`label_wp2`). `--labels wp2` gives the 11 WP2 labels with the examples only.

### What was kept, and why

| Kept | WP2 evidence |
|---|---|
| nearest centroid, cosine, no training | the method of slides 9-11 |
| centroids from ALL the examples of each label | better than 5 examples per label everywhere: on the new policies 0.57 vs 0.40 (TF-IDF), 0.51 vs 0.41 (BGE-M3) |
| clause text only | all WP2 numbers use the clause text only; headings and document names are not given to the model |
| **BGE-M3** (default) | the strongest embedding model: macro-F1 0.53 vs 0.47 for TF-IDF leaving one document out (not significant, CI -0.01 to +0.15); "the first one to try in the full pipeline" (report, section 3) |
| **TF-IDF** (`--model tfidf`) | the reference: as good or better on the new policies (0.57 vs 0.51 accuracy, p = 0.31), hundreds of times cheaper (1-3 ms vs 0.8-1.8 s per clause on CPU). The final choice depends on the cost per document (WP3) |

| Removed | Why |
|---|---|
| E5-base (both prefixes), Qwen3-Embedding-0.6B, Italian-Legal-BERT | below BGE-M3 and not better than TF-IDF (slide 10); E5 depends on its prefix, Qwen3 is the slowest (2.9-5.4 s per clause) |
| 5-examples-per-label setting (K5, 20 draws) | worse than all examples for every model; not the deployed method |
| `benchmark.py`, `benchmark_q.py` (old Protocol B) | the two bugs found on 16 Nov: TF-IDF fitted on the test document, majority vote over draws |
| `heldout_q.py` | the same as `heldout.py` plus models removed |
| `desc_prototypes.py`, `descriptions_it.json` | replaced by `labels/taxonomy_it.json` (new descriptions, 18 labels) and the `it` label set; WP2 had found no significant gain on the 89 held-out clauses (p = 1.00 for BGE-M3) |
| `prepare_segments.py`, `from_segments.py` | labelling sheets from an arbitrary pdftotext cut or an old segmentation format; segments now come from step 02 |
| every evaluation: `benchmark_lodo.py`, `heldout.py`, `lodo_tests.py`, `paired_tests.py`, the `heldout/` test clauses, `results/` and the accuracy tests | the pipeline only labels; accuracy is not measured here (user's choice, 3 Dec). The numbers below come from those scripts; the original clone keeps the WP2 ones |

### One change: chunks instead of whole clauses

WP2 labelled whole clauses, and the embedding models read at most 512 tokens, so 17 of 269 clauses were cut
(report, limits). Here the vector is made per retrieval chunk (at most 1,800 characters, about 450 tokens),
so nothing is cut, and a segment's label comes from the mean of its chunk vectors. For a clause shorter than
one chunk this is the WP2 method unchanged. The effect on long clauses has not been measured.

### Why these defaults (measured in WP2 and on 3 Dec, before the evaluation was removed)

Accuracy on the WP2 labels; an Italian label counts as its WP2 label. Leave-one-document-out on the 180
example clauses (9 documents), and the 89 clauses of 3 policies never used as examples:

| Run | Leave-one-document-out macro-F1 / accuracy | New policies accuracy |
|---|---|---|
| TF-IDF, WP2 labels | 0.471 / 0.494 | 0.573 |
| TF-IDF, Italian labels | 0.511 / 0.483 | 0.472 |
| BGE-M3, WP2 labels | 0.535 / 0.522 | 0.506 |
| **BGE-M3, Italian labels** (default) | **0.603 / 0.561** | 0.528 |

No difference is significant on so few clauses. The Italian labels help BGE-M3 everywhere and hurt TF-IDF on
the new policies, so TF-IDF runs with `--labels wp2`. Whether a clause goes to the right Italian child
(Denuncia_Sinistro or Liquidazione_Danno, say) was never measured.

`tests/test_embedding.py` checks the method (nearest centroid, prototypes from examples and descriptions, the
label sets) and that a real segmentation output (`tests/fixtures/`, written by `segment_auto.py`) becomes
knowledge-base rows: one per chunk, each pointing to its segment and its parser blocks. It does not measure
accuracy.

### First run on the new pipeline

On the 28 PDFs parsed in run 10 and segmented by `segment_auto.py`: all processed with no manual step (25
`safe`, 3 `uncertain` taken from the segmentation), 8,899 records, 7,380 segments labelled. A look at the
labels, not a measure (the new segments have no labels):

| | TF-IDF, WP2 labels | BGE-M3, WP2 labels | BGE-M3, Italian labels |
|---|---|---|---|
| time for the 28 PDFs (after the prototypes) | about 1 s, CPU | 77 s, GPU | 77 s, GPU (RTX 5070 Ti; WP2 timed CPU only) |
| most frequent label | Extensions 1,769 | Limits_Deductibles 1,237 | Limiti_Franchigie 1,206 |
| glossary definitions labelled Definitions | 463 of 1,686 | 808 of 1,686 | 411 of 1,686 |

- with the Italian labels, 63% of the segments get the same WP2 label as with the WP2 labels;
- the new labels collect plausible articles: "Mandato dei periti", "Determinazione dell'ammontare del danno"
  → Liquidazione_Danno; "Rinuncia alla rivalsa", "Art. 1916 c.c. diritto di surrogazione" →
  Rivalsa_Surrogazione; "Rinvio alle norme di legge" → Norme_Legali; "Consulenza medica telefonica" →
  Assistenza; "Decorrenza della garanzia", "Data del sinistro" → Validita_Temporale. With errors of the kind
  WP2 measured (about half right), for example "Aggravamento di rischio" → Premio;
- fewer glossary definitions are labelled Definizioni (411 against 808): many go to the topic they define
  (Oggetto_Garanzia, Norme_Legali, Limiti_Franchigie). The segment type (`definition`) is in every record, so
  a later step can use it; it is not used here because WP2 did not test it;
- TF-IDF over-predicts **Extensions**, the Coverage / Extensions confusion of WP2.

### Known limits (from WP2)

- Small data: 180 example clauses; the numbers above come from 89 test clauses (one clause is about 1 point).
- Rare labels have few examples (Territory 6, Premium 8); 5 of the 7 new labels have 0 to 3 examples and
  rely mostly on their description. Labelling clauses with the Italian labels would measure them.
- Two example documents are in English.


## Layout

```
pipeline.py        parser JSON -> segments -> vectors and labels (both steps)
segment_auto.py    step 02 for any PDF: profile choice or inference, state
segment_parsed.py  step 02 with an explicit profile; reading the parser JSON, retrieval chunks
segment_rules.py   step 02 engine: rules, hierarchy, flags
profiles/          product profiles (Docling), profiles/wp2/ (PyMuPDF), _template.yaml
examples/          parser JSON fixtures and the expected WP2 segments
labeler.py         step 03 method: examples, descriptions, TF-IDF / BGE-M3 vectors, prototypes, labels
embed_auto.py      step 03 on a segmentation output: knowledge-base rows
labels/            the 180 example clauses (v3) and taxonomy_it.json (18 Italian labels, descriptions)
cache/             BGE-M3 vectors of the examples and descriptions
tests/             segmentation, embedding and the whole chain
```
