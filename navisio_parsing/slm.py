"""SLM normalisation, plain or grammar-constrained.

Works with any OpenAI-compatible server running an open model:
vLLM, llama.cpp server, Ollama (/v1), LM Studio, TGI.

- plain:       the schema is only described in the prompt; the output is parsed,
               validated and retried if broken.
- constrained: the schema is enforced while decoding (response_format
               json_schema, or vLLM's guided_json), so the output is always valid.

The SLM never reorders blocks (layout is fixed at parser level) and its text
edits are accepted only if they keep every character of the source except
whitespace and line-break hyphens.
"""
from __future__ import annotations

import json
import re
import time
from collections import Counter
from dataclasses import dataclass

import jsonschema
from rapidfuzz import fuzz

from .models import Block, BLOCK_TYPES, HEADING_MARKERS, STRUCTURE_TYPES
from .rules import clean_text, split_leading_term

SLM_TYPES = [t for t in BLOCK_TYPES if t not in ("page_header", "page_footer", "table", "figure", *STRUCTURE_TYPES)]

SYSTEM_PROMPT = """You normalise text blocks extracted from Italian insurance PDFs.
You receive blocks in reading order. Blocks with "edit": false are context only.
For EVERY block with "edit": true return exactly one object with:
- id: the block id
- type: one of {types}
- drop: true only for running headers, running footers, page numbers and
  boilerplate repeated on many pages; otherwise false
- heading_marker: "section" (Sezione, Capitolo, Parte), "article" (Art., Articolo),
  "clause" (numbered sub-clause such as 4.1), "other" (any other title) or "none"
- heading_number: the number exactly as written (e.g. "4", "II", "4.1") or "none"
- continues_previous: true if the block continues the sentence of the previous
  block because of a page or column break
- term: for a glossary entry (type "definition") the defined term, copied exactly from the block text or its "term" field; otherwise "none"
{text_rule}
Return only JSON: {{"blocks": [ ... ]}}"""

TEXT_RULE = """- text: the block text with line-break hyphenation and extra whitespace fixed.
  NEVER change, add, remove or reorder words, numbers or punctuation."""

# The same instructions in Italian (a faithful translation: only the language changes). The JSON keys stay in English.
SYSTEM_PROMPT_IT = """Normalizzi blocchi di testo estratti da PDF assicurativi italiani.
Ricevi i blocchi in ordine di lettura. I blocchi con "edit": false servono solo come contesto.
Per OGNI blocco con "edit": true restituisci esattamente un oggetto con:
- id: l'id del blocco
- type: uno tra {types}
- drop: true solo per intestazioni correnti, piè di pagina, numeri di pagina e boilerplate
  ripetuto su molte pagine; altrimenti false
- heading_marker: "section" (Sezione, Capitolo, Parte), "article" (Art., Articolo),
  "clause" (comma numerato come 4.1), "other" (qualsiasi altro titolo) oppure "none"
- heading_number: il numero esattamente come scritto (es. "4", "II", "4.1") oppure "none"
- continues_previous: true se il blocco continua la frase del blocco precedente
  per un salto di pagina o di colonna
- term: per una voce di glossario (type "definition") il termine definito, copiato esattamente dal testo del blocco o dal suo campo "term"; altrimenti "none"
{text_rule}
Rispondi solo con JSON: {{"blocks": [ ... ]}}"""

TEXT_RULE_IT = """- text: il testo del blocco con la sillabazione a fine riga e gli spazi corretti.
  NON cambiare, aggiungere, togliere o riordinare MAI parole, numeri o punteggiatura."""

PROMPTS = {"en": (SYSTEM_PROMPT, TEXT_RULE), "it": (SYSTEM_PROMPT_IT, TEXT_RULE_IT)}


@dataclass
class SLMConfig:
    base_url: str = "http://localhost:8000/v1"
    model: str = "Qwen/Qwen2.5-3B-Instruct"
    api_key: str = "EMPTY"
    constrained: bool = True
    constrained_style: str = "response_format"   # or "guided_json" (older vLLM)
    max_retries: int = 2
    temperature: float = 0.0
    max_chars_per_call: int = 6000               # window size: long documents are split
    max_blocks_per_call: int = 40
    api: str = "auto"                            # "openai" (any OpenAI-compatible server), "nuextract" (Ollama, native
                                                 # roles) or "auto": nuextract when the model name says so
    prompt_lang: str = "en"                      # language of the instructions: "en" or "it" (the texts are Italian)
    max_tokens_base: int = 150                   # output budget of a call: base + per block (+ text if rewriting);
    max_tokens_per_block: int = 90               # it stops a model that loops; 0 = no limit
    context_chars: int = 300                     # text shown for context-only blocks
    fidelity_min_ratio: float = 98.0             # below this the SLM text is rejected
    price_in_per_1k: float = 0.0                 # optional, to estimate cost
    price_out_per_1k: float = 0.0


