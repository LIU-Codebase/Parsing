"""Segment the JSON of navisio_parsing with a product profile.

    python segment_parsed.py parsed.json --profile profiles/<product>.yaml -o out/segments.json [--retrieval-output out/chunks.json]

Writes segments.json, segments_audit.json (every parser block in exactly one segment), segments_outline.txt and,
optionally, retrieval chunks. No PDF reading and no insurer-specific patterns here: they are in the profile.
"""
import argparse
import collections
import json
import re
from pathlib import Path

import yaml

from segment_rules import LONG_CHARS, ROLES, RULE_KEYS, add_flags, segment

PROFILE_KEYS = {"doc_id", "document", "match", "rules", "long_chars", "pre_note", "suspect_heading_regex",
                "cross_reference_regex", "title_joiner", "text_heading_regex", "body_start_page",
                "glossary_from_parser", "glossary_closes"}


def load_parsed(path):
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    if not isinstance(data.get("blocks"), list) or not all(k in data for k in ("doc_id", "pages", "schema_version")):
        raise ValueError("Expected normalized navisio_parsing JSON")
    ids = set()
    for b in data["blocks"]:
        if not all(k in b for k in ("id", "type", "text", "prov")) or not b["prov"]:
            raise ValueError("Invalid parser block / missing provenance")
        if b["id"] in ids:
            raise ValueError(f"Duplicate parser block ID: {b['id']}")
        ids.add(b["id"])
    return data


def check_profile(cfg):
    """A profile with rules, known keys only (a typo is an error, not a silently ignored filter)."""
    if not isinstance(cfg, dict) or not cfg.get("rules"):
        raise ValueError("An explicit product profile with rules is required")
    if unknown := set(cfg) - PROFILE_KEYS:
        raise ValueError(f"Unknown profile keys: {sorted(unknown)}")
    for r in cfg["rules"]:
        if r.get("role") not in ROLES or not isinstance(r.get("level"), int) or r["level"] < 1:
            raise ValueError(f"Invalid rule: {r}")
        if unknown := set(r) - RULE_KEYS:
            raise ValueError(f"Rule {r.get('type')!r}: unknown keys {sorted(unknown)}")
        if "regex" in r:
            re.compile(r["regex"])
        if "depth" in r and not (isinstance(r["depth"], list) and all(isinstance(x, int) for x in r["depth"])):
            raise ValueError(f"Rule {r.get('type')!r}: depth is a list of numbers of parts, e.g. [2]")
    for k in ("pre_note", "suspect_heading_regex", "cross_reference_regex", "text_heading_regex"):
        if cfg.get(k):
            re.compile(cfg[k])
    return cfg


def config_from_path(path):
    return check_profile(yaml.safe_load(Path(path).read_text(encoding="utf-8")))


def adapt_blocks(data):
    """Parser blocks in reading order, whole, with all their provenance; headers/footers left out (audited)."""
    blocks, excluded = [], []
    for b in data["blocks"]:
        if b["type"] in ("page_header", "page_footer"):
            excluded.append(b["id"])
            continue
        prov, hint = b["prov"], b.get("heading_hint") or {}
        text = f"{b['key']}: {b['text']}" if b.get("key") else b["text"]   # key_value: the label is part of the text
        blocks.append(dict(block_id=b["id"], block_type=b["type"], text=text,
                           page=min(p["page"] for p in prov), bbox=prov[0]["bbox"], prov=prov,
                           marker=hint.get("marker"),
                           number_hint=str(hint["number"]) if hint.get("number") is not None else None,
                           term=b.get("term"), glossary=b.get("glossary"), rows=b.get("rows", []), values=b.get("values", []),
                           flags=b.get("flags", [])))
    return blocks, excluded


