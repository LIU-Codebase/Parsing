# navisio_parsing

Parsing and normalisation of insurance PDFs (Team LIU, Challenge@PoliTO × Nano i-Tech).

PDF → **Docling** (layout: blocks, types, order) + **PyMuPDF** (the PDF's text layer: exact text, recovery,
page check) → **rules** (common + carrier config) → **structure** (insurance labels, links) → one
**parser-independent JSON** (`code/schema/parsed_document.schema.json`), ready for the segmentation step.

This is the `rules` branch: the code is reduced to what the WP2 benchmark chose (Docling + rules). PyMuPDF
alone stays as a parser for the synthetic tests and as a baseline. The small language models (hybrid and
SLM-only modes, NuExtract adapter) and Granite-Docling were removed; their code and results are at the tag
`wp2` (`git checkout wp2`).

Grouping blocks into clauses and rebuilding the section → article → clause hierarchy
is **not** done here: that is segmentation. Headings only get a `heading_hint`
(`section` / `article` / `clause` / `other` + number).

Block types: `heading`, `text`, `list_item`, `table`, `caption`, `footnote`, `figure`,
`page_header`, `page_footer`, `definition`.

## Folders

| Folder | Content |
|---|---|
| `code/` | `navisio_parsing/` (the package), `config/` (common rules + one file per carrier), `schema/`, `tests/`, `tools/` (benchmark, cost, silver standard and review-sheet scripts) |
| `data/` | `silver/` (40-page silver standard: `specs/` per page, `gold/`), `gold_navisio/` (20-page set), `samples/` (synthetic PDFs and gold files of the tests), `inputs/` (the PDFs to parse, ignored by git) |
| `output/` | everything the code writes: `wp3/` (current run: `docling/json/` saved Docling conversions of the 5 PDFs, `bench/`, `quality/`, `cost/`, `BENCHMARK.md`, `results.csv`), `wp2/` (the same for the results presented at WP2: `docling/json/`, `bench/`, `benchmarks/`), `silver_pages/`, `revisione/`. Only the reports are in git, not `bench/` and `docling/` |

The PDFs to parse, the 5 benchmark PDFs included, go in `data/inputs/` (or the folder in `NAVISIO_PDF_DIR`); git
ignores them. The virtual environment `.venv` stays at the root.

## Install

```bash
pip install -r requirements.txt
export PYTHONPATH=code        # run everything from the repository root; scripts in code/tools find it alone
```

Docling needs to download its models from Hugging Face the first time. If that is not
possible, export Docling JSON on another machine (`doc.save_as_json(...)`) and pass the JSON.

## Use

```bash
# one document (Docling is the default parser)
python -m navisio_parsing parse doc.pdf --carrier zurich -o output/doc.json
python -m navisio_parsing parse doc.json --pdf doc.pdf --carrier zurich -o output/doc.json   # saved Docling JSON
python -m navisio_parsing parse doc.pdf --parser pymupdf -o output/doc.json                  # PyMuPDF baseline

# gold set: write a template from the rules output, correct it by hand
python -m navisio_parsing gold doc.pdf --pages 3,4,12 -o gold/doc.json

# gold set from the systems' disagreement: pick the pages where other outputs of the same PDF differ most from the
# rules (a block is in dispute when --min-votes systems give another type) and list each system's type in `candidates`
python -m navisio_parsing gold doc.pdf --compare output/a.json output/b.json --top-pages 6 --min-votes 2 -o gold/doc.json

# score one output
python -m navisio_parsing eval output/doc.json gold/doc.json

# scorecard without gold, optionally compared with another system's output
python -m navisio_parsing quality output/doc.json --pdf doc.pdf [--compare output/other.json]

# benchmark: each parser (+ rules) on a folder, one CSV
python -m navisio_parsing bench pdfs/ --gold gold/ --docling-json docling_json/ \
       --parsers pymupdf docling --out bench_out

# new carrier: copy code/config/carriers/_template.yaml to code/config/carriers/<name>.yaml, then validate it
# (unknown keys, types, regexes, `meta` block) and print the scorecard of a sample PDF
python -m navisio_parsing check-carrier <name> --pdf sample.pdf

# resource cost of the parsing step (seconds per page, peak RAM, peak GPU memory)
python code/tools/parser_cost.py docling doc1.pdf doc2.pdf
```

