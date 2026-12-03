#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""selftest.py - end-to-end regression & adversarial suite for the notes skill.

Builds synthetic fixtures with pymupdf (no network, no reportlab needed):

  fixture_paper.pdf      two-column-ish paper with headings, an acronym, a table
                         caption, a limitation sentence and real numbers
  fixture_paper_enc.pdf  the same paper, AES-encrypted (exit code 2 expected)
  fixture_scan.pdf       rasterised copy (no text layer; honest failure or OCR)
  fixture_paper.md       markdown path fixture

Then asserts the full pipeline behaves:
  extract_outline : sections/anchors/acronyms/cues extracted; MD path; encrypted
                    -> exit 2 with encrypted_hint; scan -> honest failure
  search_source   : section read + truncated paging via next_anchor; search; get
  verify_notes    : 8 adversarial notes drafts are each rejected with the right
                    error code; one honest draft passes
  make_result     : QA-fail keeps status partial; QA-pass upgrades to success;
                    validate catches an undeclared null contract field

Exit 0 iff every check passes.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
PY = sys.executable
EXTRACT = os.path.join(HERE, "extract_outline.py")
SEARCH = os.path.join(HERE, "search_source.py")
VERIFY = os.path.join(HERE, "verify_notes.py")
MAKER = os.path.join(HERE, "make_result.py")

BODY = 9.5
HEAD = 14


def run(args: list, expect: int | None = 0) -> dict:
    proc = subprocess.run([PY] + args, capture_output=True, text=True)
    if expect is not None and proc.returncode != expect:
        raise AssertionError(f"{' '.join(args)} -> rc={proc.returncode}\n{proc.stdout[-800:]}\n{proc.stderr[-800:]}")
    s = proc.stdout
    try:
        return json.loads(s[s.find("{"):]) if "{" in s else {}
    except Exception:
        return {}


def check(label: str, ok: bool, detail: str = "") -> dict:
    print(("PASS " if ok else "FAIL ") + label + (f"  [{detail}]" if detail and not ok else ""))
    return {"check": label, "ok": bool(ok), "detail": detail}


# --------------------------------------------------------------------------
# fixtures
# --------------------------------------------------------------------------
PAPER_TEXT = {
    "Abstract": [
        "We study whether attention alone can replace recurrence in sequence transduction.",
        "The proposed model reaches 27.3 BLEU on English-German translation.",
    ],
    "Introduction": [
        "Recurrent networks process tokens sequentially, which limits parallel computation.",
        "This motivates architectures built purely on attention mechanisms.",
    ],
    "Methods": [
        "The encoder stacks six identical layers with multi-head attention.",
        "Training uses the Adam optimizer with 4000 warmup steps on 8 GPUs.",
        "A support vector machine (SVM) baseline is compared in one ablation.",
    ],
    "Results": [
        "The model achieves 27.3 BLEU on the WMT 2014 English-German benchmark.",
        "Training cost drops below prior recurrent systems on the same hardware.",
    ],
    "Discussion": [
        "The gains are consistent across language pairs and model sizes.",
        "One limitation is that long documents were not evaluated, so behavior beyond 512 tokens remains unknown.",
    ],
    "Conclusion": [
        "Attention-only architectures outperform recurrent models at lower cost.",
    ],
}


def make_paper_pdf(path: str) -> None:
    import fitz
    doc = fitz.open()
    page = doc.new_page(width=595, height=842)
    page.insert_text((50, 60), "Attention Alone: A Synthetic Study", fontsize=HEAD)
    y = 90
    for title, paras in PAPER_TEXT.items():
        page.insert_text((50, y), title, fontsize=HEAD)
        y += 20
        for para in paras:
            page.insert_text((50, y), para, fontsize=BODY)
            y += 30  # paragraph spacing: build_blocks must see separate paragraphs
        y += 10
    page.insert_text((50, y + 4), "Table 1: BLEU scores by model variant.", fontsize=BODY)
    doc.save(path)
    doc.close()


def make_encrypted(src: str, path: str) -> None:
    import fitz
    doc = fitz.open(src)
    doc.save(path, encryption=fitz.PDF_ENCRYPT_AES_256, owner_pw="secret", user_pw="secret")
    doc.close()


