# 实施报告

## 状态
COMPLETED

## 摘要

第 8 轮修复第 7 轮评审留下的两项缺陷：交易关闭与开仓并发时，关闭已经提交，之前的执行请求仍建出一笔 NEW 订单（F-07）；账户冻结和解冻待恢复时，详情页「最近拦截」仍显示「等待人工确认」（F-09）。两项都用评审者留下的独立反例验证：修复前两个脚本都以退出码 1 失败，修复后都通过。

- **F-07**：让开仓与关闭、暂停在同一笔交易上有可验证的事务先后顺序。新增 `TradeTaskLock`，执行在守卫处锁定交易行并读到库里最新状态，锁保持到建单提交；关闭、开启、账户冻结、编辑、删除都先锁交易行，再改状态或撤单。关闭或冻结先完成时，执行被 409 拒绝；建单先完成时，等待中的关闭或冻结能看到并撤销那笔挂单。
- **F-09**：前端按影子记录的原因明细区分「账户冻结」「交易未开启或已暂停」和真实的人工等待，详情页的最近拦截和影子订单表两处一起改。用第 7 轮的旧响应回放也能正确显示，不依赖任何新字段。
- **验证**：Java 13 个测试类 199 项 0 失败，其中新增 7 个交错场景；把加锁改成空操作后这 7 个场景全部失败，说明测试能分辨问题；Web 128 项 0 失败；评审者的两个反例脚本都由失败变为通过；隔离链路回归全部通过：时间线 267 项 0 失败，真实链路并发探测 203 项 0 失败，端到端链路检查 144 项 0 失败，Python 全量 804 通过、20 跳过。
- **两点证据限度**：真实链路的并发探测这次只出现「关闭或冻结先完成」一种时序，「建单先完成、随后撤单」由交错测试、评审脚本和时间线覆盖；页面上的「恢复」验证到按钮文字和点击触发回调为止，恢复请求本身由时间线经正式接口验证。

## 工作区与基线

- 任务 ID 和相对批次路径：`2026-12-13-001-crypto-trade-lifecycle`，`pir/2026-12-13-001-crypto-trade-lifecycle/`
- 本地任务根目录：`/root/workspace/projects/trade-pulse`
- 提示词基线版本：`be198625602b82572dfd27949afd4f08a233f338`（分支 `features/261213-trend-smc-full-chain`）
- 当前版本：`be198625602b82572dfd27949afd4f08a233f338`（未提交，暂存区为空）
- 已有未提交文件：三个未跟踪截图目录（排除）；外部改动 `runtime/python/tradepulse_runtime/chart_compute.py`（`3625d1854029fc42…`，本轮未触碰）；第 1–7 轮留下的 26 份归属文件，接手时与第 7 轮报告的摘要逐项一致，其中 3 份本轮续改（守卫和 2 份文档），23 份本轮未改。第 7 轮的测试类 `TradePlanOpeningGuardApiTest.java` 逐字节未动，评审者的脚本依赖它的两段文本。
- 本任务负责的修改文件：下表 34 个。本轮新增 3 个（1 个主代码、1 个 Java 测试、1 个前端测试），修改 7 个已跟踪文件（主代码 2 个、前端 3 个、文档 2 份；其中 5 个在本轮之前是干净的），续改第 7 轮新增的守卫 1 个，其余 23 个本轮未改。本轮证据全部位于 `iterations/008/evidence/`。
- 生成的 PIR 文档：`iterations/008/implementation-report.md`（本文件）、`iterations/008/evidence/`（48 个文件）、`state.yaml`；`iterations/008/repair-prompt.md` 由 A 生成。

## 修改文件

