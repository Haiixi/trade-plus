# 实施报告

## 状态
COMPLETED

## 摘要

第 10 轮修复第 9 轮评审留下的三项：F-10 的遗漏路径（存量导入绕过显式恢复）、F-11（过期的批量恢复清单重新开启已关闭交易）、F-12（冻结选中交易后并发删除导致整笔冻结回滚）。

- **进入开启状态的入口共 5 个，现在全部与同账户的冻结串行。** 单笔开启、批量开启、定时开启、按原因批量恢复都经 `TradeTaskService.doEnable`（第 9 轮已覆盖）；第 9 轮漏掉的是打开交易列表触发的存量懒迁移导入。本轮让导入也取同一把账户咨询锁，账户冻结期间导入的交易为「已暂停（ACCOUNT_FROZEN）」，解冻后仍需显式恢复。
- **批量恢复在行锁内复核资格。** 候选清单在逐笔事务之前选取；现在每笔事务在账户咨询锁、交易行锁内并刷新之后，只有交易仍开启且暂停原因等于请求原因才恢复。选取后已被关闭、已恢复或已删除的候选直接跳过：不计入 `resumed`，不进 `failed`，不写日志。用户主动开启不受影响。
- **交易行锁改为允许行不存在的加锁查询。** 原实现对可能已被删除的实体做 `refresh(task, PESSIMISTIC_WRITE)`；行不存在时 Hibernate 在抛出 `EntityNotFoundException` 之前已把事务标成只能回滚，冻结虽然捕获了异常，提交时仍整笔回滚。现在先用 `select id … for no key update` 确认行存在，不存在时由锁类自己抛异常，不经过 Hibernate 的异常转换；锁强度、方法签名和调用点都不变。
- **验证**：评审者的复现脚本修复前退出码 1（10 项里 2 项断言失败、1 项异常），修复后退出码 0、10 项全过，三个探针都没有失效。新增测试类 17 个用例全部通过；三次反向检查各命中预期用例。受影响的 20 个 Java 测试类 241 项 0 失败。隔离链路回归：时间线 267 项 0 失败，界面回放 71 项 0 失败，真实链路入口探测 260 项 0 失败，端到端链路检查 144 项 0 失败，Python 全量 804 通过、20 跳过。

## 工作区与基线

- 任务 ID 和相对批次路径：`2026-12-13-001-crypto-trade-lifecycle`，`pir/2026-12-13-001-crypto-trade-lifecycle/`
- 本地任务根目录：`/root/workspace/projects/trade-pulse`
- 提示词基线版本：`be198625602b82572dfd27949afd4f08a233f338`（分支 `features/261213-trend-smc-full-chain`，上游 `origin` 同名分支）
- 当前版本：`be198625602b82572dfd27949afd4f08a233f338`（未提交，暂存区为空；主会话接手时用 `git ls-remote` 核对远端分支指向同一提交）
- 已有未提交文件：三个未跟踪截图目录（排除）；外部改动 `runtime/python/tradepulse_runtime/chart_compute.py`（`3625d1854029fc42…`，本轮未触碰）；第 1–9 轮留下的 36 份归属文件，接手时与第 9 轮报告的摘要逐份一致，其中 4 份本轮续改（主代码 2 个、文档 2 份），32 份本轮未改。评审者依赖的三个测试类逐字节未动：`TradePlanOpeningGuardApiTest.java`（第 7 轮并发脚本从它截取文本）、`TradeTaskOpeningInterleaveApiTest.java`（第 8 轮冻结脚本把探针追加到它的副本末尾）、`TradeTaskFreezeMembershipInterleaveApiTest.java`（第 9 轮恢复脚本把三个探针追加到它的副本末尾）。
- 不属于本任务、在本轮进行中出现的改动：2026-12-16 18:47:28–33 工作区新增 3 处未提交改动——`runtime/python/scripts/import_binance_swap_data.py`（删 2 行）、`runtime/python/scripts/import_cn_stock_data.py`（删 5 行）、新文件 `tradepulse-bootstrap/src/main/resources/db/migration/V63__drop_redundant_lookup_indexes.sql`，内容都是去掉 `idx_candles_lookup` 等冗余索引。本轮的子智能体和主会话都没有碰过这些文件（证据与构建脚本里没有对它们的引用），已原样保留，不纳入下表，也不在部署 jar 里（jar 打包于 15:21）。未提交项因此从接手时的 41 条变为 45 条（另 1 条是本轮新增的测试类）。
- 本任务负责的修改文件：下表 37 个。本轮新增 1 个（Java 测试），续改 4 个已有文件（主代码 2 个、文档 2 份），其余 32 个本轮未改。本轮证据全部位于 `iterations/010/evidence/`。
- 生成的 PIR 文档：`iterations/010/implementation-report.md`（本文件）、`iterations/010/evidence/`（72 个文件）、`state.yaml`；`iterations/010/repair-prompt.md` 由 A 生成。

## 修改文件

