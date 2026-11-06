# navisio_parsing

Parsing and normalisation of insurance PDFs (Team LIU, Challenge@PoliTO × Nano i-Tech).

PDF → **parser** (PyMuPDF or Docling) → **parser-level fixes** → **normalisation**
(rules / SLM / hybrid) → one **parser-independent JSON** (`schema/parsed_document.schema.json`),
ready for the segmentation step.

Grouping blocks into clauses and rebuilding the section → article → clause hierarchy
is **not** done here: that is segmentation. Headings only get a `heading_hint`
(`section` / `article` / `clause` / `other` + number).

Block types: `heading`, `text`, `list_item`, `table`, `caption`, `footnote`, `figure`,
`page_header`, `page_footer`, `definition`.

## Install

```bash
pip install -r requirements.txt
```

Docling needs to download its models from Hugging Face the first time. If that is not
possible, export Docling JSON on another machine (`doc.save_as_json(...)`) and pass the JSON.

## Use

```bash
# one document
python -m navisio_parsing parse doc.pdf -o out/doc.json                         # PyMuPDF + rules
python -m navisio_parsing parse doc.json --parser docling --pdf doc.pdf -o out/doc.json   # Docling JSON
python -m navisio_parsing parse doc.pdf --carrier alfa --mode hybrid -o out/doc.json

# SLM modes: any OpenAI-compatible server (vLLM, llama.cpp server, Ollama /v1)
python -m navisio_parsing parse doc.pdf --mode slm --slm-url http://localhost:8000/v1 \
       --slm-model Qwen/Qwen2.5-3B-Instruct            # grammar-constrained (default)
python -m navisio_parsing parse doc.pdf --mode slm --plain ...                   # plain SLM

# gold set: write a template from the rules output, correct it by hand
python -m navisio_parsing gold doc.pdf --pages 3,4,12 -o gold/doc.json

# score one output
python -m navisio_parsing eval out/doc.json gold/doc.json

# benchmark: parsers x modes (x plain/constrained) on a folder, one CSV
python -m navisio_parsing bench pdfs/ --gold gold/ --docling-json docling_json/ \
       --parsers pymupdf docling --modes rules slm hybrid --both-slm --out bench_out
```

## Try it on a real PDF

Put the PDF anywhere (for example in the project folder) and run everything from the project root.

```bash
python3 -m venv .venv && source .venv/bin/activate        # once; later only the "source" part
pip install -r requirements.txt                           # `openai` is only the client for an SLM server;
                                                          # rules mode never calls it
python -m navisio_parsing parse doc.pdf --carrier zurich -o out/doc.json --debug
```

Without `--carrier` only `config/common.yaml` applies. `--debug` keeps `style`, `confidence`
and `source` in each block. `report.mode` and the absence of `report.slm` tell you whether the
SLM ran: `rules` never uses it, `hybrid` sends only blocks with confidence < 0.8, `slm` sends all.

### Inspect the JSON

```bash
# overview: parser, mode, carrier, block types, counters of the rules, page check
python - <<'EOF'
import json, collections
d = json.load(open("out/doc.json"))
print({k: d[k] for k in ("doc_id", "parser", "mode", "carrier")}, "pages:", len(d["pages"]))
print(collections.Counter(b["type"] for b in d["blocks"]))
print(collections.Counter(b.get("source") for b in d["blocks"]), "(needs --debug)")
r = d["report"]
print(r["rules_fired"]); print(r.get("slm", "SLM not used"))
print("text_kept:", r["page_check"]["text_kept"], "pages below threshold:", r["page_check"]["pages_below_threshold"])
EOF

# headings (marker + number), then the uncertain ones (style-only headings have confidence 0.6)
python -c "import json;[print(b['prov'][0]['page'],(b.get('heading_hint') or {}).get('marker'),b['text'][:70]) for b in json.load(open('out/doc.json'))['blocks'] if b['type']=='heading']"
python -c "import json;[print(b['prov'][0]['page'],b['confidence'],b['type'],b['text'][:70]) for b in json.load(open('out/doc.json'))['blocks'] if b['confidence']<0.8]"

# glossary entries and where they are (a count per page shows leaks outside the glossary)
python -c "import json;[print(b['prov'][0]['page'],repr(b['term']),'|',b['text'][:60]) for b in json.load(open('out/doc.json'))['blocks'] if b['type']=='definition']"
python -c "import json,collections;print(sorted(collections.Counter(b['prov'][0]['page'] for b in json.load(open('out/doc.json'))['blocks'] if b['type']=='definition').items()))"

# every block of one page
python -c "import json;[print(b['id'],b['type'],repr(b['text'][:80])) for b in json.load(open('out/doc.json'))['blocks'] if any(p['page']==5 for p in b['prov'])]"

# pages where text is lost (share of the PDF's text layer kept, per page)
python -c "import json;print({p:v for p,v in json.load(open('out/doc.json'))['report']['page_check']['per_page'].items() if v<1})"

# schema validation
python -c "import json,jsonschema;jsonschema.validate(json.load(open('out/doc.json')),json.load(open('schema/parsed_document.schema.json')));print('schema ok')"
```

