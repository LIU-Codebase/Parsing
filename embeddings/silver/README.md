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
