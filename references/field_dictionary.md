# 字段字典（Field Dictionary）

`notes.json` 的每个字段、类型、必填性与判定边界。**机器可判定** = 脚本能客观核验；**人工确认** = 需要阅读判断，核验器只给 warning。

## 顶层结构

| 字段 | 类型 | 必填 | 判定 | 说明 |
|-|-|-|-|-|
| `title` | string | 是 | 机器 | 论文标题（与 outline 首节一致时最佳） |
| `paper_card` | object | 是 | 机器 | 6 字段论文卡片，见下 |
| `section_summaries` | list | 是 | 机器 | 按论文原生章节顺序；覆盖率 ≥80% 强制 |
| `knowledge_points` | list | 是 | 机器 | 去重后的概念/变量/方法条目 |
| `not_reported` | list | 建议有 | 机器 | 原文没有的信息（卡片字段为空时必须在此声明） |
| `uncertainty` | list | 建议有 | 人工 | 扫描模糊、OCR 不确定、跨节歧义等 |
| `conflicts` | list | 建议有 | 人工 | 原文内部数值/表述冲突 |

## evidence 条目（贯穿所有字段）

```json
{"anchor": "p3-b07", "page": 3, "quote": "原文逐字片段（≤200 字符，含关键数字）"}
```

| 键 | 规则 | 判定 |
|-|-|-|
| `anchor` | 必须存在于 outline.json 的 blocks；格式 `pN-bM` | 机器：missing_anchor |
| `page` | 必须与该 block 的真实页码完全一致 | 机器：page_mismatch |
| `quote` | 必须在所引 block 中逐字出现（滑窗相似度 ≥0.96 且无篡改词）；quote 中每个独立数字 token 必须在该 block 中存在 | 机器：quote_mismatch / number_unsupported |

## paper_card 六字段

| 字段 | 记录什么 | 典型来源章节 | 判定边界 |
|-|-|-|-|
| `research_question` | 论文要回答的问题（1-3 句） | Abstract / Intro 末段 | 机器仅查锚点/引文；措辞概括属人工 |
| `data_and_cohort` | 数据集、规模、划分、任务 | Experiments / Datasets | 数字必须溯源 |
| `methods_and_conditions` | 方法 + **让结论成立的前提条件**（超参、硬件、训练步数、预处理） | Methods / Setup | 前提条件不可合并进结论 |
| `key_findings` | 主要发现与数值（保留原文数字） | Results | 数字必须溯源；不得重新计算 |
| `conclusions` | 作者的核心结论 | Conclusion | 区分"作者声称"与"数据支持" |
| `limitations` | 局限与适用边界；原文明确写出时 quote 应含 limitation/cue 词 | Discussion / Limitations | 无 cue 时核验器给 `weak_limitation_evidence` warning |

任一字段原文未报告时：字段留空 + 在 `not_reported` 声明 `{"field": "limitations", "note": "正文未设 limitations 章节"}`。**禁止编造。**

## section_summaries 条目

```json
{"section": "Results", "summary": "本节目的与要点", "transition": "承接上节…引出下节…",
 "evidence": [{"anchor": "...", "page": N, "quote": "..."}]}
```

- `section` 必须匹配论文原生章节名（子串匹配即可）；顺序必须与原文一致（`section_order_mismatch`）；
- 主体章节（Abstract/Intro/Methods/Results/…，不含 References/Acknowledgements）覆盖率 <80% 判错（`insufficient_section_coverage`）；
- 引文块属于其他章节时给 `cross_section_evidence` warning。

## knowledge_points 条目

```json
{"canonical_name": "Multi-Head Attention", "aliases": ["MHA"],
 "definition": "…（含关键事实）", "evidence": [...]}
```

- `canonical_name` 与所有 `aliases` 在全局唯一（`duplicate_knowledge_point`）；
- 缩写条目优先用 `extract_outline` 产出的 acronyms 表核对展开式；
- definition 中数字同样受 `summary_number_unsupported` 约束。

## 机器判定 / 人工确认总表

| 检查 | 级别 |
|-|-|
| 锚点存在、页码一致、引文逐字、数字溯源、章节顺序与覆盖、字段完整性、去重、占位符 | 机器（error，阻断 success） |
| 跨节证据、弱局限性证据、OCR 质量 | 机器（warning） |
| 概括是否忠于原意、transition 是否合理、知识点的信息价值 | 人工 |