Reading the results: a definition outside the glossary pages means the zone did not close
(see `end_markers` and the carrier file); many headings with confidence 0.6 are bold text, not
titles (use `hybrid`); `margin_candidate` blocks (confidence 0.5) are margin text that was kept
because it did not repeat, often a footer such as "3 di 52 modello ..." that needs a
`margin_patterns` entry in the carrier file.

## What runs where

| Step | rules | slm | hybrid |
|---|---|---|---|
| Reading order (two columns) | rules | rules | rules |
| Recover text the parser dropped (text boxes) | rules | rules | rules |
| Split "Art. 4 – Title" from its body | rules | – | rules |
| Remove headers, footers, page numbers, boilerplate | rules | SLM | rules, SLM for uncertain blocks |
| Whitespace and line-break hyphenation | rules | SLM (checked) | rules |
| Block type and heading hint | rules | SLM | rules, SLM for uncertain blocks |
| Paragraphs split across pages/columns | rules | SLM (`continues_previous`) | rules |
| Glossary entries → `definition` blocks (term + text), also two-column and across pages | rules | rules (pairing), SLM confirms | rules (pairing), SLM for uncertain pairs |
| Tables split across pages | rules | rules | rules |
| Amounts, %, dates, days (`values`, with spans) | rules | rules | rules |

Layout is fixed at parser level in every mode (tutor's advice: SLMs are poor at fixing
layout). The SLM never reorders blocks, and any text it rewrites is accepted only if it
keeps every character of the source except whitespace and hyphens
(`fidelity_min_ratio`); otherwise the source text is kept and the block is flagged
`slm_text_rejected`. Text is never "normalised" in place: amounts and dates are added
as `values` with their character span, so citations stay exact.

Long documents are sent to the SLM in windows (`--window-chars`), with context-only
neighbours, so they fit a small model's context.

## Definitions (glossary)

The "Definizioni" / "Glossario" section of a policy wording becomes one block per entry:

```json
{"type": "definition", "term": "Fabbricato",
 "text": "l'intera costruzione edile, compresi fissi, infissi e impianti.", "prov": [...]}
```

`term` and `text` are exact substrings of the PDF text (only whitespace and line-break
hyphenation are fixed); the separator (`:`, `–`, `-`) is dropped and nothing else.
`term` exists only on `definition` blocks. The step (`RuleNormalizer.definitions`) runs
before reading order, in every mode, and only inside a *glossary zone*: from a heading
matching `section_patterns` to the next section or article heading (`heading_patterns`).

- **Several entries in one block**: parsers often return a run of entries as one block. A line that
  starts a new entry after a line ending a sentence (`paragraph_merge.terminal_chars`) starts a new
  block; the bbox is cut by line count.
- **Pattern entries** (confidence 0.9): a block starting with `Term: definition` or
  `Term – definition` (`entry_patterns`, earliest separator wins), or whose leading bold
  run (`style.bold_prefix`, set by the PyMuPDF adapter) is a short term followed by plain text.
  `Term indica/significa ...` has no separator: the term stops before the verb, and the verb
  stays in `text` (nothing is dropped). This also applies when the verb is part of the bold run.
