# 第 8 轮独立评审 · 交易启停并发与冻结展示

## 结论
CHANGES_REQUESTED

- **整体批次进度 42.9%（3/7）**。AC-1 至 AC-3 通过，P0 为 75%（3/4）。AC-4 尚缺账户冻结与启停交错、故障诊断和多桶隔离，AC-5 至 AC-7 待实盘阶段。
- **第 8 轮进度 50%（1/2）**。R8-2 通过。R8-1 原先的关闭后建单反例通过，但账户冻结与交易启停交错时仍可能绕过显式恢复。F-07、F-09 原问题关闭，新增 F-10。
- **执行者评分 82/100**。从 100 分扣 F-10 共 18 分。冻结过程中漏掉新开启的 AUTO 交易，解冻后未经用户恢复即建出订单。已关闭交易又被标为暂停与其同因，合并计分。

## F-10 · 缺陷严重性 P0 · 冻结期间交易清单发生变化，解冻后可自行开仓

R8-1 → R6-2 / AC-4。账户冻结需暂停该账户下全部开启中的交易，解冻后由用户显式恢复。第 8 轮将待暂停交易的查询移至撤单前，并复用这份清单直至提交。锁保护了已选中的行，待开启的任务未被选中。对清单中的任务加锁刷新后，暂停逻辑也未重新核验开关。此前用例均在固定的任务集合中执行。[账户冻结规则](../../../../docs/references/requirements/2026-12-09-account-trade-management-requirements.md#L270) · [冻结时选取交易](../../../../tradepulse-bootstrap/src/main/java/com/tradepulse/account/service/AccountManagementService.java#L349) · [逐笔暂停](../../../../tradepulse-bootstrap/src/main/java/com/tradepulse/account/service/AccountManagementService.java#L398) · [开启时检查账户](../../../../tradepulse-bootstrap/src/main/java/com/tradepulse/trade/service/TradeTaskService.java#L364)

从仓库根运行 `python3 -B pir/2026-12-13-001-crypto-trade-lifecycle/iterations/008/evidence/review-freeze-membership.py`，退出 1。脚本在一次性副本复用 B 的 Spring MockMvc、Testcontainers 和真实轮询器。每例创建独立 PAPER 账户，两笔 AUTO 交易分属不同策略和标的，A 开启、B 关闭。冻结线程完成清单查询后、首次锁行前用闩锁暂停，另一请求提交，再恢复冻结线程调用真实锁。送审的 7 项原测试通过，2 个新增断言失败。[独立复现](evidence/review-freeze-membership.py)

| 交错操作 | 预期 | 独立实测 |
|---|---|---|
| 查询后开启 B，随后完成冻结、解冻 | B 若已成功开启，应被暂停。若冻结先完成，应拒绝开启。未恢复前零新单 | B 开启成功。冻结和解冻后均为 enabled=true、pause=null。未调用恢复，送入新鲜信号触发一张 NEW 开仓单 |
| 查询后关闭 A，再完成冻结、解冻 | 已关闭任务保持关闭，暂停原因应为空 | A 为 enabled=false，仍被写入 ACCOUNT_FROZEN，解冻后仍残留 |

第一组复现使用 5m PAPER 信号、收盘价 100、止损 93、目标 121，调用真实 pollOnce。测试仅验证至订单入库，未运行撮合。第二组验证数据库状态，关闭优先的界面呈现可能掩盖残留暂停原因。

```text
REVIEW switch committed before freeze: startAnother=true
REVIEW frozen: enabled=true pause=null
REVIEW unfrozen without resume: enabled=true pause=null
REVIEW without explicit resume orders=[NEW]
REVIEW switch committed before freeze: startAnother=false
REVIEW frozen: enabled=false pause=ACCOUNT_FROZEN
REVIEW unfrozen without resume: enabled=false pause=ACCOUNT_FROZEN
```

关闭时须使同一账户冻结和交易启停有一致的提交顺序，核对暂停对象、日志、实际开仓结果和解冻后显式恢复。先查冻结选取时点、两事务读取的账户版本、锁获取及提交顺序，再决定账户级串行化或等效协调方式。只过滤已关闭的行可以修复第二例，第一例还要求并发开启不能漏掉。检查账户与交易锁顺序，防止引入死锁。

## 已关闭问题及回归

- **F-07 原关闭与开仓交错已修复**。独立复跑[第 7 轮并发脚本](../007/evidence/review-interleave.py)，34 项全过。关闭等待开仓提交，最终 enabled=false，唯一订单 CANCELLED。TradeTaskLock 以 PESSIMISTIC_WRITE 刷新交易行，守卫在事务内读取最新状态。B 的去锁反向检查命中 7/7。受测交易已在冻结清单中时，先建单后撤单及先冻结后拒绝的测试均通过。[行锁](../../../../tradepulse-bootstrap/src/main/java/com/tradepulse/trade/service/TradeTaskLock.java) · [交错用例](../../../../tradepulse-bootstrap/src/test/java/com/tradepulse/trade/TradeTaskOpeningInterleaveApiTest.java) · [去锁对照](evidence/r8-1-main-mutation-check.txt)
- **F-09 关闭**。A 运行[旧响应反例](../007/evidence/review-flow.py)及[新响应 Chrome 回放](evidence/r8-2-review-ui-after.py)，旧反例退出 0，新回放 71/71。两处诊断、影子订单表、运行日志和切换按钮均核验。冻结与解冻待恢复显示账户冻结，实际 MANUAL 保留等待人工确认，恢复后历史原因仍正确。Web 七文件独立测试 128/128。界面点击验证到组件回调，实际恢复请求由 HTTP 时间线覆盖。
- **F-08 仍关闭**。只读复核隔离库任务 86，计划 46 为 REJECTED，订单 27 为 CANCELLED，无成交。另两笔成交数量合计 2.49651142，现金 9857.14285743 加保证金为 10000。拒单旧提示与重新预检的矛盾仍为第 7 轮 P2 建议。
- **真实链路回归**。逐项复核 B 的[时间线](evidence/r8-1-trade-control-20261215T165350Z.json) 267/267、[单笔成交](evidence/r8-1-real-chain/paper_lifecycle_20261215T191008Z.json) 144/144，复投前后快照相同。[并发探测](evidence/r8-1-concurrent-probe.txt) 203/203，实际探测只观察到关闭或冻结先完成。A 联查现存隔离库，任务 84 手动成交一笔，85 显式恢复后自动成交一笔，86 两笔成交一笔撤销，111 一笔成交，均同桶且现金加保证金为 10000。任务 87–110 全部关闭，零订单和成交。A 未重新启停隔离栈或重放整段实时行情。

## 任务包与版本

2026-12-16，批次 `pir/2026-12-13-001-crypto-trade-lifecycle`。PIR 自行规划，检查器返回 legacy，依 2.3.0 协议人工核验。[方案](../../plan.md) · [首次派工](../../implementation-prompt.md) · [来源评审](../007/review-report.md) · [当前派工](repair-prompt.md) · [实施报告](implementation-report.md)

分支 `features/261213-trend-smc-full-chain`，基线及 HEAD 均为 `be198625602b82572dfd27949afd4f08a233f338`。基线至 HEAD 和暂存区均无差异。24 个未暂存、11 个未跟踪业务文件，单列外部 chart_compute.py 后，34 份关联文件完整 SHA-256 均匹配。前轮 26 份中续改 3 份，新增归属 8 份。三个原截图目录排除。47 份声明摘要的附件均匹配，凭据扫描文件单列。实施报告 SHA-256 为 `b31f0327e37e2c6c4e9a1685342876a36ca2cc6b1b5959ad05bf8daf967e5395`。B 报告的 Java 199 项及 Python 804 通过、20 跳过作为回归记录。[Java 汇总](evidence/r8-1-main-java-focused.txt) · [回归](evidence/r8-1-regress.txt)

## 验收与交接

| 范围 | 结果 | 关闭依据或剩余工作 |
|---|---|---|
| R8-1 | FAIL | 原执行与关闭顺序通过，冻结期间并发切换导致 F-10 |
| R8-2 | PASS | 新旧诊断完整页面和原因标签通过 |
| AC-1 | PASS | 账户、订阅与任务归属通过 |
| AC-2 | PASS | 运行器文件与第 7 轮一致，沿用时点及重试独立证据 |
| AC-3 | PASS | 任务 111 单笔成交与复投通过 |
| AC-4 | FAIL | 第一组 R6-1、R6-3 通过，R6-2 受 F-10 阻断。尚待停更、指标失效、断线重启及多桶隔离 |
| AC-5 | UNVERIFIED | 实盘准入与影子兼容 |
| AC-6 | UNVERIFIED | 实盘回报、记账与对账 |
| AC-7 | UNVERIFIED | 目标交易所测试环境成交 |

第 7 轮修复 1/3 → 第 8 轮 1/2。步骤 4 第一组新增通过 R6-3，累计 2/3。原问题关闭 2 项，新增 1 项，计划内新交付 0 项。P0 3/4，批次 3/7。已执行计划交付 2 轮、修复 6 轮。B 记录本轮约 4 小时 32 分钟，其中后端修复约 70 分钟、前端约 5 分钟，余为验证与交接等。跨轮返工精确用时及首条核心链路历时未知。

第 9 轮按 P0 派修 F-10。先前的单任务行锁已证实可保护固定集合，下一轮使用同账户双交易，验证清单发生变化时的锁与状态。断线恢复和故障注入也依赖可靠的暂停基线，待此项恢复后推进。多桶反向授权范围 D3 仍待对齐，全部 P0 通过后派发 P1。
