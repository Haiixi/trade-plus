# 实施报告

## 状态
COMPLETED

## 摘要

第 9 轮修复第 8 轮评审留下的 F-10：账户冻结时先选取「开启中的交易」清单再逐个锁行，清单本身没有和开启串行化。冻结选取清单后，并发开启的交易 B 不在清单里，不会被暂停，解冻后没有恢复也会自己开仓；并发关闭的交易 A 则被错误地标上暂停原因，解冻后残留。

- **F-10**：冻结与开启、显式恢复在同一账户上串行。两处都在事务开头先取同一把 PostgreSQL 事务级咨询锁（`AccountMembershipLock`），再按第 8 轮的顺序锁交易行。开启先完成，冻结的清单里就有这笔交易并联动暂停；冻结先完成，开启等待后返回 422。冻结在锁行之后按刷新到的最新状态确定暂停名单，已关闭或已删除的交易跳过，不写暂停原因也不写暂停日志。
- **没有用账户行锁**：撮合引擎在同一事务里先锁订单行再锁账户行，冻结若先锁账户行再撤单，锁顺序正好相反，会引入新的死锁。咨询锁只与同键的咨询锁互斥，不改变任何行锁顺序。
- **验证**：评审者的复现脚本修复前退出码 1，两个新增断言都失败；修复后第二例通过，第一例变成「开启等待冻结后得到 422」，原脚本对开启成功的断言随之失效（派工已预期），等效场景由本轮新增的双线程用例覆盖。新增测试类 7 个场景全部通过；去掉开启处的协调锁后两个场景失败，去掉冻结里的锁后过滤后一个场景失败。Java 14 个测试类 206 项 0 失败。隔离链路回归全部通过：时间线 267 项 0 失败，界面回放 71 项 0 失败，真实链路成员探测 193 项 0 失败，端到端链路检查 144 项 0 失败，Python 全量 804 通过、20 跳过。

## 工作区与基线

- 任务 ID 和相对批次路径：`2026-12-13-001-crypto-trade-lifecycle`，`pir/2026-12-13-001-crypto-trade-lifecycle/`
- 本地任务根目录：`/root/workspace/projects/trade-pulse`
- 提示词基线版本：`be198625602b82572dfd27949afd4f08a233f338`（分支 `features/261213-trend-smc-full-chain`）
- 当前版本：`be198625602b82572dfd27949afd4f08a233f338`（未提交，暂存区为空）
- 已有未提交文件：三个未跟踪截图目录（排除）；外部改动 `runtime/python/tradepulse_runtime/chart_compute.py`（`3625d1854029fc42…`，本轮未触碰）；第 1–8 轮留下的 34 份归属文件，接手时与第 8 轮报告的摘要逐项一致，其中 4 份本轮续改（2 个主代码加 2 份文档），30 份本轮未改。评审者依赖的两个测试类 `TradePlanOpeningGuardApiTest.java`、`TradeTaskOpeningInterleaveApiTest.java` 逐字节未动：第 7 轮的并发脚本从前一个里截取文本，第 8 轮的冻结脚本把探针追加到后一个的副本末尾并自己声明一个 `TradeTaskLock` 的 spy。
- 本任务负责的修改文件：下表 36 个。本轮新增 2 个（1 个主代码、1 个 Java 测试），续改 4 个已跟踪文件（主代码 2 个、文档 2 份），其余 30 个本轮未改。本轮证据全部位于 `iterations/009/evidence/`。
- 生成的 PIR 文档：`iterations/009/implementation-report.md`（本文件）、`iterations/009/evidence/`（54 个文件）、`state.yaml`；`iterations/009/repair-prompt.md` 由 A 生成。

## 修改文件