## Try it on a real PDF

Put the PDF anywhere (for example in the project folder) and run everything from the project root.

```bash
python3 -m venv .venv && source .venv/bin/activate        # once; later only the "source" part
pip install -r requirements.txt
export PYTHONPATH=code
python -m navisio_parsing parse doc.pdf --carrier zurich -o output/doc.json --debug
```

Without `--carrier` only `code/config/common.yaml` applies. `--debug` keeps `style`, `confidence`
and `source` in each block.

### Inspect the JSON

```bash
# overview: parser, carrier, block types, counters of the rules, page check
python - <<'EOF'
import json, collections
d = json.load(open("output/doc.json"))
print({k: d[k] for k in ("doc_id", "parser", "carrier")}, "pages:", len(d["pages"]))
print(collections.Counter(b["type"] for b in d["blocks"]))
print(collections.Counter(b.get("source") for b in d["blocks"]), "(needs --debug)")
r = d["report"]
print(r["rules_fired"])
print("text_kept:", r["page_check"]["text_kept"], "pages below threshold:", r["page_check"]["pages_below_threshold"])
EOF

# headings (marker + number), then the uncertain ones (style-only headings have confidence 0.6)
python -c "import json;[print(b['prov'][0]['page'],(b.get('heading_hint') or {}).get('marker'),b['text'][:70]) for b in json.load(open('output/doc.json'))['blocks'] if b['type']=='heading']"
python -c "import json;[print(b['prov'][0]['page'],b['confidence'],b['type'],b['text'][:70]) for b in json.load(open('output/doc.json'))['blocks'] if b['confidence']<0.8]"

# glossary entries and where they are (a count per page shows leaks outside the glossary)
python -c "import json;[print(b['prov'][0]['page'],repr(b['term']),'|',b['text'][:60]) for b in json.load(open('output/doc.json'))['blocks'] if b['type']=='definition']"
python -c "import json,collections;print(sorted(collections.Counter(b['prov'][0]['page'] for b in json.load(open('output/doc.json'))['blocks'] if b['type']=='definition').items()))"

# every block of one page
python -c "import json;[print(b['id'],b['type'],repr(b['text'][:80])) for b in json.load(open('output/doc.json'))['blocks'] if any(p['page']==5 for p in b['prov'])]"

# pages where text is lost (share of the PDF's text layer kept, per page)
python -c "import json;print({p:v for p,v in json.load(open('output/doc.json'))['report']['page_check']['per_page'].items() if v<1})"

# schema validation
python -c "import json,jsonschema;jsonschema.validate(json.load(open('output/doc.json')),json.load(open('code/schema/parsed_document.schema.json')));print('schema ok')"
```

Reading the results: a definition outside the glossary pages means the zone did not close
(see `end_markers` and the carrier file); many headings with confidence 0.6 are bold text, not
titles (a heading pattern or `heading_style` in the carrier file); `margin_candidate` blocks (confidence 0.5) are margin text that was kept
because it did not repeat, often a footer such as "3 di 52 modello ..." that needs a
`margin_patterns` entry in the carrier file.

## What runs where

`RuleNormalizer.normalise` runs the rules in this order, then `structure` adds the insurance labels:

