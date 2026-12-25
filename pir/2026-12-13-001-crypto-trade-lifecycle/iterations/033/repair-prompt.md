Prompt status: READY
PIR-Iteration: 33
PIR-Required: ["R33-1", "R33-2", "R33-3"]
接收方：B（实施）
来源：用户于 2026-12-23 明确指示「明确推进 AC-7」；A 第 32 轮独立评审 `iterations/032/review-report.md`（ROUND_ACCEPTED，96/100，AC-1..AC-6 PASS、AC-7 UNVERIFIED，整体 6/7）。本文件是**第 33 轮计划内交付派工**（`repair_prompt` 字段为历史命名），不是缺陷修复；只补齐 AC-7 的离线执行/证据工具与真实 PG 离线演练，不执行真实 Testnet/Demo 下单，不把 AC-7 标 PASS。

## 一、任务与不可变约束

- 任务 `2026-12-13-001-crypto-trade-lifecycle`，批次 `pir/2026-12-13-001-crypto-trade-lifecycle/`，第 33 轮。分支 `features/261213-trend-smc-full-chain`。开工前 `git pull --ff-only` 后 HEAD 应包含 A 的第 33 轮派工提交（其父提交为第 32 轮评审提交 `4f9ef7d`）；被审源码/实施基线为 `f6700248736cf2458c143d867fabd454375d1db9`（S），在其上实施。
- 用户 2026-12-23 明确推进 AC-7，但**没有**提供已确认的 Deepcoin Testnet/Demo 环境、测试账户/测试资产、凭据注入或另行书面授权（环境/账户/标的/最大张数或名义/时间窗/执行人/是否允许 `TRADEPULSE_ALLOW_MAINNET=true`/是否允许触发保护并平仓）。因此本轮**不得**访问真实交易所/测试网或真实主网、不得使用或回显真实 Deepcoin 凭据、不得读取真实资金、不得发送任何真实下单/撤单/触发单/设置杠杆/保证金/持仓模式/划转请求。真实 AC-7 执行仍待用户补齐前置条件后另行派工。
- 本批历史约束全部保留：**禁止使用或回显真实 Deepcoin 凭据，禁止真实下单、访问真实交易所/测试网、读取真实资金；测试与回归期间必须零外网访问。** 验证只用隔离 PostgreSQL（项目既有 Testcontainers / 本地 docker `postgres:16-alpine`）、测试凭据与本地回环 HTTP 替身；真实执行开关与保护开关默认关闭，不解锁真实使用；不把 AC-7 或任何本轮子项写成真实 AC-7 PASS（AC=UNVERIFIED 由 A 评）。
- 只允许在现有分支推进；允许路径以 `state.yaml` 为准：`tradepulse-bootstrap/`、`runtime/python/`、`scripts/e2e/`、`docs/superpowers/specs/`、`docs/superpowers/api/`（本轮预计只改 `scripts/e2e/`、`runtime/python/tests/`、`docs/superpowers/specs/`，不要求 Java/Web 改动）。禁止改 A 的历史评审/实施报告（`iterations/032/` 及更早文档不可改）、禁止改 `history`、禁止改 `plan.md` 已裁决结论。保留轮次前既有未跟踪文件 `pir/2026-12-13-001-crypto-trade-lifecycle/iterations/013/evidence/r13-2-indicator-ref-attempt-4.txt`，不触碰不提交。本轮无需数据库变更；如确需，只在 V72 之后追加新迁移（V73+），不得改已合入 V71/V72。
- D3「仅本交易」约束不放宽；`ExecutionBucketGate` 锁序（账户→桶→业务行）与账本 Decimal 口径不变；不调用交易所设置杠杆/保证金模式/持仓模式/划转等写接口。
- 不得降低标准；既有通过断言不得删除/弱化；导出器/测试不得使用 mock DB 冒充真实 PostgreSQL 验证；不得把模板/示例/离线演练证据当作真实 AC-7 证据。所有示例/模板/测试夹具均为占位假数据，不含真实凭据/账户/订单。
- 本机资源约束：4 vCPU / 16GB，同一时刻最多运行 1 个重型命令（`mvn test` / `mvn verify` / 调用 Maven 的脚本 / `/opt/chrome-testing/chrome-wrapper.sh` / esbuild、vite、npm build）；不要用 `MAVEN_OPTS` 或 `-DargLine` 调高堆上限。
- 本轮**明确不做**：访问真实 Deepcoin/测试网、真实下单/撤单/触发单、修改真实执行开关默认值、变更 D3/账本/保护状态机语义、把 AC-7 标 PASS。只交付 AC-7 脱敏证据导出器、真实 PG + 回环替身全链路证据闭环演练、文档与干净树证据。

