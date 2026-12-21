# 实施报告

## 状态

COMPLETED

- 任务：`2026-12-13-001-crypto-trade-lifecycle`，第 21 轮（R21-1 / AC-5、R21-2 / AC-6）
- 执行者：B（ZCode 主会话负责设计、派工、执行验收与关键复跑；`implementer` 子智能体按文件范围实施）
- 派工提示词：`iterations/021/repair-prompt.md`
- 来源评审：`iterations/020/review-report.md`（`CHANGES_REQUESTED`，F-22 至 F-28）
- PIR-Checks: {"R21-1":"PASS","R21-2":"PASS"}

## 摘要

第 21 轮修复第 20 轮独立评审发现的七项问题：真实风控口径（F-23）、准入与发单的一致性（F-26）、停用与回执并发（F-22）、成交级账务（F-24）、完整分页与恢复（F-25）、回报身份校验（F-27）和 `verified` 读回一致性（F-28）。核心是一份落库的 30 秒短期授权（permit）加门禁快照：Java 准入通过后签发；发送前由 Java 的「消费授权」接口在同一事务内加行锁重算门禁、逐段比对快照，全部一致才把意图 `PENDING→SENDING`；Python 只做本地守卫、交易所快照容差比对、调用消费接口，然后发送唯一一次请求。Java 停用按「交易行 → 意图行」加锁并撤销授权，与消费接口在同一批行上串行。

实施中经历两次协议返工，均由执行验收发现并如实记录：其一，最初把原子复核与 CAS 放在 Python 并对门禁表加 `FOR SHARE`，隔离库集成测试以超级用户运行全部通过，但离线全链路在运行时数据库角色 `runtime_executor` 下失败——该角色对门禁表只读，行锁需要 UPDATE 权限；返工后原子步骤移到 Java，运行时权限不变，并新增以该角色跑通发单与对账的回归用例。其二，平仓单的 R20 本地预检会在调用消费接口前锁住账户与持仓行，与 Java 消费事务互相等待形成死锁；返工后调用前不再持有任何门禁表行锁，Java 设 3 秒行锁等待上限并返回可重试的 `ADMISSION_CONSUME_BUSY`，集成测试的假消费服务也按 Java 的方式加锁以便今后能暴露这类问题。

最终：Java 聚焦 146 例、Python 聚焦 184 例、隔离库集成 24 例、Python 全量 1127 例全部通过，离线全链路 13 个场景 215 项检查全部通过。本轮未触碰 AC-7，未连接真实交易所，未使用真实凭据，未发送真实订单；部署级真实提交开关保持默认关闭。

## 工作区与基线

- 任务 ID 和相对批次路径：`2026-12-13-001-crypto-trade-lifecycle` / `pir/2026-12-13-001-crypto-trade-lifecycle`
- 本地任务根目录：`/root/workspace/projects/trade-pulse`
- 提示词基线版本：`e150cba0d20c6d46a14cd9ae812ed52313d69750`（源码）；派工文档基线 `9a5cd55538ea7e65acbc7a21594ba06730756185`
- 开工前拉取后版本：`9a5cd55`（本地 `71f295e` → `9a5cd55`；新增 A 的第 20 轮评审报告、评审证据与第 21 轮派工，均为批次文档，未改源码）
- 本轮提交 SHA：源码提交 `318c2abc8d92c2ea95e438e1770018e7c8aecc1e`（`318c2ab`）；本报告、证据与 `state.yaml` 在其后的独立 PIR 文档提交中，不与源码混在一起
- 仍未提交的源码文件及归属：无。提交后工作区只剩非本任务的未跟踪文件 `pir/2026-12-13-001-crypto-trade-lifecycle/iterations/013/evidence/r13-2-indicator-ref-attempt-4.txt`（未触碰、未提交）
- 批次文档的提交情况：源码提交之后单独提交 `pir/` 第 21 轮文档（报告、证据、`state.yaml` 的 B 字段），不与源码混在同一提交。

## 修改文件