def segment_document(data, cfg):
    cfg = dict(cfg)
    cfg.setdefault("doc_id", data["doc_id"])
    cfg.setdefault("document", data["doc_id"])
    blocks, excluded = adapt_blocks(data)
    segments = add_flags(segment(blocks, cfg), cfg.get("long_chars", LONG_CHARS)) if blocks else []
    included = [bid for s in segments for bid in s["source_block_ids"] + s["heading_block_ids"]]
    missing = sorted({b["id"] for b in data["blocks"]} - set(included) - set(excluded))
    dup = sorted(k for k, v in collections.Counter(included).items() if v > 1)
    by_id = {s["id"]: s for s in segments}
    assert len(by_id) == len(segments)
    assert all(s["parent"] is None or s["parent"] in by_id for s in segments)
    if cfg.get("cross_reference_regex"):                     # found, not resolved
        for s in segments:
            s["cross_references"] = sorted({m.group(0) for m in re.finditer(cfg["cross_reference_regex"], s["text"])})
    audit = dict(doc_id=data["doc_id"], parsed_blocks=len(data["blocks"]), included_blocks=len(included),
                 excluded_header_footer_blocks=excluded, unassigned_block_ids=missing, duplicated_block_ids=dup,
                 segment_count=len(segments), segment_types=dict(collections.Counter(s["type"] for s in segments)),
                 review_segments=sum(bool(s["review"]) for s in segments),
                 complete_block_accounting=not missing and not dup,
                 note="Block accounting does not establish correct boundaries or PDF/table fidelity.")
    return segments, audit


def outline(segments):
    return "\n".join("  " * max(0, s["level"] - 1) + f"{s['label']} [{s['type']} p.{s['page']}]" for s in segments) + "\n"


def make_retrieval_chunks(segments, max_chars=1800):
    """Search units of at most max_chars, each pointing to its whole logical segment. Paragraphs are packed
    whole and split only when oversized; a table stays whole (flagged when longer than the budget)."""
    if max_chars < 200:
        raise ValueError("max_chars must be >= 200")
    output = []
    for seg in segments:
        content = seg.get("retrieval_text", "").strip()
        if not content:
            continue
        if seg["type"] == "table":
            parts = [content]
        else:
            units = []
            for para in (x.strip() for x in content.split("\n\n") if x.strip()):
                while len(para) > max_chars:
                    cut = para.rfind(" ", 0, max_chars)
                    cut = cut if cut > max_chars // 2 else max_chars
                    units.append(para[:cut].strip())
                    para = para[cut:].strip()
                if para:
                    units.append(para)
            parts, current = [], ""
            for unit in units:
                if current and len(current) + len(unit) + 2 > max_chars:
                    parts.append(current)
                    current = ""
                current = current + "\n\n" + unit if current else unit
            if current:
                parts.append(current)
        for i, piece in enumerate(parts, 1):
            output.append({"chunk_id": f"{seg['id']}::chunk:{i:03d}", "logical_segment_id": seg["id"],
                           "doc_id": seg["doc_id"], "type": seg["type"], "heading_path": seg["path"], "text": piece,
                           "pages": seg["pages"], "source_block_ids": seg["source_block_ids"],
                           "oversized_table": seg["type"] == "table" and len(piece) > max_chars})
    return output


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("parsed_json", type=Path)
    ap.add_argument("--profile", required=True)
    ap.add_argument("-o", "--output", type=Path, required=True)
    ap.add_argument("--retrieval-output", type=Path)
    ap.add_argument("--retrieval-max-chars", type=int, default=1800)
    args = ap.parse_args()
    segs, audit = segment_document(load_parsed(args.parsed_json), config_from_path(args.profile))
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(segs, ensure_ascii=False, indent=2), encoding="utf-8")
    args.output.with_name(args.output.stem + "_audit.json").write_text(json.dumps(audit, ensure_ascii=False, indent=2),
                                                                      encoding="utf-8")
    args.output.with_name(args.output.stem + "_outline.txt").write_text(outline(segs), encoding="utf-8")
    if args.retrieval_output:
        args.retrieval_output.parent.mkdir(parents=True, exist_ok=True)
        args.retrieval_output.write_text(json.dumps(make_retrieval_chunks(segs, args.retrieval_max_chars),
                                                    ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(audit, ensure_ascii=False, indent=2))
    if not audit["complete_block_accounting"]:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