| 相对路径 | 修改归属及内容 | 未提交文件 SHA-256 或 DELETED |
|---|---|---|
| `tradepulse-bootstrap/src/main/java/com/tradepulse/position/service/TradePlanOpeningGuard.java` | 第 7 轮新增，第 8 轮续改（66 行增至 76 行）：注入 `TradeTaskLock`，查到交易后、读取状态之前先锁定交易行并刷新为库里最新状态（第 44–50 行）；行已被删除时返回「关联交易不存在，未执行计划」；第 9 轮未改 | `bd7b2eed4d6c2234948b3e5e737ab14708b1cf367282d2c783c596833c56cbcc` |
| `tradepulse-bootstrap/src/main/java/com/tradepulse/position/service/PositionPlanService.java` | 第 7 轮；第 8、9 轮未改（守卫调用点不变：`doExecute` 第 282–287 行，`autoExecute` 开仓分支第 655–659 行，都早于对本计划行的写入） | `56c05df9d7b1c634c30802a5b2c4ea22a3374ccbb204c9446584473c47ba51ed` |
| `tradepulse-bootstrap/src/main/java/com/tradepulse/position/service/PositionPlanReconciler.java` | 第 7 轮；第 8、9 轮未改 | `5d126b574e847997f1670dd25fce2cbd59af46441bff795183db2641a3d2f144` |
| `tradepulse-bootstrap/src/main/java/com/tradepulse/trade/service/TradeTaskDiagnosisService.java` | 第 7 轮；第 8、9 轮未改 | `b4a39c2470e2cab792ed2479ef6d5e139a4dcfe27559b90327108fd315b7a6cc` |
| `tradepulse-bootstrap/src/main/java/com/tradepulse/trade/service/TradeTaskLock.java` | 第 8 轮新增（30 行）：`lock(TradeTask)` 用 `entityManager.refresh(task, PESSIMISTIC_WRITE)` 锁定交易行并把实体刷新为最新已提交状态，锁保持到当前事务结束；第 9 轮未改 | `215247c13479854aac42d747993dcb51153864ba76a9265f8ee562db6a5e4c0c` |
| `tradepulse-bootstrap/src/main/java/com/tradepulse/trade/service/AccountMembershipLock.java` | 第 9 轮新增（39 行）：账户成员协调锁。`lock(accountId)` 执行 `pg_advisory_xact_lock(命名空间 + accountId)`，事务结束时自动释放；`refresh(Account)` 把账户实体刷新为最新已提交状态 | `4da60980c57d3e4377fc614e941f8cb93c633d826c06bc4ccfcefe671cc8f2f8` |
| `tradepulse-bootstrap/src/main/java/com/tradepulse/trade/service/TradeTaskService.java` | 第 8 轮（12 增）；第 9 轮续改（5 增）：`doEnable` 在锁交易行之前先取账户协调锁（第 363–364 行），加载账户后刷新（第 369–370 行）；`enable` 与 `resumeByReason` 共用这一处 | `df02f710f9bb34d40d19b9c0a74d982f1caaa8f2589c87c8d1cb1751f1d10f40` |
| `tradepulse-bootstrap/src/main/java/com/tradepulse/account/service/AccountManagementService.java` | 第 8 轮（15 增 4 删）；第 9 轮续改（26 增 4 删）：`freeze` 取账户协调锁后刷新账户并复核「已冻结」（第 350–352 行）；清单查询后逐行加锁，遇到并发删除的行跳过（第 370 行）；锁后按最新 `enabled` 过滤暂停名单（第 374–377 行），`suspendTradesOnFreeze` 改为接收过滤后的清单（第 420 行） | `85120255196ac2a4173c030507e410a5715d8f4ed54a136dc6e3bb47dd498bd7` |
| `tradepulse-bootstrap/src/test/java/com/tradepulse/trade/TradePlanOpeningGuardApiTest.java` | 第 7 轮新增（830 行，12 个用例）；第 8、9 轮逐字节未改（评审者的并发脚本从它截取两段文本） | `b3e6eb2333a85b800b57a57f76f989927d5028864d1081ecd79a8a25af0c7b56` |
| `tradepulse-bootstrap/src/test/java/com/tradepulse/trade/TradeTaskOpeningInterleaveApiTest.java` | 第 8 轮新增（965 行，7 个交错场景）：真实 MockMvc 加 Testcontainers，两个线程各自一个事务；用「守卫后暂停」「守卫前暂停」两种探针覆盖执行对关闭、执行对冻结（手动与自动）、关闭与开启交错、执行对编辑；第 9 轮逐字节未改（评审者的冻结脚本把探针追加到它的副本末尾，并自己声明一个 `TradeTaskLock` 的 spy） | `7b8e3e8afe203ecdb6e38e8b99d8b4420d225c64ec48f538fbcf21545220d1c0` |
| `tradepulse-bootstrap/src/test/java/com/tradepulse/trade/TradeTaskFreezeMembershipInterleaveApiTest.java` | 第 9 轮新增（1041 行，7 个双线程场景 R9a–R9g）：真实 MockMvc 加 Testcontainers；覆盖开启先完成、冻结先完成、新建交易再开启、关闭先完成、冻结先完成对关闭、跨账户不受影响、并发重复冻结 | `8f7dc2082e830826b363a881b48c22a3617907a1906a48248d0b9a777b358b4b` |
| `tradepulse-bootstrap/src/test/java/com/tradepulse/position/service/PositionPlanReconcilerTest.java` | 第 7 轮，13 个用例；第 8、9 轮未改 | `8057ad05ed13fd7589de81d70944efae1773cc3cc0889e0213e52b2dbce52fb7` |
| `tradepulse-bootstrap/src/test/java/com/tradepulse/position/service/PositionPlanServiceTest.java` | 第 7 轮，30 个用例；第 8、9 轮未改 | `2ef656c92f88806109ad70e75a939f07ae3950343486aea19170d432007175f0` |
| `tradepulse-bootstrap/src/test/java/com/tradepulse/trade/service/TradeTaskDiagnosisServiceTest.java` | 第 7 轮，7 个用例；第 8、9 轮未改 | `61f7cec2667de8b9755062ab5a0dfcf68208a2c9a08e8090d85f215086fe3320` |
| `apps/web/src/features/position/shadowLabels.ts` | 第 8 轮（38 增 2 删）：新增 `shadowHoldReason`（只对 `reason=MANUAL` 按原因明细里的「账户已冻结」「交易未开启或已暂停」判断，第 34–42 行）、`shadowReasonLabel`（第 45–53 行）和两组中英文短标签（第 20–27 行）；第 9 轮未改 | `f80ae89dfa07b644e1dc927d02f3aa53deb565f66bdeb88929df9b068cebe2bc` |
| `apps/web/src/features/trades/components/TradeDetail.tsx` | 第 8 轮（6 增 2 删）：「最近拦截」首行改用 `shadowReasonLabel(reason, reasonDetail, lang)`（第 578 行）；第 9 轮未改 | `7c3aaeacf2757983022c99449e8f097bccac54afcc5294d8cc9ea97ea5b931bc` |
| `apps/web/src/features/position/components/ShadowOrdersPanel.tsx` | 第 8 轮（2 增 2 删）：影子订单表的原因列改用同一个函数（第 129 行）；第 9 轮未改 | `6e08e1fec81c12b9537c3ad210d51415342dbf3d8b69076e98c42bc56ac0280c` |
| `apps/web/tests/shadowReasonLabel.test.ts` | 第 8 轮新增（68 行，6 个用例）：冻结、交易未开启或已暂停、真实人工等待、其他枚举原因不受关键词影响、未知原因回退、标签中英文非空；第 9 轮未改 | `68fa26781a2c81e42791a94ec17920eeaf04cac5e27056c342a0445c86a9f6df` |
| `docs/superpowers/specs/2026-11-29-strategy-alert-position-risk-design.md` | 第 7、8 轮；第 9 轮续改：§6.4 第 272 行末尾追加「账户级协调（F-10）」，说明冻结与开启、恢复按账户串行、暂停名单按加锁后的最新状态确定，以及为什么用咨询锁而不是账户行锁 | `03b144e2f11112b67b709eaf11a19539b32e35097e7d04cc5e202e3bf63c0f5a` |
| `docs/superpowers/api/2026-11-29-strategy-alert-position-risk-api.md` | 第 7、8 轮；第 9 轮续改：第 116 行末尾追加「账户级串行（F-10）」，说明冻结先提交则开启等待后返回 422、开启先提交则联动暂停，已关闭交易不写 ACCOUNT_FROZEN、已删除交易行跳过 | `b3e78cbc8f27a93b0e2e485a585a06be0bdfe7a16991fb6c6daa715057953963` |
| `tradepulse-bootstrap/src/main/java/com/tradepulse/position/service/SignalPlanPoller.java` | 第 2、3 轮；第 8、9 轮未改 | `c9e788ec147376a34e533fa9ea65be159042557de7b7dfb8db2f3821533dd0d6` |
| `tradepulse-bootstrap/src/main/java/com/tradepulse/trade/repo/TradeTaskLogRepository.java` | 第 2 轮；第 8、9 轮未改 | `c97689ace7885624a59c6061b16b0fd1d6022eb450aec2369492e803daa9fdf8` |
| `tradepulse-bootstrap/src/test/java/com/tradepulse/position/service/SignalPlanPollerTest.java` | 第 2、3 轮；第 8、9 轮未改 | `a9da26a1f03138a70a2193a4446288871c35a40313e5e5f4cddaa60c4c32b86e` |
| `tradepulse-bootstrap/src/test/java/com/tradepulse/position/service/SignalPlanPollerTradeBoundaryTest.java` | 第 2、3 轮，9 用例；第 8、9 轮未改 | `625f215a90bc058649d140841ed4f87c00f6059bd85242eb13f582556b399487` |
| `tradepulse-bootstrap/scripts/create_runtime_sandbox_role.sql` | 第 1、2 轮；第 8、9 轮未改 | `ac6c90f3a988c091b6fcb7b9cdf0cc27bd6086d4964e6f4cb86af74d166c0db8` |
| `tradepulse-bootstrap/src/main/resources/application.yml` | 第 2 轮注释；第 8、9 轮未改 | `614d2a5ba678f85063f26401f6eeb0cad8a196de4e3c4385252e56abe5feee0d` |
| `runtime/python/tradepulse_runtime/strategy_runner/app.py` | 第 2、4、5 轮；第 8、9 轮未改 | `269b691eae447e917e5bec8e9ccfceb00f976053f80a32903533496b7d029688` |
| `runtime/python/tradepulse_runtime/strategy_runner/engine.py` | 第 1–3 轮；第 8、9 轮未改 | `78e8373e3fba736037ce9585339bc80b21736a5de6581ef513e11fa83cf83acb` |
| `runtime/python/tradepulse_runtime/strategy_runner/executor.py` | 第 2、3 轮；第 8、9 轮未改 | `7ffc430abc2b0d5ae48e27b341b1529cd3008b8922b0b68b63bbad0eca494506` |
| `runtime/python/tradepulse_runtime/strategy_runner/db.py` | 第 1 轮；第 8、9 轮未改 | `8424e4654e012c20aab335295a863675eda552b9a37c6ab9188757766a37398a` |
| `runtime/python/tests/test_strategy_runner_indicator_ctx.py` | 第 1、2 轮；第 8、9 轮未改 | `37c3d482318d3e63e2ea55f95f158390680701e238aa25cd01ad79c5e78f3c2a` |
| `runtime/python/tests/test_strategy_runner_event_order.py` | 第 2、3 轮，15 用例；第 8、9 轮未改 | `b15c5c78c246f74814d986ba1187f83e01f622bb8c4e2d7fb3eb5f67af1589dc` |
| `runtime/python/tests/test_strategy_runner_role_sql.py` | 第 2 轮；第 8、9 轮未改 | `f5a86cf929725c18bf680613f9dd022d6eb04ceeaf91555ea55eddd9f5c8e2ff` |
| `runtime/python/tests/test_strategy_runner_sweep.py` | 第 4、5 轮，29 用例；第 8、9 轮未改 | `ddc7238f61e521f43ec618332a3afc18fcae92f670bdab3139e5462e73b25b56` |
| `scripts/e2e/paper_lifecycle_env.sh` | 第 2、3、4 轮；第 8、9 轮未改，仅作为隔离进程归属启停与状态查询的入口 | `e08122120e2726bb122d7e614cd72e490b1ba35a1d14569e2572a1fbad68780d` |
| `scripts/e2e/paper_lifecycle_check.py` | 第 2、3 轮；第 8、9 轮未改，仅作为 AC-1、AC-3 回归入口复跑 | `128ba15d9542f656335982277b6c2a3fe0cb53d54f19e4d6affebbc25202e0bc` |

