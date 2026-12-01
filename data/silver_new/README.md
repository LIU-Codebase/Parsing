# Silver standard of the unseen PDFs

22 pages of 12 PDFs from `data/inputs/unseen` (11) and `data/inputs/unseen2` (Verti), to tell whether the rules
chosen per document by the model (`output/runs/07_dynamic_all`) are better than the general rules
(`output/runs/05_text_bbox`).

## How it was built

- **Pages:** for each PDF where the model changed the rules, the 2 pages (1 for Reale Casamia and Reale Salute)
  where the two outputs differ most (blocks with another type, heading marker, term or text). The pages measure
  the difference between the two systems; pages where they agree would add the same score to both.
- **Annotation:** by Claude (claude-opus-5-5), from the PDF's text-layer lines with font size and bold
  (`code/tools/silver_tools.py lines <doc> <page> --root data/silver_new`), **without looking at either output**,
  with the conventions of `data/silver`: headers, footers and page numbers excluded; a glossary entry is one
  `definition` (term + text + its list items); a numbered title gets a marker (`section` when the text says
  SEZIONE or a part letter, `article` for a single number "8.", `clause` for "8.1"); a table of professions or
  covers made of one line per item is annotated as list items; a figure-like matrix (CA p. 30, lines 5-40) is
  left out.
- **Not reviewed by a human yet.** The markers are a convention: "8. TITLE" as `article` may be read as `section`.

Specs per page in `specs/<doc>/p<N>.json`, gold files in `gold/<doc>.json`:

```bash
.venv/bin/python code/tools/silver_tools.py build <doc> --root data/silver_new
```

`benchmark.py` uses these gold files for the unseen sets automatically.

## Results (01/12/2026, mean over the 12 PDFs)

| | Start (original code) | General rules + exact text (05) | Rules chosen by the model (07) |
|---|---|---|---|
| Blocks F1 | 0.717 | 0.740 | **0.869** |
| Types | 0.644 | 0.652 | **0.884** |
| Headings F1 | 0.578 | 0.589 | **0.645** |
| Heading marker | **0.924** | 0.922 | 0.836 |
| Definitions F1 | 0.000 | 0.000 | **0.585** |
| Text | 0.873 | 0.867 | **0.903** |
