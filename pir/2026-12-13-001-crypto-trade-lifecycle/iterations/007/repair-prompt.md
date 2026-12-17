Prompt status: READY

# 第 7 轮缺陷修复 · 交易停用后的计划执行与冻结诊断

你是批次 `2026-12-13-001-crypto-trade-lifecycle` 第 7 轮实施者 B，任务根为当前仓库 `.`。批次目录 `pir/2026-12-13-001-crypto-trade-lifecycle/`，PIR 自行规划，沿用 2.3.0 原协议人工核验。来源为第 6 轮 `iterations/006/review-report.md`，结论 CHANGES_REQUESTED。目标是从账户、指标、策略和新建交易的正式业务入口启停数字货币交易，核验模拟成交并接通经对账验证的实盘。批次通过 AC-1 至 AC-3，共 3/7。P0 已验 3/4，AC-4 第一组通过 R6-1，另外两项需修复。

## 接手和版本

编辑前读项目规则、state.yaml、plan.md、首轮派工、第 6 轮派工及实施与评审报告。核对任务、轮次、来源、首行 READY、正文与活动指针 `artifacts.repair_prompt: iterations/007/repair-prompt.md`。原始及当前基线均为 `features/261213-trend-smc-full-chain` 的 `be198625602b82572dfd27949afd4f08a233f338`。按第 6 轮实施报告核对 16 份已有工作区文件字节 SHA-256，记录续改归属并保留此前成果。

从 ITERATING / CHANGES_REQUESTED 接手。核验通过后先写 IMPLEMENTING / IMPLEMENTING，再实施。同轮按已保存的检查点和 next_action 恢复。旧轮、错批、已被替换、已送审、评审中和已批准来件只读返回当前进度。有效派工有无法解释的差异时保留阶段、轮次与指针，记 BLOCKED、原因和恢复动作，未开工时报告指针保持 null。仅在派工指定 B 恢复且核实解除条件后继续。

允许修改 `tradepulse-bootstrap/`、`apps/web/`、`runtime/python/`、`scripts/e2e/` 内与本轮行为及直接回归有关的文件。接口语义变化时同步 `docs/superpowers/specs/`、`docs/superpowers/api/` 对应阶段。排除 gui-test-screenshots、gui-test-screenshots-r2、gui-test-screenshots-r11 目录、其他批次、外部 chart_compute.py、在用 target jar 及用户线上服务。使用隔离构建、独立测试库、正式 API、签名行情、默认 plan 路由、真实 runner 和 PAPER 撮合。保护既有任务与环境，清理只处理本轮确认归属的资源。凭据从环境注入，证据脱敏。维持原风险、资金桶和影子语义，LIVE 保持关闭。

## 必达结果

交付优先级 P0，步骤 4 修复 3 项，计划内新交付 0 项。参考 `docs/references/requirements/2026-12-09-account-trade-management-requirements.md` §4.3、§5.4 和 §5.8。仓库根先运行以下两项以取得对照。

```bash
python3 -B pir/2026-12-13-001-crypto-trade-lifecycle/iterations/006/evidence/review-control.py
python3 -B pir/2026-12-13-001-crypto-trade-lifecycle/iterations/006/evidence/review-ui.py
```

第一项在临时源码副本使用 TradeTaskApiTest、MockMvc 和 Testcontainers，读 REVIEW 行核对业务结果。第二项用 Chrome 和原始诊断快照回放详情界面。两者为修复前定位工具，历史快照只代表旧响应。用产品回归测试或本轮新取证验证修复后结果，保留历史证据。若新守卫提前拦截审批，记录实际拒绝阶段和最终零单结果。

