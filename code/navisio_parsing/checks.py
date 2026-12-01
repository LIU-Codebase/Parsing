"""Page checker: compare the parsed output with the PDF's raw text layer.

"Coverage" is the share of the page's words (ignoring removed headers/footers)
that are still in the output. It catches dropped text, not wrong order:
order and tables are measured against the gold set in evaluate.py.
"""
from __future__ import annotations

import re
import unicodedata
from collections import Counter, defaultdict

from .models import Block


def _tokens(text: str) -> Counter:
    text = unicodedata.normalize("NFKC", text).replace("\xad", "")      # ligatures ("eﬀetto"), soft hyphens
    return Counter(t for t in re.findall(r"\w+", text.lower()) if len(t) > 1)


def page_coverage(blocks: list[Block], raw_pages: dict[int, str], removed_keys: set[str],
                  margin_rx: list, min_coverage: float = 0.95, removed_tokens: dict | None = None,
                  min_words: int = 15) -> dict:
    """removed_tokens: words of the headers/footers removed on each page (their lines in the raw layer may be
    split differently from the parser's block). A page with fewer than min_words words left ("NOTES") is
    never flagged: one missing word there is not lost content."""
    from .rules import _key

    out_tok = defaultdict(Counter)
    for b in blocks:
        txt = (b.term or "") + " " + (b.text or "") + " " + " ".join(" ".join(r) for r in (b.rows or []))
        for p in {pr.page for pr in b.prov}:
            out_tok[p] += _tokens(txt)

    per_page, kept_all, total_all = {}, 0, 0
    for p, raw in sorted(raw_pages.items()):
        lines = [l for l in raw.splitlines()
                 if l.strip() and _key(l) not in removed_keys
                 and not any(rx.search(l.strip()) for rx in margin_rx)]
        # undo hyphenation, also with a soft hyphen ("indiret\xad\ntamente")
        joined = re.sub(r"(\w)[-\u00ad\u2010\u2011][ \t]*\n[ \t]*(?=[a-zàèéìòù])", r"\1", "\n".join(lines))
        ref = _tokens(joined) - (removed_tokens or {}).get(p, Counter())
        total = sum(ref.values())
        kept = sum(min(c, out_tok[p][t]) for t, c in ref.items())
        per_page[p] = round(kept / total, 4) if total else None
        kept_all += kept
        total_all += total
    words = {p: sum(_tokens(t).values()) for p, t in raw_pages.items()}
    low = [p for p, c in per_page.items() if c is not None and c < min_coverage and words[p] >= min_words]
    return {"text_kept": round(kept_all / total_all, 4) if total_all else None,
            "pages_below_threshold": low, "per_page": per_page}
