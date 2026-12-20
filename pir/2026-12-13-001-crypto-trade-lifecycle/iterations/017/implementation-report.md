# 实施报告

## 状态
COMPLETED

第 17 轮必达项 R17-1（AC-4 / D3「仅本交易」）已完成并通过 B 自验；源码已提交并推送（`239ed577c354c2e994f3744b0eddafe813a7ce99`），等待独立 A 评审。AC-4 是否通过由 A 判定，本报告不代为宣布。

## 摘要

PAPER 持仓现在按交易任务持久归属：`positions.trade_task_id`（V66，不回填，`NULL` = 归属未定）成为份额键的一部分，执行引擎按「账户 × 标的 × 桶 × 方向 × `trade_task_id`」定位、合并、增减和删除份额；Java 侧的反向预平、计划只平仓、交易详情持仓页签、停用并平仓都只读本交易自己的份额；平仓单在首次落库前就带上目标份额的桶与 `trade_task_id`，待成交平仓单的判重与复用按份额隔离；人工平仓与强制删除在多候选时返回 409，并支持用 `positionId` 消歧。共享账户与资金桶的账务保持整桶口径，关闭一笔只释放这笔的占用。

证据：25 个真实 SQL 引擎契约用例、Java 与 Python 的新增与改写的确定性测试、变异检查 ①②③④、隔离 PAPER 栈上六个场景的真实链路探测全部通过。**Java 全量回归 1241 个用例中有 4 个失败**，均因本机当时连不上被测试的交易所 ping 地址，与本轮改动无关，详见「自验命令与结果」与「未通过项与证据限制」。

## 工作区与基线

- 任务 ID 和相对批次路径：`2026-12-13-001-crypto-trade-lifecycle`，`pir/2026-12-13-001-crypto-trade-lifecycle/`
- 活动提示词：`iterations/017/repair-prompt.md`（PIR-Required: R17-1）
- 提示词基线版本：`5f6e920419d817ba53ce97b682f446712a7267c4`（第 16 轮评审交付；其中被验收的源码提交 `b8dedbf1f92b709780b2c3159d10f4484a6e656a`）
- 开工前拉取后版本：`4a2ada42dcbd0846b4b40a178440263f0acd17bb`（拉取前 `876cd77ab353ee8df9ce3d894893fd7e5ce8ffe0`，快进 2 个提交，只改 `pir/` 批次文档；`git diff --name-only b8dedbf..HEAD -- . ':!pir'` 为空）
- 本轮源码提交：`239ed577c354c2e994f3744b0eddafe813a7ce99`，分支 `features/261213-trend-smc-full-chain`，推送 `4a2ada4..239ed57`
- 推送后核对：`git rev-parse HEAD` = `239ed577…`；`git ls-remote origin refs/heads/features/261213-trend-smc-full-chain` = `239ed577…`；`git status --short` 只剩 `pir/` 批次文档与证据（`pir/2026-12-13-001-crypto-trade-lifecycle/iterations/017/evidence/r17-1-main-post-commit.txt`）
- 提交前远端无新提交（`HEAD` 与 `origin` 同为 `4a2ada4`，见同一证据）
- 未带入提交的文件：`pir/…/iterations/013/evidence/r13-2-indicator-ref-attempt-4.txt`（接手前已存在，未改动）、`pir/` 下的状态、本报告与证据目录
- 生成的 PIR 文档：`state.yaml`、本报告、`iterations/017/evidence/`（证据索引见文末）

## 修改文件（均已提交）

