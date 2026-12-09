# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## What this is

Parsing of insurance PDFs (Italian policies) into one structured JSON (`code/schema/parsed_document.schema.json`)
for a downstream segmentation step. Pipeline: Docling (layout: blocks, types, order) + PyMuPDF (the PDF's text
layer: exact text, recovered text, page check) → rules (`code/config/common.yaml` + optional carrier file) →
structure labels and links → JSON. Grouping blocks into clauses is **not** done here (headings only get a
`heading_hint`). The `rules` branch holds only Docling + rules; SLMs and Granite-Docling live at tag `wp2`.

`README.md` is the full reference (every command, every rule, every metric): read the relevant section before
changing behaviour, and keep it in sync when behaviour changes.

## Commands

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

Other subcommands of `cli.py`: `quality`, `eval`, `gold`, `bench`. PDFs are in `data/inputs/` (gitignored;
`NAVISIO_PDF_DIR` overrides): `known` = 5 PDFs with silver standard + carrier files; `unseen` (15) and `unseen2` (8)
= `data/inputs/unseen*/`, no carrier, silver of a few pages each in `data/silver_new/`. Saved Docling conversions of
all three sets (with OCR parts): `output/runs/10_process/<set>/docling/json`.

`benchmark.py` measures the general rules (+ evidence) only, never the model; the model is measured with
`process_set.py` runs. Reference runs: `16_evidence` (rules), `17_process_evidence` (gpt-oss), `18_process_openai`
(gpt-6.2-sol: unseen definitions F1 0.98, headings 0.64, about 0.0009 $ and 2 s per page). Prices of the models are
in `code/config/prices.yaml` (gpt-6.2-sol: 2 $ / 10 $ per million tokens input/output, confirmed by the user).

## Architecture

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
- Config: `config._merge` — lists are **appended**, scalars replaced, a key ending in `!` replaces a list. Carrier
  files (`code/config/carriers/<name>.yaml`, start from `_template.yaml`) only hold what differs from common.

## Conventions and constraints

- Text is never rewritten: block text must stay an exact substring of the PDF text (values like amounts/dates are
  added as `values` with spans; definition `term`/`text` are exact substrings). `verbatim_rate` checks this.
- The goal is general rules, not per-insurer ones: prefer fixing `common.yaml`/`rules.py` over adding to carrier
  files. A change is kept when the target metric improves on `unseen` and `known` silver accuracy does not drop by
  more than 0.02 (`compare.py` flags regressions).
- `benchmark.py --extra-rules <yaml>` applies a fragment to every PDF: the way to measure a proposal or an
  ablation (e.g. `evidence: {enabled: false}`) without editing `common.yaml`.
- Each experiment goes in a new `output/runs/<NN>_<step>/{known,unseen}` folder; never overwrite `00_baseline`,
  `output/wp3` or `output/wp2`. Without `--out`, `benchmark.py` writes to `output/wp3`.
- Synthetic test samples were built for these rules: perfect test scores prove the code works, not that rules
  generalise. Sample builders: `code/tests/make_*.py`.
- Adding a parser: one function in `parsers.py` returning a `Document`, register in `PARSERS` and in `SYSTEMS` in
  `code/tools/benchmark.py`.
- Commit messages follow `type(scope): description` (feat, fix, refactoring). `STATO_LAVORI.md` (Italian status
  notes) is gitignored.
- Next stage (decided Dec 2026): parsing is good enough; work moves to segmentation and embeddings
  (`../code/segmentation_embedding`, `../knowledge_base`, status in `../PIPELINE_STATUS.md`), then an end-to-end
  retrieval measurement. Return to parsing only for errors that measurement shows matter.
