# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## What this is

The whole pipeline from Italian insurance policy PDFs to knowledge-base rows (branch `pipeline`: code, the demo
database, test samples and silver/gold; the experiment outputs and benchmark reports are only in branch `rules`):

| Step | Where | |
|---|---|---|
| 01 parsing | `code/navisio_parsing/` | PDF → one structured JSON |
| 02 segmentation + 03 embedding | `segmentation_embedding/` | plain scripts, no package |
| 04 knowledge base | `knowledge_base/` | two SQLite files in `knowledge_base/db/` (demo: 28 PDFs of run 10) |

`pdf_to_kb.py` links the steps with one command, calling each step's own entry point unchanged
(`process()`, `run_document`/`write_document`, `KnowledgeBase.add_document`); keep it a thin link, logic belongs
in the steps:

```bash
.venv/bin/python pdf_to_kb.py <PDF or folder> [--no-model] [-o out/] [--db knowledge_base/db]
```

It writes `out/<pdf name>/` (`parsed.json`, `document.json`, `segmentation/`, `embedding/`) and adds the document
to the knowledge base (default: the demo DB; pass `--db` for a separate one). Parsing also stores its memory
profile in `output/memory/`. `output/` and `out/` are gitignored, as are the input PDFs (`data/inputs/`, local).
Outside the repo (`../../`): `PIPELINE_STATUS.md` and the original upstream clones `segmentation/` and
`embedding/`, never to be modified. Current focus (Dec 2026): segmentation/embedding and end-to-end retrieval;
parsing is changed only for errors that matter downstream.

**Parsing** (step 01): Docling (layout: blocks, types, order) + PyMuPDF (the PDF's text layer: exact text,
recovered text, page check) → rules (`code/config/common.yaml` + optional carrier file) → structure labels and
links → JSON (`code/schema/parsed_document.schema.json`). Grouping blocks into clauses is **not** done there
(headings only get a `heading_hint`); that is step 02. SLMs and Granite-Docling live at tag `wp2`.

Each part's `README.md` (`README.md` for parsing, `segmentation_embedding/README.md`, `knowledge_base/README.md`)
is the full reference (every command, rule, metric and the reason for each choice): read the relevant section
before changing behaviour, and keep it in sync when behaviour changes.

## Parsing: commands

All commands run from the repo root with the venv interpreter directly (no activation):

```bash
export PYTHONPATH=code                                   # needed for "python -m navisio_parsing"

# tests: plain-Python runner over synthetic PDFs in data/samples (pytest is NOT installed)
.venv/bin/python code/tests/test_pipeline.py
# a single test
.venv/bin/python -c "import sys; sys.path.insert(0,'code/tests'); import test_pipeline as t; t.test_glossary_entry_patterns()"

# parse one PDF / a saved Docling conversion (seconds instead of minutes; the PDF is still needed)
.venv/bin/python -m navisio_parsing parse data/inputs/doc.pdf --carrier zurich -o output/doc.json
.venv/bin/python -m navisio_parsing parse output/wp3/docling/json/doc.json --pdf data/inputs/doc.pdf --carrier zurich -o output/doc.json

# full pipeline for one PDF (memory, model-chosen rules); needs `OLLAMA_CONTEXT_LENGTH=24576 ollama serve`, else --no-model
.venv/bin/python -m navisio_parsing process doc.pdf -o doc.json

# measure a rules change on saved conversions, then compare with the baseline
.venv/bin/python code/tools/benchmark.py --set known  --docling-json output/wp3/docling/json --out output/runs/<NN>_<step>/known
.venv/bin/python code/tools/benchmark.py --set unseen --docling-json output/unseen/baseline/docling/json --out output/runs/<NN>_<step>/unseen
.venv/bin/python code/tools/compare.py output/runs/00_baseline/unseen output/runs/<NN>_<step>/unseen
.venv/bin/python code/tools/compare.py --progress        # rebuilds output/runs/PROGRESS.md

# validate a carrier file
.venv/bin/python -m navisio_parsing check-carrier zurich --pdf data/inputs/doc.pdf

# whole pipeline with the model on a set (one shared memory), then money and time per page
set -a; . ~/.config/navisio/openai.env; set +a           # NAVISIO_LLM_API_KEY, outside the repo: never read or print it
.venv/bin/python code/tools/process_set.py --set unseen --out output/runs/<NN>_<step>/unseen --memory output/runs/<NN>_<step>/memory \
    --provider openai --url https://api.openai.com/v1 --model gpt-6.2-sol      # or the default: gpt-oss:20b via Ollama
.venv/bin/python code/tools/run_cost.py output/runs/<NN>_<step>/unseen output/runs/<NN>_<step>/unseen2 \
    --conversion-cost output/unseen/baseline/cost/docling.jsonl output/runs/05_text_bbox/unseen2/cost/docling.jsonl
```

