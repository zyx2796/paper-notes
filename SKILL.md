---
name: weekly-skill
description: "Section-aligned, evidence-anchored structured paper notes. Use whenever a task asks to summarize a research paper (PDF/Markdown/text) into reusable notes - a 6-field paper card, section-by-section summaries that follow the paper's own chapter order, a deduplicated knowledge-point list, and per-note anchors (pN-bM + verbatim quotes) that trace back to exact source blocks. Wraps note writing in deterministic extraction and a 7-dimension anti-hallucination verifier so every number and quote can be proven against the original text."
---

# 文献总结与结构化笔记 Skill（Evidence-Anchored Structured Paper Notes）

本 Skill 把"给论文、出笔记"拆成**确定性提取 → 按节精读 → 结构化笔记 → 反幻觉核验 → 合同化交付**五段，核心思路是：**大模型只负责概括，事实骨架与核验全部由脚本保证**。围绕题目的四个核心要求给出对应能力：

| 要求 | 能力 |
|-|-|
| 对得上（章节对齐） | `extract_outline.py` 提取论文**原生**章节骨架（字体几何 + 编号模式 + PDF 内嵌 TOC 三信号融合），笔记必须按此顺序组织，核验器强制 ≥80% 主体章节覆盖 |
| 留得住（字段齐备） | `references/field_dictionary.md` 定义 6 字段论文卡片 + 知识点条目 + not_reported/uncertainty/conflicts 诚实边界 |
| 找得回（锚点回链） | 每条关键笔记挂 `[pN-bM]` 锚点 + 页码 + 逐字引文；`verify_notes.py` 逐条核验锚点存在性、页码一致性、引文逐字性 |
| 用得上（可复用） | 产出 `notes.md`（人读）、`notes.json`（机读）、`result.json`（合同字段齐备）；知识点含别名，可检索 |

## 组件

1. **`scripts/extract_outline.py`**（0 次模型请求）：PDF 走 pdflens 版面管线（双栏窄缝检测、阅读序修复、多行标题合并、**首字下沉回收**、**Nature 式 ONLINE/STAR METHODS 被吞进巨型 reference 块的救援拆分**（拆分后原锚点全部保留，新增锚点用 `r1/r2` 后缀）、**Table 开头的方法叙述误判图注防护**、图表题注挂接、扫描页 OCR 兜底、加密 PDF 安全退出码 2），MD/TXT 走标题正则路径，产出 `outline.json`（blocks 含锚点/页码/角色/所属章节、sections、captions、缩写词表、局限性线索、质量警告）与 `reading_brief.md`。
2. **`scripts/search_source.py`**：按节/关键词/锚点定向读原文，显式返回 `truncated` 与 `next_anchor` 支持续读，杜绝长章节静默截断。
3. **`scripts/verify_notes.py`**：7 维确定性核验（章节对齐与覆盖率、卡片字段完整性、锚点与页码、引文逐字 + 双向数字保真、prose 数字溯源、知识点去重、占位符清零）。
4. **`scripts/make_result.py`**：先写 `partial` 骨架防超时；finalize 渲染 `notes.md`/`notes.json`/`qa_report.json` 并组装 `/app/output/result.json`；**未跑 `--qa` 或 QA 有错严禁升级 `success`**；validate 拦截未申报的 null 合同字段。
5. **`scripts/benchmark_compare.py`**（维护工具，不进主流程）：多轮提取耗时、段落噪声计数、raw-PyMuPDF 基线对照与 `search_source` 分页覆盖率消融；任何脚本改动后先跑 `selftest.py` 再跑 `benchmark_compare.py --runs 2 --baseline`，两绿才算回归干净（基准数据见 `references/benchmark_results.md`）。

## 路径与预算原则（64 请求 / 900 秒 / 16384 token）

- Skill 目录：`SKILL_DIR=${SKILL_DIR:-/skills/weekly-skill}`
- 输入：`/input/case.json`、`/input/task.md` 及实际论文文件（**以实际文件内容为事实依据，不按文件名/标签脑补**）
- 工作目录 `/app/work`；输出目录 `/app/output`
- 依赖：`pymupdf`（唯一硬依赖，纯 wheel）；`tesseract`/`poppler-utils` 可选兜底

## 6 步执行流程

### 第 1 步：读任务边界，落盘 partial 骨架（预算 ≤ 4 请求）
```bash
SKILL_DIR=${SKILL_DIR:-/skills/weekly-skill}
mkdir -p /app/work /app/output
python3 "$SKILL_DIR/scripts/extract_outline.py" --probe > /app/work/env_probe.json
python3 "$SKILL_DIR/scripts/make_result.py" init --case /input/case.json --out /app/output/result.json
```
读 `/input/task.md` 与 `/input/case.json`，确认 `case_id`、输入文件、`output_contract` 字段。