## 二、接手条件与交付步骤

1. **先拉取再动手**：`git pull --ff-only` 取到 A 的第 33 轮派工提交，记录拉取前后 SHA；读 `state.yaml`、本提示词、`iterations/032/review-report.md`、`docs/superpowers/specs/2026-12-22-ac7-acceptance-checklist.md`、`scripts/e2e/ac7_acceptance_check.py`、`scripts/e2e/ac7_acceptance_evidence_sample.json`、`runtime/python/tests/test_protection_integration.py`、`runtime/python/tests/test_real_execution_integration.py`、相关 schema（V9/V14/V50/V51/V58/V59/V66/V67/V68/V71/V72）。拉取失败或分叉按规则记 `BLOCKED`，不得绕过。
2. 开工前把 `state.yaml` 更新为 `phase: IMPLEMENTING` / `status: IMPLEMENTING` / `iteration: 33`，保留 `workspace.current_revision` 为 `f6700248736cf2458c143d867fabd454375d1db9`（源码完成后再改），写本轮 `next_action`；只改 B 负责的进度字段，不动 A 的约束/历史/AC。
3. 按 §三～§五实施；§六为交接回复必须包含。
4. 全部完成后**先提交并推送本轮源码/测试/文档**，得到源码提交 SHA（S_new）；再在**该提交的干净工作树**（`git status --porcelain` 为空）上重跑 §五要求的回归并保存原始日志（日志头记录 `git rev-parse HEAD`、预期 S_new、工作树位置、运行前后 `git status --porcelain`、实际完整命令、起止时间）；随后写 `iterations/033/implementation-report.md`（`COMPLETED` 或如实 `PARTIAL`/`BLOCKED`），更新 `state.yaml`：`phase: READY_FOR_REVIEW`、`status: IMPLEMENTING`、`iteration: 33`、`artifacts.repair_prompt: iterations/033/repair-prompt.md`、`artifacts.implementation_report: iterations/033/implementation-report.md`、`artifacts.review_report: iterations/032/review-report.md`、`workspace.current_revision`: S_new、`current_dirty_files` 如实清空、`next_action` 指向 A 独立复核；**不要**自行往 `history` 加条目；提交并推送报告、证据、state。回复 A「执行完成，等待评审」（或如实 PARTIAL/BLOCKED），不要自动开始下一轮。

## 三、R33-1 AC-7 脱敏证据导出器（离线、只读 DB、风险关闭）

新增 `scripts/e2e/ac7_evidence_export.py`（路径可微调但必须在 `scripts/e2e/`，并在报告和文档写明；可复用 `ac7_acceptance_check.py` 的 schema 常量/校验函数但不修改其网络边界）。目标：在真实 Testnet/Demo 环境完成操作后，操作者可只读本地业务库并提供一个脱敏的外部事实快照 JSON，一键生成符合 `ac7_acceptance_check.py --verify` 的 `ac7-evidence.json`，避免手工抄写 DB 字段导致证据错误；同时该工具可在离线替身/PG 上演练。

**必须做到：**

1. **CLI 与输入边界**：
   - 参数至少：`--task-public-id <UUID>`（必填）、`--environment <别名>`（必填，如 `TESTNET_ALIAS`/`DEMO_ALIAS`，不含密钥）、`--snapshot <path>`（必填，脱敏外部事实快照 JSON）、`--out <path>`（必填或默认标准输出，二选一并在文档写明；建议写文件且原子替换，失败不留下半成品）、`--dsn-env` 默认 `PG_DSN`（只从环境变量读 DSN，绝不接受命令行明文 DSN，不打印 DSN/口令）。
   - 快照 JSON 字段（全部为脱敏/占位允许；真实运行由操作者从测试环境页面/只读 API 填入，工具不联网）：
     ```json
     {
       "environment": "TESTNET_ALIAS",
       "accountPublicId": "<account public uuid>",
       "venueBalanceBefore": "1000",
       "venueBalanceAfter": "1029.811",
       "cashBefore": "1000",
       "positionQuantityBefore": "0.003",
       "positionQuantityAfter": "0",
       "disabledAt": "2026-12-22T00:06:00Z",
       "note": "脱敏说明（可选）"
     }
     ```
     `accountPublicId` 必须与 `--task-public-id` 所属账户一致；`positionQuantityBefore/After` 用于与 DB 成交汇总核对；`disabledAt` 可省略时从 `trade_task_logs` 最近 `event='DISABLED'` 推导，推导不到则 fail-closed。快照不得含凭据/密钥/完整 DSN/真实个人信息；导出脚本须拒绝/脱敏禁止字段（可复用 `ac7_acceptance_check.py` 的 forbidden scan 或同口径）。