| 相对路径 | 修改归属及内容 | 文件 SHA-256 或 DELETED |
|---|---|---|
| `apps/web/src/features/trades/components/TradeEnableDialog.tsx` | Web implementer；F-28 确认按钮在 loading/错误/`allowed=false` 时禁用 | `07d4486a9459dbaa45c20791867d6210c1ecca60a8b77a0b17f86f6fbc8d9049` |
| `apps/web/src/features/trades/executionFormat.ts` | Web implementer；F-28 新增 `canConfirmRealEnable` | `0beb6533c8242db624acadc0b57e2a87f96e217fcc33fce0fd68b0ba5bf68ead` |
| `apps/web/src/shared/enumLabels.ts` | Web implementer；F-28 补齐 61 个真实准入码中文映射 | `f8ed1f70af28c965531209510355b230b33284de90006d6daf6f56d2153dce11` |
| `apps/web/tests/realExecution.test.ts` | Web implementer；F-28 码表与按钮矩阵测试 | `95a1cb7b1662417001c178207f0ffd510d65f41a63d760751c26c556c135f813` |
| `docs/superpowers/api/2026-12-20-deepcoin-perpetual-real-execution-api.md` | Java implementer（+B 修 1 行示例）；F-28 成功码示例、停用串行化、gate v2 与 consume 接口（含 BUSY、lock_timeout）文档 | `3c742a8da565956855e72667ce59884563d4c81e52ecbfc03b692741475ed90e` |
| `docs/superpowers/specs/2026-12-20-deepcoin-perpetual-real-execution-design.md` | Java implementer；第 16 节第 21 轮补缺（V69、Java consume、锁序、CLOSE 豁免、最小权限与死锁说明） | `5ac9bc43ee27c3a4650b41f21b9ab94d9598f8b0397258af96bb8f745680dd45` |
| `runtime/python/tests/support/execution_gate.py` | Python implementer（新增）；按 Java gate 契约生成测试夹具 | `fed824c35d57946b985ff2cf1d64a609b9e930949d833b40a7017d10d3f140ac` |
| `runtime/python/tests/support/fakes.py` | Python implementer；准入假服务增加 consume 路由（含 BUSY） | `ee2c88cdd70de5393fe88773c17d1e3ce928bac5c5c000e56bbdf7d6481ce6d8` |
| `runtime/python/tests/test_admission_api.py` | Python implementer；authorization 解析与 consume fail-closed 用例 | `cc17ff8e5033c98a1a5a927e6077580b86c8864f043b75ee7f638f44f7f5c524` |
| `runtime/python/tests/test_deepcoin_adapter.py` | Python implementer；余额/持仓读取与 pending/fills/history 分页用例 | `fa88e510694a4e9734ce45246110459b60587fc842e11bf46c4729edbdae01f5` |
| `runtime/python/tests/test_real_execution_integration.py` | Python implementer；隔离库集成：模拟 Java 加锁的假 consume、并发、平仓完整发送、迟到成交、101 笔跨页、runtime_executor 角色用例 | `85739ae857b497af8969d0bdb91a1d21811f3e45b4a902503303d81b78a21b1f` |
| `runtime/python/tests/test_real_execution_state_machine.py` | Python implementer；状态机/恢复/分页/身份/交易所容差/consume 协议（含 BUSY、consume 前无行锁）用例，冻结门禁时钟 | `2861c8ad6231cc9deaf2870c53037ff9f5ff519d12a7e7f5bace4c60e34fd370` |
| `runtime/python/tradepulse_runtime/execution_engine/admission_api.py` | Python implementer（+B 补 consume 超时下限 5 秒）；解析 authorization、`consume_order`、`ADMISSION_CONSUME_BUSY` | `6fcd11cf3c5db571d6ac98793785aef5885f0467506379a08a528f90e11c1a5c` |
| `runtime/python/tradepulse_runtime/execution_engine/db.py` | Python implementer；意图列含 V69 许可列，终态 24 小时回看，booking-held 终态保护，`load_margin_position(for_update=…)` | `266c7710da89044e0f6be768dae4913f330fc107f9aa31af98e0a468aa9bddb5` |
| `runtime/python/tradepulse_runtime/execution_engine/deepcoin.py` | Python implementer；`get_balances/get_positions`、pending/fills/history 完整分页与 fail-closed | `6f1f1c1fc8eefe02a0ed5346702dfeaf0d1b2b8af6c7a0c6535b0f0160f0d990` |
| `runtime/python/tradepulse_runtime/execution_engine/main.py` | Python implementer；订单处理异常分支立即 `conn.rollback()` | `b47ab2410e545929152c132419f4459f57c5f3eaf300cd9fd757ad881d7008e2` |
| `runtime/python/tradepulse_runtime/execution_engine/real_execution.py` | Python implementer；消费流程、平仓预检无锁读取、交易所快照容差比对、UNKNOWN 退避恢复、身份校验、迟到回执与终态保护 | `d16ce15dc8339b8456149e8240cdabf74f14996b85f531ae5615d2427680fd13` |
| `scripts/e2e/deepcoin_fake_server.py` | Python implementer；pending 分页、fills begin/end、history 游标 | `76cae6cdfa030cc49ec2a20ad89460978e0aff2ccf56054285797c668d6785cb` |
| `scripts/e2e/deepcoin_real_chain_check.py` | Python implementer（B 验收提出）；仅场景 8：只降可用余额测保证金不足，新增只降权益测 F-23 风控 | `e2cf70f3520d71334102c0d76b1282879d968e569b253999527c1ec76f88d142` |
| `tradepulse-bootstrap/src/main/java/com/tradepulse/auth/security/SecurityConfig.java` | Java implementer；consume 路由与准入接口同组放行（控制器校验内部令牌） | `92a632e2481fa1ffe204f858e68ee0faf67bf599755c4e5f1913fc9de3c4d61a` |
| `tradepulse-bootstrap/src/main/java/com/tradepulse/exchange/deepcoin/DeepcoinClient.java` | Java implementer；F-25 `listPendingOrders` 完整翻页 | `68df384befe6d707de693f3107d6222a540b8d3b965349122077e75665ab5c7b` |
| `tradepulse-bootstrap/src/main/java/com/tradepulse/exchange/repo/ConnectionRepository.java` | Java implementer；`findByIdForShare` | `246dbe359c069027e480b2f390f83e90e3e4d8a0fc80fbec3f66d6509b16093d` |
| `tradepulse-bootstrap/src/main/java/com/tradepulse/exchange/service/ExchangeConnectionService.java` | Java implementer；F-28 `verified` 读回口径 | `4826251cadde132e2349aef871f5346a09f64d506d44f0d39c521b1e5b8f19d0` |
| `tradepulse-bootstrap/src/main/java/com/tradepulse/execution/AdmissionResult.java` | Java implementer；携带 `riskSnapshot` | `6dbbd7e415ed764f292863ae13ca587d67c3c7ba2d27aaf4fd8df03b6fd4a5e8` |
| `tradepulse-bootstrap/src/main/java/com/tradepulse/execution/api/InternalExecutionAdmissionController.java` | Java implementer；准入返回 authorization，新增 consume 接口（锁异常转 BUSY） | `5aa9e12502e720e3320dd409d8fd408d65e9e966414e0a13f4927dcb2d09b21f` |
| `tradepulse-bootstrap/src/main/java/com/tradepulse/execution/domain/OrderSubmitIntent.java` | Java implementer；映射 V69 的 7 个许可列 | `2aa8245bcc286ce5c96f62936d7adebcbfa1d198e642d9c4a476d31a84a555c3` |
| `tradepulse-bootstrap/src/main/java/com/tradepulse/execution/PermitConsumeResult.java` | Java implementer（新增）；消费结果（含 BUSY） | `e9f359880ee9a998d87fdd97b9158e5dd770c22e3ec9bac9053bdf6f9a86870a` |
| `tradepulse-bootstrap/src/main/java/com/tradepulse/execution/PermitIssueResult.java` | Java implementer（新增）；签发结果 | `b9d185e6a37af282172c42cfcc200068abce07d4fac6579815749838c17290ce` |
| `tradepulse-bootstrap/src/main/java/com/tradepulse/execution/RealExecutionAdmissionService.java` | Java implementer；F-23 交易所风控快照与 `RiskBasis`，平仓路径也带快照 | `c0afa6447ba79ce6293d8cda0b0b5a3ebfb7e997df2a181ec9d0a683c6c92f5e` |
| `tradepulse-bootstrap/src/main/java/com/tradepulse/execution/RealExecutionPermitService.java` | Java implementer（新增）；签发 gate v2、行锁内消费复核与 CAS、`lock_timeout` | `a6e1f2256059ab70d34524edf9e857d6ae7df69bc628a6ad8dc72f60246f549c` |
| `tradepulse-bootstrap/src/main/java/com/tradepulse/execution/RealRiskSnapshot.java` | Java implementer（新增）；交易所只读风控快照 | `4ae5fbf08edd00175d735292eddc24be2553b6dfb031073553d77425e2c183a2` |
| `tradepulse-bootstrap/src/main/java/com/tradepulse/execution/repo/OrderSubmitIntentRepository.java` | Java implementer；行锁查询、消费候选集合与条件更新 | `612385ccfa462f628412dbff5fc18b646a7af5f18ef9eacae10fe88bdb3432f2` |
| `tradepulse-bootstrap/src/main/java/com/tradepulse/paper/domain/Fill.java` | Java implementer；映射 `venue/venue_trade_id/fee_ccy/contracts/realized_pnl` | `a9c4209d20ecdd42567aa4e43f7c9a263fa9b97e5666266e53f5a63641348304` |
| `tradepulse-bootstrap/src/main/java/com/tradepulse/paper/repo/AccountRepository.java` | Java implementer；`findByIdForShare` | `7ea1331044ca9878a36519243ecb72dfb2e9cf245a1a22bcf457baba4f121c7b` |
| `tradepulse-bootstrap/src/main/java/com/tradepulse/paper/repo/PositionRepository.java` | Java implementer；持仓 `FOR SHARE` 查询 | `30cf8604665793ddc89ebf83d21b84b3aba199affad3bf088c693e26565a0f1e` |
| `tradepulse-bootstrap/src/main/java/com/tradepulse/position/repo/ExecutionModeRepository.java` | Java implementer；`findForShare` | `a8f57691e5c4cccdb098e4e94f8966ddda0fd4aad125a17c6a60eeac40e5cb91` |
| `tradepulse-bootstrap/src/main/java/com/tradepulse/position/repo/RiskLimitItemRepository.java` | Java implementer；限额明细 `FOR SHARE` 查询 | `481204c7976d166eb312b53f3376a8b504e1a54573c9e0ca3cfec1c62a46ef40` |
| `tradepulse-bootstrap/src/main/java/com/tradepulse/position/repo/RiskLimitRepository.java` | Java implementer；`findApplicable` 与 `ForShare` 查询 | `4ee7cd3ccaf4ba8d1adb7eb7510973cf37516fb8c414bd2c61637d34ae3eee24` |
| `tradepulse-bootstrap/src/main/java/com/tradepulse/position/repo/RiskStateRepository.java` | Java implementer；`findByIdForShare` | `91e609acb3f441d59d056f94806936235d5776981a3b3cb82e45f4208bf950aa` |
| `tradepulse-bootstrap/src/main/java/com/tradepulse/position/repo/StrategyAllocationRepository.java` | Java implementer；`findByIdForShare` | `0a115e17d37eb13da77654fbb01b622c98fba9894f2aeeb7b8cc742bef152dc0` |
| `tradepulse-bootstrap/src/main/java/com/tradepulse/position/service/OrderRiskEvaluator.java` | Java implementer；`evaluateCoreWithBasis`（F-23） | `7c273da9af73d051ed08e83ade97588a6bce44be6762a2a75ed817f7a2b72ddd` |
| `tradepulse-bootstrap/src/main/java/com/tradepulse/position/service/RiskBasis.java` | Java implementer（新增）；外部风控基准 | `1025935572e9a1bc6312701f231b0f9a2bf0c8eda2697300fc931394792e4910` |
| `tradepulse-bootstrap/src/main/java/com/tradepulse/position/service/StrategyAllocationService.java` | Java implementer（+B 补 5 行非 USDT 费用过滤）；F-24 REAL 按实际 fills 归因 | `981c1d2bec05d8faf86bc14add84df51cb28b7edaf35a32ffb81c2c6806fc90e` |
| `tradepulse-bootstrap/src/main/java/com/tradepulse/strategy/repo/StrategyRepository.java` | Java implementer；`findByIdForShare` | `29e2ba8d7cf66c24b61565a53d3e7edf4fc4111d0856f512a0bac23204b55e22` |
| `tradepulse-bootstrap/src/main/java/com/tradepulse/subscription/repo/StrategySubscriptionRepository.java` | Java implementer；`findByIdForShare` | `ef75d39524bf62518639b51951c17761b29a1643ec9274f24639c6260799fdf3` |
| `tradepulse-bootstrap/src/main/java/com/tradepulse/trade/repo/TradeTaskRepository.java` | Java implementer；`findByIdForShare` | `abb79f200b8d065f16eb3b2beb51ceb34aa172c482d06a6a6c3991c0fd69cf64` |
| `tradepulse-bootstrap/src/main/java/com/tradepulse/trade/service/TradeTaskService.java` | Java implementer；F-22 `disable` 锁意图行、撤销令牌、行锁内复核状态 | `9246c590ddf96b7425c1a5fcd37cb3b9de525b73dcbe2780abbe02ad1f967294` |
| `tradepulse-bootstrap/src/main/resources/db/migration/V69__real_execution_admission_permit.sql` | Java implementer（新增）；`order_submit_intents` 7 个许可列 | `220cd22ec6a2671267b6f837b43818cdfc6844c9c9b68c4eaceca559b5d554f8` |
| `tradepulse-bootstrap/src/test/java/com/tradepulse/exchange/DeepcoinConnectionVerifyApiTest.java` | Java implementer；F-28 读回用例 | `94a00180f93761e24975632eef05f057743950f56af53dcbe92d20c9752740d7` |
| `tradepulse-bootstrap/src/test/java/com/tradepulse/exchange/deepcoin/DeepcoinClientTest.java` | Java implementer；F-25 翻页用例 | `b77e7b2605e64a481a442956cd7ff309576b37d1ad9c9a74c71fa15e4e8dd36c` |
| `tradepulse-bootstrap/src/test/java/com/tradepulse/execution/DeepcoinRealExecutionIntegrationTest.java` | Java implementer；F-22/23/26/28、consume（含 BUSY）、CLOSE 豁免、并发用例 | `adaa8ee53b2868013e96f122dc3dd8d74e9129e2529ea7df047ffe3e51507df1` |
| `tradepulse-bootstrap/src/test/java/com/tradepulse/execution/support/DeepcoinTestServer.java` | Java implementer；分离 `equity` 与 `availBal` | `8249033eaa7272a5e9aee9415ffb43db501eab5923d78fa332921ecdecdb0f3f` |
| `tradepulse-bootstrap/src/test/java/com/tradepulse/position/service/StrategyAllocationFeeRateTest.java` | Java implementer；F-24 实际成交归因用例 | `ba8bda78c12954de9800f5dce47b9d5d656350c1c474527e5727f1cde52c6e4e` |