| 相对路径 | 修改归属及内容 | 文件 SHA-256 |
|---|---|---|
| `apps/web/src/features/paper/api.ts` | 第 17 轮 · 第二阶段（Java / Web / 文档） | `4387021effbe449504561f5fa20eb2edd79666cc418f7b9607094da744cdcdc5` |
| `apps/web/src/features/paper/components/ClosePositionModal.tsx` | 第 17 轮 · 第二阶段（Java / Web / 文档） | `2cdb7347be58c825c3efc887ba85733fbc9023af8a32a753807ecd64ba405760` |
| `apps/web/src/features/paper/components/LivePositionsPanel.tsx` | 第 17 轮 · 第二阶段（Java / Web / 文档） | `22ac0b4d5ff79cfc3fb2c79c037c158f0ef6ddb1024434f3f1bfd3a7588e0932` |
| `apps/web/src/features/paper/positionMath.ts` | 第 17 轮 · 第二阶段（Java / Web / 文档） | `7df440f3f9e45a6d2ad4d75ac8209a8239382281307e4bc41da927ef8ff227ea` |
| `apps/web/src/features/paper/types.ts` | 第 17 轮 · 第二阶段（Java / Web / 文档） | `071d61fe5f4d7522e5e8a40c20717c81ecf2654ec0ff61b0b8aa2fa5568817a0` |
| `apps/web/src/features/trades/components/TradeDetail.tsx` | 第 17 轮 · 第二阶段（Java / Web / 文档） | `2dc35b81e0980202a34ecd88d28b18c486cfc3aee7727b092094459155dd9b8d` |
| `docs/superpowers/api/2026-12-11-paper-margin-short-leverage-api.md` | 第 17 轮 · 第二阶段（Java / Web / 文档） | `efb8b9becbb865ed94f16612ca029dcbcc3f7b26cd309b914aff010b9704247c` |
| `docs/superpowers/specs/2026-12-08-strategy-capital-allocation-design.md` | 第 17 轮 · 第二阶段（Java / Web / 文档） | `0fbd306cf5ae3098d1085afbd76b63479149a0d0e871c05af885402373c75c0a` |
| `docs/superpowers/specs/2026-12-09-trend-smc-signal-risk-design.md` | 第 17 轮 · 第二阶段（Java / Web / 文档） | `1e4ef746c051e9b84481acfdfeb768c5987ed345a6fae7e84bf55545138c1e9f` |
| `docs/superpowers/specs/2026-12-11-paper-margin-short-leverage-design.md` | 第 17 轮 · 第二阶段（Java / Web / 文档） | `a56b0834fdb27e06ed78912d05883607b40f07195cfbe795c3896b4357ac852b` |
| `runtime/python/tests/test_execution_liquidation.py` | 第 17 轮 · 第一阶段（V66 + Python 执行引擎） | `cb26a2a9723dfdf54db64fbb50aa54f065fbd5ea74a60e7886e6250c9f0fea8a` |
| `runtime/python/tests/test_execution_liquidation_integration.py` | 第 17 轮 · 第一阶段（V66 + Python 执行引擎） | `39f749bc504b351edfdb0f304c868cd14f841ee7df5d7f289604385dccb0bdb2` |
| `runtime/python/tests/test_execution_margin.py` | 第 17 轮 · 第一阶段（V66 + Python 执行引擎） | `2629af9b4f8ed11917a1a300e88067dfe440da2acd72ae4ea141ddbd89b07640` |
| `runtime/python/tests/test_execution_margin_integration.py` | 第 17 轮 · 第一阶段（V66 + Python 执行引擎） | `d6d45813fb9fbabec89b4d16419e657b5193a811ca71a8bf84de984f874be2fb` |
| `runtime/python/tradepulse_runtime/execution_engine/db.py` | 第 17 轮 · 第一阶段（V66 + Python 执行引擎） | `d571e94499f7b983c890c1d3c7103b2d936325faffe204735b29f19225731377` |
| `runtime/python/tradepulse_runtime/execution_engine/engine.py` | 第 17 轮 · 第一阶段（V66 + Python 执行引擎） | `92f20003db427c79e3a2242696fb69b6b4aaef5fd9c95a6b87812c09fa2b07ef` |
| `runtime/python/tradepulse_runtime/execution_engine/liquidation.py` | 第 17 轮 · 第一阶段（V66 + Python 执行引擎） | `0167c4ab3dd19b8ec804cb77be23e774044e2d11f1d6b7f7bdcc493a6846fa28` |
| `tradepulse-bootstrap/scripts/create_runtime_executor_role.sql` | 第 17 轮 · 第三阶段（隔离栈真实链路）：执行引擎角色脚本补 positions 的 DELETE（既有缺口，见偏离 5） | `4e921f25520ddd52bf552ff322bb3d4ff7752a483415c1adca5194578dacace7` |
| `tradepulse-bootstrap/src/main/java/com/tradepulse/paper/api/PaperController.java` | 第 17 轮 · 第二阶段（Java / Web / 文档） | `123668ea73722eef80be45cbb4d82d99e06c7ccf40ff0a34ca2a6bbd5bdcd7db` |
| `tradepulse-bootstrap/src/main/java/com/tradepulse/paper/domain/Position.java` | 第 17 轮 · 第二阶段（Java / Web / 文档） | `035fd787dba57ede4915c9d9821be707a397e1a0cd10a032246ced36e1c23c03` |
| `tradepulse-bootstrap/src/main/java/com/tradepulse/paper/dto/request/ClosePositionRequest.java` | 第 17 轮 · 第二阶段（Java / Web / 文档） | `fad6693e4d3753bf1933789018fc5e4579685f5025c6ad9cef1f08e3dad9e267` |
| `tradepulse-bootstrap/src/main/java/com/tradepulse/paper/dto/response/PositionResponse.java` | 第 17 轮 · 第二阶段（Java / Web / 文档） | `ec7f809d7b7f82d1d1df560595de3d75595cd31087d69b48e3e4f4062aab1fa5` |
| `tradepulse-bootstrap/src/main/java/com/tradepulse/paper/repo/FillRepository.java` | 第 17 轮 · 第二阶段（Java / Web / 文档） | `1a65506d7006383dec07020a1588d4230feb05fd984868f31713a67b4e66a1d0` |
| `tradepulse-bootstrap/src/main/java/com/tradepulse/paper/repo/PositionRepository.java` | 第 17 轮 · 第二阶段（Java / Web / 文档） | `bf10de29af76c4bce12f38fb6842cb76f77bcfd986731e80b32a9c017bb0bd8c` |
| `tradepulse-bootstrap/src/main/java/com/tradepulse/paper/service/PaperPositionService.java` | 第 17 轮 · 第二阶段（Java / Web / 文档） | `a9ad683308d778e5b3e974582b0469376c8ce7ef2cde477157420e9b19ed7605` |
| `tradepulse-bootstrap/src/main/java/com/tradepulse/paper/service/PaperPositionViewService.java` | 第 17 轮 · 第二阶段（Java / Web / 文档） | `9b2f98d73e24a0c8b937f0e6ac45ca1dc3d39bac596efdc2a26651515d1d974f` |
| `tradepulse-bootstrap/src/main/java/com/tradepulse/paper/service/PaperService.java` | 第 17 轮 · 第二阶段（Java / Web / 文档） | `9d76e9f8e9d3441f57c48468b9a665a57c720c2cd2efbe692234e450e4845ef3` |
| `tradepulse-bootstrap/src/main/java/com/tradepulse/position/service/PositionPlanService.java` | 第 17 轮 · 第二阶段（Java / Web / 文档） | `4f13c9104bbf24d7342cb6bc604cda7f3d4262ffc3f8fe84d8a9babfcaf5f717` |
| `tradepulse-bootstrap/src/main/java/com/tradepulse/position/service/SignalPlanPoller.java` | 第 17 轮 · 第二阶段（Java / Web / 文档） | `44a5bd330b730f49e389f69780da352a8a8cc2487f4c8fa261018ffb57d600c0` |
| `tradepulse-bootstrap/src/main/java/com/tradepulse/trade/service/TradeTaskQueryService.java` | 第 17 轮 · 第二阶段（Java / Web / 文档） | `803942ff6015f86f911b589f75ed29211ebbbd3866d208708f2fbc46a99e4a83` |
| `tradepulse-bootstrap/src/main/java/com/tradepulse/trade/service/TradeTaskService.java` | 第 17 轮 · 第二阶段（Java / Web / 文档）；停用：本交易持仓按 trade_task_id 选择、只撤销本交易订单、按份额平仓；第三阶段补充：共享执行模式作用域（账户 × 策略 × 标的）仍有其他开启中的交易时不再复位 MANUAL，避免把同桶另一笔交易推导为暂停 | `85e9c997e8eb01b0ca47d0d79fcdfd5388a20d7cabf0f94feb85758992f219bf` |
| `tradepulse-bootstrap/src/test/java/com/tradepulse/paper/PaperOrderSemanticsApiTest.java` | 第 17 轮 · 第二阶段（Java / Web / 文档） | `0c68f0f5deb4bf12eda85566501d6cad59b389d9cdd311cc12d8e25c6d810ce2` |
| `tradepulse-bootstrap/src/test/java/com/tradepulse/paper/PaperPositionCleanupApiTest.java` | 第 17 轮 · 第二阶段（Java / Web / 文档） | `4107ca912c6de31d8b7189fa390315b1c6396ff9781c056a2e81132e851f2045` |
| `tradepulse-bootstrap/src/test/java/com/tradepulse/paper/PaperPositionDirectionApiTest.java` | 第 17 轮 · 第二阶段（Java / Web / 文档） | `669addeea5c9c79324c5507551326dcc67eda8cb4e165c90b0d4dfa9c69ce0e4` |
| `tradepulse-bootstrap/src/test/java/com/tradepulse/position/service/PositionPlanServiceTest.java` | 第 17 轮 · 第二阶段（Java / Web / 文档） | `1020a46cb82282cf52507564ab432b4cabdb1a1b86243ed9049b448a904ae296` |
| `tradepulse-bootstrap/src/test/java/com/tradepulse/position/service/SignalPlanPollerTest.java` | 第 17 轮 · 第二阶段（Java / Web / 文档） | `ae58d9012e61386b2e4e3726bb529757b23749774dcf0c0f8e687f7617898aba` |
| `tradepulse-bootstrap/src/test/java/com/tradepulse/position/service/SignalPlanPollerTradeBoundaryTest.java` | 第 17 轮 · 第二阶段（Java / Web / 文档） | `d00d435226880b49725a733c3461ca4c1ee946cfba2a8a35fea435f1bd395d9d` |
| `tradepulse-bootstrap/src/test/java/com/tradepulse/trade/TradePlanOpeningGuardApiTest.java` | 第 17 轮 · 第二阶段（Java / Web / 文档） | `4518279b794f1e858f5a53ea560373fee699c41f396170aa425cab8239b92c68` |
| `tradepulse-bootstrap/src/test/java/com/tradepulse/trade/TradeTaskApiTest.java` | 第 17 轮 · 第二阶段（Java / Web / 文档）；交易详情 / 停用相关用例改到新口径并新增共享桶用例；第三阶段补充 disable_sharedExecutionModeScope_keepsSiblingTradeRunning | `a23ab91894b9f3d97c8bb7c8fdc691662c4f1cbb9778454a8333773148c5f35a` |
| `tradepulse-bootstrap/src/test/java/com/tradepulse/trade/service/TradeTaskQueryServiceListCacheTest.java` | 第 17 轮 · 第二阶段（Java / Web / 文档） | `d9cec2e52e640f6218214dfaac2efe67d45e41dda6d3248607fae9c42511dbfa` |
| `apps/web/src/features/paper/positionOwnership.ts` | 第 17 轮 · 第二阶段（Java / Web / 文档） | `6c87af33cab8fadefcd5d072b69c0752a4d17210d2c21698179c94357e13a9bc` |
| `apps/web/tests/positionOwnership.test.ts` | 第 17 轮 · 第二阶段（Java / Web / 文档） | `d16ab183189f66b44dc232953d11fccf9d11fedea30c0b609ff79bab2c64448e` |
| `docs/superpowers/api/2026-12-19-trade-position-ownership-api.md` | 第 17 轮 · 第二阶段（Java / Web / 文档） | `40c0b3105d91ed30085842b7c892d3490fd0574d7de6f1f20a711952c56f0612` |
| `docs/superpowers/specs/2026-12-19-trade-position-ownership-design.md` | 第 17 轮 · 第二阶段（Java / Web / 文档） | `d7b6a54f33a539358fc9b48759debb1b4f501f3b76a21eeda50d75c9b99af1f0` |
| `tradepulse-bootstrap/src/main/resources/db/migration/V66__positions_trade_task.sql` | 第 17 轮 · 第一阶段（V66 + Python 执行引擎） | `d52416a9544bea3dd8280faf3049b50879c9dae26dec793fc19db359ce32b7a5` |
| `tradepulse-bootstrap/src/test/java/com/tradepulse/position/service/PositionOwnershipAttributionTimingTest.java` | 第 17 轮 · 第二阶段（Java / Web / 文档） | `e804e4e6d438c44ef50cb8d5c2ad07022ba45a4524d82b33221f5fb7fe7f7525` |

