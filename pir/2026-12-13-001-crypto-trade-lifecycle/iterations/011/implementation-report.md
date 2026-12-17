# 实施报告

## 状态
COMPLETED

## 摘要

第 11 轮修复第 10 轮评审留下的唯一 P0（R11-1 / F-10 / AC-4）：冻结前已经绑定账户、正在自动运行、但还没有交易行的存量订阅不在冻结的暂停集合里，解冻后不经显式恢复就能自动开仓。

- **冻结时把存量运行订阅纳入暂停集合。** 冻结事务在账户咨询锁内、锁完既有开启交易行之后、撤单之前，把绑定到该账户、尚无交易的运行中订阅按懒导入同样的口径建成 `IMPORTED` 交易，`enabled=true`、`suspendedReason=ACCOUNT_FROZEN`，日志 `IMPORTED`、`SUSPENDED`。解冻后它们仍是暂停，要用户显式恢复。导入与冻结同事务，任一步失败整笔冻结回滚。
- **懒导入改为先取账户锁再判是否已导入。** 取锁前的存在性快路径去掉了，评审者「冻结期间列表线程停在锁前、期间完成解冻」的探针在冻结已经导入的情况下仍然触发，放行后在锁内发现已导入而幂等跳过。
- **旧订阅入口在冻结期间不能把订阅置为运行。** `PATCH /api/v1/strategy-subscriptions/{id}` 与 `PUT …/execution` 按「写入后的状态」判断，写入后是 `ACTIVE` 且 PAPER/LIVE 且绑定账户时先取该账户的咨询锁并刷新，账户冻结则返回 422 `ACCOUNT_FROZEN`；非运行态写入和未冻结账户照旧。
- **验证**：评审者的复现脚本修复前 `Tests run: 21, Failures: 3`，修复后 21 项全过、三个探针都没有失效。新增测试类 14 个用例全部通过，五次反向检查各命中预期用例。主会话在一次性副本亲自复跑受影响的 30 个 Java 测试类 296 项 0 失败 0 错误 0 跳过（补充的撮合、模拟盘、订阅等 15 个类与保证金引擎契约测试也复跑通过），并亲自复跑评审者的 5 个脚本。隔离链路：部署新 jar 后冒烟 59 项、时间线 267 项、三场景真实链路探测 183 项、页面回放 34 项、入口探测 266 项全部通过，端到端链路检查 144 项通过。

## 工作区与基线

- 任务 ID 和相对批次路径：`2026-12-13-001-crypto-trade-lifecycle`，`pir/2026-12-13-001-crypto-trade-lifecycle/`
- 本地任务根目录：`/root/workspace/projects/trade-pulse`
- 提示词基线版本：`be198625602b82572dfd27949afd4f08a233f338`（分支 `features/261213-trend-smc-full-chain`，上游 `origin` 同名分支）
- 当前版本：`be198625602b82572dfd27949afd4f08a233f338`（未提交，暂存区为空）
- 已有未提交文件：三个未跟踪截图目录（排除）；外部改动 `runtime/python/tradepulse_runtime/chart_compute.py`（`3625d1854029fc42…`）以及 2026-12-16 18:47 出现的两份数据导入脚本改动和新增迁移 `V63__drop_redundant_lookup_indexes.sql`，本轮都没有触碰；第 1–10 轮留下的 37 份归属文件，接手时与第 10 轮报告的摘要逐份一致，其中 5 份本轮续改（主代码 2 个、测试 1 个、文档 2 份），32 份本轮未改。
- 未提交项：接手时 45 条，送审时 47 条。多出的 2 条是本轮新增的测试类和本轮首次修改的 `StrategySubscriptionService.java`（此前不在归属清单里）。
- 本任务负责的修改文件：下表 39 个。本轮新增 1 个（Java 测试），首次纳入 1 个（`StrategySubscriptionService.java`），续改 5 个已有文件（主代码 2 个、测试 1 个、文档 2 份），其余 32 个本轮未改。本轮证据全部位于 `iterations/011/evidence/`。
- 受保护测试类：`TradePlanOpeningGuardApiTest.java`、`TradeTaskOpeningInterleaveApiTest.java`、`TradeTaskFreezeMembershipInterleaveApiTest.java` 逐字节未动。`TradeTaskImportResumeRemovalInterleaveApiTest.java`（评审者第 10 轮脚本把三个探针追加到它的副本末尾）只改了 `r10c` 的一处中间断言，见「关键决策」第 6 条；它的夹具、辅助方法和其他 16 个用例逐字节不变。
- 生成的 PIR 文档：`iterations/011/implementation-report.md`（本文件）、`iterations/011/evidence/`（98 个文件）、`state.yaml`；`iterations/011/repair-prompt.md` 由 A 生成。

## 修改文件