上表 36 行的摘要由命令生成并原样粘贴，送审前再次生成比对。本轮改动的 4 个已跟踪文件和 2 个新增文件与 `evidence/r9-1-diff.patch` 一致（用 `git apply --check -R` 只读校验通过）。

本轮证据（`iterations/009/evidence/`，SHA-256 前 16 位）：

- 修复前对照：`r9-0-review-freeze-membership-before.txt` fc1c0054417c2fff、`r9-0-transaction-order.md` 4f1a3933ca72e3b8
- 修复与 Java 测试：`r9-1-diff.patch` 1aad8aaa8b575f5b、`r9-1-fix-notes.md` 96c2ac4f0d93a112、`r9-1-java-focused.txt` 3b0590d2f2810600、`r9-1-mutation-check.txt` 81ab9f8900a2ff5d、`r9-1-review-freeze-membership-after.txt` 3e89e3544ad13d3b
- 主会话 Java 验收：`r9-1-main-java-focused.txt` 0ee4afdb1d7fd105、`r9-1-main-mutation-check.txt` 5ad08f2dc26cf26b、`r9-1-main-review-freeze-membership-rerun.txt` d6035e1fd28f7d9c、`r9-1-main-review-interleave-rerun.txt` 0c9cbe39c9f83ff2
- 隔离环境恢复与重启：`r9-1-java-log-before-restart.txt` 3e676eeee3b8678c、`r9-1-restart-java.sh` 56445a399547b6ec、`r9-1-restart-java.txt` e544f746bce4215b、`r9-1-stack-recovery.txt` 9bb1913cfa017ee4、`r9-1-stack-status-before.txt` 5518d199dfc28221、`r9-1-stack-status-interrupted.txt` 1dd23fed6ff0f756
- 时间线：`r9-1-execution-log-before-stop.txt` 8b626939b6567b46、`r9-1-smoke-wrapper.txt` 92f90eb731746973、`r9-1-smoke.txt` d2ac5b26de090bea、`r9-1-timeline-start.txt` 142bcde3930468e3、`r9-1-trade-control-20261216T031625Z.json` d4a0efdf2c16142d、`r9-1-trade-control-wrapper.txt` d5fd00888f8b5246、`r9-1-trade-control.py` 7903ee8e2c39b962、`r9-1-trade-control.sh` aa1bf5fd26e5fc65、`r9-1-trade-control.txt` 8d8ea7ec7fe6c9ec
- 页面回放：`r9-1-review-ui-after.py` 1dd23f8ff8866ba6、`r9-1-review-ui-after.txt` 3dcec70f83df03d7
- 真实链路成员探测：`r9-1-membership-probe-attempt-1.txt` 573ab3ae586cb987、`r9-1-membership-probe-attempt-2-console.txt` 7786f8abd90d0b75、`r9-1-membership-probe-attempt-2-execution-log-before-stop.txt` e7add59298f7e757、`r9-1-membership-probe-attempt-2-residual-secret-scan.txt` 964cdc65764d5f5e、`r9-1-membership-probe-attempt-2.txt` 25077be0ee9f7232、`r9-1-membership-probe-console-attempt-1.txt` cb183eb07e522764、`r9-1-membership-probe-console.txt` a1b1f73f4dbd2ed6、`r9-1-membership-probe-execution-log-before-stop.txt` f822ec3616c687e9、`r9-1-membership-probe-residual-secret-scan.txt` 964cdc65764d5f5e、`r9-1-membership-probe.py` c0ce76bf1318fa5a、`r9-1-membership-probe.sh` 1c4381267c6f75a0、`r9-1-membership-probe.txt` 45764f8e90cbc388
- 回归：`r9-1-python-full.txt` 0019fc2b4a5f692c、`r9-1-real-chain/paper_lifecycle_20261216T043043Z.json` 86ea4c3c53e3ef29、`r9-1-real-chain-console.txt` 79aaffa220b3338f、`r9-1-regress.txt` e40ea1a8c3efc88a、`r9-1-stack-status-after.txt` d6a45184c1aa1a10、`r9-1-trade-tasks-after.txt` f21987e9947c0ce6
- 主会话终态验收：`r9-1-db-final-state.txt` 923a4a696f05daf5、`r9-1-main-rerun.txt` 77a98b34d1b4d47d、`r9-1-main-review-control-rerun.txt` 6794059e0191c7db、`r9-1-main-review-flow-rerun.txt` 6e13b0f85146d617、`r9-1-main-review-ui-rerun.txt` b8ee0ac9fce8144e、`r9-1-pir-check.txt` febb3b0eb95eb247、`r9-1-process-check.txt` 50e0a97765b5e6f6
- 凭据扫描：`r9-1-secret-scan.txt`。本报告和 `state.yaml` 写完后扫描会再跑一次以覆盖它们，所以这里不列它的摘要。

