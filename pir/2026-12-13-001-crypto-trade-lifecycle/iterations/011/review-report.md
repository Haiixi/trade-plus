# 第 11 轮独立评审 · 冻结前已建计划可在解冻后自动开仓

## 结论

CHANGES_REQUESTED
PIR-AC: {"AC-1":"PASS","AC-2":"PASS","AC-3":"PASS","AC-4":"FAIL","AC-5":"UNVERIFIED","AC-6":"UNVERIFIED","AC-7":"UNVERIFIED"}

- **整体批次进度 42.9%（3/7）**，P0 为 75%（3/4）。尚余 AC-4 冻结恢复、故障诊断及多桶隔离，AC-5 至 AC-7 实盘准入、对账和测试环境成交。
- **第 11 轮进度 0%（0/1）**。R11-1 原有三个场景已修复，新增两例均出现旧计划开仓。F-10 仍为 P0。步骤 4 第一组 2/3，R6-1、R6-3 通过，R6-2 待修。
- **执行者评分 83/100**。100 分扣 F-10 共 15 分，两个反例同因合计。另扣 2 分，首次探测中断后遗留 8 笔启用状态的测试交易，影响隔离库后续计数。详见[独立实测](evidence/review-legacy-dispatch.txt)及[实施报告](implementation-report.md)。

## F-10 · 缺陷严重性 P0 · 冻结前生成的无交易 ID 信号计划绕过暂停和生效时间检查

