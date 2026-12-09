"""Check a carrier file against the standard structure (config/carriers/_template.yaml) and common.yaml.

Errors make the file unusable or silently ineffective (typo in a key, wrong type, regex that does not compile,
entry pattern without a `term` group); warnings are legal but suspicious (entry repeated from common.yaml,
unknown heading marker, missing optional metadata).
"""
from __future__ import annotations

import re
from pathlib import Path

import yaml

from .config import CONFIG_DIR

META_REQUIRED = ["name", "products", "documents", "text_layer", "onboarded"]
META_OPTIONAL = ["effort_minutes", "notes"]
REGEX_LISTS = [("margin_patterns",), ("boilerplate_patterns",), ("definitions", "section_patterns"),
               ("definitions", "end_patterns"), ("definitions", "entry_patterns")]


def _kind(v):
    if isinstance(v, bool):
        return "bool"
    if isinstance(v, (int, float)):
        return "number"
    return type(v).__name__


def _walk(extra, base, path, errors):
    """Every key of the carrier file must exist in common.yaml with the same kind of value."""
    for k, v in extra.items():
        where = ".".join(path + [k])
        if k not in base:
            errors.append(f"unknown key '{where}' (not in common.yaml: typo?)")
            continue
        mode_switch = isinstance(v, bool) and isinstance(base[k], str)     # a mode ("auto", "bbox") also takes on/off
        if base[k] is not None and v is not None and _kind(v) != _kind(base[k]) and not mode_switch:
            errors.append(f"'{where}' is a {_kind(v)}, common.yaml has a {_kind(base[k])}")
        elif isinstance(v, dict) and isinstance(base[k], dict):
            _walk(v, base[k], path + [k], errors)


def _get(d, keys):
    for k in keys:
        d = d.get(k) if isinstance(d, dict) else None
    return d


def _plain(d):
    """A fragment with the replace marks dropped ("end_markers!" -> "end_markers"), for the checks."""
    if not isinstance(d, dict):
        return d
    return {(k[:-1] if isinstance(k, str) and k.endswith("!") else k): _plain(v) for k, v in d.items()}


def check_overrides(data: dict, config_dir: str | Path | None = None) -> tuple[list[str], list[str]]:
    """The checks of a carrier file without its `meta` block: for a fragment of rules written by a model."""
    cdir = Path(config_dir) if config_dir else CONFIG_DIR
    common = yaml.safe_load((cdir / "common.yaml").read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        return ["not a mapping of settings"], []
    errors = []

    def marks(d, path):              # "!" replaces a list only: replacing a whole group would drop its other keys
        for k, v in d.items():
            if isinstance(k, str) and k.endswith("!") and not isinstance(v, list):
                errors.append(f"'{'.'.join(path + [k])}': '!' only replaces a list")
            elif isinstance(v, dict):
                marks(v, path + [k])
    marks(data, [])
    return _check_rules(_plain(data), common, errors, [])


def check_carrier(path: str | Path, config_dir: str | Path | None = None) -> tuple[list[str], list[str]]:
    cdir = Path(config_dir) if config_dir else CONFIG_DIR
    common = yaml.safe_load((cdir / "common.yaml").read_text(encoding="utf-8"))
    try:
        data = yaml.safe_load(Path(path).read_text(encoding="utf-8")) or {}
    except yaml.YAMLError as e:
        return [f"not valid YAML: {e}"], []
    errors, warnings = [], []

    meta = data.pop("meta", None)
    if not isinstance(meta, dict):
        errors.append("missing 'meta' block (see config/carriers/_template.yaml)")
    else:
        errors += [f"meta.{k} is missing" for k in META_REQUIRED if meta.get(k) in (None, "", [])]
        warnings += [f"meta.{k} is missing" for k in META_OPTIONAL if k not in meta]
        errors += [f"unknown key 'meta.{k}'" for k in meta if k not in META_REQUIRED + META_OPTIONAL]
        if meta.get("text_layer") is False and _get(data, ["docling", "ocr"]) is False:
            warnings.append("meta.text_layer is false but docling.ocr is false: scanned pages will be empty")

    return _check_rules(data, common, errors, warnings)


def _check_rules(data: dict, common: dict, errors: list, warnings: list) -> tuple[list[str], list[str]]:
    _walk(data, common, [], errors)

    for keys in REGEX_LISTS:
        for i, rx in enumerate(_get(data, keys) or []):
            where = f"{'.'.join(keys)}[{i}]"
            try:
                compiled = re.compile(rx)
            except (re.error, TypeError) as e:
                errors.append(f"{where}: regex does not compile ({e})")
                continue
            if keys[-1] == "entry_patterns" and "term" not in compiled.groupindex:
                errors.append(f"{where}: entry pattern needs a named group (?P<term>...)")
            if rx in (_get(common, keys) or []):
                warnings.append(f"{where}: already in common.yaml (lists are appended, so it runs twice)")

    markers = {h["marker"] for h in common.get("heading_patterns", [])}
    for i, h in enumerate(data.get("heading_patterns") or []):
        if not isinstance(h, dict) or "marker" not in h or "regex" not in h:
            errors.append(f"heading_patterns[{i}]: needs 'marker' and 'regex'")
            continue
        try:
            if re.compile(h["regex"]).groups < 1:
                errors.append(f"heading_patterns[{i}]: needs a group that captures the number")
        except re.error as e:
            errors.append(f"heading_patterns[{i}]: regex does not compile ({e})")
        if h["marker"] not in markers:
            warnings.append(f"heading_patterns[{i}]: new marker '{h['marker']}' (known: {sorted(markers)})")
        markers.add(h["marker"])
    for m in _get(data, ["definitions", "end_markers"]) or []:
        if m not in markers:
            errors.append(f"definitions.end_markers: '{m}' is not a heading marker ({sorted(markers)})")
    return errors, warnings
