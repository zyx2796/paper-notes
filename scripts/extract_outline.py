#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""extract_outline.py - deterministic paper skeleton extraction (zero model calls).

Turns a scientific paper (PDF / Markdown / plain text) into a JSON outline that
every later note-writing step anchors against:

  outline.json   blocks (anchor `pN-bM`, page, role, section, text), section tree,
                 figure/table captions, acronym table, limitation cues, quality flags
  reading_brief.md  compact human/agent briefing: sections in order, assets,
                 acronyms, limitation hints, suggested reading plan

Design notes
  * PDF path reuses the pdflens layout pipeline (column detection, reading-order
    repair, heading recovery, caption linking, scanned-page OCR, encrypted-PDF
    safe exit) with asset rendering disabled: notes need text structure, not PNGs.
  * MD/TXT path builds the same shape from ATX/setext headings so downstream
    tools never need to know which format they got.
  * Exit codes: 0 ok, 2 encrypted/unreadable input, 3 nothing usable extracted.

Usage:
    python3 extract_outline.py --probe
    python3 extract_outline.py paper.pdf  --out /app/work/outline
    python3 extract_outline.py paper.md   --out /app/work/outline
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import sys

if __package__ in (None, ""):
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    from pdflens import pipeline  # type: ignore
else:  # pragma: no cover
    from .pdflens import pipeline  # type: ignore

ENCRYPTED_EXIT = 2
EMPTY_EXIT = 3

# role values we keep in the outline; furniture (page numbers, running heads)
# and pure figure-label noise stay out of the anchor space
KEEP_ROLES = {"body", "heading", "caption", "table", "figure", "formula", "list"}

ACRONYM_RE = re.compile(
    r"\b([A-Z][A-Z0-9]{1,9})s?\s*\(\s*([A-Za-z][A-Za-z0-9\- /]{3,60}?)\s*\)"      # ACR (expansion)
    r"|([A-Za-z][A-Za-z0-9\- /]{3,60}?)\s*\(\s*([A-Z][A-Z0-9]{1,9})s?\s*\)"       # expansion (ACR)
)
LIMITATION_CUE_RE = re.compile(
    r"\b(limitation(?:s)?|caveat(?:s)?|drawback(?:s)?|shortcoming(?:s)?|future\s+work|"
    r"remain(?:s)?\s+(?:unclear|unknown|unexplored|to\s+be)|small\s+(?:sample|cohort)|"
    r"did\s+not\s+(?:evaluate|assess|test|examine|measure)|cannot\s+rule\s+out|"
    r"only\s+(?:tested|evaluated|trained)\s+(?:on|in|with)|restricted\s+to|"
    r"not\s+yet\s+(?:clear|known|evaluated)|we\s+acknowledge|one\s+limitation)\b", re.I)
NON_BODY_SECTIONS = {
    "references", "bibliography", "literature cited", "acknowledgements", "acknowledgments",
    "author contributions", "competing interests", "conflict of interest", "data availability",
    "code availability", "reporting summary", "supplementary information", "appendix",
    "keywords", "index terms",
    "参考文献", "致谢", "附录", "关键词",
}


def norm(s: str) -> str:
    return re.sub(r"\s+", " ", (s or "").lower()).strip()


# --------------------------------------------------------------------------
# probe
# --------------------------------------------------------------------------
def cmd_probe() -> int:
    info = {
        "python": sys.version.split()[0],
        "pymupdf": bool(getattr(pipeline.extract, "fitz", None)),
        "pdftotext": bool(shutil.which("pdftotext")),
        "tesseract": bool(shutil.which("tesseract")),
        "platform": sys.platform,
    }
    info["pdf_backend"] = "pymupdf" if info["pymupdf"] else ("pdftotext" if info["pdftotext"] else "NONE")
    print(json.dumps(info, indent=2))
    return 0


