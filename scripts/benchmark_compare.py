#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
benchmark_compare.py - deterministic outline, section-alignment, acronym,
limitation-cue and baseline-ablation benchmark on local scientific PDFs or
Markdown papers.

For every input it measures: extraction wall time (median over N runs),
section tree, figure-label isolation, caption/acronym/limitation-cue counts,
paragraph noise, quality warnings, and (PDF only) the raw-PyMuPDF baseline
block statistics plus the paginated-coverage ablation of search_source.py.

Usage:
    python3 benchmark_compare.py INPUT_FILE [INPUT_FILE ...] [--runs 3] [--baseline]
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import statistics
import subprocess
import sys
import tempfile
import time

SCRIPTS = os.path.dirname(os.path.abspath(__file__))
SIMPLE_CAP_RE = re.compile(r"^\s*(?:Figure|Fig\.?|Table|Tab\.?|图|表)\s*S?\d+", re.I)


def raw_pdf_baseline(path: str) -> dict:
    """Measure raw PyMuPDF text blocks without layout/figure_label filtering."""
    try:
        import pymupdf as fitz
    except Exception:
        return {}
    doc = fitz.open(path)
    raw_blocks = 0
    short_noise = 0
    simple_caps = 0
    for page in doc:
        for b in page.get_text("blocks"):
            if b[6] != 0:
                continue
            t = re.sub(r"\s+", " ", (b[4] or "")).strip()
            if not t:
                continue
            raw_blocks += 1
            if len(t) < 20 and not re.search(r"[\.\?!。？！]$", t):
                short_noise += 1
            if SIMPLE_CAP_RE.match(t):
                simple_caps += 1
    doc.close()
    return {
        "raw_fitz_blocks": raw_blocks,
        "raw_short_noise_blocks_lt20": short_noise,
        "simple_regex_captions": simple_caps,
    }


def paginated_coverage(outline_json: str, section_name: str, max_chars: int = 6000) -> dict:
    """Single 6k-char call vs anchor-paginated reads: proves that honouring
    `truncated`/`next_anchor` recovers a long section the naive call misses.
    Falls back to the largest section when the preferred one is absent and
    degrades to {} on any CLI failure so one doc never kills the benchmark."""
    def call(extra=None):
        argv = [sys.executable, os.path.join(SCRIPTS, "search_source.py"), "section", outline_json,
                "--name", section_name, "--max-chars", str(max_chars)] + (extra or [])
        return json.loads(subprocess.check_output(argv, text=True))

    def pick_largest_section() -> None:
        nonlocal section_name
        o = json.load(open(outline_json, encoding="utf-8"))
        cands = [s for s in o.get("sections", []) if s.get("title")
                 and s.get("title", "").lower() not in ("references", "abstract")]
        if cands:
            section_name = max(cands, key=lambda s: s.get("n_blocks") or 0)["title"]

    try:
        try:
            probe = call(["--max-chars", str(10 ** 9)])
        except subprocess.CalledProcessError:
            pick_largest_section()
            probe = call(["--max-chars", str(10 ** 9)])
        total_chars = probe.get("chars", 0)
        if total_chars == 0:
            return {}
        r1 = call()
        single_cov = round(r1.get("chars", 0) / total_chars, 4)
        seen_chars = r1.get("chars", 0)
        pages = 1
        cur = r1
        while cur.get("truncated") and cur.get("next_anchor") and pages < 30:
            cur = call(["--start-anchor", cur["next_anchor"]])
            seen_chars += cur.get("chars", 0)
            pages += 1
        return {
            "section": section_name,
            "total_chars": total_chars,
            "single_call_coverage_6k": single_cov,
            "paginated_coverage_6k": round(seen_chars / total_chars, 4),
            "paginated_rounds": pages,
        }
    except Exception:
        return {}


def run_one(path: str, runs: int = 1, baseline: bool = False) -> dict:
    sha = hashlib.sha256(open(path, "rb").read()).hexdigest()[:8]
    times = []
    out_obj = None
    with tempfile.TemporaryDirectory() as td:
        for _ in range(max(1, runs)):
            t0 = time.time()
            r = subprocess.run([sys.executable, os.path.join(SCRIPTS, "extract_outline.py"), path,
                                "--out", td], capture_output=True, text=True)
            dt = round(time.time() - t0, 3)
            if r.returncode != 0:
                return {"file": os.path.basename(path), "sha256_8": sha, "rc": r.returncode,
                        "stderr_tail": (r.stderr or "")[-300:]}
            times.append(dt)
        outline_path = os.path.join(td, "outline.json")
        o = json.load(open(outline_path, encoding="utf-8"))
        blocks = o["blocks"]
        paras = [b for b in blocks if b.get("role") in ("body", "paragraph")]
        out_obj = {
            "file": os.path.basename(path),
            "sha256_8": sha,
            "pages": o.get("meta", {}).get("pages"),
            "extract_s_median": round(statistics.median(times), 3),
            "extract_s_range": [min(times), max(times)],
            "runs": len(times),
            "sections": [s.get("title", "")[:50] for s in o.get("sections", [])],
            "figure_labels_filtered": sum(1 for b in blocks if b.get("role") == "figure_label"),
            "paragraphs": len(paras),
            "paragraphs_lt20_no_punct": sum(
                1 for b in paras if len(b.get("text", "")) < 20 and not re.search(r"[\.\?!。？！]$", b.get("text", ""))),
            "captions": len(o.get("captions", [])),
            "acronyms": len(o.get("acronyms", [])),
            "limitation_cues": len(o.get("limitation_cues", [])),
            "warnings": [w if isinstance(w, str) else w.get("code", str(w))
                         for w in o.get("quality", {}).get("warnings", [])],
        }
        if baseline and path.lower().endswith(".pdf"):
            out_obj["baseline"] = raw_pdf_baseline(path)
            cov = paginated_coverage(outline_path, "Results", 6000)
            if cov:
                out_obj["results_pagination_ablation"] = cov
    return out_obj


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("files", nargs="+")
    ap.add_argument("--runs", type=int, default=1)
    ap.add_argument("--baseline", action="store_true")
    a = ap.parse_args(argv)
    print(json.dumps([run_one(p, runs=a.runs, baseline=a.baseline) for p in a.files],
                     ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
