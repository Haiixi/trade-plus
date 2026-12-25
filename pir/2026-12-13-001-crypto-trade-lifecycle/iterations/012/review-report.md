# 第 12 轮独立评审 · 冻结前无交易 ID 的存量信号计划解冻后不再开仓

## 结论

ROUND_ACCEPTED
PIR-AC: {"AC-1":"PASS","AC-2":"PASS","AC-3":"PASS","AC-4":"FAIL","AC-5":"UNVERIFIED","AC-6":"UNVERIFIED","AC-7":"UNVERIFIED"}

- **整体批次进度 42.9%（3/7）**，P0 为 75%（3/4）。AC-4 已通过 R6-1 人工确认、R6-2 冻结与显式恢复、R6-3 关闭与再开启；尚余停更行情、指标引用失效、通知中断与重启、异常诊断的部分原因及多订阅多桶反向隔离。AC-5 至 AC-7 实盘准入、对账和测试环境成交未到派工条件。
- **第 12 轮进度 100%（1/1）**。R12-1 修复经独立复跑确认：两个原反例均不再建单，F-10 关闭。步骤 4 第一组 3/3。
- **执行者评分 97/100**。无功能扣分。扣 3 分：仓库操作者于 18:09 将本轮成果提交并推送为 `63f7443` 后，[实施报告](implementation-report.md) 仍写「本轮改动未提交，暂存区为空」，[state.yaml](../../state.yaml) 的 `workspace.current_revision`（`34a55cd`）与 `current_dirty_files`（10 项）未更新为实际 HEAD 与 clean 状态；报告将 `pom.xml`、`.mvn/jvm.config` 列为「已有未提交文件（不属本任务，未触碰）」，而该提交把两者列入同次 Build 说明。两者内容仅为测试 / JVM 堆上限，不改变行为与验收。详见[独立复跑](evidence/review-011-legacy-dispatch-rerun.txt)、[新测试类复跑](evidence/review-new-test-class-rerun.txt)。

## R12-1 / F-10 复核通过

R12-1 → R6-2 / AC-4。派工要求冻结前已生成、交易 ID 为空的存量信号计划在暂停或恢复后均不得开仓，恢复后新鲜合法信号仍只成交一次。A 在与送审提交 `63f7443` 一致的源码副本 `/tmp/r12-review`（dev 主机，`git archive` 导出，无 `.git`）上从仓库根重复以下两个入口，均退出 0：

```bash
PAPER_ENGINE_PYTHON=/root/workspace/projects/trade-pulse/runtime/python/.venv/bin/python \
  python3 -B pir/2026-12-13-001-crypto-trade-lifecycle/iterations/011/evidence/review-legacy-dispatch.py
PAPER_ENGINE_PYTHON=/root/workspace/projects/trade-pulse/runtime/python/.venv/bin/python \
  mvn -o -B -pl tradepulse-bootstrap -Dtest=TradeTaskLegacyPlanOpeningApiTest test
```

- [第 11 轮脚本](evidence/review-011-legacy-dispatch-rerun.txt)：`Tests run: 16, Failures: 0, Errors: 0, Skipped: 0`。两个场景放行后计划仍 DRAFT、`trade_task_id=null`、`orders=[]`：`resume=false` 时交易 6 为 `pause=ACCOUNT_FROZEN`、日志 `[IMPORTED, SUSPENDED]`；`resume=true` 时交易 10 为 `pause=null`、日志 `[IMPORTED, SUSPENDED, RESUMED]`。首次不带 `PAPER_ENGINE_PYTHON` 的复跑中引擎用例被跳过，已用 dev 仓库的虚拟环境重跑，最终结果为全过。
- [新增聚焦类](evidence/review-new-test-class-rerun.txt) `TradeTaskLegacyPlanOpeningApiTest`：16 个用例全部通过、0 跳过（含 r12b2 的真实 Python 执行引擎），耗时 25.5 s。覆盖暂停与恢复后的自动执行、人工执行 409、补派发、生成与冻结交错、关闭与再次冻结、锁后刷新及原行为保留。