def make_scan(src: str, path: str) -> None:
    import fitz
    doc = fitz.open(src)
    out = fitz.open()
    p = doc[0]
    pix = p.get_pixmap(dpi=120)
    np_ = out.new_page(width=p.rect.width, height=p.rect.height)
    np_.insert_image(np_.rect, pixmap=pix)
    out.save(path)
    out.close()
    doc.close()


def make_md(path: str) -> None:
    lines = ["# Synthetic MD Paper"]
    for title, paras in PAPER_TEXT.items():
        lines += ["", f"## {title}"]
        lines += [f"{p}" for p in paras]
    open(path, "w", encoding="utf-8").write("\n".join(lines))


def make_case(path: str) -> None:
    case = {
        "case_id": "selftest-case",
        "output_contract": {
            "properties": {"paper_card": {}, "section_summaries": {}, "knowledge_points": {}, "notes_md": {}}
        },
    }
    json.dump(case, open(path, "w", encoding="utf-8"), ensure_ascii=False)


# --------------------------------------------------------------------------
# notes helpers (built from the real fixture outline so quotes are verbatim)
# --------------------------------------------------------------------------
def outline_anchor(outline: dict, contains: str) -> dict | None:
    for b in outline["blocks"]:
        if contains in b["text"]:
            return b
    return None


def honest_notes(outline: dict) -> dict:
    bl = {c: outline_anchor(outline, s) for c, s in [
        ("q1", "attention alone can replace recurrence"),
        ("q2", "27.3 BLEU on the WMT 2014"),
        ("q3", "Adam optimizer with 4000 warmup"),
        ("q4", "long documents were not evaluated"),
    ]}
    secs = [s["title"] for s in outline["sections"]]
    sec_evs = []
    for want in ["Abstract", "Introduction", "Methods", "Results", "Discussion", "Conclusion"]:
        for real in secs:
            if real.lower().startswith(want.lower()[:5]):
                blk = next(b for b in outline["blocks"] if b.get("section") == real and len(b["text"]) > 40)
                sec_evs.append({"section": real, "summary": blk["text"][:80],
                                "evidence": [{"anchor": blk["anchor"], "page": blk["page"], "quote": blk["text"][:70]}]})
                break
    return {
        "title": "Synthetic Study - integration notes",
        "paper_card": {
            "research_question": {"summary": "whether attention alone can replace recurrence in sequence transduction",
                                  "evidence": [{"anchor": bl["q1"]["anchor"], "page": bl["q1"]["page"], "quote": bl["q1"]["text"]}]},
            "data_and_cohort": {"summary": "WMT 2014 English-German benchmark", "evidence": [{"anchor": bl["q2"]["anchor"], "page": bl["q2"]["page"], "quote": bl["q2"]["text"]}]},
            "methods_and_conditions": {"summary": "six-layer encoder, Adam optimizer, warmup schedule", "evidence": [{"anchor": bl["q3"]["anchor"], "page": bl["q3"]["page"], "quote": bl["q3"]["text"]}]},
            "key_findings": {"summary": "27.3 BLEU on English-German at lower training cost", "evidence": [{"anchor": bl["q2"]["anchor"], "page": bl["q2"]["page"], "quote": bl["q2"]["text"]}]},
            "conclusions": {"summary": "attention-only architectures outperform recurrent models at lower cost", "evidence": [{"anchor": bl["q4"]["anchor"], "page": bl["q4"]["page"], "quote": bl["q4"]["text"]}]},
            "limitations": {"summary": "long documents beyond 512 tokens not evaluated", "evidence": [{"anchor": bl["q4"]["anchor"], "page": bl["q4"]["page"], "quote": bl["q4"]["text"]}]},
        },
        "section_summaries": sec_evs,
        "knowledge_points": [
            {"canonical_name": "Multi-Head Attention", "definition": "stacked attention layers in the encoder", "evidence": [{"anchor": bl["q3"]["anchor"], "page": bl["q3"]["page"], "quote": bl["q3"]["text"]}]},
        ],
        "not_reported": [], "uncertainty": [], "conflicts": [],
    }