## 完成情况：R17-1 对照关闭条件

| 关闭条件 | 实现 | 确定性测试（均通过） | 真实链路 | 判定 |
|---|---|---|---|---|
| 1 持久归属 | `V66__positions_trade_task.sql` 给 `positions` 加 `trade_task_id`（可空、外键 `ON DELETE SET NULL`、索引、不回填）；`Position.tradeTaskId`；引擎 `db.py` 的 `load_*` / `apply_fill` / `apply_margin_fill` / 强平按五键定位份额，旧库（无该列）自动回退旧键 | `PaperMarginEngineContractTest`（25 个真实 SQL，Flyway → v66）；Python `test_two_trades_same_bucket_keep_separate_shares_through_partial_and_full_close`、`test_same_trade_add_position_keeps_weighted_cost_on_its_share`、`test_liquidation_of_one_trade_only_closes_its_share_and_attributes_order`、`test_liquidation_when_both_trades_trigger_closes_each_share_separately`、`test_unmigrated_schema_drops_trade_task_column_and_falls_back` | S1、S2、S4：同桶（或异桶）两笔交易各成一行可区分的 LONG | PASS |
| 2 本交易的反向 | `SignalPlanPoller.closeOppositeLong` 只取 `tradeTaskId == ctx.tradeTaskId()` 的反向份额，逐份额调用 `closePositionShare`；`PositionPlanService` 只取计划交易的同桶反向份额，`closeQty = min(计划数量, 本份额数量)`，多行失败关闭 | `closeOppositeLongOnlyClosesOwnTradeShare`、`closeOppositeLongWithoutOwnShareLeavesOtherTradeAndUnownedRows`、`executeReverseSignalClosesOnlyOwnShareNotOtherTrade`、`executeReverseSignalWithoutOwnShareOpensInsteadOfClosingOtherTrade` | S1：A 收到 SELL 只平 A 的整份，B 与无归属行不变；S1b：无多头仓位的 A 收到 SELL 不产生平仓单，B 的多头不变 | PASS |
| 3 订单也按本交易隔离 | `PaperService` 9 参 `createOrder` 在首次 `save` 前写全 `allocation_id` 与 `trade_task_id`；`pendingCloseOrder` / `hasPendingCloseOrder` 按份额（桶与 `trade_task_id` 都 NULL 安全相等）匹配；强平单带被平份额的归属 | `PositionOwnershipAttributionTimingTest`（4 个，spy 首次 `save`）、`executeReverseSignalIgnoresOtherTradePendingCloseOrder`、`executeReverseSignalReusesOwnPendingCloseOrderWithTradeTask`、`closeOppositeLongDoesNotDuplicateOwnPendingCloseOrder`、`otherTradePendingCloseDoesNotBlockOwnShareClose`、`pendingCloseOrderBlocksSecondClose` | S3：B 的 NEW 限价平仓单在 A 反向前后逐字段不变；S5：A 自己有待成交平仓单时不重复下单 | PASS |
| 4 以交易为作用域的展示与停用 | `TradeTaskQueryService.positions` 只返回本交易份额；`TradeTaskService.disable` 只平本交易份额（多空都算）、只撤销本交易的 NEW 单；桶统计接口保持整桶口径 | `positions_sharedBucketShowsOnlyOwnShareAndExcludesUnownedRow`、`positions_returnsOnlyRowsOfThisTradeBucket`、`disable_sharedBucketClosesOnlyOwnShareAndReleasesOnlyOwnUsedAmount`、`disable_withClosePositionsClosesShortHeldByTrade`、`disable_withClosePositionsLeavesOtherBucketRows`、`disable_withClosePositionsWithoutPositionInBucketClosesNothing`、`disable_sharedExecutionModeScope_keepsSiblingTradeRunning`、`detailView_usedAmountAndUnrealizedCountOnlyOwnTradeShare`、`getAccount_positionOwnershipFieldsAndTradeScopedStats` | S4：页签各自只列自己；停用 A 并平仓只平 A，B 的份额、状态、执行模式、桶占用不变 | PASS |
| 5 旧数据与人工入口 | `trade_task_id = NULL` 表示归属未定，有归属的自动动作不选它；无交易归属的信号 / 手动计划只作用于无归属份额；`requireCloseTarget`：单一候选照常，多候选 409 并提示指定 `positionId`；强制删除同步支持 `positionId` | `closeSingleCandidateCarriesShareAllocationAndTradeTask`、`closeTwoSharesSameBucketWithoutPositionId_returns409NoOrder`、`closeWithPositionId_closesOnlySpecifiedShare`、`closeUnownedRowWithPositionId_keepsTradeTaskNullAndOwnedRowIntact`、`forceDeleteWithPositionId_deletesOnlyThatShare`、`directCloseWithSingleCandidate_carriesShareAttribution`、`closeDefaultBucketOrderKeepsNullAllocation`、`test_null_trade_task_close_only_touches_null_share`、`test_close_attributed_to_trade_without_share_is_rejected`、`test_liquidation_of_null_attributed_share_keeps_other_trades_intact` | S1：无归属持仓不被 A 的反向关闭；S4：不带 `positionId` 的人工平仓 409 且无新订单，带 `positionId` 只平 A | PASS |
| 6 账务正确 | 同交易加仓按加权成本合并到自己的份额行；现金按保证金 + 已实现盈亏变动；桶 `usedAmount` 只按实际释放的份额减少 | 上述引擎与强平契约用例，以及改到新口径的既有加仓 / 减仓、保证金额、多桶平仓、强平、待成交保护、桶额度、关闭并平仓用例（Java 聚焦 492 个、全量 1241 个、Python 全量 833 个） | S1、S2、S3、S4 的现金与桶占用守恒断言 | PASS |