旧文档的实际修改量（对应 O-1）：`docs/superpowers/api/2026-12-20-deepcoin-perpetual-real-execution-api.md` +76/−7 行；`docs/superpowers/specs/2026-12-20-deepcoin-perpetual-real-execution-design.md` +41/−2 行。未修改 `plan.md`、历史轮次报告、提示词或证据。

## 授权与排除范围

- 本轮只修复 R20-1/R20-2 的阻断发现 F-22 至 F-28 及 O-1/O-2，未扩大产品范围。
- AC-7 仍为 `UNVERIFIED`：用户 2026-12-20 选择「暂不做真实下单」，本轮未访问真实交易所或测试网，未读取用户真实凭据，未使用真实资金。
- 真实执行部署级开关（`TRADEPULSE_DEEPCOIN_REAL_SUBMIT_ARMED`）保持默认关闭；本轮所有运行只用测试凭据、回环假交易所（`scripts/e2e/deepcoin_fake_server.py`）、隔离 PostgreSQL 与 Testcontainers。
- 未实现保护性止损、裸仓兜底与两腿互斥（不在范围）；本报告不构成 `APPROVED` 或「可上线」结论。
- 用户提供的 Deepcoin 凭据未写入仓库、报告、证据、夹具或日志，也未用于任何验收。
- 数据库角色脚本与权限授予未改动（`create_runtime_executor_role.sql` 保持原样）。

## 关键决策与设计

1. **真实风控只取交易所口径（F-23）。** `RealExecutionAdmissionService.VenueAccess.riskSnapshot()` 在一次准入内读取并缓存：`balances[USDT]`（必须恰好一行，`equity>0`、`availBal>=0`）、全部持仓、全部挂单。名义口径：
   - 持仓名义 = `useMargin×lever`（两者都存在且乘积为正），否则 `|pos|×ctVal×markPrice`（`ctVal` 来自已验证的交易所合约规格，`markPrice` 取本地最新收盘价）；
   - 挂单名义 = `sz×ctVal×(px>0 ? px : markPrice)`；
   - `RiskBasis.equity = 交易所权益`，`usedByLayer[UNCLASSIFIED] = Σ持仓名义 + Σ挂单名义`，`usedByInstrument[市场标的]` 按名义累计；
   - `OrderRiskEvaluator.evaluateCoreWithBasis` 在 `basis != null` 时权益、分层暴露、标的暴露、`riskTracker.observe`、`breachDetector.detect` 全部用交易所口径，不再读取本地 `cash`、`valuation.equityOf(account)`、`allocation.allocatedAmount` 或本地持仓估值；`basis == null` 时既有 precheck/DIRECT/SIGNAL/PAPER 语义不变；
   - 保证金校验 `估算所需保证金 ≤ 交易所 availBal`；资金桶只保留预算占用校验（`已用 + 本单估算保证金 ≤ allocatedAmount`），不再充当风险分母；
   - 任何字段缺失、非法、余额读取失败、非映射标的缺行情价 → `VENUE_READ_FAILED`，零外部写，不回退本地估算。
2. **短期授权 + Java 原子消费（F-26）。** 新迁移 `V69` 只给 `order_submit_intents` 新增 7 列（token、签发/过期/消费/撤销时间、撤销原因、快照）。
   - 签发：`POST /internal/v1/execution/admission` 在 `allowed=true` 时由 `RealExecutionPermitService.issue` 在事务内 `FOR UPDATE` 锁定 PENDING 意图，签发 32 位大写 hex token（30 秒 TTL）并把 gate v2 快照落库；非 PENDING 返回 `allowed=false` 且不签发；重复调用替换 token，旧 token 立即失效。
   - gate v2 分段（全部是语义字段，不含任何 `updatedAtMicros`）：`task`（含 `sharedBucket/riskPct/maxNotionalPerOrder/maxAutoOrdersPerDay` 等非时间列）、`account`（不含 `cash`）、`connection`（含 `lastVerifiedAtMicros`）、`subscription`（含 `executionJson`）、`strategy`、`riskState`、`riskLimits`（含 `risk_limit_items` 的逐项数值）、`allocation`、`bucket`（含 `usedMargin`）、`executionMode`、`price`（最新 K 线 `openTime/close`）、`localPositions`、`occupancy`（同账户同标的其它交易的持仓与非终态意图）、`exchange`（只读交易所快照，仅供 Python 做容差比对）。
   - 消费：`POST /internal/v1/execution/admission/consume {orderId, token}`，鉴权同准入接口。`RealExecutionPermitService.consume` 在一个事务内按固定锁序执行：`SET LOCAL lock_timeout='3s'` → `trade_tasks FOR SHARE` → 本意图 + occupancy/bucket 候选意图合并为一条 `SELECT … ORDER BY id FOR UPDATE`（加锁前后复核候选集合未变）→ `accounts`、`exchange_connections`、`strategy_subscriptions`、`strategies`、`risk_states`、`risk_limits`（含明细）、`strategy_allocations`、`execution_modes`、`positions` 依次 `FOR SHARE`。锁内校验 token、状态 PENDING、未撤销、未消费、未过期；按同一结构重建 gate（`exchange` 段取库内原值），逐段与签发快照做 JSON 精确相等比较；全部一致才做不可逆条件更新 `state='SENDING'`、`send_attempts+1`、`last_submitted_at`、`admission_consumed_at`（条件含 `state='PENDING' AND consumed IS NULL AND revoked IS NULL`）。事务内不写 `orders` 表、不发起任何交易所 HTTP 请求。
   - 行锁等待超过 3 秒或被数据库判定死锁时，控制器返回 HTTP 200 `{"allowed":false,"code":"ADMISSION_CONSUME_BUSY"}`，意图不变；Python 不拒绝订单，回滚释放认领后等下一轮重试。
   - 比较口径：`bucket` 的 `allocationId/allocatedAmount/status` 精确相等，`usedMargin` 锁内重算后做预算不等式 `usedMargin + 本意图 est_margin ≤ allocatedAmount`（不做 usedMargin 相等，避免同桶后一笔正常订单把先到的订单误判为超预算）；`occupancy` 只含其它交易。
