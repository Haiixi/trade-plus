# 第 9 轮独立评审 · 账户冻结、关闭与恢复

## 结论

CHANGES_REQUESTED
PIR-AC: {"AC-1":"PASS","AC-2":"PASS","AC-3":"PASS","AC-4":"FAIL","AC-5":"UNVERIFIED","AC-6":"UNVERIFIED","AC-7":"UNVERIFIED"}

- **整体批次进度 42.9%（3/7）**，P0 为 75%（3/4）。余 AC-4 的启停与恢复、故障诊断和多桶隔离，以及 AC-5 至 AC-7 实盘准入、对账和测试环境成交。
- **第 9 轮进度 0%（0/1）**。R9-1 原有两例已修复，新增 7 个测试均通过。扩大到存量导入、批量恢复及删除后，仍有两条路径产生非预期新单，一条路径使冻结回滚。F-10 保留，新增 F-11、F-12。
- **执行者评分 62/100**。从 100 分扣 F-10 15 分（导入遗漏暂停）、F-11 15 分（关闭后再次开仓）、F-12 8 分（冻结回滚）。按行为各扣一次。三项都有独立复现。[实测输出](evidence/review-resume-membership.txt)

## 必修问题

从仓库根运行以下命令。脚本在一次性源码副本中扩展送审的 Spring MockMvc + PostgreSQL Testcontainers 测试类，使用真实业务事务和轮询器。最终共 10 项，7 通过、2 断言失败、1 异常。建单验证止于订单入库，未在这些反例中启动撮合。依据为冻结后必须显式恢复、关闭后停止产生订单及存量配置兼容。[复现脚本](evidence/review-resume-membership.py) · [冻结与解冻](../../../../docs/references/requirements/2026-12-09-account-trade-management-requirements.md#L270) · [关闭要求](../../../../docs/references/requirements/2026-12-09-account-trade-management-requirements.md#L426)

```bash
python3 -B pir/2026-12-13-001-crypto-trade-lifecycle/iterations/009/evidence/review-resume-membership.py
```

### F-10 · 缺陷严重性 P0 · 冻结期间首次导入的交易绕过显式恢复

R9-1 → R6-2 / AC-4。前轮对已建交易的普通开启与关闭检查通过。核对所有写入 enabled=true 的入口时发现，打开交易列表会触发存量导入。该路径独立写入开启状态，未检查账户的冻结状态，未进入本轮的账户协调逻辑。[列表入口](../../../../tradepulse-bootstrap/src/main/java/com/tradepulse/trade/api/TradeTaskController.java#L93) · [导入赋值](../../../../tradepulse-bootstrap/src/main/java/com/tradepulse/trade/service/TradeTaskService.java#L844)

`reviewLegacySubscriptionImportedDuringFreeze` 从正式接口创建现金 10000、资金桶 1000 的 PAPER 账户和 5m 存量订阅，确认风险并设 AUTO。先冻结，再首次 GET 交易列表。此时账户 FROZEN，导入交易 enabled=true、pause=null。解冻后没有执行恢复，发出新鲜 BUY 信号，实测 RUNNING、日志仅 IMPORTED、订单 [NEW]。此例串行即可复现。它与原 F-10 均为冻结漏管新进入的开启交易。

关闭条件为存量导入和冻结无论先后均遵守显式恢复，未恢复前零新开仓单和成交，恢复后新鲜信号可执行。保留订阅、金额、桶、执行模式和幂等导入。验证正常账户的存量导入及原有两种启停交错。

### F-11 · 缺陷严重性 P0 · 过期的批量恢复清单重新开启已关闭交易

R9-1 → R6-2、R6-3 / AC-4。批量恢复在逐项事务前取暂停清单。取交易行锁并刷新后，通用开启逻辑没有复核当前交易是否仍然开启且因指定原因暂停，直接设置开启。原检查用单笔 enable 恢复，未覆盖批量入口与关闭相交。[清单与逐笔调用](../../../../tradepulse-bootstrap/src/main/java/com/tradepulse/trade/service/TradeTaskService.java#L717) · [重新写入开启](../../../../tradepulse-bootstrap/src/main/java/com/tradepulse/trade/service/TradeTaskService.java#L508)

`reviewDisableAfterResumeSelection` 先冻结再解冻，确认仍有 ACCOUNT_FROZEN。发起 resume-by-reason，在取交易行锁前暂停，另一请求 disable 返回 200，实测 enabled=false、订阅 PAUSED、模式 MANUAL。继续原恢复请求，返回 200、resumed=1，交易变为 ACTIVE 订阅、AUTO 模式，DISABLED 后追加 ENABLED。新鲜信号产生 [NEW]。两次运行结果一致。

关闭条件为在锁内依据最新状态核对批量恢复资格，过期候选保持关闭、零成功计数、零误导日志、零开仓。另一顺序下关闭仍最终生效，同批仍符合条件的交易能正常恢复，正常显式开启保留。

### F-12 · 缺陷严重性 P1 · 冻结选中交易后并发删除导致整笔冻结回滚

R9-1 → R6-2 / AC-4。本轮代码和文档声明可跳过已删除行。独立补验实际提交结果推翻了这一声明。刷新时捕获实体缺失异常后仍可能处于只能回滚的事务中。[冻结锁行](../../../../tradepulse-bootstrap/src/main/java/com/tradepulse/account/service/AccountManagementService.java#L363) · [实体刷新](../../../../tradepulse-bootstrap/src/main/java/com/tradepulse/trade/service/TradeTaskLock.java#L27)

`reviewDeleteAfterFreezeSelection` 对尚无信号或订单的开启交易，在冻结选取清单后、锁交易行前暂停。关闭返回 200，删除返回 204，随后冻结抛出 UnexpectedRollbackException，提示事务被标记为 rollback-only。独立重查账户仍 ACTIVE。两次运行结果一致。MockMvc 抛出异常，未取得冻结 HTTP 响应码。

关闭条件为冻结成功提交，账户为 FROZEN，跳过删除项，对其余开启交易正确暂停、撤单并记录审计。以提交后新事务读回为准。检查实体刷新抛错时的回滚标记，采用允许行不存在的锁定查询或等效协调，验证另一事务顺序。

## 独立复验与证据范围

- 原 [第 8 轮脚本](../008/evidence/review-freeze-membership.py) 退出 1。第一例开启等待冻结后得到 422，旧断言要求 200。第二例关闭成功，冻结和解冻后均为 false/null。独立复跑 R9a–g 全通过，确认冻结先行返回 ACCOUNT_FROZEN、开启先行暂停且恢复前零单、关闭无误暂停、跨账户挂单保留、重复冻结 409。B 的两组反向检查分别命中 R9b/c 和 R9d。撮合先锁订单再锁账户的事实支持避免反序锁定。[测试](../../../../tradepulse-bootstrap/src/test/java/com/tradepulse/trade/TradeTaskFreezeMembershipInterleaveApiTest.java) · [反向检查](evidence/r9-1-main-mutation-check.txt) · [撮合](../../../../runtime/python/tradepulse_runtime/execution_engine/db.py#L121)
- F-07、F-08、F-09 原问题仍关闭。独立运行 [交错脚本](../007/evidence/review-interleave.py) 34/34，先建单后关闭最终 CANCELLED，拒单重试 409。[旧响应回放](../007/evidence/review-flow.py) 退出 0，[本轮界面回放](evidence/r9-1-review-ui-after.py) 71/71。人工确认、冻结、解冻待恢复及关闭展示正确。回放点击验证到组件回调。
- 独立解析 B 的 [时间线](evidence/r9-1-trade-control-20261216T031625Z.json) 267/267 和 [单笔链路](evidence/r9-1-real-chain/paper_lifecycle_20261216T043043Z.json) 144/144，两份复投前后快照各自相等。[成员探测](evidence/r9-1-membership-probe.txt) 193/193，四种先后均出现。暂停期间只生成带拦截说明的 DRAFT 符合零开仓要求。
- 只读查询 tradepulse_e2e。任务 146、150 仅 CREATED 且零订单。148、152 各有 SUSPENDED → RESUMED，计划 88、89 为 DRAFT 无单，90、91 为 EXECUTED 且各一笔 FILLED。115、116、144 各一笔成交，117 两笔成交且计划 80 REJECTED 对应 CANCELLED。上述成交均同桶，数量与持仓一致，各账户现金加保证金为 10000。112–157 共 46 项，仅 144 开启，暂停原因残留 0，全库 NEW 为 0。B 的 [Java 206 项](evidence/r9-1-main-java-focused.txt) 和 [Python 804 项通过、20 跳过](evidence/r9-1-python-full.txt) 为自验记录。A 未重放整段实时行情或复跑全部套件。

## 任务包与版本

2026-12-16，PIR 自行规划，批次 `pir/2026-12-13-001-crypto-trade-lifecycle`。可信 3.1.0 校验器返回 legacy，沿用 2.3.0 人工核验。[方案](../../plan.md) · [首轮派工](../../implementation-prompt.md) · [来源评审](../008/review-report.md) · [本轮派工](repair-prompt.md) · [送审报告](implementation-report.md)

分支 features/261213-trend-smc-full-chain。原始基线、HEAD、上游及独立 git ls-remote origin 核对的远端分支均为 be198625602b82572dfd27949afd4f08a233f338。送审对象为未提交工作区。基线到 HEAD 与暂存区无差异。24 个已跟踪修改含外部 chart_compute.py，13 个未跟踪业务文件，排除三个截图目录和批次文档。36 份归属文件 SHA-256 全部匹配，第 8 轮以来续改 4 份、新增 2 份，其余 30 份一致。53 份已声明附件摘要前缀全部匹配，扫描记录另列。实施报告 SHA-256 为 ea9daaadff481abd8e8eee412f30aad3997bd2031664188dc047782f5c8cb60d。范围内 git diff --check 通过。

## 验收、阶段与下一步

| 范围 | 结果 | 依据与缺口 |
|---|---|---|
| R9-1 | FAIL | 原启停交错已修复，F-10 仍有遗漏，F-11、F-12 阻断 |
| AC-1 | PASS | 正常创建及开启仍通过 |
| AC-2 | PASS | 运行器与前轮逐字节一致，沿用[第 5 轮独立核验](../005/review-report.md)和后续回归 |
| AC-3 | PASS | 任务 144 唯一成交，复投快照一致 |
| AC-4 | FAIL | R6-1 通过，R6-2 待修，F-11 推翻 R6-3 的关闭保证。另待停更、指标失效、通知中断与重启、多桶反向隔离 |
| AC-5 | UNVERIFIED | 实盘准入与影子兼容 |
| AC-6 | UNVERIFIED | 回报、记账与对账 |
| AC-7 | UNVERIFIED | 测试环境成交与核对 |

第 8 轮 1/2 → 第 9 轮修复 0/1，计划内新交付 0 项。步骤 4 第一组新增通过 0 项，原 2/3 调整为 1/3，P0 仍 3/4，整体仍 3/7。按历史计计划交付 2 轮、修复 7 轮。B 报告本轮约 4 小时 33 分钟，含后端及测试约 1 小时 43 分钟，跨轮净返工用时与首条核心链路历时未记录。

第 10 轮集中修复上述三项。第 7 轮仅做状态判断，第 8 轮锁定既有交易行，第 9 轮串行化常规启用和冻结，仍遗漏其他写入路径及事务提交失败。下一轮按全部进入开启状态的入口、批量候选失效及行消失逐项对照提交结果。故障注入与断线恢复依赖可验证的停用基线，恢复后接续。多桶授权 D3 待对齐，全部 P0 通过后再派 P1。
