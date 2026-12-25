Prompt status: READY
PIR-Task: 2026-12-13-001-crypto-trade-lifecycle 12
PIR-Required: ["R12-1"]

# 第 12 轮缺陷修复 · 冻结前已生成的存量信号计划

你是任务 2026-12-13-001-crypto-trade-lifecycle 第 12 轮实施者 B。根目录为当前仓库 `.`，批次为 `pir/2026-12-13-001-crypto-trade-lifecycle/`，PIR 自行规划，沿用 2.3.0 人工交接。来源为第 11 轮 iterations/011/review-report.md，结论 CHANGES_REQUESTED。原目标是从账户、指标、策略和新建交易的正常入口启停数字货币交易，验证模拟成交并接通经对账验证的实盘。AC-1 至 AC-3 通过，整体 3/7，P0 3/4，AC-4 第一组 R6-1 人工确认、R6-3 关闭再开启已通过，R6-2 冻结及显式恢复仍待修。

## 接手与范围

编辑前读适用项目规则及批次 state.yaml、plan.md、首轮提示词、第 6 至 11 轮相关提示词、实施与评审报告。核对任务、来源、轮次、首行 READY、提示词正文和活动指针 `artifacts.repair_prompt: iterations/012/repair-prompt.md`。分支 features/261213-trend-smc-full-chain，上游 origin 同名分支，原始基线 be198625602b82572dfd27949afd4f08a233f338。评审中出现本地提交 cb4fb5008387e7ef8d67ae2c85752379fe7531af，作为本轮源码起点。A 已核对提交与送审源码一致，复核时远端仍在原基线。该提交包含外部文件、截图和 PIR 材料，保留其归属。接手按该轮实施报告逐份复核 39 个归属文件 SHA-256，保留前序成果并区分本轮续改。旧版校验器兼容提示 legacy 时按原派工人工核验，沿用未提交工作区文件摘要交接规则。

从 ITERATING / CHANGES_REQUESTED 接手，核验通过后先写 IMPLEMENTING / IMPLEMENTING。同轮按 next_action 和检查点接续。旧轮、错批、已替换、已送审、评审中或已批准的来件只读返回当前进度。无法解释的基线或归属差异保留阶段、轮次与报告指针，记录 BLOCKED、原因和恢复动作。未开工时实施报告指针保持 null。仅在指定 B 恢复且核实解除条件后接续。

范围为 tradepulse-bootstrap/ 及直接相关的回归，必要时包括 apps/web/、runtime/python/、scripts/e2e/，契约与实现同步 docs/superpowers/specs/、docs/superpowers/api/。排除 gui-test-screenshots/、gui-test-screenshots-r2/、gui-test-screenshots-r11/、外部 runtime/python/tradepulse_runtime/chart_compute.py、外部 runtime/python/scripts/import_binance_swap_data.py、runtime/python/scripts/import_cn_stock_data.py、tradepulse-bootstrap/src/main/resources/db/migration/V63__drop_redundant_lookup_indexes.sql、其他批次、在用的仓库 target jar 和线上服务。使用隔离构建、独立测试库、正式 API、签名行情、默认计划路由、真实 runner 与 PAPER 资产。保留既有任务、服务和用户改动。清理限于已确认归属的本轮资源。凭据环境注入，证据脱敏。遵守现有风控、资金桶、最小权限及影子运行规则。

## 本轮必达结果

交付优先级 P0，步骤 4 修复 1 项，原计划新增派工 0 项。R12-1 / F-10（缺陷严重性 P0）→ R6-2 / AC-4。依据 docs/references/requirements/2026-12-09-account-trade-management-requirements.md §4.3、§5.9、Q-7 及 plan.md，解冻后由用户显式恢复，恢复时不得补开陈旧订单。从仓库根运行以下命令，见同目录 review-legacy-dispatch.txt。送审 14 项通过，两个独立反例失败。

```bash
python3 -B pir/2026-12-13-001-crypto-trade-lifecycle/iterations/011/evidence/review-legacy-dispatch.py
```

输入为现金 10000、桶 1000 的 PAPER 账户，5m ACTIVE 存量订阅、模式 AUTO。首次列表前送入新鲜 BUY，收盘 100、止损 93、目标 121。真实轮询器生成带订阅 ID、无交易 ID 的 DRAFT。进入 autoExecute(Long, String) 时在原方法前暂停，按账户确认订单为 0。另一事务冻结并解冻，核验交易已导入且暂停。

