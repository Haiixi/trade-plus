# 实施报告

## 状态
COMPLETED

## 摘要

第 12 轮修复第 11 轮评审留下的唯一 P0（R12-1 / F-10 / AC-4）：冻结**之前**就已由轮询器生成、`trade_task_id` 为空的信号计划，在解冻后、甚至显式恢复后仍会自动开仓。

- **开仓前按订阅认领当前交易。** `TradePlanOpeningGuard` 不再对空交易 ID 直接放行：计划带订阅 ID 时取该订阅当前的交易，且只认领与计划同用户、同账户的那一笔，再做和自带归因完全相同的检查——先锁交易行并刷新为最新状态，再依次判定已关闭、已暂停、信号收盘早于最近一次 ENABLED / RESUMED。自动执行、人工执行、补派发三条路径都经过这个入口。
- **生效时间口径。** 认领到的交易没有 ENABLED / RESUMED 日志时不按交易创建时间拦截：懒导入后用户从未重新开启的运行中交易保留原行为（需求 §5.9「不影响运行」）。冻结导入后再恢复或重新开启的交易必有 RESUMED / ENABLED 日志，晚于冻结前信号的收盘时间，旧计划一律被拦，原因写「信号早于交易本次生效时间」。
- **派发预检同步。** `SignalPlanPoller.dispatch` 的交易预检改用同一认领结果：认领到的交易不存在、未开启或已暂停时不进入自动执行，写「交易未开启或已暂停，未自动执行」并记 MANUAL 影子（影子归到认领到的交易）；交易运行中（含已恢复）时进入自动执行，由守卫按信号时效拦截，写「自动执行被拒：…」、AUTO_REJECTED 影子和「自动执行被拒」告警。
- **原行为保留。** 从未导入交易的存量订阅（无交易可认领）、独立手动计划、融合组合 / 遗留策略路径、其他账户、已正确归因的计划都不变；订阅改绑到另一账户后，原账户的计划不认领另一账户下的交易。
- **验证**：评审者的复现脚本修复前 `Tests run: 16, Failures: 2`，修复后 16 项全过、两个场景放行后计划仍 DRAFT 且零订单；新增测试类 16 个用例全部通过，四组反向检查各命中预期用例。主会话在一次性副本亲自复跑 45 个 Java 测试类（46 个类次）共 439 项（含真实 Python 执行引擎），0 失败 0 错误 0 跳过；亲自复跑评审者第 6–11 轮的 7 个脚本，只有第 8 轮保留已知的硬编码差异。隔离栈部署新 jar 后：冒烟 59 项、交易控制时间线 267 项、存量订阅冻结联动 183 项、入口探测 266 项、页面回放 34 项、端到端链路检查 144 项全部通过；本轮新探测 82 项通过——冻结前的旧计划在暂停时和恢复后经人工执行都返回 409，重启 Java 后补派发不补单，恢复后的新鲜信号经真实撮合成交一次且复投不重复。

## 工作区与基线

- 任务 ID 和相对批次路径：`2026-12-13-001-crypto-trade-lifecycle`，`pir/2026-12-13-001-crypto-trade-lifecycle/`
- 本地任务根目录：`/root/workspace/projects/trade-pulse`
- 提示词基线版本：`be198625602b82572dfd27949afd4f08a233f338`（分支 `features/261213-trend-smc-full-chain`，上游 `origin` 同名分支）；评审期间出现的本地提交 `cb4fb5008387e7ef8d67ae2c85752379fe7531af` 是本轮源码起点。
- 当前版本：`34a55cdbf97082c12919ee0b3af2a12e3b494939`（`cb4fb50` 之上只多第 11 轮评审报告、第 12 轮修复提示词和 state.yaml 的 docs 提交；接手时上游与 `git ls-remote` 同名引用均已指向 `34a55cd`）。本轮改动未提交，暂存区为空。
- 已有未提交文件（不属本任务，未触碰）：`pom.xml`（surefire `argLine -Xmx1g`，+15 行）与 `.mvn/jvm.config`（`-Xmx512m`），是仓库操作者设置的堆上限。主会话与实施者的构建、测试副本都带上 `.mvn/jvm.config`；评审者脚本自带的临时副本按脚本原样只复制 `pom.xml`（surefire 的堆上限随根 `pom.xml` 生效）。没有用 `MAVEN_OPTS` 或 `-DargLine` 调高。
- 接手核验：第 11 轮报告文件表的 39 个归属文件 SHA-256 逐份一致，5 个评审脚本、5 个受保护测试类、4 个外部文件摘要不变，见 `evidence/r12-0-main-takeover.txt`。
- 本任务负责的修改文件：本轮改动 5 个（主代码 2 个续改、测试 1 个新增、文档 2 份续改），第 11 轮文件表其余 35 个归属文件本轮逐字节未改（本轮归属文件共 40 个）（比对见 `evidence/r12-1-main-diffstat.txt`）。
- 受保护测试类（`TradePlanOpeningGuardApiTest`、`TradeTaskOpeningInterleaveApiTest`、`TradeTaskFreezeMembershipInterleaveApiTest`、`TradeTaskImportResumeRemovalInterleaveApiTest`、`TradeTaskFreezeLegacyImportCoverageApiTest`）与评审者第 6–11 轮脚本逐字节未动；新用例放在新测试类里，评审者脚本 `iterations/011/evidence/review-legacy-dispatch.py` 原样可跑。
- 生成的 PIR 文档：`iterations/012/implementation-report.md`（本文件）、`iterations/012/evidence/`（文件清单与 SHA-256 见 `evidence/r12-1-main-evidence-digests.txt`）、`state.yaml`；`iterations/012/repair-prompt.md` 由 A 生成。