实现最小：`TradePlanOpeningGuard` 在计划 `trade_task_id` 为空但带 `subscription_id` 时，按订阅取该订阅当前的交易，且只认领与计划同用户、同账户的那一笔（[守卫](../../../../tradepulse-bootstrap/src/main/java/com/tradepulse/position/service/TradePlanOpeningGuard.java#L38) · [认领](../../../../tradepulse-bootstrap/src/main/java/com/tradepulse/position/service/TradePlanOpeningGuard.java#L88)）。认领后沿用既有检查：锁交易行并刷新 → 已关闭 / 已暂停（含 ACCOUNT_FROZEN 的恢复提示）→ 信号早于最近一次 ENABLED / RESUMED 的生效时间；认领路径不回退创建时间，自带归因却查不到交易仍拦截，独立手动计划、从未导入的存量订阅与融合组合路径保持原行为。轮询器 `dispatch` 的交易预检改用同一认领结果，暂停或未开启时不进入自动执行并记 MANUAL 影子（[轮询器](../../../../tradepulse-bootstrap/src/main/java/com/tradepulse/position/service/SignalPlanPoller.java#L992)）。设计文档与 API 文档同步补充「无交易归因的存量信号计划」一段。

## 提交、归属与抽查

- 送审基线：`63f74435aa23562f3fba27f32a409db41cfe2db7`（`34a55cd` 之上）。`git ls-remote origin refs/heads/features/261213-trend-smc-full-chain` 与本地 HEAD 一致，`git status --porcelain` 为空；原始基线 `be198625602b82572dfd27949afd4f08a233f338` 不变。提交 100 个文件、+70804/-23，其中 PIR 资料 93 个、业务与文档 7 个：`TradePlanOpeningGuard.java`、`SignalPlanPoller.java`、`TradeTaskLegacyPlanOpeningApiTest.java`、两份 spec/api 文档、`pom.xml`、`.mvn/jvm.config`。实施报告 SHA-256 为 `492EAC05681C36A9DC28A261F967AFA04A9178A3782EBEDD8E05E597D41E093D`。
- 实施报告自报：主会话一次性副本复跑 45 个 Java 测试类（46 类次）439 项，0 失败 0 错误 0 跳过；四组反向检查均命中预期用例；隔离栈 82 项新探测（暂停与恢复后人工执行 409、重启 Java 后补派发不补单、恢复后新鲜信号真实成交一次且复投幂等）PASS；冒烟 59、控制时间线 267、存量订阅冻结联动 183、入口探测 266、页面回放 34、端到端链路检查 144、Python 804 通过 20 跳过、Web 128 通过。A 逐份抽查了 [010 之后的原反例](../011/evidence/review-legacy-dispatch.txt)、本轮 `r12-0-repro-before.txt`、`r12-1-legacy-plan-opening.txt`、`r12-1-main-java-focused.txt`、反向检查与隔离栈日志等送审的 88 份材料中的关键结论（本轮评审另加入 2 份复跑记录）；除上述两个入口外，未逐项重跑 439 项 Java 回归、隔离栈探测与前端检查，回归结论以送审报告与证据为准。
- 保留的已知边界：懒导入前已生成且从未暂停过的存量计划仍可自动开仓（r12g2 刻意保留，符合需求 §5.9「不影响运行」）；本轮不回填历史计划的 `trade_task_id`；影子归属存在小差异；隔离库遗留此前轮次的开启交易（187–194 中 187、189 及 250、251）与测试账户，均无本轮成交，归属与清理由后续轮次核实。首次隔离栈探测的 attempt-1/attempt-2 因探测脚本自身缺陷失败，保留记录，第三次通过。上述均不构成本轮阻塞或功能扣分。
- F-07 至 F-12 既有行为由本轮回归覆盖：冻结前旧计划在暂停时与恢复后经人工执行均 409，重启后补派发不补单；从未冻结的存量订阅与其他账户照常。`pom.xml`、`.mvn/jvm.config` 属操作者接手前的工作区改动（surefire `argLine -Xmx1g`、JVM `-Xmx512m`），随 63f7443 一并提交，不属本轮业务改动，未回退。

## 任务包与阶段

2026-12-17，PIR 自行规划，批次 `pir/2026-12-13-001-crypto-trade-lifecycle`。3.1.0 检查器返回 legacy，沿用 2.3.0 人工协议。[首轮派工](../../implementation-prompt.md) · [原方案](../../plan.md) · [来源评审](../011/review-report.md) · [本轮修复提示](repair-prompt.md) · [本轮实施报告](implementation-report.md)

| 范围 | 结果 | 证据与缺口 |
|---|---|---|
| R12-1 | PASS | 原两例与新增聚焦类 16/16 独立复跑通过 |
| AC-1 | PASS | 正常创建、启用与资金归属，沿用[首轮验收](../005/review-report.md)及本轮冒烟、链路回归 |
| AC-2 | PASS | 运行器未变，Python 全量 804 通过 20 跳过 |
| AC-3 | PASS | 既有单笔成交与复投幂等证据，本轮端到端链路检查 144 项 |
| AC-4 | FAIL | 冻结恢复场景关闭；另缺停更行情、指标引用失效、通知中断与重启、异常诊断部分、反向多桶隔离 |
| AC-5 | UNVERIFIED | 实盘准入与影子兼容 |
| AC-6 | UNVERIFIED | 外部回报、记账与对账 |
| AC-7 | UNVERIFIED | 目标交易所测试环境成交 |

上轮修复 0/1 → 本轮修复 1/1。原目标新增派工 0 项，步骤 4 第一组新增通过 1 项，累计 3/3。P0 3/4，整体 3/7。历史累计计划交付 2 轮、修复 10 轮。本轮无新增未关闭 finding。

## 下一步

第 13 轮按原方案步骤 4 派下一组计划内交付：停更行情、指标引用失效、通知中断与进程重启三项，诊断可解释性作为每项的通过条件，见[第 13 轮提示](../../013/repair-prompt.md)。多订阅 / 多桶反向隔离依赖 D3 授权范围对齐，继续保留为专项目标；AC-4 整项在剩余条件全部验过后才计入批次，全部 P0 通过后再派 AC-5 至 AC-7。自本轮起，B 完成并自验后须提交并推送本轮改动，报告记录提交号与推送核实结果，再交 A 评审。
