# 实施报告

## 状态
COMPLETED
PIR-Checks: {"R28-1":"PASS","R28-2":"PASS","R28-3":"PASS","R28-4":"PASS","R28-5":"PASS","R28-6":"PASS"}
PIR-Inflight: []

- PIR-Iteration: 28
- 真实终态：COMPLETED（第 28 轮 B 实施与自验完成，`READY_FOR_REVIEW / IMPLEMENTING`，等待 A 独立复核；不是 A 已验收，不是可上线）。
- 任务：`2026-12-13-001-crypto-trade-lifecycle`，第 28 轮（**计划内交付**，`repair_prompt` 为历史命名）：R28-1 保护域模型与 Java 开仓登记/只读 API、R28-2 Deepcoin 触发单适配与本地替身、R28-3 保护执行器两腿互斥与成交入账、R28-4 裸仓检测/重试/兜底与人工处置 REST、R28-5 AC-7 验收清单/脚本/设计文档、R28-6 回归与证据。
- 执行者：B（ZCode 主会话承担 B；源码由 `implementer` 子代理按文件分片实施，范围核对、diff 审读与全部关键验证的复跑由主会话亲自完成，属 B 自验）。
- 派工提示词：`iterations/028/repair-prompt.md`（`Prompt status: READY`，`PIR-Iteration: 28`，`PIR-Required: ["R28-1","R28-2","R28-3","R28-4","R28-5","R28-6"]`）。
- 来源：用户 2026-12-22 选择 C（先补齐 AC-7 前置能力再准备 AC-7 验收）；`iterations/027/review-report.md`（`ROUND_ACCEPTED`，98/100，AC-1..AC-6 PASS、AC-7 UNVERIFIED）。
- 本报告源码行号均以送审源码提交 `85ee23d14dd1181dd6f0ecc2dff9899d519e5c7f` 为准；证据文件位于 `iterations/028/evidence/`。
- **本轮不解锁真实交易**：AC-7 保持 `UNVERIFIED`，真实执行开关默认关闭，不授权真实使用，不构成可上线。

## 一、送审范围、Git 拉取与基线

- 仓库：`/root/workspace/projects/trade-pulse`；分支 `features/261213-trend-smc-full-chain`；远端 `origin`。
- 开工前拉取：拉取前 HEAD `ea9017569763ab5ce92ca22caf5e659c6ccf5f2e`，`git fetch` 后本地落后远端 2 个提交、无本地独有提交，来件仅 `pir/` 文档且不覆盖任何本地文件，按 `git pull --ff-only` 快进到 `cff34e698fa7bb9a0b37578e7744618dc1c3dc95`（新增 `8cf522a` 第 27 轮评审 `ROUND_ACCEPTED`、`cff34e6` 第 28 轮派工）。拉取后重读 `state.yaml`：`READY_FOR_IMPLEMENTATION / PLANNED`、`iteration: 28`、活动指针 `iterations/028/repair-prompt.md`、首行 `Prompt status: READY`。工作区保留既有未跟踪文件 `iterations/013/evidence/r13-2-indicator-ref-attempt-4.txt`，未触碰。
- 送审前再次 `git fetch`：远端未移动（behind 0 / ahead 0）后提交推送。
- 送审源码提交：`85ee23d14dd1181dd6f0ecc2dff9899d519e5c7f`，父提交 `cff34e698fa7bb9a0b37578e7744618dc1c3dc95`，提交信息 `feat(execution): 持仓保护触发单、两腿互斥、裸仓兜底与AC-7验收准备(PIR 2026-12-13-001 r28 实施)`；提交时间 2026-12-22 22:19:56 +0800。
- 送审源码范围：`git diff --stat cff34e6..85ee23d` 为 **51 files changed, +16510 / −121**，全部位于 `state.yaml` 的 `allowed_paths`：`tradepulse-bootstrap/src` 33 个文件（+4447/−7）、`tradepulse-bootstrap/scripts` 1 个（+3）、`runtime/python` 10 个（+8661/−112）、`scripts/e2e` 3 个（+2197）、`docs/superpowers` 3 个（+1200）、`apps/web` 1 个（+2/−2）。无 `pir/` 文档进入源码提交。
- 推送与核对：`git push origin features/261213-trend-smc-full-chain` 输出 `cff34e6..85ee23d`；推送后 `git rev-parse HEAD`、`git rev-parse @{u}`、`git ls-remote origin refs/heads/features/261213-trend-smc-full-chain` 三者均为 `85ee23d14dd1181dd6f0ecc2dff9899d519e5c7f`。工作区剩余：仅 `pir/` 批次文档（本报告、`state.yaml`、`plan.md` 追加说明、`iterations/028/evidence/`）与上述第 13 轮既有未跟踪文件；无未提交源码。
- 报告提交 SHA：报告无法写入自身提交 SHA。PIR 文档提交紧随源码提交单独提交，其 SHA 在交接回复中单列（`git log -1 -- pir/2026-12-13-001-crypto-trade-lifecycle/iterations/028/implementation-report.md` 可复核）。

### 1.1 修改文件（`85ee23d` 版本的行数与 SHA-256）