- **Two-column glossaries** (confidence 0.7, so hybrid sends them to the SLM): a short
  left-column block (no final period) and the right-column block it overlaps vertically by
  `pair_min_vertical_overlap` become one block. The two must be each other's only neighbour;
  anything ambiguous is left unpaired rather than paired with the wrong row.
  `prov` has one entry per page and its bbox spans both parts.
- **Page breaks**: the last block of a page (a term with nothing beside it) is paired with the
  first block of the next page (a definition with no term beside it).
- **Continuations**: a text block starting in lowercase right after a definition that does not
  end in `.;:!?` is appended to it (`paragraph_merge`).

In the SLM modes `term` is part of the output schema. The SLM can confirm or veto a rule-made
definition (a veto restores the original text, flag `slm_definition_rejected`) and can point at a
term the rules missed, accepted only if it leads the block text verbatim (`term_rejected` otherwise).

Config group `definitions` in `config/common.yaml` (lists are appended by carrier files):

| Key | Meaning |
|---|---|
| `enabled` | switch the step off |
| `section_patterns` | regexes for the heading that opens a glossary |
| `section_max_chars` | the opening heading is a block at most this long |
| `end_markers` | `heading_patterns` markers that close the glossary (`section`, `article`); a carrier can add `clause`, see `config/carriers/zurich.yaml` |
| `entry_patterns` | regexes for `Term: definition` / `Term – definition` / `Term indica ...`; named group `term` |
| `term_max_chars` | longest accepted term (60) |
| `pair_min_vertical_overlap` | two-column pairing: overlap as a share of the shorter block's height (0.5) |

Report counters (`rules_fired`): `definitions_found`, `definitions_paired_columns`,
`definitions_continued`, `definition_blocks_split`.

In `rules` and `hybrid` the step runs after the margin cleanup, so text left in the top/bottom bands is
treated as content (a glossary page often starts there). In `slm` mode headers and footers are still in
the list, so the bands are skipped. The page checker counts the words of `term` as kept.

Not covered: a glossary that the parser returns as a `table` block (PyMuPDF does so for four or
more aligned rows), a term on its own line above its definition in a single column, and an
opening heading in the same block as the first entry.

## Carriers: common rules + configuration

`config/common.yaml` holds the generic rules. `config/carriers/<name>.yaml` only adds
what is different (lists are appended, values replaced). The report gives
`carrier_config_lines` and `rules_fired`: use them, with the time spent, to estimate the
effort per carrier against the savings over an LLM approach.

## Adding a parser

Write one function in `parsers.py` that returns a `Document` of raw blocks
(type, text, rows, page, bbox) and add it to `PARSERS`. Candidates: MinerU,
PP-StructureV3 / PaddleOCR-VL, Granite-Docling, Mistral OCR (current Navisio baseline).

## Metrics (evaluate.py)

Text similarity (1 − normalised edit distance), block precision / recall / F1,
type accuracy, heading P / R / F1 + marker and number accuracy, reading order
(adjacent pairs, Kendall tau), merge accuracy across pages, table shape and cell accuracy,
definition P / R / F1 (blocks of type `definition`) and `term_accuracy` (exact match of `term`
after whitespace/case normalisation, on matched definitions). The definition metrics are `null`
when neither the gold nor the output has a definition.
`page_check` in every report gives the share of the PDF's words kept per page
(no gold needed), like Team Orbis's "text kept", and flags pages under 95%.
For costs: `seconds_per_page`, SLM calls, retries, tokens and an estimated cost.

## Tests

```bash
python tests/make_sample.py          # synthetic 3-page CGA with typical layout problems
python tests/make_glossary_sample.py  # 3-page glossary: entries, two columns across a page break, continuation
python tests/make_docling_json.py    # Docling-like export with order errors and a dropped text box
python tests/test_pipeline.py        # rules, Docling JSON, SLM plain/constrained (fake server), hybrid,
                                     # glossary definitions in each mode
```

The sample was built for these rules, so its perfect scores prove the code works,
not that the rules generalise. Measure generality on real documents, keeping one
carrier (or one document per carrier) out of rule writing.
