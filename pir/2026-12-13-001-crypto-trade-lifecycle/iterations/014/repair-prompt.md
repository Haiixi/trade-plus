Prompt status: READY
PIR-Task: 2026-12-13-001-crypto-trade-lifecycle 14
PIR-Required: ["R14-1"]

# 第 14 轮缺陷修复 · 策略连续报错自动暂停后，运行诊断仍称最新 K 线「已评估 / 无触发」

你是任务 2026-12-13-001-crypto-trade-lifecycle 第 14 轮实施者 B。根目录为当前仓库 `.`，批次为 `pir/2026-12-13-001-crypto-trade-lifecycle/`，PIR 自行规划，沿用 2.3.0 人工交接。来源为第 13 轮 iterations/013/review-report.md，结论 CHANGES_REQUESTED。原目标是从账户、指标、策略和新建交易的正常入口启停数字货币交易，验证模拟成交并接通经对账验证的实盘。AC-1 至 AC-3 通过，整体 3/7，P0 3/4。AC-4 第二组中 R13-1 停更行情、R13-3 通知中断与重启已经独立复跑通过；R13-2 指标引用失效的主路径（改名一次报错、指标置 ERROR 后一次报错、恢复后成交）通过，但策略连续报错自动暂停后的诊断失实，作为本轮须关闭的 F-13。

## 接手与范围

编辑前读适用项目规则及批次 state.yaml、plan.md、首轮提示词、第 6 至 13 轮相关提示词、实施与评审报告。核对任务、来源、轮次、首行 READY、提示词正文和活动指针 `artifacts.repair_prompt: iterations/014/repair-prompt.md`。分支 features/261213-trend-smc-full-chain，上游 origin 同名分支，原始基线 be198625602b82572dfd27949afd4f08a233f338。第 13 轮送审源码提交 76b9ec006502ab096e857765c9fc4d5a30d6bad4，其上的 6de3fdacdfe391f3d0aa8d03f6b023495d9f0db0 是批次文档收尾提交；A 已核对送审源码与报告一致，代码基线为 76b9ec0。接手时先拉取并核对当前 HEAD 与来源提交；按第 13 轮实施报告复核文件归属与 SHA-256，保留前序成果并区分本轮续改。旧版校验器兼容提示 legacy 时按原派工人工核验，沿用未提交工作区文件摘要交接规则。

从 ITERATING / CHANGES_REQUESTED 接手，核验通过后先写 IMPLEMENTING / IMPLEMENTING。同轮按 next_action 和检查点接续。旧轮、错批、已替换、已送审、评审中或已批准的来件只读返回当前进度。无法解释的基线或归属差异保留阶段、轮次与报告指针，记录 BLOCKED、原因和恢复动作。未开工时实施报告指针保持 null。仅在指定 B 恢复且核实解除条件后接续。

范围为 tradepulse-bootstrap/ 及直接相关的回归，必要时包括 apps/web/、runtime/python/、scripts/e2e/，契约与实现同步 docs/superpowers/specs/、docs/superpowers/api/。排除 gui-test-screenshots/、gui-test-screenshots-r2/、gui-test-screenshots-r11/、外部 runtime/python/tradepulse_runtime/chart_compute.py、外部 runtime/python/scripts/import_binance_swap_data.py、runtime/python/scripts/import_cn_stock_data.py、tradepulse-bootstrap/src/main/resources/db/migration/V63__drop_redundant_lookup_indexes.sql、其他批次、在用的仓库 target jar 和线上服务。使用隔离构建、独立测试库、正式 API、签名行情、默认计划路由、真实 runner 与 PAPER 资产。保留既有任务、服务和用户改动。清理限于已确认归属的本轮资源。凭据环境注入，证据脱敏。遵守现有风控、资金桶、最小权限及影子运行规则。

## 本轮必达结果

交付优先级 P0，步骤 4 修复 1 项，原计划新增派工 0 项。R14-1 / F-13（缺陷严重性 P1）→ R13-2 / AC-4。依据 docs/references/requirements/2026-12-09-account-trade-management-requirements.md 的运行诊断与异常解释要求及 plan.md 的 AC-4「运行故障有正确诊断」，详情诊断必须如实说明未下单的原因，不能把没有被评估的 K 线说成「已评估 / 无触发」。

第 13 轮实测：指标失效后连续 5 根 K 线收盘报错，runner 的 `bump_error` 把策略 `status` 置 ERROR（自动暂停），此后 runner 只取 ACTIVE 策略，最新 K 线不再被评估；但 `TradeTaskDiagnosisService` 只对 `ACTIVE` 设置 `strategyErrored`，非 ACTIVE 时 `runnerInPlace` 且未陈旧便落入「行情正常：最新 K 线 … 已评估，未触发信号（无触发）」。同响应已有 `STRATEGY BLOCK 策略状态为 ERROR，不会产生新信号：指标不存在`，两条相互矛盾。A 的独立探针用一次性副本追加单测并打印响应（[评审证据](../013/evidence/review-013-error-strategy-probe.txt)）：

```
PROBE_STATUS=BLOCKED
PROBE_CHECK STRATEGY BLOCK | 策略状态为 ERROR，不会产生新信号：指标不存在
PROBE_CHECK SIGNAL INFO | 行情正常：最新 K 线 2026-12-18T00:53:13.533503466Z 已评估，未触发信号（无触发）
```

