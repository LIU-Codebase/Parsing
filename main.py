"""One command from a PDF to its rows in the knowledge base: parsing -> segmentation -> embeddings -> knowledge base.

    .venv/bin/python main.py <PDF, parser JSON, or a folder of them> [-o knowledge_base/out] [--db knowledge_base/db]
        [--carrier zurich] [--no-model] [--provider openai|ollama] [--model gpt-6.2-sol] [--url ...] [--no-structure-check]
        [--embed-model bge-m3|tfidf] [--labels it|wp2] [--no-label-model] [--profiles segmentation/profiles] [--no-kb]

In stages, each over all the documents (each model is loaded once: the parsing model, then the embedding one):
  01 parsing/       navisio_parsing.process.process  -> <out>/<name>/parsed.json   (skipped for a parser JSON)
  02 segmentation/  segment_auto: product profile when one matches, else a profile inferred from the document;
                    segments, audit, retrieval chunks, state safe / uncertain / failed -> <out>/<name>/segmentation/
  03 embeddings/    embed_document on the chunks of step 02: a vector and a label per chunk, a label per logical
                    segment; skipped when the segmentation failed                     -> <out>/<name>/embedding/
  03b labels        llm_labeler: the local model (gpt-oss:20b via Ollama) picks each segment's label, definitions
                    get Definizioni; without Ollama the prototype labels stay        (unless --no-label-model)
  04 knowledge_base/ KnowledgeBase.add_document(<out>/<name>)                          (unless --no-kb)
plus <out>/<name>/document.json (doc_id, carrier, parser, pages, state, seconds per step) and, for several
documents, <out>/summary.csv.

The document's name in the knowledge base (and its insurer, when the parser has no carrier) is the file name.
Its state is the worst of parsing (its quality state), segmentation and embedding, with the reasons. A document
whose segmentation failed is still added (structure only, no vectors); a PDF whose parsing fails is reported and
the others go on. Exit code 1 when a document failed.
From Python: labeler = Labeler("bge-m3"); result = run_document(parsed_dict, labeler); write_document(result, out_dir).
"""
import argparse
import csv
import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path[:0] = [str(ROOT / d) for d in ("parsing", "segmentation", "embeddings", "knowledge_base")]

from embed_auto import embed_document, write_result as write_embedding                # noqa: E402  03
from kb import DB, KnowledgeBase                                                      # noqa: E402  04
from labeler import MODELS, Labeler                                                   # noqa: E402  03
from llm_labeler import DEFAULT_MODEL as LABEL_MODEL, DEFAULT_URL as LABEL_URL, LLMLabeler, relabel_folder   # noqa: E402  03
from segment_auto import PROFILES, segment_auto, structure_check, write_result as write_segmentation   # noqa: E402  02
from segment_parsed import load_parsed                                                # noqa: E402  02

STATES = ["safe", "uncertain", "failed"]


def run_document(data, labeler, profiles_dir=PROFILES):
    """Steps 02 and 03 on a parser JSON (dict): dict(document, segmentation, embedding or None, state, seconds)."""
    t0 = time.time()
    seg = segment_auto(data, profiles_dir)
    t1 = time.time()
    emb = None
    if seg["report"]["state"] != "failed":
        emb = embed_document(seg["chunks"], seg["segments"], seg["report"], labeler)
    report = data.get("report") or {}
    parsing = ((report.get("process") or {}).get("state") or {})     # the parser's own quality state, if any
    states = [seg["report"]["state"]] + ([emb["report"]["state"]] if emb else [])
    if parsing.get("state") in STATES:
        states.append(parsing["state"])
    state = max(states, key=STATES.index)
    reasons = [f"parsing: {r}" for r in parsing.get("reasons", [])] + list(seg["report"]["reasons"])
    document = dict(doc_id=data["doc_id"], carrier=data.get("carrier"), parser=data.get("parser"),
                    mode=data.get("mode"), n_pages=report.get("n_pages") or len(data.get("pages") or []))
    return dict(document=document, segmentation=seg, embedding=emb, state=state, reasons=reasons,
                seconds=dict(segmentation=round(t1 - t0, 2), embedding=round(time.time() - t1, 2)))


def write_document(result, out_dir):
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    doc = dict(result["document"], state=result["state"], reasons=result["reasons"], seconds=result["seconds"])
    (out_dir / "document.json").write_text(json.dumps(doc, ensure_ascii=False, indent=2), encoding="utf-8")
    write_segmentation(result["segmentation"], out_dir / "segmentation")
    if result["embedding"]:
        write_embedding(result["embedding"], out_dir / "embedding")


