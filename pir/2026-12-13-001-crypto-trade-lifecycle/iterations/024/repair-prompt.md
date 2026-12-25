# PIR 2026-12-13-001 第 24 轮修复提示词：修正历史订单早停并收口恢复竞态

Prompt status: READY
PIR-Task: 2026-12-13-001-crypto-trade-lifecycle
PIR-Iteration: 24
PIR-Required: ["R24-1", "R24-2"]
目标交接状态: `READY_FOR_IMPLEMENTATION / PLANNED`
acp_source: null

## 接手与范围

你是本轮 B（修复实施者）。第 23 轮 A 评审 `CHANGES_REQUESTED`（86/100，整体 5/7，P1 1/3；AC-5 通过，AC-6 因 F-38 未通过）。先读[第 23 轮评审报告](../023/review-report.md)、[第 23 轮实施报告](../023/implementation-report.md)、[当前状态](../../state.yaml)、[计划](../../plan.md)。仓库根为当前工作区，分支 `features/261213-trend-smc-full-chain`；送审源码 `c43528f1002ea0f11b16b4eb4c2e3a1b00a5ccdd`，上一轮报告提交 `73e8c8ddcd76989e8e48b68ac3e372f434330080`。开工先按 PIR 2.3.0 fetch、核对本地/远端/干净工作区。

- 只修复 F-38，并收口 F-34 残余与 F-39；不扩大产品范围。授权路径延续：`apps/web/`、`tradepulse-bootstrap/`、`runtime/python/`、`scripts/e2e/`、`docs/superpowers/specs/`、`docs/superpowers/api/`，以及必要的新迁移（最高 V70，如需从 V71 起，不改历史）。
- **AC-7 保持 UNVERIFIED，不访问真实交易所/测试网，不读取或使用真实凭据/真实资金，不开启真实执行开关。** 不把 B 自验写成 A 独立结论。保留 P0（D3 仅本交易、归属不明不猜、停用、账务告警）和已关闭 F-22..F-37 的能力，特别保留 F-37 两阶段提交、人工处置、F-35 唯一计量以及本轮已通过的 F-29 全解析链许可、F-36 锁后时钟。
- 只用离线 fake/隔离 PostgreSQL/本地回环证明。README/设计/API、`iterations/024/implementation-report.md`、`iterations/024/evidence/` 是 B 写域；不改 A 的历史评审、提示词、状态历史。源码先提交并推送，再写报告；报告须有 `# 实施报告`、`## 状态`（真实终态）、`PIR-Checks: {"R24-1":"PASS","R24-2":"PASS"}`（未达成则如实 FAIL/BLOCKED）。

## 必须关闭的发现

### R24-1（AC-6）：F-38（P1）——history 翻页早停会跳过下一页真实匹配订单

- **问题**：`runtime/python/tradepulse_runtime/execution_engine/deepcoin.py:871-908` 的 `history_page(inst_id, after)` 按 **ordId 倒序**，`after` 是上一页最后的 ordId。`real_execution.py:2288-2341` 却在满页时依据 `_history_can_stop_early`（`:1932-1948`）只检查当页最老 `cTime < created_at - 300000ms` 就 `_finish_unknown_scan_no_match`，不请求下一页。`_history_oldest_c_time_ms` 只证明页内 cTime 非递增，不能证明下一页不会有目标；现有测试 `runtime/python/tests/test_real_execution_state_machine.py:3757-3807` 还明确把“第二页有匹配 `later-target` 却不请求”写成预期。
- **影响**：真实已受理/成交/撤单订单若落在后续页，每轮都会从第一页重扫、重复早停并被清空扫描游标；持续到默认 3600 秒后 `_recover_unknown` 将其误转 `MANUAL_REVIEW`。至少一小时无法自动绑定/入账，最终需要人工处理，违反 R23-2 与 F-35 的早停安全要求。
- **必须做到**：
  1. 不得仅凭页内或跨页 cTime 推定 `after=ordId` 翻页已到安全下界；除非能给出并核对外部接口明确保证的跨页排序契约，否则移除该提前停止，沿 `after` 继续到非满、游标耗尽或页上限。坏 cTime、页内乱序时继续翻页的现有测试保留。
  2. 把上述测试改为真正验证后续页目标可恢复（例如请求第二页并把 `later-target` 绑定得到一致终态），不能再断言跳过；新增一个确定性用例，使当前 `73e8c8d` 实现上会失败、修复后通过。
  3. 同步设计 `docs/superpowers/specs/2026-12-20-deepcoin-perpetual-real-execution-design.md`（§12/§18.5 等）与 API 中 history 排序、提前停止和边界语义，删除“页内 cTime 足够安全”的误导性表述；实施报告应明确此前 R23-2 自验结论不成立，不照抄旧 PASS。
  4. 回归现有 F-35 唯一成交计量、F-33 持久游标/退避、F-37 故障注入与迟到成交吸收；不得重新引入重复计数或永久 UNKNOWN。

