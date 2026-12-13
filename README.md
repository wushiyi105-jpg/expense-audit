# 报销补件核对（expense-audit）

把一批差旅、餐费与办公单据按公司报销制度核验成**可报金额、不可报原因与逐单补件清单**，并产出可直接转发给报销人的补件说明。

本仓是 `next40-20261210` 批次第 39 个独立项目，不做通用聊天壳。

## 阶段

阶段 C：运行时模型真实参与核心任务，程序负责所有硬判定；Agent 先查只读工具，再交六字段终稿。当前版本 0.3.0（阶段 B 基线 0.2.0）。

- 程序算：逐单结论（通过 / 待补件 / 不可报销）、异常项、金额汇总、预算余额与缺口、补件截止日。
- Agent 取证：七个只读工具（`audit_overview`、`receipt_detail`、`budget_detail`、`gap_detail`、`rule_detail`、`time_detail`、`audit_candidates`），最多 5 步，final 前至少两个不同工具。
- 模型写：每张单据的异常归因、补件说明、风险提示与总摘要，必须回显程序判定，24 项门禁逐项校验。
- 确认重放：重新计算每个工具 observation 的 sha256、计划与终稿摘要；任一项不一致即拒绝。
- 无模型、超时、非法输出、门禁不过一律显式失败，不落库。

## 核心模型任务

> 对核验出的报销异常做归因，并写出可执行的补件说明

正式产物：报销补件核对单（Markdown 报告 + 机器可读补件包）。

## 快速开始

```bash
pip install -e ".[dev]"
export EXPENSE_AUDIT_MODEL_BASE_URL=https://api.example.com/v1
export EXPENSE_AUDIT_MODEL_API_KEY=...
export EXPENSE_AUDIT_MODEL_NAME=...
python -m expense_audit intake examples/expense-audit-case.json --out build/draft.json
python -m expense_audit run examples/expense-audit-case.json
python -m expense_audit show EXP-XXXXXXXXXXXX
```

## 阶段 C 工具链

| 工具 | 参数 | 返回 |
| --- | --- | --- |
| `audit_overview` | 无 | 批次、员工/公司、预算、四类计数、金额总量、五项锚点、补件截止、逐单摘要 |
| `receipt_detail` | `receipt_id` | 单据完整事实与对应规则 |
| `budget_detail` | 无 | 预算、金额总量、`short`、E-BUD-01 |
| `gap_detail` | `gap_id` | 缺口、所属单据、关联规则与补件口径 |
| `rule_detail` | `rule_id` | 规则原文 |
| `time_detail` | `receipt_id` | 发生日、基准日、已过天数、90 日时限、是否逾期、补件截止 |
| `audit_candidates` | 无 | 全部单据结论、异常标签、必需补件与金额 |

计划器只接受 `tool` 与 `final` 两种动作；最多 5 步；final 前至少两个不同工具；final 输出必须过 24 项门禁。确认时逐工具重算 observation 与 sha256，并对计划、终稿、事实三摘要做证明校验。

## 硬事实口径

| 判定 | 口径 | 依据 |
| --- | --- | --- |
| 无合规发票 | 收据或无票支出 → 不可报销，需合规发票 | E-INV-01 |
| 抬头不符 | 发票抬头与公司名称规范化后不一致 → 待补件，需重开 | E-INV-02 |
| 发票重复 | 同一发票号码出现两次及以上 → 两张都不可报销 | E-INV-03 |
| 超过时限 | 费用发生日至基准日超过 90 天 → 不可报销，需逾期说明 | E-TIME-01 |
| 超出费用标准 | 住宿 > 500 元/晚 或 餐费 > 100 元/天 → 待补件，需超标说明 | E-STD-01 |
| 超过单张限额 | 单张发票 > 5000 元 → 待补件，需大额审批单 | E-STD-02 |
| 明细金额不符 | 发票金额与明细合计不一致 → 待补件，需明细清单 | E-SUM-01 |
| 预算不足 | 可报 + 待补件金额 > 预算余额 → 需预算调整审批单 | E-BUD-01 |

判定优先级：有任一阻断项即「不可报销」，否则有提醒项为「待补件」，都没有为「通过」。金额一律用「分」整数计算，不使用浮点。

## CLI

| 命令 | 用途 |
| --- | --- |
| `intake` | 只做输入校验与程序核验摘要，不调模型 |
| `run` | 调模型 + 跑 24 门禁 + 落库（可 `--out` 导出记录） |
| `show` / `export` | 打印核对单；`--format md\|txt\|json` |
| `revise` | 只允许改 `attributions`（按单据）与 `summary`，改后重跑门禁 |
| `confirm` | 校验证明哈希后锁定 |
| `history` / `doctor` | 审计轨迹；版本、库、样例、模型配置检查 |