| 文件 | 类型 | 行数 | SHA-256 |
|---|---|---|---|
| `apps/web/src/features/paper/types.ts` | 修改 | 225 | `5726450ede22a6b766f2992f44062334486ce93c90ea78749326426c1d785b59` |
| `docs/superpowers/api/2026-12-22-position-protection-api.md` | 新增 | 455 | `f306bd2730d0b03f69baf0526e2fbd474821fef07cff011f45ba1c30031f0394` |
| `docs/superpowers/specs/2026-12-22-ac7-acceptance-checklist.md` | 新增 | 191 | `24ce635cb70246632ecb7ba978082490819edb1a1c236ba94b0edb57bccb645b` |
| `docs/superpowers/specs/2026-12-22-position-protection-design.md` | 新增 | 554 | `1f3924e9c1758e9c3fbe319f191ab856376cb23c6fbf92c0603bb3b311c1c469` |
| `runtime/python/tests/support/fakes.py` | 修改 | 328 | `6341130ac975dc5f14464bed4981a2731eac10a7b83a956d54424a21a0b1398a` |
| `runtime/python/tests/test_deepcoin_fake_server.py` | 修改 | 789 | `5417fc9c03825e52c99f3a0fbe5f57ada6aa30f9e3d8f87215a421e8241c6272` |
| `runtime/python/tests/test_deepcoin_trigger_adapter.py` | 新增 | 456 | `f346f1325f5bae83198b40d83307635e98e6da57bc03d6a9ac92c2145fd5d2d0` |
| `runtime/python/tests/test_protection_executor_unit.py` | 新增 | 485 | `1adfc8d01ac0054d48dd7c96b1cb24cea0270554adc8ac27ce9bf5ff0bbc994d` |
| `runtime/python/tests/test_protection_integration.py` | 新增 | 1960 | `e8d68cf3b14e8c85a07076da709912e67c97ffbded1f6d1f0c3bf93820de26ad` |
| `runtime/python/tradepulse_runtime/execution_engine/admission_api.py` | 修改 | 390 | `711b8661fa396f7a75d31e8799a5a7a620b47a5dbd28dc0c45064dc0e925c715` |
| `runtime/python/tradepulse_runtime/execution_engine/db.py` | 修改 | 3605 | `ba17d75432db705ba4375063553354c175f05eb58d8a274e970d0d3ec27ce1fe` |
| `runtime/python/tradepulse_runtime/execution_engine/deepcoin.py` | 修改 | 1297 | `73724cdd5658eccd35bb0b04f49a2ad3c613b077fde95a569bc09fe457fe2fad` |
| `runtime/python/tradepulse_runtime/execution_engine/main.py` | 修改 | 279 | `8f7f8b9bdf23076b36d1a326fed4392cffbdfe5f34336b948ba4fc25c0a80c72` |
| `runtime/python/tradepulse_runtime/execution_engine/protection.py` | 新增 | 4294 | `2af4af0a2992d95255cc54f3c6c4ecb6185b51895790f30685d1bad465a440e8` |
| `scripts/e2e/ac7_acceptance_check.py` | 新增 | 1438 | `e8201e234ec1e715641edabfb710eb3d69858aa3da8011dd8d333d301f94cdcb` |
| `scripts/e2e/ac7_acceptance_evidence_sample.json` | 新增 | 246 | `bcc74f6bf1d72a4c2070fa48b624d7c7f1c920e55ee8bd33425fee4d395ac936` |
| `scripts/e2e/deepcoin_fake_server.py` | 修改 | 1526 | `6d7dbe4203070a25c8d16767b7661bfe160dc63b1c0cbcce2e31dabb99ba0b2c` |
| `tradepulse-bootstrap/scripts/create_runtime_executor_role.sql` | 修改 | 55 | `b44c80dc58bf5e257f555930dd1536c7343f001eb6f2deb977f1f235f03bbaf3` |
| `tradepulse-bootstrap/src/main/java/com/tradepulse/auth/security/SecurityConfig.java` | 修改 | 129 | `c89a5bc773660b0625e41f57622117524f3cdfc12f6a2e8e9d1210c3ac8cdfba` |
| `tradepulse-bootstrap/src/main/java/com/tradepulse/paper/service/PaperPositionService.java` | 修改 | 494 | `7ab59620138119110b1883337adff7a0c20971e933455ddfb2c5c98e844f376a` |
| `tradepulse-bootstrap/src/main/java/com/tradepulse/position/service/PositionPlanService.java` | 修改 | 1476 | `e65c2138727085319c3989bac601c12d5d72fe22e4a0c69788564176bdc7a0b2` |
| `tradepulse-bootstrap/src/main/java/com/tradepulse/protection/api/InternalProtectionController.java` | 新增 | 59 | `b96282259f77d5dc546056d01643ff127717d430587056e341a8c0f77f3ef1f3` |
| `tradepulse-bootstrap/src/main/java/com/tradepulse/protection/api/ProtectionController.java` | 新增 | 44 | `d7699b9409ed996483e8a258725296a4593e7a967cfe06b5c497690844773577` |
| `tradepulse-bootstrap/src/main/java/com/tradepulse/protection/domain/PositionProtection.java` | 新增 | 152 | `65987f5c797e4dc1259b6be91f171ca223e367c0a03d952ff8ed183a7ef908ca` |
| `tradepulse-bootstrap/src/main/java/com/tradepulse/protection/domain/ProtectionAction.java` | 新增 | 81 | `cf7aff62aa0a721b37b0307bd9603ceecb76f889b66d46494702570a2b2c7dbd` |
| `tradepulse-bootstrap/src/main/java/com/tradepulse/protection/domain/ProtectionEvent.java` | 新增 | 63 | `847a48569ba8da57f9cb64c36c1b004b42b1610d6c99a1adc299525ca77fdddb` |
| `tradepulse-bootstrap/src/main/java/com/tradepulse/protection/domain/ProtectionLeg.java` | 新增 | 119 | `286e1f9891a49292717cebd9e33955a3969efe53688f29422d0ab86135dffa74` |
| `tradepulse-bootstrap/src/main/java/com/tradepulse/protection/dto/InternalProtectionActionRequest.java` | 新增 | 8 | `ba182f3d429f99f2d207c332a4dc7edddafdb1c48d33516daf310e93ec033fda` |
| `tradepulse-bootstrap/src/main/java/com/tradepulse/protection/dto/InternalProtectionActionResponse.java` | 新增 | 9 | `efb664cf55181f5c0c746b8e9f20f8016096cda431c05f1bf40938c68ecb3a8b` |
| `tradepulse-bootstrap/src/main/java/com/tradepulse/protection/dto/ProtectionActionRequest.java` | 新增 | 4 | `baf46f263f2ae730986af1b5af834858ee3607dbd4373b59b157f6a81c592bd0` |
| `tradepulse-bootstrap/src/main/java/com/tradepulse/protection/dto/ProtectionActionResult.java` | 新增 | 12 | `8befbab193b75c2cb9db82ef1b1946738d63591e4f168e6712b2e8839f2ed1a0` |
| `tradepulse-bootstrap/src/main/java/com/tradepulse/protection/dto/ProtectionListResponse.java` | 新增 | 6 | `811ee2f620404acf48ce5f1b74b084108a58dc4f35288d0d383798955ffc1fae` |
| `tradepulse-bootstrap/src/main/java/com/tradepulse/protection/dto/ProtectionView.java` | 新增 | 73 | `3d4c5577f0cb2bdb8e0b402f8eb42c10061ad65e759c85f358681c0fcc44ea05` |
| `tradepulse-bootstrap/src/main/java/com/tradepulse/protection/repo/PositionProtectionRepository.java` | 新增 | 53 | `d0a83ef8d8277eec0e458ae50d1ed45a86840ce95190633f7e28bad678270495` |
| `tradepulse-bootstrap/src/main/java/com/tradepulse/protection/repo/ProtectionActionRepository.java` | 新增 | 19 | `ae1fb0b03db4607035273fcd38b5522f5d95e242a37506a8ecd0c8d8fd42bed1` |
| `tradepulse-bootstrap/src/main/java/com/tradepulse/protection/repo/ProtectionEventRepository.java` | 新增 | 14 | `75f7a191e62e4b988e6484867f8c747712595b51a041741153612487c7afbf28` |
| `tradepulse-bootstrap/src/main/java/com/tradepulse/protection/repo/ProtectionLegRepository.java` | 新增 | 18 | `c5d0eee26a681161d6ffec582d2a5b8cc3dbb265d4beea96b5d349d9d67bd2ba` |
| `tradepulse-bootstrap/src/main/java/com/tradepulse/protection/service/ActionCommand.java` | 新增 | 12 | `1db3618da80046ac2f782c3396ba0d5170ad56bbbbe0789423bc2358c27bf3ba` |
| `tradepulse-bootstrap/src/main/java/com/tradepulse/protection/service/ActionExecution.java` | 新增 | 22 | `d89bc0e0c69e71c2b5573545a459f61dbb9ab707e4fd8d9b5333555b47bcf5c2` |
| `tradepulse-bootstrap/src/main/java/com/tradepulse/protection/service/ClosePreflightPrep.java` | 新增 | 22 | `4d3ede11e4f9f6e5d2ecf26a012cf7b1c248fd1ef7d6ca72fa41277d768020ae` |
| `tradepulse-bootstrap/src/main/java/com/tradepulse/protection/service/FallbackCloseFailedException.java` | 新增 | 38 | `bc19d7f3c46be65aece28f51d291f2da18117b8c586761f20d46da8feceff64d` |
| `tradepulse-bootstrap/src/main/java/com/tradepulse/protection/service/PositionProtectionActionExecutor.java` | 新增 | 727 | `ab8adc278db63b7264b9ad7b35de4a9da7eb65e64df9bcad87f11595d131f310` |
| `tradepulse-bootstrap/src/main/java/com/tradepulse/protection/service/PositionProtectionCloseSupport.java` | 新增 | 259 | `878c52ec9204734611ec267a36c1d5ba55ce79a7a00198fbb5064eb4e6ea8886` |
| `tradepulse-bootstrap/src/main/java/com/tradepulse/protection/service/PositionProtectionQueryService.java` | 新增 | 196 | `1116637a90e0202a48f65d7d51307d865b579a9a1ff5e86114be788a06158b7d` |
| `tradepulse-bootstrap/src/main/java/com/tradepulse/protection/service/PositionProtectionRegistrar.java` | 新增 | 240 | `4553ed56c03ae33929e0b38fee2d1da35d6be9f74519146ad8521f545466a47f` |
| `tradepulse-bootstrap/src/main/java/com/tradepulse/protection/service/PositionProtectionService.java` | 新增 | 263 | `a842c3cf2910e008ccf17c4f00318a0ccb32e54e0fa275262abec05fc247f01f` |
| `tradepulse-bootstrap/src/main/resources/application.yml` | 修改 | 106 | `24092a8a63042089ee85bf4bdda1a175128e877ec9e8c83a1e5e9bf7964d276c` |
| `tradepulse-bootstrap/src/main/resources/db/migration/V71__position_protection.sql` | 新增 | 134 | `0eb10eca3acf0501c8320e68da83dc4273ef3f9ca2526ad4fb1495e3f52300be` |
| `tradepulse-bootstrap/src/test/java/com/tradepulse/position/service/PositionPlanServiceTest.java` | 修改 | 1075 | `d4dc2c73496e4c9a933a68105f2bb9ece682504364274343c64de0a761ef97ca` |
| `tradepulse-bootstrap/src/test/java/com/tradepulse/protection/PositionProtectionApiIntegrationTest.java` | 新增 | 1280 | `b20f50a60eff27a4142010aa73fd81fef430b4dd68418e25d12b0976017c914e` |
| `tradepulse-bootstrap/src/test/java/com/tradepulse/protection/PositionProtectionRegistrationIntegrationTest.java` | 新增 | 471 | `51e325f71f30100b36e588c5be72f0b11cb3d5fc9e21eecd3c0b656cd59082b4` |

