# 可审计证据清单

检索任务必须生成JSON证据清单。它用于证明年份口径、检索范围、题录核验、论点支持和采用判断真实完成；不能用最终文字报告代替。

## 一、运行信息

`run` 至少包含：

- `query_date`：实际查询日期，格式为 `YYYY-MM-DD`。
- `cnki_access`：`cnki-live`、`public-portal`、`user-export` 或 `unverified`。
- `year_window`：`start`、`end`、`source` 和 `conflicts`。`source`说明最终窗口来自用户、项目还是技能默认。采用技能默认时填 `skill-default`，起止年填 `2019` 和 `2023`。没有冲突时，`conflicts` 保留空数组。
- `search_log`：每条记录包含 `claim_id`、实际检索式 `query` 和检索到的结果范围 `result_scope`。不得只写关键词，不记录检索范围。

年份优先级为“用户当次明确要求 ＞ 当前项目有效规则 ＞ 技能默认”。采用其他窗口时，记录实际依据和差异。

## 二、证据槽位

`claims` 中每项至少包含：

- `claim_id`、`target_sentence`、`claim_type`。
- `research_object`、`management_issue`、`mechanism`、`boundary`、`evidence_needed`。
- `sources`：候选期刊、一手官方来源或证据缺口。

期刊来源使用 `source_type: journal`。通过硬门槛的候选必须记录四项纯相关度分数 `direct_support`、`research_object`、`management_issue`、`boundary` 及其合计 `total`；采用文献还必须包含完整题录、CNKI链接或记录ID、查询日期、支持原句与位置、可证明的一句话、支持等级、外推风险、核心标识来源及目录版本，以及撤稿、勘误、网络首发和正式刊版状态。

被引次数 `citation_count` 和下载次数 `download_count` 为可选字段。取得数字时分别记录 `value`、`source`、`query_date` 和 `verified`。未取得时可省略，或将 `value` 设为 `null` 并以 `note` 说明原因。数字缺失不影响文献采用。

本用户论文文末默认全为 `[J]`，具体执行 [文末文献类型规则](../SKILL.md#本用户论文的文末文献类型规则)。证据清单中的官方来源可以用于事实核验，但不等于获准进入文末表，不计入用户要求的期刊篇数。

一手政策、法律法规、标准和官方统计使用 `source_type: official`，记录发布机关、发布日期、官方链接、效力状态、核验日期和能够证明的事实，不套用期刊相关度评分。

没有达标来源时使用 `source_type: evidence_gap`，记录缺口原因和下一步，不用低相关文献填充。

支持原句与位置用于内部核验，不得直接复制进论文正文；正文表述遵守 [正文引用表述](../SKILL.md#正文引用表述)，文末参考文献仍完整保留作者姓名。

整篇检索或整组复审时，每项 claim 另填 `claim_role`（`core` 或 `supporting`），并使用 `--whole-paper`。核心项列出需要期刊证据的专业判断。作者自己的方案、合同特约或单位事实按各自证据核验，不要求期刊替其背书。旧清单做整篇复审时按原稿补录角色。核心项须有关联到该项且已采用的 direct 或 mechanism 期刊证据；机制迁移须在 boundary 中写清共同条件。未覆盖时保留缺口并报告部分结果。脚本仅检查声明，复核者还须对照原稿检查核心项有无遗漏、辅助事实是否被误列为核心。

## 三、交付门槛

运行：

`python scripts/validate_evidence_ledger.py 证据清单.json`

只有返回 `ok: true` 才能把清单中的 `adopted` 来源写入最终参考文献。校验通过只证明字段和硬门槛记录完整，不能替代人工核对摘要、全文和目标句的真实语义关系。