Other subcommands of `cli.py`: `quality`, `eval`. PDFs are in `data/inputs/` (gitignored;
`NAVISIO_PDF_DIR` overrides): `known` = 5 PDFs with silver standard + carrier files; `unseen` (15) and `unseen2` (8)
= `data/inputs/unseen*/`, no carrier, silver of a few pages each in `data/silver_new/`. Saved Docling conversions of
all three sets (with OCR parts): `output/runs/10_process/<set>/docling/json`.

`benchmark.py` measures the general rules (+ evidence) only, never the model; the model is measured with
`process_set.py` runs. Reference runs: `16_evidence` (rules), `17_process_evidence` (gpt-oss), `18_process_openai`
(gpt-6.2-sol: unseen definitions F1 0.98, headings 0.64, about 0.0009 $ and 2 s per page). Prices of the models are
in `code/config/prices.yaml` (gpt-6.2-sol: 2 $ / 10 $ per million tokens input/output, confirmed by the user).

## Parsing: architecture

- `pipeline.run()` is the core single-pass function: parser (`parsers.PARSERS`) → `text_from_layer` (Docling
  boxes get the PDF layer's exact words, mode `docling.text_from_layer`: bbox/failing/all/off) →
  `RuleNormalizer.normalise()` then `.structure()` (`rules.py`, the bulk of the logic) → ids, `children` and
  `term_refs` resolved → `report` (`rules_fired` counters, `rules_trace`, `page_check`). `cfg_overrides` merges a
  carrier-file fragment on top of the config: this is how per-document rule versions are tried.
- `process.py` wraps `run()` in the 8-step pipeline: signature/cache → conversion (OCR only on pages that need it)
  → general rules → candidate versions (memory profiles first, else the model) → choice → quality state → output →
  memory (`profiles.py`, `output/memory/`).
- `dynamic.py`: a model (gpt-oss via Ollama, or an OpenAI-compatible cloud endpoint with key in
  `NAVISIO_LLM_API_KEY`) proposes carrier-file fragments; each is validated (`carrier_check.check_overrides`), run,
  and scored without gold per aspect (margins, headings, definitions, text). A version is accepted only if no
  aspect worsens and one improves. Cloud mode sends no page text unless `--share-pages`. Every call records its
  tokens and seconds (`report.process.rules.model_usage`, priced by `code/tools/run_cost.py`). Known weakness: this
  gold-free check sometimes accepts a version the silver judges worse (CA, UniSalute headings in runs 17-18), which is
  why headings stay around 0.64 with either model.
- `evidence.py` (run in `structure()`, after `_toc`/`_forms`/`_key_values`): deterministic self-configuration from the
  document's own evidence — PDF bookmarks, printed toc (page offset learnt), typography signatures learnt from sure
  headings (Docling blocks get `layer_font/size/bold` from the PDF spans; kept apart from `size`/`bold` so the
  style rule in `rules.headings()` is unchanged — giving it sizes adds false headings), article references
  (diagnosis). Writes `heading_hint.level/source` and `report.evidence`.
- Memory (`profiles.py`): a document's own stored version is always tried first, so a profile is only replaced by
  a better version (`history` keeps the old ones); profiles carry `insurer`. `code/tools/promote.py` turns
  settings recurring across products/insurers into proposals in `output/proposals/` — never into `code/config/`.
- `quality.py`: gold-free scorecard (limits in the `quality` group of `common.yaml`) and `quality_state`
  (safe/uncertain/failed). Deliberately no composite score. `evaluate.py`: scoring against gold files.
- Config: `config.merge` — lists are **appended**, scalars replaced, a key ending in `!` replaces a list. Carrier
  files (`code/config/carriers/<name>.yaml`, start from `_template.yaml`) only hold what differs from common.

## Parsing: conventions and constraints

- Text is never rewritten: block text must stay an exact substring of the PDF text (values like amounts/dates are
  added as `values` with spans; definition `term`/`text` are exact substrings). `verbatim_rate` checks this.
- The goal is general rules, not per-insurer ones: prefer fixing `common.yaml`/`rules.py` over adding to carrier
  files. A change is kept when the target metric improves on `unseen` and `known` silver accuracy does not drop by
  more than 0.02 (`compare.py` flags regressions).
- `benchmark.py --extra-rules <yaml>` applies a fragment to every PDF: the way to measure a proposal or an
  ablation (e.g. `evidence: {enabled: false}`) without editing `common.yaml`.
- Each experiment goes in a new `output/runs/<NN>_<step>/{known,unseen}` folder; never overwrite `00_baseline`,
  `output/wp3` or `output/wp2`. Without `--out`, `benchmark.py` writes to `output/wp3`. In this branch `output/` is
  not in git: the reports of runs 00-18 and the `compare.py` baselines are committed only in branch `rules`.
- Synthetic test samples were built for these rules: perfect test scores prove the code works, not that rules
  generalise. Sample builders: `code/tests/make_*.py`.
- Adding a parser: one function in `parsers.py` returning a `Document`, register in `PARSERS` and in `SYSTEMS` in
  `code/tools/benchmark.py`.
- Commit messages follow `type(scope): description` (feat, fix, refactoring). `STATO_LAVORI.md` (Italian status
  notes) is gitignored.

## segmentation_embedding: commands

No venv of its own; the repo's `.venv` has every dependency (pyyaml, scikit-learn, numpy, sentence-transformers).
Run from `segmentation_embedding/`:

```bash
PY=../.venv/bin/python

$PY -m unittest discover -s tests -v                                   # all tests (unittest, not pytest)
$PY -m unittest tests.test_segmentation.Tests.test_docling_profiles   # a single test

$PY pipeline.py <parser JSON or folder> -o out/<name>                  # both steps, BGE-M3 (GPU if available)
$PY pipeline.py parsed.json -o out/ --model tfidf --labels wp2         # cheap reference
$PY segment_auto.py <parser JSON or folder> -o out/                    # step 02 alone, profile chosen/inferred
$PY segment_parsed.py examples/docling_zurich.json --profile profiles/zurich_impresa.yaml \
    -o out/segments.json --retrieval-output out/chunks.json            # step 02 with an explicit profile
$PY embed_auto.py <segment_auto output> -o out/                        # step 03 alone
```

Parser outputs to feed it: `../output/runs/10_process/<set>/outputs` (local, not in git) (sets: known, unseen, unseen2).

## segmentation_embedding: architecture

- **Engine** `segment_rules.py` (rules, hierarchy stack part > group > article > clause, flags) ←
  `segment_parsed.py` (reads the parser JSON blocks, validates profiles, builds retrieval chunks ≤1,800 chars,
  whole paragraphs, tables never split) ← `segment_auto.py` (checks `schema_version`, picks a product profile via
  its `match` key or **infers** one from parser markers and number depth, audits that every block is in exactly
  one segment, sets state `safe`/`uncertain`/`failed`).
- **Profiles** (`profiles/*.yaml`) are per product edition, not per insurer. New product = copy
  `profiles/_template.yaml`; code does not change. Unknown profile keys are an error. `profiles/wp2/` are the
  WP2 profiles for the PyMuPDF fixtures `examples/parsed_*.json`. New engine keys must default to off so the WP2
  results stay identical: `test_same_segments_and_chunks_as_presented_at_wp2` compares against
  `examples/expected/` exactly, and other tests pin segment/article/clause counts.
- **Labeling** `labeler.py`: nearest centroid by cosine, nothing trained. Prototype = normalise(mean of the
  example clauses + description vector). Examples: `labels/*_labelled_v3.csv` (180 clauses); labels:
  `labels/taxonomy_it.json` (18 Italian labels, each refining one of 11 WP2 labels). The descriptions were fixed
  before results and must not be tuned on results. BGE-M3 vectors of examples/descriptions are cached in
  `cache/` (keyed by content hash).
- `embed_auto.py`: one vector per retrieval chunk from the chunk text only (no headings or document names); a
  segment's label is the prototype nearest to the mean of its chunk vectors. Output `vectors.npy` +
  `records.jsonl` (one KB row per chunk).
- `pipeline.py`: runs both; document state is the worse of the two; a `failed` segmentation is not embedded.
- Accuracy evaluation was deliberately removed (user's decision, 3 Dec): don't re-add evaluation scripts or
  accuracy tests unless asked.

## knowledge_base

```bash
cd knowledge_base; PY=../.venv/bin/python
$PY kb.py build <pipeline out dir> [--reset]      # add pipeline.py / pdf_to_kb.py output folders
$PY kb.py stats
$PY kb.py search "franchigia per il furto" --insurer zurich --label Limiti_Franchigie --type article -k 5
$PY -m unittest discover -s tests -v              # the Pipeline tests fail (not skip) if ../segmentation_embedding is missing
```

`db/kb.sqlite` holds the structure (insurers → documents → segments → positions: page and bbox of each parser
block), `db/vectors.sqlite` the chunk vectors and labels, joined by segment id. Adding a document again (same
`doc_id`, the PDF's sha256) replaces its rows; all vectors must come from one model and label set (`meta`).
Search embeds the query with `segmentation_embedding/labeler.py` (path `kb.PIPELINE`) and does brute-force
cosine over all chunk vectors, best chunk per segment.
