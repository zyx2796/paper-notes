# 异常识别与处置手册（Failure Modes）

| 现象 | 识别信号 | 处置 |
|-|-|-|
| 加密 / 权限受限 PDF | `extract_outline.py` 退出码 2，stdout 含 `encrypted_hint: true` | 向用户要密码或未加密副本；**不猜测**；result 状态 `refused` 或 `failed` 并写明原因 |
| 扫描件（无文本层） | probe 无 tesseract 且 extract 退出码 3（"only N chars extracted"）；有 tesseract 时 OCR 页列入 `quality.scanned_pages` | 无 OCR：`status: failed` + 建议提供文字版；有 OCR：正常出笔记，但把 OCR 页的引文在 `uncertainty` 标注"需对照页面图像复核" |
| 超长论文（>预算） | reading_brief 出现 "max_pages cap applied" 警告 | 对正文核心章节完整出笔记；被截断部分列入 `uncertainty`；不要静默假装读完 |
| 双栏错序 / 窄栏缝 | layout 警告；reading_brief 章节页码跳跃异常 | pdflens 管线自动修复；若章节顺序仍可疑，用 `search_source search` 交叉核对关键词页码 |
| 章节识别失败（无标题/乱码标题） | sections 数为 0 或 1，或标题明显非章节 | 按 CORE_BODY_SECTIONS 词表人工对齐；在 `uncertainty` 记录"章节由推断对齐" |
| 原文无明确 limitations | 卡片 limitations 为空 | 填 `not_reported`；不要把 Discussion 普通句包装成局限（核验器 `weak_limitation_evidence` 会提示） |
| QA 反复失败（2 轮后仍有 error） | `verify_notes --strict` 退出码 1 | 保留 `status: partial` + `status_reason` 列出未解决错误码；诚实交付优于编造 |
| 表格数字被拆散 | 关键数值在 table 块而非 prose | 直接引用 table 块锚点；evidence 的 quote 可为表格行文本 |
| 公式/图表缺失 | reading_brief captions 为 0 或 formulas 空 | 在 `uncertainty` 记录"图表未在文本层出现（可能为纯图）"；不编造图表内容 |
| 非 ASCII 乱码 / 连字损坏 | unicode 警告；引文比对失败率升高 | quote 优先从 outline blocks 原样复制（含连字符），不要"修复"后再引用 |

## 通用原则
1. **材料缺失、无法判断、运行失败三者分开说明**，分别进 `not_reported` / `uncertainty` / `status_reason`。
2. 任何被脚本拦截的错误都说明笔记与原文不一致——修笔记，不修核验器。
3. `--strict` 下未全过不得 `success`；这是特性不是 bug。
