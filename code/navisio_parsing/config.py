"""Load common rules and merge a carrier-specific file on top."""
from __future__ import annotations

import copy
from pathlib import Path

import yaml

CONFIG_DIR = Path(__file__).resolve().parent.parent / "config"


def _merge(base, extra):
    """Lists are appended, scalars replaced; a key ending with "!" replaces whatever is there
    ("end_markers!": [section] drops the common list instead of adding to it)."""
    for k, v in (extra or {}).items():
        if isinstance(k, str) and k.endswith("!") and isinstance(v, list):
            base[k[:-1]] = v
        elif isinstance(v, dict) and isinstance(base.get(k), dict):
            _merge(base[k], v)
        elif isinstance(v, list) and isinstance(base.get(k), list):
            base[k] = base[k] + v          # lists are appended
        else:
            base[k] = v                    # scalars are replaced
    return base


def load_config(carrier: str | None = None, config_dir: str | Path | None = None) -> dict:
    cdir = Path(config_dir) if config_dir else CONFIG_DIR
    cfg = yaml.safe_load((cdir / "common.yaml").read_text(encoding="utf-8"))
    cfg["_carrier_lines"] = 0
    if carrier:
        path = cdir / "carriers" / f"{carrier}.yaml"
        if not path.exists():
            raise FileNotFoundError(f"No carrier config: {path}")
        text = path.read_text(encoding="utf-8")
        data = yaml.safe_load(text) or {}
        meta = data.pop("meta", None)          # descriptive only (see carriers/_template.yaml)
        cfg = _merge(copy.deepcopy(cfg), data)
        cfg["_meta"] = meta
        cfg["_carrier_lines"] = _rule_lines(text)
    return cfg


def _rule_lines(text: str) -> int:
    """Rough effort measure: non-empty, non-comment lines of the carrier file, the `meta` block excluded."""
    n, in_meta = 0, False
    for line in text.splitlines():
        s = line.strip()
        if not s or s.startswith("#"):
            continue
        if not line[0].isspace():              # a top-level key starts a new section
            in_meta = s.startswith("meta:")
        n += not in_meta
    return n
