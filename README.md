# navisio_parsing

Parsing of insurance PDFs into one structured JSON (Team LIU, Challenge@PoliTO × Nano i-Tech).

```
PDF → Docling (layout: blocks, types, order)
    + PyMuPDF (the PDF's text layer: exact text, recovered text, page check)
    → rules (common.yaml + one carrier file per insurer)
    → structure (insurance labels, links)
    → JSON (code/schema/parsed_document.schema.json), ready for segmentation
```

Each block has a type, its exact text, page and bbox. Block types: `heading`, `text`, `list_item`, `table`,
`caption`, `footnote`, `figure`, `page_header`, `page_footer`, `definition`. Grouping blocks into clauses is
**not** done here (that is segmentation): headings only get a `heading_hint` (`section` / `article` / `clause` /
`other` + number).

This is the `rules` branch, reduced to what the WP2 benchmark chose: Docling + rules. The SLMs and
Granite-Docling are at the tag `wp2` (`git checkout wp2`).

## 1. Setup

From the repository root:

```bash
python3 -m venv .venv                     # once
.venv/bin/pip install -r requirements-lock.txt --extra-index-url https://download.pytorch.org/whl/cu132
export PYTHONPATH=code                    # in every new terminal: needed by "python -m navisio_parsing"
```

`requirements-lock.txt` holds the exact versions that produced `output/wp3` (Python 3.12, torch with CUDA 13.2):
with it the results are identical. `requirements.txt` only lists the direct dependencies; with it Docling's
OCR and text extraction may change slightly.

All commands below call `.venv/bin/python` directly, so the environment never needs to be activated.

Docling downloads its models from Hugging Face on first use (about 500 MB).

Put the PDFs to parse in `data/inputs/` (git ignores them). For the benchmark these are the 5 PDFs of the silver
standard, with the file names listed in `code/tools/silver_tools.py`.

## 2. Run everything: from the PDFs to the results

### One PDF to its JSON

```bash
OLLAMA_CONTEXT_LENGTH=24576 ollama serve        # once, in another terminal (without it: the rules without the model)
.venv/bin/python -m navisio_parsing process doc.pdf -o doc.json [--carrier <name>]
```

Every step of the pipeline (`code/navisio_parsing/process.py`), with a line per step on the terminal and
`report.process` in the JSON:

| Step | What happens |
|---|---|
| 1 signature | the same file (sha256) with the same rules: the output kept in the cache, at once. Otherwise its layout fingerprint (running headers and footers with digits masked, body font) is compared with the documents already processed: a new edition of a known document is close to it |
| 2 conversion | Docling once per file (kept in the memory); OCR only on the pages that need it (`docling.ocr: auto`: no text layer, text drawn as images, mostly pictures). Each OCR page gets a score (share of tokens that look like words); below `docling.ocr_min_quality` it is flagged with the other OCR engines installed, to convert again with `--ocr-engine <name>` |
| 3 rules | the general rules (`common.yaml` + carrier file) |
| 4 versions | first the memory: this document's best version so far (the version to beat) and the rules accepted for similar documents; only if none is accepted, the model proposes versions (see "Rules chosen per document") |
| 5 choice | every version runs on the PDF; the best one the document confirms is kept |
| 6 state | `safe` / `uncertain` / `failed` with the doubtful pages (see "Quality state") |
| 7 output | the standard JSON |
| 8 memory | the document's profile (insurer, fingerprint, rules chosen, gain, state; the versions it replaced in `history`): since its own version is always tried, it is replaced only by a better one; each profile counts how often it was accepted (wins) or rejected (losses) when reused, and the settings changed most often by accepted versions are given to the model as a hint |

The memory is `output/memory/` (`--memory <folder>` for another one): `profiles/<doc>.json`, `cache/<sha256>.json`,
`conversions/<sha256>.json`. Options: `--no-model` (rules and memory only), `--samples` (answers of the model),
`--refresh` (ignore the cache and the saved conversion).

