Prompt status: READY

# 第 6 轮计划内交付 · P0 交易运行控制

你是任务 `2026-12-13-001-crypto-trade-lifecycle` 第 6 轮实施者 B。任务根为当前仓库 `.`，相对批次为 `pir/2026-12-13-001-crypto-trade-lifecycle/`。来源为 PIR 自行规划，沿用 2.3.0 人工交接。来源评审为批次内 `iterations/005/review-report.md`，第 5 轮 ROUND_ACCEPTED。原目标是用户通过正常业务入口配置、启停数字货币交易，获得可归因的模拟成交并接通经对账验证的实盘。AC-1 至 AC-3 已独立验收，批次 3/7，P0 为 3/4。当前派发步骤 4 的第一组交付。

## 接手与基线

编辑前读适用项目规则、state.yaml、plan.md、首轮派工及第 5 轮报告与本提示词。核对任务、轮次、来源、首行 READY 和活动指针 `artifacts.repair_prompt: iterations/006/repair-prompt.md`。原始及本轮派工基线同为 `features/261213-trend-smc-full-chain` 的 `be198625602b82572dfd27949afd4f08a233f338`。按第 5 轮实施报告逐项复核 16 份已有未提交业务文件的 SHA-256，保留前序成果，记录续改归属。

从 READY_FOR_IMPLEMENTATION / PLANNED 接手，核验通过后先切 IMPLEMENTING / IMPLEMENTING，再执行。同轮按检查点和 next_action 恢复。旧轮、错批、已替换或已归档来件、已送审、评审中或批准时只读返回当前状态。有效派工有无法解释的差异时保留阶段、轮次和报告指针，置 BLOCKED，写明原因和恢复动作。未开工时报告指针保持 null。仅当有效派工指定 B 恢复且已核实解除条件后接续。

业务范围为 `apps/web/`、`tradepulse-bootstrap/`、`runtime/python/`、`scripts/e2e/` 内本轮行为与直接回归。接口契约变化时按仓库规范同步 `docs/superpowers/specs/` 与 `docs/superpowers/api/`。排除三个 gui-test-screenshots、gui-test-screenshots-r2、gui-test-screenshots-r11 目录、其他批次、外部 chart_compute.py 和在用 target jar。隔离构建，保护线上服务、已有账户、进程和其他任务。仅操作自建 PAPER 测试资产，LIVE 关闭。凭据环境注入，证据脱敏。此前隔离任务 5、6 和 51 保留供核验，另建独立账户、标的与任务并记录归属，按新任务 ID 限定结果。清理仅限本轮可确认归属的资源。

## 交付依据与入口

按 `docs/references/requirements/2026-12-09-account-trade-management-requirements.md` 的账户冻结、交易创建、§5.4 启停及详情诊断规则，使用空仓或无反向持仓的单桶场景。复用 `scripts/e2e/paper_lifecycle_check.py` 的 API 创建、签名摄入、阈值复位和账务核对。使用隔离 PostgreSQL、实际 Java API、Python runtime、runner、默认 plan 路由与撮合 worker。先验证现有行为，按实测缺口做最小修复。已有实现满足要求的项可直接提供行为证据。

以交易详情为观察入口，核对 `/api/v1/trade-tasks/{publicId}` 及 diagnosis、logs、signals、plans、orders、fills、positions、shadow-orders。记录交易、订阅、计划、订单、账户和桶的关联，验证显示的状态、阻断原因和恢复动作。可用正常页面或其正式 API 验证后端行为，另核实用户在界面能看到对应状态与操作。界面改动需验证实际渲染与交互。以签名的 5m 已收盘行情驱动核心路径，受控时钟或集成夹具可补充时序边界。

## 本轮必达结果

本轮 P0 计划内增量 3 项，修复派工 0 项，均属于 AC-4 的部分验收。每项均需正例、阻断阶段和恢复后的可观察结果。

| 本轮项 | 输入与操作 | 通过条件 |
|---|---|---|
| R6-1 / AC-4 人工确认 | 建 MANUAL 任务并开启，送一次新鲜有效上穿。查看交易详情和计划，等待至少一次派发检查。按现有仓位页的 approve、预检、携 orderToken 执行流程主动确认。 | 确认前计划等待人工处理，自动订单和成交为零，持仓及现金无变化。主动确认后仅一笔归属该任务和桶的模拟成交，数量、持仓、现金一致。重复执行或重投行情不会多建单。 |
| R6-2 / AC-4 冻结与显式恢复 | 正常开启 AUTO 任务，经 accounts/{publicId}/freeze 冻结，提交具备触发条件的行情并检查开启拦截。执行 unfreeze，再由用户主动恢复对应交易，补发冻结期行情及一根恢复后新鲜有效行情。 | 冻结使运行交易暂停，详情及日志能识别原因，冻结时拒绝开启或新开仓。解冻后保持待恢复，显式恢复后才运行。冻结期行情零补单，恢复后新鲜合法触发可归属到本任务。沿用原风险和资金规则。 |
| R6-3 / AC-4 关闭与再开启 | 对已有模拟持仓的交易走默认 disable，检查订阅、执行模式、原持仓及该任务的未成交单。在关闭期间输入行情，重新 enable 后补送开启前收盘及陈旧行情，再送新鲜有效信号。 | 关闭立即生效，默认保留持仓，按现有业务规则撤销该任务未成交挂单。关闭期间零新增成交，再开启不会补开旧单。新鲜合法行情仍能正常执行。核对状态、原因、持仓和现金，区分跳过、拒绝和正常等待。 |

## 回归、后续和送审

回归 AC-1 创建、AC-2 无前视与写失败重试、AC-3 单笔上穿和复投幂等。复跑受影响的交易、计划、账户、runner、撮合与 Web 检查。验证同一轮询器的 MANUAL 和 AUTO 分支。保留第 5 轮修复的空游标和迟到事件重试。说明复用证据与实际未运行入口。遇到失败先检查输入、角色、派发时序与环境，独立用例继续验证，同轮修复并复测。同一问题两次调整无改善时先做能区分原因的检查。

后续同级交付仍有停更行情、指标改名或失效、通知中断与进程重启、异常诊断、多订阅和多桶反向保护。重启需区分进程内已收到但写失败的事件和停机时未接收的通知。反向信号按既有 B22 只平不开规则核对，范围参看 `docs/references/requirements/2026-12-13-trend-smc-fullchain-review-and-plan.md` 的 D3 待决项，留待专项派工。本轮避免引入跨桶策略变更。AC-4 整项须在剩余条件全部验过后计入批次。AC-5 至 AC-7 等全部 P0 通过再派。

报告保存至 `iterations/006/implementation-report.md`，证据在同轮 evidence/。逐项记录命令、输入、预期、实测与归属。PARTIAL、有修改的 BLOCKED 或送审时保存未提交文件相对路径、字节 SHA-256 和 workspace.current_*。仅余外部阻塞时记录原因、解除条件和恢复角色。三项全部有 PASS 证据且受影响回归通过才写 COMPLETED，切 READY_FOR_REVIEW / IMPLEMENTING，next_action 交独立 A。B 只维护本轮 phase、status、next_action、blocker、workspace.current_* 及实施报告指针。A 管理结论、历史、轮次和后续派工。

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