### 1.2 时间与约束

- 开工时间：2026-12-22 20:17:55 +0800（接手核验与拉取完成即起算）。
- 时间预估：A 基线「约 120 分钟（90–240）」。B 在写入第一个源码文件前修正为「**约 210 分钟（150–300）**」，理由：① 派工引用的第 20 轮 CCXT 触发单证据在 `iterations/020/evidence/` 中不存在，须重新核对且派工字段描述与 CCXT 源码不一致；② Python 侧本来没有任何平仓单创建能力，自动兜底须新增 Java 内部接口与跨语言契约；③ 保护腿成交入账需在不改变既有 `apply_perp_fill` 行为的前提下抽取共用内核；④ 串行重型回归（Java 全量单项 36 分钟）；⑤ Java/Python/文档三路并行后仍需逐项验收。修正上界 300 未超过 A 上界的 2 倍（480），未触发中断说明。
- 结束时间：2026-12-22 22:24:20 +0800；有效工作约 126 分钟，低于 B 修正区间下界、未超过上界，无超时预警。
- 约束遵守：AC-7 保持 `UNVERIFIED`；**未触及真实凭据、真实交易所或测试网、真实资金、真实订单**（全部验证只用 Testcontainers/一次性 docker `postgres:16-alpine`、本地回环替身 `DeepcoinTestServer` 与 `deepcoin_fake_server.py`、测试凭据）；真实执行开关默认关闭；保护执行器在 `send_allowed()` 为 False 时不发起任何交易所读写；D3「仅本交易」未放宽（保护与兜底只读本任务 `trade_task_id` 持仓）；未调用交易所设杠杆/保证金模式/持仓模式/划转等写接口；未删除或弱化既有测试断言；未改 A 的历史评审/实施报告、`history`、`acceptance_criteria`、`allowed_paths`；重型命令全程串行（同一时刻至多 1 个 Maven / npm build，见 §七台账）。

## 二、R28-1：保护域模型与 Java 接入 — PASS

**实现（`tradepulse-bootstrap/`）**