## 修改文件

| 相对路径 | 修改归属及内容 | 未提交文件 SHA-256 或 DELETED |
|---|---|---|
| `tradepulse-bootstrap/src/main/java/com/tradepulse/position/service/TradePlanOpeningGuard.java` | 第 7 轮新增、第 8 轮续改；第 12 轮续改（30 增 7 删）：新增 `currentTradeTask(PositionPlan)`（第 88–99 行：计划自带 `trade_task_id` 时按 ID 查，否则带 `subscription_id` 时按订阅取当前交易，且只认领与计划同 `userId`、同 `accountId` 的那一笔）；`openingBlockReason` 改为先认领再做既有检查（第 38–44 行：计划不带归因且无交易可认领时保持放行，自带归因却查不到交易仍拦截），认领路径的生效时间只取最近一次 ENABLED / RESUMED 日志、不回退交易创建时间（第 73 行）；行锁与刷新、关闭 / 暂停文案与检查顺序不变 | `9177e03270127ac3697e9b4884ce31684b714d70dbdee87efb0903d97d26d1b3` |
| `tradepulse-bootstrap/src/main/java/com/tradepulse/position/service/SignalPlanPoller.java` | 第 2、3 轮；第 8–11 轮未改；第 12 轮续改（19 增 10 删）：注入 `TradePlanOpeningGuard`（第 112 行）；`dispatch` 的交易预检改用同一认领结果——计划自带交易 ID 或能认领到当前交易时，交易不存在 / 未开启 / 已暂停都写「交易未开启或已暂停，未自动执行」并记 MANUAL 影子（第 989–1000 行）；`saveShadowForPlan` 增加可指定影子归属交易的重载（第 1189–1195、1221 行）。`resolveContext`、`createPlanForSignal`、`dispatchPendingPlans`、锁与其他调用点未改 | `a9d5f31c13195a547ce5f64ccbfb5162452195f5a7fac8273af09cc3518f5931` |
| `tradepulse-bootstrap/src/test/java/com/tradepulse/trade/TradeTaskLegacyPlanOpeningApiTest.java` | 第 12 轮新增（1634 行，16 个用例 r12a–r12h）：真实 MockMvc + Testcontainers + 真实轮询器；闩锁停在 `autoExecute` / `planService.save` / `TradeTaskLock.lock` 之前制造交错。覆盖暂停中放行（r12a）、恢复后放行与新鲜信号开一张且复投幂等（r12b）、真实 Python 执行引擎成交（r12b2）、人工执行路径两次 409（r12c）、补派发（r12d）、计划落库前完成冻结（r12e1 / r12e2）、关闭与再次冻结（r12f1 / r12f2）、原行为保留六项（r12g1–r12g6）、锁后刷新（r12h）。夹具从第 11 轮测试类复制，人工执行辅助方法取自 `TradePlanOpeningGuardApiTest`；主会话把 `planService` 的一行注解由 `@Autowired` 改为 `@MockitoSpyBean` | `15927314ada6cd453c6cae8b62933de06f6d98cf03be8fd8b11b12f5104335ea` |
| `docs/superpowers/specs/2026-11-29-strategy-alert-position-risk-design.md` | 第 7–11 轮；第 12 轮续改（2 增 0 删）：第 276 行新增「无交易归因的存量信号计划（2026-12-17，第 12 轮）」一段，写明认领规则、检查顺序、生效时间口径、派发预检与影子、原行为边界 | `a6700c2328115aa6cc5a581ef09c35cd7459ee69a8df972f56729b46bb6b21a7` |
| `docs/superpowers/api/2026-11-29-strategy-alert-position-risk-api.md` | 第 7–11 轮；第 12 轮续改（2 增 0 删）：第 126 行新增同名一段，写明自动执行 / 人工执行（审批 → 预检 → 执行）的 409 与文案、`executionNote`、影子订单与告警、计划状态、行为边界 | `4c7cc3dc236919a08dcf3275cd128812ee72dac0061875ac3116112789f88875` |

