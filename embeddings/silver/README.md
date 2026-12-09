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
