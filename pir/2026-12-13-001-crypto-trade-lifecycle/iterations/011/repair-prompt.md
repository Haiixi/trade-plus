Prompt status: READY
PIR-Task: 2026-12-13-001-crypto-trade-lifecycle 11
PIR-Required: ["R11-1"]

# 第 11 轮缺陷修复 · 存量订阅解冻后须显式恢复

你是任务 2026-12-13-001-crypto-trade-lifecycle 第 11 轮实施者 B。任务根为当前仓库 `.`，批次为 `pir/2026-12-13-001-crypto-trade-lifecycle/`，PIR 自行规划，沿用 2.3.0 人工交接。来源为第 10 轮 iterations/010/review-report.md，结论 CHANGES_REQUESTED。原目标是从账户、指标、策略、新建交易的正常入口启停数字货币交易，验证模拟成交并接通经对账验证的实盘。整体 3/7，P0 3/4。AC-1 至 AC-3 已通过。步骤 4 第一组 R6-1 人工确认、R6-3 关闭再开启已通过，R6-2 仍缺可靠的冻结后显式恢复。F-11、F-12 已关闭。

## 接手与范围

编辑前读适用项目规则及批次 state.yaml、plan.md、首轮提示词、第 6 至 10 轮相关提示词、实施与评审报告。核对任务、来源、轮次、首行 READY、提示词正文和活动指针 `artifacts.repair_prompt: iterations/011/repair-prompt.md`。分支 features/261213-trend-smc-full-chain，上游 origin 同名分支，原始基线、HEAD、上游及第 10 轮评审时远端均为 be198625602b82572dfd27949afd4f08a233f338。第 10 轮交付在工作区，接手按该轮实施报告逐份复核 37 个归属文件 SHA-256，保留前序成果并区分本轮续改。旧版校验器兼容提示 legacy 时按原派工人工核验，沿用未提交工作区文件摘要交接规则。

从 ITERATING / CHANGES_REQUESTED 接手，核验通过后先写 IMPLEMENTING / IMPLEMENTING。同轮按 next_action 和检查点接续。旧轮、错批、已替换、已送审、评审中或已批准的来件只读返回当前进度。无法解释的基线或归属差异保留阶段、轮次与报告指针，记录 BLOCKED、原因和恢复动作。未开工时实施报告指针保持 null。仅在指定 B 恢复且核实解除条件后接续。

范围为 tradepulse-bootstrap/ 及直接相关的回归，必要时包括 apps/web/、runtime/python/、scripts/e2e/，契约与实现同步 docs/superpowers/specs/、docs/superpowers/api/。排除 gui-test-screenshots/、gui-test-screenshots-r2/、gui-test-screenshots-r11/、外部 runtime/python/tradepulse_runtime/chart_compute.py、外部 runtime/python/scripts/import_binance_swap_data.py、runtime/python/scripts/import_cn_stock_data.py、tradepulse-bootstrap/src/main/resources/db/migration/V63__drop_redundant_lookup_indexes.sql、其他批次、在用的仓库 target jar 和线上服务。使用隔离构建、独立测试库、正式 API、签名行情、默认计划路由、真实 runner 与 PAPER 资产。保留既有任务、服务和用户改动。清理限于已确认归属的本轮资源。凭据环境注入，证据脱敏。遵守现有风控、资金桶、最小权限及影子运行规则。

## 本轮必达结果

交付优先级 P0，步骤 4 修复 1 项，计划内新增派工 0 项。R11-1 / F-10（缺陷严重性 P0）→ R6-2 / AC-4。依据 docs/references/requirements/2026-12-09-account-trade-management-requirements.md §4.3、§5.9、Q-7，冻结前已绑定该账户且正在自动运行的存量订阅也须受冻结联动，解冻后等待用户显式恢复。先从仓库根执行以下脚本，对照同目录 review-late-import.txt。

```bash
python3 -B pir/2026-12-13-001-crypto-trade-lifecycle/iterations/010/evidence/review-late-import.py
```

共用输入为现金 10000、资金桶 1000 的 PAPER 账户，正式 API 创建并绑定的 5m ACTIVE 存量订阅，账户模式 AUTO。尚未进入交易列表。冻结账户，按下表改变解冻与首次访问列表的先后。未调用恢复，送新鲜 BUY，收盘 100、止损 93、目标 121，由真实轮询器处理。