## 关键决策

- **按订阅认领，但只认同用户同账户的交易。** 计划的 `trade_task_id` 为空而 `subscription_id` 非空时，取 `tradeTaskRepository.findBySubscriptionId`，并用 `userId`、`accountId` 与计划一致作为认领条件；不满足时按「无归因」处理，避免把另一账户的交易状态套到本计划上，也避免订单被跨账户归因。
- **认领路径的生效时间不回退交易创建时间。** 自带归因的路径保持原口径（最近一次 ENABLED / RESUMED，缺省回退交易创建时间）逐字节不变；认领路径只用 ENABLED / RESUMED 日志。按订阅认领到的交易一定晚于计划的信号（否则计划生成时就已带上交易 ID），若回退创建时间会让所有被认领的计划都被拦截，其中包含「从未冻结、只在闩锁期间被懒导入」的存量订阅——这与需求 §5.9「懒迁移不影响运行」相悖。反向检查 M2 专门验证这条边界：回退创建时间后 r12g2 立即失败。
- **守卫是唯一权威入口，预检只做同样识别。** 三条路径的实际建单都经过 `TradePlanOpeningGuard.openingBlockReason`；`dispatch` 预检调用同一个 `currentTradeTask`，让被认领且暂停 / 关闭的旧计划得到与自带归因计划相同的说明和 MANUAL 影子，不消耗自动执行、不发误导性的「自动执行被拒」告警。已恢复的旧计划由守卫按信号时效拦截，走 AUTO_REJECTED。
- **不给计划行回填 `trade_task_id`，不改 `resolveContext`、`createPlanForSignal`、冻结与导入逻辑、两个锁类和锁序。** 守卫拦截前外层事务不写计划行（沿用 `PositionPlanService` 第 653 行注释的约束：避免与独立事务写说明争用同一行）；影子订单的 `trade_task_id` 写认领到的交易，原因可从交易侧查到。
- **`dispatch` 的小差异。** 计划自带交易 ID 但交易已不存在时，影子的 `trade_task_id` 由原来的那个失效 ID 变为空；说明与原因枚举不变。
- **主会话直接改了测试类的一行。** 实施者落盘的新测试类把 `PositionPlanService planService` 写成了 `@Autowired`，16 个用例全部报 `NotAMockException`；按「单个文件不超过 5 行」的例外由主会话改成 `@MockitoSpyBean`，并通知实施者不要再用暂存副本覆盖。第一次失败的输出保留为 `evidence/r12-1-main-java-focused-attempt-1.txt`。
- **隔离库遗留 187–194 号交易未动。** 它们是第 11 轮首次探测中断留下的（187、189 开启，其余暂停，无成交），属本批此前资源；其用户口令随 `/tmp` 被重启清空，无法经正式入口关闭，直接改库违反「写操作只走正式 API」。本轮所有取证按新建账户隔离，基线见 `evidence/r12-0-db-baseline.txt`，终态见 `evidence/r12-1-main-db-final-state.txt`。
- **实施方式调整。** 首个后端实施者两次被 ZCode 运行时重启中断（12:04:56、13:0x），只完成了修复前复现；改为三个范围更小的实施者（主代码修复、新测试类与文档、隔离链路验证）。反向检查、评审者脚本复跑和部署 jar 构建由主会话在一次性副本里亲自执行，不再重复要求实施者做一遍。

## 本轮必达结果自验

