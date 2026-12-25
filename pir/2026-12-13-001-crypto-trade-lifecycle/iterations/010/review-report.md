# 第 10 轮独立评审 · 冻结后存量订阅仍可自动建单

## 结论

CHANGES_REQUESTED
PIR-AC: {"AC-1":"PASS","AC-2":"PASS","AC-3":"PASS","AC-4":"FAIL","AC-5":"UNVERIFIED","AC-6":"UNVERIFIED","AC-7":"UNVERIFIED"}

- **整体批次进度 42.9%（3/7）**，P0 为 75%（3/4）。尚余 AC-4 冻结恢复、故障诊断与多桶隔离，以及 AC-5 至 AC-7 实盘准入、对账与测试环境成交。
- **第 10 轮进度 66.7%（2/3）**。R10-2、R10-3 通过，关闭 F-11、F-12。R10-1 的原反例已修复，同一存量订阅在首次导入较晚时仍能绕过显式恢复，F-10 保留。
- **本轮执行者评分 85/100**。从 100 分扣 F-10 共 15 分。三个时序下均实测到未经恢复的自动开仓单，同因合并计分。[独立实测](evidence/review-late-import.txt)

## F-10 · 缺陷严重性 P0 · 存量订阅的暂停效果取决于用户何时打开交易列表