| 必达项 | 输入与原实测 | 关闭条件 |
|---|---|---|
| R7-1 / F-07 / R6-2、R6-3 → AC-4 | 5m PAPER 任务，现金 10000、桶 1000，收盘 100、止损 93、目标 121。MANUAL 批准后关闭，关闭中或再开启后重新预检执行。AUTO 冻结期计划在解冻未恢复时分别调用 execute、auto-execute，另测显式恢复后执行冻结期计划。原五例均 HTTP 200 并新增 NEW。 | 在实际建单边界校验关联任务的有效运行状态及当前生效区间，覆盖所有开仓入口。暂停、关闭、恢复或重开前的旧信号计划均不得新增开仓单或成交，返回可理解原因，重复请求不改变账务。覆盖预检后状态变化、启停与派单交错。新鲜有效的 MANUAL、AUTO 正常执行，保留独立手动计划、合法减仓与兼容旧数据。 |
| R7-2 / F-08 / R6-3 → AC-4 | AUTO 建 NEW，默认关闭撤销，运行 PositionPlanReconciler。回退的 APPROVED 计划在关闭后或重开后重新预检执行，均返回 200 并转 EXECUTED，订单仍仅原 CANCELLED。 | 保护撤销事实和既有幂等约定。重复对账、手动或自动重试均不把已取消订单报告为成功，旧计划不得因重新开启补单。核对 API、计划与订单状态、提示、成交和现金。验证正常有效订单的幂等及受影响的拒单回退路径。 |
| R7-3 / F-09 / R6-2 → AC-4 | AUTO 因冻结记 MANUAL 影子并写明冻结，解冻后仍为 PAUSED，LAST_REJECTION 却显示“执行方式为人工确认”。 | 诊断和页面能区分实际人工等待、冻结拦截和解冻待恢复，保留历史原因，正确引导用户恢复。核对 diagnosis、最近执行链路、日志、页面渲染及恢复动作。真实 MANUAL 仍提示人工确认。 |

## 验收与交接

复验 R6-1 人工等待零单、主动确认唯一成交、同令牌与重投零重复。复验 R6-2 冻结账户拒绝开启及新开仓、解冻后保持暂停、显式恢复后新鲜信号成交。复验 R6-3 默认关闭保仓撤单、停用期间零新增成交、恢复时不补开旧单、新鲜合法信号正常成交。记录同任务及资金桶的计划、订单、成交、持仓与现金前后值，核对 UI 提示。可复用第 6 轮时间线及自建账户配置，保留默认限额拒绝对照。预检签发令牌与重复执行 409 的裁决见来源报告，按实际业务结果验收。

按影响回归 AC-1 至 AC-3、交易、计划、账户、风控、撮合及 Web，说明复用证据、环境及未跑项。后续 AC-4 尚有停更、指标失效、断线与重启、异常诊断和多桶反向保护。当前优先修复状态检查和对账一致性，避免故障注入混入旧计划副作用。反向范围 D3 仍待专项对齐。P1 的 AC-5 至 AC-7 待 P0 全部通过。

同因多例一并核验，先做可独立执行的检查，同轮修复和复验。连续两次调整无改善先区分测试数据、环境、状态检查和对账问题。PARTIAL、有修改的 BLOCKED 和送审时记录实际路径、字节 SHA-256、归属、命令、结果和 workspace.current_*。仅余外部阻塞时填写原因、恢复角色和解除条件。三项均有 PASS 且回归通过才写 COMPLETED，切 READY_FOR_REVIEW / IMPLEMENTING，next_action 交独立 A。B 只维护本轮 phase、status、next_action、blocker、workspace.current_* 和实施报告指针。A 负责评审、归档和派工。

报告存至 `iterations/007/implementation-report.md`，证据位于同轮 evidence/，采用以下完整格式。

```markdown
# 实施报告

## 状态
COMPLETED | PARTIAL | BLOCKED

## 摘要

## 工作区与基线
- 任务 ID 和相对批次路径：
- 本地任务根目录：
- 提示词基线版本：
- 当前版本：
- 已有未提交文件：
- 本任务负责的修改文件：
- 生成的 PIR 文档：

## 修改文件
| 相对路径 | 修改归属及内容 | 未提交文件 SHA-256 或 DELETED |
|---|---|---|
| `<path>` | | |

## 关键决策
-

## 本轮必达结果自验

| 本轮必达项 / 批次 AC | 验证入口、输入与命令 | 预期与实测结果 | 判定 | 证据位置 |
|---|---|---|---|---|
| | | | PASS / FAIL / SKIPPED / ENV_BLOCKED | |

补充受影响项的复验结果和外部阻塞的恢复条件。可选检查单独标明，说明其与本轮验收标准的关系。报告与附件中的证据均应脱敏。

## 阶段进度
记录本轮交付优先级（如适用）、涉及的步骤、首次实测通过的结果及证据、同级待办与恢复条件。同轮包含修复和原目标增量时分别统计。能从工作记录区分修复用时的，附实际耗时和依据，供评审汇总。

## 相对于提示词的偏离
- 无，或逐项描述偏离及其原因。

## 未解决问题与风险
-

## 建议评审重点
-
```
