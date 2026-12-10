# Segmentation silver set

A benchmark for step 02: on a dozen pages per PDF, the units a reader would expect (sections, articles,
clauses, glossary entries, tables), annotated from the PDF itself, never from a segmentation output.

| File | |
|---|---|
| `pages.yaml` | the 8 PDFs (5 `dev`, 3 `test`) and the pages chosen for each, by kind |
| `specs/<doc>/p<N>.json` | the annotation: the units that start on page N (`../silver_tools.py` documents the format) |
| `specs/<doc>/context.json` | units enclosing the pages but starting elsewhere: parents only, not measured |
| `gold/<doc>.json` | built by `../.venv/bin/python silver_tools.py build <doc>`: units with type, number, title, page, start, parent |

## How it was made (9 Dec 2026)

- **Pages** chosen from each PDF's own index and page titles before looking at any output: 2 glossary, 3 general
  rules, 3-4 of one cover section, 2 on claims, 1-2 annex (AXA, 11 pages of conditions in all: every page).
- **Annotation** by Claude from `silver_tools.py lines <doc> <page>` (the PDF text layer, numbered lines with size
  and bold), with no segmentation output open. Allianz Periodical4Life has an unusable text layer (words lost and
  shuffled): its pages were read from the rendered page and heads/starts written as literals (`"=..."`).
- **Review**: the user checks a sample; after that the dev set is frozen (changes only for errors found in a
  review, recorded below). The 3 test PDFs get their pages and annotation later, the same way, before any of
  their outputs is looked at, and are measured once.

## Conventions

- **part**: a top-level division with its own heading: section, sector, chapter ("SEZIONE I", "SETTORE A",
  "RCL - SEZIONE …", "COSA FARE IN CASO DI SINISTRO"), the glossary, an annex. A part may sit inside another
  part (Sara: "SXRC - Sezione Responsabilità Civile" inside "COSA FARE IN CASO DI SINISTRO").
- **group**: an unnumbered heading that groups articles inside a part ("COSA È ASSICURATO E CONTRO QUALI DANNI",
  "Che cosa posso assicurare"), wherever it is printed: a caps heading in the column flow just before an article
  (Verti "GESTIONE DEL CONTRATTO E CONDIZIONI GENERALI", "MODIFICHE AL CONTRATTO") opens a group that runs to the
  next group or part, even when it looks like a side label. A section's own mini-index (AXA: the list of the articles under the section
  title) is not a unit.
- **article**: a numbered unit with a title ("ART. 14 OGGETTO…", "1.2 Diritto di recesso", "NC. 1 - …",
  "Art. 5 – Cosa succede…"); an unnumbered "Premessa" at the head of a part is an article with `number: null`.
  The title is the number plus the heading lines (Groupama: "ART. 14" and "OGGETTO DELL'ASSICURAZIONE" are one
  title).
- **clause**: a unit inside an article with its own heading: numbered ("2.5.1", "RCL. 2.1", "A.1)"), lettered with
  a heading ("a. Determinazione del premio"), or a named condition whose title is set apart from the body
  (Sara's "- Attività sindacale / ATTIVITÀ SINDACALE", Verti's "» Responsabilità civile trasportati"). Not
  clauses: items of a running list ("a) incendio;", "1. danni materiali…"), numbered paragraphs without a
  heading (Allianz "2.1 Il Contratto può…"), and a sub-heading in the body's own style (AXA "Età
  dell'assicurato", Sara "Sanzioni" in an all-bold article): these are text of their article.
- **definition**: a glossary entry; the title is the term as printed.
- **table**: a table the reader sees as one, with its parent.
- Not units: running headers and footers, page numbers, banners repeated on every page (Verti's vertical
  "1. Norme generali"), sidebar FAQ boxes and example boxes (Verti), forms.
- `start`: the first words of the unit's own text, `null` when the text begins with a child (an article whose
  first content is clause 1.1) or when it starts in another column of the text layer (two Verti articles).

## What is measured

`silver_bench.py` compares a folder of `segment_auto` outputs with the gold, on the gold pages only. A predicted
segment matches a gold unit when it starts on the same page and its label agrees with the gold title (after
normalising case, punctuation and spaces; a missing leading number is tolerated). Per gold type: precision,
recall and F1 (a match counts for F1 only with the same type: role `article` for an article …); `boundary` is
the same, ignoring the type among part/group/article/clause; for the matches, number and parent accuracy.
Thresholds agreed (Dec 2026): article F1 ≥ 0.90.

## Test split