R11-1 → R6-2 / AC-4。派工要求显式恢复前零开仓、恢复后旧信号零补单。B 的原证据验证了冻结完成后送入的信号。A 补验计划已生成、自动执行尚未开始时冻结账户的情形。[当前派工](repair-prompt.md) · [冻结规则](../../../../docs/references/requirements/2026-12-09-account-trade-management-requirements.md#L270) · [原方案](../../plan.md)

从仓库根执行下列脚本。一次性源码副本复用 B 的 Spring MockMvc、PostgreSQL Testcontainers 和真实轮询器。仅在调用 autoExecute(Long, String) 时用闩锁延迟执行，放行后调用原方法。送审 14 项全过，独立增加 2 项失败，退出 1，无跳过或环境错误。[脚本](evidence/review-legacy-dispatch.py) · [输出](evidence/review-legacy-dispatch.txt)

```bash
python3 -B pir/2026-12-13-001-crypto-trade-lifecycle/iterations/011/evidence/review-legacy-dispatch.py
```

使用两个独立 PAPER 账户，现金 10000、桶 1000，5m ACTIVE 存量订阅，AUTO。首次列表前送入 BUY 信号，收盘 100、止损 93、目标 121。等待真实轮询器生成 DRAFT 并进入自动执行调用，确认计划有正确订阅、trade_task_id 为空，账户订单为 0。另一线程完成冻结和解冻，验证已导入交易的暂停原因。两例均应零新单。

| 用例 | 放行旧请求前 | 放行后独立读库 |
|---|---|---|
| reviewLegacyDispatchWhileSuspended | 订阅 8，交易 6，日志 IMPORTED、SUSPENDED，未调用恢复 | 交易仍有 ACCOUNT_FROZEN，计划 EXECUTED，账户新增 NEW，auto_executed=true，trade_task_id=null |
| reviewLegacyDispatchAfterResume | 订阅 11，交易 10，显式恢复返回 200、resumed=1，日志已有 RESUMED | 冻结前旧计划 EXECUTED，账户新增 NEW，auto_executed=true，trade_task_id=null |

两例验证至订单入库，未运行这两笔订单的撮合。信号与计划均由正常轮询路径生成。测试直接查账户下全部订单，避免按交易 ID 过滤漏计。

冻结现在会在同一事务内为运行中的存量订阅建立暂停交易。此前生成的计划仍保留空交易 ID。轮询器按当时的上下文写计划，派发按已写入的交易 ID 判断暂停。开仓守卫遇到空 ID 直接放行，无法核对这笔订阅后来导入的交易及最近恢复时间。上述两例都走了真实自动执行。手动执行与补派发共享部分路径，作为影响范围复验。[冻结导入](../../../../tradepulse-bootstrap/src/main/java/com/tradepulse/account/service/AccountManagementService.java#L384) · [计划归因](../../../../tradepulse-bootstrap/src/main/java/com/tradepulse/position/service/SignalPlanPoller.java#L779) · [派发](../../../../tradepulse-bootstrap/src/main/java/com/tradepulse/position/service/SignalPlanPoller.java#L989) · [开仓守卫](../../../../tradepulse-bootstrap/src/main/java/com/tradepulse/position/service/TradePlanOpeningGuard.java#L37) · [自动执行](../../../../tradepulse-bootstrap/src/main/java/com/tradepulse/position/service/PositionPlanService.java#L655)

关闭条件为两例均零开仓单和成交，暂停或信号过期的原因可查。恢复后新鲜合法信号仍能成交一次，复投幂等，账户、订阅、桶与交易归属一致。检查无交易 ID 的存量计划、自动及人工执行与补派发，保留独立手动计划、从未冻结的存量订阅及其他账户的既有行为。

## 原反例和受影响回归

- A 原样复跑[第 10 轮脚本](../010/evidence/review-late-import.py) 21/21。全程无列表时账户零单，解冻后首次列表和导入期间解冻均为 PAUSED、ACCOUNT_FROZEN、零单。冻结先锁行后删除返回 409。将 r10c 的单处断言差异反向应用到内存副本后，摘要恢复为第 10 轮的 1e4ad1be…，确认修改仅限冻结提交时从空表变为一笔已暂停交易及其日志。[差异](evidence/r11-1-protected-r10c-change.txt)
- A 在扩展测试中复跑 r11a–l 的 14 项。并发列表幂等，旧入口冻结时 422，非运行态写入正常，失败回滚与重试通过。r11d2 由真实 Python 引擎成交，订单数量 1.42857142。B 的五组反向检查见[记录](evidence/r11-1-main-mutation-check.txt)。
- F-07、F-08、F-09、F-11、F-12 既有行为仍通过。[第 9 轮](../009/evidence/review-resume-membership.py) 10 项通过，[第 7 轮交错](../007/evidence/review-interleave.py) 34/34，批量失效候选 resumed=0，并发删除后冻结 200，先执行后关闭为 CANCELLED，拒单重试 409。[第 8 轮脚本](../008/evidence/review-freeze-membership.py) 退出 1，仅原断言期待 200 实得 422，符合冻结先提交的预期。旧响应回放通过，本轮[存量交易页面回放](evidence/r11-1-review-ui-after.py) 34/34。
- A 逐项读取 B 的[存量链路](evidence/r11-1-legacy-freeze-chain-20261217T001024Z.json) 183/183、[控制时间线](evidence/r11-1-trade-control-20261216T231825Z.json) 267/267、[单笔成交](evidence/r11-1-real-chain/paper_lifecycle_20261217T003502Z.json) 144/144。评审环境中断后重跑受影响的脚本。隔离容器 1f590221b9fa 退出，A 只读挂载其原始卷，在无网络临时副本中完成恢复与 SQL 核验。202–206 每笔均有 DRAFT 无单及 EXECUTED 对应一笔 FILLED，订阅、账户、桶、成交量和持仓一致，现金加保证金各 10000。184、185、219 各成交一笔，186 两笔成交及一笔撤销。账户编号大于 137 的三张空交易 ID 订单均为手动撤单，NEW 为 0。独立反例来自另建的测试库。
- B 首次探测失败后，187–194 中 187、189 为开启态，另 6 笔为暂停，均无成交。后续测试按独立账户取证。建议失败清理使用 finally，并记录未清理对象。B 自报首次变异检查误写工作区、提前切送审状态，后已恢复并重跑。A 复核最终版本及独立行为，未重新部署实时栈或完整重跑 B 的 [296 项 Java 自验](evidence/r11-1-main-java-focused.txt)。

## 任务包与阶段

2026-12-17，PIR 自行规划，批次 `pir/2026-12-13-001-crypto-trade-lifecycle`。3.1.0 检查器返回 legacy，沿用 2.3.0 人工协议。[首轮派工](../../implementation-prompt.md) · [来源评审](../010/review-report.md) · [本轮实施报告](implementation-report.md)

分支 features/261213-trend-smc-full-chain。评审开始时原基线、HEAD、上游及 git ls-remote origin 同名引用均为 be198625602b82572dfd27949afd4f08a233f338。基线至 HEAD 与暂存区为空，送审源码在工作区。27 份已跟踪修改、16 份未跟踪业务文件。排除外部 chart_compute.py、两个数据导入脚本、V63 迁移、原截图和批次资料。39 份归属文件完整 SHA-256 匹配，上一轮以来 5 份续改、2 份新纳入、32 份一致。97 份附件摘要前缀匹配。实施报告 SHA-256 为 c96ee5d62a140c403af3528d92900a09805670c3530c19721c0eca560b59ef1a。隔离部署 jar 未含外部 V63，A 的临时源码测试包含 V63。

| 范围 | 结果 | 证据与缺口 |
|---|---|---|
| R11-1 | FAIL | 原三例通过，冻结前已生成的计划仍能开仓 |
| AC-1 | PASS | 正常创建、启用与资金归属 |
| AC-2 | PASS | 运行器未变化，沿用[时点及重试验收](../005/review-report.md)及本轮回归 |
| AC-3 | PASS | 任务 219 唯一成交，复投快照一致 |
| AC-4 | FAIL | R6-2 待修，另缺停更、指标失效、通知中断与重启、反向多桶隔离 |
| AC-5 | UNVERIFIED | 实盘准入与影子兼容 |
| AC-6 | UNVERIFIED | 外部回报、记账与对账 |
| AC-7 | UNVERIFIED | 目标交易所测试环境成交 |

上轮 2/3 → 本轮修复 0/1。原目标新增派工 0 项，步骤 4 第一组新增通过 0 项，累计 2/3。P0 3/4，整体 3/7。历史累计计划交付 2 轮、修复 9 轮。B 记录本轮约 10 小时 14 分钟，含后端实施约 7 小时 30 分钟。首次核心链路历时和累计净返工时间未记录。

## 交接前版本复核

评审期间出现本地提交 cb4fb5008387e7ef8d67ae2c85752379fe7531af，父提交为原基线。独立对比提交内 39 份归属文件与实施报告摘要、当前文件，全部一致，实施报告字节也一致。该提交共 817 个文件，包含原截图、批次资料、外部 4 份文件及 .gitignore，超出本次业务归属。远端复核时仍为 be19862。本批按旧协议核验工作区，按已验证的本地提交定位下一轮起点。提交归属及推送由仓库操作者处理。

## 下一步

第 12 轮继续修复 F-10。第 9、10 轮协调开启与导入，第 11 轮已令冻结提交时存在暂停对象。接下来以计划生成与实际执行的时间差为切入点，逐项对照计划的原交易 ID、按订阅定位的当前交易、锁后暂停状态与信号收盘时间。若关联为空先查订阅归属，若关联存在仍建单则检查锁序、状态刷新及生效时间。补派发与重启依赖相同开仓边界，待修复后接续。反向多桶授权 D3 待对齐，全部 P0 通过后派 P1。