| 相对路径 | 修改归属及内容 | 未提交文件 SHA-256 或 DELETED |
|---|---|---|
| `tradepulse-bootstrap/src/main/java/com/tradepulse/position/service/TradePlanOpeningGuard.java` | 第 7 轮新增，第 8 轮续改（66 行增至 76 行）：注入 `TradeTaskLock`，查到交易后、读取状态之前先锁定交易行并刷新为库里最新状态（第 44–50 行）；行已被删除时返回「关联交易不存在，未执行计划」 | `bd7b2eed4d6c2234948b3e5e737ab14708b1cf367282d2c783c596833c56cbcc` |
| `tradepulse-bootstrap/src/main/java/com/tradepulse/position/service/PositionPlanService.java` | 第 7 轮；第 8 轮未改（守卫调用点不变：`doExecute` 第 282–287 行，`autoExecute` 开仓分支第 655–659 行，都早于对本计划行的写入） | `56c05df9d7b1c634c30802a5b2c4ea22a3374ccbb204c9446584473c47ba51ed` |
| `tradepulse-bootstrap/src/main/java/com/tradepulse/position/service/PositionPlanReconciler.java` | 第 7 轮；第 8 轮未改 | `5d126b574e847997f1670dd25fce2cbd59af46441bff795183db2641a3d2f144` |
| `tradepulse-bootstrap/src/main/java/com/tradepulse/trade/service/TradeTaskDiagnosisService.java` | 第 7 轮；第 8 轮未改 | `b4a39c2470e2cab792ed2479ef6d5e139a4dcfe27559b90327108fd315b7a6cc` |
| `tradepulse-bootstrap/src/main/java/com/tradepulse/trade/service/TradeTaskLock.java` | 第 8 轮新增（30 行）：`lock(TradeTask)` 用 `entityManager.refresh(task, PESSIMISTIC_WRITE)` 锁定交易行并把实体刷新为最新已提交状态，锁保持到当前事务结束 | `215247c13479854aac42d747993dcb51153864ba76a9265f8ee562db6a5e4c0c` |
| `tradepulse-bootstrap/src/main/java/com/tradepulse/trade/service/TradeTaskService.java` | 第 8 轮（12 增）：`patch`（第 191 行）、`doEnable`（第 364 行）、`disable`（第 524 行）、`delete`（第 653 行）在 `requireOwned` 之后立刻锁交易行，早于对账户、策略、订阅、资金桶、执行模式、订单的任何读写 | `7d60117796ce1da55a0209118e2cce7ea3f46ac72a4b55aec2d66cefb5d36737` |
| `tradepulse-bootstrap/src/main/java/com/tradepulse/account/service/AccountManagementService.java` | 第 8 轮（15 增 4 删）：`freeze` 在「已冻结」检查之后，按 id 升序取出该账户全部开启中的交易并逐个加锁（第 349–355 行），再进入撤单循环（第 360 行起）；`suspendTradesOnFreeze` 改为接收这份已加锁的列表（第 385、398 行） | `54629a8aff60649db2d3b42a992f55e6d855cc7196a920be6ef347c32ea7ee58` |
| `tradepulse-bootstrap/src/test/java/com/tradepulse/trade/TradePlanOpeningGuardApiTest.java` | 第 7 轮新增（830 行，12 个用例）；第 8 轮逐字节未改（评审者的并发脚本从它截取两段文本） | `b3e6eb2333a85b800b57a57f76f989927d5028864d1081ecd79a8a25af0c7b56` |
| `tradepulse-bootstrap/src/test/java/com/tradepulse/trade/TradeTaskOpeningInterleaveApiTest.java` | 第 8 轮新增（965 行，7 个交错场景）：真实 MockMvc 加 Testcontainers，两个线程各自一个事务；用「守卫后暂停」「守卫前暂停」两种探针覆盖执行对关闭、执行对冻结（手动与自动）、关闭与开启交错、执行对编辑 | `7b8e3e8afe203ecdb6e38e8b99d8b4420d225c64ec48f538fbcf21545220d1c0` |
| `tradepulse-bootstrap/src/test/java/com/tradepulse/position/service/PositionPlanReconcilerTest.java` | 第 7 轮，13 个用例；第 8 轮未改 | `8057ad05ed13fd7589de81d70944efae1773cc3cc0889e0213e52b2dbce52fb7` |
| `tradepulse-bootstrap/src/test/java/com/tradepulse/position/service/PositionPlanServiceTest.java` | 第 7 轮，30 个用例；第 8 轮未改 | `2ef656c92f88806109ad70e75a939f07ae3950343486aea19170d432007175f0` |
| `tradepulse-bootstrap/src/test/java/com/tradepulse/trade/service/TradeTaskDiagnosisServiceTest.java` | 第 7 轮，7 个用例；第 8 轮未改 | `61f7cec2667de8b9755062ab5a0dfcf68208a2c9a08e8090d85f215086fe3320` |
| `apps/web/src/features/position/shadowLabels.ts` | 第 8 轮（38 增 2 删）：新增 `shadowHoldReason`（只对 `reason=MANUAL` 按原因明细里的「账户已冻结」「交易未开启或已暂停」判断，第 34–42 行）、`shadowReasonLabel`（第 45–53 行）和两组中英文短标签（第 20–27 行） | `f80ae89dfa07b644e1dc927d02f3aa53deb565f66bdeb88929df9b068cebe2bc` |
| `apps/web/src/features/trades/components/TradeDetail.tsx` | 第 8 轮（6 增 2 删）：「最近拦截」首行改用 `shadowReasonLabel(reason, reasonDetail, lang)`（第 578 行） | `7c3aaeacf2757983022c99449e8f097bccac54afcc5294d8cc9ea97ea5b931bc` |
| `apps/web/src/features/position/components/ShadowOrdersPanel.tsx` | 第 8 轮（2 增 2 删）：影子订单表的原因列改用同一个函数（第 129 行） | `6e08e1fec81c12b9537c3ad210d51415342dbf3d8b69076e98c42bc56ac0280c` |
| `apps/web/tests/shadowReasonLabel.test.ts` | 第 8 轮新增（68 行，6 个用例）：冻结、交易未开启或已暂停、真实人工等待、其他枚举原因不受关键词影响、未知原因回退、标签中英文非空 | `68fa26781a2c81e42791a94ec17920eeaf04cac5e27056c342a0445c86a9f6df` |
| `docs/superpowers/specs/2026-11-29-strategy-alert-position-risk-design.md` | 第 7 轮；第 8 轮续改（5 增 3 删）：§6.4 补充开仓与关闭、暂停的事务顺序、锁顺序「交易行优先」，以及开启、编辑、删除也先锁交易行的原因（第 272–274 行） | `01644c9d9e2de95079d0d6956d9a64bab6329e6abcb565ed85da7b63fb7ac95c` |
| `docs/superpowers/api/2026-11-29-strategy-alert-position-risk-api.md` | 第 7 轮；第 8 轮续改（6 增 4 删）：`execute`、`auto-execute` 与关闭、冻结的事务顺序（第 116 行）；更正被守卫拦截时的计划状态写法（`execute` 拦截保持 APPROVED，`auto-execute` 预检拦截保持 DRAFT） | `6ba78ddb7c0bfc3e4e3b44a91e3e1f3b9a5433b3dd757f3ccfe3d551aa63fd10` |
| `tradepulse-bootstrap/src/main/java/com/tradepulse/position/service/SignalPlanPoller.java` | 第 2、3 轮；第 8 轮未改 | `c9e788ec147376a34e533fa9ea65be159042557de7b7dfb8db2f3821533dd0d6` |
| `tradepulse-bootstrap/src/main/java/com/tradepulse/trade/repo/TradeTaskLogRepository.java` | 第 2 轮；第 8 轮未改 | `c97689ace7885624a59c6061b16b0fd1d6022eb450aec2369492e803daa9fdf8` |
| `tradepulse-bootstrap/src/test/java/com/tradepulse/position/service/SignalPlanPollerTest.java` | 第 2、3 轮；第 8 轮未改 | `a9da26a1f03138a70a2193a4446288871c35a40313e5e5f4cddaa60c4c32b86e` |
| `tradepulse-bootstrap/src/test/java/com/tradepulse/position/service/SignalPlanPollerTradeBoundaryTest.java` | 第 2、3 轮，9 用例；第 8 轮未改 | `625f215a90bc058649d140841ed4f87c00f6059bd85242eb13f582556b399487` |
| `tradepulse-bootstrap/scripts/create_runtime_sandbox_role.sql` | 第 1、2 轮；第 8 轮未改 | `ac6c90f3a988c091b6fcb7b9cdf0cc27bd6086d4964e6f4cb86af74d166c0db8` |
| `tradepulse-bootstrap/src/main/resources/application.yml` | 第 2 轮注释；第 8 轮未改 | `614d2a5ba678f85063f26401f6eeb0cad8a196de4e3c4385252e56abe5feee0d` |
| `runtime/python/tradepulse_runtime/strategy_runner/app.py` | 第 2、4、5 轮；第 8 轮未改 | `269b691eae447e917e5bec8e9ccfceb00f976053f80a32903533496b7d029688` |
| `runtime/python/tradepulse_runtime/strategy_runner/engine.py` | 第 1–3 轮；第 8 轮未改 | `78e8373e3fba736037ce9585339bc80b21736a5de6581ef513e11fa83cf83acb` |
| `runtime/python/tradepulse_runtime/strategy_runner/executor.py` | 第 2、3 轮；第 8 轮未改 | `7ffc430abc2b0d5ae48e27b341b1529cd3008b8922b0b68b63bbad0eca494506` |
| `runtime/python/tradepulse_runtime/strategy_runner/db.py` | 第 1 轮；第 8 轮未改 | `8424e4654e012c20aab335295a863675eda552b9a37c6ab9188757766a37398a` |
| `runtime/python/tests/test_strategy_runner_indicator_ctx.py` | 第 1、2 轮；第 8 轮未改 | `37c3d482318d3e63e2ea55f95f158390680701e238aa25cd01ad79c5e78f3c2a` |
| `runtime/python/tests/test_strategy_runner_event_order.py` | 第 2、3 轮，15 用例；第 8 轮未改 | `b15c5c78c246f74814d986ba1187f83e01f622bb8c4e2d7fb3eb5f67af1589dc` |
| `runtime/python/tests/test_strategy_runner_role_sql.py` | 第 2 轮；第 8 轮未改 | `f5a86cf929725c18bf680613f9dd022d6eb04ceeaf91555ea55eddd9f5c8e2ff` |
| `runtime/python/tests/test_strategy_runner_sweep.py` | 第 4、5 轮，29 用例；第 8 轮未改 | `ddc7238f61e521f43ec618332a3afc18fcae92f670bdab3139e5462e73b25b56` |
| `scripts/e2e/paper_lifecycle_env.sh` | 第 2、3、4 轮；第 8 轮未改，仅作为隔离进程归属启停与状态查询的入口 | `e08122120e2726bb122d7e614cd72e490b1ba35a1d14569e2572a1fbad68780d` |
| `scripts/e2e/paper_lifecycle_check.py` | 第 2、3 轮；第 8 轮未改，仅作为 AC-1、AC-3 回归入口复跑 | `128ba15d9542f656335982277b6c2a3fe0cb53d54f19e4d6affebbc25202e0bc` |

