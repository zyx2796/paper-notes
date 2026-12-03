#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""search_source.py - targeted, paging source reader over outline.json.

Lets a note-writing agent read the paper section by section instead of dumping
the whole text into context, with explicit truncation signals so nothing is
silently dropped:

  section OUTLINE --name "Results" [--max-chars 6000] [--start-anchor p5-b12]
  search  OUTLINE --q "limitation" [--regex] [--limit 10] [--role body]
  get     OUTLINE p2-b1 p4-b5 [--window 1]        # exact blocks + neighbours
  caps    OUTLINE                                  # figure/table captions
  acr     OUTLINE                                  # acronym table
  cues    OUTLINE                                  # limitation cues

Every response is JSON with `blocks[]` (anchor, page, section, text), and for
`section` reads also `truncated` + `next_anchor` so the caller can page through
long sections with --start-anchor.
"""
from __future__ import annotations

import argparse
import json
import re
import sys


def load(path: str) -> dict:
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def blocks_of(outline: dict) -> list:
    return outline.get("blocks") or []


def sec_blocks(outline: dict, sec_title: str) -> list:
    """Blocks of the best-matching section (title substring, case-insensitive)."""
    t = sec_title.strip().lower()
    secs = outline.get("sections") or []
    hit = None
    for s in secs:
        st = (s.get("title") or "").lower()
        if st == t:
            hit = s
            break
    if hit is None:
        for s in secs:
            st = (s.get("title") or "").lower()
            if t and (t in st or st in t):
                hit = s
                break
    if hit is None:
        return []
    ids = set(hit.get("blocks") or [])
    blks = [b for b in blocks_of(outline) if b["anchor"] in ids]
    blks.sort(key=lambda b: (b.get("page", 0), b.get("order") or 0))
    return blks


def pack(blks: list, max_chars: int, start_anchor: str | None) -> dict:
    if start_anchor:
        pos = next((i for i, b in enumerate(blks) if b["anchor"] == start_anchor), None)
        if pos is None:
            return {"error": f"start_anchor {start_anchor} not among these blocks", "blocks": []}
        blks = blks[pos:]
    used, out = 0, []
    for b in blks:
        n = len(b["text"]) + 1
        if used + n > max_chars and out:
            nxt = b["anchor"]
            return {
                "blocks": out, "truncated": True, "next_anchor": nxt,
                "hint": f"call again with --start-anchor {nxt} for the rest",
                "chars": used,
            }
        out.append({k: b[k] for k in ("anchor", "page", "role", "section", "text") if k in b})
        used += n
    return {"blocks": out, "truncated": False, "next_anchor": None, "chars": used}


def cmd_section(a) -> int:
    outline = load(a.outline)
    blks = sec_blocks(outline, a.name)
    if not blks:
        secs = [(s["id"], s.get("title")) for s in outline.get("sections") or []]
        print(json.dumps({"error": f"no section matching '{a.name}'",
                          "available_sections": [t for _, t in secs]}, ensure_ascii=False))
        return 1
    res = pack(blks, a.max_chars, a.start_anchor)
    res["section"] = a.name
    print(json.dumps(res, ensure_ascii=False, indent=1))
    return 0


def cmd_search(a) -> int:
    outline = load(a.outline)
    flags = re.I if not a.case_sensitive else 0
    if a.regex:
        try:
            pat = re.compile(a.q, flags)
        except re.error as exc:
            print(json.dumps({"error": f"bad regex: {exc}"}))
            return 1
        match = pat.search
    else:
        terms = [t for t in re.split(r"\s+", a.q.strip()) if t]

        def match(txt):
            best = None
            for t in terms:
                m = re.search(re.escape(t), txt, flags)
                if m is None:
                    return None
                if best is None or m.start() < best.start():
                    best = m
            return best
    hits = []
    for b in blocks_of(outline):
        if a.role and b.get("role") != a.role:
            continue
        if match(b.get("text") or ""):
            txt = b["text"]
            m = match(txt)
            st = max(0, m.start() - 80) if m else 0
            hits.append({"anchor": b["anchor"], "page": b["page"], "role": b.get("role"),
                         "section": b.get("section"), "excerpt": txt[st:m.end() + 120] if m else txt[:200]})
            if len(hits) >= a.limit:
                break
    print(json.dumps({"query": a.q, "hits": len(hits), "results": hits}, ensure_ascii=False, indent=1))
    return 0


def cmd_get(a) -> int:
    outline = load(a.outline)
    by_anchor = {b["anchor"]: b for b in blocks_of(outline)}
    ordered = sorted(blocks_of(outline), key=lambda b: (b.get("page", 0), b.get("order") or 0))
    out = []
    for anc in a.anchors:
        b = by_anchor.get(anc)
        if b is None:
            out.append({"anchor": anc, "error": "not found"})
            continue
        if a.window > 0:
            idx = ordered.index(b)
            ctx = ordered[max(0, idx - a.window):idx] + ordered[idx + 1:idx + 1 + a.window]
            out.append({k: b[k] for k in ("anchor", "page", "role", "section", "text") if k in b})
            for c in ctx:
                out.append({"anchor": c["anchor"], "page": c["page"], "role": "(context)",
                            "section": c.get("section"), "text": c["text"][:400]})
        else:
            out.append({k: b[k] for k in ("anchor", "page", "role", "section", "text") if k in b})
    print(json.dumps({"blocks": out}, ensure_ascii=False, indent=1))
    return 0


def cmd_caps(a) -> int:
    outline = load(a.outline)
    print(json.dumps({"captions": outline.get("captions") or [],
                      "tables": len(outline.get("tables") or [])}, ensure_ascii=False, indent=1))
    return 0


def cmd_acr(a) -> int:
    outline = load(a.outline)
    print(json.dumps({"acronyms": outline.get("acronyms") or []}, ensure_ascii=False, indent=1))
    return 0


def cmd_cues(a) -> int:
    outline = load(a.outline)
    print(json.dumps({"limitation_cues": outline.get("limitation_cues") or []}, ensure_ascii=False, indent=1))
    return 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)

    ps = sub.add_parser("section")
    ps.add_argument("outline"); ps.add_argument("--name", required=True)
    ps.add_argument("--max-chars", type=int, default=6000)
    ps.add_argument("--start-anchor", default=None)
    ps.set_defaults(fn=cmd_section)

    pq = sub.add_parser("search")
    pq.add_argument("outline"); pq.add_argument("--q", required=True)
    pq.add_argument("--regex", action="store_true")
    pq.add_argument("--case-sensitive", action="store_true")
    pq.add_argument("--limit", type=int, default=10)
    pq.add_argument("--role", default=None, help="filter by block role: body/heading/caption/table")
    pq.set_defaults(fn=cmd_search)

    pg = sub.add_parser("get")
    pg.add_argument("outline"); pg.add_argument("anchors", nargs="+")
    pg.add_argument("--window", type=int, default=0)
    pg.set_defaults(fn=cmd_get)

    pc = sub.add_parser("caps"); pc.add_argument("outline"); pc.set_defaults(fn=cmd_caps)
    pa = sub.add_parser("acr"); pa.add_argument("outline"); pa.set_defaults(fn=cmd_acr)
    pu = sub.add_parser("cues"); pu.add_argument("outline"); pu.set_defaults(fn=cmd_cues)

    a = ap.parse_args(argv)
    return a.fn(a)


if __name__ == "__main__":
    sys.exit(main())
