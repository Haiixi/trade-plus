Prompt status: READY
PIR-Task: 2026-12-13-001-crypto-trade-lifecycle 10
PIR-Required: ["R10-1","R10-2","R10-3"]

# 第 10 轮缺陷修复 · 冻结、批量恢复和并发删除

你是任务 2026-12-13-001-crypto-trade-lifecycle 的实施者 B。根目录为当前仓库 `.`，批次为 `pir/2026-12-13-001-crypto-trade-lifecycle/`。PIR 自行规划，沿用本批 2.3.0 人工核验。来源为第 9 轮 `iterations/009/review-report.md`，结论 CHANGES_REQUESTED。原目标是通过账户、指标、策略及新建交易业务入口启停数字货币交易，验证模拟成交并接通经对账验证的实盘。当前 AC-1 至 AC-3 通过，整体 3/7，P0 3/4。AC-4 第一组 R6-1 已通过，R6-2、R6-3 待修。

## 接手与范围

编辑前读适用项目规则及批次 state.yaml、plan.md、首轮提示词、第 6 至 9 轮相关提示词、实施与评审报告。核对任务、来源、轮次、首行 READY、提示词正文和活动指针 `artifacts.repair_prompt: iterations/010/repair-prompt.md`。分支 features/261213-trend-smc-full-chain，上游 origin 同名分支，原始基线、HEAD、上游及第 9 轮评审时远端均为 be198625602b82572dfd27949afd4f08a233f338。第 9 轮交付在工作区，接手按该轮实施报告逐份复核 36 个归属文件 SHA-256，保留前序成果并区分本轮续改。旧版校验器兼容提示 legacy 时按原派工人工核验，沿用未提交工作区文件摘要交接规则。

从 ITERATING / CHANGES_REQUESTED 接手，核验通过后先写 IMPLEMENTING / IMPLEMENTING。同轮按 next_action 和检查点接续。旧轮、错批、已替换、已送审、评审中或已批准的来件只读返回当前进度。无法解释的基线或归属差异保留阶段、轮次与报告指针，记录 BLOCKED、原因和恢复动作。未开工时实施报告指针保持 null。仅在指定 B 恢复且核实解除条件后接续。

范围为 tradepulse-bootstrap/ 及直接相关的回归，必要时包括 apps/web/、runtime/python/、scripts/e2e/，契约与实现同步 docs/superpowers/specs/、docs/superpowers/api/。排除 gui-test-screenshots/、gui-test-screenshots-r2/、gui-test-screenshots-r11/、外部 runtime/python/tradepulse_runtime/chart_compute.py、其他批次、在用的仓库 target jar 和线上服务。使用隔离构建、独立测试库、正式 API、签名行情、默认计划路由、真实 runner 与 PAPER 资产。保留既有任务、服务和用户改动。清理限于已确认归属的本轮资源。凭据环境注入，证据脱敏。遵守现有风控、资金桶、最小权限及影子运行规则。

## 本轮必达结果

交付优先级 P0，步骤 4，缺陷修复 3 项，原目标新增派工 0 项。全部通过后再送审。依据 docs/references/requirements/2026-12-09-account-trade-management-requirements.md 的 §4.3、§5.4、§5.9、Q-7。先在仓库根复现，见同目录 review-resume-membership.txt。测试在临时副本扩展 TradeTaskFreezeMembershipInterleaveApiTest，原 7 项通过，以下 3 项失败。

```bash
python3 -B pir/2026-12-13-001-crypto-trade-lifecycle/iterations/009/evidence/review-resume-membership.py
```

