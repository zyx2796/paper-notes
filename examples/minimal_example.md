# 最小调用示例（示意输出，非正式案例结果）

## 输入
- `/input/case.json`：`{"case_id": "demo-001", "input": {"paper": "paper.pdf"}, "output_contract": {"properties": {"paper_card": {}, "section_summaries": {}, "knowledge_points": {}, "notes_md": {}}}}`
- 一篇双栏 PDF 论文

## 调用
```bash
SKILL_DIR=${SKILL_DIR:-/skills/weekly-skill}
python3 "$SKILL_DIR/scripts/make_result.py" init --case /input/case.json --out /app/output/result.json
python3 "$SKILL_DIR/scripts/extract_outline.py" /input/paper.pdf --out /app/work/outline
python3 "$SKILL_DIR/scripts/search_source.py" section /app/work/outline/outline.json --name "Abstract" --max-chars 3000
# …模型按字段字典写 /app/work/notes.json …
python3 "$SKILL_DIR/scripts/verify_notes.py" /app/work/outline/outline.json /app/work/notes.json --out /app/work/qa_report.json --strict
python3 "$SKILL_DIR/scripts/make_result.py" finalize --case /input/case.json \
  --outline /app/work/outline/outline.json --notes /app/work/notes.json \
  --qa /app/work/qa_report.json --out /app/output/result.json
python3 "$SKILL_DIR/scripts/make_result.py" validate --case /input/case.json --result /app/output/result.json
```

## 示意输出（节选，**非正式结果**）

`search_source section`：
```json
{"blocks": [{"anchor": "p1-b03", "page": 1, "role": "body", "section": "Abstract",
  "text": "We propose a new architecture…"}], "truncated": false, "next_anchor": null, "chars": 183}
```

`notes.json`（节选）：
```json
{"paper_card": {"research_question": {
  "summary": "能否仅用注意力机制完成序列转导",
  "evidence": [{"anchor": "p1-b03", "page": 1, "quote": "We propose a new architecture…"}]}},
 "section_summaries": [{"section": "Abstract", "summary": "…", "transition": "…",
  "evidence": [{"anchor": "p1-b03", "page": 1, "quote": "…"}]}],
 "knowledge_points": [{"canonical_name": "Multi-Head Attention", "aliases": ["MHA"],
  "definition": "…", "evidence": [{"anchor": "p4-b02", "page": 4, "quote": "…"}]}]}
```

`verify_notes`：
```json
{"all_passed": true, "error_count": 0, "warning_count": 1,
 "metrics": {"card_completeness": 1.0, "section_coverage": 0.857,
             "knowledge_points": 5, "evidence_total": 19, "evidence_pass_rate": 1.0}}
```

`result.json`（节选）：
```json
{"case_id": "demo-001", "status": "success",
 "status_reason": "structured notes verified (19 anchors passed); 1 declared uncertainty item(s)",
 "artifacts": {"notes_md": "notes.md", "notes_json": "notes.json", "qa_report_json": "qa_report.json"}}
```

`notes.md`（节选）：
```markdown
## 1. 论文卡片（Structured Paper Card）
| 字段 | 内容 | 原文锚点 |
|-|-|-|
| **研究问题** | 能否仅用注意力机制完成序列转导 | `p1-b03`(p.1) |
```
