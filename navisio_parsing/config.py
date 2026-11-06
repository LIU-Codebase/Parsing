"""Load common rules and merge a carrier-specific file on top."""
from __future__ import annotations

import copy
from pathlib import Path

import yaml

CONFIG_DIR = Path(__file__).resolve().parent.parent / "config"


def _merge(base, extra):
    for k, v in (extra or {}).items():
        if isinstance(v, dict) and isinstance(base.get(k), dict):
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
        cfg = _merge(copy.deepcopy(cfg), yaml.safe_load(text) or {})
        # rough effort measure: non-empty, non-comment lines in the carrier file
        cfg["_carrier_lines"] = sum(1 for l in text.splitlines()
                                    if l.strip() and not l.strip().startswith("#"))
    return cfg