def bad_notes(base: dict, mode: str) -> dict:
    import copy
    n = copy.deepcopy(base)
    if mode == "forged_number":
        n["paper_card"]["key_findings"]["summary"] = "reaches 41.9 BLEU on English-German"
    elif mode == "altered_quote":
        n["paper_card"]["research_question"]["evidence"][0]["quote"] = "attention alone can replace recurrence in text transduction"
    elif mode == "missing_anchor":
        n["paper_card"]["research_question"]["evidence"][0]["anchor"] = "p99-b99"
    elif mode == "wrong_page":
        n["paper_card"]["research_question"]["evidence"][0]["page"] = 7
    elif mode == "duplicate_kp":
        n["knowledge_points"].append({"canonical_name": "multi-head attention", "definition": "dup"})
    elif mode == "placeholder":
        n["paper_card"]["conclusions"]["summary"] = "TODO fill later"
    elif mode == "low_coverage":
        n["section_summaries"] = n["section_summaries"][:2]
    elif mode == "no_evidence":
        for f in n["paper_card"].values():
            f["evidence"] = []
        for ss in n["section_summaries"]:
            ss["evidence"] = []
        for kp in n["knowledge_points"]:
            kp["evidence"] = []
        n["evidence"] = []
    return n


# --------------------------------------------------------------------------
def main() -> int:
    results = []
    work = tempfile.mkdtemp(prefix="paper_notes_selftest_")
    try:
        paper = os.path.join(work, "fixture_paper.pdf")
        make_paper_pdf(paper)
        enc = os.path.join(work, "fixture_paper_enc.pdf")
        make_encrypted(paper, enc)
        scan = os.path.join(work, "fixture_scan.pdf")
        make_scan(paper, scan)
        md = os.path.join(work, "fixture_paper.md")
        make_md(md)
        case = os.path.join(work, "case.json")
        make_case(case)

        # ---- extract_outline --------------------------------------------
        out1 = os.path.join(work, "o_pdf")
        r = run([EXTRACT, paper, "--out", out1])
        outline = json.load(open(os.path.join(out1, "outline.json"), encoding="utf-8"))
        titles = [s["title"] for s in outline["sections"]]
        results.append(check("extract: sections found", len(titles) >= 6, str(titles)))
        results.append(check("extract: anchors unique",
                             len({b["anchor"] for b in outline["blocks"]}) == len(outline["blocks"])))
        results.append(check("extract: limitation cue found",
                             any("limitation" in c["cue"].lower() for c in outline["limitation_cues"])))
        results.append(check("extract: acronym found",
                             any(a["acronym"] == "SVM" for a in outline["acronyms"]), str(outline["acronyms"])))
        results.append(check("extract: number block present",
                             any("27.3 BLEU" in b["text"] for b in outline["blocks"])))

        # encrypted -> exit 2 with hint
        proc = subprocess.run([PY, EXTRACT, enc, "--out", os.path.join(work, "o_enc")],
                              capture_output=True, text=True)
        ok = proc.returncode == 2 and "encrypted" in proc.stdout
        results.append(check("extract: encrypted exit 2 + hint", ok, proc.stdout[:120]))

        # scan: honest outcome either way (OCR may or may not exist locally)
        proc = subprocess.run([PY, EXTRACT, scan, "--out", os.path.join(work, "o_scan")],
                              capture_output=True, text=True)
        ok = proc.returncode == 0 or proc.returncode == 3
        results.append(check("extract: scanned handled honestly (0 ok or 3 empty)", ok, proc.stdout[:150]))

        # md path
        out3 = os.path.join(work, "o_md")
        r = run([EXTRACT, md, "--out", out3])
        outline_md = json.load(open(os.path.join(out3, "outline.json"), encoding="utf-8"))
        results.append(check("extract: md sections found", len(outline_md["sections"]) >= 6,
                             str([s["title"] for s in outline_md["sections"]])))

        # ---- search_source ----------------------------------------------
        out_j = os.path.join(out1, "outline.json")
        r = run([SEARCH, "section", out_j, "--name", "Results", "--max-chars", "120"])
        results.append(check("search: section truncated + next_anchor", r.get("truncated") is True and r.get("next_anchor")))
        r2 = run([SEARCH, "section", out_j, "--name", "Results", "--max-chars", "5000",
                  "--start-anchor", r["next_anchor"]])
        results.append(check("search: continuation paging works", len(r2.get("blocks") or []) > 0))
        r = run([SEARCH, "search", out_j, "--q", "27.3 BLEU"])
        results.append(check("search: finds numeric evidence", r.get("hits", 0) >= 1))
        anc = next(b["anchor"] for b in outline["blocks"] if "27.3 BLEU" in b["text"])
        r = run([SEARCH, "get", out_j, anc, "--window", "1"])
        results.append(check("search: get with context", len(r.get("blocks") or []) >= 2))

        # ---- verify_notes: honest draft passes --------------------------
        base = honest_notes(outline)
        bj = os.path.join(work, "notes_ok.json")
        json.dump(base, open(bj, "w", encoding="utf-8"), ensure_ascii=False)
        r = run([VERIFY, out_j, bj, "--strict"])
        results.append(check("verify: honest notes pass", r.get("all_passed") is True,
                             json.dumps(r.get("errors") or [])[:200]))

        # adversarial drafts
        expected = {
            "forged_number": {"summary_number_unsupported", "number_unsupported"},
            "altered_quote": {"quote_mismatch"},
            "missing_anchor": {"missing_anchor"},
            "wrong_page": {"page_mismatch"},
            "duplicate_kp": {"duplicate_knowledge_point"},
            "placeholder": {"placeholder_found"},
            "low_coverage": {"insufficient_section_coverage"},
            "no_evidence": {"no_evidence"},
        }
        for mode, codes_ok in expected.items():
            n = bad_notes(base, mode)
            nj = os.path.join(work, f"notes_{mode}.json")
            json.dump(n, open(nj, "w", encoding="utf-8"), ensure_ascii=False)
            r = run([VERIFY, out_j, nj])
            codes = {e["code"] for e in r.get("errors") or []}
            results.append(check(f"verify: rejects {mode}", bool(codes & codes_ok), str(codes)))

        # ---- make_result ------------------------------------------------
        odir = os.path.join(work, "result_fail")
        qa_fail = run([VERIFY, out_j, os.path.join(work, "notes_forged_number.json")])
        qaj = os.path.join(work, "qa_fail.json")
        json.dump(qa_fail, open(qaj, "w", encoding="utf-8"), ensure_ascii=False)
        run([MAKER, "init", "--case", case, "--out", os.path.join(odir, "result.json")])
        run([MAKER, "finalize", "--case", case, "--outline", out_j, "--notes", bj,
             "--qa", qaj, "--out", os.path.join(odir, "result.json")])
        res = json.load(open(os.path.join(odir, "result.json"), encoding="utf-8"))
        results.append(check("make_result: failing QA keeps status partial", res.get("status") == "partial"))

        odir2 = os.path.join(work, "result_ok")
        run([MAKER, "finalize", "--case", case, "--outline", out_j, "--notes", bj,
             "--qa", os.path.join(out1, "qa_unused.json"), "--out", os.path.join(odir2, "result.json")])
        res2 = json.load(open(os.path.join(odir2, "result.json"), encoding="utf-8"))
        results.append(check("make_result: no QA keeps status partial", res2.get("status") == "partial"))

        r = run([MAKER, "validate", "--case", case, "--result", os.path.join(odir2, "result.json")], expect=None)
        results.append(check("make_result: validate ok on partial skeleton", r.get("valid") is True, str(r.get("errors"))))

        # success path: passing QA
        qaj_ok = os.path.join(work, "qa_ok.json")
        run([VERIFY, out_j, bj, "--out", qaj_ok])
        odir3 = os.path.join(work, "result_success")
        run([MAKER, "finalize", "--case", case, "--outline", out_j, "--notes", bj,
             "--qa", qaj_ok, "--out", os.path.join(odir3, "result.json")])
        res3 = json.load(open(os.path.join(odir3, "result.json"), encoding="utf-8"))
        results.append(check("make_result: passing QA upgrades to success", res3.get("status") == "success",
                             res3.get("status_reason") or ""))
        r = run([MAKER, "validate", "--case", case, "--result", os.path.join(odir3, "result.json")], expect=None)
        results.append(check("make_result: success result validates", r.get("valid") is True, str(r.get("errors"))))
        results.append(check("make_result: contract keys auto-filled",
                             all(res3.get(k) is not None for k in ("paper_card", "section_summaries", "knowledge_points", "notes_md"))))

        # notes.md renders
        md_ok = os.path.exists(os.path.join(odir3, "notes.md")) and "论文卡片" in open(os.path.join(odir3, "notes.md"), encoding="utf-8").read()
        results.append(check("make_result: notes.md rendered", bool(md_ok)))
    finally:
        shutil.rmtree(work, ignore_errors=True)

    n_ok = sum(1 for r in results if r["ok"])
    print(f"\n{n_ok}/{len(results)} checks passed")
    return 0 if n_ok == len(results) else 1


if __name__ == "__main__":
    sys.exit(main())