## 关键决策

- **用事务级咨询锁做账户级协调，不用 `accounts` 行锁。** 撮合引擎在同一个事务里先锁订单行、再锁账户行：领取订单时对 `orders` 加 `FOR UPDATE`（`runtime/python/tradepulse_runtime/execution_engine/db.py` 第 121–133 行），随后在持有订单行锁的情况下执行 `SELECT cash FROM accounts … FOR UPDATE`（第 172、216 行）。冻结如果一开始就锁 `accounts` 行、再去撤单更新 `orders`，一个正在落账的撮合事务会持有订单行等账户行，冻结持有账户行等订单行，形成死锁。`pg_advisory_xact_lock` 只与同一个键的咨询锁互斥，不参与行锁的等待关系，行锁顺序保持第 8 轮的「交易行优先」。依据记在 `evidence/r9-0-transaction-order.md` 第 6 节。
- **咨询锁永远是事务里的第一把锁，只加在冻结和开启、恢复两处。** 顺序固定为：咨询锁，然后交易行，然后其他行。关闭、解冻、编辑、删除、归档和计划开仓都不取这把锁：关闭与冻结的交错靠交易行锁加「锁后过滤」已经正确，解冻不改清单。这样任何事务都不会先持有别的行锁再去等咨询锁，不构成新的等待环。
- **冻结取锁后先刷新账户并复核「已冻结」。** 两个冻结请求并发时，后到的请求在等待期间看不到先到的提交，不刷新就会重复冻结；现在后到的返回 409。
- **冻结在锁行之后按刷新到的最新状态确定暂停名单。** 第 8 轮的 `TradeTaskLock` 已经把行刷新成最新已提交状态，只是冻结没有再用它。现在锁完后只对仍开启的交易写暂停原因和暂停日志，审计里的「暂停交易 N 个」用实际暂停数；清单查询之后被并发删除的行跳过，冻结不会因此失败。
- **开启和恢复在取锁后刷新账户。** 请求可能在咨询锁上等待，等它拿到锁时冻结可能已经提交；持久化上下文里如果有旧副本，「账户冻结」检查会读到旧值。显式恢复（`resumeByReason`）对每个交易开独立事务并走同一个 `doEnable`，所以一并覆盖。新建交易默认关闭，开启它同样要经过这把锁，冻结期间「新建再开启」也漏不掉。
- **新用例放在新的测试类里，旧测试类逐字节不改。** 评审者的 `review-freeze-membership.py` 把一段探针追加到 `TradeTaskOpeningInterleaveApiTest` 的副本末尾，并自己声明 `@MockitoSpyBean TradeTaskLock`；这个类里再放一个同类型的 spy 脚本就无法编译。新类 `TradeTaskFreezeMembershipInterleaveApiTest` 复制所需的夹具，用 `AccountMembershipLock` 和 `TradeTaskLock` 两个 spy 配合闩锁控制时序。
- **评审者的原脚本修复后不会通过，这是派工预期的结果。** 修复后第一例里开启会等待冻结并得到 422，脚本里 `enableTask` 的成功断言失效。本轮保留脚本原样并如实记录输出；等效的双线程场景由新测试类的 R9a（开启先完成）和 R9b（冻结先完成）承担。
- **测试里把 ENABLED、RESUMED 日志的时间回拨了 150 秒。** 第 7 轮的守卫会拦住 bar 收盘早于交易本次生效时间的信号，而测试里刚开启或刚恢复的交易生效时间就是当下。回拨只改测试数据，目的是让「新鲜信号」确实晚于生效时间，不用真的等一根 K 线；产品代码没有这类逻辑。

