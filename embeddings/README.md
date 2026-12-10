# Embeddings (step 03)

From the segmentation's retrieval chunks (`../segmentation`) to one vector and one topic label per chunk, and a
label per logical segment: the rows of `../knowledge_base`. A cleaned copy of
[LIU-Codebase/Embedding](https://github.com/LIU-Codebase/Embedding) (commit `27484ec`), reduced to what the WP2
evidence chose. The whole chain runs with `../main.py`.

```bash
../.venv/bin/python embed_auto.py <segment_auto output> -o out/            # --model bge-m3 (default) or tfidf
../.venv/bin/python -m unittest discover -s tests -v
```

Output per document: `vectors.npy` (float32, one row per record, L2-normalised), `records.jsonl` (one row per
chunk: vector row, Italian label and its WP2 label, top 3 labels with cosine, margin, verbatim text, pages,
heading path, segment id, parser block ids), `segment_labels.json`, `report.json`.

Clause vectors and topic labels (WP2, slides 2 and 9-11). Examples: the 180 example clauses of 9 documents (`labels/`, v3 labels, reviewed by a second team member).
Nothing is trained.

## Labels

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

## Labels chosen by a local model (9 Dec 2026)

`llm_labeler.py`, stage 03b of `main.py` (default; `--no-label-model` keeps the prototypes): after the vectors,
BGE-M3 is freed and gpt-oss:20b (Ollama, local: nothing leaves the machine) picks each segment's label among
the 18, from its heading path, title and text (first 3,000 characters), with the descriptions of
`labels/taxonomy_it.json` in the prompt (think low, temperature 0, answer constrained to the 18 names).
Definitions and glossary entries get Definizioni from their type; a segment with less than 20 characters of
text, or a model failure, keeps the prototype's label. `segment_labels.json` records `label_centroid` and
`label_source` (llm / type / centroid); vectors, margins and scores stay the prototypes'. Without the Ollama
model the prototype labels stay, with a message. Why: on the embeddings silver set (dev) the prototypes get
0.515 of the articles/clauses right, the model about 0.65-0.68 (`silver/README.md`). Time: 30-310 s per PDF
(8 PDFs about 16 minutes on an RTX 5070 Ti).

**Altro** was rewritten on 9 Dec by the user's decision (after results, so an exception to "descriptions fixed
before results"): it is the residual label, for what has none of the other labels' subjects; it no longer
mentions "note legali generali", which overlapped Norme_Legali. A first rewrite that also named the other
labels' subjects (communications, jurisdiction, ...) drew those texts into Altro and was dropped.

## What was kept, and why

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

## One change: chunks instead of whole clauses

WP2 labelled whole clauses, and the embedding models read at most 512 tokens, so 17 of 269 clauses were cut
(report, limits). Here the vector is made per retrieval chunk (at most 1,800 characters, about 450 tokens),
so nothing is cut, and a segment's label comes from the mean of its chunk vectors. For a clause shorter than
one chunk this is the WP2 method unchanged. The effect on long clauses has not been measured.

## Why these defaults (measured in WP2 and on 3 Dec, before the evaluation was removed)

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

## First run on the new pipeline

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

## Known limits (from WP2)

- Small data: 180 example clauses; the numbers above come from 89 test clauses (one clause is about 1 point).
- Rare labels have few examples (Territory 6, Premium 8); 5 of the 7 new labels have 0 to 3 examples and
  rely mostly on their description. Labelling clauses with the Italian labels would measure them.
- Two example documents are in English.

## Silver set (Dec 2026)

`silver/`: labels (primary + optional secondary) of the 262 articles/clauses of the segmentation silver and 80
retrieval questions (10 per PDF); `embed_silver_bench.py <main.py outputs>` measures labels and recall@5 through
the knowledge base's search. Conventions and protocol: `silver/README.md`.

## Layout

```
labeler.py     the method: examples, descriptions, TF-IDF / BGE-M3 vectors, prototypes, labels
embed_auto.py  on a segmentation output: knowledge-base rows
labels/        the 180 example clauses (v3) and taxonomy_it.json (18 Italian labels, descriptions)
cache/         BGE-M3 vectors of the examples and descriptions (generated, not in git)
tests/         test_embedding.py; fixtures/: a real segment_auto output
```
