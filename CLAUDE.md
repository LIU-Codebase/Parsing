# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## What this is

The whole pipeline from Italian insurance policy PDFs to knowledge-base rows (branch `pipeline`: code, the demo
database, test samples and silver/gold; the experiment outputs and benchmark reports are only in branch `rules`).
`README.md` gives the overview; each folder's `README.md` is the full reference for its step (every rule, metric
and the reason for each choice): read the relevant section before changing behaviour, keep it in sync after.

| Folder | Step | |
|---|---|---|
| `input/` | | the PDFs (local, gitignored; sets: 5 known at the top, `unseen/`, `unseen2/`) |
| `parsing/` | 01 | package `navisio_parsing`, `config/`, `schema/`, `tests/`, `tools/`, `data/` (silver, gold, samples), `output/` (local, gitignored) |
| `segmentation/` | 02 | plain scripts, no package |
| `embeddings/` | 03 | plain scripts, no package |
| `knowledge_base/` | 04 | `kb.py`; `db/` = demo DB (28 PDFs of run 10); `out/` = per-document outputs of `main.py` (gitignored) |
| `main.py` | 01→04 | the one command |

`main.py` chains the steps by calling each one's own entry point (`navisio_parsing.process.process`,
`segment_auto`, `embed_document`, `KnowledgeBase.add_document`); it also holds `run_document`/`write_document`
(steps 02+03 on a parser JSON, state = worst of the two, a `failed` segmentation is not embedded). It passes
`segment_auto.structure_check` to `process(downstream=...)`: a rule version that worsens the segmentation's
gold-free signals is rejected (`dynamic.choose_version`). Parsing model: OpenAI `gpt-6.2-sol` by default since 9 Dec
(user's decision; key loaded by `main.load_key` from `~/.config/navisio/openai.env`, never read or print it),
`--provider ollama` for gpt-oss. It runs in stages over all
documents (parse all → `unload_ollama` with the local model → segment/embed all → add all to the KB) because gpt-oss:20b (~13 GB) and
BGE-M3 do not fit together on the 16 GB GPU: keep the Labeler created after the parsing stage. Keep it a thin
link: logic belongs in the steps. Each folder is put on `sys.path` by whoever imports it (`main.py`, the tests,
`kb.EMBEDDINGS`), so module names must stay unique across folders.

```bash
.venv/bin/python main.py <PDF, parser JSON, or folder> [--no-model] [--provider openai|ollama] [--no-structure-check] [--no-label-model] [--no-kb] [-o knowledge_base/out] [--db knowledge_base/db]
```

Without `--db` documents go into the demo DB (same PDF = same `doc_id` = rows replaced). Parsing also stores its
memory profile in `parsing/output/memory/`; its cache key hashes the `navisio_parsing` source, so any edit there
re-runs parsing (the saved Docling conversion is still reused). Outside the repo (`../../`): `PIPELINE_STATUS.md`
and the original upstream clones `segmentation/` and `embedding/`, never to be modified. Current focus (Dec
2026): segmentation/embeddings and end-to-end retrieval; parsing is changed only for errors that matter
downstream.

**Parsing** (step 01): Docling (layout: blocks, types, order) + PyMuPDF (the PDF's text layer: exact text,
recovered text, page check) → rules (`parsing/config/common.yaml` + optional carrier file) → structure labels and
links → JSON (`parsing/schema/parsed_document.schema.json`). Grouping blocks into clauses is **not** done there
(headings only get a `heading_hint`); that is step 02. SLMs and Granite-Docling live at tag `wp2`. Folders come
from `parsing/navisio_parsing/paths.py` (`DATA`, `OUTPUT`, `INPUT`, `PDF_DIR`).

## Status and next steps (10 Dec 2026)

Roadmap agreed with the user: (1) segmentation silver → (2) embeddings silver → (3) test on a few PDFs →
(4) final run on all PDFs plus new ones. Silver sets: 8 PDFs, dev = Groupama, Sara, Verti, Allianz, AXA; test =
UniSalute, Poste, Reale (`segmentation/silver/pages.yaml`). The test split is measured once, after the fixes;
never tune on it. Rules must be general: no per-PDF fitting (the company cannot check PDFs one by one).

Done so far:
- Segmentation silver: gold frozen (dev + test), `segmentation/silver_bench.py`.
- Parsing: `only_if_no` heading patterns (caps-numbered articles only when no "Art." headings); the rule version
  chosen by the model is rejected if the segmentation's gold-free signals worsen (`structure_check`); OpenAI
  `gpt-6.2-sol` the default parsing model (the model stays, for unknown PDFs); memory in production documented.
- Embeddings silver: 262 labelled articles/clauses (primary + optional secondary) and 80 retrieval questions,
  user-reviewed and frozen (`embeddings/silver/`, `embed_silver_bench.py`).
- Point 1 (options, default off until the user decides): heading path in the vectors
  (`embed_auto.py --title off|retrieval|all`) and segment types ranked last by the search
  (`kb.search(demote=...)`, `embed_silver_bench.py --demote`): dev recall@5 0.60 → 0.64, labels 0.515 → 0.560.
- From-scratch run of the 8 PDFs (memory entries and old runs deleted): `knowledge_base/out/silver_runs/fresh_run`
  (+ `fresh_run_db`), identical dev numbers: segmentation article F1 0.903, clause F1 0.39.
- Labels: stage 03b with local gpt-oss (below); Altro rewritten as the residual label.
- 10 Dec, segmentation of Allianz and Verti (user's choice of next step): general layout/OCR repairs in
  `segment_auto.repair_parser_blocks` (`segmentation/README.md`): dev article F1 0.903 → 0.948, boundary 0.836 →
  0.903; retrieval recall@5 in the document 0.60 → 0.68 (0.74 with demote), over all 0.40 → 0.44
  (`knowledge_base/out/silver_runs/seg_fix`, prototype labels; gpt-oss labels not yet re-measured).

Dev results now (`knowledge_base/out/silver_runs/fresh_run_llm`): labels strict 0.649-0.679 / loose 0.776
(threshold 0.80; prototypes 0.515), gpt-oss run-to-run noise about 0.03; retrieval recall@5 in the document
0.60 (threshold 0.70), over all 0.40. Diagnosis: coarser labels (0.552) or in-domain centroids (0.500) /
logistic regression (0.425) do not help; of the 18 questions still missed, 9 are segmentation (empty answer
segments in Allianz, clauses not segmented in Verti) and 9 ranking.

Open next steps (user to choose):
1. Labels: accept about 0.65 strict / 0.78 loose for a single label on such ambiguous texts and revisit the
   threshold, or try OpenAI on the clause text (this would send text to the cloud: needs the user's consent;
   parsing sends no page text unless `--share-pages`).
2. Segmentation: Allianz and Verti done (10 Dec); open in Verti: FAQ/example boxes, named "» …" conditions.
3. Test split measured once (10 Dec): segmentation article F1 1.000, boundary 0.930; recall@5 in the document 0.833
   (0.867 with demote). Demote and how definitions reach the answer: decided with the answering model (user, 10 Dec).

## Parsing: commands

All commands run from the repo root with the venv interpreter directly (no activation):

```bash
export PYTHONPATH=parsing                                   # needed for "python -m navisio_parsing"

# tests: plain-Python runner over synthetic PDFs in parsing/data/samples (pytest is NOT installed)
.venv/bin/python parsing/tests/test_pipeline.py
# a single test
.venv/bin/python -c "import sys; sys.path.insert(0,'parsing/tests'); import test_pipeline as t; t.test_glossary_entry_patterns()"

# parse one PDF / a saved Docling conversion (seconds instead of minutes; the PDF is still needed)
.venv/bin/python -m navisio_parsing parse input/doc.pdf --carrier zurich -o parsing/output/doc.json
.venv/bin/python -m navisio_parsing parse parsing/output/wp3/docling/json/doc.json --pdf input/doc.pdf --carrier zurich -o parsing/output/doc.json

# full pipeline for one PDF (memory, model-chosen rules); needs `OLLAMA_CONTEXT_LENGTH=24576 ollama serve`, else --no-model
.venv/bin/python -m navisio_parsing process doc.pdf -o doc.json

# measure a rules change on saved conversions, then compare with the baseline
.venv/bin/python parsing/tools/benchmark.py --set known  --docling-json parsing/output/wp3/docling/json --out parsing/output/runs/<NN>_<step>/known
.venv/bin/python parsing/tools/benchmark.py --set unseen --docling-json parsing/output/unseen/baseline/docling/json --out parsing/output/runs/<NN>_<step>/unseen
.venv/bin/python parsing/tools/compare.py parsing/output/runs/00_baseline/unseen parsing/output/runs/<NN>_<step>/unseen
.venv/bin/python parsing/tools/compare.py --progress        # rebuilds parsing/output/runs/PROGRESS.md

# validate a carrier file
.venv/bin/python -m navisio_parsing check-carrier zurich --pdf input/doc.pdf

# whole pipeline with the model on a set (one shared memory), then money and time per page
set -a; . ~/.config/navisio/openai.env; set +a           # NAVISIO_LLM_API_KEY, outside the repo: never read or print it
.venv/bin/python parsing/tools/process_set.py --set unseen --out parsing/output/runs/<NN>_<step>/unseen --memory parsing/output/runs/<NN>_<step>/memory \
    --provider openai --url https://api.openai.com/v1 --model gpt-6.2-sol      # or the default: gpt-oss:20b via Ollama
.venv/bin/python parsing/tools/run_cost.py parsing/output/runs/<NN>_<step>/unseen parsing/output/runs/<NN>_<step>/unseen2 \
    --conversion-cost parsing/output/unseen/baseline/cost/docling.jsonl parsing/output/runs/05_text_bbox/unseen2/cost/docling.jsonl
```

Other subcommands of `cli.py`: `quality`, `eval`. PDFs are in `input/` (gitignored;
`NAVISIO_PDF_DIR` overrides): `known` = 5 PDFs with silver standard + carrier files; `unseen` (15) and `unseen2` (8)
= `input/unseen*/`, no carrier, silver of a few pages each in `parsing/data/silver_new/`. Saved Docling conversions of
all three sets (with OCR parts): `parsing/output/runs/10_process/<set>/docling/json`.

`benchmark.py` measures the general rules (+ evidence) only, never the model; the model is measured with
`process_set.py` runs. Reference runs: `16_evidence` (rules), `17_process_evidence` (gpt-oss), `18_process_openai`
(gpt-6.2-sol: unseen definitions F1 0.98, headings 0.64, about 0.0009 $ and 2 s per page). Prices of the models are
in `parsing/config/prices.yaml` (gpt-6.2-sol: 2 $ / 10 $ per million tokens input/output, confirmed by the user).

## Parsing: architecture

- `pipeline.run()` is the core single-pass function: parser (`parsers.PARSERS`) → `text_from_layer` (Docling
  boxes get the PDF layer's exact words, mode `docling.text_from_layer`: bbox/failing/all/off) →
  `RuleNormalizer.normalise()` then `.structure()` (`rules.py`, the bulk of the logic) → ids, `children` and
  `term_refs` resolved → `report` (`rules_fired` counters, `rules_trace`, `page_check`). `cfg_overrides` merges a
  carrier-file fragment on top of the config: this is how per-document rule versions are tried.
- `process.py` wraps `run()` in the 8-step pipeline: signature/cache → conversion (OCR only on pages that need it)
  → general rules → candidate versions (memory profiles first, else the model) → choice → quality state → output →
  memory (`profiles.py`, `parsing/output/memory/`).
- `dynamic.py`: a model (gpt-oss via Ollama, or an OpenAI-compatible cloud endpoint with key in
  `NAVISIO_LLM_API_KEY`) proposes carrier-file fragments; each is validated (`carrier_check.check_overrides`), run,
  and scored without gold per aspect (margins, headings, definitions, text). A version is accepted only if no
  aspect worsens and one improves. Cloud mode sends no page text unless `--share-pages`. Every call records its
  tokens and seconds (`report.process.rules.model_usage`, priced by `parsing/tools/run_cost.py`). Known weakness: this
  gold-free check sometimes accepts a version the silver judges worse (CA, UniSalute headings in runs 17-18), which is
  why headings stay around 0.64 with either model.
- `evidence.py` (run in `structure()`, after `_toc`/`_forms`/`_key_values`): deterministic self-configuration from the
  document's own evidence — PDF bookmarks, printed toc (page offset learnt), typography signatures learnt from sure
  headings (Docling blocks get `layer_font/size/bold` from the PDF spans; kept apart from `size`/`bold` so the
  style rule in `rules.headings()` is unchanged — giving it sizes adds false headings), article references
  (diagnosis). Writes `heading_hint.level/source` and `report.evidence`.
- Memory in production: each PDF enters once, so the cache and the document's own stored version never apply;
  what helps is the profiles of similar layouts (new editions, same insurer) and the hint to the model. Measure the
  pipeline from an empty memory, several runs (`parsing/README.md` → Rules chosen per document).
- Memory (`profiles.py`): a document's own stored version is always tried first, so a profile is only replaced by
  a better version (`history` keeps the old ones); profiles carry `insurer`. `parsing/tools/promote.py` turns
  settings recurring across products/insurers into proposals in `parsing/output/proposals/` — never into `parsing/config/`.
- `quality.py`: gold-free scorecard (limits in the `quality` group of `common.yaml`) and `quality_state`
  (safe/uncertain/failed). Deliberately no composite score. `evaluate.py`: scoring against gold files.
- Config: `config.merge` — lists are **appended**, scalars replaced, a key ending in `!` replaces a list. Carrier
  files (`parsing/config/carriers/<name>.yaml`, start from `_template.yaml`) only hold what differs from common.

## Parsing: conventions and constraints

- Text is never rewritten: block text must stay an exact substring of the PDF text (values like amounts/dates are
  added as `values` with spans; definition `term`/`text` are exact substrings). `verbatim_rate` checks this.
- The goal is general rules, not per-insurer ones: prefer fixing `common.yaml`/`rules.py` over adding to carrier
  files. A change is kept when the target metric improves on `unseen` and `known` silver accuracy does not drop by
  more than 0.02 (`compare.py` flags regressions).
- `benchmark.py --extra-rules <yaml>` applies a fragment to every PDF: the way to measure a proposal or an
  ablation (e.g. `evidence: {enabled: false}`) without editing `common.yaml`.
- Each experiment goes in a new `parsing/output/runs/<NN>_<step>/{known,unseen}` folder; never overwrite `00_baseline`,
  `parsing/output/wp3` or `parsing/output/wp2`. Without `--out`, `benchmark.py` writes to `parsing/output/wp3`. In this branch `parsing/output/` is
  not in git: the reports of runs 00-18 and the `compare.py` baselines are committed only in branch `rules`.
- Synthetic test samples were built for these rules: perfect test scores prove the code works, not that rules
  generalise. Sample builders: `parsing/tests/make_*.py`.
- Adding a parser: one function in `parsers.py` returning a `Document`, register in `PARSERS` and in `SYSTEMS` in
  `parsing/tools/benchmark.py`.
- Commit messages follow `type(scope): description` (feat, fix, refactoring). `STATO_LAVORI.md` (Italian status
  notes) is gitignored.

## segmentation and embeddings: commands

No venv of their own: the repo's `.venv` has every dependency. Tests use unittest (pytest is not installed).

```bash
cd segmentation; PY=../.venv/bin/python
$PY -m unittest discover -s tests -v
$PY -m unittest tests.test_segmentation.Tests.test_docling_profiles   # a single test
$PY segment_auto.py <parser JSON or folder> -o out/                    # profile chosen or inferred
$PY silver_bench.py <folder of segment_auto/main.py outputs>         # silver set (silver/README.md), dev split
$PY segment_parsed.py examples/docling_zurich.json --profile profiles/zurich_impresa.yaml \
    -o out/segments.json --retrieval-output out/chunks.json            # with an explicit profile

cd ../embeddings
$PY -m unittest discover -s tests -v
$PY embed_auto.py <segment_auto output> -o out/                        # --model bge-m3 (default) | tfidf
$PY llm_labeler.py <main.py output folder(s)>                          # stage 03b alone: gpt-oss labels (Ollama)
$PY embed_silver_bench.py <main.py outputs> [--split dev] [--demote preamble,definition]   # embeddings silver
$PY embed_silver_tools.py check                                        # validate silver labels/questions
```

Parser outputs to feed them: `parsing/output/runs/10_process/<set>/outputs` (local, not in git; sets: known,
unseen, unseen2).

## segmentation and embeddings: architecture

- **Engine** `segmentation/segment_rules.py` (rules, hierarchy stack part > group > article > clause, flags) ←
  `segment_parsed.py` (reads the parser JSON blocks, validates profiles, builds retrieval chunks ≤1,800 chars,
  whole paragraphs, tables never split) ← `segment_auto.py` (checks `schema_version`, picks a product profile via
  its `match` key or **infers** one from parser markers and number depth, after `repair_parser_blocks` undoes
  parser misreadings (numbered "definitions", bulleted glossary headings, section mini-indexes, and since 10 Dec
  layout/OCR ones: numbered key_value keys, index parts/titles, numbered paragraphs, running lines), audits that every block is in exactly
  one segment, sets state `safe`/`uncertain`/`failed`).
- **Profiles** (`segmentation/profiles/*.yaml`) are per product edition, not per insurer. New product = copy
  `profiles/_template.yaml`; code does not change. Unknown profile keys are an error. `profiles/wp2/` are the
  WP2 profiles for the PyMuPDF fixtures `examples/parsed_*.json`. New engine keys must default to off so the WP2
  results stay identical: `test_same_segments_and_chunks_as_presented_at_wp2` compares against
  `examples/expected/` exactly, and other tests pin segment/article/clause counts.
- **Labeling** `embeddings/labeler.py`: nearest centroid by cosine, nothing trained. Prototype = normalise(mean
  of the example clauses + description vector). Examples: `labels/*_labelled_v3.csv` (180 clauses); labels:
  `labels/taxonomy_it.json` (18 Italian labels, each refining one of 11 WP2 labels). The descriptions were fixed
  before results and must not be tuned on results. BGE-M3 vectors of examples/descriptions are cached in
  `embeddings/cache/` (keyed by content hash, gitignored).
- `embeddings/embed_auto.py`: one vector per retrieval chunk from the chunk text only (no headings or document
  names); a segment's label is the prototype nearest to the mean of its chunk vectors. Output `vectors.npy` +
  `records.jsonl` (one KB row per chunk). Its test fixture `tests/fixtures/` is a real `segment_auto` output.
- Stage 03b `embeddings/llm_labeler.py` (since 9 Dec, user's decision): local gpt-oss:20b via Ollama picks each
  segment's label (definitions by type, prototype label as fallback); main.py frees BGE-M3 before it.
  `--no-label-model` keeps the prototypes. The Altro description was rewritten by the user's decision (residual).
- Accuracy evaluation was removed on 3 Dec; on 9 Dec the user asked for the embeddings silver set instead:
  `embeddings/silver/` (labels + retrieval questions on the segmentation silver units), measured with
  `embed_silver_bench.py` (labels strict/loose, recall@5 in the document and over all, via `KnowledgeBase.search`).
  Don't add other evaluation scripts unless asked.

## knowledge_base

```bash
cd knowledge_base; PY=../.venv/bin/python
$PY kb.py build out/ [--reset]                    # add main.py output folders
$PY kb.py stats
$PY kb.py search "franchigia per il furto" --insurer zurich --label Limiti_Franchigie --type article -k 5
$PY -m unittest discover -s tests -v              # test_kb.py + test_main.py (main.run_document)
```

`db/kb.sqlite` holds the structure (insurers → documents → segments → positions: page and bbox of each parser
block), `db/vectors.sqlite` the chunk vectors and labels, joined by segment id. Adding a document again (same
`doc_id`, the PDF's sha256) replaces its rows; all vectors must come from one model and label set (`meta`).
Search embeds the query with `embeddings/labeler.py` (path `kb.EMBEDDINGS`) and does brute-force cosine over all
chunk vectors, best chunk per segment.