### R24-2（AC-5/AC-6）：收口 F-34 残余与 F-39（均 P2）

1. **F-34 残余（P2）——锁后新增回退桶贡献者的旧快照窗口。** `RealExecutionPermitService` 的 issue/consume 锁定既有意图/持仓候选并在最后一次复核后继续；`PaperService.createRealSubmitIntent` 插入新的 NULL allocation 意图、成交写新的 REAL 持仓不走同一锁定集合。目标事务完成最后复核后，另一事务可新增并提交贡献者，目标仍按旧快照放行。虽然新意图还必须过自身 `issue` 且成交持仓须等账户锁释放，未证明实际超桶外发（故不再定 P1），仍需建立可验证的不变量。请让回退桶的所有新意图/持仓写者与 issue/consume 使用同一桶级串行化（或可证明等价的版本/CAS 快照），覆盖 NULL allocation 与显式分仓、跨合约；补确定性交错测试：目标完成最终候选/持仓复核后新意图或持仓提交，目标必须等待并重算拒绝/放行一致。不能只靠时间窗口论证。
2. **F-39（P2）——`UniqueViolation` fallback 无条件覆盖状态。** `runtime/python/tradepulse_runtime/execution_engine/real_execution.py:1327-1354` 的唯一冲突处理在回滚后调用 `db.update_submit_intent(... state="BOOKING_HELD" ...)`，没有 `expected_state`/`expected_states`；`db.py:1681-1724` 只按 `id` 更新。若回滚到 fallback 间意图被并发推进（人工 resolution、超时转 MANUAL_REVIEW 或本地拒绝），会被改回 BOOKING_HELD。请将该写入做 `UNKNOWN → BOOKING_HELD` 的条件 CAS，影响 0 行则回滚不改并返回失败；补该并发覆盖的确定性测试，确保人工终态/已绑定订单不被降级或丢失。

## 交付与验证

- 运行相关 Java focused 与必要的全量/隔离 PG、Python focused/集成/全量、Web 回归，保留原始日志路径与命令。新增测试必须在旧实现上失败并写清具体失败输出；报告将 R24-1、R24-2 逐条映射到文件行、测试名与实际结果，区分 A/B 证据与独立重跑限制。
- 第 24 轮完成后 AC-6 应重新具备通过条件；若不能证明桶级串行化或 history 安全契约，不得以降低测试断言或缩小验收范围通过。F-29/F-33/F-35/F-36/F-37 和 O-7 已通过的证据、测试与文档不得回退，AC-7 保持暂停。
- 完成源码提交并推送后再写 `iterations/024/implementation-report.md` 与 `iterations/024/evidence/`，更新 `state.yaml` 的 B 字段，交回 A 评审。所有真实执行默认关闭；不使用真实凭据、不发真实订单。