### 第 2 步：确定性提取论文骨架（预算 ≤ 3 请求）
```bash
python3 "$SKILL_DIR/scripts/extract_outline.py" <INPUT_FILE> --out /app/work/outline
```
读 `/app/work/outline/reading_brief.md`：章节清单（含页码）、图表题注、缩写词表、局限性线索、质量警告（扫描页/页数截断会在此显式声明）。

### 第 3 步：按章节定向精读（预算 ≤ 14 请求）
逐节读核心章节（Abstract / Introduction / Methods / Results / Discussion / Conclusion 等）。**必须检查 `truncated` 与 `next_anchor`**，截断则 `--start-anchor` 续读：
```bash
python3 "$SKILL_DIR/scripts/search_source.py" section /app/work/outline/outline.json --name "Results" --max-chars 6000
python3 "$SKILL_DIR/scripts/search_source.py" section /app/work/outline/outline.json --name "Results" --start-anchor p5-b12
python3 "$SKILL_DIR/scripts/search_source.py" search /app/work/outline/outline.json --q "limitation"
python3 "$SKILL_DIR/scripts/search_source.py" caps /app/work/outline/outline.json   # 图表题注清单
```

### 第 4 步：起草结构化笔记 `/app/work/notes.json`（预算 ≤ 14 请求）
严格按 `references/field_dictionary.md` 写：
- `paper_card`：6 字段各带 `evidence: [{"anchor","page","quote"}]`，quote 必须逐字复制；
- `section_summaries`：按论文原生章节顺序，含 `transition` 承接关系；
- `knowledge_points`：`canonical_name`/`aliases`/`definition` + evidence；
- `not_reported` / `uncertainty` / `conflicts` 诚实声明。
**规则：写进 summary 的每个数字都必须能在所引 block 的原文里逐字找到，否则换 quote 或删数字。**

### 第 5 步：7 维核验，最多回炉 2 轮（预算 ≤ 8 请求）
```bash
python3 "$SKILL_DIR/scripts/verify_notes.py" /app/work/outline/outline.json /app/work/notes.json \
  --out /app/work/qa_report.json --strict
```
退出码 1 时按 `qa_report.json` 的 `errors[].code`（`missing_card_field` / `unmatched_section` / `section_order_mismatch` / `insufficient_section_coverage` / `missing_anchor` / `page_mismatch` / `quote_mismatch` / `number_unsupported` / `summary_number_unsupported` / `duplicate_knowledge_point` / `placeholder_found` / `no_evidence`）回查原文修正 notes，重跑至通过。

### 第 6 步：交付与自查（预算 ≤ 4 请求）
```bash
python3 "$SKILL_DIR/scripts/make_result.py" finalize --case /input/case.json \
  --outline /app/work/outline/outline.json --notes /app/work/notes.json \
  --qa /app/work/qa_report.json --out /app/output/result.json
python3 "$SKILL_DIR/scripts/make_result.py" validate --case /input/case.json --result /app/output/result.json
```
自查清单：
- `result.json` 含 `case_id` 与全部 `output_contract` 字段，`validate` 返回 `valid: true`；
- `notes.md` 章节顺序与原文一致，关键笔记全部带 `[pN-bM]` 锚点；
- QA 未全过时 `status` 保持 `partial` 并在 `status_reason` 说明；未报告项在 `not_reported`，不写成事实。

## 异常处置（详见 references/failure_modes.md）
- **加密 PDF**：extract 退出码 2 + `encrypted_hint`，向用户要密码/未加密副本，不猜测；
- **扫描件**：无文本层页走 OCR 或诚实报 `status: failed` + 原因，OCR 结果在 uncertainty 中标注"需对照页面图像复核"；
- **超长文**：`--max-pages` 截断会在 quality.warnings 与 result.uncertainty 中显式记录；
- **双栏错序**：pdflens 布局管线修复，失败时 reading_brief 会警告；
- **首字下沉/巨型参考文献吞节**：extract 内置回收与救援；若 reading_brief 仍出现"某节内容异常短"，用 `search_source.py search --q "METHODS"` 核查；
- **原文未报告某字段**：填 `not_reported`，不编造。

## 参考文档与示例
- 字段字典与机器/人工判定边界：`references/field_dictionary.md`
- 方法原理与边界对比：`references/method.md`
- 异常识别与处置手册：`references/failure_modes.md`
- 本地公开论文实测基准：`references/benchmark_results.md`
- 最小调用示例（示意输出）：`examples/minimal_example.md`
- 自测（28 项回归 + 8 项对抗）：`python3 scripts/selftest.py`