3. **开仓与减仓的显式区分。** OPEN（开仓/加仓）在消费时比较全部分段。CLOSE（`position_effect=CLOSE`）是用户已授权的减仓路径，与准入「平仓只减仓不受限」一致，只比较影响订单可执行性的 `task`（忽略 `enabled` 与 `suspendedReason`；归档仍拒绝）、`account`、`connection`、`price`、`localPositions`，跳过订阅、策略、风控状态与限额、资金桶预算、执行模式与 D3 occupancy。熔断、停用、桶超预算或其它交易新增占用都不阻止平仓；账户冻结、连接变化、归档、本地持仓变化仍拒绝。该规则写在 Java 比较逻辑与两份文档里，不是靠漏检放行。
4. **为什么原子步骤在 Java。** 执行引擎以 `runtime_executor` 角色连库，该角色对 `trade_tasks`、`risk_states` 只有 SELECT，对 `risk_limits`、`strategy_allocations`、`execution_modes` 没有任何权限；PostgreSQL 的 `SELECT … FOR SHARE` 需要 UPDATE 权限。Python 因此不能对门禁表加行锁，也不应获得更多权限。Java 应用角色本来就读写这些表，由它在行锁内完成「复核 + CAS」既满足原子性，又保持最小权限。Python 发单路径现在只读它有权限的表（`order_submit_intents`、`exchange_connections`、`trade_tasks`、`positions` 等），不读 `risk_limits`/`strategy_allocations`/`execution_modes`。
5. **Python 发单路径与「调用消费前不持锁」。** `process_real_order` 全程保持引擎的 claim 事务（`orders` 行 `FOR UPDATE SKIP LOCKED`），不提交也不回滚，因此另一个 worker 不会重复处理同一订单；顺序为：客户端单号 → 准入（必须带 authorization）→ R20 本地守卫 → 订单载荷 → 凭据 → 许可健全性（普通读取意图行：token 一致、PENDING、未撤销、未消费、未过期）→ 交易所快照容差比对 → `consume_order` → 重读意图必须为 SENDING 且已消费且 token 一致 → `orders NEW→SUBMITTED` → 提交 → 发送唯一一次请求 → 回执落库（`expected_state=SENDING`）。从 claim 到调用 consume 之间只持有 `orders` 认领锁：平仓单的本地预检改用 `db.load_margin_position(..., for_update=False)`（默认行为不变，PAPER 与强平路径不受影响），有单测断言 consume 之前除 `orders` 外没有任何行锁。`consume` 的 HTTP 超时取 `max(配置值, 5s)`，保证长于 Java 的 3 秒行锁等待。`consume` 返回不可用时重读意图：已是 SENDING 且已消费（响应丢失）则继续，否则拒绝；`ADMISSION_CONSUME_BUSY` 则回滚等待重试；其它拒绝码直接把订单与意图置 REJECTED、零外部写。主循环处理订单异常时立即回滚，避免中止的事务继续持锁。
6. **交易所快照比对的容差。** 权益含未实现盈亏、可用余额会随资金费和其他成交变化，不能与准入快照做精确相等。Python 规则：`live_equity <= 0` → `EXCHANGE_STATE_UNAVAILABLE`；`live_equity < snap_equity×(1−0.5%)` → `EXCHANGE_STATE_CHANGED`；`live_avail < 0` → 不可用；`live_avail < 本意图 est_margin`（为空或 0 时回退 `live_avail < snap_avail×(1−0.5%)`）→ 已变化；权益与可用上升放行；持仓 `(instId,posSide,contracts)` 与挂单 `clOrdId` 集合精确比较。
7. **停用与回执并发（F-22）。** `TradeTaskService.disable` 在持有 `trade_tasks` 行锁后 `FOR UPDATE` 锁定本交易全部意图行，先撤销令牌（`admission_revoked_at/reason=TASK_DISABLED`），再按行锁内的最新状态处理：PENDING 本地取消；OPEN/PARTIAL 仅在部署开关开启且路由可用时置 `CANCEL_PENDING`；SENDING/UNKNOWN/BOOKING_HELD 状态不动。消费接口与停用在同一批 `trade_tasks`/意图行上互斥：停用先提交则消费看到撤销或 CANCELED 而拒绝；消费先提交则停用的条件更新影响 0 行并看到 SENDING。Python 所有回执写入都带 `expected_state`：Accepted/Rejected/Unknown 只在 `SENDING` 生效；终态只能从非终态集合进入；未确认的 live 不覆盖 `CANCEL_PENDING/CANCEL_SENDING`。撤单仍只发一次（`CANCEL_PENDING→CANCEL_SENDING` CAS）。
8. **成交级账务（F-24）。** Python `db.apply_perp_fill` 以 `venue + venue_trade_id` 唯一键幂等入账，按实际 `fillSz/fillPx/fee/feeCcy` 更新成交、持仓、保证金、现金与意图累计；非 USDT 计价费用或超量成交进入 `BOOKING_HELD` 并保留回执。Java `StrategyAllocationService.realizedFor` 把订单分为 REAL（`venue=DEEPCOIN && mode=LIVE`）与 PAPER：REAL 只累加 `fills.fee` 与 `fills.realized_pnl`（含部分成交后撤单的订单），`closedTrades` 为有成交的去重 CLOSE 订单数，`wins` 为其已实现盈亏合计 >0 的订单数；非 USDT 计价费用的成交不参与 USDT 口径合计；PAPER 保持原 FIFO + 账户 `feeRate` 估算。
9. **完整分页与恢复（F-25）。** Java `listPendingOrders` 按 `index=1..N, limit=100` 翻页，页长 <100 停止，20 页仍满则抛异常按 fail-closed 处理。Python：`list_pending` 同样按 index 翻页（1000 页上限）；`list_fills` 以 `[意图创建时间, 现在]` 为窗口，页满则二分时间窗，按 `tradeId` 去重，时间戳越界或行数超限返回失败；`list_history` 以 `after=上一页最后 ordId` 为游标，游标不前进或 1000 页仍满返回失败。终态只在本地已入账成交量 ≥ 合约数时设定；交易所报 FILLED/CANCELED 而本地成交不完整时置 `BOOKING_HELD(FILLS_INCOMPLETE)`。UNKNOWN 恢复按 `5/15/60/300/900/3600` 秒退避重试，同一意图永不重发。
10. **回报身份校验（F-27）。** 绑定 `ordId`、恢复成交或记账前校验 `ordId/instId/clOrdId/side/posSide/ordType/sz` 与意图一致；不一致记 `IDENTITY_MISMATCH` 并保留回执，不绑定、不记账、不转终态。
11. **`verified` 读回（F-28）。** 所有连接响应统一为 `status==ACTIVE && statusReason==null && lastVerifiedAt!=null`；文档示例改为成功码 `REAL_SUBMIT_ARMED` 并补齐授权协议；Web 补齐 61 个准入码（26 个通过码 + 29 个失败码 + 许可码）的中文映射，确认按钮在 loading、错误或 `allowed=false` 时禁用。

## 本轮必达结果自验

