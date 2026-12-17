Prompt status: READY

# 第 8 轮缺陷修复 · 交易关闭与开仓并发、冻结原因展示

你是任务 `2026-12-13-001-crypto-trade-lifecycle` 第 8 轮实施者 B。任务根为当前仓库 `.`，批次目录 `pir/2026-12-13-001-crypto-trade-lifecycle/`。来源为 PIR 自行规划，沿用 2.3.0 人工核验。来源评审为第 7 轮 `iterations/007/review-report.md`，结论 CHANGES_REQUESTED。原目标是用户从账户、指标、策略和交易入口启停数字货币交易，取得可归因的模拟成交并接通经对账验证的实盘。AC-1 至 AC-3 已通过，批次 3/7，P0 为 3/4。当前交付优先级 P0，步骤 4 修复 2 项，计划内新交付 0 项。

## 接手与范围

编辑前读项目规则、批次 state.yaml、plan.md、首轮及第 6、7 轮派工、实施和评审报告。核验任务、轮次、来源、首行 READY、正文及活动指针 `artifacts.repair_prompt: iterations/008/repair-prompt.md`。原始与本次派工基线均为 `features/261213-trend-smc-full-chain` 的 `be198625602b82572dfd27949afd4f08a233f338`。按第 7 轮实施报告核对 26 份归属文件字节 SHA-256，保留原成果并记录续改差异。

从 ITERATING / CHANGES_REQUESTED 接手。核验后先写 IMPLEMENTING / IMPLEMENTING，再实施。同轮按检查点和 next_action 恢复。错误、旧轮、已替换、已送审、评审中或已批准来件只读返回当前进度。活动派工出现无法解释的版本或文件差异时保留阶段、迭代和指针，记 BLOCKED、原因与恢复动作。未开工时报告指针保持 null。仅在指定 B 恢复且核实解除条件后接续。

允许修改 `tradepulse-bootstrap/`、`apps/web/`、`runtime/python/`、`scripts/e2e/` 内与本轮直接相关的行为和回归。契约变化同步 `docs/superpowers/specs/`、`docs/superpowers/api/` 对应阶段。三个原有截图目录 gui-test-screenshots、gui-test-screenshots-r2、gui-test-screenshots-r11、外部 chart_compute.py、在用 target jar、用户服务和其他批次排除。使用隔离构建、独立测试库、正式 API、签名行情、实际 runner、PAPER 资产和默认 plan 路由。保护既有任务与资源。凭据环境注入，证据脱敏。

## 必达结果与复验方法

从仓库根先运行以下独立反例。保留旧证据字节，按实际产品入口增加本轮测试。实现变化导致旧脚本无法插入测试时，在本轮记录等效的时序和失败前后证据。

```bash
python3 -B pir/2026-12-13-001-crypto-trade-lifecycle/iterations/007/evidence/review-interleave.py
python3 -B pir/2026-12-13-001-crypto-trade-lifecycle/iterations/007/evidence/review-flow.py
```

| 本轮项 | 复现与原实测 | 关闭条件 |
|---|---|---|
| R8-1 / F-07 / AC-4 | 5m PAPER、现金 10000、桶 1000，收盘 100、止损 93、目标 121。MANUAL 计划批准并取得令牌。真实开仓检查返回后暂挂执行线程，另一请求关闭并提交，enabled=false、零订单。恢复执行后 HTTP 200，任务仍关却新增 NEW。 | 开仓与关闭或暂停按同一任务形成可验证的事务顺序。关闭先完成时拒绝新开仓，建单先完成时关闭可见并撤销未成交单。覆盖手动、自动执行和交错启停，核对最终状态、挂单、成交及资金，避免死锁和错误成功。恢复前旧计划仍被拦截。 |
| R8-2 / F-09 / AC-4 | 送审时间线的 duringFreeze、afterUnfreeze 里 LAST_REJECTION 已正确，recentFlow.lastShadow 仍为 MANUAL 加冻结说明。Chrome 页面最近拦截同时出现“等待人工确认”和“账户已冻结，未自动执行”。 | 核对当前诊断和历史链路全部可见内容，冻结、解冻待恢复、交易暂停和恢复后历史原因均正确。冻结拦截不显示人工等待，真实 MANUAL 仍有人工提示。回放旧数据及实测新响应，验证显示、按钮、恢复动作和日志。 |

上轮试过的串行状态检查和仅匹配“执行方式为人工确认”的验收已通过。R8-1 先记录真实事务的守卫、关闭撤单查询、建单和提交顺序。如果关闭能在检查后插入，核查两侧共用的事务同步与实际读到的任务版本。如果关闭等待建单提交，核查等待结束后能否撤掉该单。注意 JPA 一级缓存、锁顺序以及独立事务写说明。R8-2 先比较实际 API 的 checks、recentFlow、组件渲染和标签映射。若主文案正确但历史标签错误，定位枚举及原因明细处理，兼容存量数据。页面改动须使用真实组件验证渲染和交互。

## 回归与交接

回归第 6 轮七组串行反例、当前有效 MANUAL 与 AUTO、无任务手动计划、合法减仓、冻结和关闭再开启。F-08 已关闭，复验撤销终态、历史对账及幂等重放。第 7 轮拒单指引和自动执行原状态文档为非阻断建议，保留原幂等约定。按影响回归 AC-1 至 AC-3、交易、计划、账户与 Web，记录可复用证据及依据。AC-4 余下停更、指标失效、断线重启与多桶反向保护待启停和诊断恢复后派工。多桶 D3 范围待对齐。AC-5 至 AC-7 在全部 P0 通过后派发。

逐项记录修复前后命令、输入、实测与证据。可独立验证的场景一次核完。同一失败连续两次调整无改善先用最小对照区分环境、测试入口和产品行为，再调整方法。PARTIAL、有改动的 BLOCKED 和送审时保存文件归属、字节 SHA-256、workspace.current_* 及未运行检查。仅余外部阻塞时写明解除条件、恢复动作和角色。两项全部有 PASS 证据且回归通过才写 COMPLETED，置 READY_FOR_REVIEW / IMPLEMENTING，next_action 交独立 A。B 仅更新本轮 phase、status、next_action、blocker、workspace.current_* 和实施报告指针。A 管理历史、轮次、结论与后续派工。

实施报告保存到 `iterations/008/implementation-report.md`，证据置于同轮 evidence/。完整骨架如下。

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