| Step | What it does |
|---|---|
| Text from the PDF layer (`docling.text_from_layer`) | on pages where Docling's text is unreliable, its blocks keep their type and order and take the PDF's exact text |
| Split inline headings | "Art. 4 – Title" cut from its body; a bracketed note before it split off (`pre_note`) |
| Margins | headers, footers, page numbers, boilerplate removed |
| Recover missing text | text the parser dropped (text boxes) added back from the PDF's text layer |
| Definitions | glossary entries → `definition` blocks (term + text), also two-column and across pages |
| Reading order | two-column pages rebuilt |
| Clean | whitespace and line-break hyphenation |
| Headings | block type and heading hint (`section` / `article` / `clause` / `other` + number) |
| Merges | paragraphs and tables split across pages/columns |
| Values | amounts, %, dates, days (`values`, with spans) |
| Structure | toc entries, form fields, notices, examples, formulas, key/value, links, section paths |

Text is never "normalised" in place: amounts and dates are added as `values` with their character span, so
citations stay exact.

## Notes before a heading (pre_note)

Some policies print a note in brackets right before an article, and the parser returns the three as one block:
"(Disciplina valida se la durata è maggiore o uguale a due anni) Art. 1.2 – Durata e proroga\nIl contratto ...".
The heading patterns only look at the start of a block, so the article was lost. `pre_note_patterns` (a note in
brackets of 3–300 characters by default; a carrier file can add shapes) splits such a block when a section or
article heading follows the note: the note becomes a `text` block flagged `pre_note` (never a heading), then the
heading and its body are split as usual. It also cuts the plain-text pages (`split_plain_page`) at such lines.
A note with no heading after it ("(vedi sopra) ai sensi dell'Art. 1892 ...") is left alone. Counter:
`split_pre_note`. When the block has no line breaks (Docling joins the lines of a block), the note is split off
but title and body stay together, since where the title ends cannot be told from the text: up to
`heading_style.max_chars` the block is an article heading that also holds the body, beyond it it stays text.

## Definitions (glossary)

The "Definizioni" / "Glossario" section of a policy wording becomes one block per entry:

```json
{"type": "definition", "term": "Fabbricato",
 "text": "l'intera costruzione edile, compresi fissi, infissi e impianti.", "prov": [...]}
```

`term` and `text` are exact substrings of the PDF text (only whitespace and line-break
hyphenation are fixed); the separator (`:`, `–`, `-`) is dropped and nothing else.
`term` exists only on `definition` blocks. The step (`RuleNormalizer.definitions`) runs
before reading order, and only inside a *glossary zone*: from a heading
matching `section_patterns` to the next section or article heading (`heading_patterns`).

- **Several entries in one block**: parsers often return a run of entries as one block. A line that
  starts a new entry after a line ending a sentence (`paragraph_merge.terminal_chars`) starts a new
  block; the bbox is cut by line count.
- **Pattern entries** (confidence 0.9): a block starting with `Term: definition` or
  `Term – definition` (`entry_patterns`, earliest separator wins), or whose leading bold
  run (`style.bold_prefix`, set by the PyMuPDF adapter) is a short term followed by plain text.
  `Term indica/significa ...` has no separator: the term stops before the verb, and the verb
  stays in `text` (nothing is dropped). This also applies when the verb is part of the bold run.
- **Two-column glossaries** (confidence 0.7): a short
  left-column block (no final period) and the right-column block it overlaps vertically by
  `pair_min_vertical_overlap` become one block. The two must be each other's only neighbour;
  anything ambiguous is left unpaired rather than paired with the wrong row.
  `prov` has one entry per page and its bbox spans both parts.
- **Page breaks**: the last block of a page (a term with nothing beside it) is paired with the
  first block of the next page (a definition with no term beside it).
- **Continuations**: a text block starting in lowercase right after a definition that does not
  end in `.;:!?` is appended to it (`paragraph_merge`).

Three more shapes (`layouts`), seen on the Generali and Italiana PDFs, are tried after the pattern entries:

- **table** (confidence 0.8): the parser read a two-column glossary as a `table` (both PyMuPDF and Docling
  do so on Generali). Each row whose first cell is a term and whose second cell is a sentence becomes a
  `definition`; a row with an empty first cell continues the previous one; "definition: - item; - item" in a
  cell becomes the definition plus one `list_item` per item. Tables of amounts or fund names are left alone.