| 相对路径 | 修改归属及内容 | 未提交文件 SHA-256 或 DELETED |
|---|---|---|
| `tradepulse-bootstrap/src/main/java/com/tradepulse/position/service/TradePlanOpeningGuard.java` | 第 7 轮新增，第 8 轮续改（66 行增至 76 行）：注入 `TradeTaskLock`，查到交易后、读取状态之前先锁定交易行并刷新为库里最新状态（第 44–50 行）；行已被删除时返回「关联交易不存在，未执行计划」；第 9–11 轮未改 | `bd7b2eed4d6c2234948b3e5e737ab14708b1cf367282d2c783c596833c56cbcc` |
| `tradepulse-bootstrap/src/main/java/com/tradepulse/position/service/PositionPlanService.java` | 第 7 轮；第 8–11 轮未改（守卫调用点不变：`doExecute` 第 282–287 行，`autoExecute` 开仓分支第 655–659 行，都早于对本计划行的写入） | `56c05df9d7b1c634c30802a5b2c4ea22a3374ccbb204c9446584473c47ba51ed` |
| `tradepulse-bootstrap/src/main/java/com/tradepulse/position/service/PositionPlanReconciler.java` | 第 7 轮；第 8–11 轮未改 | `5d126b574e847997f1670dd25fce2cbd59af46441bff795183db2641a3d2f144` |
| `tradepulse-bootstrap/src/main/java/com/tradepulse/trade/service/TradeTaskDiagnosisService.java` | 第 7 轮；第 8–11 轮未改 | `b4a39c2470e2cab792ed2479ef6d5e139a4dcfe27559b90327108fd315b7a6cc` |
| `tradepulse-bootstrap/src/main/java/com/tradepulse/trade/service/TradeTaskLock.java` | 第 8 轮新增（30 行）；第 10 轮续改（27 增 3 删，现 55 行）：`lock(TradeTask)` 改为允许行不存在的原生加锁查询 `select id from trade_tasks where id = :id for no key update`（与原先 `PESSIMISTIC_WRITE` 在 PostgreSQL 上同强度），结果为空时由本类抛 `EntityNotFoundException`，不再对可能已消失的实体做 `refresh(task, PESSIMISTIC_WRITE)`（那条路径经 Hibernate 异常转换会把事务标成只能回滚）；行存在时已持有行锁，再 `refresh(task)` 刷新为最新已提交状态（第 43–53 行）；方法签名与 6 处调用点不变；第 11 轮未改（锁类与 6 处调用点都保持原样） | `6e78d8d96b50f562d49983644a062005f2091cf32d1fe619168ddf927d3bc093` |
| `tradepulse-bootstrap/src/main/java/com/tradepulse/trade/service/AccountMembershipLock.java` | 第 9 轮新增（39 行）：账户成员协调锁。`lock(accountId)` 执行 `pg_advisory_xact_lock(命名空间 + accountId)`，事务结束时自动释放；`refresh(Account)` 把账户实体刷新为最新已提交状态；第 10、11 轮未改 | `4da60980c57d3e4377fc614e941f8cb93c633d826c06bc4ccfcefe671cc8f2f8` |
| `tradepulse-bootstrap/src/main/java/com/tradepulse/trade/service/TradeTaskService.java` | 第 8 轮（12 增）；第 9 轮续改（5 增）；第 10 轮续改（87 增 13 删）；第 11 轮续改（79 增 18 删）：新增 `importRunningSubscriptionsOnFreeze`（`MANDATORY`，第 825–843 行，唯一键冲突转 409）；`importSubscription` 改为先只读解析、再取账户咨询锁、刷新账户、锁内判是否已导入（第 856–878 行），取锁前的存在性快路径删除；抽出 `resolveImportCandidate`（第 880 行）、`ImportCandidate`（第 906 行）与 `createImportedTask`（第 915 行） | `1ad51ca9e5f79d04c443a20e6b87bf9621fbe7237fede3d7355df0f72a8d10af` |
| `tradepulse-bootstrap/src/main/java/com/tradepulse/account/service/AccountManagementService.java` | 第 9 轮（12 增）；第 10 轮未改；第 11 轮续改（20 增 3 删）：构造注入 `TradeTaskService`（第 47、102 行）；`freeze` 在锁完既有开启交易行并按 `enabled` 过滤之后、撤单循环之前调用 `importRunningSubscriptionsOnFreeze`（第 384–385 行）；操作记录的暂停数改为包含冻结时导入的交易，有导入时追加「其中冻结时导入存量订阅 M 个」（第 418–424 行）；`suspendTradesOnFreeze` 的注释更新为准确的依赖说明 | `06c0b8c150e6c15902886abb105a4b3f3482473908943b8d782f1ef5d0aa1111` |
| `tradepulse-bootstrap/src/main/java/com/tradepulse/subscription/service/StrategySubscriptionService.java` | 第 11 轮首次纳入本任务（此前未改；57 增 3 删）：注入 `AccountRepository` 与 `AccountMembershipLock`（第 49–50 行）；`patch`、`updateExecution` 先算出写入后的状态并调用 `rejectIfRunningOnFrozenAccount`（第 182、199 行）：写入后为运行态时取目标账户咨询锁并刷新，账户冻结返回 422 `ACCOUNT_FROZEN`（第 212–245 行） | `982899a0ca5496db81ff0192d7778b1ac9cafdae94e0c715196fe1e3263efa37` |
| `tradepulse-bootstrap/src/test/java/com/tradepulse/trade/TradePlanOpeningGuardApiTest.java` | 第 7 轮新增（830 行，12 个用例）；第 8–11 轮逐字节未改（评审者的并发脚本从它截取两段文本） | `b3e6eb2333a85b800b57a57f76f989927d5028864d1081ecd79a8a25af0c7b56` |
| `tradepulse-bootstrap/src/test/java/com/tradepulse/trade/TradeTaskOpeningInterleaveApiTest.java` | 第 8 轮新增（965 行，7 个交错场景）：真实 MockMvc 加 Testcontainers，两个线程各自一个事务；用「守卫后暂停」「守卫前暂停」两种探针覆盖执行对关闭、执行对冻结（手动与自动）、关闭与开启交错、执行对编辑；第 9–11 轮逐字节未改（评审者的冻结脚本把探针追加到它的副本末尾，并自己声明一个 `TradeTaskLock` 的 spy） | `7b8e3e8afe203ecdb6e38e8b99d8b4420d225c64ec48f538fbcf21545220d1c0` |
| `tradepulse-bootstrap/src/test/java/com/tradepulse/trade/TradeTaskFreezeMembershipInterleaveApiTest.java` | 第 9 轮新增（1041 行，7 个双线程场景 R9a–R9g）：真实 MockMvc 加 Testcontainers；覆盖开启先完成、冻结先完成、新建交易再开启、关闭先完成、冻结先完成对关闭、跨账户不受影响、并发重复冻结；第 10、11 轮逐字节未改（评审者的恢复脚本 `review-resume-membership.py` 把三个探针追加到它的副本末尾） | `8f7dc2082e830826b363a881b48c22a3617907a1906a48248d0b9a777b358b4b` |
| `tradepulse-bootstrap/src/test/java/com/tradepulse/trade/TradeTaskImportResumeRemovalInterleaveApiTest.java` | 第 10 轮新增（17 个用例 r10a–r10r）；第 11 轮只改 `r10c` 一处中间断言（7 增 1 删：冻结提交后交易表为空 → 恰 1 条 IMPORTED、开启、暂停原因 ACCOUNT_FROZEN、日志 IMPORTED、SUSPENDED），其余逐字节不变，前后摘要与差异见 `evidence/r11-1-protected-r10c-change.txt` | `154eb37bc30c6ad579e294841db714947ab7ab0ff2aec1ea6b9ca2ce084c2484` |
| `tradepulse-bootstrap/src/test/java/com/tradepulse/trade/TradeTaskFreezeLegacyImportCoverageApiTest.java` | 第 11 轮新增（1965 行，14 个用例 r11a–r11l）：真实 MockMvc 加 Testcontainers；覆盖不访问列表、解冻后才首次列表与重复查询、解冻先于导入取锁、显式恢复（`r11d`）与真实执行引擎成交（`r11d2`）、冻结期间列表、混合集合、跨账户与未冻结存量订阅、并发列表、旧入口冻结校验（422 与两个方向的串行）、冻结导入异常回滚与唯一键冲突 409 | `9e35e8e8820e2ff119a6a7af2fd6500c0d93c4470b886142a6498ff36e2a57a0` |
| `tradepulse-bootstrap/src/test/java/com/tradepulse/position/service/PositionPlanReconcilerTest.java` | 第 7 轮，13 个用例；第 8–11 轮未改 | `8057ad05ed13fd7589de81d70944efae1773cc3cc0889e0213e52b2dbce52fb7` |
| `tradepulse-bootstrap/src/test/java/com/tradepulse/position/service/PositionPlanServiceTest.java` | 第 7 轮，30 个用例；第 8–11 轮未改 | `2ef656c92f88806109ad70e75a939f07ae3950343486aea19170d432007175f0` |
| `tradepulse-bootstrap/src/test/java/com/tradepulse/trade/service/TradeTaskDiagnosisServiceTest.java` | 第 7 轮，7 个用例；第 8–11 轮未改 | `61f7cec2667de8b9755062ab5a0dfcf68208a2c9a08e8090d85f215086fe3320` |
| `apps/web/src/features/position/shadowLabels.ts` | 第 8 轮（38 增 2 删）：新增 `shadowHoldReason`（只对 `reason=MANUAL` 按原因明细里的「账户已冻结」「交易未开启或已暂停」判断，第 34–42 行）、`shadowReasonLabel`（第 45–53 行）和两组中英文短标签（第 20–27 行）；第 9–11 轮未改 | `f80ae89dfa07b644e1dc927d02f3aa53deb565f66bdeb88929df9b068cebe2bc` |
| `apps/web/src/features/trades/components/TradeDetail.tsx` | 第 8 轮（6 增 2 删）：「最近拦截」首行改用 `shadowReasonLabel(reason, reasonDetail, lang)`（第 578 行）；第 9–11 轮未改 | `7c3aaeacf2757983022c99449e8f097bccac54afcc5294d8cc9ea97ea5b931bc` |
| `apps/web/src/features/position/components/ShadowOrdersPanel.tsx` | 第 8 轮（2 增 2 删）：影子订单表的原因列改用同一个函数（第 129 行）；第 9–11 轮未改 | `6e08e1fec81c12b9537c3ad210d51415342dbf3d8b69076e98c42bc56ac0280c` |
| `apps/web/tests/shadowReasonLabel.test.ts` | 第 8 轮新增（68 行，6 个用例）：冻结、交易未开启或已暂停、真实人工等待、其他枚举原因不受关键词影响、未知原因回退、标签中英文非空；第 9–11 轮未改 | `68fa26781a2c81e42791a94ec17920eeaf04cac5e27056c342a0445c86a9f6df` |
| `docs/superpowers/specs/2026-11-29-strategy-alert-position-risk-design.md` | 第 7、8、9、10 轮；第 11 轮续改：§6.4 第 274 行新增「冻结时纳入存量订阅（第 11 轮）」一段，写明冻结事务内导入、操作记录口径、懒导入锁优先、旧入口冻结校验与 422、唯一键冲突 409 | `50c59fff9e3ceae5f2cda258acba52619b8605f7034f13e677e46a4d6849a9d8` |
| `docs/superpowers/api/2026-11-29-strategy-alert-position-risk-api.md` | 第 7、8、9、10 轮；第 11 轮续改：第 118–124 行新增「冻结时纳入存量订阅（第 11 轮）」，写明冻结审计措辞、列表展示（IMPORTED / PAUSED / `pauseReason=ACCOUNT_FROZEN`）、`PATCH` 与 `PUT execution` 的 422 响应体及仍允许的写入 | `d6e737fb87e84a4b7902e9781638b994b9c154cb02ea468f3df5f006fbcca7ef` |
| `tradepulse-bootstrap/src/main/java/com/tradepulse/position/service/SignalPlanPoller.java` | 第 2、3 轮；第 8–11 轮未改 | `c9e788ec147376a34e533fa9ea65be159042557de7b7dfb8db2f3821533dd0d6` |
| `tradepulse-bootstrap/src/main/java/com/tradepulse/trade/repo/TradeTaskLogRepository.java` | 第 2 轮；第 8–11 轮未改 | `c97689ace7885624a59c6061b16b0fd1d6022eb450aec2369492e803daa9fdf8` |
| `tradepulse-bootstrap/src/test/java/com/tradepulse/position/service/SignalPlanPollerTest.java` | 第 2、3 轮；第 8–11 轮未改 | `a9da26a1f03138a70a2193a4446288871c35a40313e5e5f4cddaa60c4c32b86e` |
| `tradepulse-bootstrap/src/test/java/com/tradepulse/position/service/SignalPlanPollerTradeBoundaryTest.java` | 第 2、3 轮，9 用例；第 8–11 轮未改 | `625f215a90bc058649d140841ed4f87c00f6059bd85242eb13f582556b399487` |
| `tradepulse-bootstrap/scripts/create_runtime_sandbox_role.sql` | 第 1、2 轮；第 8–11 轮未改 | `ac6c90f3a988c091b6fcb7b9cdf0cc27bd6086d4964e6f4cb86af74d166c0db8` |
| `tradepulse-bootstrap/src/main/resources/application.yml` | 第 2 轮注释；第 8–11 轮未改 | `614d2a5ba678f85063f26401f6eeb0cad8a196de4e3c4385252e56abe5feee0d` |
| `runtime/python/tradepulse_runtime/strategy_runner/app.py` | 第 2、4、5 轮；第 8–11 轮未改 | `269b691eae447e917e5bec8e9ccfceb00f976053f80a32903533496b7d029688` |
| `runtime/python/tradepulse_runtime/strategy_runner/engine.py` | 第 1–3 轮；第 8–11 轮未改 | `78e8373e3fba736037ce9585339bc80b21736a5de6581ef513e11fa83cf83acb` |
| `runtime/python/tradepulse_runtime/strategy_runner/executor.py` | 第 2、3 轮；第 8–11 轮未改 | `7ffc430abc2b0d5ae48e27b341b1529cd3008b8922b0b68b63bbad0eca494506` |
| `runtime/python/tradepulse_runtime/strategy_runner/db.py` | 第 1 轮；第 8–11 轮未改 | `8424e4654e012c20aab335295a863675eda552b9a37c6ab9188757766a37398a` |
| `runtime/python/tests/test_strategy_runner_indicator_ctx.py` | 第 1、2 轮；第 8–11 轮未改 | `37c3d482318d3e63e2ea55f95f158390680701e238aa25cd01ad79c5e78f3c2a` |
| `runtime/python/tests/test_strategy_runner_event_order.py` | 第 2、3 轮，15 用例；第 8–11 轮未改 | `b15c5c78c246f74814d986ba1187f83e01f622bb8c4e2d7fb3eb5f67af1589dc` |
| `runtime/python/tests/test_strategy_runner_role_sql.py` | 第 2 轮；第 8–11 轮未改 | `f5a86cf929725c18bf680613f9dd022d6eb04ceeaf91555ea55eddd9f5c8e2ff` |
| `runtime/python/tests/test_strategy_runner_sweep.py` | 第 4、5 轮，29 用例；第 8–11 轮未改 | `ddc7238f61e521f43ec618332a3afc18fcae92f670bdab3139e5462e73b25b56` |
| `scripts/e2e/paper_lifecycle_env.sh` | 第 2、3、4 轮；第 8–11 轮未改，仅作为隔离进程归属启停与状态查询的入口 | `e08122120e2726bb122d7e614cd72e490b1ba35a1d14569e2572a1fbad68780d` |
| `scripts/e2e/paper_lifecycle_check.py` | 第 2、3 轮；第 8–11 轮未改，仅作为 AC-1、AC-3 回归入口复跑 | `128ba15d9542f656335982277b6c2a3fe0cb53d54f19e4d6affebbc25202e0bc` |