上表 34 行的摘要由命令生成并原样粘贴，送审前再次生成比对。本轮修改的 7 个已跟踪文件和 2 个新增 Java 文件的内容与 `evidence/r8-1-diff.patch`、`evidence/r8-2-diff.patch` 一致（用 `git apply --check -R` 只读校验通过）；第 7 轮新增、本轮续改的守卫和本轮新增的前端测试文件不在补丁里，以摘要为准。

本轮证据（`iterations/008/evidence/`，SHA-256 前 16 位）：

- 修复前对照：`r8-0-review-flow-before.txt` 06c99095ca574b37、`r8-0-review-interleave-before.txt` 5862f6ae28e1661d、`r8-0-transaction-order.md` a531492b1db30119
- 后端修复与 Java 测试：`r8-1-diff.patch` 448d2f87bcae6643、`r8-1-fix-notes.md` 735a758f0d858b28、`r8-1-java-focused.txt` 1805e495b94ced06、`r8-1-main-java-focused.txt` 9fa2e495b5c0d2b9、`r8-1-main-mutation-check.txt` 2a20d0a5a5fdaa0d、`r8-1-main-review-interleave-rerun.txt` adf4fdafd41f69e4、`r8-1-review-interleave-after.txt` 07d0dd2e1f6a5f57
- 前端修复：`r8-2-diff.patch` 48b1da38fee6fd48、`r8-2-fix-notes.md` f5bb35b7a1bfd9f8、`r8-2-main-review-flow-rerun.txt` 857aee47e597b2c0、`r8-2-review-flow-after.txt` 28690545c10349e1
- 重启隔离 Java（第 1 次尝试为中间 jar）：`r8-1-java-log-before-restart-attempt-1.txt` ab26873ce7a72667、`r8-1-java-log-before-restart.txt` f14c381a7b27a215、`r8-1-restart-java-attempt-1.txt` e53584b13d6326be、`r8-1-restart-java.sh` 5d5d9ef2d7b60ba3、`r8-1-restart-java.txt` eaff229faf1a35d7、`r8-1-stack-status-before.txt` b4fcbf19b86c1e29
- 时间线：`r8-1-execution-log-before-stop.txt` a2b97af9f2d4ab30、`r8-1-smoke.txt` 0b968cbaefa3b402、`r8-1-trade-control-20261215T165350Z.json` 623d9de0ea4d3f24、`r8-1-trade-control.py` c3058c6fa3a4b514、`r8-1-trade-control.sh` f7536cd6d1ed9ea5、`r8-1-trade-control.txt` 1b70e36a51cbc4d7
- 页面回放（v1 为补充前的脚本与输出）：`r8-2-main-review-ui-rerun.txt` 9b28e1cba8d05c34、`r8-2-review-ui-after-v1.py` e9cc3f9bb835c6c2、`r8-2-review-ui-after-v1.txt` fd8e006d0c2e9392、`r8-2-review-ui-after.py` adbfed9f3482a980、`r8-2-review-ui-after.txt` b08362105efb1cdf
- 真实链路并发探测（attempt-1 为脚本出错的那次）：`r8-1-concurrent-probe-attempt-1.txt` e29ed65cb15cfa7b、`r8-1-concurrent-probe-execution-log-before-stop.txt` f37aac513eda4f17、`r8-1-concurrent-probe.py` a472b66d6926fddd、`r8-1-concurrent-probe.sh` 36a5074efbbb37b3、`r8-1-concurrent-probe.txt` 59d81927c23b3cfa
- 回归：`r8-1-python-full.txt` 30d3b5ff46634805、`r8-1-real-chain/paper_lifecycle_20261215T191008Z.json` cd07915c00c97399、`r8-1-real-chain-console.txt` 1e051367cc612368、`r8-1-regress.txt` bbff3224b83d162a、`r8-1-review-control-after.txt` 8bf93d8712c7f2fb、`r8-1-stack-status-after.txt` b064b6bf012fa61b、`r8-1-trade-tasks-after.txt` bfbc70dad02ebd7b
- 主会话验收：`r8-1-db-final-state.txt` 9d3d8f156b6a4cc9、`r8-1-main-rerun.txt` bf708ef1f1b2e7c4、`r8-1-main-review-control-rerun.txt` 6794059e0191c7db、`r8-1-process-check.txt` a18bc2ee3eb0a7a1
- 凭据扫描：`r8-1-secret-scan.txt`。本报告和 `state.yaml` 写完后扫描会再跑一次以覆盖它们，所以这里不列它的摘要。