- **term_line** (0.8): `TERM\ndefinition` in one block (Italiana with PyMuPDF). The first line is a term
  when it is in capitals or at most `term_line_max_ratio` of the longest line below, and the next line
  starts a sentence (a wrapped sentence goes on in lower case).
- **stacked** (0.7): a term block with its definition block right below it, left-aligned within
  `stacked_max_gap` points (Italiana with Docling, where the term is a `section_header`).

A term is short, one line, starts in upper case, does not end in `.:?!`, is no section/article/clause
heading and matches no `term_stoplist` entry ("Esempio", "Nota", "Avvertenze" ...). Since a glossary zone can
open too early (the cover title "Glossario e Condizioni di Assicurazione" of Zurich Salute), these three
shapes are only candidates: they are kept when their term sits in a run of at least `alphabetical_min_run`
terms in alphabetical order, counting the pattern entries of the zone too; a table is kept when
`table_min_term_rows` of its rows are. Pages read with the plain-text fallback (no layout, arbitrary line
breaks) are skipped by `term_line` and `stacked`.

On the silver standard (`data/silver/`, 40 pages) the definition F1 goes from 0 to 0.94 (PyMuPDF) / 0.79
(Docling) on Generali and to 0.93 / 0.97 on Italiana; Zurich is unchanged. Allianz goes to 0.98 with
Docling only: its glossaries are on pages with an invisible text layer, read with Docling's layout and the
layer's text (next section); with PyMuPDF alone it stays at 0.

Config group `definitions` in `code/config/common.yaml` (lists are appended by carrier files):

| Key | Meaning |
|---|---|
| `enabled` | switch the step off |
| `section_patterns` | regexes for the heading that opens a glossary |
| `section_max_chars` | the opening heading is a block at most this long |
| `end_markers` | `heading_patterns` markers that close the glossary (`section`, `article`); a carrier can add `clause`, see `code/config/carriers/zurich.yaml` |
| `end_patterns` | regexes on the first line of a block that also close the glossary, when what follows it has no heading (see `code/config/carriers/allianz.yaml`) |
| `entry_patterns` | regexes for `Term: definition` / `Term – definition` / `Term indica ...`; named group `term` |
| `term_max_chars` | longest accepted term (60) |
| `pair_min_vertical_overlap` | two-column pairing: overlap as a share of the shorter block's height (0.5) |
| `layouts` | shapes tried after the pattern entries: `table`, `term_line`, `stacked`, `columns` (all by default) |
| `term_line_max_ratio` | term_line: first line at most this share of the longest line below (0.6), unless in capitals |
| `stacked_max_gap` | stacked: max x misalignment and vertical gap in points (15) |
| `table_min_term_rows` | table: share of rows that must be term + sentence, and in alphabetical order (0.6) |
| `alphabetical_min_run` | table/term_line/stacked entries are kept inside a run of at least this many sorted terms (3) |
| `term_stoplist` | regexes for standalone lines that are never terms |

Report counters (`rules_fired`): `definitions_found`, `definitions_paired_columns`,
`definitions_paired_stacked`, `definitions_term_line`, `definitions_from_table`,
`definitions_rejected_<shape>` (out of alphabetical order), `definitions_continued`, `definition_blocks_split`.

The step runs after the margin cleanup, so text left in the top/bottom bands is treated as content (a
glossary page often starts there); called with `margins_removed=False` it skips the bands instead. The page
checker counts the words of `term` as kept.

A block right below a standalone term heading (Docling) is that term's definition even when it reads
"Something: ..." (Allianz "Set informativo" / "Documentazione precontrattuale composto da: ..."), so the pattern
entries skip it.

Not covered: glossaries on plain-text pages with the PyMuPDF parser, an opening heading in the same block as the
first entry, and lists or worked examples inside an entry other than "definition: - item; - item"
in a table cell (they stay in the definition text).

## Structure labels (rules.structure)

The last step adds insurance labels on top of
the generic types. Config group `structure` in `code/config/common.yaml`.