规格与 API 文档：`docs/superpowers/specs/2026-12-19-trade-position-ownership-design.md`、`docs/superpowers/api/2026-12-19-trade-position-ownership-api.md`；另在四份既有文档里做了最小同步（持仓响应字段、平仓消歧、资金桶口径）。

## 实现决策与兼容边界

1. **份额键与「归属未定」。** 份额由 `(account_id, instrument_id, allocation_id, direction, trade_task_id)` 定位，`allocation_id` 与 `trade_task_id` 都允许 `NULL`，比较一律 NULL 安全。V66 不回填：升级前已存在的持仓保持 `trade_task_id = NULL`，不按桶、策略、订阅或历史订单猜测归属；有交易归属的反向信号、计划只平仓和停用并平仓都不会选择或关闭它们。升级后这些存量行**不再被任何交易的自动反向平掉**，需要用户显式人工平仓。
2. **归属必须早于首次落库。** 市价单在落库后随时可能被引擎认领，所以平仓单要平哪个份额，就在第一次 `save` 前写全该份额的桶与 `trade_task_id`；`PositionOwnershipAttributionTimingTest` 用 spy 固定这一时点。
3. **人工消歧。** 候选 = 该账户、标的、方向、数量 > 0 的持仓行（给了桶再按桶过滤）。恰好一行照常处理；多于一行返回 409「该标的该方向存在多笔持仓（分属不同交易或归属未定），请指定持仓 positionId」，不替用户任选；`positionId` 指定的行与请求的标的 / 方向 / 桶不一致时 400。通用下单推断为 `CLOSE` 时同一规则，0 候选保持旧行为（由引擎按 `insufficient position` 拒单）。
4. **交易详情的统计口径。** 除持仓页签外，详情视图里的 `usedAmount` 与 `unrealizedPnl` 也改为只计本交易份额（提示词要求「同账户其他交易的仓位不得出现或计入」）；资金桶自身的统计接口保持整桶口径不动。这一点是我的判断性延伸，请 A 确认。
5. **停用的两处收紧。** (a) 删除了「按账户 × 策略 × 标的」兜底撤销无归属 NEW 单的旧分支，现在只撤销 `trade_task_id == 本交易` 的单；(b) 停用一笔非共享交易时，如果同账户 × 策略 × 标的下还有其他开启中的交易，不再把共享执行模式复位为 MANUAL——否则同桶另一笔交易会被推导为暂停。后者是真实链路前的单元测试暴露的问题，属本轮「另一个交易仍可正常运行」的范围。
6. **引擎的兼容与强平。** 引擎缓存探测 `positions.trade_task_id` 是否存在（60 秒重探），不存在的旧库沿用旧键；强平候选带 `trade_task_id`，强平单落库即带归属，只平被强平的那一份。
7. **部署顺序。** 先 V66 与 Java，再升级执行引擎；两者之间在途的平仓单可能因份额不足被拒，需要重新发起。另外必须重跑执行引擎角色脚本，见偏离 5。

