# Navisio: from insurance PDFs to a knowledge base

Italian insurance policy PDFs → structured JSON → logical segments → vectors and topic labels → a local
knowledge base to search. One command runs the whole chain; each step also runs on its own.

```
input/            the PDFs (local, not in git)
parsing/          01  PDF → one JSON: Docling layout + the PDF's text layer + rules (README: every rule and metric)
segmentation/     02  parser JSON → segments (part > group > article > clause; definitions, tables), audit, state
                      → retrieval chunks (at most 1,800 characters, whole paragraphs, tables whole)
embeddings/       03  a vector per chunk from its text only (BGE-M3, or TF-IDF)
                      → label = nearest prototype of the 18 Italian labels; per segment, from the mean of its chunks
knowledge_base/   04  two SQLite files (structure + vectors) and a search; db/ holds the demo (28 PDFs of run 10)
main.py               01 → 02 → 03 → 04 in one command
```

## Run

```bash
python -m venv .venv && .venv/bin/pip install -r requirements.txt     # requirements-lock.txt: the exact versions
.venv/bin/python main.py input/doc.pdf --no-model              # one PDF into the knowledge base
.venv/bin/python main.py input/unseen/                         # every PDF of a folder
.venv/bin/python main.py parsed.json --no-kb                   # a parser JSON: segmentation and embeddings only
cd knowledge_base && ../.venv/bin/python kb.py search "entro quanti giorni devo denunciare il sinistro" -k 5
```

Parsing options: `--carrier`, `--no-model` (only the general rules and the memory; otherwise a model proposes
rule versions: by default OpenAI `gpt-6.2-sol`, key `NAVISIO_LLM_API_KEY` taken from `~/.config/navisio/openai.env`
when not set, no page text sent; `--provider ollama` for the local `gpt-oss:20b`, served with
`OLLAMA_CONTEXT_LENGTH=24576 ollama serve`), `--no-structure-check` (accept a rule version without checking that the
segmentation does not get worse: see below).
Segmentation and embeddings: `--profiles`, `--embed-model bge-m3|tfidf`, `--labels it|wp2`. Knowledge base:
`--db` (default `knowledge_base/db`, the demo), `--no-kb`.

`main.py` works in stages, each over all the documents: first the parsing of every PDF (with the local model,
`gpt-oss:20b` stays loaded, then it is unloaded to free the GPU: 13 GB do not fit next to BGE-M3 on a 16 GB card),
then segmentation and embeddings of every document (BGE-M3 loaded once), then the knowledge base. A PDF whose
parsing fails is reported and the others go on.

The parsing chooses its rules per document among versions proposed by the model; `main.py` gives it the
segmentation's gold-free check (`segment_auto.structure_check`): a version is rejected if the segmentation's state
or one of its shares (numbering gaps, numbered units with no text, segments to review, text under no heading) gets
worse by more than 0.02. Since 9 Dec the default model is OpenAI `gpt-6.2-sol` (user's decision): on the
segmentation silver, dev article F1 0.903 against 0.882 with `gpt-oss:20b` (test 1.000 with both), about 0.52 $ for
the 8 silver PDFs. Replaying the same proposed versions with the check changed no choice on the 8 silver PDFs (it
rejected two Sara versions that would have made the segmentation `failed`, not the chosen ones); it is a safety
net, and it cannot see levels assigned differently from the gold when the structure stays consistent.

For each document `knowledge_base/out/<name>/` (`-o`) gets `parsed.json` (the parser's JSON), `document.json`
(doc_id, carrier, parser, pages, state, seconds per step), `segmentation/` (`segments.json`,
`segments_audit.json`, `chunks.json`, `report.json`, `segments_outline.txt`, `profile.yaml`: the profile used)
and `embedding/` (`vectors.npy`, `records.jsonl`, `segment_labels.json`, `report.json`); a folder also gets
`summary.csv`. The document's state is the worst of segmentation (`safe` / `uncertain` / `failed`) and
embedding; when the segmentation fails the embedding is skipped and only the structure goes into the knowledge
base. Adding a document again (same PDF) replaces its rows.

From Python (steps 02 and 03 on a parser JSON):

```python
from main import Labeler, run_document, write_document
labeler = Labeler("bge-m3")                     # once: encodes examples and descriptions (cached in embeddings/cache/)
result = run_document(parsed_dict, labeler)     # result["state"]: safe / uncertain / failed
write_document(result, out_dir / doc_name)
```

**On the 28 PDFs parsed in run 10** (known, unseen, unseen2), BGE-M3 with the Italian labels: 25 `safe`,
3 `uncertain` (numbering gaps: Allianz Periodical4Life, Sara, Verti), 0 `failed`; 7,380 segments labelled,
8,899 records. Segmentation takes hundredths of a second per document; embedding 77 s in all on the GPU
(RTX 5070 Ti), 0.5 to 7.5 s per document.

## Tests

```bash
.venv/bin/python parsing/tests/test_pipeline.py                                   # parsing (plain-Python runner)
(cd segmentation && ../.venv/bin/python -m unittest discover -s tests -v)
(cd embeddings && ../.venv/bin/python -m unittest discover -s tests -v)
(cd knowledge_base && ../.venv/bin/python -m unittest discover -s tests -v)      # also main.run_document
```

## Documentation

`parsing/README.md`, `segmentation/README.md`, `embeddings/README.md`, `knowledge_base/README.md`: each step's
method, results and the reasons for its choices. The parsing experiments (runs 00-18, benchmark reports) are in
branch `rules`.
