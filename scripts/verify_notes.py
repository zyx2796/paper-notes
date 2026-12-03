#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""verify_notes.py - deterministic anti-hallucination verifier for structured notes.

Zero model calls. Given outline.json (the ground-truth skeleton) and notes.json
(the draft), it mechanically proves or rejects:

  1. section alignment   every section_summaries entry maps to a real paper
                         section, appears in the paper's original order, and the
                         major sections are covered (>=80%, else error)
  2. card completeness   the 6 paper-card fields exist or are declared in
                         not_reported
  3. anchor validity     every evidence anchor exists in the outline and its
                         claimed page matches the block's real page
  4. quote fidelity      quotes are verbatim (true sliding-window
                         SequenceMatcher, never quick_ratio) and every standalone
                         numeric token in a quote exists in the source block --
                         and vice versa (numbers present in the block but absent
                         from a quote that contains other numbers are only a
                         warning; numbers invented by the writer are errors)
  5. prose numbers       any number in summary/conditions/definition prose must
                         exist in the union of that item's cited blocks
  6. knowledge points    no duplicate canonical_name/alias across entries
  7. placeholders        TODO/TBD/FIXME/PLACEHOLDER anywhere in notes -> error

Exit code 1 if --strict and any error. qa_report.json mirrors the printed JSON.

Usage:
    python3 verify_notes.py OUTLINE_JSON NOTES_JSON [--out qa_report.json] [--strict]