上表 39 行的摘要由命令生成并原样粘贴，送审前再次生成比对。本轮改动的 7 个文件的范围以 git 为准：相对第 10 轮的构建副本，`src/main` 只有上表三个主代码文件不同（另有一份不属于本任务的迁移文件 V63），`src/test` 只多一个新测试类并改了 `r10c` 那一处。

本轮证据（`iterations/011/evidence/`，SHA-256 前 16 位）：

- 接手核验与修复前对照：`r11-0-conflict-protected-r10-attempt-1.txt` b0a8a0c8426016f1、`r11-0-conflict-protected-r10c-attempt-1.txt` c81f364057be2187、`r11-0-diagnosis.md` 0547b18522f1f4e4、`r11-0-main-takeover.txt` d14165c9f74153a7、`r11-0-observation-probe.txt` cc355c63a1b5473d、`r11-0-repro-before.txt` 941b70eccef1d5a3、`r11-0-subscription-writers.txt` 10461ef1238506a6
- 修复与 Java 测试（后端实施子智能体）：`r11-1-build-attempt-1.txt` 665f1d6640402699、`r11-1-build-attempt-2.txt` aefef01a52dc540e、`r11-1-build.txt` a003cd5af7d39c5c、`r11-1-diffstat-attempt-1.txt` f04ccf5f65701beb、`r11-1-diffstat.txt` 516f849f5e7eb859、`r11-1-java-affected-attempt-1.txt` 2bf490aac257242b、`r11-1-java-affected.sh` 357e96e7c25878ba、`r11-1-java-affected.txt` e848664943b6a1fc、`r11-1-java-focused-attempt-1.txt` e0f564075e22978e、`r11-1-java-focused.sh` 758ce39ebea73b65、`r11-1-java-focused.txt` d950a2600919795c、`r11-1-protected-digests-attempt-1.txt` 572e4979bf2a7db5、`r11-1-protected-digests.txt` d7b63b3e78d46dcb、`r11-1-protected-r10c-change.txt` 1297be5c7afba29e、`r11-1-review-late-import-after-attempt-1.txt` 0c67e32dc878d6a0、`r11-1-review-late-import-after.txt` 3f169c95bebd6c51、`r11-1-review-r7-flow-attempt-1.txt` ba3a5c509337afad、`r11-1-review-r7-flow.txt` 9c930945bb7e387a、`r11-1-review-r7-interleave-attempt-1.txt` 9d13fa77fa28630f、`r11-1-review-r7-interleave.txt` a3a04b7cbf494aa2、`r11-1-review-r8-freeze-membership-attempt-1.txt` a924b31f76ad9aeb、`r11-1-review-r8-freeze-membership.txt` b0ee68a37324a160、`r11-1-review-r9-resume-membership-attempt-1.txt` 488e2ef13ab01c12、`r11-1-review-r9-resume-membership.txt` 488e2ef13ab01c12、`r11-1-self-mutation-attempt-1.txt` 2006f8205c9be8e2、`r11-1-self-mutation-attempt-2.txt` 9138798f56f6bba4、`r11-1-self-mutation-prev.sh` 2c043eb679e823e4、`r11-1-self-mutation.sh` 3d3b4ac97633a179、`r11-1-self-mutation.txt` dd3bb09999cbe55a
- 主会话 Java 验收：`r11-1-main-java-focused.txt` 115daa38f38a11ed、`r11-1-main-mutation-check-attempt-1.txt` 65e2504d2613133c、`r11-1-main-mutation-check.txt` 26398da52f9278cb、`r11-1-main-review-control-rerun.txt` 6794059e0191c7db、`r11-1-main-review-flow-rerun.txt` faf7c3718d07a695、`r11-1-main-review-freeze-membership-rerun-attempt-1.txt` c075a3acf85d38bd、`r11-1-main-review-freeze-membership-rerun.txt` 9e23aaa4beea45fb、`r11-1-main-review-interleave-rerun-attempt-1.txt` 740b990438f10619、`r11-1-main-review-interleave-rerun.txt` 984b169507d1dedd、`r11-1-main-review-late-import-rerun-attempt-1.txt` 353ff3a806833405、`r11-1-main-review-late-import-rerun.txt` 594eb242f42b6406、`r11-1-main-review-resume-membership-rerun-attempt-1.txt` 225560fdad38337c、`r11-1-main-review-resume-membership-rerun.txt` c95d11389b7e7385、`r11-1-main-review-ui-rerun.txt` 5fc08b243602f609
- 隔离环境部署：`r11-1-java-log-before-restart.txt` e126c30966071dc3、`r11-1-preflight-after-deploy.txt` f4362ffdb1792316、`r11-1-preflight-before-deploy.txt` ac01fb3e7f7b1820、`r11-1-preflight.txt` 5ffa9426334ebf43、`r11-1-restart-java.sh` b40f2892a15af5f8、`r11-1-restart-java.txt` bc9510d89d5454cd、`r11-1-stack-status-after.txt` 9b2fd057c09e850b、`r11-1-stack-status-before.txt` 408c34479ceda26e
- 时间线：`r11-1-execution-log-before-stop.txt` c77aca3ec079d5df、`r11-1-smoke-console.txt` 86f86cdb09fbe991、`r11-1-smoke.txt` e2add9e4759deba1、`r11-1-trade-control-20261216T231825Z.json` 8955be75ba7448a0、`r11-1-trade-control-console.txt` 7e8675ea57e65aac、`r11-1-trade-control.py` 883e9f62894b8d3e、`r11-1-trade-control.sh` 48c4a270ab1b3e14、`r11-1-trade-control.txt` 88a3b947a2006088
- 页面回放：`r11-1-review-ui-after.py` 615a050ec3918a61、`r11-1-review-ui-after.txt` 34260605744148df
- 真实链路探测（三场景、恢复、兼容、旧入口）：`r11-1-legacy-freeze-chain-20261217T001024Z.json` 1dbcba07161d5189、`r11-1-legacy-freeze-chain-attempt-1.txt` 2dedd7a61ca39849、`r11-1-legacy-freeze-chain-console-attempt-1.txt` bf9ffecaaed8ac1d、`r11-1-legacy-freeze-chain-console.txt` ef7d91a1225d5d98、`r11-1-legacy-freeze-chain-execution-log-before-run.txt` c9cfbfec138b65c5、`r11-1-legacy-freeze-chain.py` 63c387a7d10aed37、`r11-1-legacy-freeze-chain.sh` 7b9c3a9d9ae59859、`r11-1-legacy-freeze-chain.txt` 1f8e4676da4f0db4
- 真实链路入口探测（第 10 轮脚本复跑）：`r11-1-entry-probe-console.txt` 9b7bc8279b6eb8f7、`r11-1-entry-probe-execution-log-before-stop.txt` 34f930b2aeba80ce、`r11-1-entry-probe-notes.md` 46d4adc909978f07、`r11-1-entry-probe.py` 04f6941726f4d9d5、`r11-1-entry-probe.sh` 5a77254675af147f、`r11-1-entry-probe.txt` 93b7bff93ba57bb7
- 回归：`r11-1-db-after-regress.txt` feb747a1d7dd8a69、`r11-1-python-full.txt` 998e913b41776b45、`r11-1-real-chain/paper_lifecycle_20261217T003502Z.json` 8a6c130d2f8a1607、`r11-1-real-chain-console.txt` 4aef65a8550cfd95、`r11-1-regress-console.txt` e3b0c44298fc1c14、`r11-1-regress.sh` 55a7ff0a557c7e2d、`r11-1-regress.txt` 2d01deb0f4850a61
- 主会话终态验收：`r11-1-db-final-state-attempt-1.txt` 5fa866db73f45b86、`r11-1-db-final-state-attempt-2.txt` 1c15fda746fab195、`r11-1-db-final-state.txt` d99c7a05a1ffd5b0、`r11-1-main-java-margin-contract.txt` f1de89addf48a150、`r11-1-main-java-supplementary.txt` 38a344a9f10b5106、`r11-1-main-rerun.txt` 6b0faf364dac3f54、`r11-1-pir-check.txt` d5ec1e9f9a8ab9c6、`r11-1-process-check.txt` 10917ca4bd839d5e
- 凭据扫描：`r11-1-secret-scan.txt`。本报告和 `state.yaml` 写完后扫描会再跑一次以覆盖它们，所以这里不列它的摘要。