| 本轮必达项 / 批次 AC | 验证入口、输入与命令 | 预期与实测结果 | 判定 | 证据位置 |
|---|---|---|---|---|
| R12-1 修复前复现 | 仓库根 `python3 -B pir/2026-12-13-001-crypto-trade-lifecycle/iterations/011/evidence/review-legacy-dispatch.py` | 修复前 `Tests run: 16, Failures: 2`，退出 1，两个失败为 `reviewLegacyDispatchWhileSuspended` / `reviewLegacyDispatchAfterResume`，与评审者输出一致 | PASS（基线成立） | `evidence/r12-0-repro-before.txt` |
| R12-1 评审者两个场景（暂停中放行 / 恢复后放行） | 同上，修复后；实施者一次、主会话亲自一次 | `Tests run: 16, Failures: 0, Errors: 0, Skipped: 0`，退出 0；两例放行后计划仍 DRAFT、订单为空 | PASS | `evidence/r12-1-review-legacy-dispatch-after.txt`、`evidence/r12-1-main-review-legacy-dispatch-rerun.txt` |
| R12-1 自动执行、人工执行、补派发、生成与冻结交错、关闭 / 再次冻结、锁后刷新、真实引擎成交 | 新测试类 `TradeTaskLegacyPlanOpeningApiTest`（16 个用例，真实 MockMvc + Testcontainers + 真实轮询器，r12b2 用真实 Python 执行引擎） | 16 / 16 通过，0 跳过 | PASS | `evidence/r12-1-main-java-focused.txt` |
| R12-1 反向检查（仅一次性副本） | M1 守卫恢复空 ID 放行；M2 认领路径回退创建时间；M3 预检只认已写入的交易 ID；M4 去掉同用户同账户条件 | 四组全部检出：M1 → r12a、r12b、r12c、r12e2、r12f1、r12f2、r12h；M2 → r12g2；M3 → r12d、r12e1；M4 → r12g6。每个阶段前后工作区摘要不变 | PASS | `evidence/r12-1-main-mutation-check.txt` |
| R12-1 隔离栈真实链路 | 部署 jar `tradepulse-bootstrap-r12.jar`（SHA-256 `ce3c099c82ceb73b1279a48d128886d25f3a6bb7d403d9e8b1d59741bfc20d18`，不含 V63）；`r12-1-legacy-plan-opening.sh run`：冻结前的旧计划经审批 → 预检 → 执行返回 409，恢复后仍 409；重启 Java 后补派发不补单；恢复后新鲜信号经真实撮合成交一次、复投不重复；从未冻结的存量订阅与其他账户行为不变 | 82 PASS / 0 FAIL，`RESULT: PASS`。P1：真实轮询器生成的 DRAFT 旧计划（订阅 ID 正确、`trade_task_id` 为空）在冻结 + 解冻后审批 200、预检 200、执行 409「交易已暂停（原因 ACCOUNT_FROZEN）…」，订单 / 成交 / 持仓 0、现金 10000；P2：显式恢复（200、resumed=1、日志 IMPORTED,SUSPENDED,RESUMED）后执行同一旧计划 409「信号早于交易本次生效时间…」，等两个轮询周期订单仍 0；P4：真实重启隔离 Java（pid 93224 → 328953，外部 Java 不变），重启后两个轮询周期旧计划不补单，再审批 / 再执行仍 409；P3：重启后恢复账户上的新鲜信号成交一次（计划带导入的交易 ID，1 张 FILLED 订单、1 笔成交、1 条持仓，现金 + 保证金 = 10000，资金桶一致），复投并等两个轮询周期仍 1 单 1 成交；P5：从未冻结的存量订阅照常自动开仓一张（订单 `trade_task_id` 为空），复投不重复；P6：账户 A 冻结解冻后其交易暂停，账户 B 照常开仓一张且不归到 A 的交易，A 订单 0。日志窗口无 5xx、死锁、锁超时。前两次尝试因探测脚本自身的缺陷失败（缺预检辅助函数；包装脚本常量未改名导致未真正重启），保留为 attempt-1 / attempt-2 | PASS | `evidence/r12-1-legacy-plan-opening.txt`（JSON：`r12-1-legacy-plan-opening-20261217T092108Z.json`；重启前日志：`r12-1-java-log-before-restart.txt`） |
| 受影响回归（计划、交易、账户、订阅、诊断、轮询器、撮合、模拟盘） | 主会话在一次性副本复跑 45 个测试类（46 个类次）（含真实 Python 引擎） | 核心 16 类 246 项、其余 15 类 66 项、补充 15 类 127 项，全部 0 失败 0 错误 0 跳过 | PASS | `evidence/r12-1-main-java-affected-core.txt`、`r12-1-main-java-affected-rest.txt`、`r12-1-main-java-supplementary.txt` |
| 评审者第 6–11 轮脚本 | 第 10 轮 21 项、第 9 轮、第 8 轮、第 7 轮交错与流程、第 6 轮、第 11 轮 | 第 10 轮 21 / 21；第 9 轮退出 0；第 7 轮交错 34 / 34、流程退出 0；第 6 轮退出 0；第 8 轮仅首例因硬编码 200 实得 422 退出 1（冻结先提交的预期，R9a/b 等效覆盖） | PASS（第 8 轮为已知差异） | `evidence/r12-1-main-review-*-rerun.txt` |
| R6-1 / R6-3、AC-1、AC-3 直接回归 | 隔离栈冒烟、交易控制时间线、端到端链路检查、回归包 | 冒烟 59 / 0；时间线 267 / 0；端到端链路检查 144 项通过（复位后首次有效上穿唯一成交，复投仍一单） | PASS | `evidence/r12-1-smoke.txt`、`r12-1-trade-control.txt`、`r12-1-real-chain-console.txt` |
| AC-2 回归 | Python 全量、策略运行器 | 804 通过、20 跳过（与第 11 轮一致） | PASS | `evidence/r12-1-python-full.txt` |
| 回归包 | `r12-1-regress.sh`：Web 七个测试文件、`tsc -b`、Python 全量、前五轮评审复现脚本、F-06 替身清理检查、端到端链路检查、栈状态、只读查询、敏感值扫描 | 第 1–8 步通过：Web 128 / 0、`tsc -b` 无错误、Python 全量 804 通过 20 跳过、前五轮评审复现脚本全部退出 0、F-06 替身清理 107 / 0 与容器归属检查通过、端到端链路检查 144 项 PASS、栈状态正常、只读查询无异常。第 9 步敏感值扫描首跑报 1 处未打码邮箱（位于链路检查控制台输出，测试账号标识），补打码后单独复扫 `RESULT: CLEAN`；主会话对 `iterations/012` 全量的最终扫描：证据数据 0 命中、密钥字面量 0 命中（隔离库口令与产品名同值的碰撞按非凭据处理，与第 11 轮口径一致） | PASS（第 9 步补打码后 CLEAN） | `evidence/r12-1-regress.txt` |

