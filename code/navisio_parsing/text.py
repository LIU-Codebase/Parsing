"""Text helpers shared by the rules, the page check, the quality scorecard and the model's scores."""
from __future__ import annotations

import re
import unicodedata
from collections import Counter


def tokens(text: str) -> Counter:
    """Words of two or more characters, lower case, with their counts."""
    text = unicodedata.normalize("NFKC", text).replace("\xad", "")      # ligatures ("eﬀetto"), soft hyphens
    return Counter(t for t in re.findall(r"\w+", text.lower()) if len(t) > 1)


def margin_key(text: str) -> str:
    """Normalised key used to spot repeated headers/footers (digits ignored)."""
    t = re.sub(r"\d+", "#", text.lower())
    return re.sub(r"\s+", " ", t).strip()


# a clause number has no zero-padded part and no part of three digits: "50.000", "2.05" are amounts or decimals,
# and so is any number followed by a unit ("6.5 €", "2.5 %")
_UNIT = re.compile(r"^\s*(?:€|%|euro\b|eur\b|kg\b|mq\b|m2\b|anni\b|mesi\b|giorni\b)", re.I)


def not_a_clause(number: str, rest: str) -> bool:
    """A number shaped like an amount or a decimal, not a clause: "50.000", "2.05", "6.5 €"."""
    parts = number.split(".")[1:]
    return any(len(x) >= 3 or (len(x) > 1 and x.startswith("0")) for x in parts) or bool(_UNIT.match(rest))


def next_clause(prev: tuple, cur: tuple) -> bool:
    """cur follows prev: first child (1.2 -> 1.2.1), next sibling (1.2 -> 1.3) or the next sibling of an
    ancestor, possibly followed by first children (1.22 -> 2.1, 5.9.2 -> 6.1)."""
    for k in range(len(prev), 0, -1):
        head = prev[:k - 1] + (prev[k - 1] + 1,)
        if cur[:k] == head and all(x == 1 for x in cur[k:]):
            return True
    return cur[:len(prev)] == prev and all(x == 1 for x in cur[len(prev):]) and len(cur) > len(prev)