| 相对路径 | 修改归属及内容 | 未提交文件 SHA-256 或 DELETED |
|---|---|---|
| `tradepulse-bootstrap/src/main/java/com/tradepulse/position/service/TradePlanOpeningGuard.java` | 第 7 轮新增，第 8 轮续改（66 行增至 76 行）：注入 `TradeTaskLock`，查到交易后、读取状态之前先锁定交易行并刷新为库里最新状态（第 44–50 行）；行已被删除时返回「关联交易不存在，未执行计划」；第 9、10 轮未改 | `bd7b2eed4d6c2234948b3e5e737ab14708b1cf367282d2c783c596833c56cbcc` |
| `tradepulse-bootstrap/src/main/java/com/tradepulse/position/service/PositionPlanService.java` | 第 7 轮；第 8–10 轮未改（守卫调用点不变：`doExecute` 第 282–287 行，`autoExecute` 开仓分支第 655–659 行，都早于对本计划行的写入） | `56c05df9d7b1c634c30802a5b2c4ea22a3374ccbb204c9446584473c47ba51ed` |
| `tradepulse-bootstrap/src/main/java/com/tradepulse/position/service/PositionPlanReconciler.java` | 第 7 轮；第 8–10 轮未改 | `5d126b574e847997f1670dd25fce2cbd59af46441bff795183db2641a3d2f144` |
| `tradepulse-bootstrap/src/main/java/com/tradepulse/trade/service/TradeTaskDiagnosisService.java` | 第 7 轮；第 8–10 轮未改 | `b4a39c2470e2cab792ed2479ef6d5e139a4dcfe27559b90327108fd315b7a6cc` |
| `tradepulse-bootstrap/src/main/java/com/tradepulse/trade/service/TradeTaskLock.java` | 第 8 轮新增（30 行）；第 10 轮续改（27 增 3 删，现 55 行）：`lock(TradeTask)` 改为允许行不存在的原生加锁查询 `select id from trade_tasks where id = :id for no key update`（与原先 `PESSIMISTIC_WRITE` 在 PostgreSQL 上同强度），结果为空时由本类抛 `EntityNotFoundException`，不再对可能已消失的实体做 `refresh(task, PESSIMISTIC_WRITE)`（那条路径经 Hibernate 异常转换会把事务标成只能回滚）；行存在时已持有行锁，再 `refresh(task)` 刷新为最新已提交状态（第 43–53 行）；方法签名与 6 处调用点不变 | `6e78d8d96b50f562d49983644a062005f2091cf32d1fe619168ddf927d3bc093` |
| `tradepulse-bootstrap/src/main/java/com/tradepulse/trade/service/AccountMembershipLock.java` | 第 9 轮新增（39 行）：账户成员协调锁。`lock(accountId)` 执行 `pg_advisory_xact_lock(命名空间 + accountId)`，事务结束时自动释放；`refresh(Account)` 把账户实体刷新为最新已提交状态；第 10 轮未改 | `4da60980c57d3e4377fc614e941f8cb93c633d826c06bc4ccfcefe671cc8f2f8` |
| `tradepulse-bootstrap/src/main/java/com/tradepulse/trade/service/TradeTaskService.java` | 第 8 轮（12 增）；第 9 轮续改（5 增）；第 10 轮续改（87 增 13 删）：`doEnable` 增加参数 `resumeOnlyIfReason` 并返回 `Optional`，批量恢复在账户咨询锁、交易行锁内并刷新账户后复核「仍开启且暂停原因等于请求原因」，不满足返回空（第 373–401 行）；`resumeByReason` 对失效候选不计成功、不记失败、不写日志，选取后被删除的候选同样跳过（第 742–792 行）；`importSubscription` 取账户咨询锁（本事务第一把锁）、刷新账户、复核是否已导入，账户冻结时导入为暂停并追加 SUSPENDED 日志（第 810–927 行） | `31d416c001e066851fc24a1fcaaaeb82e0779e4d707214163fb7415a8c2770f6` |
| `tradepulse-bootstrap/src/main/java/com/tradepulse/account/service/AccountManagementService.java` | 第 8 轮（15 增 4 删）；第 9 轮续改（26 增 4 删）：`freeze` 取账户协调锁后刷新账户并复核「已冻结」（第 350–352 行）；清单查询后逐行加锁，遇到并发删除的行跳过（第 370 行）；锁后按最新 `enabled` 过滤暂停名单（第 374–377 行），`suspendTradesOnFreeze` 改为接收过滤后的清单（第 420 行）；第 10 轮未改（冻结里跳过已删除交易的 catch 保持原样，修复落在 `TradeTaskLock`） | `85120255196ac2a4173c030507e410a5715d8f4ed54a136dc6e3bb47dd498bd7` |
| `tradepulse-bootstrap/src/test/java/com/tradepulse/trade/TradePlanOpeningGuardApiTest.java` | 第 7 轮新增（830 行，12 个用例）；第 8–10 轮逐字节未改（评审者的并发脚本从它截取两段文本） | `b3e6eb2333a85b800b57a57f76f989927d5028864d1081ecd79a8a25af0c7b56` |
| `tradepulse-bootstrap/src/test/java/com/tradepulse/trade/TradeTaskOpeningInterleaveApiTest.java` | 第 8 轮新增（965 行，7 个交错场景）：真实 MockMvc 加 Testcontainers，两个线程各自一个事务；用「守卫后暂停」「守卫前暂停」两种探针覆盖执行对关闭、执行对冻结（手动与自动）、关闭与开启交错、执行对编辑；第 9、10 轮逐字节未改（评审者的冻结脚本把探针追加到它的副本末尾，并自己声明一个 `TradeTaskLock` 的 spy） | `7b8e3e8afe203ecdb6e38e8b99d8b4420d225c64ec48f538fbcf21545220d1c0` |
| `tradepulse-bootstrap/src/test/java/com/tradepulse/trade/TradeTaskFreezeMembershipInterleaveApiTest.java` | 第 9 轮新增（1041 行，7 个双线程场景 R9a–R9g）：真实 MockMvc 加 Testcontainers；覆盖开启先完成、冻结先完成、新建交易再开启、关闭先完成、冻结先完成对关闭、跨账户不受影响、并发重复冻结；第 10 轮逐字节未改（评审者的恢复脚本 `review-resume-membership.py` 把三个探针追加到它的副本末尾） | `8f7dc2082e830826b363a881b48c22a3617907a1906a48248d0b9a777b358b4b` |
| `tradepulse-bootstrap/src/test/java/com/tradepulse/trade/TradeTaskImportResumeRemovalInterleaveApiTest.java` | 第 10 轮新增（1723 行，17 个用例 r10a–r10r）：真实 MockMvc 加 Testcontainers；覆盖冻结期间的存量导入（串行、导入先提交、冻结先提交、导入持锁时冻结等待、并发首次导入、正常账户）、批量恢复候选失效（选取后关闭、恢复先完成、同批其余候选、重复恢复、用户主动开启、冻结中拒绝、候选被删除）、冻结与删除并发（选取后删除、删一留一、删除持行锁时冻结等待、其他账户不受影响） | `1e4ad1bec535828e22bd5d1afae33c17e8d48ec37a1b45e03b3c2513f326f15f` |
| `tradepulse-bootstrap/src/test/java/com/tradepulse/position/service/PositionPlanReconcilerTest.java` | 第 7 轮，13 个用例；第 8–10 轮未改 | `8057ad05ed13fd7589de81d70944efae1773cc3cc0889e0213e52b2dbce52fb7` |
| `tradepulse-bootstrap/src/test/java/com/tradepulse/position/service/PositionPlanServiceTest.java` | 第 7 轮，30 个用例；第 8–10 轮未改 | `2ef656c92f88806109ad70e75a939f07ae3950343486aea19170d432007175f0` |
| `tradepulse-bootstrap/src/test/java/com/tradepulse/trade/service/TradeTaskDiagnosisServiceTest.java` | 第 7 轮，7 个用例；第 8–10 轮未改 | `61f7cec2667de8b9755062ab5a0dfcf68208a2c9a08e8090d85f215086fe3320` |
| `apps/web/src/features/position/shadowLabels.ts` | 第 8 轮（38 增 2 删）：新增 `shadowHoldReason`（只对 `reason=MANUAL` 按原因明细里的「账户已冻结」「交易未开启或已暂停」判断，第 34–42 行）、`shadowReasonLabel`（第 45–53 行）和两组中英文短标签（第 20–27 行）；第 9、10 轮未改 | `f80ae89dfa07b644e1dc927d02f3aa53deb565f66bdeb88929df9b068cebe2bc` |
| `apps/web/src/features/trades/components/TradeDetail.tsx` | 第 8 轮（6 增 2 删）：「最近拦截」首行改用 `shadowReasonLabel(reason, reasonDetail, lang)`（第 578 行）；第 9、10 轮未改 | `7c3aaeacf2757983022c99449e8f097bccac54afcc5294d8cc9ea97ea5b931bc` |
| `apps/web/src/features/position/components/ShadowOrdersPanel.tsx` | 第 8 轮（2 增 2 删）：影子订单表的原因列改用同一个函数（第 129 行）；第 9、10 轮未改 | `6e08e1fec81c12b9537c3ad210d51415342dbf3d8b69076e98c42bc56ac0280c` |
| `apps/web/tests/shadowReasonLabel.test.ts` | 第 8 轮新增（68 行，6 个用例）：冻结、交易未开启或已暂停、真实人工等待、其他枚举原因不受关键词影响、未知原因回退、标签中英文非空；第 9、10 轮未改 | `68fa26781a2c81e42791a94ec17920eeaf04cac5e27056c342a0445c86a9f6df` |
| `docs/superpowers/specs/2026-11-29-strategy-alert-position-risk-design.md` | 第 7、8、9 轮；第 10 轮续改：§6.4 第 272 行末尾追加「入口全覆盖与候选失效（第 10 轮）」，写明进入开启状态的 5 个入口及协调方式、冻结期间首次导入为暂停、批量恢复的锁内资格复核、行锁改为允许行不存在的加锁查询及原因 | `6265fee1fe4b39b907a87d9e05b903666438cc9686d22c9019143dca272f2615` |
| `docs/superpowers/api/2026-11-29-strategy-alert-position-risk-api.md` | 第 7、8、9 轮；第 10 轮续改：第 116 行末尾追加「入口与候选语义（第 10 轮）」，写明冻结期间导入为暂停且列表可能短暂等待、`resume-by-reason` 的 `resumed` 计数语义、冻结与删除并发时冻结正常提交并跳过 | `5307264cedb683891c5c62d45544333f771f0d09905954bc71c4508f82138c3e` |
| `tradepulse-bootstrap/src/main/java/com/tradepulse/position/service/SignalPlanPoller.java` | 第 2、3 轮；第 8–10 轮未改 | `c9e788ec147376a34e533fa9ea65be159042557de7b7dfb8db2f3821533dd0d6` |
| `tradepulse-bootstrap/src/main/java/com/tradepulse/trade/repo/TradeTaskLogRepository.java` | 第 2 轮；第 8–10 轮未改 | `c97689ace7885624a59c6061b16b0fd1d6022eb450aec2369492e803daa9fdf8` |
| `tradepulse-bootstrap/src/test/java/com/tradepulse/position/service/SignalPlanPollerTest.java` | 第 2、3 轮；第 8–10 轮未改 | `a9da26a1f03138a70a2193a4446288871c35a40313e5e5f4cddaa60c4c32b86e` |
| `tradepulse-bootstrap/src/test/java/com/tradepulse/position/service/SignalPlanPollerTradeBoundaryTest.java` | 第 2、3 轮，9 用例；第 8–10 轮未改 | `625f215a90bc058649d140841ed4f87c00f6059bd85242eb13f582556b399487` |
| `tradepulse-bootstrap/scripts/create_runtime_sandbox_role.sql` | 第 1、2 轮；第 8–10 轮未改 | `ac6c90f3a988c091b6fcb7b9cdf0cc27bd6086d4964e6f4cb86af74d166c0db8` |
| `tradepulse-bootstrap/src/main/resources/application.yml` | 第 2 轮注释；第 8–10 轮未改 | `614d2a5ba678f85063f26401f6eeb0cad8a196de4e3c4385252e56abe5feee0d` |
| `runtime/python/tradepulse_runtime/strategy_runner/app.py` | 第 2、4、5 轮；第 8–10 轮未改 | `269b691eae447e917e5bec8e9ccfceb00f976053f80a32903533496b7d029688` |
| `runtime/python/tradepulse_runtime/strategy_runner/engine.py` | 第 1–3 轮；第 8–10 轮未改 | `78e8373e3fba736037ce9585339bc80b21736a5de6581ef513e11fa83cf83acb` |
| `runtime/python/tradepulse_runtime/strategy_runner/executor.py` | 第 2、3 轮；第 8–10 轮未改 | `7ffc430abc2b0d5ae48e27b341b1529cd3008b8922b0b68b63bbad0eca494506` |
| `runtime/python/tradepulse_runtime/strategy_runner/db.py` | 第 1 轮；第 8–10 轮未改 | `8424e4654e012c20aab335295a863675eda552b9a37c6ab9188757766a37398a` |
| `runtime/python/tests/test_strategy_runner_indicator_ctx.py` | 第 1、2 轮；第 8–10 轮未改 | `37c3d482318d3e63e2ea55f95f158390680701e238aa25cd01ad79c5e78f3c2a` |
| `runtime/python/tests/test_strategy_runner_event_order.py` | 第 2、3 轮，15 用例；第 8–10 轮未改 | `b15c5c78c246f74814d986ba1187f83e01f622bb8c4e2d7fb3eb5f67af1589dc` |
| `runtime/python/tests/test_strategy_runner_role_sql.py` | 第 2 轮；第 8–10 轮未改 | `f5a86cf929725c18bf680613f9dd022d6eb04ceeaf91555ea55eddd9f5c8e2ff` |
| `runtime/python/tests/test_strategy_runner_sweep.py` | 第 4、5 轮，29 用例；第 8–10 轮未改 | `ddc7238f61e521f43ec618332a3afc18fcae92f670bdab3139e5462e73b25b56` |
| `scripts/e2e/paper_lifecycle_env.sh` | 第 2、3、4 轮；第 8–10 轮未改，仅作为隔离进程归属启停与状态查询的入口 | `e08122120e2726bb122d7e614cd72e490b1ba35a1d14569e2572a1fbad68780d` |
| `scripts/e2e/paper_lifecycle_check.py` | 第 2、3 轮；第 8–10 轮未改，仅作为 AC-1、AC-3 回归入口复跑 | `128ba15d9542f656335982277b6c2a3fe0cb53d54f19e4d6affebbc25202e0bc` |