## 本轮必达结果自验

修复前对照：改任何源码之前运行评审者脚本，退出码 1，`Tests run: 9, Failures: 2`，输出 `REVIEW switch committed before freeze: startAnother=true`、`REVIEW frozen: enabled=true pause=null`、`REVIEW unfrozen without resume: enabled=true pause=null`、`REVIEW without explicit resume orders=[NEW]`、`REVIEW frozen: enabled=false pause=ACCOUNT_FROZEN`、`REVIEW unfrozen without resume: enabled=false pause=ACCOUNT_FROZEN`，与评审报告逐字一致。改动前冻结、开启、恢复、关闭、解冻、计划开仓的读取点、加锁点、写入点和提交顺序，以及撮合引擎的行锁顺序依据，记在 `evidence/r9-0-transaction-order.md`。

| 本轮必达项 / 批次 AC | 验证入口、输入与命令 | 预期与实测结果 | 判定 | 证据位置 |
|---|---|---|---|---|
| R9-1 / F-10 / AC-4 冻结期间交易启停与显式恢复 | 评审者脚本 `review-freeze-membership.py` 修复前后各一次（原样不改）；新测试类 7 个双线程场景（真实 MockMvc 加 Testcontainers）；两次反向检查；14 个受影响的 Java 测试类；真实链路成员探测 | 修复后再跑评审脚本：输出 `REVIEW switch waiting`，第二例 `REVIEW frozen: enabled=false pause=null`、`REVIEW unfrozen without resume: enabled=false pause=null` 断言通过；第一例在冻结提交后开启得到 422，原脚本的 `Status expected:<200> but was:<422>` 断言报错，`Tests run: 9, Failures: 0, Errors: 1`。新测试类：R9a 开启先完成，冻结后 A、B 都是 enabled=true、原因 ACCOUNT_FROZEN、订阅 ACTIVE、执行模式 AUTO，B 有 SUSPENDED 日志；解冻未恢复时不变；给 B 送新鲜信号并真实轮询，订单 0、成交 0、持仓 0、现金 10000；显式恢复返回 200、状态 RUNNING、有 RESUMED 日志，再送新鲜信号，B 名下出现订单。R9b 冻结先完成（评审者的原始时序）：开启至少 1 秒内没有返回且确实进入了协调锁调用，冻结提交后开启返回 422、失败项 ACCOUNT_FROZEN，B 仍是关闭、原因为空、订阅 PAUSED、执行模式 MANUAL、没有 ENABLED 日志，解冻后仍是 OFF，之后再开启返回 200。R9c 新建交易再开启：同样等待协调锁并得到 422，新交易保持关闭。R9d 关闭先完成：A 是 enabled=false、原因为空，没有 SUSPENDED 日志，有 DISABLED 日志，审计不含「暂停交易」，订阅 PAUSED、执行模式 MANUAL，解冻后不变。R9e 冻结先完成：关闭等待交易行锁，冻结提交后关闭返回 200，终态同 R9d。R9f 另一账户 X 的挂单仍是 NEW、交易未改动、账户 ACTIVE。R9g 并发重复冻结：一个 200，另一个 409「账户已处于冻结状态」。两次反向检查：去掉 `doEnable` 的协调锁后 R9b、R9c 以「开启在锁被持有时就完成了」失败；去掉冻结里的锁后过滤后 R9d 以 `expected: null but was: "ACCOUNT_FROZEN"` 失败。14 个类 206 项 0 失败。真实链路：成员探测 193 项 0 失败。冻结对开启 4 轮里开启先完成 2 次、冻结先完成 2 次；冻结对关闭 4 轮里冻结先完成 2 次、关闭先完成 2 次。开启先完成时（E-2、E-4）：冻结后 B 是 enabled=true、PAUSED、原因 ACCOUNT_FROZEN，订阅 ACTIVE、执行模式 AUTO，与 A 相同；解冻未恢复时仍是暂停；送入 bar 收盘晚于开启时间的新鲜信号并等真实轮询器处理，B 名下只有 1 份带「交易未开启或已暂停，未自动执行」说明的 DRAFT 计划，没有 APPROVED 或 EXECUTED 的计划，订单 0、成交 0、持仓 0、现金 10000；显式恢复返回 200、状态 RUNNING、有 RESUMED 日志；再送 bar 收盘晚于恢复时间的新鲜信号，B 名下订单 FILLED、成交 1 笔、持仓 1 条、资金桶归属正确，现金加保证金等于 10000。冻结先完成时（E-1、E-3）：开启返回 422、失败项含 ACCOUNT_FROZEN，B 保持关闭、原因为空、订阅 PAUSED、执行模式 MANUAL、没有 ENABLED 和 SUSPENDED 日志。关闭对冻结 4 轮两者都返回 200：冻结先完成时 SUSPENDED 日志在 DISABLED 之前，关闭先完成时没有 SUSPENDED 日志；最终 A 是 OFF、原因为空、订阅 PAUSED、执行模式 MANUAL，解冻后不变。另一账户 X 的限价挂单仍是 NEW、任务未改动、账户 ACTIVE。全程没有 5xx，没有死锁或锁超时的报错 | PASS | `evidence/r9-0-review-freeze-membership-before.txt`；`evidence/r9-1-main-review-freeze-membership-rerun.txt`；`evidence/r9-1-main-java-focused.txt`（206 项与全部 `R9 ` 行）；`evidence/r9-1-main-mutation-check.txt`；`evidence/r9-1-membership-probe.txt` |
| 复验 F-07（已关闭） | 第 7 轮评审脚本 `review-interleave.py`；第 8 轮的 7 个交错用例；时间线 | `review-interleave.py` 退出码 0：`REVIEW disable waiting for execution`、`REVIEW execute HTTP=200 final enabled=false orders=[CANCELLED]`；`TradeTaskOpeningInterleaveApiTest` 7 项通过。时间线：T3 关闭撤销 1 笔 NEW 挂单（任务 117），对应计划变为 REJECTED；重新开启后对终态计划 execute、auto-execute 仍 409；恢复后旧计划 execute 返回 409「信号早于交易本次生效时间」 | PASS | `evidence/r9-1-main-review-interleave-rerun.txt`；`evidence/r9-1-trade-control.txt` |
| 复验 F-08（已关闭） | 第 6 轮评审控制工具；时间线；隔离库只读复核 | 7 个串行场景全部 http=409：disabled、reopened 两个场景订单为 [CANCELLED]，其余 5 个没有订单。时间线：T3 关闭撤销的挂单对应计划变为 REJECTED 并写「订单已撤销…不会补单」；隔离库里指向已撤销订单的 5 份计划（19、27、36、46、80）全部是 REJECTED，全库 NEW 订单 0 笔 | PASS | `evidence/r9-1-main-review-control-rerun.txt`；`evidence/r9-1-trade-control.txt`；`evidence/r9-1-db-final-state.txt` |
| 复验 F-09（已关闭） | 第 7 轮评审脚本 `review-flow.py`；用本轮新响应的界面回放；Web 单元测试 | `review-flow.py` 退出码 0。新响应的界面回放 5 个场景 71 项 0 失败（与第 8 轮同一脚本，只改了读取的结果文件名和临时目录前缀；主会话复跑结果相同）：T1 真实人工等待显示「等待人工确认」，T2 冻结期与解冻待恢复显示「账户冻结」，恢复运行后历史原因仍正确，T3 关闭后显示「交易未开启」；切换按钮点击触发回调，「运行日志」页签渲染出冻结暂停和恢复的日志行。Web 128 项 0 失败，TypeScript 检查通过（前端本轮未改） | PASS | `evidence/r9-1-main-review-flow-rerun.txt`；`evidence/r9-1-review-ui-after.txt`；`evidence/r9-1-main-review-ui-rerun.txt`；`evidence/r9-1-regress.txt` |
| 回归 R6-1 至 R6-3（人工确认、冻结与显式恢复、关闭再开启） | 第 8 轮时间线复制为本轮脚本，断言不变 | 全量 267 项 0 失败，冒烟 59 项 0 失败。脚本与第 8 轮逐行等价，只换了轮次名、输出文件名和对象前缀；第 8 轮新增的 43 项断言在本轮改标为 R9，全部通过：冻结期、解冻待恢复、恢复运行后三个时点的「最近拦截」与影子订单列表，冻结期 execute 与解冻后 auto-execute 返回 409，关闭后计划变为 REJECTED，重新开启后终态计划仍 409，恢复后旧计划 409。人工确认（R6-1）30 项、冻结与显式恢复（R6-2）29 项、关闭再开启（R6-3）45 项照常通过 | PASS | `evidence/r9-1-trade-control.txt`、`evidence/r9-1-trade-control-20261216T031625Z.json`、`evidence/r9-1-smoke.txt` |
| 回归 AC-1、AC-3（创建与开启、单笔上穿与复投幂等） | 端到端链路检查在新 jar 上重跑；时间线 | 链路检查在新 jar 上 144 项 0 失败，`RESULT: PASS（复位后首次有效上穿唯一成交，复投仍一单，金额核对全部通过）`；时间线里 T1、T2、T3 新建默认关闭，开启后 RUNNING、订阅 ACTIVE、资金桶一致，三次复投后 plans、orders、fills、positions、cash 不变 | PASS | `evidence/r9-1-real-chain-console.txt`、`evidence/r9-1-real-chain/paper_lifecycle_20261216T043043Z.json`；时间线输出 |
| 回归 AC-2（无前视与写失败重试） | 5 个前轮评审复现脚本；Python 全量套件；主会话复跑 | 5 个前轮评审复现脚本全部退出码 0；Python 全量 804 通过、20 跳过；主会话复跑 4 个运行器测试文件 57 通过。Python 与前端代码本轮未改，摘要与第 8 轮一致 | PASS | `evidence/r9-1-regress.txt`、`evidence/r9-1-python-full.txt`、`evidence/r9-1-main-rerun.txt` |
| 回归：交易、计划、账户、风控、撮合与 Web | Java 14 个类；Web 7 个文件 | Java 206 项 0 失败（12、7、7、36、7、7、9、31、30、13、5、7、27、8）；Web 128 项 0 失败 | PASS | `evidence/r9-1-main-java-focused.txt`、`evidence/r9-1-regress.txt` |
| 回归 F-06（清理负例，仅替身） | `r4-2-stub-test.sh`、`review-container.sh` | `r4-2-stub-test.sh` 107 项 0 失败；`review-container.sh` 退出码 0（不按名称删除归属不明的容器，down 完成） | PASS | `evidence/r9-1-regress.txt`、`evidence/r9-1-main-rerun.txt` |