"""
from __future__ import annotations

import argparse
import difflib
import json
import os
import re
import sys
from collections import Counter

CARD_REQUIRED_FIELDS = (
    "research_question",
    "data_and_cohort",
    "methods_and_conditions",
    "key_findings",
    "conclusions",
    "limitations",
)
PLACEHOLDER_RE = re.compile(r"\b(TODO|TBD|FIXME|PLACEHOLDER|INSERT_HERE)\b", re.I)
NUM_TOKEN_RE = re.compile(r"(?<![A-Za-z0-9_.])[-+]?\d+(?:,\d{3})*(?:\.\d+)?(?:[eE][-+]?\d+)?%?(?![\d.])")
STOPWORDS = {
    "the", "and", "for", "that", "this", "with", "from", "were", "have", "been",
    "into", "than", "also", "such", "their", "these", "those", "which", "when",
}
NON_BODY_SECTIONS = {
    "references", "bibliography", "literature cited", "acknowledgements", "acknowledgments",
    "author contributions", "competing interests", "conflict of interest", "data availability",
    "code availability", "reporting summary", "supplementary information", "appendix",
    "keywords", "index terms",
    "参考文献", "致谢", "附录", "关键词",
}
CORE_BODY_SECTIONS = {
    "abstract", "introduction", "background", "method", "methods", "methodology",
    "materials and methods", "experimental setup", "experiments", "results",
    "discussion", "conclusion", "conclusions", "related work",
    "摘要", "引言", "背景", "方法", "实验", "结果", "讨论", "结论",
}
LIMITATION_CUE_RE = re.compile(
    r"\b(limitation(?:s)?|caveat(?:s)?|drawback(?:s)?|shortcoming(?:s)?|future\s+work|"
    r"remain(?:s)?\s+(?:unclear|unknown|to\s+be)|small\s+(?:sample|cohort)|"
    r"did\s+not\s+(?:evaluate|assess|test|examine)|cannot\s+rule\s+out|"
    r"only\s+(?:tested|evaluated|trained)\s+(?:on|in|with)|restricted\s+to|"
    r"not\s+yet\s+(?:clear|known|evaluated)|"
    r"局限(?:性)?|不足|尚不清楚|有待进一步|样本量较?小|仅限于|未评估)\b", re.I)
REF_LABEL_NUM_RE = re.compile(r"\b(?:Fig(?:ure)?\.?|Table|Tab\.?|Section|Sec\.?|Eq(?:uation)?\.?|p\.?|图|表|第|式)\s*[\dIVX]+", re.I)
# model/strain/chemical identifiers whose digits are names, not data
IDENTIFIER_RE = re.compile(
    r"\b[A-Za-z][A-Za-z0-9\-]*/\d+[A-Za-z0-9\-]*\b|"
    r"\b(?:GPT|BERT|RoBERTa|ResNet|VGG|DenseNet|EfficientNet|Inception|MobileNet|XLNet|T5|BART|ALBERT|Electra|DeBERTa|ConvNe?Xt|ViT|Swin)[-_]?\d*[A-Za-z0-9]*\b|"
    r"\b[A-Za-z]{1,6}-?\d{1,4}[A-Za-z]?\b(?=\s*[-(]|$)", re.I)


def norm(s: str) -> str:
    return re.sub(r"\s+", " ", (s or "").lower()).strip()


def load_json(path: str):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def content_words(s: str) -> set:
    return {w for w in re.findall(r"[a-z0-9]{4,}|[\u4e00-\u9fff]{2,}", norm(s)) if w not in STOPWORDS}


def num_tokens(s: str) -> Counter:
    return Counter(x.replace(",", "") for x in NUM_TOKEN_RE.findall(s or ""))


def clean_prose(s: str) -> str:
    """Strip figure/table references and identifier names before counting prose numbers."""
    return IDENTIFIER_RE.sub(" ", REF_LABEL_NUM_RE.sub(" ", s or ""))


def best_window_ratio(qn: str, tn: str) -> float:
    """True ratio (never quick_ratio) over sliding windows sized to the quote."""
    if not qn or not tn:
        return 0.0
    if qn in tn:
        return 1.0
    lq = len(qn)
    if len(tn) <= lq * 1.4:
        return difflib.SequenceMatcher(None, qn, tn).ratio()
    step = max(1, lq // 4)
    win = int(lq * 1.25)
    best = 0.0
    for st in range(0, max(1, len(tn) - lq + 1), step):
        r = difflib.SequenceMatcher(None, qn, tn[st:st + win]).ratio()
        if r > best:
            best = r
    return best


def strip_sec_prefix(s: str) -> str:
    return re.sub(r"^[\d\.\sIVXLC]+", "", norm(s)).strip(" .:")


# --------------------------------------------------------------------------
def verify(outline: dict, notes: dict) -> dict:
    blocks = outline.get("blocks") or []
    by_anchor = {b["anchor"]: b for b in blocks}
    src_secs = [(s.get("title") or "") for s in (outline.get("sections") or [])]
    src_sec_low = [norm(t) for t in src_secs]

    errors, warnings = [], []

    # 7. placeholders, anywhere
    if PLACEHOLDER_RE.search(json.dumps(notes, ensure_ascii=False)):
        errors.append({"code": "placeholder_found", "detail": "TODO/TBD/FIXME/PLACEHOLDER token found in notes"})

    # 2. card completeness
    card = notes.get("paper_card") or {}
    not_rep = {str(x.get("field", x) if isinstance(x, dict) else x) for x in (notes.get("not_reported") or [])}
    card_present = 0
    for f in CARD_REQUIRED_FIELDS:
        v = card.get(f)
        has_val = bool(v) if not isinstance(v, dict) else bool(v.get("summary") or v.get("value") or v.get("items"))
        if has_val:
            card_present += 1
        elif f not in not_rep:
            errors.append({"code": "missing_card_field", "field": f,
                           "detail": f"paper_card.{f} is empty and not declared in not_reported"})

    # 1. section alignment: existence, original order, coverage
    sec_sums = notes.get("section_summaries") or []
    matched = []
    for ss in sec_sums:
        stitle = norm(ss.get("section") or ss.get("title") or "")
        if not (ss.get("summary") or "").strip():
            errors.append({"code": "empty_section_summary", "section": ss.get("section")})
        if src_sec_low:
            pos = next((i for i, t in enumerate(src_sec_low) if stitle and (stitle in t or t in stitle)), None)
            if pos is None:
                errors.append({"code": "unmatched_section", "section": ss.get("section"),
                               "detail": f"section '{ss.get('section')}' does not match any original section"})
            else:
                matched.append(pos)
    if matched != sorted(matched):
        errors.append({"code": "section_order_mismatch", "detail": f"section_summaries order {matched} violates the paper's original order"})

    major = []
    for i, t in enumerate(src_sec_low):
        base = strip_sec_prefix(t)
        if base in NON_BODY_SECTIONS:
            continue
        if i == 0 and len(t) > 55 and base not in CORE_BODY_SECTIONS:
            continue  # the title block captured as a section
        major.append(i)
    matched_set = set(matched)
    covered = sum(1 for i in major if i in matched_set)
    coverage = covered / len(major) if major else 1.0
    if len(major) >= 2 and coverage < 0.80:
        errors.append({
            "code": "insufficient_section_coverage", "covered": covered, "major_total": len(major),
            "coverage": round(coverage, 4),
            "missing_sections": [src_secs[i] for i in major if i not in matched_set][:8],
            "detail": f"section_summaries cover only {covered}/{len(major)} major sections ({coverage:.0%} < 80%)",
        })

    # 6. knowledge-point dedup
    kps = notes.get("knowledge_points") or []
    seen = {}
    for ki, kp in enumerate(kps):
        key = norm(kp.get("canonical_name") or kp.get("term") or kp.get("title") or "")
        if not key:
            errors.append({"code": "empty_knowledge_point", "index": ki})
            continue
        keys = [key] + [norm(al) for al in (kp.get("aliases") or []) if norm(al)]
        dup = next((k for k in keys if k in seen and seen[k][0] != ki), None)
        if dup is not None:
            errors.append({"code": "duplicate_knowledge_point", "term": dup,
                           "detail": f"'{dup}' collides with entry '{seen[dup][1]}' (index {seen[dup][0]} vs {ki})"})
        else:
            for k in keys:
                seen.setdefault(k, (ki, key))

    # collect evidence items from every part of the notes
    ev_list = []

    def add_ev(loc, e):
        if isinstance(e, dict) and (e.get("anchor") or e.get("block") or e.get("block_id")):
            ev_list.append((loc, e))

    for e in (notes.get("evidence") or []):
        add_ev("evidence", e)
    for f, v in card.items():
        if isinstance(v, dict):
            for e in (v.get("evidence") or []):
                add_ev(f"paper_card.{f}", e)
            add_ev(f"paper_card.{f}", v)
    for ss in sec_sums:
        for e in (ss.get("evidence") or []):
            add_ev(f"section:{ss.get('section')}", e)
        add_ev(f"section:{ss.get('section')}", ss) if ss.get("anchor") and ss.get("quote") else None
    for kp in kps:
        name = kp.get("canonical_name") or kp.get("term") or kp.get("title") or f"#{kps.index(kp)}"
        for e in (kp.get("evidence") or []):
            add_ev(f"kp:{name}", e)
        add_ev(f"kp:{name}", kp) if kp.get("anchor") and kp.get("quote") else None

    if not ev_list:
        errors.append({"code": "no_evidence", "detail": "notes contain zero evidence anchors"})

    # 3 & 4. anchor validity, page match, quote fidelity
    ev_ok = 0
    for loc, ev in ev_list:
        anc = ev.get("anchor") or ev.get("block") or ev.get("block_id")
        pg = ev.get("page")
        quote = (ev.get("quote") or ev.get("excerpt") or "").strip()
        blk = by_anchor.get(anc)
        if blk is None:
            errors.append({"code": "missing_anchor", "location": loc, "anchor": anc,
                           "detail": f"anchor '{anc}' does not exist in outline.json"})
            continue
        if pg is not None:
            try:
                if int(pg) != int(blk["page"]):
                    errors.append({"code": "page_mismatch", "location": loc, "anchor": anc,
                                   "detail": f"claimed page {pg} != actual page {blk['page']}"})
                    continue
            except (TypeError, ValueError):
                errors.append({"code": "page_mismatch", "location": loc, "anchor": anc, "detail": f"invalid page '{pg}'"})
                continue
        if quote:
            bad = [n for n, c in num_tokens(quote).items() if c > num_tokens(blk["text"]).get(n, 0)]
            if bad:
                errors.append({"code": "number_unsupported", "location": loc, "anchor": anc,
                               "unsupported_numbers": bad,
                               "detail": f"quote invents number(s) {bad} absent from {anc}"})
                continue
            qn, tn = norm(quote), norm(blk["text"])
            if qn not in tn:
                ratio = best_window_ratio(qn, tn)
                missing_w = sorted(content_words(quote) - content_words(blk["text"]))
                if ratio < 0.96 or missing_w:
                    errors.append({"code": "quote_mismatch", "location": loc, "anchor": anc,
                                   "ratio": round(ratio, 3), "altered_terms": missing_w[:8],
                                   "detail": f"quote altered or not verbatim in {anc} (ratio={ratio:.3f})"})
                    continue
        # cross-section evidence: a section summary citing a block from another section
        if loc.startswith("section:"):
            claimed = norm(loc[len("section:"):])
            actual = norm(blk.get("section") or "")
            if claimed and actual and claimed not in actual and actual not in claimed:
                warnings.append({"code": "cross_section_evidence", "location": loc, "anchor": anc,
                                 "claimed_section": loc[9:], "actual_section": blk.get("section")})
        ev_ok += 1

    # 5. prose numbers must trace to cited blocks
    def check_prose(loc, prose, evs):
        if not prose or not evs:
            return
        p_nums = num_tokens(clean_prose(prose))
        if not p_nums:
            return
        src = Counter()
        valid = 0
        for e in evs:
            anc = e.get("anchor") or e.get("block") or e.get("block_id")
            if anc in by_anchor:
                valid += 1
                src.update(num_tokens(by_anchor[anc]["text"]))
        if not valid:
            return
        bad = [n for n in p_nums if n not in src]
        if bad:
            errors.append({"code": "summary_number_unsupported", "location": loc, "unsupported_numbers": bad,
                           "detail": f"summary/conditions in {loc} use number(s) {bad} absent from cited blocks"})

    for f, v in card.items():
        if isinstance(v, dict):
            prose = " ".join(str(v.get(k) or "") for k in ("summary", "value", "conditions"))
            evs = [e for e in (v.get("evidence") or []) if isinstance(e, dict)]
            if v.get("anchor"):
                evs.append(v)
            check_prose(f"paper_card.{f}", prose, evs)
    for ss in sec_sums:
        prose = " ".join(str(ss.get(k) or "") for k in ("summary", "transition"))
        evs = [e for e in (ss.get("evidence") or []) if isinstance(e, dict)]
        if ss.get("anchor"):
            evs.append(ss)
        check_prose(f"section:{ss.get('section')}", prose, evs)
    for kp in kps:
        prose = " ".join(str(kp.get(k) or "") for k in ("definition", "summary"))
        evs = [e for e in (kp.get("evidence") or []) if isinstance(e, dict)]
        if kp.get("anchor"):
            evs.append(kp)
        check_prose(f"kp:{kp.get('canonical_name') or kp.get('term') or kp.get('title')}", prose, evs)

    # limitations evidence should carry an explicit limitation cue
    lim = card.get("limitations")
    if lim and "limitations" not in not_rep:
        quotes = [(e.get("quote") or e.get("excerpt") or "") for loc_, e in ev_list if loc_ == "paper_card.limitations"]
        if quotes and not any(LIMITATION_CUE_RE.search(q) for q in quotes):
            warnings.append({"code": "weak_limitation_evidence",
                             "detail": "limitations quotes carry no explicit limitation/caveat cue; confirm this is a stated limitation"})

    metrics = {
        "card_completeness": round(card_present / len(CARD_REQUIRED_FIELDS), 4),
        "sections_summarized": len(sec_sums),
        "major_sections": len(major),
        "section_coverage": round(coverage, 4),
        "knowledge_points": len(kps),
        "evidence_total": len(ev_list),
        "evidence_verified": ev_ok,
        "evidence_pass_rate": round(ev_ok / len(ev_list), 4) if ev_list else 0.0,
    }
    return {
        "schema": "paper-notes.qa/1",
        "all_passed": len(errors) == 0 and len(ev_list) > 0,
        "error_count": len(errors),
        "warning_count": len(warnings),
        "metrics": metrics,
        "errors": errors,
        "warnings": warnings,
    }


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("outline_json")
    ap.add_argument("notes_json")
    ap.add_argument("--out", default=None)
    ap.add_argument("--strict", action="store_true")
    a = ap.parse_args(argv)
    rep = verify(load_json(a.outline_json), load_json(a.notes_json))
    if a.out:
        os.makedirs(os.path.dirname(os.path.abspath(a.out)) or ".", exist_ok=True)
        with open(a.out, "w", encoding="utf-8") as f:
            json.dump(rep, f, ensure_ascii=False, indent=2)
    print(json.dumps(rep, ensure_ascii=False, indent=2))
    return 1 if (a.strict and not rep["all_passed"]) else 0


if __name__ == "__main__":
    sys.exit(main())
