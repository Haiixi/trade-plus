# PIR 2026-12-13-001 第 23 轮修复提示词：补齐回退门禁与真实执行恢复闭环

Prompt status: READY
PIR-Task: 2026-12-13-001-crypto-trade-lifecycle
PIR-Iteration: 23
PIR-Required: ["R23-1", "R23-2"]
目标交接状态: `READY_FOR_IMPLEMENTATION / PLANNED`
acp_source: null

## 接手与范围

你是本轮 B（修复实施者）。第 22 轮 A 评审 `CHANGES_REQUESTED`（80/100，整体 4/7，P1 0/3，AC-5/AC-6 均未通过）。先读[第 22 轮评审报告](../022/review-report.md)、[第 22 轮实施报告](../022/implementation-report.md)、[当前状态](../../state.yaml)、[计划](../../plan.md)。仓库根为当前工作区，分支 `features/261213-trend-smc-full-chain`；送审源码 `d9543760720dea51150e557558f281e76dc7656d`，报告提交/评审时远端 `69d510b66f2071d066f1fd76da43ab9fd766ca35`。开工先按 PIR 2.3.0 fetch、核对本地/远端/干净工作区。

- 只修复 F-29 残余、F-34、F-37，以及同链路 F-35、F-36 与 O-7；不扩大产品范围。授权路径延续：`apps/web/`、`tradepulse-bootstrap/`、`runtime/python/`、`scripts/e2e/`、`docs/superpowers/specs/`、`docs/superpowers/api/`，以及必要的新迁移（最高 V69，如需从 V70 起，不改历史）。
- **AC-7 保持 UNVERIFIED，不访问真实交易所/测试网，不读取或使用真实凭据/真实资金，不开启真实执行开关。** 不把 B 自验写成 A 独立结论。保留 P0（D3 仅本交易、归属不明不猜、停用、账务告警）和已关闭 F-22..F-32 能力，不得回退两阶段许可、行情截止、原子拒绝与持久游标。
- 只用隔离 PostgreSQL、测试凭据、加密替身、本地回环 HTTP 证明。README/设计/API、`iterations/023/implementation-report.md`、`iterations/023/evidence/` 是 B 写域；不改 A 的历史评审、提示词、状态历史。源码先提交并推送，再写报告；报告须有 `# 实施报告`、`## 状态`（真实终态）、`PIR-Checks: {"R23-1":"PASS","R23-2":"PASS"}`（未达成则如实 FAIL/BLOCKED）。

## 必须关闭的发现

### R23-1（AC-5）

1. **F-29 残余（P1）——回退执行模式没有和 exact 策略同层保护。** `ExecutionModeService.java:36-61` 可回退到 account+instrument 或 account 默认；`ExecutionModeGuard.java:109-123` 只锁回退层，`RealExecutionPermitService.java:551-660,884-886,1338-1353` 仅 exact 策略行互斥，`compareGate` 仅比单一 `executionMode`。请把 exact 与所有实际参与解析的回退层纳入同一锁域和 gate 版本/值比较，使任一层写入原子失效受影响旧许可。必须用真库/确定性交错覆盖：旧 token 于 issue 后改变 account+instrument 或 account 默认模式 → consume 拒绝；重新准入按新模式；无影响层变更仍允许；合法 CLOSE 减仓不被误杀，外部写次数为 0。
2. **F-34（P1）——NULL allocation 意图/持仓不占回退桶。** `RealExecutionAdmissionService.java:1006-1096,1104-1154` 的 `checkBucket` 与 `bucketUsedMarginLocked` 都按 `allocation_id=:bucketId`，NULL 不命中。`PaperService.java:526-531,628,700-706` 可在 task 非空时产出 NULL allocation 意图/订单；`runtime/python/tradepulse_runtime/execution_engine/db.py:1902,1966-1984` 又把 NULL 意图的分仓复制到真实成交持仓。请让回退桶统计包含 NULL allocation 但归本任务/桶的待单意图与已成交持仓，在设计允许的键（task/strategy/account 等）下与正数分仓同口径；签发与消费在同一锁序下都计入，不能漏、不能重复数或把别任务算入。补两不同合约共享同一回退桶、NULL + 非 NULL 混合、已有成交持仓占额、并发签发/成交、非本桶不误伤与合法 CLOSE 测试，真库/确定性交错验证不超额。同步设计/API；如需迁移写 V70+ 并注明回填。
3. **F-36（P2）** `RealExecutionPermitService.java:568,600-660,696` 在取锁前捕获 `now` 并用于过期判断；锁后重取时钟，加临界到期测试。**O-7** 在设计和 API 文档补齐 `ADMISSION_CONSUME_UNAVAILABLE`、`PERMIT_CONSUMED_NOT_SENT` 的语义及客户端行为，Web 映射同步说明。