- 迁移 `V71__position_protection.sql`：`position_protections`（`public_id` 唯一、`entry_order_id` 唯一、`stop_price/take_profit_price` 至少一个非空 CHECK、状态与 `fallback_mode` CHECK）、`protection_legs`（`client_order_id` 全局唯一且 `^[A-Z0-9]{1,20}$`、唯一 `(protection_id, leg_type, attempt_no)`、`venue_order_id` 条件唯一）、`protection_events`（审计事件）、`protection_actions`（人工/系统动作持久化，唯一 `(protection_id, action, idempotency_key)`），并扩展 `ck_orders_order_source` 允许 `PROTECTION`。索引覆盖按任务+状态、按状态+重试时间、按账户+状态的扫描。
- 登记（仅 REAL 任务）：`PositionPlanService.java:410` 在取门重读之后、`paperService.createOrder` 之前调用 `PositionProtectionRegistrar.validatePlanProtection`（`PositionProtectionRegistrar.java:64`），**零写入即失败**；`PositionPlanService.java:477` 在订单与 intent 落库之后、计划置 EXECUTED 之前调用 `registerRealEntry`（`:108`），与开仓**同一物理事务**（无 REQUIRES_NEW），同 `entry_order_id` 幂等。规则：`stop`/`target` 两者皆空 → 不登记、既有行为完全不变；至少一个非空 → LONG 要求 `stop < entry` 且 `target > entry`，SHORT 相反（严格比较，与 `SignalPlanPoller.onLossSide/onProfitSide` 一致）；违反 → 422 `PROTECTION_PRICE_INVALID`，REAL 开仓 fail-closed（见 §八第 2 条）。
- 与停用/平仓兼容：保护腿本地 `orders` 行由 Python 执行器在交易所受理绑定时创建，`order_source='PROTECTION'`、**永不为 `NEW`、永不建 `order_submit_intents`**，因此 `claim_one`（只认 NEW）、`TradeTaskService.disable` 的 NEW 清扫（只认 `PAPER` NEW）与 intent 巡检、`hasPendingCloseOrder`（只认 NEW）天然不受影响。既有平仓链路建单成功的同一事务内，对 REAL 任务的非终态保护置 `cancel_requested_at`（`PaperPositionService.java:224/228-237` → `PositionProtectionRepository.java:52` 的条件 UPDATE），使执行器在平仓成交前即优先撤腿。停用（不并平仓）不影响保护。
- 只读 API：`GET /api/v1/trade-tasks/{taskPublicId}/protections`（`ProtectionController.java`），鉴权沿用 `requireOwned`（未认证 401、非本人 404），返回保护字段、持仓数量、两腿、最近 20 条事件与 `allowedActions`（`PositionProtectionQueryService.java:173`）。
- 执行器角色：`tradepulse-bootstrap/scripts/create_runtime_executor_role.sql` 为 `runtime_executor` 增补四表及序列权限。

**测试（真实 Testcontainers PostgreSQL + 回环 `DeepcoinTestServer`）**：`PositionProtectionRegistrationIntegrationTest`（7 项）——a) `:191` 带 stop+target 的 REAL 计划经 `positionPlanService.execute` 后保护记录全字段/关联正确并有 `registered` 事件；b) `:248` 仅 stop、仅 target；c) `:272` 两者皆空不登记且订单+intent 行为不变；d) `:293` 方向非法 422 且 `orders`/`order_submit_intents`/`position_protections` 零残留、`:323` admission 失败零残留（同事务原子性）；e) `:344` 重复执行幂等仍只有一条保护；f) `:379` 读取 API 401/404/200 字段与零外写。`PositionProtectionApiIntegrationTest` 的 g) 组（`:362/:388/:419/:447/:497`）覆盖停用不并平仓、停用并平仓、账户级人工平仓、反向信号平仓不被腿订单行阻塞且 `cancel_requested_at` 被置、交易详情订单接口含腿行不 500；k) `:1227` 删除账户时保护行级联清理。

## 三、R28-2：Deepcoin 触发单适配与本地替身 — PASS

- 适配器 `runtime/python/tradepulse_runtime/execution_engine/deepcoin.py`（派工所写 `exchange/deepcoin.py` 不存在，按实际路径实施）：路径常量 `:82-85`（`/deepcoin/trade/trigger-order`、`trigger-orders-pending`、`trigger-orders-history`、`cancel-trigger-order`）、`build_trigger_order_payload` `:460`（字段集合恰为 CCXT 契约）、`trigger_hit` `:512`、`classify_rejection` `:558`（仅 `31`/`36` 可重试）、`validate_trigger_client_order_id` `:455`、客户端方法 `place_trigger_order` `:1096`、`cancel_trigger_order` `:1113`、`list_trigger_pending` `:1158`、`list_trigger_history` `:1220`；全部复用既有 HMAC 签名、请求头、节流与 `_classify_write/_classify_read`。
- **触发单契约以重新核对的 CCXT 源码为准**（证据 `r28-0-ccxt-trigger-order-source.txt`：`js/src/deepcoin.js` 最新提交 `e6fea73192069540770c977f4e4e883d51feda39`，2026-12-15，含带行号原文节选与文件 sha256）。与派工描述的差异见 §八第 1 条。文档标注「真实触发单行为按 CCXT 源码推断，AC-7 真实环境验证前不视为已验证」。
- **UNKNOWN 严格不重发**：`_submit_leg`（`protection.py:2516`）两阶段——取账户门→桶门并锁保护行与腿行、`PENDING→SUBMITTING` 提交后才发单次请求；`Unknown` → 腿 `UNKNOWN`，只读查证（挂单列表 + 历史列表 + `get_order` + `list_fills`），响应无 `clOrdId` 且无可比对的 `venue_order_id` 时**不得**凭 side/sz/价格推断为已创建；超 `TRADEPULSE_PROTECTION_UNKNOWN_MANUAL_REVIEW_AFTER_SEC`（默认 300）未决 → 保护 `MANUAL_REVIEW`。撤单 `Unknown` → `CANCEL_UNKNOWN`，不重复撤、不重下。
- 本地替身 `scripts/e2e/deepcoin_fake_server.py`：触发单存储与四条 HMAC 路由、字段校验、`clOrdId` 重复 `52001`、挂单/历史字段与回显开关（`set_trigger_echo_client_order_id` `:348`，用于模拟「响应不含 clOrdId」的未验证情形）、`tick` `:388`（LONG/SHORT × 止损/止盈四组合触发：同 `ordId` 普通单 + 成交 + 移入历史）、外部撤腿控制 `cancel_trigger_order` `:377`、脚本化 reject/http500/disconnect/timeout（`set_trigger_behavior` `:313`）；替身不发起任何外部网络，普通订单与既有 R20 流程零回归。
- 单测：`tests/test_deepcoin_trigger_adapter.py` 11 项（`:71` payload 键集合与取整方向、`:136` 非法输入、`:159`、`:166` 四组合触发与边界、`:206` 拒绝码分类表、`:231` 签名与路径、`:320` Accepted/Rejected/Unknown 归类、`:364` 挂单/历史翻页、`:405`、`:423`、`:453` 文档串记录 CCXT 证据与未验证项）；`tests/test_deepcoin_fake_server.py` 追加 8 项触发单用例（`:506`–`:778`），既有断言未改；`test_attach_unknown_leg_never_resends_with_fake_client`（`test_protection_executor_unit.py:328`）用假客户端断言 UNKNOWN 后创建调用次数不增加。

## 四、R28-3：保护执行器（两腿互斥 + 成交入账）— PASS