# --------------------------------------------------------------------------
# helpers
# --------------------------------------------------------------------------
def sha256_file(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


STOP_LEAD = {"on", "in", "of", "for", "the", "a", "an", "and", "to", "with", "at", "from", "over", "than"}


def _clean_expansion(full: str, acr: str) -> str | None:
    """Reject table-row fragments and reference-line debris posing as expansions."""
    words = full.split()
    while words and words[0].strip(",;:").lower() in ("a", "an", "the"):
        words = words[1:]
    if len(words) < 2 or len(full) > 70:
        return None
    if words[0].isupper():
        return None  # all-caps first word = table fragment ("BLEU Training Cost (FLOPs)")
    if words[0][:1].isupper() and words[0][1:].islower() and words[0].strip(",;:.").lower() not in STOP_LEAD:
        # real expansions start lowercase in prose ("scaled dot-product attention (SDA)");
        # an initial-capital phrase is usually a table row fragment
        return None
    alpha = [c for c in full if c.isalpha()]
    if alpha and sum(1 for c in alpha if c.islower()) / len(alpha) < 0.6:
        return None  # expansion should be mostly lowercase prose
    lead = words[0].strip(",;:").lower()
    if lead in STOP_LEAD:
        words = words[1:]
        if len(words) < 2:
            return None
    cleaned = " ".join(w.strip(",;:") for w in words)
    return cleaned if cleaned.lower() != acr.lower() else None


def collect_acronyms(blocks: list) -> list:
    """Acronym table from parenthesised expansions, most frequent expansion wins."""
    table: dict[str, dict] = {}
    for b in blocks:
        for m in ACRONYM_RE.finditer(b.get("text") or ""):
            if m.group(1):            # ACR (expansion)
                acr, full = m.group(1), m.group(2).strip()
            else:                     # expansion (ACR)
                acr, full = m.group(4), m.group(3).strip()
            full = _clean_expansion(full, acr)
            if not full:
                continue
            rec = table.setdefault(acr, {"acronym": acr, "expansion": full, "anchor": b["anchor"], "page": b["page"], "count": 0})
            rec["count"] += 1
    out = [v for v in table.values() if v["count"] >= 1]
    out.sort(key=lambda r: -r["count"])
    for r in out:
        r.pop("count", None)
    return out[:40]


def collect_limitation_cues(blocks: list, sec_title_by_id: dict) -> list:
    hits = []
    for b in blocks:
        txt = b.get("text") or ""
        if b.get("role") == "heading" or len(txt) < 40:
            continue
        for m in LIMITATION_CUE_RE.finditer(txt):
            start = max(0, m.start() - 60)
            hits.append({
                "anchor": b["anchor"],
                "page": b["page"],
                "section": sec_title_by_id.get(b.get("section") or "", ""),
                "cue": m.group(0),
                "context": txt[start:m.end() + 90].strip(),
            })
            break
    return hits[:25]


def section_titles(sections: list) -> dict:
    return {s["id"]: s.get("title") or "" for s in sections}


def brief_md(meta: dict, outline: dict) -> str:
    lines = [
        f"# Reading brief: {meta.get('title') or meta.get('source', 'untitled')}",
        "",
        f"- source: `{meta.get('source', '')}`  pages: {meta.get('pages', '?')}",
        f"- blocks kept: {len(outline['blocks'])}  sections: {len(outline['sections'])}",
        f"- captions: {len(outline['captions'])}  acronyms: {len(outline['acronyms'])}  limitation cues: {len(outline['limitation_cues'])}",
        "",
        "## Sections in original order",
        "",
    ]
    for s in outline["sections"]:
        base = norm(s.get("title") or "")
        flag = " (non-body)" if base in NON_BODY_SECTIONS else ""
        lines.append(f"- [{s['id']}] p{s['page']} L{s['level']}: {s.get('title', '')}{flag} — blocks {s['n_blocks']}")
    if outline["acronyms"]:
        lines += ["", "## Acronyms", ""]
        lines += [f"- **{a['acronym']}** = {a['expansion']} (`{a['anchor']}`)" for a in outline["acronyms"]]
    if outline["limitation_cues"]:
        lines += ["", "## Limitation cues (verify before citing)", ""]
        lines += [f"- `{c['anchor']}` ({c['section']}): …{c['context']}…" for c in outline["limitation_cues"][:12]]
    if outline.get("quality", {}).get("warnings"):
        lines += ["", "## Extraction warnings", ""]
        lines += [f"- {w}" for w in outline["quality"]["warnings"][:15]]
    lines += [
        "",
        "## Suggested reading plan",
        "",
        "1. Read Abstract block(s), then Introduction — record research_question here.",
        "2. Methods/conditions: capture data, cohort, hyper-parameters, preconditions verbatim.",
        "3. Results: numbers must be copied from blocks, never recomputed.",
        "4. Discussion/Conclusion + limitation cues above for limitations/conditions.",
        "",
    ]
    return "\n".join(lines)


# --------------------------------------------------------------------------
# PDF path
# --------------------------------------------------------------------------
def outline_from_pdf(pdf_path: str, out_dir: str, max_pages: int | None) -> tuple[dict, dict, list]:
    model = pipeline.run(pdf_path, out_dir, opts={"render_assets": False, "max_pages": max_pages or 0})
    sections = model.get("sections") or []
    sec_title = section_titles(sections)
    sec_by_id = {s["id"]: s for s in sections}

    blocks_out = []
    captions = []
    for b in model.get("blocks") or []:
        role = b.get("role") or "body"
        if role == "furniture":
            continue
        text = (b.get("text") or "").strip()
        if not text:
            continue
        blk = {
            "anchor": b["id"],
            "page": b["page"],
            "order": b.get("global_order"),
            "role": role,
            "level": b.get("level"),
            "section": sec_title.get(b.get("section") or "", "") if b.get("section") else "",
            "section_id": b.get("section"),
            "bbox": [round(x, 1) for x in (b.get("bbox") or [])],
            "text": text,
        }
        if blk["role"] == "caption":
            captions.append({"anchor": blk["anchor"], "page": blk["page"], "text": text})
        blocks_out.append(blk)

    sections_out = []
    for s in sections:
        sections_out.append({
            "id": s["id"],
            "level": s.get("level"),
            "number": s.get("number"),
            "title": s.get("title") or "",
            "page": s.get("page"),
            "parent": s.get("parent"),
            "n_blocks": s.get("n_blocks", 0),
            "blocks": s.get("blocks") or [],
        })

    meta = {
        "source": os.path.basename(pdf_path),
        "sha256": model.get("sha256"),
        "pages": model.get("n_pages"),
        "total_pages": model.get("total_pages"),
        "title": (model.get("metadata") or {}).get("title") or "",
        "authors": (model.get("metadata") or {}).get("authors") or [],
        "backend": "pymupdf+pdflens",
    }
    quality = {
        "scanned_pages": model.get("scanned_pages") or [],
        "page_cap_applied": model.get("page_cap_applied", False),
        "open_notes": model.get("open_notes") or [],
        "warnings": [],
    }
    if model.get("page_cap_applied"):
        quality["warnings"].append(f"only first {model.get('n_pages')} of {model.get('total_pages')} pages parsed (max_pages cap)")
    for p in quality["scanned_pages"]:
        quality["warnings"].append(f"page {p} has no usable text layer; OCR used, verify quotes against page image")
    for n in quality["open_notes"]:
        quality["warnings"].append(str(n))
    return {"meta": meta, "blocks": blocks_out, "sections": sections_out,
            "captions": captions, "tables": model.get("tables") or [], "quality": quality}, model, log_free(model)


def log_free(model: dict) -> list:
    return model.get("log") or []


# --------------------------------------------------------------------------
# MD / TXT path
# --------------------------------------------------------------------------
MD_HEAD_RE = re.compile(r"^(#{1,6})\s+(\S.*)$")
SETEXT_UNDER = re.compile(r"^(={2,}|-{3,})\s*$")


def outline_from_text(path: str) -> dict:
    raw = open(path, encoding="utf-8", errors="replace").read()
    lines = raw.splitlines()
    blocks, sections = [], []
    cur_sec = None
    buf: list[str] = []

    def flush():
        nonlocal buf
        text = re.sub(r"\s+", " ", " ".join(buf)).strip()
        buf = []
        if not text:
            return
        blocks.append({
            "anchor": f"p1-b{len(blocks) + 1:02d}",
            "page": 1,
            "order": len(blocks),
            "role": "body",
            "section": cur_sec["title"] if cur_sec else "",
            "section_id": cur_sec["id"] if cur_sec else None,
            "text": text,
        })
        if cur_sec is not None:
            cur_sec["blocks"].append(blocks[-1]["anchor"])

    i = 0
    while i < len(lines):
        ln = lines[i]
        m = MD_HEAD_RE.match(ln)
        setext = bool(i + 1 < len(lines) and SETEXT_UNDER.match(lines[i + 1] or "")) and ln.strip() and not MD_HEAD_RE.match(ln)
        if m or setext:
            flush()
            level = len(m.group(1)) if m else (1 if (lines[i + 1] or "").startswith("=") else 2)
            title = (m.group(2) if m else ln).strip()
            sec = {
                "id": f"sec-{len(sections) + 1}",
                "level": level,
                "number": None,
                "title": title,
                "page": 1,
                "parent": None,
                "n_blocks": 0,
                "blocks": [],
            }
            if sections:
                for prev in reversed(sections):
                    if prev["level"] < level:
                        sec["parent"] = prev["id"]
                        break
            sections.append(sec)
            cur_sec = sec
            i += 2 if setext else 1
            continue
        if ln.strip():
            buf.append(ln.strip())
        else:
            flush()
        i += 1
    flush()

    for s in sections:
        s["n_blocks"] = len(s["blocks"])
    sec_title = section_titles(sections)
    for b in blocks:
        if b.get("section_id"):
            b["section"] = sec_title.get(b["section_id"], "")
    meta = {"source": os.path.basename(path), "sha256": None, "pages": 1,
            "total_pages": 1, "title": sections[0]["title"] if sections else "", "authors": [],
            "backend": "markdown/plain-text"}
    quality = {"scanned_pages": [], "page_cap_applied": False, "open_notes": [], "warnings": []}
    if not sections:
        quality["warnings"].append("no headings found; whole document is one section-less block flow")
    return {"meta": meta, "blocks": blocks, "sections": sections,
            "captions": [], "tables": [], "quality": quality}, None


# --------------------------------------------------------------------------
# main
# --------------------------------------------------------------------------
def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("input", nargs="?", help="paper file: .pdf / .md / .txt")
    ap.add_argument("--out", default="outline", help="output directory (default ./outline)")
    ap.add_argument("--probe", action="store_true", help="print environment probe and exit")
    ap.add_argument("--max-pages", type=int, default=None, help="cap parsed pages (0/None = all)")
    a = ap.parse_args(argv)

    if a.probe or not a.input:
        return cmd_probe()

    src = os.path.abspath(a.input)
    if not os.path.exists(src):
        print(json.dumps({"status": "failed", "reason": f"input not found: {src}"}))
        return ENCRYPTED_EXIT
    os.makedirs(a.out, exist_ok=True)
    ext = os.path.splitext(src)[1].lower()

    if ext == ".pdf":
        if not getattr(pipeline.extract, "fitz", None) and not shutil.which("pdftotext"):
            print(json.dumps({"status": "failed", "reason": "no PDF backend: install pymupdf or poppler-utils"}))
            return ENCRYPTED_EXIT
        try:
            outline, _model, _log = outline_from_pdf(src, a.out, a.max_pages)
        except pipeline.extract.PdfOpenError as exc:
            msg = str(exc)
            encrypted = "password" in msg.lower() or "encrypted" in msg.lower()
            print(json.dumps({"status": "failed", "reason": msg, "encrypted_hint": encrypted,
                              "handling": "ask user for the password or an unencrypted copy; do not guess"}))
            return ENCRYPTED_EXIT
        except Exception as exc:  # keep partial info, honest failure
            print(json.dumps({"status": "failed", "reason": f"PDF parse error: {exc}"}))
            return ENCRYPTED_EXIT
    else:
        outline, _model = outline_from_text(src)

    outline["acronyms"] = collect_acronyms(outline["blocks"])
    outline["limitation_cues"] = collect_limitation_cues(outline["blocks"], section_titles(outline["sections"]))
    outline["schema"] = "paper-notes.outline/1"

    n_chars = sum(len(b["text"]) for b in outline["blocks"])
    if n_chars < 200:
        print(json.dumps({"status": "failed", "reason": f"only {n_chars} chars extracted; likely a scanned or empty document",
                          "hint": "check scan handling in references/failure_modes.md"}))
        return EMPTY_EXIT

    with open(os.path.join(a.out, "outline.json"), "w", encoding="utf-8") as f:
        json.dump(outline, f, ensure_ascii=False, indent=1)
    with open(os.path.join(a.out, "reading_brief.md"), "w", encoding="utf-8") as f:
        f.write(brief_md(outline["meta"], outline))

    print(json.dumps({
        "status": "ok",
        "source": outline["meta"]["source"],
        "pages": outline["meta"]["pages"],
        "blocks": len(outline["blocks"]),
        "sections": len(outline["sections"]),
        "captions": len(outline["captions"]),
        "acronyms": len(outline["acronyms"]),
        "limitation_cues": len(outline["limitation_cues"]),
        "chars": n_chars,
        "warnings": outline["quality"]["warnings"][:5],
        "outline": os.path.abspath(os.path.join(a.out, "outline.json")),
        "brief": os.path.abspath(os.path.join(a.out, "reading_brief.md")),
    }, ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
