"""Adapter for NuExtract3 (NuMind) on Ollama.

NuExtract is not a chat model: it fills a JSON template (field name -> type or list of options) from a
document, and Ollama maps its inputs to message roles (`template`, `instructions`, `user`) of the native
/api/chat endpoint, which the OpenAI-compatible /v1 endpoint cannot carry. This class looks like the OpenAI
client the SLM normaliser already uses (`client.chat.completions.create`), translates our request into the
template, and translates the answer back, so slm.py does not change.

The template field names are descriptive on purpose ("is_running_header_footer_or_page_number" rather than
"drop"): the model reads them as part of the task and left a bare "drop" empty.
"""
from __future__ import annotations

import json
import urllib.request
from types import SimpleNamespace

from .models import HEADING_MARKERS

YES_NO = ["yes", "no"]

INSTRUCTIONS = """You classify text blocks extracted from Italian insurance PDFs. The document is a JSON list of blocks in reading order. Blocks with "edit": false are context only: output only blocks with "edit": true, in the same order.
For every block:
- type: the kind of block.
- is_running_header_footer_or_page_number: yes only for running headers, running footers, page numbers and boilerplate repeated on many pages. A title or a paragraph is never one.
- heading_kind: section (Sezione, Capitolo, Parte), article (Art., Articolo), clause (numbered sub-clause such as 4.1), other (any other title) or none.
- heading_number: the number exactly as written (4, II, 4.1), empty if none.
- continues_previous_block: yes if the block continues the sentence of the previous block because of a page or column break.
- glossary_term: for a glossary entry (type definition) the defined term, copied exactly from the block text or its "term" field; otherwise empty."""

INSTRUCTIONS_TEXT = """
- clean_text: the block text with line-break hyphenation and extra whitespace fixed. Never change, add, remove or reorder words, numbers or punctuation."""


def _enum(values):
    return {"type": "string", "enum": values}


def _post(url: str, payload: dict, timeout: float) -> dict:
    req = urllib.request.Request(url, json.dumps(payload).encode(), {"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.load(r)


class NuExtractClient:
    def __init__(self, base_url: str = "http://localhost:11434", num_ctx: int = 16384,
                 timeout: float = 900.0, post=None):
        self.url = base_url.rstrip("/").removesuffix("/v1") + "/api/chat"
        self.num_ctx, self.timeout = num_ctx, timeout
        self._post = post or (lambda url, payload: _post(url, payload, timeout))
        self.chat = SimpleNamespace(completions=SimpleNamespace(create=self.create))

    # ------------------------------------------------------------------ #
    def _native(self, ids: list[str], types: list[str], rewrite: bool):
        """(template, JSON schema) of NuExtract's own output for these blocks."""
        fields = {"id": ids, "type": types, "is_running_header_footer_or_page_number": YES_NO,
                  "heading_kind": HEADING_MARKERS + ["none"], "heading_number": "verbatim-string",
                  "continues_previous_block": YES_NO, "glossary_term": "verbatim-string"}
        props = {"id": _enum(ids), "type": _enum(types), "is_running_header_footer_or_page_number": _enum(YES_NO),
                 "heading_kind": _enum(HEADING_MARKERS + ["none"]), "heading_number": {"type": "string"},
                 "continues_previous_block": _enum(YES_NO), "glossary_term": {"type": "string"}}
        if rewrite:
            fields["clean_text"], props["clean_text"] = "verbatim-string", {"type": "string"}
        item = {"type": "object", "properties": props, "required": list(props), "additionalProperties": False}
        schema = {"type": "object", "required": ["blocks"], "additionalProperties": False,
                  "properties": {"blocks": {"type": "array", "items": item,
                                            "minItems": len(ids), "maxItems": len(ids)}}}
        return {"blocks": [fields]}, schema

    @staticmethod
    def _back(o: dict) -> dict:
        """NuExtract's answer for one block, in the shape slm.py expects (None = the model left it empty)."""
        s = lambda v: v if isinstance(v, str) and v.strip() else "none"
        out = {"id": o.get("id"), "type": o.get("type") or "text",
               "drop": o.get("is_running_header_footer_or_page_number") == "yes",
               "heading_marker": s(o.get("heading_kind")), "heading_number": s(o.get("heading_number")),
               "continues_previous": o.get("continues_previous_block") == "yes",
               "term": s(o.get("glossary_term"))}
        if "clean_text" in o:
            out["text"] = o["clean_text"] or ""
        return out

    def create(self, **kw):
        from .slm import SLM_TYPES
        messages = kw["messages"]
        rewrite = "- text:" in messages[0]["content"]
        constrained = "response_format" in kw or "extra_body" in kw
        ids = [b["id"] for b in json.loads(messages[1]["content"])["blocks"] if b.get("edit")]
        template, schema = self._native(ids, SLM_TYPES, rewrite)
        payload = {"model": kw["model"], "stream": False, "think": False,
                   "options": {"temperature": kw.get("temperature", 0.0), "num_ctx": self.num_ctx,
                               **({"num_predict": kw["max_tokens"]} if kw.get("max_tokens") else {})},
                   "messages": [{"role": "template", "content": json.dumps(template)},
                                {"role": "instructions", "content": INSTRUCTIONS + (INSTRUCTIONS_TEXT if rewrite else "")},
                                {"role": "user", "content": messages[1]["content"]}]}
        if constrained:
            payload["format"] = schema
        r = self._post(self.url, payload)
        content = r.get("message", {}).get("content", "")
        try:                                       # broken JSON is returned as it is: slm.py validates and retries
            data = json.loads(content)
            content = json.dumps({"blocks": [self._back(o) for o in data["blocks"]]}, ensure_ascii=False)
        except (json.JSONDecodeError, KeyError, TypeError, AttributeError):
            pass
        usage = SimpleNamespace(prompt_tokens=r.get("prompt_eval_count", 0), completion_tokens=r.get("eval_count", 0))
        reason = "length" if r.get("done_reason") == "length" else "stop"
        return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=content), finish_reason=reason)],
                               usage=usage)