2. **只读与脱敏**：
   - 使用 `PG_DSN` 连接后在**只读事务**内查询（`SET TRANSACTION READ ONLY` 或等价），不得 INSERT/UPDATE/DELETE；设置 UTC 时区；建议只查询必要列/表，不读取 `exchange_secrets` 的任何密文/明文列、`raw_last_response`、`raw_last_detail` 等敏感/原始字段。
   - 输出 JSON 严格只含 `ac7_acceptance_evidence_sample.json` 允许的字段（`schemaVersion: 1`、`kind: ac7_offline_evidence`、`generatedAt` UTC、`environment`、`note`、`account`、`task`、`orders`、`fills`、`protections`、`accounting`、`disableCheck`）；不得含 API Key/Secret/Passphrase/JWT/token/DSN/密码/Authorization/DC-ACCESS 头/原始请求响应/内部备注。stdout/stderr 只输出安全摘要，不打印 DSN、环境变量值或敏感字段；异常处理须脱敏（只报错误类别/安全字段，不把 DSN 或原始 SQL 参数打印出来）。
3. **DB 到证据的映射（按当前迁移 V1..V72 实际列；必须在报告列明所用表/列与关键推导）**：
   - **task/account**：按 `trade_tasks.public_id` 查任务；要求 `execution_channel='REAL'`、存在 `execution_connection_id` 且连接 `venue='DEEPCOIN'`、`status` 合理（按实际 schema 读取连接 `public_id` 作 `task.executionConnectionPublicId`）、账户 `mode='LIVE'`/`asset_class='CRYPTO'`/`currency='USDT'`。`task.instrumentId` 取任务 `instrument_id`；`instId` 取该任务实盘意图/保护记录中的 Deepcoin `inst_id`（必须唯一一致，或按既有映射 `BINANCE:SWAP:BTC-USDT`→`BTC-USDT-SWAP` 等，优先 DB 事实并校验一致）；`direction` 取该任务 OPEN 订单/保护的方向（须一致）；`task.publicId` 输出任务 UUID。
   - **orders**：查询该 `trade_task_id` 的全部订单（按 `created_at, id` 稳定排序），包含 PLAN 入场、PROTECTION 腿、FALLBACK/MANUAL 平仓等实际订单。字段从 DB 真实读取：`orderPublicId=orders.public_id`、`clientOrderId`、`venueOrderId`、`orderSource`、`orderType`、`positionEffect`、`direction`、`side`（统一大写）、`status`（按 DB 值；`CANCELED`/`CANCELLED` 保持与现有数据一致并在报告说明）、`quantity`、`price`、时间戳；`contracts`/`contractValue` 从匹配的 `order_submit_intents`（`contracts`/`contract_value`）或 `protection_legs`+`position_protections`（`contracts`/`contract_value`）取得并校验一致性；`filledContracts`/`feeTotal`/`avgFillPx`/`feeCcy` 以该订单的 `fills` 十进制汇总/加权均价为准，且与 `order_submit_intents`/`protection_legs` 中对应累计字段（若有）核对；任何缺失/冲突/无法证明来源的必填字段必须 fail-closed（非零退出、不写半成品），不得凭空补零/补默认掩盖。
   - **fills**：查询该任务订单下的全部 `fills`（通过 `orders.trade_task_id` 归属，按时间/id 稳定排序）。`venue` 取 `fills.venue`（须 `DEEPCOIN`）、`venueTradeId`、`orderPublicId`/`clientOrderId`/`venueOrderId` 来自订单、`direction`/`positionEffect` 来自 `fills`（空值按实际回退仅当 schema 允许且报告说明；AC-7 数据应非空）、`side`/`posSide` 依据既有方向/开平组合推导（LONG OPEN buy/long、LONG CLOSE sell/long、SHORT OPEN sell/short、SHORT CLOSE buy/short，必须与 `ac7_acceptance_check.py` 同口径）、`contracts`、`baseQuantity=fills.quantity`、`price`、`fee`、`feeCcy`（须 `USDT`，否则让 `--verify` 判失败/脚本失败）、`realizedPnl`、`tradeTime`（UTC ISO）。
   - **protections**：查询该任务全部 `position_protections`；必须存在至少一条（AC-7 清单要求保护链）；字段映射 `publicId/status/fallbackMode/direction/entryOrderPublicId/entryPrice/stopPrice/takeProfitPrice/contracts/contractValue/positionQuantity/createdAt/closedAt`；`positionQuantity` 取保护实际计划/持仓基础数量口径并满足 `--verify` 对 `contracts*contractValue == entry fills base` 的核对（若 DB 字段有差异，以 DB 事实为准并 fail-closed 暴露，不静默改数）；`closePath` 从真实事实推导：有 `fallback_order_id` 或 `fallback_filled` 事件→`FALLBACK_CLOSE`；保护腿成交/`leg_triggered`/`fill_booked` 且腿成交基础数量合计=保护数量→`PROTECTION_LEG`；非保护平仓单成交基础数量=保护数量→`MANUAL_CLOSE`；否则 `NONE`（若平仓证据矛盾则 fail-closed）。`legs` 查询 `protection_legs` 全代次，映射全部示例字段（`orderPublicId` 经 `leg.order_id` 关联 orders.public_id；`filledContracts/feeTotal/realizedPnl/avgFillPx/feeCcy` 与 fills 汇总核对；`clientOrderId` 格式/标记保留原值交给 verify 校验）；`events` 从 `protection_events` 按 id 升序输出 `eventType`、`actor`（仅允许字段；不得输出 detail 中的原始交易所响应/敏感内容）。
   - **accounting**：`cashBefore` 取快照（与本地 DB 历史一致性由操作者负责但 exporter 可校验与 fills 的算术关系），`cashAfter` 取当前 `accounts.cash`；`feesTotal`/`realizedPnlTotal` 按 fills 十进制汇总（与快照/DB 冲突时 fail-closed 或交由 verify 失败，报告说明策略）；`marginNetChange` 在持仓归零的 AC-7 证据写 `"0"`，但必须确认该任务相关 `positions` 已无未平仓行（否则 fail-closed）。
   - **disableCheck**：`disabledAt` 取快照或 `trade_task_logs` 最近 `DISABLED`；核对任务当前 `enabled=false`（或等价按 DB 事实），`newSubmissionsAfterDisable` 按该任务在 `disabledAt` 之后新增的 `orders` / `order_submit_intents`（含 `created_at`/`last_submitted_at` 等实际提交时间，报告写清口径）真实计数，输出整数（不得硬编码 0；若不为 0，让 `--verify` 明确 FAIL）。
   - 使用 `Decimal` 处理所有数值，输出规范十进制字符串（无科学计数法/无多余尾零或固定精度可被 verify 解析；报告说明格式化方式）。