## 自验命令与结果

| 检查 | 命令与输入 | 结果 | 证据 |
|---|---|---|---|
| 存储与执行层契约 | `mvn -o -B -pl tradepulse-bootstrap -Dtest=PaperMarginEngineContractTest test`（Testcontainers PG + Flyway + 真实 SQL） | 迁移到 v66；25 passed；B 复跑 BUILD SUCCESS | `r17-1-python-contract-test.txt`、`r17-1-main-python-contract-test.txt` |
| Java 受影响聚焦 | `mvn -o -B -pl tradepulse-bootstrap -Dtest=<41 个受影响测试类> test` | Tests run 492，Failures 0，Errors 0，Skipped 0（02:58）；停用修复后 `TradeTaskApiTest` 40/40 | `r17-1-main-java-focused.txt`（含类清单）、`r17-1-main-java-disable-fix.txt` |
| Java 全量 | `mvn -o -B -pl tradepulse-bootstrap test`（HEAD `4a2ada4` + 本轮未提交改动，即最终源码） | **Tests run 1241，Failures 4，Errors 0，Skipped 0；BUILD FAILURE（28:34）**。4 个失败全部在 `ExchangeConnectionApiTest`（3）与 `StrategyBookApiTest`（1），都卡在校验连接时 ping `https://testnet.binance.vision`（5 秒超时）；同一时刻在本机 curl Binance 测试网 / 主站与 OKX 均连不上（15 秒超时、连接未建立），gitee.com 0.7 秒可达；本轮改动不含 `exchange/`、`book/` 文件，这两个类在第 11、12、13 轮可达时全过。其余 1237 个通过，41 个受影响类在全量里无失败 | `r17-1-java-full.txt`、`r17-1-main-java-full-triage.txt` |
| Python 全量 | `cd runtime/python && .venv/bin/python -m pytest -q`（最终源码复跑） | 833 passed，30 skipped，35 warnings（145.83 秒），`PYTEST_EXIT=0` | `r17-1-python-full-final.txt`（此前 `r17-1-python-full.txt` 同为 833 / 30） |
| Web 契约 | `node --experimental-strip-types --test`（6 个文件）、`npx tsc -b`、`npm run build`（`apps/web/`） | 75 pass / 0 fail；tsc 退出 0；build 退出 0 | `r17-1-main-web-tests.txt` |
| 变异①（反向选份额改回按桶方向） | 撤回后跑 `SignalPlanPollerTest` / `PositionPlanServiceTest` | 按预期失败（2 失败 2 错误）；恢复后 sha256 一致并复跑通过 | `r17-1-mutation-1-java.txt` |
| 变异②（待成交单查询改回不限交易） | 撤回后跑对应测试类 | 按预期失败（1 失败 1 错误）；恢复后一致 | `r17-1-mutation-2-java.txt` |
| 变异③（持仓存储 / 执行写回去掉交易归属） | 撤回后跑引擎契约测试 | 9 failed / 16 passed；恢复后字节一致 | `r17-1-mutation-3-python.txt` |
| 变异④（详情页签与停用并平仓改回按桶） | 撤回后跑 `TradeTaskApiTest`。因 `TradeTaskService.java` 在首次变异后还改过，在最终源码上重做了一遍 | 最终源码：Tests run 40，Failures 2（恰为 `disable_sharedBucketClosesOnlyOwnShareAndReleasesOnlyOwnUsedAmount`、`positions_sharedBucketShowsOnlyOwnShareAndExcludesUnownedRow`）；恢复后两个文件 sha256 与提交一致，复跑 40/40 | `r17-1-mutation-4-java.txt`、`r17-1-mutation-4-java-final.txt` |
| 真实链路 | 隔离 PAPER 栈，六个场景 | 六个场景全部 PASS（见下） | `r17-1-ownership-probe-s{1,1b,2,4,3,5}.txt` 及同名 JSON |

