"""Rule-based hierarchical segmentation of the parser's JSON blocks (pipeline step 02).

One shared engine, one profile per product (WP2):
  - read the parser blocks in reading order (type, text, page, position)
  - detect headings with the profile rules (first match wins: regex, block type, parser heading marker, pages)
  - build the hierarchy part > group > article > clause with a stack (a heading's parent is the nearest
    heading of a lower level; clauses can prefer the article with their number prefix)
  - one segment per heading with its own text; tables, glossary definitions and index entries are child segments
  - flag doubts (unknown headings, possible embedded headings, long or empty segments, numbering gaps)
A new product = a new profile (profiles/_template.yaml); this code does not change.
"""
import collections
import re

ROLES = ("part", "group", "article", "clause")
RULE_KEYS = {"type", "role", "level", "regex", "block_types", "markers", "depth", "min_page", "max_page",
             "number_from_hint", "parent_by_number", "number_separator", "title_continuation"}
LONG_CHARS = 5000


def number_depth(number):
    """Parts of a heading number: "2" -> 1, "2.4.1" -> 3, "3-2" -> 2 (None without a number)."""
    return len(re.split(r"[.\-/]", str(number).strip(". "))) if number else None


def classify(block, rules):
    """(rule, number, title) if the block is a heading, else None. First matching rule wins."""
    for r in rules:
        if block["block_type"] not in r.get("block_types", ["heading"]):
            continue
        if block["page"] < r.get("min_page", 1) or block["page"] > r.get("max_page", float("inf")):
            continue
        if "markers" in r and block.get("marker") not in r["markers"]:
            continue
        if "depth" in r and number_depth(block.get("number_hint")) not in r["depth"]:
            continue
        if "regex" in r:
            m = re.match(r["regex"], " ".join(block["text"].split()))
            if not m:
                continue
            num = m.group(1) if m.lastindex else block.get("number_hint") if r.get("number_from_hint") else None
            if num:
                num = re.sub(r"\.{2,}", ".", num)                 # typo "4..1" -> "4.1"
            title = m.group(2) if m.lastindex and m.lastindex >= 2 else None
            return r, num, title
        return r, block.get("number_hint") if r.get("number_from_hint") else None, block["text"]
    return None