| R11-1 场景 | 第 10 轮实测 | 预期 |
|---|---|---|
| reviewNoListAtAll | 冻结 → 解冻 → 信号，全程不访问列表。按账户查到 NEW、auto_executed=true、trade_task_id=null | 账户下该订阅没有新开仓单或成交，用户可查原因并主动恢复 |
| reviewListOnlyAfterUnfreeze | 冻结 → 解冻 → 首次列表 → 信号。仅 IMPORTED、RUNNING、pause=null、NEW | 首次列表仍显示待恢复，重复查询幂等，未恢复零单 |
| reviewUnfreezeDuringImport | 冻结期间请求列表，在导入取账户锁前暂停，先完成解冻，再放行导入。同样出现 NEW | 无论导入与解冻先后均保留暂停，零误恢复和新单 |

三例为同一缺陷。分别记录冻结前、提交后、解冻后、首次列表前后、显式恢复后账户、订阅、交易及日志的关联。用账户和订阅、计划、订单关联核查，包含 trade_task_id 为空的订单。核对现金、持仓、桶与成交。通过正式链路补验恢复前新鲜信号零开仓，恢复后旧信号不补单、新鲜合法信号可正常成交、复投不重复。保留从未冻结的正常存量订阅、原配置与资金桶归属，避免影响其他账户。验证恢复动作可用、原因可见。

## 连续返修定位与回归

第 8 轮交易行锁保护固定清单，第 9 轮账户咨询锁协调已建交易与冻结，第 10 轮在导入时读取账户是否仍为 FROZEN。新的无列表串行反例表明，仅调整锁等待或导入时判断无法覆盖该路径。先列出冻结提交时该账户下所有相关 ACTIVE 订阅、对应交易和实际暂停对象。沿 AccountManagementService.freeze、TradeTaskService.importSubscription、SignalPlanPoller.resolveContext 所在订阅分支及计划派发、开仓守卫核对。若缺少交易行，考虑冻结时将相关订阅同步纳入暂停集合或等效的持久暂停方案。若已有暂停记录仍建单，检查执行上下文归因及计划执行是否绕开暂停。确保暂停依据在解冻后仍有效，并复验多次查询和并发首次导入的幂等性。若方案让旧探针不再触发，保留历史脚本，说明原因并补同等时序和提交结果的证据。

复跑第 9 轮 review-resume-membership.py、第 8 轮 review-freeze-membership.py、第 7 轮 review-interleave.py、review-flow.py，及第 10 轮 17 个测试、冻结先锁行后删除等待返回 409 的独立检查。第 8 轮首例固定期待 200，冻结先行应得到 422 和 ACCOUNT_FROZEN，以 R9a/b 等效检查。保留 F-07 至 F-09 关闭撤单、终态幂等和诊断结果，F-10 原有开启与冻结交错、提前导入及冻结中完成导入，F-11 失效批量候选跳过、同批有效项恢复，F-12 并发删除不回滚冻结、其余交易暂停及跨账户隔离。跑受影响的账户、订阅、交易、计划、撮合及界面测试。复核 R6-1 至 R6-3 与 AC-1 至 AC-3，说明复用证据的适用性。凭据脱敏，隔离构建，禁止把外部修改归入本轮。

通知中断与重启也涉及旧信号派发，先恢复冻结基线。后续 P0 仍有行情停更、指标失效、通知中断与重启、异常诊断和多桶反向隔离。D3 授权范围待对齐。全部 P0 经 A 通过后再派 P1 的 AC-5 至 AC-7 实盘准入、执行对账及目标交易所测试网成交。

## 送审与报告

独立可验项一次核完。连续两次调整无改善先区分探针、环境与实现，再换定位方法。记录全部命令、输入、实测、未执行项和证据限制。PARTIAL、有修改的 BLOCKED 和送审时记录未提交文件相对路径、归属、SHA-256 或 DELETED，更新 workspace.current_*。仅余外部阻塞时记录原因、解除条件及恢复角色。R11-1 及受影响回归全 PASS 后写 COMPLETED，切 READY_FOR_REVIEW / IMPLEMENTING，next_action 交独立 A。B 只维护本轮 phase、status、next_action、blocker、workspace.current_* 和实施报告指针。历史、轮次、结论与派工由 A 维护。

报告保存至 iterations/011/implementation-report.md，证据置于同轮 evidence/。按以下完整格式填写。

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