上表 37 行的摘要由命令生成并原样粘贴，送审前再次生成比对。本轮改动的 4 个已有文件和 1 个新增文件与 `evidence/r10-1-diff.patch` 一致（用 `git apply --check -R` 只读校验通过）。`AccountManagementService.java`、`AccountMembershipLock.java` 本轮未改：冻结里跳过已删除交易的 catch、账户咨询锁都保持原样，三项修复落在 `TradeTaskLock` 与 `TradeTaskService` 两个文件里。

本轮证据（`iterations/010/evidence/`，SHA-256 前 16 位）：

- 接手核验与修复前对照：`r10-0-diagnosis.md` d59bf43e5e97f5d4、`r10-0-enable-entries-grep.txt` c1bad799fd7d9d97、`r10-0-hibernate-javap.txt` b6a38887aae369cb、`r10-0-main-takeover.txt` 2f0cf357fcb234fc、`r10-0-review-resume-membership-before.txt` 52b71c156853ac61、`r10-0-rollback-only-diagnostic-attempt-1.txt` cdb5d87d9f07c42e、`r10-0-rollback-only-diagnostic-attempt-2.txt` 25dfe570fd4658a1、`r10-0-rollback-only-diagnostic-attempt-3.txt` e5320b9b3d06b6bc、`r10-0-rollback-only-diagnostic-attempt-4.txt` 36a7f56277b55102、`r10-0-rollback-only-diagnostic.txt` 009df2a7e4152e40
- 修复与 Java 测试（实施子智能体）：`r10-1-diff.patch` b271f0ee1317cd8b、`r10-1-fix-notes.md` e1628ce14d3739d1、`r10-1-jar-build.txt` 9ea021822612c622、`r10-1-java-focused-console.txt` 0e351cf6a9d29445、`r10-1-java-focused.txt` a2be9b5f7cd5422b、`r10-1-mutation-check.txt` 87f3aa1d5b8f4b91、`r10-1-review-regression-scripts.txt` e8570c7cd1fe5ac3、`r10-1-review-resume-membership-after.txt` 5df489c844e55c43、`r10-1-rollback-only-diagnostic-after.txt` f0773688c089e61e
- 主会话 Java 验收：`r10-1-main-jar-identity.txt` 449fe356fa074a01、`r10-1-main-java-focused-current-workspace.txt` d299212decdd057c、`r10-1-main-java-focused.txt` 2006a65088ce2e9e、`r10-1-main-java-margin-contract.txt` 0060812584e340e1、`r10-1-main-java-supplementary.txt` 18dcbc2875314f75、`r10-1-main-mutation-check.txt` 769b671c14039b3c、`r10-1-main-review-freeze-membership-rerun.txt` 2adb1949ec3a78c5、`r10-1-main-review-interleave-rerun.txt` 76cb3019ef9ad1b1、`r10-1-main-review-resume-membership-rerun.txt` e2994735effba522、`r10-1-main-rollback-only-diagnostic.txt` 5d05225add808f6b
- 隔离环境部署：`r10-1-java-log-before-restart.txt` 7f852d31b309533b、`r10-1-restart-java.sh` 8e5b352f8e7c8301、`r10-1-restart-java.txt` ec1bc8d73720a613、`r10-1-stack-status-after.txt` f43614f3c758a29a、`r10-1-stack-status-before.txt` 7011b9e4a9cb25e0
- 时间线：`r10-1-execution-log-before-stop.txt` 1e3dfe4b1f24df65、`r10-1-smoke-console.txt` 09f997ef82afbd14、`r10-1-smoke-wrapper.txt` 09f997ef82afbd14、`r10-1-smoke.txt` 893dd4b48b115601、`r10-1-timeline-start.txt` 393f330c415c9f24、`r10-1-trade-control-20261216T073837Z.json` 7a80006bb17a3d2d、`r10-1-trade-control-wrapper.txt` b7201419745038fb、`r10-1-trade-control.py` 13d069c3eb56ff41、`r10-1-trade-control.sh` 4a3e4195849a45f5、`r10-1-trade-control.txt` c03143b21dd2a251
- 页面回放：`r10-1-review-ui-after.py` 8eba9ea9689ce4ba、`r10-1-review-ui-after.txt` 5bff3143e3c1dfb3
- 真实链路入口探测：`r10-1-entry-probe-console.txt` 64d4d9bb8593c378、`r10-1-entry-probe-execution-log-before-stop.txt` ef1774d65c3248a9、`r10-1-entry-probe-residual-secret-scan.txt` 964cdc65764d5f5e、`r10-1-entry-probe.py` 0cbff6558ef17fb3、`r10-1-entry-probe.sh` d4228dbc6d74ad31、`r10-1-entry-probe.txt` 7b3007bf91c405db
- 回归：`r10-1-db-after-regress-attempt-1.txt` af46f7735228c5ca、`r10-1-db-after-regress.txt` f78ca8ca54204a56、`r10-1-python-full.txt` a30f4b5c59182667、`r10-1-real-chain/paper_lifecycle_20261216T114950Z-attempt-1.json` 9e6464b4ab4543fc、`r10-1-real-chain/paper_lifecycle_20261216T115745Z.json` 4620c3af402bdeb3、`r10-1-real-chain-console-attempt-1.txt` 9b03b4d9e90fcf29、`r10-1-real-chain-console.txt` a33ab82b9e46415f、`r10-1-regress-attempt-1.txt` 5a4e091afa8b23b3、`r10-1-regress-console-attempt-1.txt` e3b0c44298fc1c14、`r10-1-regress-console.txt` e3b0c44298fc1c14、`r10-1-regress.txt` 5cea10e9a498a38b、`r10-1-trade-tasks-after.txt` 2a8f20f70955340e
- 主会话终态验收：`r10-1-db-final-state.txt` 2f5d6773e5810efb、`r10-1-main-rerun.txt` 3072ed1b4615a30b、`r10-1-main-review-control-rerun.txt` 6794059e0191c7db、`r10-1-main-review-flow-rerun.txt` 2bc4f9971cdfb36c、`r10-1-main-review-ui-rerun.txt` ec8d00a309dd7f83、`r10-1-pir-check.txt` 940dcf6cd3bc86ad、`r10-1-process-check.txt` 8b6180a427d8102a
- 凭据扫描：`r10-1-secret-scan.txt`。本报告和 `state.yaml` 写完后扫描会再跑一次以覆盖它们，所以这里不列它的摘要。