| Label | What | How it is found |
|---|---|---|
| `toc_entry` | a line of a table of contents | blocks after an "Indice"/"Sommario" title on its page (and the next page if most of its blocks end with a page number); a table there, or one Docling labels `document_index`, gives one entry per row |
| `form_field` | a field label of a form to fill in | pages with at least `form_min_fields` short capital labels or blank lines (`____`), at least `form_min_share` of their text blocks; bulleted questions stay list items, section bars stay headings |
| `notice` | a warning or an explanation box | `notice_patterns`: "Avvertenza", "Attenzione", "Importante", the KID comprehension alert, "Come si applica / funziona ...?"; a one-line title ending in "?" takes the plain text below it (one box, one block) |
| `example` | a worked example | `example_patterns`: "Esempio", "ESEMPIO"; a one-line title takes the text and list items below it (one box, one block) |
| `formula` | a formula | `formula_patterns`: "Danno liquidabile = Danno accertato * (...)"; Docling's `formula` label too |
| `key_value` | a DIP box: label on the left, content on the right | short labels (≤ `key_max_chars`, ≥ 3 letters) in a left column at most `key_max_width` of the page; each content block goes to the label within `key_max_gap` points whose right edge it starts after; `key` = label, `text` = first content block, the others are `children` placed right after it. Only on pages with two or more pairs where labels are at least `key_min_label_share` of the left column (so a two-column page is left alone) |

Fields added to the blocks:

- `aliases` (definitions): other names of the term, each a substring of it: "Carenza - Termini di Carenza",
  "Appaltatore/Subappaltatore", "(c.d. NAV)", "(detta anche ...)", "(o mancata abitazione)"; aliases starting with
  a preposition or made of one lower-case word are dropped.
- `children` (definition, key_value): ids of the following blocks that belong to it. A definition's list items
  and paragraphs are merged into its text (a paragraph only when the definition ends with ":" or the paragraph
  starts in lower case); the notice, formula and example boxes that follow it, up to the next definition or
  heading, are its children. A glossary read as a table is cut before such boxes inside a cell, and Docling's
  loose copies of the cells' text over an accepted glossary table are dropped.
- `section_path`: titles of the headings above the block, `" > "` separated. Level: section 1, article 2,
  clause 2 + depth (4.1 is 3), any other heading 4.
- flag `legal_emphasis`: body text (≥ `emphasis_min_chars`) set in bold, which the conditions use for forfeiture,
  nullity and limits of cover. Bold comes from PyMuPDF's style, or for other parsers from the PyMuPDF blocks of
  the same PDF that overlap the block.

The silver standard has these labels (`silver/CONVENZIONI.md` at the tag `wp2`); `evaluate` gives `<label>_precision / _recall /
_f1`, `key_accuracy` and `children_precision / _recall` (parent -> child links on matched blocks). A gold file without any of them (written before) is compared through `legacy_view`
(key_value -> heading + text, toc_entry -> list_item, form_field / notice -> text, example title -> heading).
Results per parser in `output/wp3/BENCHMARK.md` (WP2: `output/wp2/benchmarks/BENCHMARK.md`). Counters: `toc_entries`, `form_fields`,
`form_pages`, `notices`, `examples`, `key_values`, `definition_aliases`, `definition_children`, `legal_emphasis`.

## Pages that PyMuPDF reads as fragments

On some PDFs PyMuPDF's font-aware extraction (`dict`) returns a page as scattered fragments and keeps a
small part of the text (Allianz Periodical4Life, pages 50-84: about 20%). The `pymupdf.min_text_share`
setting (0.9) compares, per page, the characters kept by that extraction with those of the plain text
layer; below it the page is read with the plain extraction. The text is complete, but a page then comes as
one block with no font size or bold, so it is never a heading by style, and it is cut only before lines
that open a section or an article (`split_plain_page` in the report). Glossary entries on such pages are
not separated: PyMuPDF gives no position for their lines. Set it to 0 to turn the fallback off.

