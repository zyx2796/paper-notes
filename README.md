# paper-notes — Evidence-Anchored Structured Paper Notes

把一篇真实论文变成**章节对齐、字段齐备、锚点可回链、可复核**的结构化笔记的 Agent Skill。

## 它解决什么

通用"读论文"Agent 的三类失败：笔记骨架套模板而非论文原生结构；数字与结论靠模型记忆漂移；出处只有"见第 3 节"式笼统指引。本 Skill 用确定性脚本包住模型概括：

- **对得上**：`extract_outline.py` 从 PDF/MD/TXT 提取论文原生章节骨架（版面管线：双栏窄缝、共享基线双栏行切割、多行标题合并、题注挂接），笔记必须按此顺序组织且主体章节覆盖率 ≥80%（脚本强制）。
- **留得住**：6 字段论文卡片（研究问题/数据/方法与前提条件/主要发现/结论/局限），原文没写的进 `not_reported`，不编造。
- **找得回**：每条笔记挂 `pN-bM` 锚点 + 页码 + 逐字引文；`verify_notes.py` 7 维确定性核验（锚点存在性、页码一致、引文滑窗逐字、双向数字 token 保真、prose 数字溯源、知识点去重、占位符）。
- **用得上**：交付 `notes.md`（人读）/ `notes.json`（机读）/ `result.json`（case 合同齐备）；诚实状态机保证 QA 未过绝不标 `success`。

## 快速开始

```bash
pip install pymupdf          # 唯一硬依赖
python3 scripts/selftest.py  # 28 项回归 + 8 项对抗，应 28/28 PASS

python3 scripts/extract_outline.py paper.pdf --out work/outline
python3 scripts/search_source.py section work/outline/outline.json --name "Methods" --max-chars 6000
# …按 references/field_dictionary.md 写 notes.json…
python3 scripts/verify_notes.py work/outline/outline.json notes.json --out qa_report.json --strict
python3 scripts/make_result.py finalize --case case.json --outline work/outline/outline.json \
  --notes notes.json --qa qa_report.json --out output/result.json
python3 scripts/make_result.py validate --case case.json --result output/result.json
```

完整流程与预算分配见 `SKILL.md`；字段定义见 `references/field_dictionary.md`；异常处置见 `references/failure_modes.md`；实测数据见 `references/benchmark_results.md`；最小示例见 `examples/minimal_example.md`。

## 文件结构

```
SKILL.md                        # Agent 入口：用途/流程/预算/异常
scripts/
  extract_outline.py            # 骨架提取（0 模型请求），退出码 0/2/3
  search_source.py              # 分节精读 + 截断续读协议 + 关键词搜索
  verify_notes.py               # 7 维反幻觉核验，错误码定位
  make_result.py                # init/finalize/validate 诚实状态机
  selftest.py                   # 28 项回归与对抗自测
  pdflens/                      # 版面解析库（栏检测/阅读序/结构/表格/公式/OCR）
references/                     # 字段字典/方法原理/异常手册/基准
examples/                       # 最小调用示例（示意输出）
environment/resources.yaml      # 资源清单
```

## 自测

```bash
python3 scripts/selftest.py     # 期望输出 28/28 checks passed
```

## 适用范围与限制
- 输入：文本层 PDF（扫描页走 OCR 或诚实失败）、Markdown、纯文本；
- 加密 PDF 退出码 2，需要密码时不猜测；
- 章节名匹配为子串级；公式不做重排；OCR 页引文需人工复核。

## 2026-12-03 加固增补（v1.1）
- 版面管线新增三防护：**首字下沉回收**（28pt 独立单字符行并入同视觉行正文，防首字母丢失导致引文核验失败）、**ONLINE/STAR METHODS 救援**（Nature 式巨型 reference 块内嵌方法节拆回章节树，原锚点全保留、新锚点 `r1/r2` 后缀）、**Table 开头方法叙述误判图注防护**（METHOD_NARRATIVE_RE 降级为正文）。
- 新增 `scripts/benchmark_compare.py` 维护工具：多轮耗时/段落噪声/raw-PyMuPDF 基线对照/`search_source` 分页覆盖率消融。
- 分页消融实测（合成 Results 7614 字符）：单次 6k 调用覆盖 **67.45%**，遵守 `truncated`/`next_anchor` 续读 **100%**（2 轮）——续读协议的量化依据。
- 回归：`selftest.py` 28/28 通过；三夹具段落噪声均为 0（未处理原生块噪声 3–6）。详见 `references/benchmark_results.md`。