4. **安全/离线**：脚本自身不得导入/使用网络模块（不访问任何外部主机、不解析/请求交易所 URL）；不执行 DDL/DML；不调用真实执行开关相关写路径。输出前可调用本地校验逻辑自检，但不得修改 `ac7_acceptance_check.py` 既有离线校验语义；若复用其函数需保证无循环副作用。
5. **单元/CLI 测试**（新增测试文件建议 `runtime/python/tests/test_r33_ac7_evidence_export.py`，可含纯单元 + 真实 PG 集成）：
   - 至少覆盖：正常导出（配合 R33-2 真实 PG 全链路数据）→ 输出通过 `ac7_acceptance_check.py --verify`（直接调用 `verify_evidence` 全部 PASS 且 CLI `--verify` 退出码 0）；缺失/错误 task、非 REAL 任务、非 LIVE 账户、缺 protections/fills、未平仓、快照不匹配、禁用后新提交计数非 0、非法/含敏感字段快照等 fail-closed 或 verify 明确失败；输出/日志不含 sentinel 密钥、Passphrase、DSN 密码、Authorization/DC-ACCESS/内部 token；`--out` 失败不产生半成品（如实现原子写）。不得用 mock 数据库冒充：数据库路径测试必须用真实 PostgreSQL（隔离库，迁移 V1..V72）。