def build_schema(ids: list[str], rewrite_text: bool) -> dict:
    props = {
        "id": {"type": "string", "enum": ids},
        "type": {"type": "string", "enum": SLM_TYPES},
        "drop": {"type": "boolean"},
        "heading_marker": {"type": "string", "enum": HEADING_MARKERS + ["none"]},
        "heading_number": {"type": "string"},
        "continues_previous": {"type": "boolean"},
        "term": {"type": "string"},
    }
    if rewrite_text:
        props["text"] = {"type": "string"}
    item = {"type": "object", "properties": props,
            "required": list(props), "additionalProperties": False}
    return {"type": "object",
            "properties": {"blocks": {"type": "array", "items": item,
                                      "minItems": len(ids), "maxItems": len(ids)}},   # one object per block: no endless arrays
            "required": ["blocks"], "additionalProperties": False}


def _faithful(source: str, new: str, min_ratio: float) -> bool:
    a = re.sub(r"[\W_]+", "", source.lower())
    b = re.sub(r"[\W_]+", "", new.lower())
    return fuzz.ratio(a, b) >= min_ratio


class SLMNormalizer:
    def __init__(self, cfg: SLMConfig, client=None):
        self.cfg = cfg
        if client is None:
            api = cfg.api if cfg.api != "auto" else ("nuextract" if "nuextract" in cfg.model.lower() else "openai")
            if api == "nuextract":
                from .nuextract import NuExtractClient
                client = NuExtractClient(cfg.base_url)
            else:
                from openai import OpenAI
                client = OpenAI(base_url=cfg.base_url, api_key=cfg.api_key)
        self.client = client
        self.stats: Counter = Counter()
        self.dropped: list[Block] = []

    # ------------------------------------------------------------------ #
    def _windows(self, blocks: list[Block], targets: set[str]):
        """Split the document into windows that fit the context of a small model."""
        win, chars, n_edit = [], 0, 0
        for i, b in enumerate(blocks):
            if b.type in ("table", "figure") or not b.text:
                continue
            size = len(b.text) if b.id in targets else min(len(b.text), self.cfg.context_chars)
            if win and (chars + size > self.cfg.max_chars_per_call or n_edit >= self.cfg.max_blocks_per_call):
                yield win
                win, chars, n_edit = [], 0, 0
            win.append(i)
            chars += size
            n_edit += b.id in targets
        if win:
            yield win

    def _call(self, messages, schema, max_tokens: int | None = None):
        kwargs = dict(model=self.cfg.model, messages=messages, temperature=self.cfg.temperature)
        if max_tokens:
            kwargs["max_tokens"] = max_tokens
        if self.cfg.constrained:
            if self.cfg.constrained_style == "guided_json":
                kwargs["extra_body"] = {"guided_json": schema}
            else:
                kwargs["response_format"] = {"type": "json_schema",
                                             "json_schema": {"name": "blocks", "schema": schema, "strict": True}}
        t = time.perf_counter()
        resp = self.client.chat.completions.create(**kwargs)
        self.stats["latency_s"] += time.perf_counter() - t
        self.stats["calls"] += 1
        if getattr(resp.choices[0], "finish_reason", None) == "length":   # cut by the budget: the JSON is broken
            self.stats["truncated"] += 1
        usage = getattr(resp, "usage", None)
        if usage:
            self.stats["tokens_in"] += usage.prompt_tokens or 0
            self.stats["tokens_out"] += usage.completion_tokens or 0
        return resp.choices[0].message.content or ""

    def _budget(self, items, rewrite_text: bool) -> int | None:
        """Output tokens a window may need: one object per block, plus its text when the SLM rewrites it."""
        if not self.cfg.max_tokens_per_block:
            return None
        edit = [i for i in items if i["edit"]]
        text = sum(len(i["text"]) for i in edit) // 2 if rewrite_text else 0     # ~2 characters per token, with margin
        return self.cfg.max_tokens_base + self.cfg.max_tokens_per_block * len(edit) + text

    def _ask(self, items, schema, rewrite_text):
        template, text_rule = PROMPTS[self.cfg.prompt_lang]
        system = template.format(types=", ".join(SLM_TYPES), text_rule=text_rule if rewrite_text else "")
        messages = [{"role": "system", "content": system},
                    {"role": "user", "content": json.dumps({"blocks": items}, ensure_ascii=False)}]
        max_tokens = self._budget(items, rewrite_text)
        for attempt in range(self.cfg.max_retries + 1):
            raw = self._call(messages, schema, max_tokens)
            try:
                m = re.search(r"\{.*\}", raw, re.S)
                data = json.loads(m.group(0) if m else raw)
                jsonschema.validate(data, schema)
                return data["blocks"]
            except json.JSONDecodeError as e:
                self.stats["invalid_json"] += 1
                err = f"Invalid JSON: {e}"
            except jsonschema.ValidationError as e:
                self.stats["schema_invalid"] += 1
                err = f"Schema error: {e.message}"
            if attempt < self.cfg.max_retries:
                self.stats["retries"] += 1
                messages += [{"role": "assistant", "content": raw},
                             {"role": "user", "content": f"{err}. Return the corrected JSON only."}]
        self.stats["failed_windows"] += 1
        return []

    # ------------------------------------------------------------------ #
    def run(self, blocks: list[Block], pages, only_ids: set[str] | None = None,
            rewrite_text: bool = False, droppable: set[str] | None = None) -> list[Block]:
        """droppable: ids the SLM may remove (None = any block it sees). For the others its "drop" is
        ignored and counted in `drop_ignored`: a model must not be able to delete body text or titles."""
        targets = {b.id for b in blocks if b.text and b.type not in ("table", "figure")}
        if only_ids is not None:
            targets &= only_ids
        if not targets:
            return blocks
        self.stats["blocks_sent"] += len(targets)
        by_id = {b.id: b for b in blocks}
        drop = set()
        for win in self._windows(blocks, targets):
            items, ids = [], []
            for i in win:
                b = blocks[i]
                edit = b.id in targets
                h = pages[b.page][1] or 1
                items.append({
                    "id": b.id, "edit": edit, "page": b.page,
                    "y": round(b.bbox[1] / h, 2),             # 0 = top, 1 = bottom
                    "bold": bool(b.style.get("bold")),
                    "parser_type": b.type,
                    "text": b.text if edit else b.text[: self.cfg.context_chars],
                })
                if b.term is not None:                        # set by the rules: text is the definition only
                    items[-1]["term"] = b.term
                if edit:
                    ids.append(b.id)
            if not ids:
                continue
            out = self._ask(items, build_schema(ids, rewrite_text), rewrite_text)
            got = set()
            for o in out:
                b = by_id.get(o.get("id"))
                if b is None or b.id not in ids:
                    continue
                got.add(b.id)
                b.source = "slm"
                if o["drop"]:
                    if droppable is None or b.id in droppable:
                        drop.add(b.id)
                        continue
                    self.stats["drop_ignored"] += 1
                b.type = o["type"]
                if o["heading_marker"] != "none":
                    b.type = "heading"
                    num = o["heading_number"]
                    b.heading_hint = {"marker": o["heading_marker"], "number": None if num == "none" else num}
                elif b.type == "heading":
                    b.heading_hint = {"marker": "other", "number": None}
                else:
                    b.heading_hint = None
                if o["continues_previous"]:
                    b.flags.append("slm_continues_previous")
                if rewrite_text and "text" in o:
                    if _faithful(b.text, o["text"], self.cfg.fidelity_min_ratio):
                        b.text = clean_text(o["text"])
                    else:
                        b.text = clean_text(b.text)
                        b.flags.append("slm_text_rejected")
                        self.stats["text_rejected"] += 1
                self._apply_term(b, o["term"])
                b.confidence = 0.9
            self.stats["missing_ids"] += len(set(ids) - got)
        self.stats["blocks_dropped"] += len(drop)
        self.dropped = [by_id[i] for i in drop]
        return [b for b in blocks if b.id not in drop]

    def _apply_term(self, b: Block, term: str):
        """Keep `term` consistent with the block type, without ever altering the text."""
        if b.type == "definition" and b.term is None:
            # an entry the rules missed: the SLM may only point at a term that leads the text verbatim
            split = split_leading_term(b.text, term) if term != "none" else None
            if split:
                b.term, b.text = split
            else:
                b.type = "text"
                b.flags.append("slm_term_rejected")
                self.stats["term_rejected"] += 1
        elif b.type != "definition" and b.term is not None:
            # the SLM says it is not a glossary entry: give back the text as the PDF has it
            b.text, b.term = b.style.get("definition_source", f"{b.term} {b.text}"), None
            b.flags.append("slm_definition_rejected")

    def cost(self) -> float:
        return (self.stats["tokens_in"] / 1000 * self.cfg.price_in_per_1k
                + self.stats["tokens_out"] / 1000 * self.cfg.price_out_per_1k)


def merge_flagged(blocks: list[Block]) -> list[Block]:
    """Paragraph merge driven by the SLM's continues_previous flag (SLM-only mode)."""
    out = []
    for b in blocks:
        if (out and "slm_continues_previous" in b.flags and b.type == "text"
                and out[-1].type in ("text", "definition")):
            out[-1].text = out[-1].text.rstrip() + " " + b.text.lstrip()
            out[-1].prov.extend(b.prov)
            if "merged" not in out[-1].flags:
                out[-1].flags.append("merged")
            continue
        out.append(b)
    return out