| 必达项与严重性 | 入口、输入与实测 | 关闭条件 |
|---|---|---|
| R10-1 / F-10 / P0 / AC-4 | reviewLegacySubscriptionImportedDuringFreeze。现金 10000、桶 1000，5m PAPER 存量 ACTIVE 订阅，账户 AUTO。冻结后首次 GET /api/v1/trade-tasks，导入交易无暂停原因。解冻后未恢复，发新鲜 BUY 并 pollOnce 得 NEW。 | 冻结前、冻结中及并发首次导入都遵守暂停与显式恢复。核对账户、交易、订阅、金额、模式、桶与日志。重复列表查询幂等。恢复前零新开仓单和成交，恢复后新鲜合法信号可成交。正常账户存量导入兼容。保留原 F-10 两例的双向时序、其他账户挂单及重复冻结语义。 |
| R10-2 / F-11 / P0 / AC-4 | reviewDisableAfterResumeSelection。解冻待恢复，POST /api/v1/trade-tasks/resume-by-reason 选中交易，锁行前暂停。disable 200 已关闭。放行后 resumed=1、ACTIVE/AUTO，追加 ENABLED，产生 NEW。 | 已失效的候选不能重新开启，关闭先完成应保持 OFF、原因空、订阅 PAUSED、模式 MANUAL、零恢复计数、零误导日志、零新单。恢复先完成时随后关闭仍生效。同批其余有效任务可恢复，复核重复恢复、单笔主动开启、冻结期间拒绝和旧信号拦截。 |
| R10-3 / F-12 / P1 / AC-4 | reviewDeleteAfterFreezeSelection。冻结已选取任务，锁行前暂停。无运行记录的任务关闭 200、删除 204，继续冻结发生 UnexpectedRollbackException，新事务读到账户 ACTIVE。 | 冻结成功提交，重查账户 FROZEN，删除项跳过，仍开启的交易全部暂停且默认撤单，暂停计数与审计准确。覆盖无剩余交易、有其他交易及反向提交顺序。无异常、死锁或误撤其他账户挂单。 |

## 定位与复验

第 7 轮仅在建单前判断状态，第 8 轮锁定已选交易，第 9 轮用账户咨询锁协调普通开启与冻结，已有用例均可通过。此次按写入 enabled=true 的所有入口及候选列表失效时点核验。逐案记录选取、锁前、锁后、提交与独立读回。若导入可在冻结已提交时形成运行态，先处理 importSubscription 的状态继承，再验证与冻结的并发顺序。若锁后读到 OFF 仍开启，将批量恢复资格校验放进逐笔事务的锁内，区分用户主动开启。若丢行后事务标为 rollback-only，验证允许查询结果为空的加锁方式或协调删除顺序，以提交后的状态判断。若更换协调方式使旧探针失效，保留历史脚本，给出可区分先后与回归的等效检查。不得仅凭超时认定通过。注意撮合按订单、账户顺序取锁。

复跑上述脚本、第 8 轮 review-freeze-membership.py 和第 7 轮 review-interleave.py、review-flow.py。第 8 轮首例固定开启 200，冻结先完成实得 422 且 ACCOUNT_FROZEN 属预期，用 R9a/b 等效确认。复验受影响的账户、交易、存量导入、批量操作、计划、诊断及撮合测试。保留 F-07 先关闭后拒绝和先建单后撤单、F-08 撤单终态幂等、F-09 人工与冻结展示。通过正式链路检查 R6-1 至 R6-3 的状态、日志、订单、成交、持仓与现金，覆盖修复前后的负例及恢复正例。核验 AC-1 至 AC-3 直接回归并注明可复用的证据。界面有修改时验证真实渲染与交互。

故障恢复验证依赖可靠的停用与恢复基线，本轮聚焦三项阻断问题。后续 P0 待办为行情停更、指标改名或失效、通知中断与进程重启、诊断及多订阅多桶反向隔离。D3 授权范围待对齐。全部 P0 经 A 独立验收后再派 AC-5 至 AC-7 的实盘准入、执行对账及目标测试环境成交。

## 送审与报告

独立可验项一次核完。连续两次调整无改善先区分探针、环境与实现，再换定位方法。记录全部命令、输入、实测、未执行项和证据限制。PARTIAL、有修改的 BLOCKED 和送审时记录未提交文件相对路径、归属、SHA-256 或 DELETED，更新 workspace.current_*。仅余外部阻塞时记录原因、解除条件及恢复角色。三项及受影响回归全 PASS 后写 COMPLETED，切 READY_FOR_REVIEW / IMPLEMENTING，next_action 交独立 A。B 只维护本轮 phase、status、next_action、blocker、workspace.current_* 和实施报告指针。历史、轮次、结论与派工由 A 维护。

报告保存至 iterations/010/implementation-report.md，证据置于同轮 evidence/。按以下完整格式填写。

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