未运行或受限的检查见「未通过项与证据限制」；以上不笼统称「全量通过」。

## 真实链路证据

**环境。** 一次性隔离栈：PG 容器 `tradepulse-paper-e2e-pg`（127.0.0.1:55432，库 `tradepulse_e2e`，Flyway 到 V66）、本轮 Java（`r17-java`，18080，jar 在仓库外 `/root/.cache/pir-acceptance/r17/deploy/` 构建，含停用修复）、runner（`r17-runner`，18091）、执行引擎（`r17-engine`，仓库 venv 与本轮引擎代码，日志有「positions.trade_task_id schema ready: switching to trade-scoped positions」）。部署证据 `r17-1-stack-deploy.txt`。隔离栈在送审时仍在运行（`r17-java` / `r17-runner` / `r17-engine` 与 PG 容器），供 A 复核时重跑探测；复核结束后可停止。业务对象全部经正式入口产生（注册、建账户、签名行情摄入、建策略、建交易并 enable、通用下单、平仓、停用），SQL 只做只读断言（`BEGIN READ ONLY … ROLLBACK`）。

**行情约束与设计。** 签名摄入接口只接受 5m K 线；15m K 线由服务端在 3 根 5m 凑齐一个完整桶时聚合（`AGGREGATED_5M`）并发布收盘通知。因此 A 类交易用 5m、B 类交易用 15m（聚合得出）。利用相邻 5m 可以跳空：三根各自十字星、首尾 100 → 104，聚合出的 15m 开 100 收 104，于是 B 有买入信号而 A 没有。此后 A 在非桶边界的 5m 上被评估，B 不被评估。两个策略只看本根 open / close（上涨买、下跌卖、十字星不动），信号确定可重复。

**运行。** `bash pir/2026-12-13-001-crypto-trade-lifecycle/iterations/017/evidence/r17-1-ownership-probe.sh run --scenario <X>`。最终一轮：S1、S1b、S4、S3、S5 于 2026-12-19T16:01:56Z 启动（B0 = 16:15Z），S2 于 16:16:52Z 启动（B0 = 16:30Z）；全部 RESULT: PASS、`WRAPPER_EXIT=0`，输出与 JSON 的脱敏扫描均 clean。这些运行由 B 主会话亲自执行，同时作为关键验证的复跑。