**A model in the cloud** instead of the local one, once per PDF: any OpenAI-compatible endpoint. The API key is
read from the environment variable `NAVISIO_LLM_API_KEY`, which you set (it is never written to a file). By
default the cloud model gets only the outline, the titles and the margin lines, not the text of the pages
(`--share-pages` to send a few pages too):

```bash
export NAVISIO_LLM_API_KEY=...                   # your key
.venv/bin/python -m navisio_parsing process doc.pdf -o doc.json --provider openai --url https://api.openai.com/v1 --model <model>
```

A whole set with one memory, so each PDF can reuse what the earlier ones taught, then the benchmark report:

```bash
.venv/bin/python code/tools/process_set.py --set unseen --out output/runs/<NN>_<step>/unseen --memory output/runs/<NN>_<step>/memory
```

### The benchmark

```bash
.venv/bin/python code/tools/benchmark.py --set known --convert --out output/<run>
```

About 3 minutes on an RTX 5070 Ti. Docling converts each PDF from scratch (OCR only where the carrier file asks
for it), the rules run, the outputs are scored, and `output/<run>/` gets:

| Path | Content |
|---|---|
| `docling/json/<doc>.json` | Docling conversions |
| `bench/docling/<doc>.json` | final JSON of each PDF |
| `quality/docling/<doc>.json` | quality scorecard without gold, per PDF |
| `cost/docling.jsonl` | seconds per page, peak GPU and RAM, per PDF |
| `BENCHMARK.md`, `results.csv` | accuracy on the silver standard, quality, block counts, cost |
| `run.json` | date, commit, set and options of the run |

Options:

- `--set known` (default): the 5 PDFs of the silver standard in `data/inputs/`, with their carrier files (accuracy +
  quality); `--set unseen`: the PDFs in `data/inputs/unseen/`, no carrier file, no gold (quality only);
- without `--convert`: the rules run on saved conversions, `--docling-json <folder>` or `output/<run>/docling/json/`
  (about 1 minute): the quick way to measure a change to the rules;
- without `--out`: the run goes to `output/wp3`. Use a new folder for each experiment so nothing is overwritten;
- `--no-run`: only rebuild the report from the JSON already in `output/<run>/bench/`.

### Measure a change

Each step of the work is a run of both sets in `output/runs/<NN>_<step>/`, compared with the baseline
`output/runs/00_baseline/` (same conversions, so only the rules change):

```bash
.venv/bin/python code/tools/benchmark.py --set known --docling-json output/wp3/docling/json --out output/runs/<NN>_<step>/known
.venv/bin/python code/tools/benchmark.py --set unseen --docling-json output/unseen/baseline/docling/json --out output/runs/<NN>_<step>/unseen
.venv/bin/python code/tools/compare.py output/runs/00_baseline/unseen output/runs/<NN>_<step>/unseen
.venv/bin/python code/tools/compare.py --progress
```

`compare.py` prints the means of each run, the change per PDF and the regressions (a PDF worse by more than the
tolerance: 0.02 on the silver accuracy). `--progress` rebuilds `output/runs/PROGRESS.md`, one row per run. A change
is kept when the target metric improves on `unseen` and the silver accuracy of `known` does not drop beyond 0.02.