| 本轮必达项 / 批次 AC | 验证入口、输入与命令 | 预期与实测结果 | 判定 | 证据位置 |
|---|---|---|---|---|
| R21-1.1 / AC-5（F-23） | Java `DeepcoinRealExecutionIntegrationTest.riskBasis_*`、`marginInsufficient_blocked`；离线全链路场景 8 | 仅改 LIVE 手工 cash=1、`riskStateService.reset`、静态分配额 10000 时 REAL 准入仍通过且权益取交易所 100000；交易所权益降到 5000 → `RISK_LIMIT_BREACH`；余额读取失败 → `VENUE_READ_FAILED`；可用 1 → `MARGIN_INSUFFICIENT`。原 R20-1 准入矩阵保留通过。全链路：可用余额 1 → `MARGIN_INSUFFICIENT`；权益 500、可用充足 → `RISK_LIMIT_BREACH`，均零写请求 | PASS | `evidence/r21-main-java-focused.txt`、`evidence/r21-main-chain-console.txt` |
| R21-1.2 / AC-5（F-26） | Java `rest_consumePermit_*`（逐项门禁变化、令牌状态、CLOSE 豁免）与 `disable_*`、`consume_*` 并发用例；Python 协议用例；隔离库并发用例；离线全链路 | 签发后账户冻结、连接/策略/订阅变化、熔断/冷却、限额数值变化、资金桶与执行模式变化、新 K 线、本地持仓变化、其它交易占用、桶超预算均在 CAS 前拒绝且零交易所写、意图保持 PENDING；token 错误/过期/撤销/已消费拒绝；平仓在熔断/停用/桶超预算/新增占用下仍可发送；行锁被占时返回可重试 BUSY。全链路 13 场景 215 项全部通过 | PASS | `evidence/r21-main-java-focused.txt`、`evidence/r21-main-python-focused.txt`、`evidence/r21-main-python-integration.txt`、`evidence/r21-main-chain-console.txt` |
| R21-1.3 / AC-5（F-28） | Java `DeepcoinConnectionVerifyApiTest`；Web `node --test`、`tsc --noEmit`、eslint、`npm run build` | 网络不可达后 GET `verified=false`，恢复后 `true`；文档成功码修正；61 个码全部有中文映射；按钮矩阵通过 | PASS | `evidence/r21-main-java-focused.txt`、`evidence/r21-web-node-test.txt`、`evidence/r21-web-tsc.txt`、`evidence/r21-main-web-eslint.txt`、`evidence/r21-main-web-build.txt` |
| R21-1.4 / AC-5（不回归） | 离线全链路场景 6/7/8/9/11；`DeepcoinRealExecutionDisarmedTest`、`RealExecutionStructureGuardTest` | 影子默认、真实开关关闭、旧任务保持影子、D3 与来源不明拒绝保持；全链路 215/215 | PASS | `evidence/r21-main-chain-console.txt`、`evidence/r21-main-java-full.txt` |
| R21-2.1 / AC-6（F-22） | Java `disable_waitsForConcurrentPythonCas_andRechecksStateUnderRowLock`、`disable_rowLockSerializesConcurrentPythonCas_toZeroUpdatedRows`、consume 与停用并发用例；Python 隔离库 `test_consume_waits_for_intent_row_lock_then_rejects_revoked_intent`、`test_consume_cas_sending_prevents_java_disable_cas`、迟到回执与撤单用例 | 真实数据库行锁下停用等待意图锁并按最新状态复核；消费先提交时 CAS 影响 0 行；CANCEL_PENDING 不被 Accepted/Rejected/Unknown 覆盖；FILLED/CANCELED 不被迟到回执降级；撤单只发一次。全链路场景 13 双引擎竞争恰好 1 次下单、`send_attempts==1` | PASS | 同上 |
| R21-2.2 / AC-6（F-24） | Java `StrategyAllocationFeeRateTest`；Python `test_open_then_partial_close_and_full_close_accounting`、`test_partial_fill_then_cancel_preserves_filled_part`、`test_duplicate_fill_push_does_not_double_book`、`test_terminal_intent_late_fill_booked_once_pg`、`test_apply_perp_fill_books_held_for_non_usdt_and_overfill` | REAL 归因只取实际成交，数值见下文独立算例；重复/迟到成交只入账一次；非 USDT 费用挂起 | PASS | `evidence/r21-main-java-focused.txt`、`evidence/r21-main-python-integration.txt` |
| R21-2.3 / AC-6（F-25） | Python `test_unknown_recovers_with_over_100_fills_pg`、`test_unknown_pending_over_100_finds_target`、`test_unknown_empty_first_round_recovers_in_later_round`、`test_unknown_three_misses_keeps_unknown_and_retries_with_backoff`、适配器分页用例；Java `DeepcoinClientTest` | 目标在第 2 页仍全部入账且终态在成交完整后才设定；首页空后下一轮恢复；三阶段均空后保持 UNKNOWN 并退避重试、POST 始终 1；超页上限 fail-closed | PASS | `evidence/r21-main-python-focused.txt`、`evidence/r21-main-python-integration.txt`、`evidence/r21-main-java-focused.txt` |
| R21-2.4 / AC-6（F-27） | Python `test_unknown_order_row_identity_mismatch_not_bound`、`test_unknown_fill_identity_mismatch_not_bound_or_booked`、`test_bound_order_identity_mismatch_does_not_transition_or_book`、`test_bound_fill_identity_mismatch_does_not_book` | 身份不一致时不绑定、不记账、不转终态 | PASS | `evidence/r21-main-python-focused.txt` |
| R21-2.5 / AC-6（不回归） | 离线全链路 13 场景；Java 全量；Python 全量 | 全链路 215/215；Java 1443 run / 0 fail / 0 error / 0 skip，BUILD SUCCESS（185 个测试类，含跨语言契约测试；日志结尾有一条 surefire fork 退出延迟提示，不影响结果）；Python 1127 passed / 3 skipped | PASS | `evidence/r21-main-chain-console.txt`、`evidence/r21-main-java-full.txt`、`evidence/r21-main-python-full-pg.txt` |
| 运行时角色与锁冲突回归护栏 | Python `test_runtime_executor_role_can_claim_process_and_reconcile`（开仓 + 平仓）、`test_close_order_send_sending_to_open_with_one_post`；Java `consume_accountRowLockWait_returnsBusyThenRetriesAllowed`、`consume_positionRowLockWait_returnsBusyThenRetriesAllowed` | 以 `runtime_executor` 最小权限完成开仓与平仓的 claim、准入、消费、发送、对账与入账，无 permission denied；行锁被占时约 3 秒返回 BUSY、释放后重试成功 | PASS | `evidence/r21-main-python-integration.txt`、`evidence/r21-main-java-focused.txt` |

## F-22 至 F-28 与 O-1/O-2 逐项关闭证据

| 发现 | 关闭方式（代码位置） | 确定性测试与证据 |
|---|---|---|
| F-22 停用/回执互相覆盖 | `tradepulse-bootstrap/.../trade/service/TradeTaskService.java`（`disable`：交易行锁后意图行锁、撤销令牌、行锁内复核状态）；`execution/repo/OrderSubmitIntentRepository.java`（`findByTradeTaskIdForUpdate`、消费 CAS 条件更新）；`runtime/python/.../execution_engine/real_execution.py`（`_persist_place_result`、`_set_terminal_state`、`_sync_bound_intent` 均带 `expected_state`） | Java 两个真实库行锁用例 + consume 与停用并发用例；Python 两个隔离库双连接用例；`test_late_accepted_never_overwrites_terminal_or_binds`、`test_late_rejected_or_unknown_does_not_overwrite_cancel_pending` |
| F-23 本地现金/静态额度当真实风控分母 | `RealExecutionAdmissionService.java`（`riskBasisOf`、`riskSnapshot`）；`position/service/OrderRiskEvaluator.java`（`evaluateCoreWithBasis`）；新增 `execution/RealRiskSnapshot.java`、`position/service/RiskBasis.java` | `riskBasis_ignoresLocalCashAllocationAndReset_usesExchangeEquity`、`riskBasis_balancesReadFailureReturnsVenueReadFailed`；全链路场景 8 |
| F-24 按订单计划量估算 P&L/费用 | `position/service/StrategyAllocationService.java`（`realizedFor` REAL 分支）；`paper/domain/Fill.java`（映射 `venue/venue_trade_id/fee_ccy/contracts/realized_pnl`）；`db.py`（`apply_perp_fill`） | `StrategyAllocationFeeRateTest` 5 例；Python 账务集成用例与下文算例 |
| F-25 单页即终态、UNKNOWN 一次空页即停止 | `exchange/deepcoin/DeepcoinClient.java`（`listPendingOrders` 完整翻页）；`deepcoin.py`（`list_pending/list_fills/list_history`）；`real_execution.py`（终态前成交完整性、`FILLS_INCOMPLETE`、UNKNOWN 退避、终态 24 小时回看补账） | 分页/恢复用例；Java `DeepcoinClientTest` 多页与超限；全链路场景 3（超时/断连/重启恢复、零重发） |
| F-26 准入与发单之间无一致性协议 | 新增 `execution/RealExecutionPermitService.java`（签发 + 消费）、`PermitIssueResult.java`、`PermitConsumeResult.java`、`V69__real_execution_admission_permit.sql`；`execution/api/InternalExecutionAdmissionController.java`（`/admission` 返回 authorization，新增 `/admission/consume`）；`auth/security/SecurityConfig.java`（consume 路由与准入同组）；各门禁表仓储的 `ForShare` 查询；`admission_api.py`（`consume_order`）；`real_execution.py`（`process_real_order`） | Java consume 用例；Python 协议用例；隔离库并发用例与角色用例；离线全链路 |
| F-27 直接用首行 `ordId` 绑定 | `real_execution.py`（`_fill_identity_problem`、`_order_identity_problem` 及调用点） | 四个身份不匹配用例 |
| F-28 `verified` 读回、文档示例、前端映射与按钮 | `exchange/service/ExchangeConnectionService.java`（`toResponse`）；API 文档 +76/−7；设计文档 +41/−2；`apps/web/src/shared/enumLabels.ts`；`apps/web/src/features/trades/executionFormat.ts`（`canConfirmRealEnable`）；`apps/web/src/features/trades/components/TradeEnableDialog.tsx` | `DeepcoinConnectionVerifyApiTest`；`apps/web/tests/realExecution.test.ts` |
| O-1 报告对旧文档修改行数不实 | 本报告按 `git diff --numstat` 如实列出两个文档的增删行数 | 见「修改文件」节 |
| O-2 不应提交的未跟踪产物 | `tradepulse-bootstrap/%SystemDrive%/` 磁盘上不存在、未被跟踪，提交清单逐项核对 | `git status --short --untracked-files=all` |