| 场景 | 检查数 | 事实（时间为 UTC；数量、均价、保证金取自只读 SQL） |
|---|---|---|
| S1 同桶双多头 + 无归属持仓 | 45 / 45 PASS | A（5m）与 B（15m）同策略、同桶 334，先后开仓：B 0.68681314 @ 104（保证金 35.71428536，16:30:06 成交，订单归因 B）；A 0.66137566 @ 108（保证金 35.71428564，16:35:04 成交）。通用下单形成一行无归属持仓 0.5 @ 108（`allocation_id`、`trade_task_id` 均为 NULL）。反向前：现金 9874.571429，桶占用 142.857142（= A 成本 71.42857128 + B 成本 71.42857072，无归属行不计入）。16:40:04 A 收到 SELL：只新增一张 SELL / LONG / CLOSE 市价单，数量 = A 的整份 0.66137566，@ 104 成交，归因 A、桶 334。之后：A 的份额行消失，B 与无归属行逐字段不变，既有订单未被改写，成交只多一笔；现金 9907.640212（= 9874.571429 + 释放保证金 35.71428564 + 盈亏 (104−108)×0.66137566）；桶占用 71.42857072（只剩 B）；B 仍 RUNNING；A 的计划停在 DRAFT「已平旧仓，等待人工确认开新仓」。第 6 根十字星后无新订单 |
| S1b 本交易无多头份额 | 32 / 32 PASS | B 持多（0.68681314 @ 104）。A 没有任何仓位时于 16:35 收到 SELL：不产生任何平仓单，B 的多头份额逐字段不变，B 名下无新订单。A 按原有规则开出自己的空头 0.71428571 @ 100（订单 SELL / SHORT / OPEN，归因 A、同桶），现金只减 A 自己的保证金；直到场景结束始终没有平仓单 |
| S2 不同桶 | 31 / 31 PASS | A（双面策略，桶 335）与 B（只买策略，桶 336）同为 5m，各持 0.68681314 @ 104。A 收到 SELL：只新增 A 的 SELL / LONG / CLOSE 单（@ 100 成交，归因 A、桶 335）；A 的份额行消失，B 的份额行、桶占用、RUNNING 状态不变；A 的桶占用为 0 |
| S3 别的交易有待成交平仓单 | 37 / 37 PASS | 同桶 333。B 持多，通用下单给 B 挂一张 LIMIT 平仓单（限价 160，NEW，归因 B、桶 333）。A 开多 0.66137566 @ 108 后收到 SELL：A 的市价预平仓成交（归因 A）；B 的限价单状态、数量、价格、限价、归属、桶逐字段不变，B 的份额行不变，B 仍 RUNNING。收尾撤单 |
| S4 详情、人工消歧、停用并平仓 | 45 / 45 PASS | 同桶 330。`GET …/positions` 对 A、B 各自只返回自己的份额并带 `positionId`、`tradeTaskPublicId`、`tradeTaskName`。同桶两个候选、不带 `positionId` 的人工平仓返回 409（中文提示指定 `positionId`），之后无新订单；带 `positionId` 平一半只减 A。`POST …/disable {closePositions:true}`（A）：平仓单归因 A、桶 330、数量 = A 剩余份额；A 的份额全部平掉，只新增两张订单且都归因 A；B 的份额行、RUNNING 状态不变，**B 的执行模式保持 AUTO**；现金 9928.571429 → 9964.28571464（= 两笔平仓释放的保证金与盈亏之和，成交价等于均价故无盈亏）；桶占用只剩 B 的成本。随后第 2 根 15m 下跌，B 正常反向：平仓单归因 B、数量 = B 的整份份额 |
| S5 本交易自己的待成交平仓单 | 22 / 22 PASS | A 持多并挂了 NEW 的 LIMIT 平仓单（归因 A）。A 收到 SELL：不新增订单；信号以 `REVERSAL_CLOSE_FAILED` 的影子单结束；没有新计划；A 的份额行与限价单不变。收尾撤单、停用 |

每个场景结束时都经正式入口清理（撤单、人工平掉无归属持仓、停用并平仓）。各自使用独立的注册用户、账户与标的。

**探测过程中暴露并处理的问题（旧输出全部保留为 `*-attempt-N.txt`）。**

- 22:27–22:31 的三次冒烟失败在「直接摄入 1m / 15m」上（`candles[0].interval must be 5m`），据此改成本文的设计。
- 23:10、23:11 两次启动分别失败在探测脚本的两处笔误（摄入响应字段 `checkpoints`、建交易要用完整品种 ID `BINANCE:SPOT:…`），已在脚本中改正。
- **23:13 那一轮发现一个与本轮改动无关的既有缺口**：引擎在份额全部平掉时执行 `DELETE FROM positions`（本轮之前就是如此），但仓库的执行引擎角色脚本只授了 `SELECT / INSERT / UPDATE`。按该脚本初始化的引擎在平仓成交时报 `permission denied for table positions`，并以毫秒级间隔持续重试（4 分半内 5.6 万次）。已在 `tradepulse-bootstrap/scripts/create_runtime_executor_role.sql` 补 `GRANT DELETE ON TABLE positions`，并按环境脚本的同一做法在隔离库重跑角色脚本（`r17-1-stack-role-fix.txt`，含前后权限、命令与输出）；补齐后 1 秒内那张卡住的平仓单成交，A 的份额行被删、B 的不变。S2 当时已失败，之后重跑通过。
- 同一轮还暴露了探测脚本自身的两处错误：平仓后的现金应按「释放的保证金 + 已实现盈亏」计算（原写成数量 × 价格）；S1b 里「账户无新成交 / 现金不变」的断言写死了 A 不动作，实际 A 会开自己的空头。改正后重跑，即上面的最终一轮。

## 变异结果