- 执行器 `runtime/python/tradepulse_runtime/execution_engine/protection.py`：入口 `run_protection_scan` `:4225`，随真实执行运行时启动（`main.py:105` `_maybe_run_protection_scan`，`:240` 注册，节拍 `PROTECTION_SCAN_SEC` 默认 5.0，时钟可注入，不靠固定 sleep 保证正确性）。扫描使用模块级轮转游标（`:82`、`_list_scan_protections` `:4190`），到末尾回绕，避免 id 靠后的保护被每轮时间预算饿死。**`send_allowed()` 为 False（真实开关默认关闭）时整轮直接返回 `skipped_not_armed`，不访问数据库与交易所、不改变保护状态**。
- 锁序与两阶段：`_locked_protection` `:689` 先取账户门→桶门再 `FOR UPDATE` 保护行并复核键集合；HTTP 一律在已提交事务之外；受理后才建本地 `orders` 行（`_ensure_leg_order_row` `:756`）。
- 挂腿与互斥：数量取**该任务**真实持仓（`positions.trade_task_id` = 保护所属任务）换算的整数张数；一腿成交/触发（`_monitor_legs` `:3004`）→ 先撤另一腿（`_cancel_leg` `:1955`，`OPEN→CANCEL_PENDING→CANCELLED`，`Unknown→CANCEL_UNKNOWN`）再入账；撤单前另一腿也已成交 → 两笔都如实入账并校验 Σ已平 ≤ 持仓，超出 → `MANUAL_REVIEW` + `oversell_detected`（不静默）。部分成交/持仓变化触发 resize（撤两腿确认后按当前数量重挂新代次）。
- 成交入账：`db.py` 抽出共用账务内核 `_book_perp_fill_locked` `:2878`；`apply_perp_fill` `:3028` 签名、门序、`BOOKING_HELD`/`DUPLICATE`/`IntentNotFound`/`BucketGateError` 行为逐行保持不变（主会话已对照 `HEAD` 原函数逐段核对）；新增 `apply_protection_fill` `:3250`（`fills` 按 `(venue, venue_trade_id)` 去重、`position_effect=CLOSE`、仅锁本任务持仓行、身份校验 `tradeId/ordId/clOrdId/side/posSide/fillSz/feeCcy/fillPx`），现金/保证金释放/已实现盈亏/手续费全部 Decimal 且与既有 perp 平仓口径同一内核。`strategy_allocations` 没有独立盈亏列，归因沿用既有 F-24 口径（`fills` 经 `allocation_id` 归因、占用随 `positions.margin` 释放）。
- 与停用/平仓联动：持仓归零 → 撤残余腿 → `CLOSED`（时延上界 = 一个扫描节拍 5 秒 + 撤单确认；撤单 UNKNOWN → `MANUAL_REVIEW`）；`cancel_requested_at` 置位 → 优先撤腿；交易所仍有腿而本地已归零 → 每轮对账发现并补撤。
- 集成测试（真实隔离 PG + 回环替身，`tests/test_protection_integration.py` 21 项）：① `:562` 全链路（入场单经既有 `process_real_order` 提交 → 替身成交 → `reconcile_real_intents` 入账 → 两腿挂上 `ATTACHED` → 止盈触发 → 止损撤销 → 入账 → 持仓归零 → `CLOSED`，`fills/positions/accounts/orders` 与替身一致并用 Decimal 独立复算）；② `:719` 部分成交后 resize 数量一致；③ `:795` 重复轮询/重启无重复腿、重复入账返回 DUPLICATE；④ `:834` 两腿都成交如实入账不超卖、`:878` 超卖 → `MANUAL_REVIEW`；⑤ `:906` 第 3 次重试成功不进兜底、`:956` 可重试耗尽与不可重试 + ALERT_ONLY；⑥ `:1026` 停用不并平仓保护保持、既有平仓链路归零后撤腿 `CLOSED`，`:1072` `cancel_requested_at` 置位后优先撤腿；⑦ `:1107` 与 `reconcile_real_intents` 反复同轮运行无重复。另有 `:1900` 轮转游标、`:1930` 未武装零网络零状态变化。

## 五、R28-4：裸仓检测、兜底与人工处置 — PASS

- 裸仓判定：需要保护、持仓>0、所需腿未全部 `OPEN`（缺失/失败/被外部撤销/UNKNOWN 未核实/数量不足）即裸仓；无持仓不算。首次 `naked_detected`，此后每 `TRADEPULSE_PROTECTION_NAKED_ALERT_SEC`（默认 300）写 `naked_alert`（`_update_naked` `:3777`）。
- 自动重试：`max_retries` 默认 3，退避 `TRADEPULSE_PROTECTION_RETRY_BACKOFF_SEC` 默认 `5,15,60`（可注入）；每代次新 `client_order_id`（`TPP` + 7 位 base36 保护 id + `S/T` + 3 位 base36 代次，共 14 字符），仅当旧腿已确定为未创建/已撤销时才开新代次；UNKNOWN 不重发。
- 重试耗尽兜底（`_handle_retry_exhausted` `:3174`、`_dispatch_fallback_action` `:3259`、`_monitor_fallback` `:3489`）：`FULL_CLOSE` → 同一事务插入 `protection_actions(SYSTEM, FALLBACK_CLOSE, 'auto-fallback', PENDING)` + 置 `FALLBACK_CLOSE` + `fallback_requested`，再调 Java 内部接口 `POST /internal/v1/execution/protections/actions`（头 `X-Internal-Token`）；**全平订单与 intent 由 Java 用既有平仓链路创建**（`PositionProtectionActionExecutor.applyFallbackClose` `:260`），Python 绝不自行建单；Java 不可用则保持 `FALLBACK_CLOSE` 退避重试。持仓归零 → 撤残余腿 → `CLOSED`；平仓单被拒/未知 → `MANUAL_REVIEW`，不无限反复下单。`ALERT_ONLY` 不自动全平。
- 人工处置 REST `POST /api/v1/trade-tasks/{taskPublicId}/protections/{protectionPublicId}/actions`（`ProtectionController.java`；处理器 `PositionProtectionActionExecutor.java:93`，锁序 门 → 任务行 → 保护行 `FOR UPDATE`）：`REARM`（`:151`，仅 `MANUAL_REVIEW|ALERT_ONLY|RETRY_EXHAUSTED`，执行器用新代次重挂且先处理未证实撤销的旧腿）、`FALLBACK_CLOSE`（`:260`，幂等：已有在途平仓单则不重复建单）、`ACCEPT_ALERT_ONLY`（`:187`）、`MARK_RESOLVED`（`:220`，持仓=0 才允许）；非法迁移 409 `PROTECTION_STATE_INVALID`/`POSITION_EMPTY`/`POSITION_OPEN`/`FALLBACK_IN_FLIGHT`。动作全部持久化于 `protection_actions` 并写 `protection_events`。
- 兜底平仓在锁内失败的处理：平仓链路抛错时由 `FallbackCloseFailedException`（`PositionProtectionActionExecutor.java:346`）抛出事务边界整体回滚，门面在回滚后以独立事务 `recordFallbackFailure`（`:433`）落 `FAILED` 动作、`fallback_failed` 事件与 `MANUAL_REVIEW`（见 §九第 2 条）。
- 审计事件：attempt、accepted/rejected、unknown、reconciled、triggered、sibling_cancelled、fill、closed、retry、exhausted、fallback_requested/submitted/failed/unknown、alert_only、manual_action 等每步一条，持久化并可经只读 API/DB 查询。
- 测试：`PositionProtectionApiIntegrationTest` h) 组 `:550/:598/:686/:705/:763/:847/:874/:906`（鉴权/归属/非法迁移各 409 码/`FALLBACK_CLOSE` 连调两次仅一张 CLOSE 订单 + 一条 intent/`REARM` 字段复位/`ACCEPT_ALERT_ONLY`/`MARK_RESOLVED`/锁前预检失败与锁内链路失败均落 FAILED + `MANUAL_REVIEW`），i) 组 `:953/:1049/:1083`（内部接口 token 401/404、与 REST 共用处理器、同 idempotencyKey 不建第二张单、`NO_POSITION`/已关闭分支），j) `:1151` **D3 隔离反例**（同账户同标的另一持仓与订单不变）；Python `:1144` 重试耗尽 + FULL_CLOSE 自动兜底（内部接口恰一次、全平单经既有提交器发出、成交入账、现金独立复算、另一任务持仓与订单完全不变、重复扫描不产生第二张单）、`:1373` 外部撤腿、`:1418` ALERT_ONLY 不自动平仓、`:1494/:1544/:1583` UNKNOWN 查证收敛/无 clOrdId 回显保持 UNKNOWN → `MANUAL_REVIEW`/证明未创建不重发、`:1619` 内部接口不可用保持 `FALLBACK_CLOSE`、`:1707/:1812` REARM 新代次。

