#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""make_result.py - result.json lifecycle: init partial skeleton, finalize into
verified deliverables, validate against the case's output_contract.

Subcommands:
    init     --case /input/case.json --out /app/output/result.json
    finalize --case C --outline O --notes N --out R [--qa Q] [--answers A] [--out-dir D]
    validate --case C --result R

Honest state machine:
  * `init` writes a `partial` skeleton immediately, so a timeout still leaves a
    graded partial result behind.
  * `finalize` never promotes status to `success` unless a passing qa_report is
    provided; without QA or with QA errors the status stays `partial`.
  * `validate` rejects null output_contract fields that are not declared in
    not_reported, placeholder tokens, and success-without-evidence.

Deliverables written by finalize (into --out-dir, default the result's dir):
    notes.md          human-readable section-aligned notes with anchors
    notes.json        the structured notes
    qa_report.json    the verifier report (when --qa given)
    result.json       contract-shaped result incl. case_id, status, evidence
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import re
import sys

VALID_STATUSES = {"success", "partial", "undeterminable", "refused", "failed"}
PLACEHOLDER_RE = re.compile(r"\b(TODO|TBD|FIXME|PLACEHOLDER|INSERT_HERE)\b", re.I)

CARD_LABELS = [
    ("research_question", "研究问题"),
    ("data_and_cohort", "数据与样本"),
    ("methods_and_conditions", "方法与前提条件"),
    ("key_findings", "主要发现与数值"),
    ("conclusions", "核心结论"),
    ("limitations", "局限与适用边界"),
]


def utc_now() -> str:
    return dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def load_json(path: str):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def save_json(path: str, data):
    d = os.path.dirname(os.path.abspath(path))
    os.makedirs(d, exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)


def extract_contract_keys(case: dict) -> list:
    """Normalise the many shapes an output_contract can take into a flat key list."""
    oc = case.get("output_contract")
    if oc is None:
        return []
    if isinstance(oc, list):
        out = []
        for it in oc:
            if isinstance(it, str):
                out.append(it)
            elif isinstance(it, dict):
                k = it.get("name") or it.get("field") or it.get("key")
                if k:
                    out.append(str(k))
        return out
    if isinstance(oc, dict):
        if isinstance(oc.get("properties"), dict):
            return list(oc["properties"].keys())
        if isinstance(oc.get("required_fields"), list):
            return [str(x) for x in oc["required_fields"]]
        if isinstance(oc.get("fields"), list):
            return extract_contract_keys({"output_contract": oc["fields"]})
        if isinstance(oc.get("fields"), dict):
            return list(oc["fields"].keys())
        meta = {"schema", "description", "version", "format"}
        return [k for k in oc.keys() if k not in meta]
    return []


def case_id_of(case: dict) -> str:
    return str(case.get("case_id") or case.get("id") or "unknown_case")


def base_skeleton(case: dict) -> dict:
    res = {
        "case_id": case_id_of(case),
        "status": "partial",
        "status_reason": "initialized partial skeleton before structured note generation completes",
        "sources": [],
        "evidence": [],
        "uncertainty": [],
        "not_reported": [],
        "conflicts": [],
        "artifacts": {},
        "qa_summary": {},
        "change_log": [],
    }
    for k in extract_contract_keys(case):
        res.setdefault(k, None)
    return res


def anchors_of(v) -> str:
    if not isinstance(v, dict):
        return ""
    evs = v.get("evidence") or []
    if evs and isinstance(evs[0], dict) and evs[0].get("anchor"):
        return ", ".join(f"`{e.get('anchor')}`(p.{e.get('page')})" for e in evs if e.get("anchor"))
    if v.get("anchor"):
        return f"`{v['anchor']}`(p.{v.get('page')})"
    return ""


def render_notes_md(notes: dict, outline: dict) -> str:
    title = notes.get("title") or ((outline.get("sections") or [{}])[0].get("title") if outline.get("sections") else "Structured Paper Notes")
    meta = outline.get("meta") or {}
    lines = [
        "---",
        f"title: \"{(title or '').replace(chr(34), chr(39))}\"",
        f"source: \"{meta.get('source', '')}\"",
        f"pages: {meta.get('pages', 1)}",
        "---",
        "",
        f"# {title}",
        "",
        "## 1. 论文卡片（Structured Paper Card）",
        "",
        "| 字段 | 内容 | 原文锚点 |",
        "|-|-|-|",
    ]
    card = notes.get("paper_card") or {}
    for key, zh in CARD_LABELS:
        v = card.get(key)
        if isinstance(v, dict):
            txt = v.get("summary") or v.get("value") or ""
            if isinstance(txt, list):
                txt = "；".join(str(x) for x in txt)
            ancs = anchors_of(v)
        else:
            txt = str(v or "*未报告 / not_reported*")
            ancs = ""
        lines.append(f"| **{zh}** | {str(txt).replace('|', '\\|')} | {ancs} |")

    lines += ["", "## 2. 章节对齐摘要（Section-Aligned Summaries，按原文章节顺序）", ""]
    for ss in (notes.get("section_summaries") or []):
        ancs = " ".join(f"`{e.get('anchor')}`(p.{e.get('page')})" for e in (ss.get("evidence") or []) if isinstance(e, dict) and e.get("anchor"))
        lines.append(f"### {ss.get('section', 'Untitled')} {ancs}")
        lines.append(str(ss.get("summary") or ""))
        if ss.get("transition"):
            lines.append(f"- **论证承接**：{ss['transition']}")
        lines.append("")

    kps = notes.get("knowledge_points") or []
    if kps:
        lines += ["## 3. 可检索知识点清单（Knowledge Points）", "",
                  "| 术语/知识点 | 缩写/别名 | 定义与关键事实 | 原文锚点 |", "|-|-|-|-|"]
        for kp in kps:
            term = kp.get("canonical_name") or kp.get("term") or kp.get("title") or ""
            aliases = ", ".join(kp.get("aliases") or [])
            desc = str(kp.get("definition") or kp.get("summary") or "").replace("|", "\\|")
            ancs = anchors_of(kp)
            lines.append(f"| **{term}** | {aliases} | {desc} | {ancs} |")
        lines.append("")

    if notes.get("not_reported") or notes.get("uncertainty") or notes.get("conflicts"):
        lines += ["## 4. 边界、未报告与待核对项", ""]
        for x in (notes.get("not_reported") or []):
            lines.append(f"- **[未报告]** {x}")
        for x in (notes.get("uncertainty") or []):
            lines.append(f"- **[待人工确认]** {x}")
        for x in (notes.get("conflicts") or []):
            lines.append(f"- **[原文冲突]** {x}")
        lines.append("")
    return "\n".join(lines)


def collect_evidence(notes: dict) -> list:
    evs = list(notes.get("evidence") or [])
    card = notes.get("paper_card") or {}
    for f, v in card.items():
        if isinstance(v, dict):
            for e in (v.get("evidence") or []):
                if isinstance(e, dict):
                    evs.append({"field": f"paper_card.{f}", **e})
            if v.get("anchor"):
                evs.append({"field": f"paper_card.{f}", "anchor": v["anchor"], "page": v.get("page"), "quote": v.get("quote")})
    for ss in (notes.get("section_summaries") or []):
        for e in (ss.get("evidence") or []):
            if isinstance(e, dict):
                evs.append({"field": f"section:{ss.get('section')}", **e})
        if ss.get("anchor") and ss.get("quote"):
            evs.append({"field": f"section:{ss.get('section')}", "anchor": ss["anchor"], "page": ss.get("page"), "quote": ss.get("quote")})
    for kp in (notes.get("knowledge_points") or []):
        name = kp.get("canonical_name") or kp.get("term") or kp.get("title")
        for e in (kp.get("evidence") or []):
            if isinstance(e, dict):
                evs.append({"field": f"kp:{name}", **e})
        if kp.get("anchor") and kp.get("quote"):
            evs.append({"field": f"kp:{name}", "anchor": kp["anchor"], "page": kp.get("page"), "quote": kp.get("quote")})
    return evs


def cmd_init(case_path: str, out_path: str) -> int:
    case = load_json(case_path)
    sk = base_skeleton(case)
    sk["change_log"].append({"at": utc_now(), "action": "init", "detail": "wrote partial result.json skeleton"})
    save_json(out_path, sk)
    print(json.dumps({"action": "init", "out": os.path.abspath(out_path), "case_id": sk["case_id"],
                      "contract_keys": extract_contract_keys(case)}, ensure_ascii=False, indent=1))
    return 0


def cmd_finalize(a) -> int:
    case = load_json(a.case)
    outline = load_json(a.outline)
    notes = load_json(a.notes)
    qa = load_json(a.qa) if a.qa and os.path.exists(a.qa) else None
    ans = load_json(a.answers) if a.answers and os.path.exists(a.answers) else {}

    prev = load_json(a.out) if os.path.exists(a.out) else base_skeleton(case)
    res = base_skeleton(case)
    if isinstance(prev.get("change_log"), list):
        res["change_log"] = list(prev["change_log"])

    out_dir = a.out_dir or os.path.dirname(os.path.abspath(a.out))
    os.makedirs(out_dir, exist_ok=True)
    notes_md = render_notes_md(notes, outline)
    with open(os.path.join(out_dir, "notes.md"), "w", encoding="utf-8") as f:
        f.write(notes_md)
    save_json(os.path.join(out_dir, "notes.json"), notes)
    if qa:
        save_json(os.path.join(out_dir, "qa_report.json"), qa)

    for k, v in ans.items():
        res[k] = v
    res["case_id"] = case_id_of(case)

    # auto-fill common contract keys from the notes
    for k in extract_contract_keys(case):
        if res.get(k) is None:
            lk = k.lower()
            if lk in ("paper_card", "card", "structured_card", "paper_card_json"):
                res[k] = notes.get("paper_card")
            elif lk in ("section_summaries", "sections", "chapter_summaries", "outline_summary"):
                res[k] = notes.get("section_summaries")
            elif lk in ("knowledge_points", "concepts", "key_points", "terms"):
                res[k] = notes.get("knowledge_points")
            elif lk in ("notes", "notes_md", "markdown_notes", "summary"):
                res[k] = notes_md
            elif lk in ("qa", "qa_report", "verification") and qa:
                res[k] = qa

    if not res.get("evidence"):
        res["evidence"] = collect_evidence(notes)

    for k in ("not_reported", "uncertainty", "conflicts"):
        have = res.get(k) or []
        res[k] = have + [x for x in (notes.get(k) or []) if x not in have]
    for w in (outline.get("quality") or {}).get("warnings") or []:
        res["uncertainty"].append({"source": "extract_outline", "warning": w})

    src = (outline.get("meta") or {}).get("source") or ""
    if src and src not in res["sources"]:
        res["sources"].append(src)

    if qa:
        res["qa_summary"] = {"all_passed": qa.get("all_passed"), "error_count": qa.get("error_count"),
                             "metrics": qa.get("metrics")}

    explicit = ans.get("status") if isinstance(ans, dict) else None
    if explicit in VALID_STATUSES:
        res["status"] = explicit
        if ans.get("status_reason"):
            res["status_reason"] = ans["status_reason"]
    if qa is None:
        if explicit not in ("refused", "failed", "undeterminable"):
            res["status"] = "partial"
            res["status_reason"] = "notes assembled without deterministic QA verification (--qa not provided)"
    elif not qa.get("all_passed"):
        res["status"] = "partial"
        res["status_reason"] = f"QA reported {qa.get('error_count')} unresolved error(s)"
    elif explicit not in ("refused", "failed", "undeterminable"):
        res["status"] = "success"
        n_unc = len(res.get("uncertainty") or [])
        ev_n = qa.get("metrics", {}).get("evidence_verified", len(res.get("evidence") or []))
        res["status_reason"] = (f"structured notes verified ({ev_n} anchors passed)"
                                + (f"; {n_unc} declared uncertainty item(s)" if n_unc else ""))

    res["artifacts"] = {"notes_md": "notes.md", "notes_json": "notes.json",
                        **({"qa_report_json": "qa_report.json"} if qa else {})}
    res["change_log"].append({"at": utc_now(), "action": "finalize", "status": res["status"],
                              "evidence_count": len(res.get("evidence") or [])})
    save_json(a.out, res)
    print(json.dumps({"action": "finalize", "out": os.path.abspath(a.out), "status": res["status"],
                      "qa_all_passed": qa.get("all_passed") if qa else None,
                      "evidence_count": len(res.get("evidence") or [])}, ensure_ascii=False, indent=1))
    return 0


def cmd_validate(case_path: str, result_path: str) -> int:
    case = load_json(case_path)
    res = load_json(result_path)
    errors, warnings = [], []
    if res.get("case_id") != case_id_of(case):
        errors.append(f"case_id mismatch: got {res.get('case_id')!r}, expected {case_id_of(case)!r}")
    not_rep = {str(x.get("field", x) if isinstance(x, dict) else x) for x in (res.get("not_reported") or [])}
    for k in extract_contract_keys(case):
        if k not in res:
            errors.append(f"missing output_contract field: {k}")
        elif res[k] is None and res.get("status") not in ("refused", "failed") and k not in not_rep:
            errors.append(f"output_contract field '{k}' is null and not declared in not_reported")
    if res.get("status") not in VALID_STATUSES:
        errors.append(f"invalid status: {res.get('status')!r}")
    if res.get("status") == "success" and not res.get("evidence"):
        errors.append("status=='success' but evidence list is empty")
    if PLACEHOLDER_RE.search(json.dumps(res, ensure_ascii=False)):
        errors.append("TODO/TBD/PLACEHOLDER found in result.json")
    for name, rel in (res.get("artifacts") or {}).items():
        if rel and not os.path.exists(os.path.join(os.path.dirname(os.path.abspath(result_path)), rel)):
            warnings.append(f"artifact {name} -> {rel} not found next to result.json")
    print(json.dumps({"valid": not errors, "errors": errors, "warnings": warnings}, ensure_ascii=False, indent=1))
    return 0 if not errors else 1


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    pi = sub.add_parser("init")
    pi.add_argument("--case", required=True); pi.add_argument("--out", required=True)
    pf = sub.add_parser("finalize")
    pf.add_argument("--case", required=True); pf.add_argument("--outline", required=True)
    pf.add_argument("--notes", required=True); pf.add_argument("--out", required=True)
    pf.add_argument("--qa", default=None); pf.add_argument("--answers", default=None); pf.add_argument("--out-dir", default=None)
    pv = sub.add_parser("validate")
    pv.add_argument("--case", required=True); pv.add_argument("--result", required=True)
    a = ap.parse_args(argv)
    if a.cmd == "init":
        return cmd_init(a.case, a.out)
    if a.cmd == "finalize":
        return cmd_finalize(a)
    return cmd_validate(a.case, a.result)


if __name__ == "__main__":
    sys.exit(main())