## 关键决策

- **按「写入开启状态的全部入口」逐个对照，而不是只补评审者举出的那一条。** 主代码里写 `enabled=true` 的只有两处：`doEnable`（到达它的入口有 4 个：单笔开启、批量开启、定时开启、按原因批量恢复）和存量导入 `importSubscription`（只由列表接口的懒迁移到达）。清单和 grep 原始输出记在 `evidence/r10-0-diagnosis.md` 第 1 节与 `evidence/r10-0-enable-entries-grep.txt`。前 4 个入口在第 9 轮已经走账户咨询锁，本轮只给批量恢复补锁内复核；导入是唯一没有协调的入口。
- **冻结期间的首次导入「导入为暂停」，不跳过导入也不让列表失败。** 导入由 `GET /api/v1/trade-tasks` 触发，列表不能因为账户冻结而报错；存量订阅本来就绑着账户和资金桶在运行，直接丢弃它的执行配置不合理。所以交易照常创建并继承 `enabled=true`，同时写 `suspendedReason=ACCOUNT_FROZEN`，日志先记 `IMPORTED` 再记一条 `SUSPENDED`，订阅、执行模式、资金桶、金额都不动。这与「开启先提交、冻结随后联动暂停」的交易终态完全一致，解冻后同样要显式恢复。导入取账户咨询锁的位置在解析出账户之后、写任何数据之前，锁前只有普通 SELECT，咨询锁仍是本事务的第一把锁；取锁并刷新账户后复核「是否已导入」，两个列表请求并发首次导入因此幂等。
- **批量恢复的资格复核放在行锁内，并区分用户主动开启。** 复核条件是「仍开启且暂停原因等于请求原因」，在 `tradeTaskLock.lock`（锁行并刷新）和账户刷新之后执行。过期候选返回空，由 `resumeByReason` 跳过。单笔 `enable`、`enable-batch`、定时开启传 `null`，不做复核：用户主动开启按最新状态处理，关闭后再开启是用户的本意。
- **行锁用「允许结果为空的原生加锁查询」，异常由锁类自己抛。** 机制：`DefaultRefreshEventListener` 对缺失的行抛 `UnresolvableObjectException`，`SessionImpl.fireRefresh` 交给 `ExceptionConverterImpl.convert(HibernateException, LockOptions)`，后者转成 `EntityNotFoundException` 时调用 `rollbackIfNecessary`，`EntityNotFoundException` 不在非回滚白名单内，于是 `session.markForRollbackOnly()`；Spring 提交时读到 `EntityTransaction.getRollbackOnly()==true`，抛 `UnexpectedRollbackException`。一次性诊断用例直接证明了这一点（修复前 `refresh(task, PESSIMISTIC_WRITE)` 后两个只回滚读数都是 `true`，新的 `lock` 是 `false`）。新实现先用 `select id from trade_tasks where id = :id for no key update` 确认行存在——`for no key update` 正是 Hibernate 7.4 的 `PostgreSQLDialect` 给 `PESSIMISTIC_WRITE` 用的子句，锁强度不变；行存在时本事务已持有行锁，再 `refresh(task)` 就不会再遇到行消失。保持 `public void lock(TradeTask)` 和 6 处调用点不变，是为了让评审者两份脚本里停在 `taskLock.lock` 上的探针继续有效；冻结和开仓守卫里现有的 `catch (EntityNotFoundException)` 不用改就能正常提交。
- **新用例继续放在新的测试类里。** 评审者的 `review-resume-membership.py` 把三个探针追加到 `TradeTaskFreezeMembershipInterleaveApiTest` 的副本末尾，并使用它的夹具和 `taskLock` spy；本轮不改这个类，新类 `TradeTaskImportResumeRemovalInterleaveApiTest` 复制所需夹具，用 `AccountMembershipLock` 和 `TradeTaskLock` 两个 spy 配合闩锁控制时序，所有并发用例都断言「进入锁调用且至少 1 秒未返回」。