## 六、R28-5：AC-7 验收准备 — PASS

- `docs/superpowers/specs/2026-12-22-position-protection-design.md`（18 节：决策与范围、配置与环境变量、V71 数据模型、登记规则、保护/腿状态机与迁移表、触发单证据级别、执行器流程与互斥竞态、入账口径、裸仓/重试/兜底/人工处置/事件词表、REST 与内部接口摘要、锁序、与 D3/停用/平仓/对账兼容、部署与角色权限、未验证项、后续待办、既有问题）。
- `docs/superpowers/api/2026-12-22-position-protection-api.md`（通用约定、`ProtectionView/LegView/EventView` 字段、四动作前置与效果、全部状态码与错误码、幂等与 `allowedActions`、内部接口、curl 占位示例）。
- `docs/superpowers/specs/2026-12-22-ac7-acceptance-checklist.md`（前置条件、操作步骤、交易所侧核对项与本地对照、证据采集与脱敏、失败判定/回滚/恢复、只能在真实测试网完成的事项，明确脚本不替代真实 AC-7）。
- `scripts/e2e/ac7_acceptance_check.py`（纯标准库、无网络）：`--plan`、`--preflight`（只检查环境变量**名称**与开关布尔结论，不打印值）、`--verify <evidence.json>`（订单/成交/手续费/持仓/保护腿一致性，18 项检查）、`--rehearsal`（内置假数据好样例 18/18 通过；故意损坏样例 4 项失败并被拒）；脱敏样例 `scripts/e2e/ac7_acceptance_evidence_sample.json`（占位假数据）。
- 主会话复跑（`r28-main-ac7-script-selftest-rerun.txt` 为 B 在最终树上的原始输出；`r28-main-ac7-script-selftest.txt` 为实施子代理自测原始输出，两者结果一致）：`--plan` 退出 0；`--rehearsal` 退出 0；`--verify` 样例 18/18 退出 0；干净环境 `--preflight` 按预期非零退出且 `network.none` 通过。

## 七、R28-6：回归、证据文件与命令

> 全部命令由 B 在最终源码 `85ee23d` 对应工作区**串行**执行（同一时刻至多 1 个 Maven / npm build / pytest 全量）。Java 使用 Testcontainers PostgreSQL 与回环 `DeepcoinTestServer`；Python 使用一次性容器 `tradepulse-r28-py-pg`（`postgres:16-alpine`，`127.0.0.1:55437`，`psql` 顺序应用 `V1..V71`）与回环替身；无真实网络、无真实凭据。

### 7.1 证据文件与结果

| 证据文件（`iterations/028/evidence/`） | 等价命令 | 结果 |
|---|---|---|
| `r28-0-ccxt-trigger-order-source.txt` | 抓取 `raw.githubusercontent.com/ccxt/ccxt/master/js/src/deepcoin.js` 并记录来源提交、时间、sha256 与带行号节选 | 提交 `e6fea731…`（2026-12-15）；创建/挂单/历史/撤单路径与字段原文 |
| `r28-main-java-focused.txt` | `mvn -o -B -pl tradepulse-bootstrap -Dtest='<28 类>' test`（2 个新类 + F41/F42/F43、`DeepcoinRealExecutionIntegrationTest`、`TradeTaskApiTest`、`PaperApiTest`、`PaperAccountDeletionApiTest` 等 26 个回归类） | **472 tests, Failures 0, Errors 0, Skipped 0**，BUILD SUCCESS，**03:25 min**（新类 7 + 18；21:26:22–21:29:49） |
| `r28-main-java-full.txt` | `mvn -o -B -pl tradepulse-bootstrap test`（含调用 Python 子进程的契约类） | **1576 tests, Failures 0, Errors 0, Skipped 0**，BUILD SUCCESS，**36:14 min**（上一轮 1551 + 本轮新增 25；21:42:03–22:18:18）；日志末尾 Surefire 在 `System.exit(0)` 后 30s kill self fork 的警告与前几轮相同 |
| `r28-main-python-unit.txt` | `runtime/python`：`.venv/bin/python -m pytest -q -p no:cacheprovider tests/test_deepcoin_trigger_adapter.py tests/test_deepcoin_fake_server.py tests/test_protection_executor_unit.py tests/test_deepcoin_adapter.py` | **97 passed** in 10.90s |
| `r28-main-python-integration.txt` | `PG_DSN=<隔离库> .venv/bin/python -m pytest -q -p no:cacheprovider tests/test_protection_integration.py` | **21 passed** in 26.77s |
| `r28-main-python-full.txt` | `PG_DSN=<隔离库> .venv/bin/python -m pytest -q -rs -p no:cacheprovider` | **1330 passed, 3 skipped** in 292.66s（0:04:52）；3 个跳过与第 26 轮完全相同（本地真实数据缺失、`runtime_sandbox` 角色缺失、库内无 ACTIVE 策略），非本轮失败 |
| `r28-main-web-tsc.txt` | `apps/web`：`npx tsc -b --pretty false` | **EXIT=0** |
| `r28-main-web-node-test.txt` | `apps/web`：`node --experimental-strip-types --test tests/*.test.ts` | **tests 465, pass 464, fail 0, skipped 1**（与第 26 轮一致） |
| `r28-main-web-build.txt` | `apps/web`：`npm run build` | 成功（EXIT=0），vite **built in 4.93s** |
| `r28-main-ac7-script-selftest.txt` | `ac7_acceptance_check.py --plan / --preflight（干净与占位两种）/ --rehearsal / --verify（样例与损坏样例）` | 7 条命令退出码均符合预期；`--preflight` 输出经 `value_leak_check=PASS` 确认不含任何占位值 |
| `r28-main-ac7-script-selftest-rerun.txt` | B 复跑：`--plan`、`--rehearsal`、`--verify scripts/e2e/ac7_acceptance_evidence_sample.json`、`env -i ... --preflight` | 退出码 0 / 0 / 0 / 1 均符合预期；`--rehearsal` 好样例 18/18、损坏样例 14 通过 4 失败被拒；`--verify` 18/18；干净 `--preflight` 3 通过 6 失败且 `network.none` 通过 |

