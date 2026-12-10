# Embeddings silver set

The benchmark of step 03 (labels) and of the retrieval through the knowledge base. Same 8 PDFs and split as
the segmentation silver (`../segmentation/silver/pages.yaml`): dev = Groupama Protezione Fabbricati, Sara
Professionista, Verti Multisettore, Allianz Periodical4Life, AXA Valore Azienda; test = UniSalute PMI Bronzo,
Poste Welfare Infortuni, Reale Casamia. The units are the articles and clauses of the segmentation gold (262:
172 dev, 90 test), read from the PDF, never from a pipeline output.

## Files

- `labels/<doc>.json`: unit id → `[primary]` or `[primary, secondary]`, labels of `../labels/taxonomy_it.json`.
- `questions/<doc>.json`: 10 per PDF, `{id, question, answers: [unit ids]}`; any of the answers counts.
- `write_labels.py`: writes labels from lines "id Primary [Secondary]".
- `../embed_silver_tools.py units <doc>` shows each unit's title and text from the PDF; `check` validates.
- `../embed_silver_bench.py <main.py outputs> [--split dev|test|all]` measures.

## Conventions

- **Primary label**: the main subject of the unit's own text (not of its title alone). **Secondary** only when
  a substantial part is about another label; none otherwise.
- An optional guarantee ("operante solo se richiamata in polizza", "condizioni aggiuntive/particolari",
  "garanzie aggiuntive") is **Estensioni**, its clauses too, with the clause's subject as secondary.
- Civil code articles in an annex: by subject, secondary Norme_Legali when no closer secondary.
- Documents to send, communications, changes to be proven in writing, jurisdiction, prescription:
  Norme_Legali. Taxes on the premium: Premio. Premium regulation and indexation: Premio. Carenza and start of
  cover: Validita_Temporale. Contract duration, renewal, cancellation, suspension: Durata_Recesso.
  Life products: capital, investment, surrender, switches, costs: Vita_Investimento.
- **Questions**: as a customer would ask them, in plain words, without copying the article title's words (a
  bench of lexical overlap is not one of meaning). Answers: the units whose own text answers (with the
  parent or a sibling when the answer is spread over them).

## What is measured