## 本轮必达结果自验

修复前对照：改任何源码之前在仓库根运行评审者脚本，退出码 1，`Tests run: 10, Failures: 2, Errors: 1`，输出 `REVIEW imported=IMPORTED account=FROZEN enabled=true pause=null mode=AUTO`、`REVIEW imported without resume status=RUNNING events=[IMPORTED] orders=[NEW]`、`REVIEW batch=200 resumed=1 enabled=true pause=null sub=ACTIVE mode=AUTO logs=[ENABLED, DISABLED, SUSPENDED, ENABLED, CREATED]`、`REVIEW after disable and pending batch resume orders=[NEW]`、`REVIEW delete=true account=ACTIVE` 与 `UnexpectedRollbackException`，与第 9 轮评审输出逐字一致。三个问题各自的「选取、锁前、锁后、提交、独立读回」分析和 `tradeTaskLock.lock` 全部调用方在行消失时的提交结果，记在 `evidence/r10-0-diagnosis.md`；Hibernate 字节码存证在 `evidence/r10-0-hibernate-javap.txt`。

隔离环境部署：隔离 Java 由 pid 3103140（第 9 轮 jar）换为 pid 3279248，命令行是 `/tmp/pir-r10-build` 下的 jar，SHA-256 `01cdd562…`，健康检查 UP；runtime、runner 与外部进程在重启前后一致（`evidence/r10-1-restart-java.txt`）。