补充受影响项的复验结果和外部阻塞的恢复条件：隔离栈既有链路探测全部复跑并与第 11 轮持平——存量订阅冻结联动 S1–S6 183 / 0（F-10 无列表与晚导入）、入口探测 266 / 0、页面回放 34 / 0，见 `evidence/r12-1-legacy-freeze-chain.txt`、`r12-1-entry-probe.txt`、`r12-1-review-ui-after.txt`。F-07 至 F-09 由第 7 轮交错脚本 34 项、第 11 轮类 14 项与 `TradePlanOpeningGuardApiTest` 12 项覆盖，F-11、F-12 由第 10 轮脚本 21 项覆盖。AC-4 的其余 P0（停更行情、指标失效、通知中断与重启、异常诊断、多订阅多桶反向隔离）不在本轮范围。没有外部阻塞。

## 阶段进度

本轮交付优先级 P0，步骤 4 修复 1 项（R12-1），原计划新增派工 0 项。首次实测通过的结果与证据：

- 修复落地后评审者脚本 16 / 16（13:38，`r12-1-review-legacy-dispatch-after.txt`）。
- 新测试类 16 / 16（14:52，`r12-1-main-java-focused.txt`）。
- 隔离栈冒烟 59 / 0（14:15）、时间线 267 / 0（14:56）、S1–S6 183 / 0（15:05）、入口探测 266 / 0（15:15）、页面回放 34 / 0（15:24）、端到端链路检查 144 项（15:45）。
- 本轮新探测 82 / 0（17:35，含 17:30 的隔离 Java 真实重启）；主会话回归包 16:50 完成（第 1–8 步通过，第 9 步补打码后 17:40 复扫 CLEAN）；数据库终态与进程核对 17:40（`r12-1-main-db-final-state.txt`）。

同级待办与恢复条件：无。隔离栈保持运行供评审者复用（进程、端口与归属见 `evidence/r12-1-main-process-check.txt`），未执行 `down`；容器归属记录为「非本脚本创建，down 时保留」。本轮约 6 小时 20 分钟（11:31 接手至送审），其中约 1 小时消耗在两次运行时重启后的恢复与重派上；核心链路单次耗时未单独计时。

## 相对于提示词的偏离