## 四、R33-2 真实 PG + 回环替身 AC-7 全链路离线证据闭环演练

用真实 PostgreSQL（V1..V72，隔离库）和本地回环假 Deepcoin/准入替身，基于**既有正式执行/保护模块**（`real_execution.py`/`engine.py`/`protection.py` 等，不绕过业务逻辑、不直接写伪造成交/保护状态）跑通一条与 AC-7 清单同构的完整长仓链，并用 R33-1 导出器产出证据、再离线 `--verify` 通过：

1. 场景（可复用 `runtime/python/tests/test_protection_integration.py` 的真实 PG + fake 替身夹具/辅助，避免重复造轮子；如需新增 fixture 代码应放在测试内并清理干净）：
   - 真实 PG + fake Deepcoin 服务（仅 `127.0.0.1` 回环）+ FakeAdmissionServer；测试凭据仅仓库假值；真实开关只通过 monkeypatch/环境变量在测试内临时武装，测试后恢复，不修改默认配置。
   - 正常计划/真实执行路径产生入场订单并成交（至少一笔/部分成交均可，但最终入场基础数量确定）、同事务保护登记、保护执行器挂出 `STOP_LOSS`/`TAKE_PROFIT` 两腿并达到 `ATTACHED`、触发其中一腿（用替身控制 API 推进成交，而非直接改 DB 伪造）、另一腿撤销、触发腿成交入账、持仓归零、保护收敛 `CLOSED`、最后停用任务（不并平仓）并写 DISABLED 日志或提供快照 `disabledAt`；确保停用后无新订单/提交。
   - 记录/读取必要的 `venueBalanceBefore/After`（替身余额，用于快照外部事实）与 `positionQuantityBefore/After`、本地 `cashBefore`（来自真实执行路径前后 DB/替身事实；不是编造）；之后调用导出器生成 `ac7-evidence.json`（写到临时目录，测试结束清理，不把临时/真实数据提交仓库）。
   - 断言生成的 JSON 通过 `ac7_acceptance_check.py --verify` 全部 PASS（至少所有 `account/order/fill/protection/accounting/disableCheck` 检查无 FAIL；命令退出码 0），并断言导出的订单/成交/保护/账务字段与 DB 及替身事实一致；断言输出/日志/证据无任何密钥 sentinel/敏感字段。
   - 至少再补一个**故意制造 failure** 的真实 PG 场景或复用 R33-1 负向测试：例如停用后新提交/快照余额不一致/缺失保护导致 `--verify` 或导出器明确失败，证明不是“无论什么都通过”；不能只测正向。
2. **禁止**把该离线演练标为真实 AC-7 证据：导出的临时 JSON 不提交为 `ac7-evidence.json`（可提交脱敏测试日志/输出摘要到 `iterations/033/evidence/`，明确注明 `offline rehearsal/fake venue`），文档与报告必须写明真实 AC-7 仍 UNVERIFIED。
3. 该场景必须零外网：所有 HTTP 到 127.0.0.1 假服务/PG 容器，测试日志最后做外网主机扫描（至少覆盖 `api.deepcoin.com` 等外部主机/域名/URL，除明确测试替身/代码注释允许项外无外部连接记录）。若实际测试进程无法做连接采样，至少使用全量日志正则扫描 + 既有测试框架证明无外网，并在报告如实写明方法与覆盖范围。

## 五、R33-3 文档与干净树回归证据

1. 更新 `docs/superpowers/specs/2026-12-22-ac7-acceptance-checklist.md`（只追加/更新相关节，不改已有授权边界）：
   - §4.4 工具用法补充 `ac7_evidence_export.py` 的调用示例、快照 JSON 字段与含义、只读/离线/脱敏保证、失败判定、与 `--verify` 的串联；明确真实测试环境需由操作者提供外部事实快照（交易所余额/持仓前后等），脚本本身不联网；明确离线演练/导出器不能替代真实 AC-7。
   - 若新增/调整模板/字段口径与 `scripts/e2e/ac7_acceptance_evidence_sample.json` 不一致，说明原因并把示例保持为占位假数据；不要写入真实凭据/真实账户。