UniSalute PMI Bronzo (63 units), Poste Welfare Infortuni (64), Reale Casamia (52): pages chosen on 9 Dec 2026
from bookmarks / the printed index / page titles, annotated the same way, before any segmentation output of these
pages was looked at. Review sample: `review_sample_test.md`, confirmed by the user without changes (9 Dec):
the test gold is frozen. Measured once, after the review, with the code as
it stands then; not used to tune anything.

## Results (test split)

| Run (9 Dec 2026, main.py, gpt-oss local) | article F1 | boundary F1 | definition F1 | clause F1 | part F1 | number acc. | parent acc. |
|---|---|---|---|---|---|---|---|
| first measurement (frozen gold, code of the dev work) | **0.594** | 0.880 | 0.891 | 0.209 | 0.235 | 0.675 | 0.667 |
| second, after the parsing rule `only_if_no` "1. TITOLO IN MAIUSCOLO" | **1.000** | 0.880 | 0.891 | 0.829 | 0.235 | 0.963 | 0.815 |
| 10 Dec, OpenAI parsing + layout/OCR repairs (`seg_fix`; the repairs fire on none of the 3 test PDFs) | **1.000** | 0.930 | 1.000 | 0.829 | 0.222 | 0.963 | 0.815 |

The first measurement found UniSalute and Reale Casamia with levels inverted (articles "1. OBBLIGHI…" given no
number by the parser, so "1.1" was taken as the article). The parsing rule that fixes it was chosen on that
diagnosis and checked on all 28 PDFs (it changes only 3: `parsing/README.md`), so the second line is no longer
an unseen measurement. Open: parts typed as groups (Reale, UniSalute), Reale glossary p10 entries read as
titles, UniSalute lettered clauses a)–g).

Same run, dev split: article F1 0.882 (Sara 0.700): gpt-oss chose this time its own heading pattern for Sara
("NC. 1 -" as article; the earlier run kept the general rules: 0.913). The parsing rule does not touch Sara.

## Results (dev split)

| Run (9 Dec 2026) | article F1 | boundary F1 | definition F1 | clause F1 | part F1 | number acc. | parent acc. |
|---|---|---|---|---|---|---|---|
| parsing run 10 + segmentation of 9 Dec morning | 0.851 | 0.728 | 0.641 | 0.261 | 0.615 | 0.705 | 0.743 |
| current parsing (main.py, gpt-oss local) | 0.794 | 0.674 | 0.657 | 0.222 | 0.650 | 0.697 | 0.743 |
| + `repair_parser_blocks` | **0.915** | 0.829 | 0.877 | 0.366 | 0.650 | 0.871 | 0.772 |
| OpenAI parsing, from scratch (`fresh_run`) | 0.903 | 0.836 | 0.913 | 0.392 | 0.714 | 0.877 | 0.785 |
| + layout/OCR repairs (10 Dec: key_value headings, index evidence, numbered paragraphs, running lines, "Art." splits) | **0.948** | 0.903 | 0.924 | 0.487 | 0.809 | 0.950 | 0.842 |

The 10 Dec repairs (`../README.md`) on the same parser outputs: Allianz boundary F1 0.774 → 0.963 (numbered
paragraphs no longer clauses, OCR-merged "Art." headings), Verti 0.709 → 0.864 (article F1 0.826 → 1.000: headings
the parser had paired with the other column as key_value), Groupama, Sara, AXA unchanged. Still open in Verti: FAQ
and example boxes read as headings/definitions, the named "» …" conditions inside clauses, "»" glossary entries.

Numbers are compared without their prefix ("NC. 1" = "1"). Open errors, by kind: parts the parser gives as plain
headings, typed as groups (Groupama "SETTORE A", "NORME CHE REGOLANO…", Sara "NORME…"); lettered or named clauses
not found or found as groups (Groupama Art. 16 a-c, Sara NC. 7 a-d and the RCL. 3 conditions); numbered
paragraphs read as clauses (Allianz "2.2 Puoi concludere…"); the running product name read as a definition
(Groupama), the copy label "Copia per il Cliente" and "C. Peso minimo" lines read as definitions (Sara); Verti's
vertical banner "1. Norme generali" and FAQ questions read as headings; articles missing from the parsing.

## Changes after the review

- 9 Dec 2026, user review (3 random pages per PDF, rest confirmed): Verti articles 1.6-1.14 belong to the group
  "GESTIONE DEL CONTRATTO E CONDIZIONI GENERALI" (p12) and 1.15-1.20 to "MODIFICHE AL CONTRATTO" (p14), not
  directly to part 1; the two groups were added and the start of 1.19 filled in by the user. A check of every gold
  page for heading-like lines (caps or larger than body) not used by any unit found no other skipped group
  (Allianz checked on the rendered pages). Dev set frozen after this change.