## 实际命令与结果

| # | 命令 | 结果 | 证据 |
|---|---|---|---|
| 1 | `mvn -o -B -pl tradepulse-bootstrap -Dtest=DeepcoinRealExecutionIntegrationTest,DeepcoinConnectionVerifyApiTest,StrategyAllocationFeeRateTest,DeepcoinClientTest,DeepcoinRealExecutionDisarmedTest,RealExecutionStructureGuardTest,DeepcoinRealExecutionContractTest test` | 146 run / 0 fail / 0 error / 0 skip，BUILD SUCCESS（含跨语言契约测试，其内部拉起 Python 集成测试） | `evidence/r21-main-java-focused.txt` |
| 2 | `mvn -o -B -pl tradepulse-bootstrap test` | 1443 run / 0 fail / 0 error / 0 skip，BUILD SUCCESS（185 个测试类，含跨语言契约测试；日志结尾有一条 surefire fork 退出延迟提示，不影响结果） | `evidence/r21-main-java-full.txt` |
| 3 | `.venv/bin/python -m pytest -q -rs tests/test_admission_api.py tests/test_deepcoin_adapter.py tests/test_real_execution_state_machine.py tests/test_deepcoin_fake_server.py tests/test_real_execution_legacy_isolation.py` | 184 passed | `evidence/r21-main-python-focused.txt` |
| 4 | `PG_DSN=<隔离库> .venv/bin/python -m pytest -q -rs tests/test_real_execution_integration.py -m integration` | 24 passed | `evidence/r21-main-python-integration.txt` |
| 5 | `PG_DSN=<隔离库> .venv/bin/python -m pytest -q -rs`（Python 全量） | 1127 passed / 3 skipped（跳过均为既有环境数据缺失：本地无 807 根 ETH 日线、runtime_sandbox 角色未建、无 ACTIVE up-bar 策略） | `evidence/r21-main-python-full-pg.txt` |
| 6 | `node --experimental-strip-types --test tests/*.test.ts` | 464 tests：463 pass / 0 fail / 1 skip | `evidence/r21-web-node-test.txt` |
| 7 | `npx tsc --noEmit`；`npx eslint <4 个改动文件>`；`npm run build` | 均 exit 0（构建仅有既有的 chunk 体积提示） | `evidence/r21-web-tsc.txt`、`r21-main-web-eslint.txt`、`r21-main-web-build.txt` |
| 8 | 临时目录源码快照 `mvn -o -B -pl tradepulse-bootstrap -DskipTests package` | BUILD SUCCESS，jar sha256 `7d05cda6bd981d54783242a3ce3f74625f44edd8e779ddeb4baf7c613ed5da24` | `evidence/r21-main-chain-build.txt` |
| 9 | `runtime/python/.venv/bin/python scripts/e2e/deepcoin_real_chain_check.py --jar <r21 jar> --out /tmp/r21-chain-out` | 13 个场景全部通过：SUMMARY total=215 pass=215 fail=0 exit=0 | `evidence/r21-main-chain-console.txt`、`r21-main-chain-report.txt`、`r21-main-chain-accounting.txt` |

隔离 PostgreSQL：一次性容器 `tradepulse-r21-pg`（`postgres:16-alpine`，`127.0.0.1:55436`），用 `psql` 依次应用 `V1..V69` 共 69 个迁移文件；全链路使用脚本自建的一次性容器 `tradepulse-r20-chain`（`127.0.0.1:55434`，Flyway 由 jar 启动时执行，引擎以 `runtime_executor` 角色连库）。两者都只含测试数据，运行结束后删除。

打包说明：仓库 `tradepulse-bootstrap/target/tradepulse-bootstrap-0.1.0-SNAPSHOT.jar` 正被一个常驻 Java 进程使用，本轮没有在仓库内执行 `mvn package`，而是把当前源码快照（`git ls-files` 加本轮新增文件）复制到 `/tmp/r21-build` 后打包，`tradepulse-bootstrap/src` 与工作区逐文件一致（`diff -rq` 无输出）。

## 返工记录（如实）

1. **首次实现（Python 原子复核）。** Python 在 CAS 前对 `trade_tasks`、`accounts`、`exchange_connections`、`strategy_subscriptions`、`strategies`、`risk_states`、`risk_limits`、`strategy_allocations`、`execution_modes`、`positions` 加 `FOR SHARE` 并读取。隔离库集成测试以超级用户运行 22 例全部通过；该版本 Java 全量 1413 例通过（返工前结果，仅作过程记录）。
2. **离线全链路失败（运行时角色）。** 用 r21 jar 跑 `deepcoin_real_chain_check.py`，场景 1 中订单与 PENDING 意图创建正常但意图始终未到 OPEN（45 秒超时）。根因：引擎以 `runtime_executor` 角色运行，`FOR SHARE` 对只读表报 `permission denied`，且该角色对 `risk_limits`、`strategy_allocations`、`execution_modes` 无任何权限。已在隔离库用同等权限的角色复现确认（`SELECT … FOR SHARE` → `permission denied for table trade_tasks`；三张表普通 SELECT 同样被拒）。前一次集成测试通过的原因是测试全部使用超级用户连接。
3. **第一次返工。** 原子复核与 CAS 移到 Java（`consume` 接口）；Python 删除 `load_send_gate`、`real_position_occupancy`、`bucket_budget_state`、`claim_submit_intent_sending` 与对应门禁比较代码，不再读这三张表、不再对门禁表加锁；新增 `runtime_executor` 角色集成用例作为回归护栏；角色脚本与授权未改。
4. **第二次全链路（场景 8 夹具）。** 场景 1、11、4、6 通过（`evidence/r21-main-chain-attempt-1.txt`），场景 8 失败：脚本把假交易所的权益与可用余额一起降到 1，F-23 之后风控以交易所权益为分母，先于保证金检查触发 `RISK_LIMIT_BREACH`。这是 F-23 的预期行为；脚本改为只降可用余额验证 `MARGIN_INSUFFICIENT`，并新增「只降权益 → RISK_LIMIT_BREACH」一步作为 F-23 的全链路证据。
5. **第三次全链路（平仓死锁）。** 场景 1、11、4、6、8 通过（`evidence/r21-main-chain-attempt-2.txt`），场景 2 的平仓单始终未到 REJECTED。用 `--keep` 保留现场复现（`evidence/r21-main-chain-s2-deadlock.txt`）：引擎日志显示订单 2 在 consume 之后崩溃，数据库日志显示死锁——引擎事务先执行了 R20 平仓预检的 `SELECT cash FROM accounts … FOR UPDATE`，带着账户行锁调用 consume；Java consume 持有意图行锁并等待同一账户行的 `FOR SHARE`；引擎等 consume 到 HTTP 超时后去更新意图行，形成环。数据库中止引擎事务后 Java 完成消费把意图置 SENDING，订单永远不会再发。隔离库测试没发现，是因为测试里的假 consume 只做意图 CAS、不加账户/持仓锁。
6. **第二次返工。** 平仓预检改为无锁读取（`load_margin_position(..., for_update=False)`），并以单测断言 consume 之前除 `orders` 认领锁外没有行锁；Java consume 事务 `SET LOCAL lock_timeout='3s'`，锁等待超时或死锁返回可重试的 `ADMISSION_CONSUME_BUSY`，Python 收到后回滚等待重试而不拒绝；Python consume 的 HTTP 超时取 `max(配置, 5s)`；主循环订单异常后立即回滚；隔离库假 consume 改为先 `SET LOCAL lock_timeout='3s'` 并对账户、持仓行 `FOR SHARE`，再执行 CAS；新增平仓单完整发送用例与 BUSY 用例。最终全链路 215/215 通过。
7. **验收中发现并修复的其它问题。** Python 跨语言键名不一致（`riskState` 段缺键被当成已熔断）；交易所快照精确相等比较在有持仓时几乎必然拒绝；成交查询默认 1970 年起的时间窗；状态机单测在导入时取 `now`，全量运行时 30 秒授权过期导致 37 例失败。以上均已在最终代码与测试中修复。