| R14-1 场景 | 第 13 轮实测 | 关闭条件 |
|---|---|---|
| 策略连续报错自动暂停（status=ERROR，error_count≥5），该标的该周期有一根已收盘 K 线且 runner 进度已到该 K 线，行情正常 | `SIGNAL INFO` 宣称「最新 K 线 … 已评估，未触发信号（无触发）」，与 `STRATEGY BLOCK` 矛盾 | 诊断响应不得出现暗示该 K 线已被策略评估的「已评估」「无触发」；要说明策略未在运行 / 该 K 线未被评估，与 STRATEGY 的阻断原因一致。`GET /api/v1/trade-tasks/{publicId}/diagnosis` 的实际响应同样成立 |
| 其他非 ACTIVE 状态（至少再选 PAUSED 或 DISABLED 之一），其余条件同上 | 同一分支同样落入「无触发」 | 同一规则适用；不得只在 ERROR 一个状态打补丁 |
| 策略恢复 ACTIVE（重新启用 / 修正指标后继续），下一根新鲜 K 线被正常评估 | 正常态原已通过 | 「已评估 / 已触发或未触发」的正常文案与真实评估、成交行为保持；不把已恢复的正常态误报为策略未运行，不补开陈旧订单 |

同因范围一起关闭：任何让策略不可评估的原因（非 ACTIVE 的各状态、以及没有进度行等既有分支）在 SIGNAL / RUNNER / CANDLE / STRATEGY 之间的结论要自洽，不得声称已经评估却同时说明策略未运行。保留既有结论：ACTIVE 且 error_count>0 时 `STRATEGY_ERROR WARN`、runner 落后 / 进度缺失 / 已过新鲜窗口的 `RUNNER` 文案、`STALE_SIGNAL`、行情陈旧 `CANDLE WARN`、`LAST_REJECTION`、`TODAY_ORDERS` 等均不回归。诊断只读，不改引擎、策略调度、开仓校验或资金路径；不新增表或采集。

由本轮实施报告顺带更正第 13 轮实施报告第 111 行的事实错误：实际策略报错时 `handle_candle` 仍返回已处理根数（非 None），runner 进度继续前进（见第 13 轮证据 r13-2 pathA-error cursor=1797516900、pathB-error cursor=1797517800），因此 `SIGNAL` 依赖 runnerInPlace 给出「策略报错，未产生信号」的说明；第 13 轮报告「策略报错时不前进」与实测相反。本轮报告写出正确口径即可，不要求改旧报告文件。

## 连续返修定位与回归

F-13 位于 `tradepulse-bootstrap/src/main/java/com/tradepulse/trade/service/TradeTaskDiagnosisService.java` 的 `diagnose`：`strategyErrored` 要求 `"ACTIVE".equals(strategy.getStatus())`；非 ACTIVE 由 `STRATEGY` 输出 BLOCK，但 `SIGNAL` 的 `runnerInPlace && !runnerSkippedStale` 分支不检查策略可运行性。看 `TradeTaskDiagnosisResponse.Check` 的 level / code / message / action 与前端通用渲染的呈现，选择语义一致的最小改动（例如 SIGNAL 引用策略状态、或非 ACTIVE 时给 BLOCK / WARN 并写明清空条件），避免重复或相互矛盾的说明。核对 `strategyErrored` 现有 ACTIVE 分支（error_count>0 的 WARN 与 SIGNAL「策略报错，未产生信号」）不要被改坏。

确定性用例加到 `TradeTaskDiagnosisServiceTest`：ERROR 自动暂停（error_count=5、lastError 非空）下 SIGNAL 不含「已评估」「无触发」且说明未评估 / 策略未运行；另选 PAUSED 或 DISABLED 一个状态同断言；恢复 ACTIVE 后正常文案；既有 17 个用例全过。`TradeDiagnosisRuntimeStateApiTest`（接口层，MockMvc + Testcontainers，9 个）与 `TradeTaskApiTest` 复跑。如用隔离栈核对真实响应，给出真实命令、任务 publicId 与响应片段；可用独立账户与交易把指标失效连续 5 根 5m K 线跑成 ERROR（约 25 分钟），或对隔离库该策略写入与 `bump_error` 等价的状态后经正式诊断 API 读响应，任一等效证据均可，并在报告中写明实际采用哪种。变更文案影响 spec / API 文档口径时同步 `docs/superpowers/specs/2026-11-29-strategy-alert-position-risk-design.md` 与 `docs/superpowers/api/2026-11-29-strategy-alert-position-risk-api.md` 中运行诊断一段。

回归范围以本缺陷直接相关为限：诊断聚焦 62 个用例（服务 17、接口 9、TradeTaskApiTest 36）及本轮新增；第 13 轮 R13-2 的主路径证据（改名报错、指标置 ERROR 一次报错、恢复后成交）保持成立，不需要重跑 37 分钟全量探测；若复用隔离栈，注意第 13 轮评审期间 A 在 dev 的 /tmp/r13-review 副本另起过 R13-1 / R13-2 探测（独立新建账户与交易，与 /root/workspace/projects/trade-pulse 工作区互不影响），报告需核清对象归属。第 13 轮的三份报告与 A 的新证 `review-013-error-strategy-probe.txt` 已提交，勿改前轮文件。D3 多订阅多桶反向授权仍待产品对齐；AC-4 剩余（异常诊断其他未覆盖原因、反向多桶隔离）及 AC-5 至 AC-7 等后续派工。

## 送审与报告

独立可验项一次核完。记录全部命令、输入、实测、未执行项和证据限制。PARTIAL、有修改的 BLOCKED 和送审时记录未提交文件相对路径、归属、SHA-256 或 DELETED，更新 workspace.current_*。仅余外部阻塞时记录原因、解除条件及恢复角色。R14-1 及受影响回归全 PASS 后写 COMPLETED，切 READY_FOR_REVIEW / IMPLEMENTING，next_action 交独立 A；本轮改动提交并推送，报告记录提交号与推送核实结果。B 只维护本轮 phase、status、next_action、blocker、workspace.current_* 和实施报告指针。历史、轮次、结论与派工由 A 维护。