def parse_pdf(pdf, out_dir, args):
    """Step 01: the parser's full pipeline (as `python -m navisio_parsing process`); returns the parsed.json path."""
    from navisio_parsing.process import process
    doc = process(pdf, args.carrier, args.memory, use_model=not args.no_model, model=args.model,
                  provider=args.provider, url=args.url, refresh=args.refresh,
                  downstream=None if args.no_structure_check else structure_check)
    out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / "parsed.json"
    path.write_text(json.dumps(doc, ensure_ascii=False, indent=2), encoding="utf-8")
    return path


def load_key(path=Path.home() / ".config" / "navisio" / "openai.env"):
    """NAVISIO_LLM_API_KEY from the user's env file (outside the repo) when it is not set; never printed."""
    import os
    if os.environ.get("NAVISIO_LLM_API_KEY") or not path.exists():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        key, sep, value = line.strip().removeprefix("export ").partition("=")
        if sep and key.strip() == "NAVISIO_LLM_API_KEY":
            os.environ["NAVISIO_LLM_API_KEY"] = value.strip().strip("'\"")


def free_gpu():
    """Release the memory of the embedding model once it is no longer referenced (no GPU, no torch: nothing)."""
    import gc
    gc.collect()
    try:
        import torch
        if torch.cuda.is_available():
            torch.cuda.empty_cache()
    except ImportError:
        pass