| 本轮必达项 / 批次 AC | 验证入口、输入与命令 | 预期与实测结果 | 判定 | 证据位置 |
|---|---|---|---|---|
| R10-1 / F-10 / AC-4 冻结前、冻结中及并发首次导入都遵守暂停与显式恢复 | 评审者脚本 `review-resume-membership.py` 修复前后各一次（原样不改）；新测试类 `r10a`–`r10f`；反向检查 A；真实链路入口探测 L1–L4 | 评审者脚本修复后输出 `REVIEW imported=IMPORTED account=FROZEN enabled=true pause=ACCOUNT_FROZEN mode=AUTO`、`REVIEW imported without resume status=PAUSED events=[SUSPENDED, IMPORTED] orders=[]`。新测试类：r10a 冻结后首次导入为 PAUSED、原因 ACCOUNT_FROZEN、订阅 ACTIVE、模式 AUTO、金额 1000、挂在原资金桶，日志 `IMPORTED, SUSPENDED`；解冻未恢复时送新鲜信号并真实轮询，订单、成交、持仓都是 0，现金 10000；显式恢复 `resumed=1`、RUNNING、追加 RESUMED；再送新鲜信号出现订单；重复列表仍是 1 项。r10b 导入先提交为 RUNNING，冻结随后把它暂停并记 SUSPENDED。r10c 冻结先提交，导入在账户咨询锁上等待后导入为暂停。r10d 导入持有咨询锁时冻结至少 1 秒未返回且已进入咨询锁调用，导入提交后冻结 200 并暂停该交易。r10e 两个并发首次导入都返回 200，只有 1 个交易、1 条 IMPORTED 日志。r10f 正常账户导入为 RUNNING，新鲜信号出单。反向检查：去掉导入里取锁后的账户刷新，r10c 失败（导入读到旧的账户状态，暂停原因为空）。真实链路：L1 串行复现评审者的顺序，冻结下导入为暂停，解冻后新鲜信号只留下带拦截说明的 DRAFT 计划，恢复后新鲜信号成交 1 笔；L2 导入先行再冻结，同样恢复后成交；L3、L4 并发各出现一种先后（L3 冻结先、L4 导入先），终态都是暂停，恢复后成交 | PASS | `evidence/r10-0-review-resume-membership-before.txt`；`evidence/r10-1-main-review-resume-membership-rerun.txt`；`evidence/r10-1-main-java-focused.txt`；`evidence/r10-1-main-mutation-check.txt`；`evidence/r10-1-entry-probe.txt` |
| R10-2 / F-11 / AC-4 已失效的批量恢复候选不得重新开启 | 同一评审者脚本；新测试类 `r10g`–`r10m`；反向检查 B；真实链路入口探测 R1–R4 | 评审者脚本修复后输出 `REVIEW batch=200 resumed=0 enabled=false pause=null sub=PAUSED mode=MANUAL logs=[DISABLED, SUSPENDED, ENABLED, CREATED]`、`REVIEW after disable and pending batch resume orders=[]`。新测试类：r10g 选取后关闭，恢复返回 `resumed=0`、`failed` 空，交易保持关闭、原因空、订阅 PAUSED、模式 MANUAL，日志 `CREATED, ENABLED, SUSPENDED, DISABLED`，新鲜信号零订单。r10h 恢复先取得行锁，关闭至少 1 秒未返回且已进入锁调用；恢复 `resumed=1` 后关闭 200，终态关闭，日志 … RESUMED, DISABLED。r10i 同批两个候选，关闭其中一个后放行，`resumed=1`、`failed` 空，另一个正常恢复。r10j 重复恢复第一次 1、第二次 0，RESUMED 日志只有 1 条。r10k 单笔主动开启 200、记 RESUMED；关闭后再开启 200、记 ENABLED。r10l 账户仍冻结时恢复，`resumed=0`，失败项含 ACCOUNT_FROZEN。r10m 选取后候选被删除，`resumed=0`、`failed` 空、无异常。旧信号拦截由 `TradePlanOpeningGuardApiTest` 12 项和时间线「恢复后旧计划 409」复验。反向检查：去掉锁内资格复核，r10g、r10i 失败（过期候选被重新开启）。真实链路：R1 关闭先于恢复提交，`resumed=0`、`failed=[]`，终态关闭；R2 同批 A 恢复、B 被跳过，`resumed=1`；R3 重复恢复 1 → 0；R4 冻结未解冻时被拒（失败项 ACCOUNT_FROZEN），解冻后恢复并成交 | PASS | `evidence/r10-1-main-review-resume-membership-rerun.txt`；`evidence/r10-1-main-java-focused.txt`；`evidence/r10-1-main-mutation-check.txt`；`evidence/r10-1-entry-probe.txt` |
| R10-3 / F-12 / AC-4 冻结选中交易后并发删除，冻结仍成功提交 | 同一评审者脚本；新测试类 `r10n`、`r10p`、`r10q`、`r10r`；反向检查 C；一次性只回滚诊断；真实链路入口探测 D1–D4 | 评审者脚本修复后输出 `REVIEW freeze=200 account=FROZEN exception=null`。新测试类：r10n 冻结选取后交易被关闭并删除，冻结 200、无异常，新事务读回账户 FROZEN，审计不含「暂停交易」；r10r 账户下另有带 NEW 挂单的交易 B，冻结跳过被删的 A，B 变为 ACCOUNT_FROZEN 并记 SUSPENDED，挂单 CANCELLED，审计「暂停交易 1 个」；r10p 删除先持有行锁，冻结在行锁上至少 1 秒未返回且已进入锁调用，删除 204 后冻结 200；r10q 另一账户 X 的挂单仍是 NEW、账户 ACTIVE、交易未改动。一次性诊断：对已删除的行，`refresh(task, PESSIMISTIC_WRITE)` 之后 Spring 与 Hibernate 的只回滚读数都是 true，新的 `lock` 是 false。反向检查：改回原实现，r10n、r10p、r10q、r10r 报 `UnexpectedRollbackException`，r10m 失败。真实链路：D1–D4 删除与冻结并发，四轮都是删除 204、冻结 200，新请求读回账户 FROZEN；D3、D4 的 B 暂停、挂单撤销、审计「暂停交易 1 个」；探测时间窗内 java.log 与 execution.log 没有 5xx、死锁、锁超时、`UnexpectedRollbackException` 或 rollback-only 文本 | PASS | `evidence/r10-1-main-review-resume-membership-rerun.txt`；`evidence/r10-1-main-java-focused.txt`；`evidence/r10-1-main-mutation-check.txt`；`evidence/r10-1-main-rollback-only-diagnostic.txt`；`evidence/r10-1-entry-probe.txt` |
| 复验 R9-1（第 9 轮的冻结与启停交错） | 第 9 轮新测试类 7 个用例；第 8 轮评审脚本 `review-freeze-membership.py` | `TradeTaskFreezeMembershipInterleaveApiTest` 7 项通过（R9a–R9g：冻结先行返回 ACCOUNT_FROZEN、开启先行联动暂停且恢复前零单、关闭无误暂停、跨账户挂单保留、重复冻结 409）。第 8 轮 `review-freeze-membership.py` 退出码 1，仍是第 9 轮已确认的预期：输出 `REVIEW switch waiting`，首例冻结提交后开启得到 422、原脚本对开启成功的 200 断言报错（`Tests run: 9, Failures: 0, Errors: 1`）；第二例 `REVIEW frozen: enabled=false pause=null`、`REVIEW unfrozen without resume: enabled=false pause=null` 通过 | PASS | `evidence/r10-1-main-java-focused.txt`；`evidence/r10-1-main-review-freeze-membership-rerun.txt` |
| 复验 F-07（已关闭） | 第 7 轮评审脚本 `review-interleave.py`；第 8 轮的 7 个交错用例；时间线 | `review-interleave.py` 退出码 0：`REVIEW disable waiting for execution`、`REVIEW execute HTTP=200 final enabled=false orders=[CANCELLED]`，拒单重试 409；`TradeTaskOpeningInterleaveApiTest` 7 项通过。时间线：T3（任务 163）关闭撤销 1 笔 NEW 挂单，对应计划 98 变为 REJECTED；重新开启后对终态计划 execute、auto-execute 仍 409；恢复后旧计划 execute 返回 409「信号早于交易本次生效时间」 | PASS | `evidence/r10-1-main-review-interleave-rerun.txt`；`evidence/r10-1-trade-control.txt` |
| 复验 F-08（已关闭） | 第 6 轮评审控制工具；时间线；隔离库只读复核 | 7 个串行场景全部 http=409：disabled、reopened 两个场景订单为 [CANCELLED]，其余 5 个没有订单。时间线：T3 关闭撤销的挂单对应计划变为 REJECTED 并写「订单已撤销…不会补单」；隔离库里指向已撤销订单的 6 份计划（19、27、36、46、80、98）全部是 REJECTED，全库 NEW 订单 0 笔 | PASS | `evidence/r10-1-main-review-control-rerun.txt`；`evidence/r10-1-trade-control.txt`；`evidence/r10-1-db-final-state.txt` |
| 复验 F-09（已关闭） | 第 7 轮评审脚本 `review-flow.py`；用本轮新响应的界面回放；Web 单元测试 | 新响应的界面回放 5 个场景 71 项 0 失败（与第 9 轮同一脚本，归一化后差异 0 行，只改了读取的结果文件名和临时目录前缀；主会话复跑结果相同）：T1 真实人工等待显示「等待人工确认」，T2 冻结期与解冻待恢复显示「账户冻结」，恢复运行后历史原因仍正确，T3 关闭后显示「交易未开启」；切换按钮点击触发回调，「运行日志」页签渲染出冻结暂停和恢复的日志行。Web 128 项 0 失败，TypeScript 检查通过（前端本轮未改） | PASS | `evidence/r10-1-main-review-flow-rerun.txt`；`evidence/r10-1-review-ui-after.txt`；`evidence/r10-1-main-review-ui-rerun.txt`；`evidence/r10-1-main-rerun.txt` |
| 回归 R6-1 至 R6-3（人工确认、冻结与显式恢复、关闭再开启） | 第 9 轮时间线复制为本轮脚本，断言不变。把轮次名归一化后与第 9 轮脚本 `diff` 为 0 行（`evidence/r10-1-timeline-start.txt`） | 全量 267 项 0 失败（主会话独立解析结果 JSON：267 项全部通过），冒烟 59 项 0 失败。脚本与第 9 轮逐行等价，只换了轮次名、输出文件名和对象前缀；第 8 轮新增的 43 项断言在本轮改标为 R10，全部通过：冻结期、解冻待恢复、恢复运行后三个时点的「最近拦截」与影子订单列表，冻结期 execute 与解冻后 auto-execute 返回 409，关闭后计划变为 REJECTED，重新开启后终态计划仍 409，恢复后旧计划 409。人工确认（R6-1）30 项、冻结与显式恢复（R6-2）29 项、关闭再开启（R6-3）45 项照常通过 | PASS | `evidence/r10-1-trade-control.txt`、`evidence/r10-1-trade-control-20261216T073837Z.json`、`evidence/r10-1-smoke.txt` |
| 回归 AC-1、AC-3（创建与开启、单笔上穿与复投幂等） | 端到端链路检查在新 jar 上重跑；时间线 | 链路检查在新 jar 上 144 项 0 失败（主会话独立解析结果 JSON：144 项全部通过），`RESULT: PASS（复位后首次有效上穿唯一成交，复投仍一单，金额核对全部通过）`；第一次运行因为包装脚本在 5 分钟块末尾启动、预热 K 线未收盘而被接口拒绝（400），等到安全块起点后第二次通过，第一次的输出保留为 attempt-1。时间线里 T1、T2、T3 新建默认关闭，开启后 RUNNING、订阅 ACTIVE、资金桶一致，三次复投后 plans、orders、fills、positions、cash 不变 | PASS | `evidence/r10-1-real-chain-console.txt`、`evidence/r10-1-real-chain/paper_lifecycle_20261216T115745Z.json`；时间线输出 |
| 回归 AC-2（无前视与写失败重试） | 5 个前轮评审复现脚本；Python 全量套件；主会话复跑 | 5 个前轮评审复现脚本全部退出码 0；Python 全量 804 通过、20 跳过；主会话复跑 4 个运行器测试文件 57 通过。Python 与前端的本任务文件本轮未改，摘要与第 9 轮一致 | PASS | `evidence/r10-1-regress.txt`、`evidence/r10-1-python-full.txt`、`evidence/r10-1-main-rerun.txt` |
| 回归：交易、计划、账户、存量导入、批量操作、定时、诊断、撮合与 Web | Java 20 个类；Web 7 个文件 | Java 20 个类 241 项 0 失败（守卫 12、第 9 轮交错 7、第 8 轮交错 7、交易接口 36、诊断 7、第 9 轮冻结成员 7、交易边界 9、轮询器 31、计划服务 30、对账 13、执行模式联动 5、计划生命周期 7、账户管理 27、冻结开仓闸门 8、令牌存储 7、批量 4、定时 3、状态推导 9、存量回填 1、列表缓存 1、本轮新增 17）；补充 15 个撮合、模拟盘、订阅与交易邻近服务的类共 127 项：126 项通过，撮合引擎保证金与强平契约测试 1 项在一次性副本里因缺少 `runtime/python` 目录报错，把该目录复制进副本后重跑通过（内含 Python 保证金与强平集成测试 15 项通过）；Web 128 项 0 失败 | PASS | `evidence/r10-1-main-java-focused.txt`、`evidence/r10-1-main-java-supplementary.txt`、`evidence/r10-1-main-java-margin-contract.txt`、`evidence/r10-1-main-rerun.txt` |
| 回归 F-06（清理负例，仅替身） | `r4-2-stub-test.sh`、`review-container.sh` | `r4-2-stub-test.sh` 107 项 0 失败；`review-container.sh` 退出码 0（不按名称删除归属不明的容器，down 完成） | PASS | `evidence/r10-1-main-rerun.txt`、`evidence/r10-1-regress.txt` |