## 关键决策

- **用交易行上的悲观锁做先后关系，锁顺序统一为「交易行优先」。** 计划开仓只有一个建单点 `PositionPlanService.doExecute`，手动 `execute`、`auto-execute` 的开仓分支和轮询器派发都经过它。守卫在读取交易状态之前先 `refresh(..., PESSIMISTIC_WRITE)`：这一步既锁住 `trade_tasks` 行直到执行事务结束，又把实体刷新成库里最新已提交的状态，所以即使同一事务的持久化上下文里已经有一份旧副本，读到的也是最新值。关闭、开启、冻结、编辑、删除都在加载交易后立刻锁同一行，且都早于它们对订阅、资金桶、执行模式、订单等其他行的写入。
- **执行这一侧的先后是「交易行，然后计划行」，拦截说明仍由独立事务写入。** 手动 `execute` 在守卫之前先核对计划状态；`auto-execute` 的开仓分支在把计划从 DRAFT 升为 APPROVED 之前先调用守卫。被拦截时外层事务还没有碰过计划行，独立事务写说明不会和自己争用同一行。只平仓的反向分支不开新仓，不经过守卫。
- **开启、编辑、删除也加锁，虽然它们不直接制造缺陷。** 这三处会先写订阅、资金桶或执行模式行，提交时才写交易行。关闭改为先锁交易行之后，如果它们不锁，就可能持有别的行再等交易行，与已持有交易行的关闭或执行互相等待而死锁。这是评审者要求核查的锁顺序问题，第一版遗漏了，复查时补上。
- **冻结在撤单之前先锁该账户全部开启中的交易（按 id 升序）。** 原实现先撤挂单、后标记暂停；不先锁的话，执行在「撤单查询」和「标记暂停」之间提交的订单既不会被撤销，交易却会被标记为已暂停。
- **关闭在任何决策读取之前加锁。** 这样先提交的执行所建订单对随后的撤单查询可见并被撤销。
- **新增独立的交错测试类，不改第 7 轮的测试类。** 评审者的 `review-interleave.py` 从 `TradePlanOpeningGuardApiTest` 里截取两段文本并注入自己的守卫 spy；同一类里再放一个同类型的 spy 会让脚本失效。新类 `TradeTaskOpeningInterleaveApiTest` 复制所需的夹具，用同样的「守卫后暂停」「守卫前暂停」两种探针驱动真实并发。
- **拦截标签在前端按原因明细判断，不加接口字段。** 评审者的 `review-flow.py` 用第 7 轮录制的旧响应回放真实组件，旧响应里不会有新字段，所以修法必须只靠 `reason` 和 `reasonDetail`。判断用的两个关键词与后端写说明文字、以及后端诊断自己匹配的关键词完全相同，只对 `reason=MANUAL` 生效。
- **影子订单表一起改。** 它和最近拦截用的是同一份枚举标签，冻结期的行在那里同样显示「等待人工确认」，属于同一个原因。
- **隔离构建与部署。** 测试和打包都在仓库之外的一次性副本里做。中间版本重启过一次隔离 Java，锁顺序补充后用最终 jar 又重启一次，两次记录都保留。