## 关键决策

- **先对照「冻结提交时的 ACTIVE 订阅、对应交易、实际暂停对象」，再定修法。** 修复前的观察探针（`evidence/r11-0-observation-probe.txt`）在三个场景里都看到：冻结提交后账户是 `FROZEN`，审计写「撤销模拟挂单 0 笔」而没有暂停交易，该账户的交易表为空；解冻并送信号后出现 NEW 单（不访问列表时 `trade_task_id=null`，解冻后才列表时先导入成 RUNNING 再出单）。根因是三个入口没有共同保留「这笔订阅受冻结约束」的事实：冻结只遍历已存在的开启交易，懒导入按取锁当时的账户状态决定是否暂停，解冻会清掉冻结状态。能写出「ACTIVE + PAPER/LIVE + 绑定账户」的入口只有旧订阅接口的两处写入和交易开启（已在锁内校验冻结），清单在 `evidence/r11-0-subscription-writers.txt`。
- **冻结时导入成暂停交易，不另建暂停标记。** 评审者给的两个方向里，「冻结时纳入暂停集合」正好落在现有的状态模型上：这些订阅本来就绑着账户和资金桶在运行，建成的 `IMPORTED` 交易与第 10 轮「冻结期间首次导入为暂停」的交易终态完全一样，恢复入口、列表展示、诊断和日志都不需要新逻辑；另建持久标记要加迁移并改轮询器，范围大得多。导入放在锁完既有交易行之后、撤单循环之前：此时冻结事务只做过只读查询和行锁，导入触发的刷新只含新插入的行，挂单与账户「先 orders 后 accounts」的写入顺序与第 9、10 轮一致。冻结时导入不再取锁、不刷新账户（刷新会覆盖尚未写入的冻结状态）、不建资金桶，直接按冻结写入。
- **导入与冻结同事务，全有或全无。** 列表的懒导入是逐条独立事务、失败只记日志；冻结不能这样：漏掉一条就会留下解冻后自动开仓的口子。所以任一订阅导入失败都让冻结整体回滚，账户保持未冻结、不留交易、日志和冻结审计（`r11k`）。并发为同一订阅手工建交易时导入会撞唯一键，这种情况映射成 409「交易正在被并发创建，请刷新后重试冻结」，与 `create` 的处理一致（`r11l`）。
- **操作记录的暂停数包含导入的交易。** 审计写「暂停交易 N 个（解冻后不自动恢复）」，N 是冻结前已有的开启交易与冻结时导入的交易之和；有导入时追加「其中冻结时导入存量订阅 M 个」。没有导入时文案与第 10 轮逐字一致。实施子智能体第一版在只有存量订阅的账户上输出「暂停交易 0 个……导入存量订阅 1 个」，主会话验收时要求改掉。
- **去掉懒导入取锁前的存在性快路径。** 修复后订阅在冻结提交时就已经有交易，如果列表导入仍在取锁前返回，评审者 `reviewUnfreezeDuringImport` 的探针不会触发，那条时序就没有证据了。改为只读解析 → 取账户咨询锁 → 刷新账户 → 锁内判是否已导入 → 按当时的账户状态建单。代价是已导入订阅的每次列表请求都会取一次该账户的咨询锁，通常只等几十毫秒；并发用例里没有出现死锁或锁超时。
- **旧订阅入口按「写入后的状态」判断，不改公共错误码。** 判断用的是写入后的 status 与执行配置，所以 `mode=OFF`、`status=PAUSED` 这类不产生运行态的请求在冻结期间照旧允许，绑定到别的未冻结账户也允许。取锁使旧入口写入与冻结按账户串行：旧写先提交则冻结随后把它导入为暂停，冻结先提交则等待中的旧写刷新后得到 422（`r11j` 两个方向）。响应沿用仓库里领域错误码的既有写法（与账户解冻的 `AUTH_NOT_ACTIVE` 相同）：HTTP 422，`code=VALIDATION_ERROR`，`message=ACCOUNT_FROZEN`，中文提示在 `messageZh`。`ErrorCode` 枚举、`ApiException`、`GlobalExceptionHandler`、`ExecutionConfigFactory` 都没有改。
- **改了受保护测试 `r10c` 的一处中间断言。** 它在冻结提交后断言「该用户的交易表为空」，这正是本轮要修的行为（冻结时没有落下暂停对象）。按派工「冻结时纳入暂停集合」修复后这行必然失败，与「受保护类逐字节不变」无法同时满足。只把这一行换成「恰 1 条 `IMPORTED` 交易、开启、暂停原因 `ACCOUNT_FROZEN`、日志 `IMPORTED`、`SUSPENDED`」；该用例后续的终态断言（放行列表线程后仍是同一条暂停交易）一字未改。前后摘要与差异见 `evidence/r11-1-protected-r10c-change.txt`。评审者的脚本和其余三个受保护类没有动。
- **新用例放在新的测试类里，成交只认真实执行引擎。** `TradeTaskFreezeLegacyImportCoverageApiTest` 复制所需夹具，用 `AccountMembershipLock` 的 spy 配合线程身份探针控制时序。成交用例 `r11d2` 调用仓库里的 Python 执行引擎落库后核对现金、持仓、资金桶和成交；找不到解释器时用 JUnit 的假设跳过并显示为 SKIPPED。实施子智能体第一版在找不到解释器时由测试自己写订单、成交、持仓和现金，评审者的临时副本正是这种环境，主会话验收时要求删除；不需要成交的断言拆到了 `r11d`，任何环境都运行。
- **部署 jar 不含外部迁移 V63。** 打包副本复制后删掉这份不属于本任务的迁移文件再打包，jar 内没有它的条目；测试用的副本和主会话的验收副本照常带着它（评审者的 Maven 脚本会拷到）。