说明：Java 定向回归（`r28-main-java-focused.txt`）刻意不含 `PaperMarginEngineContractTest`/`DeepcoinRealExecutionContractTest` 两个调用 Python 子进程的契约类（当时 Python 侧尚有一处收尾修改），二者已在最终树的 Java 全量中通过。

### 7.2 Web

`apps/web/src/features/paper/types.ts` 的 `OrderSource` 联合类型补入 `'PROTECTION'` 字面量（+2/−2，仅类型与注释），使前端类型与新增的 `order_source` 取值一致；无 exhaustive switch 或标签映射依赖该类型（`enumLabel` 对未知值回显原码）。已回归 tsc / node test / build。

### 7.3 后台任务与子代理

| 编号 | 类型 | 目的及写入范围 | 启动时间（+0800） | 预计耗时 | 状态 | 结果核对与证据位置 |
|---|---|---|---|---|---|---|
| T-01 | Explore 子代理 | Java 执行链路只读摸底 | 20:19 | 10 分钟 | 已回收（约 10.6 分钟） | 结论用于契约设计与 Java 派工 |
| T-02 | Explore 子代理 | Python 执行链路只读摸底 | 20:19 | 10 分钟 | 已回收（约 6.1 分钟） | 结论用于契约设计与 Python 派工；发现派工引用的第 20 轮 CCXT 证据不存在 |
| T-03 | implementer 子代理 | Java 侧实施；写入仅 `tradepulse-bootstrap/**` | 20:52 | 70–110 分钟 | 已回收（首轮约 28.3 分钟；验收发回修复后约 8.6 分钟） | `git status`/`git diff --stat` 核对范围一致；主会话读 diff 并亲自复跑 `r28-main-java-focused.txt`、`r28-main-java-full.txt` |
| T-04 | implementer 子代理 | Python 侧实施；写入仅 `runtime/python/**`、`scripts/e2e/**` | 20:52 | 90–140 分钟 | 已回收（首轮约 37.8 分钟；验收发回修复后约 6.1 分钟） | 范围一致；主会话对照 `HEAD` 原函数核对 `apply_perp_fill` 抽取，亲自复跑 `r28-main-python-*.txt` |
| T-05 | implementer 子代理 | R28-5 文档与 AC-7 脚本；写入仅 `docs/superpowers/**`、`scripts/e2e/ac7_*` 与自测证据 | 21:27 | 30–40 分钟 | 已回收（约 21.4 分钟） | 范围一致；主会话复跑脚本自测结果一致，抽查文档与代码一致 |
| T-06 | 后台任务 | Java 定向回归（28 类） | 21:26 | 4 分钟 | 已回收（exit 0，472/0/0/0） | `r28-main-java-focused.txt` |
| T-07 | 后台任务 | Python 证据首跑 | 21:34 | 6 分钟 | **失败（主会话命令错误）** | 解释器用了相对路径，`cd` 后找不到，三份日志 `EXIT=127`、**未运行任何测试**；已用绝对路径重跑并覆盖（T-08 与前台复跑） |
| T-08 | 后台任务 | Python 全量 | 21:36 | 5 分钟 | 已回收（exit 0，1330 passed / 3 skipped） | `r28-main-python-full.txt` |
| T-09 | 后台任务 | Java 全量 | 21:42 | 36–40 分钟 | 已回收（exit 0，1576/0/0/0） | `r28-main-java-full.txt` |

- 交接前无运行中的后台任务或子代理；`PIR-Inflight: []`。隔离容器 `tradepulse-r28-py-pg` 仅含一次性测试数据，保留未删（非共享工作区文件）。

## 八、对派工的偏离与解释（均已在代码/文档中写明）

1. **触发单字段按重新核对的 CCXT 源码，而非派工描述**。派工写「`orderType=trigger`、请求含 `instType`、`triggerPxType=last`」且引用「第 20 轮 CCXT 源码证据」——该证据在 `iterations/020/evidence/` 中**不存在**（全目录无 trigger 路径记录）。派工自身要求「以实现时再次核对的证据为准并写明出处」，故按 CCXT `e6fea731` 实现：创建请求字段恰为 `instId, productGroup=Swap, sz, side, orderType=market, triggerPrice, isCrossMargin=1, tdMode=cross, posSide, mrgPosition=merge, clOrdId`，不发送 `instType`/`triggerPxType`/`price`；`clOrdId` 按派工要求发送，但 CCXT 不为触发单设置该字段，交易所是否接受/回显属未验证项。挂单/历史响应样例无 `clOrdId`、无 `state/accFillSz`，故 UNKNOWN 查证设计为查不到即保持 UNKNOWN。挂单分页沿用 `index` 参数，真实接口是否接受未验证。
2. **方向非法采取「拒绝真实开仓」的强解释**。派工给出「拒绝登记 / 置可诊断状态」两种选择；选择前者并在订单落库前 fail-closed（422 `PROTECTION_PRICE_INVALID`，零写入），理由是真实持仓不应带着方向非法的保护开仓；拒绝原因经既有 422 / `autoExecute` 拒绝记录持久化，不静默。两者皆空的既有 REAL 计划完全不受影响（测试 c 证明）。
3. **兜底全平由 Java 统一创建，Python 经新增内部接口调用**。Python 侧没有任何平仓单创建能力（`orders + order_submit_intents` 一直由 Java 创建），故 REST 动作与自动兜底共用同一 Java 处理器；Python 先持久化 SYSTEM 动作保证幂等与重启不丢，自身绝不建单。
4. **保护腿本地 `orders` 行由 Python 执行器在受理时创建，永不 `NEW`、无 intent**（派工允许此模型并要求处理停用清扫；实测该模型天然不与 `claim_one`、NEW 清扫、intent 巡检、`hasPendingCloseOrder` 冲突）。
5. **新增 `cancel_requested_at`**：既有平仓路径建单成功的同一事务内置位，使执行器在平仓成交前优先撤腿，缩短两腿与市价平仓并存的时间窗（派工只要求归零后收敛）。
6. **契约 DDL 在验收中修正一处**：`entry_order_id` 外键补 `ON DELETE CASCADE`（见 §九第 1 条），属 B 自己的契约遗漏，不是派工偏离，列此备查。
7. **`MANUAL_REVIEW` 下持仓归零时保持 `MANUAL_REVIEW`**，待人工 `MARK_RESOLVED`；其余非终态归零后转 `CLOSED`。UNKNOWN 查证为「未创建/已撤销」后需人工 `REARM` 才开新代次。内部接口返回 401 时按不可用退避重试（不建单）。
8. **派工中的路径笔误**：`runtime/python/tradepulse_runtime/exchange/deepcoin.py` 实为 `execution_engine/deepcoin.py`；`test_deepcoin_real_execution.py` 不存在，实际为 `test_real_execution_integration.py`；回归命令中的 `mvn -o -b` 应为大写 `-B`。
9. **Web 仅 1 处类型改动**（派工不要求，改后已回归）；Web 保护面板未做，列入后续轮。