## 本轮必达结果自验

修复前对照：评审者的两个脚本在改动任何源码之前各运行一次。`review-interleave.py` 输出 `REVIEW disabled before insert enabled=false orders=0` 和 `REVIEW execute HTTP=200 final enabled=false orders=[NEW]`，退出码 1；`review-flow.py` 断言 `frozen AUTO rendered as waiting for manual confirmation: ['T2-paused-duringFreeze', 'T2-paused-afterUnfreeze']`，退出码 1。三条事务在代码里的真实先后顺序记在 `evidence/r8-0-transaction-order.md`：改动前没有任何一处对 `trade_tasks` 行加锁，也没有版本字段。

| 本轮必达项 / 批次 AC | 验证入口、输入与命令 | 预期与实测结果 | 判定 | 证据位置 |
|---|---|---|---|---|
| R8-1 / F-07 / AC-4 开仓与关闭、暂停的事务顺序 | 评审者脚本 `review-interleave.py` 修复前后各一次；新测试类 7 个交错场景（真实 MockMvc 加 Testcontainers，两个线程各自一个事务）；13 个受影响的 Java 测试类；反向检查；真实链路并发探测 | 修复后评审脚本输出 `REVIEW disable waiting for execution`、`REVIEW execute HTTP=200 final enabled=false orders=[CANCELLED]`，退出码 0。交错场景：执行持锁时关闭等待，放行后执行 200，关闭随即完成，订单 1 笔为 CANCELLED，成交 0，现金 10000；关闭先提交时，即使执行事务里已有一份「仍开启」的旧副本，执行也返回 409「交易已关闭，未执行计划…」，计划保持 APPROVED 并写该说明，订单 0；自动执行版本同样关闭等待、订单带 `autoExecuted=true` 并被撤销；执行持锁时冻结等待，放行后冻结返回 `cancelledOrders=1`，账户 FROZEN，交易 PAUSED（原因 ACCOUNT_FROZEN），订单 CANCELLED；冻结先提交时执行 409「交易已暂停（原因 ACCOUNT_FROZEN）…」；关闭和开启都等待执行，三者都成功，无死锁，订单 CANCELLED；编辑在执行持锁时等待，放行后编辑 200，金额已更新。13 个类 199 项 0 失败。反向检查：把加锁改成空操作后 7 个场景全部失败，其中 4 个报「关闭或冻结在执行持锁期间就完成了」，2 个报「执行应被守卫以 409 拦截」，1 个报编辑未等待。真实链路上的并发探测 203 项 0 失败。12 个竞态任务本次全部是关闭或冻结先拿到交易行锁：手动执行对关闭 4 个、自动执行对关闭 4 个、手动执行对冻结 3 个，执行或自动执行都返回 409 并写拒绝说明，订单 0、成交 0、现金不变，没有 5xx，也没有死锁或锁超时的报错；冻结一组里第 1 个冻结返回 200，后 2 个因账户已冻结返回 409，执行同样 409。对照任务（关闭对编辑）两者都返回 200，最终 OFF、金额 900。这次运行没有出现「建单先完成、关闭或冻结随后撤销该单」的时序，该方向由交错测试、评审脚本和时间线里的串行关闭撤单覆盖。 | PASS | `evidence/r8-0-review-interleave-before.txt` 第 7–8、28 行；`evidence/r8-1-review-interleave-after.txt`；`evidence/r8-1-main-review-interleave-rerun.txt` 第 7–8、12 行；`evidence/r8-1-main-java-focused.txt`（199 项与全部 `R8 ` 行）；`evidence/r8-1-main-mutation-check.txt`；`evidence/r8-1-concurrent-probe.txt` |
| R8-2 / F-09 / AC-4 诊断与页面区分 | 评审者脚本 `review-flow.py`（用第 7 轮旧响应回放真实组件，检查完整诊断文字）；Web 单元测试；用本轮真实链路新响应的界面回放 | 修复后 `review-flow.py` 退出码 0：两个冻结场景的「最近拦截」首行是「账户冻结」，下一行保留「账户已冻结，未自动执行」，整页不再出现「等待人工确认」；真实人工等待的 T1 仍显示「等待人工确认」。Web 128 项 0 失败（原 122 项加新增 6 项），TypeScript 检查通过。新响应的界面回放 5 个场景 71 项 0 失败（主会话复跑结果相同）：T1 运行中（真实人工等待）按钮「关闭」，「最近拦截」首行「等待人工确认」，全页无「账户冻结」；T2 冻结期与解冻待恢复两例按钮「恢复」，首行「账户冻结」，全页无「等待人工确认」；T2 恢复运行后按钮「关闭」，历史里的冻结原因仍显示「账户冻结」，无「等待人工确认」；T3 关闭后按钮「开启」，显示「交易未开启」，无人工或冻结文案。5 个场景的切换按钮都未禁用，点击后都触发了 `onToggleTask` 回调（解冻待恢复一例单独断言）。「运行日志」页签在 5 个场景里都能打开，渲染行数与时间线保存的日志行数一致（5、6、6、6、4）；T2 三个场景的文字含「账户已冻结，交易暂停（原因 ACCOUNT_FROZEN）」，恢复运行后另含「恢复交易运行」。影子订单：时间线账户是 PAPER，详情页的「影子订单」页签只对 LIVE 账户显示，页签的点击和行数在强制 LIVE 视图下验证（T1、T2 行数 1、1、2、2，T3 空状态）；原因是用本轮改动的真实 `ShadowOrdersPanel` 渲染同一批捕获行后读取原因列断言的：T1 为「等待人工确认」，T2 三例均为「账户冻结」加「账户已冻结，未自动执行」，不含「等待人工确认」。 | PASS | `evidence/r8-0-review-flow-before.txt` 第 58–59 行；`evidence/r8-2-review-flow-after.txt`；`evidence/r8-2-main-review-flow-rerun.txt`；`evidence/r8-2-review-ui-after.txt`；`evidence/r8-2-main-review-ui-rerun.txt`；`evidence/r8-1-regress.txt` |
| 复验 F-08（已关闭） | 第 6 轮评审控制工具；时间线里的关闭撤单场景；隔离库只读复核 | 7 个场景全部 http=409：disabled、reopened 两个场景订单为 [CANCELLED]，其余 5 个没有订单。时间线：T3 关闭撤销 1 笔 NEW 挂单，对应计划 120 秒内变为 REJECTED 并写「订单已撤销…不会补单」；重新开启后对该计划 execute、auto-execute 仍 409，订单保持 1 笔 FILLED 加 1 笔 CANCELLED。隔离库里指向已撤销订单的 4 份计划（19、27、36、46）全部是 REJECTED，全库 NEW 订单 0 笔 | PASS | `evidence/r8-1-review-control-after.txt`；`evidence/r8-1-main-review-control-rerun.txt`；`evidence/r8-1-trade-control.txt`；`evidence/r8-1-db-final-state.txt` |
| 回归第 6、7 轮场景（人工确认、冻结与恢复、关闭与再开启、旧计划拦截） | 第 6、7 轮时间线（复制为本轮脚本，原断言不变，新增影子订单抓取与断言） | 全量 267 项 0 失败（其中本轮新增 43 项断言），冒烟 59 项 0 失败。新增断言覆盖：冻结期、解冻待恢复、恢复运行后三个时点的「最近拦截」原因与影子订单列表；冻结期 execute 与解冻后 auto-execute 返回 409，计划说明为拦截原因，计数不变；关闭后 120 秒内被撤销订单对应的计划变为 REJECTED；重新开启后对终态计划 execute、auto-execute 仍 409；恢复后旧计划 execute 返回 409「信号早于交易本次生效时间」 | PASS | `evidence/r8-1-trade-control.txt`、`evidence/r8-1-trade-control-20261215T165350Z.json`、`evidence/r8-1-smoke.txt` |
| 回归 AC-1（创建与开启） | 时间线脚本经正式接口建对象并开启；端到端链路检查 | 链路检查在新 jar 上 144 项 0 失败，`RESULT: PASS（复位后首次有效上穿唯一成交，复投仍一单，金额核对全部通过）`；时间线里 T1、T2、T3 新建时默认关闭，开启后 RUNNING、订阅 ACTIVE、资金桶一致 | PASS | 时间线输出；`evidence/r8-1-real-chain-console.txt`、`evidence/r8-1-real-chain/paper_lifecycle_20261215T191008Z.json` |
| 回归 AC-2（无前视与写失败重试） | 5 个前轮评审复现脚本；Python 全量套件；主会话复跑 | 5 个前轮评审复现脚本全部退出码 0；Python 全量 804 通过、20 跳过；主会话复跑 4 个运行器测试文件 57 通过 | PASS | `evidence/r8-1-regress.txt`、`evidence/r8-1-python-full.txt`、`evidence/r8-1-main-rerun.txt` |
| 回归 AC-3（单笔上穿与复投幂等） | 链路检查在新 jar 上复跑；时间线里的复投对比 | 同一次链路检查 144 项 0 失败，复投后仍只有一单；时间线里三次复投（X1、X2、X3）后 plans、orders、fills、positions、cash 均不变；持仓数量等于成交量之和，持仓均价等于加权成交价 | PASS | 同 AC-1 的链路检查文件；时间线输出 |
| 回归：交易、计划、账户、风控、撮合与 Web | Java 13 个类；Web 7 个文件 | Java 199 项 0 失败（12、7、7、36、7、9、31、30、13、5、7、27、8）；Web 128 项 0 失败 | PASS | `evidence/r8-1-main-java-focused.txt`、`evidence/r8-1-regress.txt`、`evidence/r8-1-main-rerun.txt` |
| 回归 F-06（清理负例，仅替身） | `r4-2-stub-test.sh`、`review-container.sh` | `r4-2-stub-test.sh` 107 项 0 失败；`review-container.sh` 退出码 0（不按名称删除归属不明的容器，down 完成） | PASS | `evidence/r8-1-regress.txt`、`evidence/r8-1-main-rerun.txt` |