- **新用例放在新测试类**，没有扩展评审者脚本所追加的第 11 轮测试类，以保证评审者脚本原样可跑、受保护测试类逐字节不变。
- **主会话直接改了新测试类的一行注解**（`@Autowired` → `@MockitoSpyBean`），按「单个文件不超过 5 行」的例外处理，见「关键决策」。
- **反向检查、评审者脚本复跑和部署 jar 构建由主会话执行**，没有要求实施者再做一遍；提示词只要求变异检查在一次性副本里执行，未限定执行者。
- **实施拆成三个范围更小的任务**（主代码修复、新测试类与文档、隔离链路验证），原因是首个实施者两次被运行时重启中断，见「关键决策」。
- **端到端链路检查共跑三次**：第一次（15:24）在 5 分钟块末前 36 秒启动，预热 K 线里有一根未收盘被接口 400 拒绝，是启动时机问题，保留为 `r12-1-real-chain-attempt-1/`；第二次（15:45）144 项通过；第三次是主会话回归包（16:50）144 项通过。回归包的轮转规则把第二次的控制台输出改名为 `r12-1-real-chain-console-attempt-1.txt`，它实际是一次成功的运行（文件名有误导，内容未改，仅做了一处邮箱打码）。
- **证据补打码一处**：上述控制台输出里一个未打码的测试邮箱，替换前后摘要记在 `evidence/r12-1-main-redaction-note.txt`；回归包 Step 9 因此首跑 FINDINGS，复扫 CLEAN。
- **新探测里 P1、P2 共用同一账户与同一张旧计划**（P2 在 P1 之后对同一计划恢复再执行），P4 针对的因此是一张已审批的旧计划；「未审批的 DRAFT 旧计划在重启后补派发不补单」这一组合由 Java 用例 r12d 覆盖。
- **主会话回归包与隔离链路验证在时间上并行**（16:27–16:50，当时没有探测在跑）；回归包的链路检查与文件轮转影响了验证实施者的控制台文件名，内容未被修改。

## 未解决问题与风险

- **懒导入后未重新开启的在途旧计划仍可开仓**：从未冻结的存量订阅在闩锁期间被懒导入（交易运行中、只有 IMPORTED 日志）时，导入前收盘的旧计划照常开仓，订单 `trade_task_id` 为空。这是刻意保留的原行为（需求 §5.9「不影响运行」，r12g2）；若评审认为应当拦截，只需让认领路径回退交易创建时间，r12g2 的期望随之反转。
- **不回填计划行的 `trade_task_id`**：被拦的旧计划本身仍不带交易 ID，按交易 ID 查询计划列表时看不到它；拦截原因在计划的 `execution_note`、影子订单（影子带认领到的交易 ID）和告警里可查。
- **`dispatch` 影子归属的小差异**：计划自带交易 ID 但交易已被删除时，影子的 `trade_task_id` 由原来的失效 ID 变为空。
- **隔离库遗留对象**：第 11 轮的 187–194 号交易未动；本轮留下端到端链路检查的 250、251 两笔开启交易（与此前各轮的 219 同类，脚本设计如此）；探测账户的已成交持仓沿前序惯例未平仓。本轮探测导入的存量交易已全部经正式 API 关闭，没有留下开启状态的导入交易。
- **AC-4 的其余 P0**（停更行情、指标失效、通知中断与重启、异常诊断、多订阅多桶反向隔离）未开工，不在本轮范围。
- **过程风险**：本轮两次被 ZCode 运行时重启打断，耗时约 6 小时 20 分钟；没有未完成的必达项。

## 建议评审重点

- 评审者脚本的两个场景之外，新测试类里与「同因」直接相关的三个：`r12c`（人工执行路径在暂停时、恢复后都 409）、`r12d`（补派发：未派发就中断的旧计划被预检拦下，恢复后不重复派发）、`r12e1` / `r12e2`（计划落库前完成冻结：e1 预检拦截，e2 恢复后守卫按信号时效拦截）。
- 生效时间口径的边界：`r12g2` 与反向检查 M2。如果评审者认为懒导入后未重新开启的在途旧计划也应当拦截，只需把认领路径的 `orElseGet` 改回 `task.getCreatedAt()`，r12g2 的期望随之反转。
- 跨账户认领：`r12g6` 与反向检查 M4。
- 锁后刷新：`r12h`（守卫停在行锁进入处，另一线程恢复先提交，放行后按最新 RESUMED 日志拦截）。
- 隔离栈人工执行与重启：`evidence/r12-1-legacy-plan-opening.txt` 中的 P1、P2、P4。