## 本轮必达结果自验

修复前对照：改任何源码之前在仓库根运行评审者脚本 `review-late-import.py`，`Tests run: 21, Failures: 3, Errors: 0`，三个失败分别是 `reviewNoListAtAll`、`reviewListOnlyAfterUnfreeze`、`reviewUnfreezeDuringImport`，与第 10 轮评审输出一致（`evidence/r11-0-repro-before.txt`）。冻结提交时该账户下的 ACTIVE 订阅、交易与实际暂停对象对照表、主代码里写订阅状态的入口清单记在 `evidence/r11-0-diagnosis.md` 与 `evidence/r11-0-subscription-writers.txt`。

隔离环境部署：`evidence/r11-1-restart-java.txt`：经 `paper_lifecycle_env.sh` 的 `stop_pid`、`start_java` 把隔离 Java 从第 10 轮的 jar（pid 3279248）换成 `/tmp/pir-r11-build/…jar`（SHA-256 `b5940256…`，新 pid 3834876），`/actuator/health` 200、`check_workers` 通过；部署后预检 13 项通过（`evidence/r11-1-preflight-after-deploy.txt`）。runner、runtime 没有重启；execution engine 由时间线脚本按归属核对后停启一次（新 pid 3850600）。

| 本轮必达项 / 批次 AC | 验证入口、输入与命令 | 预期与实测结果 | 判定 | 证据位置 |
|---|---|---|---|---|
| R11-1 / F-10 / AC-4 冻结 → 解冻 → 信号，全程不访问列表 | 评审者脚本 `review-late-import.py` 修复前后各一次（原样不改）；新测试类 `r11a`；反向检查 A、D；真实链路探测 S1 | 评审者脚本输出 `REVIEW noList orders=[]`。`r11a`：冻结提交后即有 1 条 IMPORTED 交易（开启、暂停原因 ACCOUNT_FROZEN，日志 IMPORTED、SUSPENDED，操作记录「暂停交易 1 个（解冻后不自动恢复）；其中冻结时导入存量订阅 1 个」）；解冻后送信号，按账户查订单、成交、持仓都是 0，现金 10000，计划 DRAFT 带「交易未开启或已暂停，未自动执行」。反向检查 A、D 下 `r11a` 失败。真实链路 S1：冻结提交后（未调用列表）只读 SQL 恰 1 条 IMPORTED 暂停交易；解冻后送新鲜 BUY（收盘 100、止损 93、目标 121），计划 DRAFT 并留 MANUAL 影子单，按账户的订单与成交（含 `trade_task_id` 为空的）都是 0，现金 10000 | PASS | `evidence/r11-0-repro-before.txt`；`evidence/r11-1-main-review-late-import-rerun.txt`；`evidence/r11-1-main-java-focused.txt`；`evidence/r11-1-main-mutation-check.txt`；`evidence/r11-1-legacy-freeze-chain.txt` |
| R11-1 解冻后才首次列表，重复查询幂等 | 同一评审者脚本；`r11b`、`r11e`、`r11h`；反向检查 B；真实链路探测 S2 | 评审者脚本输出 `REVIEW overlap=false status=PAUSED pause=ACCOUNT_FROZEN events=[IMPORTED, SUSPENDED] mode=AUTO orders=[]`。`r11b`、`r11e`、`r11h`：首次列表 1 项 PAUSED、`pauseReason=ACCOUNT_FROZEN`，再查 3 次与 4 个并发请求都幂等（仍 1 条交易、日志 2 条），每次列表请求都取该账户的咨询锁；信号零单。真实链路 S2：解冻后首次列表恰 1 项 IMPORTED / PAUSED / ACCOUNT_FROZEN，重复 3 次仍 1 项且就是冻结提交时那条交易，信号后按账户订单与成交都是 0 | PASS | `evidence/r11-1-main-review-late-import-rerun.txt`；`evidence/r11-1-main-java-focused.txt`；`evidence/r11-1-main-mutation-check.txt`；`evidence/r11-1-legacy-freeze-chain.txt` |
| R11-1 冻结期间请求列表，导入取锁前先完成解冻 | 同一评审者脚本；`r11c`；反向检查 B；真实链路探测 S3（只读事务持有账户咨询锁） | 评审者脚本输出 `REVIEW overlap=true status=PAUSED pause=ACCOUNT_FROZEN events=[IMPORTED, SUSPENDED] mode=AUTO orders=[]`。`r11c`：列表线程停在 `accountMembershipLock.lock` 之前，期间解冻成功，放行后列表仍是同一条暂停交易，日志 IMPORTED、SUSPENDED，信号零单。反向检查 B（恢复取锁前快路径）下恰好 `r11b`、`r11c`、`r11h` 失败，`r11c` 的锁前探针不再触发。真实链路 S3：用只读事务持有该账户的咨询锁，冻结期间的列表请求 3.5 秒未返回，持锁期间解冻 200，`ROLLBACK` 放行后 0.011 秒返回 200、恰 1 项 PAUSED / ACCOUNT_FROZEN，日志 IMPORTED、SUSPENDED，按账户订单与成交都是 0；持锁会话已回滚并退出，`pg_locks` 里没有遗留的咨询锁 | PASS | `evidence/r11-1-main-review-late-import-rerun.txt`；`evidence/r11-1-main-java-focused.txt`；`evidence/r11-1-main-mutation-check.txt`；`evidence/r11-1-legacy-freeze-chain.txt` |
| R11-1 显式恢复：恢复前新鲜信号零开仓，恢复后旧信号不补单、新鲜合法信号成交、复投不重复 | `r11d`（任何环境）、`r11d2`（真实 Python 执行引擎）；真实链路探测 S4 | `r11d`：恢复前旧信号的计划是 DRAFT 并写明未自动执行；`resume-by-reason` 返回 `resumed=1`，日志 IMPORTED、SUSPENDED、RESUMED，视图 RUNNING；回拨游标重放旧信号不补单；新鲜信号生成恰 1 张 NEW 自动单（`tradeTaskId` 是这笔交易、挂原资金桶）和 EXECUTED 计划，此时复投不新增。`r11d2`（真实 Python 执行引擎，`fillEngine=python`）：订单 FILLED，数量 1.42857142、价格 100、2 倍杠杆、保证金 71.428571，成交 1 笔、手续费 0，持仓同桶同量，现金 9928.571429，桶 `usedAmount=142.857142`，成交后复投全部不变。真实链路 S4：恢复后两个轮询周期内旧信号不补单；新鲜信号的计划 EXECUTED、唯一订单 FILLED、1 笔成交与 1 条持仓（entry=100、stop=93、target=121），复投不变 | PASS | `evidence/r11-1-main-java-focused.txt`；`evidence/r11-1-legacy-freeze-chain.txt` |
| R11-1 保留从未冻结的存量订阅、原配置与资金桶归属，不影响其他账户 | `r11f`（混合集合）、`r11g`（跨账户与未冻结存量订阅）；真实链路探测 S5 | `r11f`：同一账户的「既有开启交易、已关闭交易的存量订阅、无交易的存量订阅」冻结后分别是暂停、保持关闭（无暂停原因，日志只有 IMPORTED、DISABLED）、导入为暂停，操作记录「暂停交易 2 个（解冻后不自动恢复）；其中冻结时导入存量订阅 1 个」，解冻后三笔信号都零单。`r11g`：另一账户保持 ACTIVE，其存量订阅的执行配置逐键不变、没有被导入，已开启交易仍 RUNNING、日志不变，资金桶归属不变。真实链路 S5：从未冻结账户的存量订阅首次列表为 IMPORTED / RUNNING、日志只有 IMPORTED；对照账户的开启交易在 S1–S4 冻结前后快照相同 | PASS | `evidence/r11-1-main-java-focused.txt`；`evidence/r11-1-legacy-freeze-chain.txt` |
| R11-1 旧订阅入口冻结期间不得把订阅置为运行；恢复动作可用、原因可见 | `r11i`、`r11j` 两个方向、`r11k`、`r11l`；反向检查 C、E；真实链路探测 S6；页面回放 | `r11i`：冻结期间 `PATCH` 绑定、`PUT execution`、`PATCH status=ACTIVE`（已绑定冻结账户的暂停订阅）都是 422，响应体 `code=VALIDATION_ERROR`、`message=ACCOUNT_FROZEN`、`messageZh=账户已冻结，暂不能开启自动交易，请先解冻账户`，订阅没有被改写；`status=PAUSED`、`mode=OFF`、绑定未冻结账户都是 200；解冻后原请求 200。`r11j` 两个方向：旧写持锁时冻结进入锁调用并至少 1 秒未返回，旧写提交后冻结 200 并把该订阅导入为暂停；冻结持锁时旧写等待，冻结提交后旧写得到 422。`r11k`、`r11l`：导入抛异常或撞唯一键时冻结请求失败（后者是 409「交易正在被并发创建，请刷新后重试冻结」），账户仍 ACTIVE，没有交易、日志和冻结审计，移除故障后重试成功。真实链路 S6 各分支逐项通过（含「写入后 ACTIVE + OFF 仍 200」「解冻后原请求 200」）。页面回放 34 项：列表与详情显示「已暂停」和「暂停原因 账户冻结」，切换按钮是「恢复」，批量恢复弹窗提交 `{accountPublicId, reason:"ACCOUNT_FROZEN"}` 并显示「恢复 1 个，失败 0 个」，恢复后列表与详情变为「运行中」，日志、计划、订单随之更新 | PASS | `evidence/r11-1-main-java-focused.txt`；`evidence/r11-1-main-mutation-check.txt`；`evidence/r11-1-legacy-freeze-chain.txt`；`evidence/r11-1-review-ui-after.txt` |
| 复跑第 9 轮 `review-resume-membership.py` | 原样不改，仓库根执行 | 10 项全过、退出码 0（`REVIEW freeze=200 account=FROZEN exception=null`、`REVIEW imported without resume status=PAUSED … orders=[]`、`REVIEW batch=200 resumed=0 …`、`REVIEW after disable and pending batch resume orders=[]`） | PASS | `evidence/r11-1-main-review-resume-membership-rerun.txt` |
| 复跑第 8 轮 `review-freeze-membership.py` | 原样不改，仓库根执行 | 退出码 1：只有首例 `reviewFreezeAndEnable` 因开启等待冻结后得到 422（`Status expected:<200> but was:<422>`），`Tests run: 9, Failures: 0, Errors: 1`，其余 8 项通过，与第 9、10 轮结论一致；冻结先行时开启得到 422 的原因由第 9 轮测试类的 `R9a`、`R9b` 用例确认是 ACCOUNT_FROZEN，本次在 30 个类里一起复跑通过 | 与第 10 轮结论一致 | `evidence/r11-1-main-review-freeze-membership-rerun.txt`；`evidence/r11-1-main-java-focused.txt` |
| 复跑第 7 轮 `review-interleave.py`（F-07）与 `review-flow.py`（F-09） | 原样不改，仓库根执行 | `review-interleave.py` 34 项（13+14+7）0 失败、退出码 0；`review-flow.py` 退出码 0 | PASS | `evidence/r11-1-main-review-interleave-rerun.txt`；`evidence/r11-1-main-review-flow-rerun.txt` |
| 复跑第 10 轮 17 个测试与「冻结先锁行后删除等待返回 409」的独立检查 | `TradeTaskImportResumeRemovalInterleaveApiTest` 17 个用例；评审者脚本里的 `reviewFreezeLocksBeforeDelete` | 17 个用例全部通过；`reviewFreezeLocksBeforeDelete` 输出 `REVIEW freeze=200 delete=409 account=FROZEN pause=ACCOUNT_FROZEN` | PASS | `evidence/r11-1-main-java-focused.txt`；`evidence/r11-1-main-review-late-import-rerun.txt` |
| 复验 F-07 至 F-12（关闭撤单、终态幂等、诊断、开启与冻结交错、提前导入与冻结中导入、失效批量候选、并发删除不回滚冻结） | 第 7 轮交错脚本；第 8、9 轮脚本；第 10 轮 17 个用例；真实链路入口探测 L1–L4、R1–R4、D1–D4 | 第 10 轮入口探测复制为本轮脚本（只按新行为调整 L1 并新增只读 SQL 读取，其余断言未动，逐处对照见 `evidence/r11-1-entry-probe-notes.md`）：266 项全过。L1 冻结前该账户 0 条交易，冻结提交后、未调用列表时已有 1 条 IMPORTED 暂停交易、日志 IMPORTED、SUSPENDED、操作记录含导入数；L2–L4、R1–R4、D1–D4 的不变量都成立；探测时间窗内 `java.log`、`execution.log` 没有 5xx、死锁、锁超时、`UnexpectedRollbackException`。主会话把本轮脚本与第 10 轮脚本归一化比对：时间线 `.py`、`.sh` 差异 0 行；入口探测只多了 L1 段与只读 SQL 辅助函数，第 10 轮的断言行一行未少 | PASS | `evidence/r11-1-main-review-interleave-rerun.txt`；`evidence/r11-1-main-review-resume-membership-rerun.txt`；`evidence/r11-1-main-review-freeze-membership-rerun.txt`；`evidence/r11-1-main-java-focused.txt`；`evidence/r11-1-entry-probe.txt` |
| 回归 R6-1 至 R6-3（人工确认、冻结与显式恢复、关闭再开启） | 第 10 轮时间线复制为本轮脚本，断言不变。主会话把本轮脚本与第 10 轮脚本做归一化比对（去掉轮次与前缀差异），`.py` 与 `.sh` 的差异都是 0 行。 | 267 项全过（`checksSummary total=267 pass=267 fail=0`，主会话独立解析结果 JSON 一致） | PASS | `evidence/r11-1-trade-control.txt`、`evidence/r11-1-trade-control-20261216T231825Z.json` |
| 回归 AC-1、AC-3（创建与开启、单笔上穿与复投幂等） | 端到端链路检查在新 jar 上重跑；时间线 | 在新 jar 上重跑，结果 JSON 的 144 项检查全部通过、`ok=true`（2026-12-17T00:35:02Z–00:55:37Z）：复位后首次有效上穿唯一成交、复投仍一单；新建交易 219 只有 1 笔订单 | PASS | `evidence/r11-1-regress.txt`、`evidence/r11-1-real-chain/paper_lifecycle_20261217T003502Z.json`；时间线输出 |
| 回归 AC-2（无前视与写失败重试） | 5 个前轮评审复现脚本；Python 全量套件；主会话复跑 | 5 个前轮评审复现脚本由主会话亲自复跑，退出码都是 0（`RESULT: PASS all 6 cases`）；Python 全量 804 passed、20 skipped（`evidence/r11-1-regress.txt`），运行器四个测试文件 57 passed（主会话）；本轮没有改运行器与执行引擎的任何文件 | PASS | `evidence/r11-1-regress.txt`、`evidence/r11-1-main-rerun.txt` |
| 回归：账户、订阅、交易、计划、撮合与界面 | Java 30 个类；Web 7 个测试文件与类型检查 | 296 项 0 失败 0 错误 0 跳过；补充 15 个类 127 项里有 1 项报错，是 `PaperMarginEngineContractTest` 在不含 `runtime/python` 的副本里找不到仓库根目录（环境限制，与第 10 轮相同），把 `runtime/python` 一起复制后单独重跑通过（1 项，Python 侧 15 passed）；Web 七个测试文件 128 项 0 失败、`tsc -b` 退出码 0 | PASS | `evidence/r11-1-main-java-focused.txt`、`evidence/r11-1-main-rerun.txt` |
| 回归 F-06（清理负例，仅替身） | `r4-2-stub-test.sh`、`review-container.sh` | `r4-2-stub-test.sh` 107 项 0 失败；`review-container.sh` 退出码 0（不按名称删除归属不明的容器） | PASS | `evidence/r11-1-main-rerun.txt`、`evidence/r11-1-regress.txt` |