主会话验收：改动范围以 git 为准（39 条未提交项，暂存区为空，34 份归属文件的摘要见上表）；主代码与测试的差异由主会话逐段读过；Java 13 个类、反向检查和评审并发反例由主会话在一次性副本亲自执行，之后归属文件没有再改动（送审前摘要比对一致）；Web 测试、类型检查、Python 运行器测试、5 个前轮评审脚本、替身清理、第 6 轮控制工具和两套页面回放由主会话亲自复跑（`evidence/r8-1-main-rerun.txt`，13 步全部退出码 0）；隔离库终态（`evidence/r8-1-db-final-state.txt`）与进程、容器现状（`evidence/r8-1-process-check.txt`）由主会话独立查询。隔离链路的时间线、并发探测和端到端链路检查没有由主会话重跑，由主会话读原始输出核对汇总行并用隔离库终态交叉验证。

补充说明：

- 可选检查（不在本轮验收标准内）：真实链路并发探测的结果取决于时序，只断言不变量，不断言哪一方先完成。页面回放的限度：点击「恢复」只验证到 `TradeDetail` 触发回调，真正的恢复请求由列表页发出，没有在浏览器里走通；「运行日志」页签用的是时间线结束时保存的任务级日志，不是各时点的日志，所以冻结期场景里也能看到之后的「恢复交易运行」行。
- 未运行：Java 全量测试套件（只跑了受影响的 13 个类，沿用此前各轮做法）；shellcheck（环境未安装）；Python lint（仓库无配置）；PIR 3.0 检查器（运行环境缺 PyYAML，本批次为 2.3.0 旧协议，沿用人工核对）。
- 凭据扫描：`evidence/r8-1-secret-scan.txt`，原始命中 8 处，逐条核对均非凭据：4 处是取证脚本里运行时生成随机口令的源代码和掩码正则，1 处是差异里被删除的占位符 `'your_secret'`，3 处是仓库已提交脚本 `create_runtime_sandbox_role.sql` 写明的本地开发默认口令出现在差异上下文行（HEAD 版本里就有；隔离栈的运行角色沿用了这个默认值，属既有环境状况）。未解释 0 处；摄入密钥、内部令牌、完整连接串、JWT 和未脱敏邮箱 0 命中。本报告和 `state.yaml` 写完后扫描会再跑一次以覆盖它们。