2. **清理与提交**：提交本轮源码/测试/文档（不包含 `iterations/033/` 报告/证据；源码提交路径限允许路径）；推送后核对 `git ls-remote origin refs/heads/features/261213-trend-smc-full-chain` 与本地送审提交一致。
3. **干净树回归（S_new 的独立干净 worktree；每份日志头含 HEAD/预期 S_new/工作树/运行前后 git status/完整命令/起止时间）**：
   - 新增脚本单测 + R33 相关测试；`runtime/python/tests` 全量单测与集成（沿用第 32 轮方式：真实 PG V1..V72；既有基线：单测 220 passed、集成 96 passed、全量 1498 passed/14 skipped；新增测试后如实记录新总数）；`scripts/e2e/ac7_acceptance_check.py --rehearsal` 与未配置 `--preflight --expect-armed disarmed`（预期退出码 1，确认不泄露值）。如 Java 未改，明确列为未重跑项并说明不适用；若改了 Java/迁移则补对应回归。
   - 所有原始完整日志存 `iterations/033/evidence/`（文件名、命令、总数/失败数/时间与报告一致；不能只存截断摘要）；最后做零外网主机/URL 扫描（除扫描自身文件外全部日志，日志内声明唯一例外）并检查无凭据/无真实连接痕迹。同一时刻只运行一个重型命令，Maven 堆上限沿用仓库配置。
4. **报告** `iterations/033/implementation-report.md`：顶部 `PIR-Iteration: 33`、状态（COMPLETED/PARTIAL/BLOCKED）、执行者 B、派工提示词路径与来源（用户 2026-12-23「明确推进AC-7」+ `iterations/032/review-report.md`）；Git 拉取前/后 SHA、源码/报告提交 SHA、远端引用核对、工作区剩余改动；开工/结束时间（带时区）与有效工作分钟、预估 vs 实际偏差；修改文件；R33-1/R33-2/R33-3 的 PASS/FAIL、命令、原始日志路径、快照字段/DB 表列映射与关键断言（含失败→通过或负向验证）；未运行项与原因；限制/未验证项（真实 Deepcoin Testnet/Demo、真实触发单/闭链、真实凭证/网络均未验证；AC-7 仍 UNVERIFIED，整体 6/7）；后台任务与子代理台账（交接时不得有运行中；`COMPLETED` 时 `PIR-Inflight: []`）；「是否触及真实凭据/交易所/其它外网」逐项如实。
   - **PIR-Checks** 逐条列 `R33-1`..`R33-3` 的 PASS/FAIL 及关键断言、实际命令；**PIR-Evidence** 逐项对应；不得用前轮结果充数。
5. **时间预估（A 基线）**：约 **70 分钟（45–120 分钟）** 有效工作。依据：导出器 DB 映射/CLI/脱敏+快照校验约 25–35；真实 PG 全链路闭环测试（复用既有夹具+新增场景）约 25–40；文档与干净树回归/证据/报告约 20–30。若开工复核需修正上界，写明依据；上界超过 A 上界 2 倍（240 分钟）先向用户说明并保存检查点。
6. **后台任务与子代理**：按 PIR 规则登记、对账、交接前全部回收或停止（会写文件的不得留运行中）；`COMPLETED` 送审前 `PIR-Inflight` 为空。等待评审/恢复时不得私自继续下一轮。

## 六、交接回复必须包含

拉取前/后 SHA、源码与报告提交 SHA、开工/结束时间与有效工作分钟；实际修改文件（按目录/文件列出）；每条 `R33-1..R33-3` 的 PASS/FAIL 与命令、原始日志路径、关键断言行/最坏值；导出器字段映射与脱敏/只读边界；R33-2 全链路演练事实与负向验证；新增与调整测试清单；所有未运行项与原因；已知限制、未验证项（真实 Testnet/Demo、真实凭据/网络、真实触发单、AC-7 仍 UNVERIFIED）；**是否触及真实凭据 / 真实交易所或测试网 / 其它外网三类分别如实回答**（含本轮零外网证据）；工作区剩余改动。只完成部分则 `PARTIAL`/`BLOCKED` 如实，不写 COMPLETED。