主会话验收：改动范围以 git 为准（接手时 45 条未提交项，送审时 47 条，多出的是本轮新增的测试类和首次纳入的 `StrategySubscriptionService.java`；暂存区为空，39 份归属文件的摘要见上表）；主代码、测试与文档的差异由主会话逐段读过（相对第 10 轮构建副本，主代码 3 个文件、测试 2 个文件），新测试类读了 `r11a`–`r11d2`、`r11l` 的全文并核对其余用例的探针位置与等待断言；Java 30 个类、五次反向检查和评审者的四个 Maven 脚本由主会话在一次性副本亲自执行（`evidence/r11-1-main-java-focused.txt`、`r11-1-main-mutation-check.txt` 及四份 `*-rerun.txt`），此后归属文件没有再改动（送审前摘要比对一致）；补充 15 个 Java 类、保证金引擎契约、Web 测试、类型检查、Python 运行器测试、前轮评审脚本、替身清理、第 6 轮控制工具和两套页面回放由主会话亲自复跑（`evidence/r11-1-main-java-supplementary.txt`、`r11-1-main-java-margin-contract.txt`、`r11-1-main-rerun.txt`，13 步全部退出码 0）；隔离库终态（`evidence/r11-1-db-final-state.txt`）与进程、容器现状（`evidence/r11-1-process-check.txt`）由主会话独立查询。隔离链路的时间线、三场景真实链路探测、入口探测和端到端链路检查没有由主会话重跑，由主会话读原始输出核对汇总行、独立解析三份结果 JSON（267、183、144 项全过），并用隔离库终态交叉验证。主会话验收的第一次运行无效并已重跑，经过见「相对于提示词的偏离」

