"""Findings of the memory that recur, proposed for approval (never written into code/config by themselves).

    .venv/bin/python code/tools/promote.py carriers --memory output/runs/<NN>/memory [--min-products 2]
    .venv/bin/python code/tools/promote.py common   --memory output/runs/<NN>/memory [--min-insurers 3]

Every profile of the memory holds the version of the rules that won on its document (process.py, step 8). A version
is split into items: a scalar setting with its value, or one entry of a list (a margin pattern, an end marker ...).

  carriers  an item that won on at least --min-products products of one insurer goes into
            output/proposals/carriers/<insurer>.yaml, a carrier file with its meta block, checked like any carrier file
  common    an item that won on documents of at least --min-insurers insurers goes into output/proposals/common.yaml,
            a fragment to measure on both sets before merging it into common.yaml by hand:
            benchmark.py --set unseen ... --extra-rules output/proposals/common.yaml

Next to each proposal, <name>.evidence.json lists for each item the documents where it won and their gains.
Profiles in state failed, or with no overrides, are left out.
"""
import argparse
import json
import sys
from collections import defaultdict
from datetime import date
from pathlib import Path

import yaml

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from navisio_parsing.carrier_check import check_carrier, check_overrides  # noqa: E402
from navisio_parsing.config import load_config  # noqa: E402
from navisio_parsing.paths import OUTPUT  # noqa: E402
from navisio_parsing.profiles import Memory  # noqa: E402


def items(overrides: dict, path=()) -> list[tuple[tuple, str]]:
    """(path, value as JSON) for every scalar and every list entry; a list replaced with "key!" is one item."""
    out = []
    for k, v in overrides.items():
        p = path + (k,)
        if isinstance(v, dict):
            out += items(v, p)
        elif isinstance(v, list) and not str(k).endswith("!"):
            out += [(p + ("[]",), json.dumps(x, sort_keys=True, ensure_ascii=False)) for x in v]
        else:
            out.append((p, json.dumps(v, sort_keys=True, ensure_ascii=False)))
    return out


def build(chosen: list[tuple[tuple, str]]) -> dict:
    """The fragment back from its items (two values of one scalar: the most frequent, i.e. the first given)."""
    out: dict = {}
    for path, value in chosen:
        v = json.loads(value)
        d = out
        if path[-1] == "[]":
            for k in path[:-2]:
                d = d.setdefault(k, {})
            lst = d.setdefault(path[-2], [])
            if v not in lst:
                lst.append(v)
        else:
            for k in path[:-1]:
                d = d.setdefault(k, {})
            d.setdefault(path[-1], v)
    return out


def collect(memory: Path) -> dict:
    """item -> list of (doc_id, insurer, gain) of the profiles whose winning version holds it; items that
    common.yaml already has (the same value, or the same list entry) are left out."""
    have = set(items(load_config()))
    found = defaultdict(list)
    for p in Memory(memory).profiles.values():
        if not p.get("overrides") or p.get("state") == "failed":
            continue
        for it in set(items(p["overrides"])) - have:
            found[it].append((p["doc_id"], p.get("insurer"), p.get("gain")))
    return found


def _write(out: Path, data: dict, evidence: list, header: str):
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(header + yaml.safe_dump(data, allow_unicode=True, sort_keys=False, width=120), encoding="utf-8")
    ev = out.with_suffix(".evidence.json")
    ev.write_text(json.dumps(evidence, ensure_ascii=False, indent=1), encoding="utf-8")


def _evidence(chosen, found):
    return [{"setting": ".".join(k for k in path if k != "[]"), "value": json.loads(v),
             "documents": [{"doc_id": d, "insurer": i, "gain": g} for d, i, g in found[(path, v)]]}
            for path, v in chosen]


def carriers(found: dict, min_products: int, out_dir: Path) -> list[Path]:
    by_insurer = defaultdict(lambda: defaultdict(set))
    for it, docs in found.items():
        for d, ins, _ in docs:
            if ins:
                by_insurer[ins][it].add(d)
    written = []
    for ins, its in sorted(by_insurer.items()):
        chosen = sorted((it for it, ds in its.items() if len(ds) >= min_products), key=lambda it: -len(its[it]))
        if not chosen:
            continue
        docs = sorted({d for it in chosen for d in its[it]})
        data = {"meta": {"name": ins, "products": docs, "documents": docs, "text_layer": True,
                         "onboarded": date.today().isoformat(), "effort_minutes": 0,
                         "notes": f"proposed by promote.py: settings that won on at least {min_products} products"},
                **build(chosen)}
        path = out_dir / "carriers" / f"{ins}.yaml"
        _write(path, data, _evidence(chosen, {it: [x for x in found[it] if x[1] == ins] for it in chosen}),
               f"# Proposal for config/carriers/{ins}.yaml: check, measure, then copy by hand.\n")
        errors, warnings = check_carrier(path)
        print(f"{path}: {len(chosen)} settings from {len(docs)} products"
              + (f"; ERRORS {errors}" if errors else "") + (f"; warnings {warnings}" if warnings else ""))
        written.append(path)
    return written


def common(found: dict, min_insurers: int, out_dir: Path) -> Path | None:
    n_ins = {it: len({i for _, i, _ in docs if i}) for it, docs in found.items()}
    chosen = sorted((it for it, n in n_ins.items() if n >= min_insurers), key=lambda it: -n_ins[it])
    if not chosen:
        print(f"no setting won on documents of {min_insurers} insurers")
        return None
    path = out_dir / "common.yaml"
    data = build(chosen)
    _write(path, data, _evidence(chosen, found),
           f"# Proposal for common.yaml: settings that won on documents of at least {min_insurers} insurers.\n"
           "# Measure it with benchmark.py --extra-rules on both sets, then merge it by hand.\n")
    errors, warnings = check_overrides(data)
    print(f"{path}: {len(chosen)} settings" + (f"; ERRORS {errors}" if errors else "")
          + (f"; warnings {warnings}" if warnings else ""))
    return path


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("what", choices=["carriers", "common"])
    ap.add_argument("--memory", type=Path, required=True)
    ap.add_argument("--out", type=Path, default=OUTPUT / "proposals")
    ap.add_argument("--min-products", type=int, default=2)
    ap.add_argument("--min-insurers", type=int, default=3)
    a = ap.parse_args()
    found = collect(a.memory)
    if a.what == "carriers":
        carriers(found, a.min_products, a.out)
    else:
        common(found, a.min_insurers, a.out)


if __name__ == "__main__":
    main()