主会话验收：改动范围以 git 为准（41 条未提交项，暂存区为空，36 份归属文件的摘要见上表）；主代码与测试的差异由主会话逐段读过；Java 14 个类、两次反向检查和评审者的两个 Maven 脚本由主会话在一次性副本亲自执行，并在测试类补充断言之后用最终版本重跑，此后归属文件没有再改动（送审前摘要比对一致）；Web 测试、类型检查、Python 运行器测试、5 个前轮评审脚本、替身清理、第 6 轮控制工具和两套页面回放由主会话亲自复跑（`evidence/r9-1-main-rerun.txt`，13 步全部退出码 0）；隔离库终态（`evidence/r9-1-db-final-state.txt`）与进程、容器现状（`evidence/r9-1-process-check.txt`）由主会话独立查询。隔离链路的时间线、成员探测和端到端链路检查没有由主会话重跑，由主会话读原始输出核对汇总行并用隔离库终态交叉验证。

补充说明：

- 可选检查（不在本轮验收标准内）：真实链路成员探测的结果取决于时序，两种事务先后都可以接受，只断言每轮的不变量，并如实报告实际出现的先后。真实链路成员探测的竞态先后由两个请求之间 8 毫秒的交替延迟引导，没有在产品代码里加探针；修正口径前后的两次运行各 8 轮都出现了全部四种先后，但这是引导出来的分布，不代表自然流量下的概率。
- 未运行：Java 全量测试套件（只跑了受影响的 14 个类，沿用此前各轮做法）；shellcheck（环境未安装）；Python lint（仓库无配置）；PIR 校验器对本批次不适用：`pir_check.py check` 可以运行，但本批次是 2.3.0 旧协议，校验器返回 `legacy batch: use original manual checks`、退出码 1（`evidence/r9-1-pir-check.txt`），所以沿用人工核对。
- 凭据扫描：`evidence/r9-1-secret-scan.txt`，原始命中 5 处，逐条核对均非凭据：2 处是取证脚本里运行时生成随机口令的源代码，2 处是包装脚本里的掩码正则，1 处是回归汇总里对掩码正则的文字说明。未解释 0 处；摄入密钥、内部令牌、完整连接串、JWT 和未脱敏邮箱 0 命中。本报告和 `state.yaml` 写完后扫描会再跑一次以覆盖它们。