- **Labels**: gold units matched to a segment (the segmentation bench's matching); strict = predicted = primary,
  loose = predicted ∈ {primary, secondary}. Threshold (9 Dec): about 0.80 strict. Units without a matching
  segment are reported, not counted.
- **Retrieval**: `KnowledgeBase.search` (BGE-M3 query vector, cosine on the chunk vectors, best chunk per
  segment) on a temporary database of the outputs; recall@5 **in the document** (search filtered on the
  question's PDF: the main measure, threshold 0.70) and **over all** the PDFs of the folder. A question whose
  answer was not segmented is unanswerable, reported and counted as a miss.

## How it was made

9 Dec 2026: Claude labelled the units and wrote the questions from the PDF text (`embed_silver_tools.py
units`), before any embedding output of these documents was looked at. The bench was run once on an output
only to check it works, its numbers not printed. The user reviewed `review_sample.md` (9 Dec) without changes:
the gold is frozen. Test PDFs are measured once.

## Results (dev split)

9 Dec 2026, on `knowledge_base/out/silver_runs/silver_openai_run` (main.py, OpenAI parsing, BGE-M3, Italian labels):

| | groupama | sara | verti | allianz | axa | dev |
|---|---|---|---|---|---|---|
| labels strict | 0.677 | 0.595 | 0.412 | 0.261 | 0.500 | **0.515** (threshold 0.80) |
| labels loose | 0.774 | 0.730 | 0.647 | 0.391 | 0.538 | 0.634 |
| units matched to a segment | 31/34 | 37/43 | 17/36 | 23/33 | 26/26 | 134/172 |
| recall@5 in the document | 0.70 | 0.70 | 0.40 | 0.20 | 1.00 | **0.600** (threshold 0.70) |
| recall@5 over all | 0.50 | 0.50 | 0.30 | 0.20 | 0.50 | 0.400 |

Both below threshold. What the misses show (a look, not a measure):
- most frequent label errors: Estensioni → Oggetto_Garanzia (8; an optional guarantee reads like a cover),
  Vita_Investimento → Premio / Durata_Recesso (7), Norme_Legali → Dichiarazioni_Rischio (4);
- retrieval: glossary definitions ("Recesso", "Prescrizione") and the front matter of the information sheets
  (DIP/KID summaries, cost tables repeated on several pages) outrank the article that answers;
- Allianz: several answering articles are segments with empty text (Art. 12, 23, 33, 38): nothing to retrieve;
- Verti: 3 questions unanswerable (the answer was not segmented as its own unit); 19 of 36 units unmatched.
Counting the answer segment's children too changes recall in the document only from 0.60 to 0.62.

### Point 1: heading in the vector, preamble and definitions ranked last (9 Dec, dev)

Same parsing and segmentation, vectors recomputed (`embed_auto.py --title`), search with `kb.search(demote=...)`:

| vectors \ search | plain | preamble last | preamble + definition last |
|---|---|---|---|
| text only (WP2, current) | 0.515 · 0.60 / 0.40 | 0.515 · 0.62 / 0.44 | 0.515 · 0.64 / 0.46 |
| heading path for search only (`retrieval`) | 0.515 · 0.62 / 0.44 | 0.515 · 0.62 / 0.46 | 0.515 · 0.64 / 0.46 |
| heading path for search and labels (`all`) | **0.560** · 0.62 / 0.44 | 0.560 · 0.62 / 0.46 | **0.560 · 0.64 / 0.46** |

(labels strict · recall@5 in the document / over all). Small gains: 2 questions of 50, 6 units of 134; on so
few items none is significant. Of the 18 questions still missed with the best setting, 9 are segmentation
(answer segment empty: 5, Allianz 4; answer not segmented: 4, Verti 3) and 9 ranking (answer at rank 6-10: 4).

### Run from scratch (9 Dec)

The earlier outputs of the 8 PDFs (runs and their parsing memory: cache, Docling conversions, profiles) were
deleted and `main.py` run again on them from nothing, with the defaults (OpenAI parsing, structure check,
BGE-M3, Italian labels, `--title off`, no demote): `knowledge_base/out/silver_runs/fresh_run` (+ `fresh_run_db`,
about 0.54 $ of model calls). Dev results equal to the ones above: labels strict 0.515 / loose 0.634, recall@5
0.600 in the document and 0.400 over all; segmentation article F1 0.903.

### Labels: what limits them (9 Dec, dev, `fresh_run`)

On the 134 matched units: the right label is in the centroid's top 3 for 0.769, but the margin between the first
two prototypes is tiny (0.041 cosine when right, 0.022 when wrong). Coarser labels do not help (the 11 WP2
parents: strict 0.552), nor in-domain examples: centroids from the silver labels of the other 4 dev PDFs 0.500,
a logistic regression on them 0.425 (diagnosis only, leave one document out). The 180 example clauses have few
examples of the frequent general-condition topics (Premium 8, Obligations 10, Duration 11) and none of their own
for Vita_Investimento, Norme_Legali, Persone_Assicurate.

A local model choosing the label (gpt-oss:20b via Ollama, think low, temperature 0; heading path, title, text
up to 3,000 characters and the 18 fixed descriptions; nothing leaves the machine):

| | strict | loose |
|---|---|---|
| centroid (current) | 0.515 | 0.634 |
| gpt-oss, all 18 labels | **0.657** | 0.761 |
| gpt-oss, the centroid's top 3 | 0.649 | 0.769 |

Per PDF (18 labels): Groupama 0.87, AXA 0.62, Sara 0.59, Verti 0.59, Allianz 0.57. Most frequent errors:
Norme_Legali → Altro 4, Dichiarazioni_Rischio → Oggetto_Garanzia 3, Vita_Investimento → Altro 2. About 0.5-2 s
per segment on the GPU. Still below the 0.80 threshold.

### Labels by the local model in the pipeline (9 Dec, dev)

Stage 03b (`llm_labeler.py`) on `knowledge_base/out/silver_runs/fresh_run_llm` (same parsing as `fresh_run`).
Altro rewritten by the user's decision as the residual label; the same 134 units:

| Altro description | strict | loose | units labelled Altro |
|---|---|---|---|
| original (centroid labels, for reference) | 0.515 | 0.634 | 0 |
| original, model | 0.649 | 0.746 | 11 |
| residual, naming the other labels' subjects (dropped) | 0.642 | 0.739 | 21 |
| **residual, neutral (kept)**: dev-only run / full pipeline run | **0.679 / 0.649** | 0.776 / 0.776 | 20 |

The same prompt and descriptions gave 0.679 and 0.649 in two runs (temperature 0, still not deterministic on
the GPU): differences of about 0.03 (4 units) are noise, so the three descriptions are not distinguishable.
Per PDF (full run): Groupama 0.935, Sara 0.649, AXA 0.577, Allianz 0.478, Verti 0.471. Most frequent errors:
Norme_Legali → Altro 4, Premio → Norme_Legali 3, Dichiarazioni_Rischio → Altro 3. Retrieval is unchanged
(labels are not used by the search). Still below the 0.80 threshold.

### After the segmentation repairs of 10 Dec (dev)

Same parser outputs, steps 02-04 again (`knowledge_base/out/silver_runs/seg_fix`, prototype labels: Ollama was not
running): units matched to a segment 134 → 152 of 172; recall@5 in the document **0.60 → 0.68** (Allianz 0.20 →
0.50, Verti 0.40 → 0.50), over all 0.40 → 0.44; with `--demote preamble,definition` **0.74** in the document
(threshold 0.70) and 0.54 over all. Labels (prototypes) strict 0.493 on 152 units (0.515 on 134 before): the newly
matched units are counted too, so the two are not comparable; the gpt-oss labels are to be measured again.

## Results (test split, measured once, 10 Dec 2026)

`knowledge_base/out/silver_runs/seg_fix` (OpenAI parsing, the segmentation of 10 Dec, BGE-M3, prototype labels),
after the dev work and before the final run: recall@5 in the document **0.833** (UniSalute 0.80, Poste 0.90, Reale
0.80; 2 questions unanswerable), over all 0.567; with `--demote preamble,definition` 0.867 / 0.633. Labels
(prototypes) strict 0.536 / loose 0.623 on 69 of 90 units. Not used to change anything.