## 九、验收中修复的问题（如实）

1. **V71 `entry_order_id` 外键缺 `ON DELETE`（主会话契约 DDL 遗漏）**。既有 `PaperService.deleteAccount` 先删成交再删订单；任何曾有过保护记录（哪怕已 CLOSED）的账户删除时都会外键违例变 500。修复为 `ON DELETE CASCADE`，补测试 `k_deleteAccountWithProtection_cascadesProtectionRows`（`PositionProtectionApiIntegrationTest.java:1227`）。
2. **兜底平仓在锁内失败会抛 `UnexpectedRollbackException`**。内层 `PaperPositionService` 的 REQUIRED 事务抛 `ApiException` 会把共享事务标为 rollback-only，执行器捕获后正常返回则提交失败，`FAILED` 动作与 `MANUAL_REVIEW` 全丢；原失败测试只覆盖锁前预检失败。修复：异常抛出事务边界整体回滚，门面在回滚后以独立事务落失败记录（`FallbackCloseFailedException`、`recordFallbackFailure`）；补测试 `:906`（REST）与 `:1083`（内部接口，更新 Python 预插入的 PENDING 行）。
3. **保护扫描无轮转游标会饿死靠后的保护**。每轮有时间预算且每个保护需多次带节流的交易所读，固定 `ORDER BY id LIMIT` 使 id 靠后者永远排不到，裸仓检测被无限期延迟。修复为与 `real_execution._reconcile_cursor_id` 同思路的轮转游标；补单测 `:427` 与集成 `:1900`。
4. **未武装时仍有交易所只读请求**。派工要求「默认真实开关关闭时不武装真实网络」；修复为 `send_allowed()` 为 False 时整轮跳过（零数据库访问、零网络、零状态变化）；补单测 `:468` 与集成 `:1930`，并更正 `main.py` 一句过时注释。
5. `apps/web` `OrderSource` 类型缺 `'PROTECTION'`（运行时无影响，类型与契约不一致），已补并回归。

所有引用证据均以修复后的最终代码为准（§七）。全程未删既有断言、未弱化标准；新增并发/幂等用例均为真实隔离 PostgreSQL + 回环替身，未用固定 sleep 伪造顺序。

## 十、新发现的既有缺陷（非本轮引入、未修改，建议 A 排期）

- `order_submit_intents.order_id`（V68）与 `trade_tasks.execution_connection_id`（V67）外键无 `ON DELETE`：删除带真实执行意图或 REAL 任务的账户会在 `deleteByAccountId`/删连接时外键违例。本轮测试 k 为避开该问题先解绑连接。该问题自第 20/23 轮起存在，与保护功能无关，未在本轮扩大范围修复。

## 十一、边界、未验证项与复核重点

- **未验证（只能真实环境完成）**：Deepcoin 触发单的真实字段/受理、`clOrdId` 是否接受与回显、触发后同 `ordId` 普通单与成交查询、挂单分页 `index`、触发价类型默认值；真实成交回报字段。**AC-7 仍为 `UNVERIFIED`**，本轮全部证据为隔离 PostgreSQL + 本地回环替身的离线/协议证据。
- **限制**：保护仅覆盖「REAL 任务经计划开仓且 input 带 stop/target」；兜底复用既有 `verifyClosePositions`（交易所该合约持仓须与本任务本地持仓一致），合并持仓场景以 `VENUE_POSITION_MISMATCH` 转 `MANUAL_REVIEW`；告警仅持久化事件，未新建推送通道；Web 保护面板未做；扫描时延随保护数量增加（每轮受 10 秒预算与交易所节流约束）。
- **未运行项及原因**：真实交易所/测试网（用户未授权、AC-7 暂停）；`tradepulse-paper-e2e-pg`（55432）所对应的 e2e 环境全链路脚本（该库仅迁移到 V66，非本轮隔离库；本轮以 Testcontainers 与一次性容器验证）；真实凭据相关一切检查。
- **建议 A 复核重点**：
  1. §八第 1、2 条两项解释是否接受（触发单字段来源；方向非法 fail-closed）。
  2. `db.py` 的 `apply_perp_fill` 抽取是否逐行等价（`_book_perp_fill_locked` `:2878`、`apply_perp_fill` `:3028`）。
  3. 两阶段提交与 UNKNOWN 不重发（`protection.py:2516`、`:2346`）、两腿互斥与超卖检查（`:3004`）。
  4. 兜底链路的跨语言接缝：Python 集成测试用 `FakeAdmissionServer` 路由模拟 Java 动作处理器（按既有播种方式建 CLOSE 订单 + PENDING intent），真实处理器由 Java 测试 h)/i)/j) 覆盖；二者共用同一内部接口契约。
  5. §九各项修复的测试是否足以证明原缺陷已闭合；§十既有缺陷的排期。

## 十二、状态文件与交付说明

- 本报告写入 `iterations/028/implementation-report.md`（新建）；`state.yaml` 仅更新 B 字段：`phase: READY_FOR_REVIEW`、`status: IMPLEMENTING`、`iteration: 28`、`workspace.current_revision: 85ee23d14dd1181dd6f0ecc2dff9899d519e5c7f`、`workspace.current_dirty_files: []`、`artifacts.repair_prompt: iterations/028/repair-prompt.md`、`artifacts.implementation_report: iterations/028/implementation-report.md`、`artifacts.review_report: iterations/027/review-report.md`（保持）、`next_action` 指向独立 A。`history`、`iteration` 之外的 A 字段、`acceptance_criteria`、`allowed_paths`、`open_questions`、`constraints` 均未改动。
- `plan.md` 仅在文末追加「第 28 轮说明」，未改任何已裁决结论。
- 源码提交 `85ee23d14dd1181dd6f0ecc2dff9899d519e5c7f` 已推送并核对远端；本报告、证据目录、`state.yaml` 与 `plan.md` 由主会话随后单独提交并推送，文档提交 SHA 在交接回复中单列。