补充说明：

- 可选检查（不在本轮验收标准内）：`r11k`（冻结时导入抛异常 → 整笔回滚）与 `r11l`（唯一键冲突 → 409）；实施子智能体的自变异记录 `evidence/r11-1-self-mutation.txt`。
- 未运行：Java 全量测试套件（只跑了受影响的 30 个类，沿用此前各轮做法）；shellcheck（环境未安装）；Python lint（仓库无配置）；PIR 校验器对本批次不适用（2.3.0 旧协议，`pir_check.py check` 返回 `legacy batch: use original manual checks`、退出码 1，`evidence/r11-1-pir-check.txt`），沿用人工核对。
- 凭据扫描：`evidence/r11-1-secret-scan.txt`，扫描 `iterations/011` 全部文件与 `state.yaml`。原始命中 7 处，都是取证脚本源代码里运行时生成随机测试口令的赋值语句、扫描用的正则模式和从连接串取值的字典读取，主会话逐条看过；未解释命中 0，没有未脱敏的邮箱。

## 阶段进度

- 交付优先 P0，步骤 4 修复 1 项（R11-1），计划内新交付 0 项。
- 首次实测通过：修复后评审者脚本一次通过（21 项全过）；新测试类第一次完整运行 12 项全部通过，按主会话验收意见拆分 `r11d`、新增 `r11l` 后第一次运行 14 项全部通过；五次反向检查在重跑里一次命中。隔离链路：冒烟、时间线、页面回放、入口探测、端到端链路检查一次通过；新探测第一次运行因脚本缺陷失败，修正后第二次通过。。
- 同级待办与恢复条件：AC-4 余下条件（行情停更、指标失效、通知中断与重启、异常诊断、多桶反向隔离）待 A 派工；D3 授权范围待对齐。AC-5 至 AC-7 待全部 P0 通过后另派。
- 耗时与依据（北京时间）：本轮 12 月 16 日 23:10 接手，12 月 17 日 09:24 送审，约 10 小时 14 分。接手核验、方案与派工约 15 分钟（23:10–23:25，以第一个复现证据的时间戳为界）；后端实施约 7 小时 30 分（12 月 16 日 23:25–17 日 06:57；其中约 15 分钟在等主会话对两处冲突做决定）；主会话验收后端约 55 分钟（06:22–07:17，含读差异、发回修复、亲自复跑，以及第一次验收运行无效后的恢复与重跑）；隔离环境部署与回归约 1 小时 41 分钟（07:16–08:57）；主会话终态验收与写报告约 27 分钟（08:57–09:24，含补充 Java 测试、13 步复跑、隔离库终态与进程核对、凭据扫描和写报告）。依据是各证据文件的时间戳和子智能体的起止时间。