## 隔离并发、分页与故障注入结果

- **并发（真实数据库）。** Java：主线程事务持意图行锁并模拟 CAS `PENDING→SENDING`，`disable` 在 400ms 后仍未完成，释放后读到 SENDING、不再本地取消、令牌已撤销；反向用例中 Java 持锁先取消，并发 CAS 等待后影响 0 行。消费接口：线程持 `trade_tasks FOR UPDATE` 与意图行锁并写入撤销未提交时，consume 阻塞，提交后返回已撤销；consume 先提交后停用的条件更新影响 0 行；同资金桶两笔并发 consume 均允许；另一事务持 `accounts` 或 `positions` 行 `FOR UPDATE` 时 consume 约 3 秒返回 BUSY、意图不变、释放后重试成功。Python（隔离库双连接）：连接 B 持意图行锁并写入撤销+CANCELED 未提交，线程 A 的发单流程在 consume CAS 上阻塞（`pg_stat_activity` 锁等待），B 提交后 A 零 POST、意图 CANCELED、订单 REJECTED；线程 A 的 consume CAS 先提交 SENDING 后，B 的停用条件更新影响 0 行、`send_attempts==1`；BUSY 时订单仍 NEW、意图 PENDING、无 REJECTED、零 POST，下一轮可正常发送。
- **运行时角色。** 以 `runtime_executor` 角色完成开仓与平仓的 claim、准入、消费、发送、对账与成交入账，POST 各恰好 1 次，无 permission denied。
- **迟到与重复。** FILLED/CANCELED 后迟到回执不覆盖终态、不绑定；CANCEL_PENDING 后 Accepted/Rejected/Unknown 不覆盖；终态后新 `tradeId` 成交入账一次，重复对账与重复推送不重复入账（唯一键去重）。
- **分页。** 假交易所注入 100 笔其它订单成交 + 目标订单 101 笔成交且目标 `ordId` 不在首页，恢复时 101 笔全部入账，期间意图保持 UNKNOWN，完成后才转 FILLED；pending >100 条时目标在第 2 页仍被找到；适配器层 120 pending / 150 fills / 150 history 手工验证。
- **故障注入。** 超时与断连 → UNKNOWN、POST 恒为 1；三阶段查询为空 → 保持 UNKNOWN 并按退避重试；余额读取失败、交易所读失败、行情过期、账户冻结、熔断/冷却、限额变更、桶预算超限均在 CAS 前拒绝；consume 不可用且意图仍 PENDING → 拒绝；consume 响应丢失但库内已 SENDING → 只发送一次。
- **跨语言端到端。** 离线全链路 13 个场景 215 项检查全部通过：正常受理与成交、明确拒绝、超时/断连/重启恢复、重复成交、平仓挂单与撤单与停用并平仓、D3 冲突、来源不明持仓/挂单、杠杆/余额/权益不足、关闭武装开关、停用阻止新单、旧影子路径、零外部写聚合审计（10 个 clOrdId 各恰好 1 次下单、`send_attempts` 绝无 >1、无非预期写请求、基址均为回环、日志无凭据）、双引擎竞争恰好 1 次下单。

## 独立数值账务例子

隔离库集成用例 `test_open_then_partial_close_and_full_close_accounting`（ctVal=0.001，杠杆 5，初始现金 1000，taker 费由假交易所按笔回报）：

| 步骤 | 成交 | 独立计算 | 库内实测 |
|---|---|---|---|
| 开多 | 3 张 @100000，费 0.09 | 名义 3×0.001×100000=300；保证金 300/5=60；现金 1000−60−0.09=939.91 | 持仓 0.003，保证金 60，现金 939.91 |
| 平多 1 张 | 1 张 @110000，费 0.033 | 已实现 (110000−100000)×0.001=10；释放保证金 20；现金 939.91+20+10−0.033=969.877 | `realized_pnl=10`，持仓 0.002，保证金 40 |
| 平多 2 张 | 2 张 @110000，费 0.066 | 已实现 (110000−100000)×0.002=20；释放 40；现金 969.877+40+20−0.066=1029.811 | `realized_pnl=20`，持仓清空，现金 1029.811 = 1000+30−0.189 |

多笔成交用例：1 张 @100000（费 0.03）+ 2 张 @110000（费 0.066）→ `avg_fill_px=(100000+220000)/3=106666.666…`，`fee_total=0.096`，保证金 (100+220)/5=64，现金 1000−64−0.096=935.904。

全链路独立 Decimal 对账（`evidence/r21-main-chain-accounting.txt`，34 项全部 PASS；ctVal=0.001，初始现金 100000）：

- BTC（杠杆 2）：4 张 @101000 费 0.10 → 保证金 202、现金 99797.9；再 10 张 @102000 费 0.25 → 14 张均价 (4×101000+10×102000)/14=101714.2857…，保证金合计 712，现金 100000−(202+0.10)−(510+0.25)=99287.65，费用合计 0.35。平 1 张 @102500：释放 712×0.001/0.014=50.857142…，已实现 (102500−101714.2857…)×0.001=0.785714…，现金 99339.242857…。
- ETH（杠杆 2，A5 独立账户）：400 张 @3000 费 0.10 → 名义 1200、保证金 600、现金 99399.9；部分平 100 张 @3030 费 0.05 → 释放 150、已实现 3、现金 99552.85，撤单保留剩余 300 张；停用并平仓 300 张 @3060 费 0.20 → 释放 450、已实现 18、持仓清零、现金 100020.65。

Java 侧 `StrategyAllocationFeeRateTest` 以实际 `fills.fee/realized_pnl` 核对 REAL 归因，并覆盖部分成交后撤单与 PAPER 合并。

## 迁移与回滚

- `V69__real_execution_admission_permit.sql` 只对 `order_submit_intents` 新增 7 个可空列与注释，不改历史迁移、不回填数据。回滚（如需）：`ALTER TABLE order_submit_intents DROP COLUMN admission_token, DROP COLUMN admission_issued_at, DROP COLUMN admission_expires_at, DROP COLUMN admission_consumed_at, DROP COLUMN admission_revoked_at, DROP COLUMN admission_revoked_reason, DROP COLUMN admission_snapshot;` 回滚后旧代码可运行，但 Python 发单路径会因缺少授权而拒绝所有真实发送（fail-closed）。

## 时间

