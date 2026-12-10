# Navisio: from insurance PDFs to a knowledge base (production)

Italian insurance policy PDFs → structured JSON → logical segments → vectors and topic labels → a local
knowledge base to search. One command runs the whole chain.

This is branch `production`: only what the application needs. The development material (silver and gold sets,
benchmarks, experiment tools, the measurements behind every choice) is in branch `main`; the parsing experiments
(runs 00-18) in branch `rules`.

```
input/            the PDFs to process, all in this folder (local, not in git)
parsing/          01  PDF → one JSON: Docling layout + the PDF's text layer + rules; a model proposes rule versions
segmentation/     02  parser JSON → segments (part > group > article > clause; definitions, tables), audit, state
                      → retrieval chunks (at most 1,800 characters, whole paragraphs, tables whole)
embeddings/       03  a vector per chunk (BGE-M3); 03b the label of each segment chosen by gpt-oss (local)
knowledge_base/   04  two SQLite files (structure + vectors) and a search
main.py               01 → 02 → 03 → 04 in one command
```

## Before a run

```bash
python -m venv .venv && .venv/bin/pip install -r requirements.txt     # requirements-lock.txt: the exact versions
OLLAMA_CONTEXT_LENGTH=24576 ollama serve                               # for stage 03b (labels), gpt-oss:20b pulled
```

The parsing model is OpenAI `gpt-6.2-sol`: the key `NAVISIO_LLM_API_KEY` is read from `~/.config/navisio/openai.env`
when not set (no page text is sent; about 0.001 $ per page). Without Ollama the run still works but keeps the
weaker prototype labels (stage 03b skipped).

## Run

```bash
.venv/bin/python main.py input/                                  # every PDF of input/ into knowledge_base/db
.venv/bin/python main.py input/doc.pdf                           # one PDF (same PDF again: its rows are replaced)
.venv/bin/python main.py input/ --db knowledge_base/db_new       # into another database (created if missing)
cd knowledge_base && ../.venv/bin/python kb.py search "entro quanti giorni devo denunciare il sinistro" -k 5
```

`main.py` reads the PDFs at the top of the folder (not its sub-folders). It works in stages over all documents
(parse all → segment and embed all → labels → add all to the knowledge base), because gpt-oss:20b and BGE-M3 do
not fit together on a 16 GB GPU. A PDF that fails is reported and the others go on.

Options: `--provider ollama` (parsing with the local `gpt-oss:20b` instead of OpenAI), `--no-model` (general rules
and memory only), `--no-structure-check`, `--carrier`, `--profiles`, `--no-label-model`, `--no-kb`, `-o` (default
`knowledge_base/out`), `--db` (default `knowledge_base/db`).

Outputs per document in `knowledge_base/out/<name>/`: `parsed.json`, `document.json` (state, seconds per step),
`segmentation/`, `embedding/`; for a folder also `summary.csv`. Each document gets a state `safe` / `uncertain` /
`failed` (the worst of parsing, segmentation and embedding, with the reasons): `uncertain` documents are the ones
to look at. The parsing keeps a memory of the layouts it has seen in `parsing/output/memory/` (similar editions are
parsed with the rules learnt before).

## Quality (silver sets, 10 Dec 2026; details in branch `main`)

Test split (3 PDFs never used for tuning): segmentation article F1 1.000, boundary F1 0.930; retrieval recall@5
within the document 0.833. Dev split (5 PDFs): article F1 0.948, recall@5 0.68; labels by gpt-oss about 0.65
(strict) / 0.78 (one of two acceptable labels).

## Tests

```bash
.venv/bin/python parsing/tests/test_pipeline.py
(cd segmentation && ../.venv/bin/python -m unittest discover -s tests)
(cd embeddings && ../.venv/bin/python -m unittest discover -s tests)
(cd knowledge_base && ../.venv/bin/python -m unittest discover -s tests)
```

Maintenance tools: `parsing/tools/promote.py` (settings recurring in the memory → proposed carrier files, never
applied automatically), `parsing/tools/run_cost.py` (money and time per page of a run).

## Documentation

`parsing/README.md`, `segmentation/README.md`, `embeddings/README.md`, `knowledge_base/README.md`: each step's
method and the reasons for its choices. They cite measurements and silver sets that live in branch `main`.