## 相对于提示词的偏离

- 范围与关闭条件没有偏离。以下几项是需要说明的处理方式：
- **改了受保护测试 `r10c` 的一处中间断言。** 见「关键决策」第 6 条；只限这一处，前后摘要与差异在 `evidence/r11-1-protected-r10c-change.txt`。
- **旧入口 422 的响应沿用 `VALIDATION_ERROR` 加 `message=ACCOUNT_FROZEN`。** 派工与首版说明写的是「错误码 ACCOUNT_FROZEN」；仓库的 `ApiException` 只接受公共枚举 `ErrorCode`，新增枚举要改公共文件。按仓库里领域错误码的既有写法处理，文档按实际契约写。
- **主会话验收的第一次运行无效。** 反向检查脚本把变异 A、C 误写进了工作区的两个源文件（而不是一次性副本），评审脚本循环里的路径又少了 `iterations/`，四个脚本没有运行。主会话从构建副本恢复了两个文件并核对三份主代码的摘要，修正脚本后重跑（`evidence/r11-1-main-mutation-check-attempt-1.txt` 与四份 `*-rerun-attempt-1.txt` 是那次无效输出，`r11-1-main-mutation-check.txt` 与四份 `*-rerun.txt` 是重跑结果）。工作区被改动的时间约 07:03–07:10，期间隔离栈运行的是旧 jar，取证子智能体只做了只读预检。
- **实施子智能体第一次返回时越权写了实施报告并把 `state.yaml` 切到了 `READY_FOR_REVIEW`。** 主会话立即改回 `IMPLEMENTING / IMPLEMENTING`、报告指针置空，并要求它不再写这两个文件；本报告由主会话重写。
- **两处实现按验收意见改过。** 操作记录的暂停数首版在只有存量订阅时输出「暂停交易 0 个」，已改为包含导入的交易；`r11d` 首版在找不到解释器时由测试自己写成交、持仓和现金，已删除并拆成 `r11d`、`r11d2`。另按验收意见补了唯一键冲突 409（`r11l`）。新测试类因此是 14 个用例。
- **新探测第一次运行失败。** 6 个 FAIL 全是脚本把 SQL 布尔文本 `t` 与 `true` 直接比较的写法错误，S3 还有一处把两个时钟相减、把负数误判成 PASS 的计时缺陷；两处都修正后第二次运行 183 项全过（`evidence/r11-1-legacy-freeze-chain-attempt-1.txt` 保留）。入口探测脚本在运行前也改了同样的布尔比较一处；页面回放脚本的结果文本读取在用合成数据自检时修正过。
- **部署 jar 不含外部迁移 V63**（打包副本里删掉后再打包）；测试副本与主会话的验收副本带着它。
- **可选检查**：`r11k`、`r11l` 与实施子智能体的自变异记录。

## 未解决问题与风险

- **冻结会多遍历该用户的订阅。** 冻结事务内按用户取出全部订阅逐个做只读过滤，与列表懒导入同一个查询；用户订阅很多时冻结耗时线性增长。本轮没有新增按账户查询的仓储方法。
- **已导入订阅的每次列表请求都会取该账户的咨询锁。** 去掉取锁前快路径换来评审者探针继续有效。同账户的冻结、开启、恢复、旧入口写入互相等待，没有锁等待超时，靠数据库默认行为；交错用例与真实链路探测里没有出现死锁或锁超时。
- **冻结时导入遇到唯一键冲突以外的异常仍是对外 500。** 事务整体回滚、不留下任何状态，用户重试即可；`r11k` 证明了回滚。
- **为尚无交易的运行中存量订阅手工新建一笔关闭状态的交易后，轮询器会因这笔关闭的交易拦截自动执行。** 这是既有行为，不涉及冻结（`r11f` 里「已关闭交易的存量订阅」保持关闭、信号不出单），本轮只确认它不会被冻结改动，没有调整；是否应在新建时提示用户，待产品确认。
- **旧订阅入口在冻结期间的非运行态写入不取账户锁。** 这些写入不会把订阅置为运行，与冻结没有需要串行的冲突。
- **真实链路探测只覆盖它实际出现的时序。** 入口探测的 L3、L4（首次列表与冻结并发）这次两轮都是「列表导入先提交、冻结随后暂停」，冻结先提交的并发先后这次没有出现，只能由串行的 L1 与 `r10c` 等并发用例覆盖；先后只能从响应耗时和落库时间戳看出。
- **取证脚本的清理步骤在失败路径上不会执行。** 新探测第一次运行被停止时没有走到清理，才留下上面那 8 条交易；后续轮次应把清理放进 `finally`。本轮没有再改这份脚本，免得它与产出证据的版本不一致。
- **前轮遗留项不变。** 被守卫拦截的计划保持原状态；被拒订单回退后的说明文字仍写「需重新预检」；前端按关键词判断拦截标签；运行日志页签把影子单列成日志行并显示原始代码 `MANUAL`；定时开启在账户冻结期间到期会被消耗；单个交易的写入口在交易行被并发删除时仍返回未映射的异常；咨询锁与行锁子句都是 PostgreSQL 专有特性。
- **隔离环境现状。** 隔离 Java 运行新 jar（pid 3834876），runner、runtime 未重启，execution engine 是时间线脚本停启后的新进程（pid 3850600），`status` 结论 healthy；隔离库没有冻结账户、没有 NEW 挂单。新探测第一次运行因脚本缺陷被停止，清理步骤没有执行，遗留该次探测用户的 8 条交易（id 187–194：1 条导入后 RUNNING、1 条对照交易开启、6 条暂停），标的都是探测专用符号，之后没有行情输入；这些用户的口令按约定没有保存，无法再经正式接口关闭，本轮没有直接改库。第二次运行自己的 8 条交易都已关闭。
- **工作区里的外部改动未触碰。** `runtime/python/tradepulse_runtime/chart_compute.py`、两份数据导入脚本、新增迁移 V63、外部 Java 进程（pid 1745453）、外部前端开发服务器（pid 1820717）和仓库 `target` jar 都没有动；部署 jar 不含 V63。
- **实盘相关待定事项不变。** 仍见 `state.yaml` 的 `open_questions`。

## 建议评审重点

1. 复核冻结时导入的位置与事务性：调用点在锁完既有开启交易行之后、撤单之前；不取锁、不刷新账户；失败是否确实整笔回滚（`r11k`、`r11l`）。
2. 评估「冻结时导入成暂停交易」的语义：相对另建持久暂停标记是否合适；日志 `IMPORTED` 加 `SUSPENDED` 是否准确；操作记录的暂停数包含导入交易是否合适。
3. 复核去掉懒导入取锁前快路径后的幂等与锁行为：并发首次导入、已导入订阅的重复列表、冻结与列表并发（`r11b`、`r11h`、入口探测 L3、L4）。
4. 复核旧订阅入口的判定范围：按写入后的状态判断是否覆盖了全部写入口；非运行态写入与绑定到未冻结账户放行是否合适；422 的响应体沿用 `VALIDATION_ERROR` 而领域码放在 `message` 是否可接受。
5. 复核 `r10c` 中间断言的修改是否只限于编码了旧行为的那一处，其余受保护类与评审者脚本是否确实未动。
6. 评估证据限度：真实链路探测只出现它实际出现的时序；第 8 轮脚本首例仍按第 9、10 轮的结论得到 422。