On Allianz these pages draw the text as images over an invisible text layer, so Docling without OCR sees
nothing there. With OCR Docling finds the layout (each glossary term as a heading, its definition below) but
part of the recognised text is garbage. `docling.text_from_layer: failing` (the default) combines the two: on the
pages that fail `min_text_share`, Docling's blocks, types and order are kept and their text is replaced by the
lines of the PDF's text layer (`parsers.text_from_layer`):

1. each layer line gets the position where `page.search_for` finds it (the font-aware extraction misses
   these lines, the search does not); a short line ("per") is found in many places, so positions are only a hint;
2. a line that starts, or goes on after a sentence end, with the whole text of a short block followed by a
   capital is cut there: "AppendiceDocumento" (term glued to its definition) becomes "Appendice" + "Documento";
3. the lines are aligned to the blocks in reading order (dynamic programming, monotone): score = share of the
   line's words in the block's OCR text + 0.3 if the line's position is inside the block; the piece after a
   cut term never goes back to that term's block;
4. a block that gets no line is dropped (OCR text with nothing behind it in the PDF).

The report counts the blocks in `text_from_layer`. On the Allianz glossary pages of the silver standard the
definition F1 goes from 0 to 0.98 (terms right 95%); the other four PDFs have no such page and are unchanged.
`code/config/carriers/allianz.yaml` turns Docling's OCR on for this reason.

## Docling on real PDFs

`--parser docling` converts a PDF with Docling (layout and table models, downloaded to the Hugging Face cache
on first use, about 500 MB) and runs the same rules. `docling.ocr` in the config turns Docling's OCR on or off
for a PDF source; the carrier files of PDFs with a text layer turn it off. To convert once and re-run the rules
many times, save the Docling JSON and parse that, passing the PDF for the checks:

```bash
python -m navisio_parsing parse output/wp3/docling/json/doc.json --parser docling --pdf doc.pdf --carrier zurich -o output/doc.json
```

## Benchmark

From the 5 PDFs in `data/inputs/` to the results, in one command:

```bash
.venv/bin/python code/tools/benchmark.py --convert --out output/<run>   # about 3 minutes
```

`--convert` converts every PDF with Docling from scratch (OCR as in the carrier file), saving the conversion in
`<run>/docling/json/` and its cost in `<run>/cost/docling.jsonl`; without it the saved conversions are reused
(rules only, about 1 minute). `code/tools/benchmark.py` then runs Docling + rules on the 5 PDFs and writes
`<run>/bench/`, `<run>/quality/` (scorecard per PDF), `<run>/BENCHMARK.md` and `<run>/results.csv`: accuracy on the
silver standard, quality without gold on the whole PDFs and the cost of the parsing step. `--out` defaults to
`output/wp3`. Only Docling runs as a parser (WP2 choice); PyMuPDF works inside its pipeline (text layer, recovered
text, page check). The PyMuPDF + rules baseline stays in `output/wp2`. A new parser is one more entry in `SYSTEMS`
and one cost file, so every parser is compared on the same table.

`quality --compare` then scores the Docling output against the PyMuPDF one. Docling labels list items
(`list_item`) and figures, which the PyMuPDF path never does, so the type agreement between the two is low
on lists by construction. Headings that Docling labels are not "uncertain" for `headings_uncertain_share`,
so a low value there says nothing about their quality.

## Carriers: common rules + configuration

`code/config/common.yaml` holds the generic rules. `code/config/carriers/<name>.yaml` only adds
what is different (lists are appended, values replaced). The report gives
`carrier_config_lines` and `rules_fired`: use them, with the time spent, to estimate the
effort per carrier against the savings over an LLM approach.

## Adding a parser

Write one function in `parsers.py` that returns a `Document` of raw blocks
(type, text, rows, page, bbox) and add it to `PARSERS`, then add it to `SYSTEMS` in `code/tools/benchmark.py`.
Done: PyMuPDF, Docling (Granite-Docling at the tag `wp2`). Next candidates: MinerU, PP-StructureV3 /
PaddleOCR-VL, Mistral OCR.

