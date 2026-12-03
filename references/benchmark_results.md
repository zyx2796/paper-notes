# 本地实测基准（Benchmark Results）

所有数字来自本仓库脚本在本机实际运行（Windows, Python 3.13, pymupdf），可按命令复现。**非平台正式案例结果。**

## 真实公开论文，端到端管线

三篇公开论文（arXiv 经典模型论文：Transformer / BERT / ResNet，15/16/12 页双栏 PDF）：

| 论文 | 页数 | 提取耗时 | sections(主体) | QA 结果 | 覆盖率 | 证据条 | 证据通过率 | result 状态 |
|-|-|-|-|-|-|-|-|-|
| Transformer (attention) | 15 | ~5 s | 11 (10) | 全过 | 100% | 15 | 1.000 | success |
| ResNet (resnet) | 12 | ~4 s | 15 (14) | 全过 | 92.9% | 17 | 1.000 | success |
| BERT (bert) | 16 | ~8 s | 14 (13) | 3 错误（见下） | 69% | 15 | 1.000 | partial |

复现方式：`extract_outline.py paper.pdf --out o/` → 程序化生成逐节摘要笔记（每节引用该节首个长段落逐字 quote）→ `verify_notes.py` → `make_result.py finalize`。

**BERT 案例的 3 个错误恰好演示核验器的价值**（自动化摘要生成器的缺陷被全部拦截）：
1. `section_order_mismatch`——短章节名（"BERT"）子串匹配到首次出现的同名词章节，提示笔记必须用完整章节标题；
2. `insufficient_section_coverage`（69% < 80%）——子章节未覆盖；
3. `summary_number_unsupported`（"201"）——自动摘要把 "2014" 截断在 quote 边界外，数字失去原文支撑。

## 反幻觉核验对抗集（selftest 内置，28/28 通过）

`python3 scripts/selftest.py` 在合成论文夹具上运行 28 项检查，其中 8 项为对抗性笔记草稿，全部被正确拒绝并给出定位错误码：

| 对抗场景 | 检出错误码 |
|-|-|
| summary 编造数字（41.9 BLEU 原文无） | summary_number_unsupported |
| 引文改词（transduction→text transduction） | quote_mismatch |
| 不存在的锚点 p99-b99 | missing_anchor |
| 页码谎报（p1 块标 p7） | page_mismatch |
| 知识点别名撞车（Multi-Head Attention ×2） | duplicate_knowledge_point |
| 占位符 TODO | placeholder_found |
| 主体章节覆盖 2/6 | insufficient_section_coverage |
| 全部证据清空 | no_evidence |

另含：加密 PDF 退出码 2 + 提示、扫描件诚实失败、MD 路径章节提取、search_source 截断续读、make_result 状态机（QA 不过必为 partial / QA 过才 success / validate 拦截 null 合同字段）。

## 阅读序修复（继承自 pdflens 版面管线）

在共享基线的合成双栏夹具上（左右栏同一基线交替出现，最难的双栏陷阱），pdflens 的阅读序准确率 1.000，`get_text("text")` 原始顺序 0.583（synthetic oracle fixture，见 paper-reader 仓库 bench 数据）。

## 边界与声明
- 以上为本地可复现测试，用于证明方法有效性与核验器拦截能力；平台 3 个固定案例的表现以平台运行结果为准；
- benchmark 脚本生成的笔记是"逐节首段"的最小自动化笔记，不代表模型精读后的笔记质量上限。