主会话验收：改动范围以 git 为准（接手时 41 条未提交项，收工时 45 条：多出的 4 条里 1 条是本轮新增的测试类，3 条是上面说的外部改动；暂存区为空，37 份归属文件的摘要见上表）；主代码与文档的差异由主会话逐段读过，新测试类读了 `r10a`、`r10g`、`r10n`、`r10r` 的全文并核对了全部 17 个用例的探针位置与等待断言；Java 20 个类、三次反向检查、只回滚诊断和评审者的三个 Maven 脚本由主会话在一次性副本亲自执行（`evidence/r10-1-main-java-focused.txt`、`r10-1-main-mutation-check.txt`、`r10-1-main-rollback-only-diagnostic.txt` 及三份 `*-rerun.txt`），此后归属文件没有再改动（送审前摘要比对一致）；工作区出现上述外部改动之后，主会话又在当前工作区上把同一组 20 个类重跑了一遍（`evidence/r10-1-main-java-focused-current-workspace.txt`，仍是 241 项 0 失败）；Web 测试、类型检查、Python 运行器测试、前轮评审脚本、替身清理、第 6 轮控制工具和两套页面回放由主会话亲自复跑（`evidence/r10-1-main-rerun.txt`，13 步全部退出码 0）；隔离库终态（`evidence/r10-1-db-final-state.txt`）与进程、容器现状（`evidence/r10-1-process-check.txt`）由主会话独立查询。隔离链路的时间线、入口探测和端到端链路检查没有由主会话重跑，由主会话读原始输出核对汇总行并用隔离库终态交叉验证。

补充说明：

- 可选检查（不在本轮验收标准内）：真实链路入口探测的结果取决于时序，两种先后都可以接受，只断言每轮的不变量，并如实报告实际出现的先后；实际出现的先后与证据限度见「未解决问题与风险」。
- 未运行：Java 全量测试套件（只跑了受影响的 20 个类，沿用此前各轮做法）；shellcheck（环境未安装）；Python lint（仓库无配置）；PIR 校验器对本批次不适用：`pir_check.py check` 可以运行，但本批次是 2.3.0 旧协议，校验器返回 `legacy batch: use original manual checks`、退出码 1（`evidence/r10-1-pir-check.txt`），所以沿用人工核对。
- 凭据扫描：`evidence/r10-1-secret-scan.txt`，原始命中 4 处，逐条核对均非凭据：2 处是取证脚本里运行时生成随机口令的源代码，2 处是包装脚本里的掩码正则。未解释 0 处；摄入密钥、内部令牌、完整连接串、JWT 和未脱敏邮箱 0 命中。本报告和 `state.yaml` 写完后扫描会再跑一次以覆盖它们。

## 阶段进度

- 交付优先 P0，步骤 4 修复 3 项（R10-1、R10-2、R10-3），计划内新交付 0 项。
- 首次实测通过：修复后的 20 个测试类第一次完整运行即通过；三次反向检查一次命中；评审者脚本修复后一次通过（10 项全过）。隔离链路回归有三处重跑或补跑，前几次的输出都保留为 attempt-1：入口探测脚本写到一半时会话因网络连接中断停止（16:43），18:28 恢复后续做，没有重做已完成的部署、时间线和页面回放；端到端链路检查第一次在 5 分钟块末尾启动，预热 K 线未收盘被接口拒绝（400），等到安全块起点后第二次通过；主会话补充的 Java 测试里，撮合引擎保证金与强平契约测试第一次因一次性副本缺少 `runtime/python` 目录报错，补齐目录后重跑通过。
- 同级待办与恢复条件：AC-4 余下条件（停更行情、指标改名或失效、通知中断与进程重启、异常诊断、多订阅与多桶反向保护）待 A 派工；多桶范围（D3）仍待对齐。AC-5 至 AC-7 待全部 P0 通过后另派。
- 耗时与依据（北京时间）：本轮 12 月 16 日 14:02 接手，20:34 送审，约 6 小时 32 分钟。接手核验与方案约 23 分钟（14:02–14:25）；后端修复约 62 分钟（14:25–15:27，含 17 个用例、三次反向检查、只回滚诊断和打包）；主会话验收后端约 23 分钟（15:27–15:50，含读差异、复跑和派发隔离取证）；隔离环境部署与回归约 4 小时 41 分钟（15:35–20:16），其中 16:43–18:28 约 1 小时 45 分钟是取证子智能体会话因网络连接中断停止后的空等，实际工作时间约 2 小时 56 分钟（含编写入口探测脚本）；主会话终态验收与写报告约 约 125 分钟（18:27 起，与取证后半段并行，含等待取证结果的空档）。依据是各证据文件的时间戳和子智能体的起止时间。

## 相对于提示词的偏离