| R12-1 场景 | 原实测 | 关闭条件 |
|---|---|---|
| reviewLegacyDispatchWhileSuspended | 未显式恢复即放行原请求，交易仍有 ACCOUNT_FROZEN，计划 EXECUTED，产生一张无交易 ID 的 NEW 自动单 | 保持暂停，旧计划不得建单，阻断原因可查，零新增成交 |
| reviewLegacyDispatchAfterResume | 先 resume-by-reason 返回 200、resumed=1，再放行原请求。冻结前计划 EXECUTED，产生一张无交易 ID 的 NEW 自动单 | 交易已恢复，旧信号计划仍不得开仓，能识别过期原因。恢复后新鲜合法信号成交一次，复投幂等 |

同因场景一起关闭。按账户查询全部订单并关联计划、订阅、交易、成交、持仓、现金和桶，覆盖 trade_task_id 为空的记录。对照冻结前生成且未执行的既有计划，验证自动执行、人工执行和补派发适用路径。保留独立手动计划、从未冻结的存量订阅、其他账户与已正确归因交易的原行为。

## 连续返修定位与回归

第 9、10 轮协调了常规开启与导入，第 11 轮已经在冻结提交时落下暂停交易。此次新证据确认暂停对象存在，而先前创建的计划仍缺交易 ID。最小检查是在生成计划、冻结提交、恢复和实际建单前对照 plan.tradeTaskId、subscriptionId、当前关联交易、暂停状态和信号收盘时间。检查 SignalPlanPoller.resolveContext、dispatch、dispatchPendingPlans、PositionPlanService.autoExecute / doExecute、TradePlanOpeningGuard 的空 ID 分支。若缺少关联，按订阅、用户、账户等核实有效归属，再决定如何在实际开仓前识别当前交易。若已关联仍放行，检查锁后刷新和生效时间边界。验证计划生成与冻结交错、已有计划继续执行、关闭或再次冻结的先后。保持锁序，避免重复建单、跨账户关联或改变无关计划。探针因正确调整而失效时保留原脚本并给出等效双线程对照，验证实际提交结果。

复跑第 10 轮 review-late-import.py 全部 21 项、第 9 轮 review-resume-membership.py、第 8 轮 review-freeze-membership.py、第 7 轮 review-interleave.py 与 review-flow.py。第 8 轮首例硬编码 200，冻结先完成应得到 422 及 ACCOUNT_FROZEN，以 R9a/b 等效确认。复验第 11 轮 14 项、受影响的计划、交易、账户、订阅、诊断和撮合用例。保留 F-07 至 F-09 关闭撤单和诊断、F-10 无列表与晚导入、F-11 过期候选跳过、F-12 并发删除不影响冻结。核验 R6-1 至 R6-3 和 AC-1 至 AC-3 直接回归，说明复用证据的范围。隔离服务在第 11 轮评审期间发生中断，接手核实容器、进程与资源归属再使用。首次探测遗留 187–194 号交易，取证限定新建账户，记录失败时的清理结果。变异检查仅在一次性副本执行。

补派发和重启复用同一开仓路径，先恢复上述基线。剩余 P0 为停更行情、指标失效、通知中断及重启、异常诊断、多订阅多桶反向隔离。D3 授权范围待对齐。全部 P0 经 A 独立通过再派 P1 的实盘准入、执行对账与目标交易所测试环境成交。

## 送审与报告

独立可验项一次核完。连续两次调整无改善先区分探针、环境与实现，再换定位方法。记录全部命令、输入、实测、未执行项和证据限制。PARTIAL、有修改的 BLOCKED 和送审时记录未提交文件相对路径、归属、SHA-256 或 DELETED，更新 workspace.current_*。仅余外部阻塞时记录原因、解除条件及恢复角色。R12-1 及受影响回归全 PASS 后写 COMPLETED，切 READY_FOR_REVIEW / IMPLEMENTING，next_action 交独立 A。B 只维护本轮 phase、status、next_action、blocker、workspace.current_* 和实施报告指针。历史、轮次、结论与派工由 A 维护。

报告保存至 iterations/012/implementation-report.md，证据置于同轮 evidence/。按以下完整格式填写。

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