## 阶段进度

- 交付优先 P0，步骤 4 修复 1 项（R9-1），计划内新交付 0 项。
- 首次实测通过：修复后的 14 个测试类第一次完整运行即通过；两次反向检查一次命中；评审者脚本的第二例修复后一次通过。真实链路成员探测跑了三次：第一次在竞态和清理完成后因探测脚本自身的 `KeyError` 中止（当时 167 项已全部通过），修正脚本后第二次得到 193 项通过、2 项失败，这 2 项是我派工说明里的口径错误（见「相对于提示词的偏离」），按既有语义修正断言后第三次 193 项全部通过；前两次的输出保留为 attempt-1、attempt-2。
- 同级待办与恢复条件：AC-4 余下条件（停更行情、指标改名或失效、通知中断与进程重启、异常诊断、多订阅与多桶反向保护）待 A 派工；多桶范围（D3）仍待对齐。AC-5 至 AC-7 待全部 P0 通过后另派。
- 耗时与依据（北京时间）：本轮 12 月 16 日 08:55 接手，13:28 送审，约 4 小时 33 分钟。接手核验约 8 分钟；后端修复约 1 小时 43 分钟（含 7 个交错用例、两次反向检查和打包）；主会话验收约 20 分钟；补充订阅、执行模式、持仓断言约 12 分钟；主会话用最终测试类复验约 15 分钟；隔离环境部署与回归约 2 小时 05 分钟（11:07–13:12，其中约 1 小时 25 分钟用于编写和修正探测脚本）；主会话终态验收与写报告约 40 分钟。依据是各证据文件的时间戳和子智能体的起止时间。

## 相对于提示词的偏离