见「自验命令与结果」。四项都满足「撤回保护后新增测试失败、恢复后字节一致并复跑通过」。变异④在最终源码上重做时，子智能体如实记录了一次无效的首次复跑：恢复文件时保留了旧时间戳，Maven 复用了变异后的 class，仅刷新时间戳后重跑才得到有效的 40/40。

## 偏离与判断

1. **详情统计口径**（实现决策 4）：`usedAmount` / `unrealizedPnl` 只计本交易份额，是按提示词「不得出现或计入」做的延伸。
2. **停用时删除旧单兜底**（实现决策 5a）：升级后，同账户 × 策略 × 标的但无交易归属的 NEW 单不再被停用动作撤销。
3. **无交易归属的信号与手动计划只作用于无归属份额**：与升级前一致，它们不触碰任何有归属的份额。
4. **停用时共享执行模式的作用域修复**（实现决策 5b）：在隔离栈部署后的单元测试中发现并修复，发生在变异④首次执行之后，故重做了变异④。
5. **执行引擎角色脚本补 `DELETE`**：属本轮范围外的既有缺口，为取得「平仓成交」的真实链路证据所必需；改动 1 行授权加 1 行注释，已写入部署说明。
6. **真实链路的周期组合受摄入接口限制**：只能直接投 5m，所以长周期交易用聚合出的 15m，未验证 1m 或其他周期；真实链路只跑了 `AUTO` 模式，`AUTO_LIMITED` 未在真实链路上验证。
7. **过程说明**：第三阶段前两个子智能体分别停滞约 15 小时和 93 分钟，被 B 停止；前者留下的停用修复已核对并复跑，后者没有产物。

## 未通过项与证据限制

- **Java 全量回归有 4 个失败**（`ExchangeConnectionApiTest` 3 个、`StrategyBookApiTest` 1 个），原因是在本机当时到 Binance / OKX 的 ping 地址不可达，与本轮改动无关；出网恢复后应复跑这两个类或整个模块。本轮没有把它们算作通过。
- **浏览器界面未验证**：Web 只跑了单元测试（75 个）、`tsc` 与构建；既有的浏览器端到端夹具不带 `positionId`，不受影响，但新加的归属列、行键与消歧提交没有在真实页面上点过。
- 真实链路未覆盖：强制平仓、部分成交、`AUTO_LIMITED` 模式、SHORT 份额的反向（S1b 里 A 开出了空头但未让它反向）；这些只有确定性测试覆盖。
- 15m 证据依赖服务端聚合：聚合逻辑本身不是本轮改动。
- **观察到的既有风险（未处理，不在本轮范围）**：执行引擎对持续失败的订单没有退避，会以毫秒级间隔重试并刷日志；一次权限或数据问题就会变成热循环。
- AC-4 是否通过待独立 A 复核；D1 / D2、R16-1 / R16-2 的既有行为由 Java 聚焦与全量、Python 全量、变异结果保证未见回归。

## 下一步

批次停在 `READY_FOR_REVIEW / IMPLEMENTING`。请独立 A 对 R17-1 的确定性测试、变异证据与六个场景的真实链路证据做独立评审，并判定 AC-4；Java 全量的 4 个网络相关失败请在出网可达时复跑确认。

## 证据索引（`iterations/017/evidence/`）

| 文件 | 内容 |
|---|---|
| `r17-0-main-takeover.txt` | B 接手核对：拉取前后版本、源码无漂移 |
| `r17-1-stack-deploy.txt` | 隔离栈部署本轮 jar（仓库外构建）、V66、runner 与引擎 |
| `r17-1-stack-role-fix.txt` | 引擎角色补 `positions` 的 `DELETE`：前后权限、命令、输出 |
| `r17-1-python-contract-test.txt`、`r17-1-main-python-contract-test.txt` | 引擎契约测试（Flyway v66，25 个真实 SQL） |
| `r17-1-java-focused.txt`、`r17-1-main-java-focused.txt`、`r17-1-main-java-disable-fix.txt` | Java 受影响聚焦（41 类 492 个）与停用修复复跑 |
| `r17-1-java-full.txt`、`r17-1-main-java-full-triage.txt` | Java 全量（1241 / 4 失败）与失败排查（全量输出里 MockMvc 调试信息中的测试账号邮箱、口令与 Bearer 令牌已打码，文件首行有说明；测试结果与汇总行未改动） |
| `r17-1-python-full.txt`、`r17-1-python-full-final.txt` | Python 全量（833 passed / 30 skipped） |
| `r17-1-web-tests.txt`、`r17-1-main-web-tests.txt` | Web 单测、tsc、构建 |
| `r17-1-mutation-1-java.txt`、`-2-java.txt`、`-3-python.txt`、`-4-java.txt`、`-4-java-final.txt` | 变异检查 ①②③④（④含最终源码重做） |
| `r17-1-ownership-probe.sh`、`r17-1-ownership-probe.py` | 真实链路探测包装与脚本（`plan` 模式只打印时间表） |
| `r17-1-ownership-probe-s1.txt` / `-s1b.txt` / `-s2.txt` / `-s4.txt` / `-s3.txt` / `-s5.txt` 及对应 `*-2026…Z.json` | 六个场景最终一轮的输出与结构化结果 |
| `r17-1-ownership-probe-*-attempt-N.txt`、`*-smoke*`、其余 `*-2026…Z.json` | 此前各次尝试的输出（失败原因见上文），原样保留 |
| `r17-1-main-post-commit.txt` | 提交推送后核对 |