- A 的派工预估：提示词未给出时间预估（缺失）。
- 开工预估：约 240 分钟（180–360）。实际超出预估，主要因为两次协议返工与随之重跑的全部验证。
- 开工时间：2026-12-21T04:45:00+08:00
- 结束时间：2026-12-21T08:22:00+08:00
- 有效工作时间（分钟）：约 120
- 其中等待子代理或后台任务的时间（分钟）：约 105（Java 全量两次、离线全链路五次、临时目录打包四次；子代理实施期间主会话并行做代码审阅与报告，不计入等待）。
- 主要耗时去向：跨语言授权协议设计与两次调整、Python 状态机与分页改造、验收返工（键契约、容差、时间窗、测试时钟、运行时角色、平仓死锁）、串行重型验证。

## 后台任务与子代理

| 编号 | 类型（子代理／后台任务） | 目的及写入范围 | 启动时间 | 预计耗时 | 状态 | 结果核验与证据位置 |
|---|---|---|---|---|---|---|
| agent_5783d6de | 子代理 implementer | Java/迁移/契约文档 F-22/23/24/25/26/28；`tradepulse-bootstrap/**`、`docs/superpowers/**` | 约 04:55 | 约 60 分钟 | 已完成（首次 35.7 分钟，consume 返工 22.3 分钟，CLOSE 豁免 3.7 分钟，锁等待 4.0 分钟） | 主会话 `git status`/`git diff --stat` 核对范围一致，复跑 Java 聚焦与全量 |
| agent_390a7a4e | 子代理 implementer | Python 状态机/分页/消费流程；`runtime/python/**`、`scripts/e2e/deepcoin_fake_server.py`、`scripts/e2e/deepcoin_real_chain_check.py`（仅场景 8） | 约 04:55 | 约 60 分钟 | 已完成（首次 36.8 分钟，返修 9.6、5.1、18.7、11.3、9.6 分钟） | 主会话复跑 Python 聚焦、隔离库集成与全量 |
| agent_a05ec173 | 子代理 implementer | Web F-28；`apps/web/**` | 约 04:55 | 约 20 分钟 | 已完成 | 主会话复跑 node 测试、tsc、eslint、build |
| exec_96544da6 / exec_6097a21c | 后台任务 | 首版 Java 聚焦与全量 | 05:31 / 05:38 | 5 / 30 分钟 | 已完成 exit 0（返工前结果，仅作过程记录，已被最终复跑取代） | 返工前 115/0/0/0、1413/0/0/0 |
| exec_ac6562ba / exec_4b62b623 | 后台任务 | Java 聚焦（含契约测试），第一次返工后与最终树 | 06:58 / 07:40 | 6 分钟 | 已完成 exit 0 | 144/0/0/0；最终 146/0/0/0 |
| exec_56f0722e | 后台任务 | 第一次返工后的 Java 全量 | 07:00 | 30 分钟 | 在发现平仓死锁后由主会话主动停止（未作为证据） | — |
| exec_8d9ae740 | 后台任务 | 最终树 Java 全量 | 07:51 | 30 分钟 | 已完成 exit 0 | 1443 run / 0 fail / 0 error / 0 skip，BUILD SUCCESS（185 个测试类，含跨语言契约测试；日志结尾有一条 surefire fork 退出延迟提示，不影响结果） |
| exec_3acc6d3d 等 | 后台任务 | 临时目录打包 ×4 | 06:08 起 | 3 分钟/次 | 已完成 exit 0 | jar 内含 V69 与新增类 |
| exec_7b971e07 / exec_d2062e55 / exec_bfb3c812 / exec_d00bdfe7 / exec_a299234a | 后台任务 | 离线全链路：① Python 行锁在运行时角色下失败；② 场景 8 夹具；③ 场景 2 平仓死锁；④ 场景 2 保留现场复现；⑤ 最终 | 06:16 起 | 2–12 分钟/次，最终 11 分钟 | ①②③④ 已定位并修复，⑤ 已完成 exit 0 | attempt-1、attempt-2、s2-deadlock、最终 console/report/accounting |

送审前没有「运行中」的任务；一次性容器 `tradepulse-r21-pg` 与 `/tmp/r21-build`、`/tmp/r21-chain-out` 在提交前删除。

## 阶段进度

第 21 轮为缺陷修复轮：R21-1（AC-5）与 R21-2（AC-6）的全部阻断项与建议项均已实施并自验。

## 相对于提示词的偏离

- 打包未在仓库内执行 `mvn package`，改为临时目录源码快照打包（原因见「实际命令与结果」）。产物等价，不影响验证结论。
- 全链路脚本 `deepcoin_real_chain_check.py` 只改了场景 8 的夹具与断言（只降可用余额验证 `MARGIN_INSUFFICIENT`，新增只降权益验证 `RISK_LIMIT_BREACH`），其余场景未改。
- `execution_engine/main.py` 订单异常分支增加一行 `conn.rollback()`（死锁事故中中止的事务曾继续持锁到外层处理）；`db.load_margin_position` 新增 `for_update` 参数（默认 `True`，仅真实执行的平仓预检传 `False`）；`admission_api.consume_order` 的超时下限 5 秒。均属返工的必要改动。
- 无其他偏离。

## 未解决问题与风险

- **AC-7 未验证。** 不使用真实凭据、不连接真实交易所、不发送真实订单；本报告不构成上线许可。
- **交易所分页契约未对真实接口验证。** `orders-pending` 的 `index/limit`、`fills` 的 `begin/end`、`orders-history` 的 `after` 游标语义按官方文档假设实现，并在假交易所上验证；真实接口若语义不同会表现为 fail-closed（拒绝或保持待核对），不会静默截断。授权阶段需用只读接口确认。
- **非映射标的持仓依赖本地行情。** 账户若持有 BTC/ETH 以外的永续持仓且交易所未返回 `useMargin/lever`，因缺本地行情价而 `VENUE_READ_FAILED`（fail-closed）。
- **消费接口的精确相等会拒绝非实质性变化。** OPEN 订单在签发后 30 秒内只要最新 K 线、订阅 `executionJson`、连接复核时间等任一语义字段变化就会被拒（订单 REJECTED，需下一次信号重建）。信号在 K 线边界后立即产生，下一根 K 线至少 5 分钟后，实际触发概率低。
- **BUSY 重试没有显式次数上限。** 行锁长期被占时订单会在每轮循环重试（每轮重新准入与消费），直到成功或 30 秒授权过期后被拒绝；没有退避。
- **CANCEL_SENDING 且交易所仍 live 时保持待核对。** 撤单只发一次是 R20 既有语义，本轮未改为自动重复撤单，需人工核对。
- **停用后才被交易所受理的意图不会自动撤单。** 停用时处于 SENDING 的意图随后转 OPEN 时，当前只在停用时记录待核对日志，不会自动撤单；市价单会立即成交，限价挂单需人工核对。
- **UNKNOWN 期间的读失败不走退避。** 三阶段查询遇到读失败时不记尝试、下一轮对账立即重试；只有「查无此单」走退避。
- **Java 全量日志中的飞书告警请求。** 测试期间调度线程对告警 Webhook 发起真实请求并失败（I/O error / 400），r20 全量日志同样存在（639 行），不是本轮改动；证据中的 hook 路径已脱敏。建议后续把告警测试的出站请求也指向本地替身。
- 本机资源受限，重型验证全部串行，未做并发压力测试。一次由主会话造成的干扰如实记录：子代理验证场景 8 期间主会话重建了同路径 jar，导致该次运行 Java 读到损坏的 jar（事后以稳定 jar 重跑通过）；另有一次 Java 全量与链路首段并行，链路因 CPU 争用在准备阶段超时（最终一跑未与任何重型任务并行）。

## 建议评审重点

1. `RealExecutionPermitService.consume` 的锁序、候选集合复核、`lock_timeout` 与逐段精确相等是否满足「原子复核」要求；gate v2 各分段语义字段是否有遗漏（尤其 `task` 列清单）。
2. CLOSE 减仓豁免清单（只比较 task/account/connection/price/localPositions，忽略 enabled/suspendedReason）是否可接受。
3. 「调用 consume 前除 orders 认领锁外不持有行锁」这一约束目前由单测与模拟加锁的假 consume 共同保证，是否需要在 Java 侧再做防御。
4. 交易所快照容差（权益 0.5%、可用 ≥ 本单估算保证金）是否足够保守。
5. `list_fills` 时间窗二分与 `list_history` 游标在真实接口上的语义（只读验证）。