## Quality without gold (quality.py)

A scorecard computed from the output JSON (and the PDF's raw text), with no model and no hand
labels. It catches failures, not whether a type is right: that needs the gold set or the
agreement between two systems. Limits live in the `quality` group of `code/config/common.yaml`;
a metric past its limit is `warn`. There is no composite score on purpose: one number would hide
which part got worse.

```bash
# scorecard of one output; --pdf enables the verbatim check, -o writes the lists of suspect blocks
python -m navisio_parsing quality output/doc.json --pdf doc.pdf -o output/doc_quality.json

# the same, plus agreement with another output of the same PDF (other parser or carrier)
python -m navisio_parsing quality output/docling.json --pdf doc.pdf --compare output/pymupdf.json -o output/cmp.json

# bench adds the scorecard columns to results.csv and writes agreement.csv (every pair of systems per PDF)
python -m navisio_parsing bench pdfs/ --parsers pymupdf docling --out bench_out
```

| Metric | Meaning | Limit |
|---|---|---|
| `schema_valid` | output validates against `code/schema/parsed_document.schema.json` | = 1 |
| `text_kept` | share of the PDF's words still in the output (`page_check`) | ≥ 0.99 |
| `verbatim_rate` | blocks whose text is found in the PDF's raw text (definitions: term and text apart) | ≥ 0.995 |
| `clause_sequence_ok` | clause numbers that follow each other (`1.22 → 2.1` ok, `6.5.18 → 6.5.20` not) | ≥ 0.99 |
| `headings_uncertain_share` | headings found only by font/bold | ≤ 0.25 |
| `definitions_suspect_share` | definitions with a repeated term or without words (a glossary that leaked) | ≤ 0.05 |
| `margin_residue_share` | kept margin blocks that repeat once digits are ignored (`3 di 52 modello ...`) | ≤ 0.01 |
| `table_empty_cell_share` | empty cells in tables | ≤ 0.30 |

Information only: `sec_per_page`.

`agreement` aligns the blocks of two outputs by text (exact, then fuzzy on a shared page) and gives
`block_overlap_f1`, `type_agreement`, `heading_agreement`, `definition_agreement` and
`order_agreement` (Kendall tau rescaled to 0..1), plus the blocks that differ. The blocks two systems
disagree on are the best ones to label by hand for a small gold set.

Example on the Zurich PDF: without `--carrier zurich` the scorecard gives `definitions_suspect_share`
0.11 and the comparison with the run that uses the carrier lists the 21 blocks (pages 99-100) that
changed from `definition` to `text`.

## Metrics with a gold file (evaluate.py)

Text similarity (1 − normalised edit distance), block precision / recall / F1,
type accuracy, heading P / R / F1 + marker and number accuracy, reading order
(adjacent pairs, Kendall tau), merge accuracy across pages, table shape and cell accuracy,
definition P / R / F1 (blocks of type `definition`) and `term_accuracy` (exact match of `term`
after whitespace/case normalisation, on matched definitions). The definition metrics are `null`
when neither the gold nor the output has a definition.
`page_check` in every report gives the share of the PDF's words kept per page
(no gold needed), like Team Orbis's "text kept", and flags pages under 95%.
For costs: `seconds_per_page`.

## Tests

```bash
python code/tests/make_sample.py          # synthetic 3-page CGA with typical layout problems
python code/tests/make_glossary_sample.py  # 3-page glossary: entries, two columns across a page break, continuation
python code/tests/make_docling_json.py    # Docling-like export with order errors and a dropped text box
python code/tests/test_pipeline.py        # rules on PyMuPDF and Docling JSON, glossary definitions, structure,
                                     # quality scorecard and agreement, CLI
```

The sample was built for these rules, so its perfect scores prove the code works,
not that the rules generalise. Measure generality on real documents, keeping one
carrier (or one document per carrier) out of rule writing.