`--extra-rules <fragment.yaml>` applies a carrier-file fragment to every PDF on top of the rules (checked like a
model's fragment): the way to measure a setting before it goes into `common.yaml`, e.g. a proposal of `promote.py`.

### Cost per page (money and time)

```bash
.venv/bin/python code/tools/run_cost.py output/runs/<NN>_<step>/unseen [output/runs/<NN>_<step>/unseen2] \
    [--conversion-cost output/unseen/baseline/cost/docling.jsonl] [--project 100] [--gpu-watt 300 --eur-kwh 0.30]
```

For a run of `process_set.py`: seconds per page split into conversion (from a `parser_cost.py` file, since the runs
reuse saved conversions), rules and versions, and model; dollars per page from the model's tokens
(`report.process.rules.model_usage`, recorded for every call) at the prices of `code/config/prices.yaml` (update
them from the provider's price list); a local model costs only its electricity. `--project` gives hours and dollars
for N PDFs of the same mean size. `process_set.py` takes the provider options of `process` (`--provider openai
--url https://api.openai.com/v1 --model <model>`), with the key in `NAVISIO_LLM_API_KEY`.

### Recurring findings proposed for approval

```bash
.venv/bin/python code/tools/promote.py carriers --memory output/runs/<NN>_<step>/memory [--min-products 2]
.venv/bin/python code/tools/promote.py common   --memory output/runs/<NN>_<step>/memory [--min-insurers 3]
```

The winning versions stored in the memory are split into settings (a scalar with its value, one entry of a list).
A setting that won on several products of one insurer becomes `output/proposals/carriers/<insurer>.yaml` (a
carrier file with `meta`, checked with `check-carrier`); one that won on documents of several insurers becomes
`output/proposals/common.yaml`, to measure with `--extra-rules` on both sets. Each proposal has a
`.evidence.json` with the documents and gains behind every setting. Nothing is written into `code/config/` by the
tool: a person approves and copies. Settings `common.yaml` already has are left out. The insurer of a profile
comes from `--carrier`, `process --insurer`, or for `process_set.py` the file name (`<insurer>_<product>.pdf`).

### Rules chosen per document

Each PDF gets its own rules (`code/navisio_parsing/dynamic.py`). A local model (gpt-oss:20b) gets the general
rules (`common.yaml` with its comments, and the carrier file if any) and what the document shows (an outline of its
headings, the margin lines left in the text, the lines that look like numbered titles but are not recognised, and
the text of a few pages picked by simple signs: the index, the start of the glossary, a page of conditions). It
may change **any setting** it finds missing or wrong for this document, as a carrier-file fragment: a scalar
replaces the value, a list is appended, a key ending with `!` replaces a list (`end_markers!: [section]`). It
answers twice; every version is checked like a carrier file (`carrier_check.check_overrides`) and run on the PDF.

Each version is scored without gold, aspect by aspect:

| Aspect | Score |
|---|---|
| margins | − margin lines that repeat with digits masked |
| headings | titles of each kind whose numbers follow each other − 2 × those that do not |
| definitions | terms in alphabetical order − terms out of order − 2 × suspect definitions |
| text | text kept and verbatim must not drop |

A version is accepted only if **no aspect gets worse and one gets better**; among those the largest gain wins
(each aspect's gain relative to its size). With no accepted version the rules stay as they are.

```bash
OLLAMA_CONTEXT_LENGTH=24576 ollama serve        # once, in another terminal
.venv/bin/python code/tools/dynamic_rules.py --set unseen --docling-json output/unseen/baseline/docling/json --out output/runs/<NN>_<step>/unseen
```

A few minutes per PDF. The run folder gets `rules/<doc>.json` (the chosen fragment) and `variants/<doc>.json`
(every version tried with its scores and why it was rejected, and the model's answers: the data a later bandit or
RL step learns from), then the usual benchmark report (`benchmark.py --rules-dir`). `--samples` sets the answers
per PDF, `--model-cache <run> [<run> ...]` reuses the answers of earlier runs (several runs: all their versions
are tried, as in `output/runs/09_dynamic_pooled`, the reference run).

## 3. Run the steps separately

```bash
# parse one PDF (add --carrier <name> for the insurer's rules, --debug to keep style/confidence/source)
.venv/bin/python -m navisio_parsing parse data/inputs/doc.pdf --carrier zurich -o output/doc.json

# parse a saved Docling conversion: seconds instead of minutes, the PDF is still needed for the text layer
.venv/bin/python -m navisio_parsing parse output/wp3/docling/json/doc.json --pdf data/inputs/doc.pdf --carrier zurich -o output/doc.json

# quality scorecard without gold (--compare: agreement with another output of the same PDF)
.venv/bin/python -m navisio_parsing quality output/doc.json --pdf data/inputs/doc.pdf [--compare output/other.json] [-o output/doc_quality.json]

# score against a gold file
.venv/bin/python -m navisio_parsing eval output/doc.json data/silver/gold/doc.json

# check a carrier file (keys, types, regexes) and print the scorecard of sample PDFs
.venv/bin/python -m navisio_parsing check-carrier zurich --pdf data/inputs/doc.pdf

# parse a whole folder of PDFs (also new ones, without carrier file), one results.csv with the scorecards;
# --gold <folder> adds the accuracy when gold files are named <pdf stem>.json
.venv/bin/python -m navisio_parsing bench data/inputs --parsers docling --out output/<folder>

# cost of the parsing step alone, one fresh process per PDF (docling | docling-ocr | pymupdf)
.venv/bin/python code/tools/parser_cost.py docling data/inputs/doc.pdf

# tests (synthetic PDFs in data/samples; pytest is not needed)
.venv/bin/python code/tests/test_pipeline.py
```

Without `--carrier` only `code/config/common.yaml` applies.

### Gold files and silver standard

```bash
# gold template from the rules output, to correct by hand
.venv/bin/python -m navisio_parsing gold data/inputs/doc.pdf --pages 3,4,12 -o gold/doc.json

# pick the pages where other outputs of the same PDF disagree most with the rules
.venv/bin/python -m navisio_parsing gold data/inputs/doc.pdf --compare output/a.json output/b.json --top-pages 6 --min-votes 2 -o gold/doc.json

# silver standard: print a page's text-layer lines; rebuild data/silver/gold/<doc>.json from the page specs
.venv/bin/python code/tools/silver_tools.py lines <doc> <page>
.venv/bin/python code/tools/silver_tools.py build <doc>

# review sheet (xlsx + page images) for a human check of the silver standard, in output/revisione/
.venv/bin/python code/tools/make_review_sheet.py

# term references (term_refs) checked against the italics of the PDF, no gold
.venv/bin/python code/tools/term_refs_check.py
```

### Inspect an output JSON

```bash
# overview: block types, counters of the rules, page check
.venv/bin/python - <<'EOF'
import json, collections
d = json.load(open("output/doc.json"))
print(collections.Counter(b["type"] for b in d["blocks"]))
r = d["report"]
print(r["rules_fired"])
print("text_kept:", r["page_check"]["text_kept"], "pages below threshold:", r["page_check"]["pages_below_threshold"])
EOF

# headings with marker, glossary entries, blocks of page 5
.venv/bin/python -c "import json;[print(b['prov'][0]['page'],(b.get('heading_hint') or {}).get('marker'),b['text'][:70]) for b in json.load(open('output/doc.json'))['blocks'] if b['type']=='heading']"
.venv/bin/python -c "import json;[print(b['prov'][0]['page'],repr(b['term']),'|',b['text'][:60]) for b in json.load(open('output/doc.json'))['blocks'] if b['type']=='definition']"
.venv/bin/python -c "import json;[print(b['id'],b['type'],repr(b['text'][:80])) for b in json.load(open('output/doc.json'))['blocks'] if any(p['page']==5 for p in b['prov'])]"

# schema validation
.venv/bin/python -c "import json,jsonschema;jsonschema.validate(json.load(open('output/doc.json')),json.load(open('code/schema/parsed_document.schema.json')));print('schema ok')"
```

How to read them: a definition outside the glossary pages means the glossary zone did not close (`end_markers`
in the carrier file); many headings with confidence 0.6 are bold text, not titles; `margin_candidate` blocks
(confidence 0.5) are margin text kept because it did not repeat, often a footer that needs a `margin_patterns`
entry in the carrier file.

## 4. Folders

| Folder | Content |
|---|---|
| `code/navisio_parsing/` | the package: `parsers.py` (Docling, PyMuPDF), `rules.py`, `pipeline.py`, `quality.py`, `checks.py`, `evaluate.py`, `evidence.py` (the document's own structure), `dynamic.py` (rules chosen per document), `profiles.py` (memory: cache, fingerprints, profiles), `process.py` (every step for one PDF), `cli.py` |
| `code/config/` | `common.yaml` (rules for every PDF) and `carriers/<name>.yaml` (one per insurer, `_template.yaml` to start) |
| `code/schema/` | JSON schema of the output |
| `code/tools/` | benchmark, parsing cost, silver standard, review sheet, term references check |
| `code/tests/` | tests and the scripts that build the synthetic samples |
| `data/inputs/` | the PDFs to parse (ignored by git) |
| `data/silver/` | silver standard: 40 pages, 8 per PDF, reviewed by hand (`specs/` per page, `gold/` per PDF) |
| `data/gold_navisio/` | 20 pages on the same PDFs, annotated by Claude (not by hand) |
| `data/samples/` | synthetic PDFs and gold files of the tests |
| `data/silver_new/` | silver standard of the unseen PDFs: 22 pages of 12 PDFs, where the general rules and the model's rules differ (see its README) |
| `output/runs/` | one folder per step of the work (`<NN>_<step>/known`, `/unseen`) and `PROGRESS.md`; `00_baseline` is the reference |
| `output/memory/` | memory of `process`: profiles of the documents, cache of the outputs, Docling conversions (ignored by git) |
| `output/wp3/` | WP3 baseline of the 5 PDFs, with the Docling conversions reused by the runs |
| `output/unseen/baseline/` | first run on the 15 unseen PDFs, with their Docling conversions and `NOTE.md` |
| `output/wp2/` | results presented at WP2, including the PyMuPDF + rules baseline |

`data/inputs/` can be replaced by another folder with the variable `NAVISIO_PDF_DIR`.

## 5. How it works

### Rules, in order

`RuleNormalizer.normalise` (`rules.py`) runs these steps, then `structure` adds the insurance labels:

| Step | What it does |
|---|---|
| Text from the PDF layer | on pages where Docling's text is unreliable, its blocks keep type and order and take the PDF's exact text |
| Split inline headings | "Art. 4 – Title" cut from its body; a bracketed note before it split off (`pre_note`) |
| Margins | headers, footers, page numbers, boilerplate removed; repetition counted with digits masked, on enough pages or on a run of consecutive pages (`margins.repeat_min_run`) |
| Recover missing text | text the parser dropped (text boxes) added back from the PDF's text layer |
| OCR symbols | stray symbols OCR reads on logos ("自"), absent from the text layer, dropped |
| Definitions | glossary entries → `definition` blocks (term + text) |
| Reading order | two-column pages rebuilt |
| Clean | whitespace and line-break hyphenation |
| Headings | block type and heading hint; an amount or a decimal ("50.000 €", "2.05") is never a clause number |
| Merges | paragraphs and tables split across pages or columns |
| Values | amounts, %, dates, days (`values`, with spans) |
| Structure | toc entries, form fields, notices, examples, formulas, key/value, then the document's own evidence (below), links, section paths |

Text is never rewritten: amounts and dates are added as `values` with their character span, so citations stay
exact. The report of each output gives `rules_fired` (how many times each rule acted) and `page_check`.

### The document's own evidence (evidence.py)

A deterministic step, with no model and no string of a specific PDF: the document's structure is read from what the
document says about itself (group `evidence` of `common.yaml`; it runs in the structure step, after the toc and
form labels).

| Evidence | What it does |
|---|---|
| bookmarks | each title of the PDF outline is matched to a short block on its page (± `page_tolerance`, similarity ≥ `match_min_ratio`); the block becomes a heading with `heading_hint.source: bookmark` and a `level` (the bookmark depth placed against the numbered headings matched at the same depth) |
| printed toc | the `toc_entry` blocks are split into title and printed page; the offset between printed and PDF pages is learnt from the entries that match a block anywhere, then they are matched the same way (`source: toc`) |
| typography | Docling blocks get font, size and bold from the PDF spans in their box (`layer_*` style keys, not used by the style rule of `headings`); the sure headings (numbering pattern, bookmark, toc) give signatures (font, size, bold, capitals). A signature counts when it has ≥ `min_signature_support` sure headings, ≥ `min_signature_precision` of the short blocks written that way are sure headings, and ≤ `max_body_share` of the body blocks use it; other short title-like blocks with it become headings (`source: typography`, the signature's level) |
| references | "art. 3.2" in the text (`ref_patterns`, references to laws excluded by `ref_exclude_patterns`): an article cited but never found as a heading goes to `report.evidence.missing_refs` (diagnosis only) |

A list item or a bulleted line never becomes a heading this way (a bookmark may point at a bullet), nor text written
sideways in the margin. `report.evidence` holds the counts per source, the listed titles found and not found
(`agreement`: the share found, also the quality metric `evidence_agreement`), the signatures and the missing
references; the headings score of `dynamic.py` counts the listed titles found, and the model's prompt gets this
diagnosis. `demote_style_only` (off: on run 16 it helped unseen2 by +0.058 heading F1 but cost Zurich Impresa
0.024) turns back to text the headings found only by style whose signature is no title signature. PDF structure tags
are not read yet.

### Common rules and carrier files

`code/config/common.yaml` holds the rules for every PDF. `code/config/carriers/<name>.yaml` only adds what is
different for one insurer: lists are appended to common.yaml, values replace it. To add an insurer, copy
`_template.yaml`, fill `meta`, keep only the sections that differ and check it with `check-carrier`.

What the carrier files hold today: footer patterns with page numbers (`margin_patterns`), the repetition threshold
of the margins (`margins.repeat_min_ratio`), the end of the glossary (`definitions.end_markers`, `end_patterns`)
and Docling's OCR on or off (`docling.ocr`).

### Docling, OCR and the PDF's text layer

Docling's OCR is `auto` in `common.yaml`: the PDF is converted without OCR, then only the pages that need it
(`parsers.pages_needing_ocr`: no text layer, text drawn as images over an invisible layer, mostly pictures) are
converted again with OCR, run by run of pages, and their blocks replace the others (flag `ocr_page`; saved as
`<doc>.ocr_<a>-<b>.json` next to the conversion). `true` reads every page with OCR, `false` none; among the 5
PDFs only the Allianz carrier file keeps `true`. The engine is `docling.ocr_engine` (RapidOCR; EasyOCR and
Tesseract when installed). On Allianz pages 50-84 the
text is drawn as images over an invisible text layer: Docling without OCR sees nothing there, with OCR it finds
the layout (each glossary term a heading, its definition below) but part of the recognised text is garbage.

Docling decides where the blocks are and what they are; the text comes from the PDF's text layer, through
PyMuPDF (`docling.text_from_layer`, `parsers.text_from_layer`):

- `bbox` (the default): on every page with a reliable layer, each word of the layer goes to the block whose box
  holds its centre (the smallest, if boxes overlap); the block's text becomes those words, in the layer's order,
  but only when they are the same words as Docling's (a box drawn too narrow or over a neighbour keeps Docling's
  text). About 98% of the blocks get the exact text of the PDF; a word cut at the box edge ("medio-l") comes back
  whole. A block with no word in its box (OCR of an image) keeps Docling's text.
- on the pages that "fail" (PyMuPDF's font-aware extraction keeps less than `pymupdf.min_text_share`, 0.9, of the
  plain text: text drawn as images over an invisible layer), positions are unreliable, so the lines are aligned:

1. each layer line gets the position where `page.search_for` finds it (only a hint for short lines);
2. a line holding a term glued to its definition ("AppendiceDocumento") is cut after the term;
3. lines are aligned to blocks in reading order (monotone dynamic programming: share of the line's words in
   the block's OCR text, + 0.3 if the line's position is inside the block);
4. a block that gets no line is dropped (OCR text with nothing behind it in the PDF).

On the Allianz glossary pages of the silver standard this takes the definition F1 from 0 to 0.98.
`failing` uses the layer on those pages only, `all` on every page line by line, `off` never.

### Definitions (glossary)

The "Definizioni" / "Glossario" section becomes one block per entry:

```json
{"type": "definition", "term": "Fabbricato",
 "text": "l'intera costruzione edile, compresi fissi, infissi e impianti.", "prov": [...]}
```

`term` and `text` are exact substrings of the PDF text; only the separator (`:`, `–`, `-`) is dropped. The step
works only inside a *glossary zone*: from a heading matching `section_patterns` to the next section or article
heading (`end_markers`), or to a line matching `end_patterns`.

Shapes recognised:

| Shape | Example | Confidence |
|---|---|---|
| pattern entry | `Term: definition`, `Term – definition`, `Term indica ...`, or a bold term followed by plain text | 0.9 |
| table | a two-column glossary read as a table (Generali) | 0.8 |
| term_line | `TERM\ndefinition` in one block (Italiana) | 0.8 |
| stacked | a term block with its definition right below, left-aligned (Italiana) | 0.7 |
| columns | term in the left column, definition in the right one, also across a page break | 0.7 |

Several entries in one block are split; a lowercase block after a definition that does not end in `.;:!?`
continues it. A term is short, one line, starts in upper case and matches no `term_stoplist` entry ("Esempio",
"Nota" ...). Since a glossary zone can open too early, table, term_line and stacked entries are kept only inside a
run of at least `alphabetical_min_run` (3) terms in alphabetical order.

All keys are in the `definitions` group of `common.yaml`. Counters: `definitions_found`,
`definitions_paired_columns`, `definitions_paired_stacked`, `definitions_term_line`, `definitions_from_table`,
`definitions_rejected_<shape>`, `definitions_continued`, `definition_blocks_split`.

Not covered: an opening heading in the same block as the first entry, and lists or examples inside an entry
(they stay in the definition text, except "definition: - item; - item" in a table cell).

### Notes before a heading (pre_note)

Some policies print a bracketed note right before an article, and the parser returns the three as one block:
"(Disciplina valida se la durata è maggiore o uguale a due anni) Art. 1.2 – Durata e proroga\nIl contratto ...".
`pre_note_patterns` splits such a block when a section or article heading follows the note: the note becomes a
`text` block flagged `pre_note`, then heading and body are split as usual. A note with no heading after it is
left alone. Counter: `split_pre_note`.

### Structure labels

| Label | What | How it is found |
|---|---|---|
| `toc_entry` | a line of a table of contents | blocks after an "Indice"/"Sommario" title (or Docling's `document_index`) |
| `form_field` | a field label of a form | pages dense with short capital labels or blank lines (`____`) |
| `notice` | a warning or explanation box | "Avvertenza", "Attenzione", "Importante", the KID alert, "Come funziona ...?" |
| `example` | a worked example | "Esempio" + the text and list items below it |
| `formula` | a formula | "Danno liquidabile = ..." or Docling's `formula` label |
| `key_value` | a DIP box: label left, content right | short labels in a narrow left column, each content block assigned to its label |

Fields added to the blocks:

- `aliases` (definitions): other names of the term ("Carenza - Termini di Carenza", "(c.d. NAV)");
- `children` (definition, key_value): ids of the following blocks that belong to it (list items, notices,
  examples);
- `section_path`: titles of the headings above the block, `" > "` separated;
- `glossary` (definitions): title of the glossary the entry belongs to;
- `term_refs`: defined terms used in the block, with span and id of the definition;
- flag `legal_emphasis`: body text in bold (forfeiture, nullity, limits of cover).

Config group `structure` in `common.yaml`. Counters: `toc_entries`, `form_fields`, `form_pages`, `notices`,
`examples`, `key_values`, `definition_aliases`, `definition_children`, `legal_emphasis`.

## 6. Measuring quality

### Without gold (quality.py)

A scorecard computed from the output JSON and the PDF's text, with no model and no labels. It catches failures,
not whether a type is right. A metric past its limit is `warn`; limits are in the `quality` group of
`common.yaml`. There is no composite score on purpose: one number would hide which part got worse.

| Metric | Meaning | Limit |
|---|---|---|
| `schema_valid` | output validates against the schema | = 1 |
| `text_kept` | share of the PDF's words still in the output (removed headers/footers and soft hyphens accounted for; pages with fewer than 15 words never flagged) | ≥ 0.99 |
| `verbatim_rate` | blocks whose text is found as is in the PDF (ligatures and list markers ignored); text only OCR can read (scanned pages, images, icons and logos) is left out and counted in `ocr_only_share` | ≥ 0.995 |
| `clause_sequence_ok` | clause numbers that follow each other (`1.22 → 2.1` ok, `6.5.18 → 6.5.20` not); a jump the PDF makes too is a `document_gap`, not an error; an amount read as a clause number always counts | ≥ 0.99 |
| `headings_uncertain_share` | headings found only by font or bold | ≤ 0.25 |
| `definitions_suspect_share` | definitions with a term repeated in the same glossary, or no words (a glossary that leaked) | ≤ 0.05 |
| `margin_residue_share` | kept margin blocks that repeat once digits are ignored | ≤ 0.01 |
| `table_empty_cell_share` | empty cells in tables | ≤ 0.30 |

Information only: `ocr_only_share`, `sec_per_page`, `evidence_agreement` (share of the titles listed by the
bookmarks and the printed toc found as headings).

How often the checks are right is measured on a sample of alarms judged by hand (`data/alarms/`):
`code/tools/alarm_sheet.py build` writes the sheet, `score` gives the false-alarm share per check, `recheck` tells
which judged alarms a new run still raises (the true ones must all stay).

### Quality state

From the scorecard, each output gets a state (`quality.quality_state`, thresholds in the `quality_state` group of
`common.yaml`, calibrated on the known and unseen sets): `failed` (text lost, many blocks not verbatim, a leaking
glossary or mostly OCR text: not without a review), `uncertain` (enters the knowledge base with its doubtful pages
flagged) or `safe`. Doubtful pages: below the page check, with several blocks not found verbatim, read only by
OCR, holding suspect definitions, or read by an OCR flagged as broken. They are always listed; they make the
document `uncertain` when they are more than 5% of its pages.

`--compare` adds the agreement with another output of the same PDF: block overlap, type, heading, definition and
order agreement, plus the blocks that differ (the best ones to label by hand).

### With a gold file (evaluate.py)

Block precision / recall / F1 (blocks matched by similar text), type accuracy, heading P / R / F1 with marker and
number, definition P / R / F1 and exact `term`, reading order (Kendall tau), text similarity, merges across
pages, table cells, and P / R / F1 of the structure labels. Results on the silver standard:
`output/wp3/BENCHMARK.md` (WP2: `output/wp2/benchmarks/BENCHMARK.md`, with notes).

The synthetic test samples were built for these rules, so their perfect scores prove the code works, not that
the rules generalise: that is measured on real PDFs, keeping a carrier out of rule writing.

## 7. Adding a parser

Write one function in `parsers.py` that returns a `Document` of raw blocks (type, text, rows, page, bbox), add it
to `PARSERS`, then to `SYSTEMS` in `code/tools/benchmark.py` with its cost file.