退出码：`2` 输入 / `3` 模型未配置 / `4` 超时 / `5` 输出不合规 / `6` 编辑被拒 / `7` 报告不存在 / `8` 已确认 / `9` 门禁未过 / `10` HTTP 失败。

## Web

八个页面：`/`、`/workbench`、`/reports/page`、`/intake/page`、`/agent/page`、`/page?report_id=`、`/settings/page`、`/about`。

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| GET | `/` | 首页：报告数、已确认数、累计门禁、最近清单 |
| GET | `/workbench` | 工作台：金额、预算、单据、补件一屏盘点 |
| POST | `/intake` | 程序核验摘要 |
| GET/POST | `/reports` | 最近记录 / 生成报告 |
| GET | `/reports/page` | 审核台账页 |
| GET | `/reports/{id}` | 记录 JSON（payload + 门禁 + Agent 计划） |
| GET | `/page?report_id=` | 核对单页 |
| GET | `/package/{id}` | 补件包纯文本 |
| GET | `/receipts/{id}` | 逐单结论与必需材料 |
| POST | `/edits` | 改归因或摘要 |
| POST | `/confirm` | 确认锁定（阶段 B 路径） |
| POST | `/agent/run` | 运行 Agent，落 Agent 记录 |
| GET | `/api/agent` | Agent 状态、工具数、最近记录 |
| POST | `/agent/confirm` | 重放工具与摘要后确认 |
| GET | `/runs` | 运行统计与最近记录 |
| GET/POST/DELETE | `/settings` | BYOK 读取 / 保存 / 清空 |
| POST | `/settings/probe` | 测试连通，一条最小请求 |
| GET | `/settings/page` | 模型设置页 |
| GET | `/about` | 能力与边界 |
| GET | `/sample` | 样例案件 |
| GET | `/healthz` | 健康检查 |

## 配置

| 变量 | 必填 | 说明 |
| --- | --- | --- |
| `EXPENSE_AUDIT_MODEL_BASE_URL` | 是 | OpenAI 兼容基址，不含 `/chat/completions` |
| `EXPENSE_AUDIT_MODEL_API_KEY` | 是 | 运行时密钥，禁止入库入仓 |
| `EXPENSE_AUDIT_MODEL_NAME` | 是 | 模型名 |
| `EXPENSE_AUDIT_MODEL_TIMEOUT` | 否 | 秒，默认 45 |
| `EXPENSE_AUDIT_DB` | 否 | SQLite 路径，默认 `build/expense-audit.sqlite3` |
| `EXPENSE_AUDIT_SYNTHETIC_EVIDENCE` | 否 | 设置后把报告、补件包、摘要写到该目录 |

## 门禁（24 项）

- G1 事实回显（5）：单据数、待补件与不可报计数、可报金额（分）、缺口数、申报总额（分）。
- G2 结论覆盖（4）：覆盖全单据且去重、顺序与程序排序一致、取值合法、结论与程序判定一致。
- G3 归因（4）：长度 40–140、点明全部异常标签、无承诺性用语、数字在白名单内。
- G4 补件说明（4）：长度 20–100、含全部必需材料、含动作词、预算不足时必须提到预算调整审批单。
- G5 摘要（3）：长度 120–400、含五项锚点、无禁用词且数字在白名单内。
- G6 结构（2）：八节齐全有序、单据表与补件表行数匹配。
- G7 风险（2）：2–4 条且等级合法、存在不可报单据时必须提示。

## 样例实算

`examples/expense-audit-case.json`：6 张单据 → 通过 1（R-02）、待补件 1（R-06）、不可报销 4（R-01/R-03/R-04/R-05）。

- 申报 15420.00，可报 1500.00，待补件 6800.00，不可报 7120.00
- 预算余额 5000.00，可报 + 待补件 8300.00 → 预算不足，需预算调整审批单
- 补件 9 项：R-01 重复发票 + 超标说明；R-03 合规发票；R-04 逾期说明 + 正确抬头 + 明细清单；R-05 重复报销说明；R-06 大额审批单；预算 1 项
- 补件截止 2026-12-21，24/24 门禁通过，报告约 8.0 KB，补件包约 3.5 KB

## 目录

```
expense_audit/domain/   spec / facts / model / gate / render / store / engine
                        tools / plan / agent / ai_settings
expense_audit/iface/    cli.py web.py
expense_audit/templates base + 8 页
tests/                  contract / facts / model / gate / flows / agent_stagec + 合成模型桩
scripts/ci_evidence.py  确定性、门禁失败、未配置三类证据
scripts/agent_evidence.py  Agent 4 步 3 工具、确认 v2、篡改链路共 8 次 HTTP
scripts/seed_ui.py      截图用本地库（一条 confirmed v2 Agent 记录 + demo BYOK）
```

Caspian Rhodes · GitHub @wushiyi105-jpg · BurkhardKellie@outlook.com