### R23-2（AC-6）

1. **F-37（P1）——`mark_submitted` 已提交、POST 未发生/结果未知时永久 UNKNOWN。** 当前 `real_execution.py:1146-1167` 先 `db.mark_submitted` 并 commit，再 `_place_once`、`_persist_place_result`；若两步间崩溃或 POST 网络失败且交易所未收到，订单 SUBMITTED、意图从未发送却进入 `SENDING_TIMEOUT`→UNKNOWN。`_reconcile_one` `:2363-2423` 超 60 秒转 UNKNOWN，`:1864-2069` 只扫描，`:1803-1814` 未匹配只安排重试，永久保留 UNKNOWN。B 报告 `iterations/022/implementation-report.md:244` 已承认。请设计并实施可证明不重复真实下单的恢复闭环：区分“本地准备提交”与“已经开始外部 POST/交易所可能受理”，任何普通崩溃/超时/丢响应后，订单与意图都要收敛到一致终态，不能以无限 UNKNOWN 代替处理。若采用同 `clOrdId` 幂等重发，必须先有可靠交易所契约/离线契约测试证明同号仅一笔且查询最终一致；没有该证据不得自动重发。若仍无法判定，应进入明确的人工处置终态而非无限 UNKNOWN，并提供确定性证据/动作使其能闭环。说明状态机、提交顺序、兼容迁移及对外数据。**必须故障注入**：mark_submitted 提交后、POST 前、POST 中、收到 Accepted 后各崩溃点，以及丢响应且交易所已受理/未受理；断言无永久 UNKNOWN、至多一次外部成交、订单与意图一致、重启可继续且不重复发送。保留原有 F-32 所有交错测试。
2. **F-35（P2，同 F-33 链路）——fills 二分重复计数可永久 PAGINATION_INCOMPLETE。** `real_execution.py:1959-1961` 每页都 `rows_scanned += len(rows)` 且持久化，父页分为两个时间窗后重叠行再次累计；`deepcoin.py` 的 `MAX_FILL_ROWS=100000` 被过早耗尽，失败又写 `read_failures` 并保留 scan，后续每轮命中阈值，退避不解除。改为按唯一 tradeId/唯一覆盖区间计量并确保大历史能完成或明确继续推进，不把重复扫描误判为超限；提供重复窗、跨页边界、大量 fills 的有界查询测试。另对 history `_history_oldest_c_time_ms < created_ms` 的提前停止（`:2029-2038`）加异常/clock/cTime 缺0/乱序边界测试与说明，避免错误提前停止导致永久无匹配。同时给出较大历史/持续 ReadFailed 下领单、强平最大延迟实测，继续保留 F-25 分页完整性与迟到成交吸收。

## 交付与验证

- 运行相关 Java focused/全量（隔离 DB）与 Python focused/集成/全量、Web 相关回归，保留原始日志路径与命令。新增测试必须能在旧实现上失败；报告映射 R23-1/R23-2 每一条到文件行、测试名和实际结果，明确区分 A/B 证据与真库实测限制。
- A 第 22 轮独立 focused 证据为 139 passed in 31.84s（`iterations/022/evidence/review-r22-independent-python.txt`）；A 未独立跑 Java/PG，本轮仍按独立核验报告为准。
- 完成源码提交并推送后再写 `iterations/023/implementation-report.md` 与 `iterations/023/evidence/`，更新 `state.yaml` 只改 B 字段，交回 A 评审。所有真实执行默认关闭；AC-7 UNVERIFIED。