def segment(blocks, P):
    """Segments of the blocks with profile P (doc_id, document, rules, optional pre_note, suspect_heading_regex,
    text_heading_regex, body_start_page, glossary_from_parser and glossary_closes)."""
    rules = P["rules"]
    segs, stack, sec = [], {}, 0
    cur, i = None, 0
    number_index = {}
    used_ids = set()

    def create(r, sid, label, num, heads, parent, note=None):
        base, n = sid, 2
        while sid in used_ids:                                    # numbering may restart within a policy
            sid = f"{base}~{n}"
            n += 1
        used_ids.add(sid)
        obj = dict(id=sid, type=r["type"], role=r["role"], section_index=sec,
                   level=r["level"], parent=parent, number=num, label=label.strip(),
                   note=" ".join(x["text"] for x in (note or [])), review=[],
                   _heads=heads, _blocks=[], _notes=note or [])
        segs.append(obj)
        return obj

    def take_pre_note():
        """Note blocks at the end of the current segment that belong to the next one."""
        note = []
        if P.get("pre_note") and cur is not None:
            while cur["_blocks"] and re.match(P["pre_note"], cur["_blocks"][-1]["text"]):
                note.insert(0, cur["_blocks"].pop())
        return note

    def body_heading(b):
        """A heading block that is not a heading to review: front matter before the conditions (body_start_page)
        or body text the parser marked as a heading (text_heading_regex: lead-in lines, list items)."""
        return b["page"] < P.get("body_start_page", 1) or bool(
            P.get("text_heading_regex") and re.search(P["text_heading_regex"], " ".join(b["text"].split())))

    def preamble(b):
        nonlocal cur
        if cur is None or (cur["type"] == "preamble" and cur["_blocks"] and cur["_blocks"][0]["page"] != b["page"]):
            cur = create(dict(type="preamble", role="group", level=1), f"preamble_{b['block_id']}",
                         f"Unclassified/front matter — page {b['page']}", None, [], None)
        return cur

    while i < len(blocks):
        b, h = blocks[i], classify(blocks[i], rules)
        if h is None:
            if b["block_type"] == "table":                        # a child, not a change of the active clause
                owner = preamble(b)
                t = create(dict(type="table", role="table", level=owner["level"] + 1),
                           f"table_{b['block_id']}", f"Table {b['block_id']}", None, [], owner["id"])
                t["_blocks"].append(b)
                t["rows"] = b.get("rows", [])
            elif b["block_type"] == "toc_entry":                  # an index: a child kept out of the search text
                owner = preamble(b)
                toc = segs[-1] if segs[-1]["type"] == "toc" and segs[-1]["parent"] == owner["id"] else None
                if toc is None:
                    toc = create(dict(type="toc", role="toc", level=owner["level"] + 1),
                                 f"toc_{b['block_id']}", f"Index — page {b['page']}", None, [], owner["id"])
                toc["_blocks"].append(b)
            elif b["block_type"] == "definition":                 # kept apart, with the parser's exact term
                owner = next((s for s in reversed(segs) if s["id"] in stack.values() and s["type"] == "glossary"), None)
                if owner is None and P.get("glossary_closes") and b.get("glossary"):
                    # a glossary closed by a heading inside it (glossary_closes): its definitions go back to it
                    owner = next((s for s in segs if s["type"] == "glossary" and s["label"] == b["glossary"].strip()), None)
                if owner is None and P.get("glossary_from_parser") and b.get("glossary"):
                    # no glossary heading recognised: the glossary the parser assigned the definition to
                    owner = create(dict(type="glossary", role="part", level=1), f"glossary_{b['block_id']}",
                                   b["glossary"], None, [], None)
                    stack.clear()
                    stack[1] = owner["id"]
                parent = owner["id"] if owner else (cur["parent"] if cur and cur["type"] == "definition"
                                                    else (cur["id"] if cur and cur["type"] != "preamble" else None))
                plevel = next((s["level"] for s in segs if s["id"] == parent), 0)
                note = take_pre_note()
                cur = create(dict(type="definition", role="definition", level=plevel + 1), f"definition_{b['block_id']}",
                             b.get("term") or f"Definition {b['block_id']}", None, [], parent, note)
                cur["term"] = b.get("term")
                if not owner:
                    cur["review"].append(dict(text="Definition outside configured glossary; verify parser classification",
                                              page=b["page"]))
                cur["_blocks"].append(b)
            else:
                target = preamble(b)
                target["_blocks"].append(b)
                if P.get("suspect_heading_regex") and b["block_type"] != "heading" and \
                        re.search(P["suspect_heading_regex"], b["text"]):
                    target["review"].append(dict(text="Possible embedded heading; check parser block",
                                                 page=b["page"], block_id=b["block_id"]))
                if b["block_type"] == "heading" and not body_heading(b):   # a heading no rule recognises
                    target["review"].append(dict(text=b["text"], page=b["page"], block_id=b["block_id"]))
            i += 1
            continue
        r, num, title = h
        lv, heads = r["level"], [b]
        if r.get("title_continuation"):                           # a title split over the next block(s)
            spec = r["title_continuation"]
            j = i + 1
            for _ in range(spec.get("max_blocks", 1)):
                if j >= len(blocks):
                    break
                nxt = blocks[j]
                if nxt["page"] != b["page"] or nxt["block_type"] not in spec.get("block_types", ["heading"]):
                    break
                if "markers" in spec and nxt.get("marker") not in spec["markers"]:
                    break
                if spec.get("regex") and not re.match(spec["regex"], nxt["text"]):
                    break
                if spec.get("heading_regex") and not re.search(spec["heading_regex"], heads[-1]["text"]):
                    break
                hit = classify(nxt, rules)                         # another heading ends the title, unless
                if hit is not None and hit[0]["type"] not in spec.get("over_types", ()):   # over_types allows it
                    break
                heads.append(nxt)
                title = (title or "") + " " + nxt["text"]
                j += 1
            i = j - 1
        if r["role"] == "part":
            sec += 1
            number_index = {}
        elif r["type"] in P.get("glossary_closes", ()):          # the conditions after a glossary are not in it
            for k in [k for k, v in stack.items() if next(s for s in segs if s["id"] == v)["type"] == "glossary"]:
                del stack[k]
        sid = f"{r['type']}_{num or b['block_id']}_{b['block_id']}"
        label = b["text"] + (P.get("title_joiner", " - ") + " ".join(x["text"] for x in heads[1:]) if len(heads) > 1 else "")
        lower = [k for k in stack if k < lv]
        parent = stack[max(lower)] if lower else None
        if r.get("parent_by_number") and num:
            sep = r.get("number_separator", ".")
            if sep in num:
                parent = number_index.get(num.rsplit(sep, 1)[0], parent)
        note = take_pre_note()
        cur = create(r, sid, (label or b["text"]).strip(), num, heads, parent, note)
        stack[lv] = cur["id"]
        for k in [k for k in stack if k > lv]:
            del stack[k]
        if r["role"] in ("part", "group"):                        # number prefixes match inside the active group
            number_index = {}
        if num and r["role"] in ("article", "clause"):
            number_index[num] = cur["id"]
        i += 1

    labels = {s["id"]: s["label"] for s in segs}
    parent_of = {s["id"]: s["parent"] for s in segs}
    for s in segs:
        body, heads, notes = s.pop("_blocks"), s.pop("_heads"), s.pop("_notes")
        allv = notes + heads + body
        chain, p = [s["label"]], s["parent"]
        while p:
            chain.insert(0, labels[p])
            p = parent_of[p]
        prov = [(x["block_id"], q) for x in allv for q in x["prov"]]
        pages = sorted({q["page"] for _, q in prov})
        page = pages[0] if pages else None
        boxes = [q["bbox"] for _, q in prov if q["page"] == page]
        bbox = [min(b[0] for b in boxes), min(b[1] for b in boxes), max(b[2] for b in boxes), max(b[3] for b in boxes)] \
            if boxes else None
        text = "\n\n".join(x["text"] for x in notes + body if x["text"])
        s.update(text=text, pages=pages, page=page, page_end=pages[-1] if pages else None, bbox=bbox,
                 source_block_ids=[x["block_id"] for x in notes + body], heading_block_ids=[x["block_id"] for x in heads],
                 provenance=[dict(block_id=x["block_id"], prov=x["prov"]) for x in allv],
                 values=[dict(block_id=x["block_id"], **v) for x in notes + body for v in x.get("values", [])],
                 parser_flags=sorted({f for x in allv for f in x.get("flags", [])}), doc_id=P.get("doc_id"),
                 retrieval_text="\n".join(" | ".join(map(str, row)) for row in s.get("rows", [])) if s["type"] == "table"
                 else "" if s["type"] == "toc" else text)
        if s["type"] == "table" and not s.get("rows"):
            s["review"].append(dict(text="No table rows", page=page))
        s.update(document=P["document"], path=" > ".join(chain), method="rules_json",
                 flags=["needs_review"] if s["review"] else [])
        s["id"] = f"{P['doc_id']}_{s['id']}"
        s["parent"] = f"{P['doc_id']}_{s['parent']}" if s["parent"] else None
    return segs


def add_flags(segs, long_chars=LONG_CHARS):
    """long_segment, empty_leaf and numbering_gap_after_<n> (articles/clauses whose number skips one)."""
    kids, last = collections.Counter(s["parent"] for s in segs), {}
    for s in segs:
        if len(s.get("retrieval_text", s["text"])) > long_chars:
            s["flags"].append("long_segment")
        if not s.get("retrieval_text", s["text"]) and not kids[s["id"]] and s["type"] != "toc":
            s["flags"].append("empty_leaf")
        if s["type"] in ("article", "clause") and s["number"]:
            *head, n = s["number"].split(".")
            if not n.isdigit():
                continue
            key, n = (s["type"], s["section_index"], ".".join(head)), int(n)
            if n > 99:
                continue
            if key in last and n != last[key] + 1:
                s["flags"].append(f"numbering_gap_after_{last[key]}")
            last[key] = n
    return segs
