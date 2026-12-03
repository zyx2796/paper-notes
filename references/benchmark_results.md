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

## 版面加固三防护 + 分页消融（2026-12-03 增补，`benchmark_compare.py --runs 2 --baseline` 实测）

本轮从姊妹参考实现移植三项版面加固，全部经对抗合成夹具验证并通过全量回归：

### 2.1 分页覆盖率消融（合成 `long_paper.pdf`，Results 7614 字符，3 页）

| 读取方式 | 覆盖率 | 轮数 |
|---|---|---|
| 单次 `--max-chars 6000` 调用 | **67.45%** | 1 |
| 遵守 `truncated`/`next_anchor` 分页续读 | **100%** | 2 |

→ SKILL.md 第 3 步强制检查 `truncated` 的量化依据：不做续读时 1/3 的 Results 被静默丢弃，笔记数字锚点必然失配。

### 2.2 三项加固的对抗验证（合成夹具）

| 加固 | 夹具手法 | 实测结果 |
|---|---|---|
| **首字下沉回收** | 28 pt 独立单字符行 `W` 与 11 pt 正文行同视觉行 | 合并为 `We report a synthetic study…`，逐字引文可核验；无回收时首字母丢失、该段引文核验必然失败 |
| **ONLINE METHODS 救援** | Nature 式巨型 reference 块（800+ 字符）内嵌整节 Online Methods | 拆为 References（原锚点 `p2-b02` 保留）+ 标题（`p2-b02r1`）+ 方法正文（`p2-b02r2`），章节树新增节点，原锚点全部仍可解析 |
| **Table 方法叙述防护** | `Table 4. For the assay, samples were cross-linked…` 开头且 >300 字符 | METHOD_NARRATIVE_RE 命中即降级为正文，不再被误判为图注饿死 Methods 节 |

回归：`selftest.py` 28/28 通过；三夹具（long/rich/adversarial）段落噪声（长度<20 且无句末标点）均为 **0**，而未处理的 PyMuPDF 原生块噪声为 3–6。

复现：`python3 scripts/benchmark_compare.py long_paper.pdf rich_paper.pdf adversarial.pdf --runs 2 --baseline`

## 边界与声明
- 以上为本地可复现测试，用于证明方法有效性与核验器拦截能力；平台 3 个固定案例的表现以平台运行结果为准；
- benchmark 脚本生成的笔记是"逐节首段"的最小自动化笔记，不代表模型精读后的笔记质量上限。