- **没有偏离派工的关闭条件和范围。** 以下几项是需要说明的处理方式：
- **账户级协调用的是咨询锁，不是 `accounts` 行锁或版本字段。** 派工写的是「协调冻结与启用的账户级检查和更新」并要求「防止引入死锁」；选咨询锁的理由见「关键决策」第一条。
- **新测试类在验收时补过一次断言。** 主会话核对关闭条件时发现用例没有对订阅、执行模式和持仓断言，让同一个子智能体补上；补断言只改测试类，主代码和 jar 没有变。最终证据全部基于补充后的测试类。
- **主会话的验收记录做过一处更正。** `r9-1-main-java-focused.txt` 里有一行原本把 jar 的时间与测试类的时间相比较，写成「jar 不晚于最新源码改动」，表述有误；已改为分别核对主代码和测试（jar 晚于最新的主代码改动，jar 不含测试类），并注明更正。
- **隔离环境在取证开工时已经全部停止。** 四个隔离进程（Java API、Python runtime、strategy runner、execution engine）在 2026-12-16 08:47:42 同时正常退出，各日志里是关停钩子的输出；时间早于本轮接手（08:55）、晚于第 8 轮评审，不是本轮操作造成的，原因没有查到，数据库容器一直在运行、既有对象未受影响。取证子智能体用环境脚本自带的启动入口恢复，其中 `start_runtime`、`start_runner` 不在我列出的允许清单里，但属于同一个带归属校验的脚本；恢复时先用第 8 轮的 jar 启动作为基线，再用重启脚本切到本轮 jar，所以隔离 Java 实际重启了两次。记录在 `evidence/r9-1-stack-status-interrupted.txt`、`evidence/r9-1-stack-recovery.txt`。
- **成员探测的派工口径有一次写错。** 我在给取证子智能体的说明里写成「暂停期 B 名下计划、订单、成交都是 0」。产品在暂停期会为新鲜信号生成一份不执行的 DRAFT 计划并写明原因，这是第 6、7 轮确定的语义；派工的关闭条件只要求零开仓单、零成交。子智能体按字面记了 2 项失败并上报，没有自行改口径；我确认后让它把断言改成「计划全部是带拦截说明的 DRAFT，没有 APPROVED 或 EXECUTED」并重跑，检查总数由 195 变为 193（两条合并成一条），修正前的输出保留为 attempt-2。

## 未解决问题与风险

- **咨询锁是 PostgreSQL 专有特性。** 通过原生 SQL `pg_advisory_xact_lock` 实现，键由固定命名空间加账户 id 组成，这个键空间目前只有这里使用。仓库和测试都只跑 PostgreSQL，换数据库需要重新实现。
- **冻结与开启、恢复在同账户上互相等待，没有超时。** 冻结要等同账户进行中的开启或恢复结束，开启或恢复要等同账户进行中的冻结结束，这些事务通常只持锁几十毫秒。没有设置锁等待超时，靠数据库默认行为。交错用例和真实链路探测里都没有出现死锁或锁超时。
- **真实链路成员探测只覆盖它实际出现的时序。** 竞态先后由毫秒级延迟引导，两次运行各 8 轮都覆盖了四种先后，但不代表自然流量下的概率；Java 用例里的「恢复后能下单」止于订单入库，真实成交由时间线和探测覆盖。
- **关闭与冻结的交错仍靠交易行锁加锁后过滤。** 关闭不取咨询锁，所以「关闭先完成」时冻结仍会先选到这笔交易、锁行后才过滤掉；结果正确，但冻结审计里的暂停数不含它，这是预期行为。
- **前轮遗留项不变。** 被守卫拦截的计划保持原状态（手动执行拦截保持 APPROVED 直到 24 小时后过期，自动执行的预检拦截保持 DRAFT）；被拒订单回退后的说明文字仍写「需重新预检」（第 7 轮评审列为不阻断的建议）；「关联交易不存在」分支没有自动化测试；前端按关键词判断拦截标签；运行日志页签把影子单列成日志行并显示原始代码 `MANUAL`；冻结账户的风险预检仍然放行、冻结期计划不自动派发、预检令牌是进程内存储、每日计划上限、取证脚本的时间窗边界。
- **隔离环境现状。** 隔离栈保持运行且健康：隔离 Java（pid 3103140）使用 `/tmp/pir-r9-build` 下的 jar（SHA-256 `60f5bcdf…`，与工作区主代码一致），runtime pid 3101299，runner pid 3101352，撮合引擎 pid 3184609（本轮由探测脚本停启过）。本轮新建的对象留在隔离库里：交易 112–157，其中只有链路检查任务 144 仍开启，与第 7 轮的 80、第 8 轮的 111 相同；账户 84–117 全部 ACTIVE；已关闭却带暂停原因的交易 0 条，等待显式恢复的交易 0 条，冻结账户 0 个，全库 NEW 订单 0 笔。`/tmp/pir-r9-build`（在用）、`/tmp/pir-r9-test-build`、`/tmp/pir-r8-build`、`/tmp/pir-r8-final-build` 四个构建目录待批次收尾时清理。
- **外部改动仍在工作区。** `runtime/python/tradepulse_runtime/chart_compute.py`、外部 Java 进程（pid 1745453）、外部前端开发服务器（pid 1820717）和仓库 `target` jar 均未触碰。
- **实盘相关待定事项不变。** 仍见 `state.yaml` 的 `open_questions`。

## 建议评审重点

1. 复核咨询锁的加锁位置：冻结和开启、恢复是否都在事务第一把锁取得；关闭、解冻、计划开仓不加这把锁是否成立；有没有别的事务会先持有行锁再去等咨询锁。
2. 复核「不用账户行锁」的依据：撮合引擎的行锁顺序（`execution_engine/db.py` 第 121–133、172、216 行）是否足以说明先锁 `accounts` 行会死锁。
3. 复核冻结在锁行之后按最新状态过滤暂停名单是否完整：已关闭、已删除两种情况；审计里的暂停数。
4. 复核新测试类的区分力和时序控制：两次反向检查各命中预期场景；「仍在等待」的断言是否有实质（进入协调锁调用加 1 秒未返回）。
5. 评估证据限度：评审者原脚本修复后第一例的断言失效是否可接受；真实链路探测只出现它实际出现的时序；Java 用例里的「恢复后能下单」止于订单入库，真实成交由时间线和探测覆盖。
6. 评估咨询锁的可移植性：`pg_advisory_xact_lock` 是 PostgreSQL 专有特性，键空间是固定命名空间加账户 id，换数据库需要重新实现。
