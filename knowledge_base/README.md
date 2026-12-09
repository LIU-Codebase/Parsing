# Knowledge base (step 04, demo)

The segments of `../segmentation` and the vectors of `../embeddings` in two local SQLite files: no server, no new dependency
(Python's `sqlite3` and numpy). Built for a demo: simple, fast, everything on this machine.

```
db/kb.sqlite        structure                          db/vectors.sqlite   labels and embeddings
  insurers  (id, slug, name)                             meta            (model, labels, dimensions)
    └ documents (doc_id, name, parser, pages, states)    chunks          (chunk, segment_id, document_id, text,
        └ segments (type, number, title, path, text,                      label, scores, vector float32)
                    pages, review, parent, order)  ◄──── segment_labels  (segment_id, label, label_wp2, scores)
            └ positions (block, page, bbox)                     linked by segment_id / document_id
```

- **insurers**: the parser's carrier, otherwise the first word of the document name (files are named
  `insurer_product`); display names in `insurers.json`.
- **documents**: the parser's `doc_id` (sha256 of the PDF), name, parser, pages, the state of each step.
- **segments**: every segment of the document in reading order, with its parent, type, number, title, path
  of titles and verbatim text.
- **positions**: the page and box of every parser block a segment is made of (heading blocks marked), to
  show it in the PDF.
- **chunks**: one row per retrieval chunk: the embedded text, its vector (float32, L2-normalised, as a BLOB),
  the label and the top 3 labels with cosine.
- **segment_labels**: the label of each segment (the Italian label and its WP2 label).

The two files can be joined with `ATTACH` (`SELECT ... FROM segments s JOIN v.segment_labels l ON
l.segment_id = s.id`).

## Run

```bash
../.venv/bin/python ../main.py <PDF or folder> --no-kb      # steps 01-03 into out/ (without --no-kb: also step 04)
../.venv/bin/python kb.py build out/ --reset             # all documents of out/ (a folder, or a folder of folders)
../.venv/bin/python kb.py stats                          # counts, model, documents per insurer
../.venv/bin/python kb.py search "entro quanti giorni devo denunciare il sinistro" -k 5
../.venv/bin/python kb.py search "franchigia per il furto" --insurer zurich --label Limiti_Franchigie --type article
../.venv/bin/python -m unittest discover -s tests -v   # test_main.py: main.run_document (steps 02-03)
```

Adding a document again replaces its rows in both files; `--reset` starts from empty files. All the vectors
must come from the same model and label set (`meta`); otherwise the build stops.

**Search.** The question is embedded with the model of the stored vectors (`../embeddings/labeler.py`), compared with every chunk vector in one matrix product (the vectors are loaded
in memory at the first search), and the best chunk of each segment decides its score. Filters: insurer (slug
or name), document (name or id), label (Italian or WP2), segment type. Each hit has the insurer, document,
path, pages, label, the matching chunk, the whole segment text and its positions.

From Python:

```python
from kb import KnowledgeBase
kb = KnowledgeBase("db")
kb.search("il contratto si rinnova automaticamente?", k=5, insurer="reale")
kb.documents(insurer="zurich"); kb.segments_of("zurich_impresa"); kb.segment(segment_id)
```

## The demo database

`db/` holds the 28 PDFs parsed in run 10 (steps 02 and 03 with BGE-M3 and the Italian labels): 20 insurers,
28 documents, 8,729 segments, 47,266 positions, 8,899 chunk vectors (1,024 dimensions), 7,380 labelled
segments (the others, such as index entries and headings without text of their own, have no chunk). Build: 0.5 s. Size: 25 MB +
56 MB. Search: about 5 s the first time (loading BGE-M3), then about 0.01 s per question on the GPU.

Examples of the first hit: "entro quanti giorni devo denunciare il sinistro" → Zurich Impresa p. 54, "entro 5
giorni dall'evento", then CA Protezione Piccola Impresa art. 27.4 (three days) and Helvetia art. 8 (365 days); "franchigia
per il furto" → ITAS art. 3.2.7, "franchigia di 250 euro per sinistro". The retrieval quality is not
measured.

## Limits

- The insurer comes from the file name when the parser has no carrier; names not in `insurers.json` are
  shown capitalised (Argo, Ca, Piuvera).
- Brute-force search over all vectors: right for thousands or tens of thousands of chunks. For many more, a
  vector index (sqlite-vec, FAISS, Qdrant) would replace `KnowledgeBase.search` with the same tables.
- `kb.py build` reads the output folders of `../main.py` (`out/<name>/`); `main.py` without `--no-kb` adds each
  document itself (`add_document`).