- 没有偏离派工的关闭条件和范围。以下几项是需要说明的处理方式：
- **工作区在本轮进行中出现了 3 处不属于本任务的改动，已原样保留。** 见「工作区与基线」。主会话在包含这些改动的当前工作区上重跑了本轮的 20 个 Java 测试类，结果不变（见「本轮必达结果自验」）。
- **取证子智能体中途停止约 1 小时 45 分钟。** 16:43 会话因网络连接中断停止，当时入口探测只写了包装脚本；18:27 主会话核对现场后让它从断点续做，已完成的部署、时间线、页面回放没有重做。
- **派工说明里的「7 个调用方」是主会话写错了。** 给实施子智能体的说明写「`tradeTaskLock.lock` 的 7 个调用方」，逐处 grep 实际是 6 处调用点；`evidence/r10-0-diagnosis.md` 第 3 节的表格把 `doEnable` 的两种语义分成两行，所以是 7 行。
- **两份说明文件由主会话做过小更正。** 实施子智能体的 `r10-1-fix-notes.md` 里有一句表述不通顺、一处行数写错（26 行实为 30 行），主会话直接改正；主会话自己的 `r10-1-main-java-focused.txt` 里「最新改动的文件」一行的时间格式有误，正确值另见 `r10-1-main-jar-identity.txt`。
- **新测试类在首次运行后调整过两处。** 只改测试类（r10a 的打印改用解冻前的快照，r10g 轮询前回拨生效时间日志），主代码和 jar 没有变，最终证据都基于调整后的测试类。
- **只回滚诊断的读数方式与派工说明不同。** Spring 7 已移除 `TransactionSynchronizationManager.isCurrentTransactionRollbackOnly()`，诊断用例改用事务切面的状态和实体事务的只回滚标记两项读数；前 4 次诊断尝试是诊断类自身的修正，输出保留为 attempt-1 至 attempt-4。
- **补充的 Java 测试第一次有 1 项环境报错。** 撮合引擎保证金与强平契约测试需要在仓库布局里找到 `runtime/python`，一次性副本只复制了 `pom` 与后端模块；把该目录（不含虚拟环境与缓存）复制进副本后重跑通过，第一次的输出保留。
- **回归包的扫描器口径调整过一次。** 第一次把隔离库默认口令（与产品名同形的通用词）的字面命中误报为凭据，第二次改为与第 9 轮一致的「字面碰撞人工核对」口径；没有改任何断言、测试或产品代码。

## 未解决问题与风险

- **单个交易的写入口在交易行被并发删除时仍返回未映射的异常。** `patch`、`disable`、`delete` 和单笔 `enable`（含 `enable-batch`、定时开启）在行消失时由锁类抛出 `EntityNotFoundException`，事务回滚、什么也不提交，对外是 500 而不是 404。这是既有行为，本轮的关闭条件只涉及冻结和批量恢复，没有扩大范围去改；完整的调用方对照表见 `evidence/r10-0-diagnosis.md` 第 3 节。
- **开仓守卫的「关联交易不存在」分支没有端到端用例。** 修复后该分支不再把执行事务标成只能回滚（机制由诊断用例证明），但有计划或订单的交易不能删除，这个分支通过正式接口到不了，无法用接口测试覆盖。
- **定时开启在账户冻结期间到期会被消耗。** 定时任务对到期的交易只尝试一次；账户冻结时开启被拒（失败项 `ACCOUNT_FROZEN`，写一条「定时开启失败」的运行日志），解冻后不会自动重试，需要用户手动开启。这是既有行为，本轮只确认它不会绕过冻结，没有改动。
- **咨询锁与行锁子句都是 PostgreSQL 专有特性。** `pg_advisory_xact_lock` 与 `for no key update` 都通过原生 SQL 使用，换数据库需要重新实现。
- **同账户的冻结、开启、恢复、存量导入互相等待，没有超时。** 这些事务通常只持锁几十毫秒，没有设置锁等待超时，靠数据库默认行为。交错用例和真实链路探测里都没有出现死锁或锁超时。列表请求在账户有进行中的冻结、开启或恢复时可能短暂等待。
- **真实链路入口探测只覆盖它实际出现的时序。** 真实链路入口探测的竞态先后由两个请求之间 8 毫秒的交替延迟引导，没有在产品代码里加探针；存量导入对冻结的两种先后各出现 1 次（L3 冻结先、L4 导入先），批量恢复对关闭只出现了关闭先完成，冻结对删除的四轮都是删除先提交（删除 204）。「冻结先暂停交易、删除得到 409」和「恢复先于关闭提交」这两个分支没有在真实链路出现，由 Java 用例 r10n、r10p、r10r、r10h 覆盖。这是引导出来的分布，不代表自然流量下的概率。
- **前轮遗留项不变。** 被守卫拦截的计划保持原状态（手动执行拦截保持 APPROVED 直到 24 小时后过期，自动执行的预检拦截保持 DRAFT）；被拒订单回退后的说明文字仍写「需重新预检」（第 7 轮评审列为不阻断的建议）；前端按关键词判断拦截标签；运行日志页签把影子单列成日志行并显示原始代码 `MANUAL`；冻结账户的风险预检仍然放行、冻结期计划不自动派发、预检令牌是进程内存储、每日计划上限、取证脚本的时间窗边界。
- **隔离环境现状。** 隔离栈保持运行且健康：隔离 Java（pid 3279248）使用 `/tmp/pir-r10-build` 下的 jar（SHA-256 `01cdd562…`），runtime pid 3101299，runner pid 3101352，撮合引擎 pid 3297720（本轮由时间线和探测脚本停启过）。本轮新建的对象留在隔离库里：交易 158–180（其中 173–175、177 已被探测的删除场景删除），只有链路检查任务 180 仍开启，与第 7、8、9 轮的 80、111、144 相同；账户 118–137 全部 ACTIVE；存量导入的交易 4 个（164–167），探测清理后都已关闭，日志序列 `IMPORTED, SUSPENDED, RESUMED, DISABLED`；已关闭却带暂停原因的交易 0 条，等待显式恢复的交易 0 条，冻结账户 0 个，全库 NEW 订单 0 笔。`/tmp/pir-r10-build`（在用）、`/tmp/pir-r10-test-build` 和此前的 `pir-r2`、`r3`、`r7`、`r8`、`r8-final`、`r9`、`r9-test` 构建目录待批次收尾时清理。
- **工作区里有本轮进行中出现的 3 处外部改动。** 见「工作区与基线」。评审者的 Maven 脚本会把 `tradepulse-bootstrap/src` 整个拷到临时目录，因此会带上那份新增的迁移文件；主会话已在包含它的当前工作区上重跑过本轮的 20 个 Java 测试类。部署 jar 和本轮全部隔离链路证据都不包含它。
- **外部改动仍在工作区。** `runtime/python/tradepulse_runtime/chart_compute.py`、外部 Java 进程（pid 1745453）、外部前端开发服务器（pid 1820717）和仓库 `target` jar 均未触碰。
- **实盘相关待定事项不变。** 仍见 `state.yaml` 的 `open_questions`。

## 建议评审重点

1. 复核进入开启状态的入口清单是否完整（5 个入口，`enabled=true` 只有 `doEnable` 与 `importSubscription` 两处写入），有没有清单之外的路径。
2. 评估「冻结期间首次导入为暂停」的语义：相对「跳过导入」或「拒绝导入」是否合适；日志 `IMPORTED` 加 `SUSPENDED` 是否准确；并发首次导入的幂等是否成立。
3. 复核批量恢复的资格复核：复核位置是否在行锁与刷新之后；过期候选「不计成功、不记失败、不写日志」是否符合预期；选取后被删除的候选按跳过处理是否合适；用户主动开启是否确实不受影响。
4. 复核行锁新实现：`for no key update` 与原先 `PESSIMISTIC_WRITE` 是否同强度；行存在后再 `refresh(task)` 是否还有行消失的可能；6 处调用方在行消失时的提交结果；主代码里其他捕获持久化异常的位置（只有 `create` 的一处，异常继续上抛）是否有同样问题。
5. 复核新测试类的区分力和时序控制：三次反向检查各命中预期用例；「仍在等待」的断言是否有实质（进入锁调用加 1 秒未返回）。
6. 评估证据限度：真实链路探测只出现它实际出现的时序，L3、L4 两种先后终态相同，先后只能从请求耗时看出；第 8 轮评审脚本的首例仍按第 9 轮的结论得到 422。