def unload_ollama(url, model):
    """Free the GPU before the embeddings: Ollama keeps a model loaded for 5 minutes after its last answer, and
    gpt-oss:20b (about 13 GB) leaves no room for BGE-M3 on a 16 GB card. No server, no model: nothing to do."""
    import urllib.request
    req = urllib.request.Request(f"{url.rstrip('/')}/api/generate", method="POST",
                                 data=json.dumps({"model": model, "keep_alive": 0}).encode(),
                                 headers={"Content-Type": "application/json"})
    try:
        urllib.request.urlopen(req, timeout=60).read()
    except OSError:
        pass


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("source", type=Path, help="a PDF, a parser JSON, or a folder of them")
    ap.add_argument("-o", "--output", type=Path, default=ROOT / "knowledge_base" / "out",
                    help="one folder per document (default knowledge_base/out)")
    ap.add_argument("--db", type=Path, default=DB, help="knowledge base folder (default knowledge_base/db)")
    ap.add_argument("--no-kb", action="store_true", help="stop after the embeddings")
    p = ap.add_argument_group("01 parsing (options of `navisio_parsing process`)")
    p.add_argument("--carrier", default=None)
    p.add_argument("--memory", default=None)
    p.add_argument("--no-model", action="store_true", help="only the general rules and the memory")
    p.add_argument("--model", default=None, help="default gpt-6.2-sol (openai), gpt-oss:20b (ollama)")
    p.add_argument("--provider", default="openai", choices=["ollama", "openai"],
                   help="openai (default, key NAVISIO_LLM_API_KEY, read from ~/.config/navisio/openai.env when "
                        "not set; no page text is sent) or ollama (local)")
    p.add_argument("--url", default=None, help="default https://api.openai.com/v1 (openai), http://localhost:11434 (ollama)")
    p.add_argument("--no-structure-check", action="store_true",
                   help="accept a rule version without checking that the segmentation does not get worse")
    p.add_argument("--refresh", action="store_true")
    e = ap.add_argument_group("02 segmentation, 03 embeddings")
    e.add_argument("--profiles", type=Path, default=PROFILES)
    e.add_argument("--embed-model", default="bge-m3", choices=sorted(MODELS))
    e.add_argument("--labels", default="it", choices=["it", "wp2"],
                   help="it: 18 Italian labels with descriptions (default); wp2: the 11 WP2 labels")
    e.add_argument("--label-model", default=LABEL_MODEL,
                   help=f"local Ollama model that picks the segment labels (default {LABEL_MODEL}; Italian labels only)")
    e.add_argument("--label-url", default=LABEL_URL)
    e.add_argument("--no-label-model", action="store_true", help="keep the nearest-prototype labels")
    args = ap.parse_args()
    local = args.provider == "ollama"
    args.model = args.model or ("gpt-oss:20b" if local else "gpt-6.2-sol")
    args.url = args.url or ("http://localhost:11434" if local else "https://api.openai.com/v1")
    if not local and not args.no_model:
        load_key()

    src = args.source
    files = sorted([*src.glob("*.pdf"), *src.glob("*.json")]) if src.is_dir() else [src]
    if not files:
        raise SystemExit(f"no PDF or parser JSON in {src}")
    rows, parsed = [], {}                         # parsed: name -> parser JSON path

    # stage 01: parse every PDF first (the parsing model is loaded once for all of them)
    pdfs = [f for f in files if f.suffix.lower() == ".pdf"]
    for i, f in enumerate(files, 1):
        if f.suffix.lower() != ".pdf":
            parsed[f.stem] = (f, 0.0)
            continue
        print(f"=== 01 parsing {i}/{len(files)}: {f.name}")
        t0 = time.time()
        try:
            parsed[f.stem] = (parse_pdf(f, args.output / f.stem, args), round(time.time() - t0, 2))
        except Exception as err:                   # one PDF failing must not stop the others
            rows.append(dict(name=f.stem, state="failed", reasons=f"parsing: {err}"))
            print(f"{f.stem}: parsing failed - {err}")
    if pdfs and not args.no_model and args.provider == "ollama":
        unload_ollama(args.url, args.model)       # free the GPU for the embeddings

    # stages 02-03: segment and embed every parsed document (the embedding model is loaded once)
    labeler, results = Labeler(args.embed_model, labels=args.labels), []
    for i, (name, (path, t_parse)) in enumerate(parsed.items(), 1):
        print(f"=== 02-03 segmentation and embeddings {i}/{len(parsed)}: {name}")
        try:
            result = run_document(load_parsed(path), labeler, args.profiles)
        except ValueError as err:                 # not a parser JSON, or an unsupported schema
            rows.append(dict(name=name, state="failed", reasons=str(err)))
            print(f"{name}: failed - {err}")
            continue
        write_document(result, args.output / name)
        results.append(name)
        s = result["segmentation"]["report"]
        e = result["embedding"]["report"] if result["embedding"] else {}
        rows.append(dict(name=name, state=result["state"], profile=s["profile"], parsing_state=s["parsing_state"],
                         segmentation_state=s["state"], segments=s["segments"],
                         chunks=len(result["segmentation"]["chunks"]), records=e.get("records", 0),
                         segments_labelled=e.get("segments_labelled", 0), model=e.get("model"),
                         seconds_parsing=t_parse, seconds_segmentation=result["seconds"]["segmentation"],
                         seconds_embedding=result["seconds"]["embedding"],
                         labels="; ".join(f"{k} {v}" for k, v in e.get("segment_labels", {}).items()),
                         reasons="; ".join(result["reasons"])))
        print(f"{name}: {result['state']} ({s['segments']} segments, {e.get('records', 0)} vectors; parsing "
              f"{t_parse} s, segmentation {result['seconds']['segmentation']} s, embeddings "
              f"{result['seconds']['embedding']} s)" + (f" - {'; '.join(result['reasons'])}" if result["reasons"] else ""))

    # stage 03b: labels chosen by the local model (BGE-M3 freed first: the two do not fit together on the GPU)
    if results and args.labels == "it" and not args.no_label_model:
        del labeler
        free_gpu()
        llm = LLMLabeler(args.label_model, args.label_url)
        if llm.available():
            for i, name in enumerate(results, 1):
                if not (args.output / name / "embedding").is_dir():
                    continue
                r = relabel_folder(args.output / name, llm)
                print(f"=== 03b labels {i}/{len(results)}: {name}: {r['label_source']} in {r['label_seconds']} s")
            unload_ollama(args.label_url, args.label_model)
        else:
            print(f"labels: Ollama at {args.label_url} has no {args.label_model}; nearest-prototype labels kept")

    # stage 04: every document into the knowledge base
    if not args.no_kb and results:
        print(f"=== 04 knowledge base: {len(results)} documents")
        kb = KnowledgeBase(args.db)
        try:
            for name in results:
                kb.add_document(args.output / name)
            print("knowledge base: " + ", ".join(f"{k} {v}" for k, v in kb.stats().items()))
        finally:
            kb.close()
    if len(files) > 1:
        args.output.mkdir(parents=True, exist_ok=True)
        with open(args.output / "summary.csv", "w", newline="", encoding="utf-8") as fh:
            w = csv.DictWriter(fh, fieldnames=list(dict.fromkeys(k for r in rows for k in r)))
            w.writeheader()
            w.writerows(rows)
    if any(r["state"] == "failed" for r in rows):
        raise SystemExit(1)


if __name__ == "__main__":
    main()