R10-1 → R6-2 / AC-4。冻结前已经绑定账户并自动运行的存量订阅，解冻后应等待用户显式恢复。第 9 轮反例是在冻结期间完成首次导入。本轮对该时序已通过。A 沿用本轮 r10a 夹具，改变首次列表请求与解冻的相对次序，并在尚无交易 ID 时从账户维度检查订单。[冻结联动 §4.3](../../../../docs/references/requirements/2026-12-09-account-trade-management-requirements.md#L270) · [存量配置 §5.9](../../../../docs/references/requirements/2026-12-09-account-trade-management-requirements.md#L519) · [Q-7](../../../../docs/references/requirements/2026-12-09-account-trade-management-requirements.md#L620)

从仓库根运行以下命令。一次性副本复用 Spring MockMvc、PostgreSQL Testcontainers、真实事务和计划轮询器。21 项中 B 的 17 项与 A 的反向删除用例均通过，3 个新断言失败。测试账户现金 10000，桶 1000，5m 存量 PAPER 订阅在冻结前已开启 AUTO。解冻后无 enable 或 resume 请求，送入一根新鲜 BUY 信号，收盘 100、止损 93、目标 121。预期全部零开仓单、零成交。[脚本](evidence/review-late-import.py) · [输出](evidence/review-late-import.txt)

```bash
python3 -B pir/2026-12-13-001-crypto-trade-lifecycle/iterations/010/evidence/review-late-import.py
```

| 用例 | 先后及观察点 | 实测 |
|---|---|---|
| reviewNoListAtAll | 冻结 → 解冻 → 信号，全程不查列表，按 account_id 查 orders | 一张 NEW，auto_executed=true、trade_task_id=null |
| reviewListOnlyAfterUnfreeze | 冻结 → 解冻 → 首次 GET 交易列表 → 信号 | RUNNING、pause=null、日志仅 IMPORTED，一张 NEW |
| reviewUnfreezeDuringImport | 冻结后首次 GET，在导入取账户锁前暂停，确认 FROZEN，解冻成功后继续导入 → 信号 | 同上，一张 NEW |

后两例各运行两次，结果一致。第一例无并发探针，排除了仅由线程调度造成的解释。反例核验至订单入库，未运行撮合。

冻结仅遍历已存在的开启交易。列表导入按取锁时账户的当前状态赋予暂停原因，解冻会清除冻结状态。轮询器可以为尚无交易行的 ACTIVE 订阅生成 tradeTaskId 为空的执行上下文。三个入口未共同保留这笔订阅曾受冻结约束的事实。[冻结清单](../../../../tradepulse-bootstrap/src/main/java/com/tradepulse/account/service/AccountManagementService.java#L363) · [解冻](../../../../tradepulse-bootstrap/src/main/java/com/tradepulse/account/service/AccountManagementService.java#L455) · [首次导入](../../../../tradepulse-bootstrap/src/main/java/com/tradepulse/trade/service/TradeTaskService.java#L849) · [轮询归因](../../../../tradepulse-bootstrap/src/main/java/com/tradepulse/position/service/SignalPlanPoller.java#L616)

第 8 轮交易行锁保护固定集合，第 9 轮账户锁协调开启和冻结，第 10 轮处理导入时账户仍冻结的情形。此次串行复现说明增加等待时间无法覆盖未导入订阅。下一步对照冻结提交时绑定的 ACTIVE 订阅与落库的暂停对象，检查解冻后轮询器到执行路径的关联。若缺少对应交易，在冻结时纳入这些存量订阅或采用等效持久暂停机制。若已有暂停记录仍放行，核对无交易 ID 的派发和计划执行。关闭要求覆盖上述三例、冻结前后原有导入时序、重复查询和恢复前后新旧信号，按账户与订阅交叉核对无遗漏，兼容从未冻结的存量配置。

## 独立复验与回归

- 独立复跑[第 9 轮脚本](../009/evidence/review-resume-membership.py) 10/10。冻结中完成导入后解冻仍 PAUSED，未恢复订单为空。关闭先完成时批量恢复返回 200、resumed=0，保持 OFF、PAUSED、MANUAL，零单。删除先完成时冻结 200，重读 FROZEN。
- **F-11 关闭**。行锁刷新后复核启用状态与原因。独立运行 r10g–m，失效、删除及重复候选跳过，同批其他有效候选恢复，恢复先完成再关闭仍停用，主动开启有效。隔离库 168、170 没有恢复日志和订单，172 恢复后成交一笔。[资格复核](../../../../tradepulse-bootstrap/src/main/java/com/tradepulse/trade/service/TradeTaskService.java#L392) · [批量统计](../../../../tradepulse-bootstrap/src/main/java/com/tradepulse/trade/service/TradeTaskService.java#L758)
- **F-12 关闭**。允许空结果的锁行查询避免对消失行执行持久化刷新。独立运行 r10n/p/q/r，验证冻结提交、未删除任务暂停、撤单、审计与跨账户隔离。B 的 r10n/p/q/r 覆盖删除先完成，A 补验 reviewFreezeLocksBeforeDelete，冻结先锁行并提交 200，删除等待后返回 409，重读 FROZEN、ACCOUNT_FROZEN。隔离库 173–175、177 已删除，176、178 保留暂停再关闭日志。[行锁](../../../../tradepulse-bootstrap/src/main/java/com/tradepulse/trade/service/TradeTaskLock.java#L43) · [锁调用方分析](evidence/r10-0-diagnosis.md) · [三组反向检查](evidence/r10-1-main-mutation-check.txt)
- F-07 至 F-09 原行为有效。A 运行第 7 轮 [交错脚本](../007/evidence/review-interleave.py) 34/34，执行先提交后关闭撤单，拒单重试 409。第 8 轮 [老脚本](../008/evidence/review-freeze-membership.py) 退出 1，仅首例预期 200 实得 422，R9b 确认原因 ACCOUNT_FROZEN，关闭先完成仍为 false/null。[旧响应回放](../007/evidence/review-flow.py) 退出 0，[新响应回放](evidence/r10-1-review-ui-after.py) 71/71，页面点击验至组件回调。
- 独立解析 B 的[时间线](evidence/r10-1-trade-control-20261216T073837Z.json) 267/267、[最终成交检查](evidence/r10-1-real-chain/paper_lifecycle_20261216T115745Z.json) 144/144，复投快照分别相等。首次成交检查预热时间窗失败，保留原记录。[入口探测](evidence/r10-1-entry-probe.txt) 260/260，其四组存量案例均已在解冻前完成导入。只读核对 tradepulse_e2e，164–167 均有 IMPORTED、SUSPENDED、RESUMED、DISABLED，计划 101–104 为 DRAFT 无单，105–108 各成交一次。161、162、180 各成交一笔，163 两笔成交及一笔撤销，计划 98 为 REJECTED。成交同桶，数量与持仓相符，现金加保证金各 10000。全库当前 NEW 为 0。独立反例运行于另行创建的临时数据库。

## 任务包与核验边界

2026-12-16，PIR 自行规划，批次 `pir/2026-12-13-001-crypto-trade-lifecycle`。PIR 3.1.0 检查器提示 legacy，沿用原 2.3.0 人工协议。[原方案](../../plan.md) · [首轮派工](../../implementation-prompt.md) · [来源评审](../009/review-report.md) · [本轮派工](repair-prompt.md) · [送审报告](implementation-report.md)

features/261213-trend-smc-full-chain 的原基线、HEAD、上游和 git ls-remote origin 同名引用均为 be198625602b82572dfd27949afd4f08a233f338，送审源码位于工作区。基线至 HEAD 及暂存区为空。26 份已跟踪修改和 15 份未跟踪业务文件中，排除外部 chart_compute.py、两份数据导入脚本及 V63 迁移，37 份归属文件 SHA-256 均吻合。相比第 9 轮续改 4 份、新增 1 份，32 份一致。原截图目录与批次文档另列。71 份已声明附件摘要前缀均匹配。实施报告 SHA-256 为 7c3e2b7445f57afaa5fb826bd817e8d609327441320d77514f9c1a25a5778ab3。

A 的隔离构建包含 V63，B 的实时链路 jar 早于该外部变动。B 已在含 V63 的副本重跑 [241 项 Java 测试](evidence/r10-1-main-java-focused-current-workspace.txt)。A 复核原始证据与隔离库终态，未重启隔离服务或重放整段实时行情。单笔写请求遇并发删行时的异常映射、不可经正常接口触达的关联交易缺失分支沿用 B 的风险记录。

## 阶段与交接

| 范围 | 结果 | 依据与剩余工作 |
|---|---|---|
| R10-1 | FAIL | F-10 三种晚导入或无导入路径产生 NEW |
| R10-2 | PASS | F-11 过期恢复候选跳过，R6-3 恢复通过 |
| R10-3 | PASS | F-12 两种先后均验证提交结果 |
| AC-1 | PASS | 时间线正常创建、开启和归属 |
| AC-2 | PASS | 运行器归属文件未变，沿用[第 5 轮证据](../005/review-report.md)及后续回归 |
| AC-3 | PASS | 任务 180 单笔模拟成交且复投幂等 |
| AC-4 | FAIL | R6-1、R6-3 通过，R6-2 待修。后续停更、指标失效、通知中断与重启、多桶反向隔离 |
| AC-5 | UNVERIFIED | 实盘准入与影子兼容 |
| AC-6 | UNVERIFIED | 回报、记账及对账 |
| AC-7 | UNVERIFIED | 交易所测试环境成交 |

上轮修复 0/1 → 本轮 2/3，原计划新派 0 项。步骤 4 第一组 1/3 → 2/3，恢复 1 项，首次通过 0 项。批次 3/7、P0 3/4。累计计划交付 2 轮、修复 8 轮。B 记录本轮约 6 小时 32 分钟，含后端修复与验证约 62 分钟及网络中断约 105 分钟。首条核心链路历时与累计净返工耗时未记录。

第 11 轮单独修复 F-10。通知中断与重启同样涉及自动派发和旧信号，先修复跨冻结周期的暂停依据，以便定位恢复时产生的订单。多桶授权 D3 待对齐。所有 P0 通过后再派 P1。
