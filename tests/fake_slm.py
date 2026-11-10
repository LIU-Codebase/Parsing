"""A stand-in for an OpenAI-compatible SLM server, to test the pipeline offline.

It answers with plausible decisions (and keeps the term of glossary entries the rules
already found) and injects two failures on purpose:
broken JSON on the first plain-mode call, and one reworded text.
"""
import json
import re
from types import SimpleNamespace


class FakeSLM:
    def __init__(self, break_first_plain=True, reword_one=True, veto_definitions=False):
        self.break_first_plain = break_first_plain
        self.reword_one = reword_one
        self.veto_definitions = veto_definitions      # answer "not a definition" for glossary entries
        self.calls = 0
        self.max_tokens = []                          # budget asked on each call
        self.finish_reason = "stop"                   # set to "length" to simulate a cut-off answer
        self.chat = SimpleNamespace(completions=SimpleNamespace(create=self.create))

    def create(self, **kw):
        self.calls += 1
        self.max_tokens.append(kw.get("max_tokens"))
        constrained = "response_format" in kw or "extra_body" in kw
        user = json.loads(kw["messages"][1]["content"])
        rewrite = "- text:" in kw["messages"][0]["content"]
        out = []
        for b in user["blocks"]:
            if not b["edit"]:
                continue
            t = b["text"]
            marker, number = "none", "none"
            m = re.match(r"^(?:Art\.|Articolo)\s*(\d+)", t) or None
            if m:
                marker, number = "article", m.group(1)
            elif re.match(r"^(SEZIONE|Sezione)\s+(\w+)", t):
                marker, number = "section", re.match(r"^\w+\s+(\w+)", t).group(1)
            elif re.match(r"^\d+\.\d+\s", t) and len(t) < 80:
                marker, number = "clause", t.split()[0]
            term = "none" if self.veto_definitions else b.get("term", "none")   # entry found by the rules
            if term == "none" and marker == "none" and b["bold"] and len(t) < 60 and not t.endswith("."):
                marker = "other"                          # short bold line: a title
            item = {"id": b["id"],
                    "type": "definition" if term != "none" else "heading" if marker != "none" else "text",
                    "drop": b["y"] < 0.05 or b["y"] > 0.95,
                    "heading_marker": "none" if term != "none" else marker, "heading_number": number,
                    "continues_previous": term == "none" and bool(re.match(r"^[a-zàèéìòù]", t)),
                    "term": term}
            if rewrite:
                clean = re.sub(r"(\w)-\s*\n\s*", r"\1", t).replace("\n", " ")
                if self.reword_one and "Nota:" in clean:
                    clean = clean.replace("ridotto", "agevolato")   # unfaithful edit
                item["text"] = clean
            out.append(item)
        content = json.dumps({"blocks": out}, ensure_ascii=False)
        if not constrained and self.break_first_plain and self.calls == 1:
            content = content[:-2]                                  # broken JSON
        usage = SimpleNamespace(prompt_tokens=len(kw["messages"][1]["content"]) // 4,
                                completion_tokens=len(content) // 4)
        return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=content), finish_reason=self.finish_reason)], usage=usage)