## 阶段进度

- 交付优先 P0，涉及步骤 4 的第一组。本轮为修复派工 2 项（R8-1、R8-2），计划内新交付 0 项。
- 首次实测通过：修复后的 Java 定向测试第一次完整运行即通过；两个评审反例修复后一次通过；反向检查和评审并发反例在锁顺序补充后用最终代码一次通过。真实链路并发探测第一次尝试因取证脚本自身的 `NameError` 中断（不是产品问题），修正脚本后重跑通过，第一次的输出保留。
- 同级待办与恢复条件：AC-4 余下条件（停更行情、指标改名或失效、通知中断与进程重启、异常诊断、多订阅与多桶反向保护）待 A 派工；反向信号范围仍受 D3 待决项约束。AC-5 至 AC-7 待全部 P0 通过后另派。
- 耗时与依据（北京时间）：本轮 12 月 15 日 23:33 接手，12 月 16 日 04:04 送审，约 4 小时 32 分钟。修复前对照约 8 分钟；后端修复约 70 分钟（含交错测试、两次验收修正和锁顺序补充）；前端修复约 5 分钟，当轮验收约 15 分钟；隔离环境部署与回归约 3 小时 15 分钟（00:49–04:02，其中约 1 小时 35 分钟用于改写和补充取证脚本）；主会话终态验收与写报告约 35 分钟（03:37 起，其中约 15 分钟在等页面回放补充）。依据是各证据文件的时间戳和子智能体的起止时间。

## 相对于提示词的偏离

- **锁的范围比派工点名的「开仓与关闭或暂停」多了开启、编辑、删除三处。** 原因见「关键决策」第三条：不加这三处，本轮的改动本身会引入新的死锁可能。
- **评审者的两个脚本原样重跑，没有被改写。** 并发脚本在新代码上不需要插入新的测试，输出从「关闭先完成、留下 NEW」变成「关闭等待建单、最终撤销」。
- **影子订单表一并修改。** 派工点名的是诊断列表和最近执行链路两个区域；影子订单表用同一份标签，有同样的误显示。
- **隔离 Java 重启了两次。** 第一次用的是中间版本的 jar，锁顺序补充后用最终 jar 重启第二次；第一次的记录保留为第 1 次尝试。
- **真实链路并发探测跑了两次，第一次中断。** 第一次是取证脚本自身的 `NameError`，在第一个竞态任务跑完后中断，不是产品问题；输出保留为 `r8-1-concurrent-probe-attempt-1.txt`，修正脚本后重跑通过。两次各建 12 个任务，均已关闭。
- **页面回放先出 48 项结果，后来补充。** 主会话核对关闭条件时发现回放只读了按钮文字，让取证子智能体补上了切换按钮的点击和「运行日志」页签的渲染，结果由 48 项变为 71 项，全部通过；补充前的脚本和输出保留为 `r8-2-review-ui-after-v1.py`、`r8-2-review-ui-after-v1.txt`。
- **三处证据补记行加了来源说明。** 取证执行者在冒烟、时间线两份输出的末尾手工补了 `RESIDUAL_SECRET_SCAN: clean`（包装脚本只把这一行打到控制台），在界面回放输出末尾手工补了 `EXIT=0`。主会话验收时在这三处下方各加了一行说明，原行未改。
- **主会话验收记录做过修正。** Java 复跑记录第一版因为按字节截断多字节字符而编码不合法，改用按字符处理后重新生成；反向检查第一版的 Maven 退出码记错，重跑后修正。
- **`r8-1-regress.txt` 是汇总文件。** 步骤编号与实际执行顺序不同（第 5、6、7 步在第 4 步之前执行），个别时间写作约数；各步的原始输出在对应文件里，主会话复跑的 `r8-1-main-rerun.txt` 带准确时间。

## 未解决问题与风险

- **被守卫拦截的计划保持原状态。** 手动执行被拦截时计划保持 APPROVED，直到 24 小时后过期；自动执行的预检拦截保持 DRAFT。第 7 轮评审已允许保留审批状态，本轮未改。
- **被拒订单回退后的说明文字仍写「需重新预检」。** 第 7 轮评审列为不阻断的建议；本轮按派工保留原幂等约定，没有改这条文案。
- **行锁带来等待，没有超时。** 关闭、开启、冻结、编辑、删除在同一笔交易上要等执行事务结束，执行通常只持锁几十毫秒。没有设置锁超时，等待靠数据库默认行为。交错测试和真实链路并发探测里都没有出现死锁或锁超时。
- **真实链路并发探测只覆盖一种时序。** 12 个竞态任务本次都是关闭或冻结先完成；没有在真实链路上观察到「建单先完成、关闭或冻结随后撤销」，要在真实链路上稳定复现需要在产品代码里加探针，本轮没有加。
- **前端按关键词判断标签。** 以后后端改了「账户已冻结」「交易未开启或已暂停」这两段说明文字，前端标签会退回「等待人工确认」，没有编译期或测试期的联动保护；单元测试固定了这两个关键词。
- **「关联交易不存在」分支仍没有自动化测试。** 加锁时行恰好被删除会返回这条拦截原因，与第 7 轮相同。
- **冻结账户的风险预检仍然放行、冻结期计划不自动派发、冻结时撤销挂单的并发情形只有交错测试覆盖、预检令牌是进程内存储、每日计划上限、取证脚本的时间窗边界。** 均与第 7 轮相同或已有串行验证，本轮未改。
- **隔离环境现状。** 隔离栈保持运行且健康：隔离 Java（pid 2822555）使用 `/tmp/pir-r8-final-build` 下的最终 jar（SHA-256 `869c4ae0…`，与工作区源码一致），撮合引擎 pid 2884458。本轮新建的对象留在隔离库里：交易 81–111，其中 81–110 已关闭，111 是链路检查任务，仍开启，与第 7 轮留下的 80 相同；账户全部 ACTIVE。`/tmp/pir-r8-build`（中间 jar，已不使用）和 `/tmp/pir-r8-final-build`（在用）两个构建目录待批次收尾时清理。
- **外部改动仍在工作区。** `runtime/python/tradepulse_runtime/chart_compute.py`、外部 Java 进程（pid 1745453）、外部前端开发服务器（pid 1820717）和仓库 `target` jar 均未触碰。
- **实盘相关待定事项不变。** 仍见 `state.yaml` 的 `open_questions`。

## 建议评审重点

1. 复核锁顺序：开仓、关闭、开启、冻结、编辑、删除是否都已「交易行优先」，执行这一侧「交易行在计划行之前」是否成立，是否还有别的会写交易行的事务被遗漏。
2. 复核交错测试的区分力：反向检查显示去掉加锁后 7 个场景全部失败。
3. 复核冻结的加锁位置是否早于撤单查询，多笔交易按 id 升序加锁是否足够。
4. 评估前端按原因明细关键词判断标签的做法是否可接受，以及影子订单表一并修改是否恰当。
5. 评估证据限度：真实链路并发探测只观察到一种时序；页面的「恢复」按钮只验证到回调，恢复请求本身由时间线经正式接口验证。
6. 运行日志页签的既有展示：影子单也被列成日志行，事件列显示原始代码 `MANUAL`，真实人工等待的说明列是「—」，冻结期是「账户已冻结，未自动执行」。本轮没有改这里，也没有把它写成人工等待；是否要统一成中文标签请评审裁定。
