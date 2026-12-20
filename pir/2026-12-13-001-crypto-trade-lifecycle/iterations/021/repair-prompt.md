# PIR 2026-12-13-001 第 21 轮修复提示词：封闭实盘并发、真实风控与成交恢复

Prompt status: READY
PIR-Task: 2026-12-13-001-crypto-trade-lifecycle
PIR-Iteration: 21
PIR-Required: ["R21-1", "R21-2"]
目标交接状态: `READY_FOR_IMPLEMENTATION / PLANNED`
acp_source: null

## 接手与范围

你是本轮的 B（修复实施者）。第 20 轮独立 A 评审结论为 `CHANGES_REQUESTED`：P0（AC-1 至 AC-4）保持 PASS，R20-1（AC-5）与 R20-2（AC-6）均 FAIL，AC-7 仍 `UNVERIFIED`，整体 4/7。先阅读 [第 20 轮评审报告](../020/review-report.md)、[A 独立验证摘要](../020/evidence/review-r20-java-focused.txt)、[当前状态](../../state.yaml)、[第 20 轮实施报告](../020/implementation-report.md)和 [计划](../../plan.md)，再开始定位。

- 仓库根为当前工作区 `.`，分支 `features/261213-trend-smc-full-chain`。送审源码基线为 `e150cba0d20c6d46a14cd9ae812ed52313d69750`（父 `30645da`）；A 的评审报告、状态和本提示词是送审源码之后的 PIR 文档提交。开工前先按 PIR 2.3.0 fetch，核对本地/远端/工作区；若远端有额外提交先辨明归属，不覆盖他人改动。
- **本轮只修复第 20 轮 R20-1、R20-2 的阻断发现以及同链路 F-27/F-28/O-1/O-2，不扩大产品范围。** AC-7 仍暂停：用户 2026-12-20 选择“暂不做真实下单”，不得为 AC-7 访问真实交易所、测试网或使用用户真实凭据、真实资金；不得把离线回执或本地协议测试写成真实成交，不得写 `APPROVED` 或“可上线”。真实执行部署级开关保持默认关闭。
- 授权路径：`apps/web/`、`tradepulse-bootstrap/`、`runtime/python/`、`scripts/e2e/`、`docs/superpowers/specs/`、`docs/superpowers/api/`，以及必要的新迁移（当前最新为 `V66`，新迁移从 `V67` 起；不改历史迁移）。不修改 `pir/` 的旧报告、旧提示词、旧证据或 `plan.md` 历史段；B 只维护本轮 `iterations/021/implementation-report.md`、`iterations/021/evidence/` 与 `state.yaml` 中 B 的字段。
- **不得把用户提供的 Deepcoin 凭据写入仓库、报告、证据、测试夹具或日志，也不得读取它来做真实验收。** 所有运行只使用测试凭据、加密替身、本地回环 HTTP 和隔离 PostgreSQL/测试数据库。凭据、Passphrase、签名原文、完整带签名请求头不落盘。
- **不回归既有边界。** 不降低第 20 轮已交付的真实授权/路由/默认关闭/影子隔离；不破坏 AC-1 至 AC-4 的 D3「仅本交易」、归属不明不猜、停用语义、账务与告警。不得以停用为由撤其他交易/来源不明订单，也不得为了并发正确性自动全平或重发未确认单。

## 第 20 轮独立评审的阻断证据（摘要）

全部问题均落在第 20 轮已经承诺的 R20-1/R20-2 内，不是新增验收范围：

1. **F-22（P1，AC-6 阻断，同时影响 AC-5）：** Java `TradeTaskService.disable`（`tradepulse-bootstrap/src/main/java/com/tradepulse/trade/service/TradeTaskService.java:670-805`）对 PENDING 无条件写 CANCELLED、对 OPEN/PARTIAL 无条件写 CANCEL_PENDING，只锁 `trade_task`；`OrderSubmitIntent` 无版本。Python `real_execution.py:374-441` 的所有 `update_submit_intent` 未传 expected_state，虽然 `db.py:1648-1691` 支持条件更新。Java 停用与 Python SENDING/POST/迟到回执可以互相覆盖，产生停用后真实新单、终态丢失或撤单遗漏。
2. **F-23（P1，AC-5 阻断）：** 真实准入 `RealExecutionAdmissionService.java:330-342` 把本地 `account`/`allocationId` 交给 `OrderRiskEvaluator`；`position/service/OrderRiskEvaluator.java:139-146` 取本地 `valuation.equityOf(account)` 或 `allocation.getAllocatedAmount()`。`AccountManagementService.java:156-157,210-217,483-533` 允许创建 LIVE 时手填现金以及 RESET 覆盖，故本地手工权益/静态分配额决定真实风险限额。
3. **F-24（P1，AC-6 阻断）：** `position/service/StrategyAllocationService.java:222-281` 的 `realizedFor` 只取 FILLED 订单，按订单 qty/price 与 feeRate 估算 P&L/费用，未读 `fills` 的成交量、成交均价和实际 `fee_total`，并跳过部分成交后撤销的订单。
4. **F-25（P1，AC-6 阻断）：** `deepcoin.py:657-699` 的 pending/fills/history 固定 `limit=100` 无分页；`real_execution.py:938-1030` 单页后由 raw_state=FILLED 或本地累计量直接置终态并停止；`_recover_unknown:868-921` 三个阶段各查一次后记 attempted，空页/数分钟后的真实成交永不恢复。多页/迟到成交会漏账或永久 UNKNOWN。
5. **F-26（P1，AC-5 阻断）：** Java HTTP 准入与 Python `real_execution.py:551-560` 的 CAS SENDING/POST 之间无一致性协议；`:193-280` 本地守卫未重验冻结、风控 kill/cooldown、最新风险限额、价格新鲜度、桶预算、交易所保证金/归属变化；`closed` 分支绕过 task enabled/archived。停用/冻结/风险变化可以在准入后被穿过。
6. **F-27（P2，协议防御）：** `_recover_from_fills:705-725` 直接用 `list_fills` 首行 `ordId` 绑定，不校验返回的合约/方向/开平/类型与 intent 一致。
7. **F-28（P2，读回/文档/界面）：** `ExchangeConnectionService.java:314-316` 的网络不可达 verify 传 `verified=false`，但 GET 的 `toResponse(connection)`（`:402-404`，调用点 `:119/:125/:133`）按 ACTIVE 重算 `verified=true`；内部准入文档 `:173` 把失败码写成 passed=true；Web 通过码中文映射缺失、确认按钮未在 loading/error/disallowed 禁用（后端仍再拒绝）。O-1：报告关于旧文档修改行数不实；O-2：未跟踪 `tradepulse-bootstrap/%SystemDrive%/` 不应提交。

## 本轮必达结果

### R21-1（AC-5）：真实风险只取可信交易所口径，且停用/失效能在发单前阻断

1. **修复 F-23，并保持真实准入仍覆盖原有全部矩阵。** REAL 模式的风险权益、可用保证金、暴露、保证金不足判断必须来自 Deepcoin 只读永续账户数据（并在使用前核对新鲜度/身份/场所/资产）及经验证的交易所规格；不得把本地手工 `cash`、`Account` 账面估值或静态 `allocation.allocatedAmount()` 当真实风险限额分母。全仓钱包余额也不能无条件视作本交易可动用全部金额，仍须结合本应用已验证的资金桶占用/保证金。若无法取得或核对交易所权益/规格，拒绝且零外部写，不能回退本地估算。给出风控口径公式与限制，并在隔离测试中证明：仅改 LIVE 手工 cash、执行 RESET、改静态分配额不会放宽或收紧 REAL 风控阈值；真实权益数据变化会改变限额；读取失败/过期时拒绝。
2. **修复 F-26 的准入/发单一致性。** 设计并实现可推翻/带版本的短期准入授权，或等价的跨 Java/Python 持久化协议，使 Java 准入后发生的停用、冻结、熔断/冷却、风控限额收紧、价格过期、连接失效、D3 冲突、桶预算或持仓归属变化能够阻止新的真实发送。Python 在不可逆 SENDING 前必须原子地复核仍具备发单资格；所有可能改变门禁的写入点都要使旧授权失效。明确区分“新开仓/加仓不得发送”和用户明确授权的合法减仓/停用并平仓路径，后者仍受 D3 归属和交易所安全语义约束，不能靠漏检 enabled/archived 放行。必须测试 HTTP 准入后各门禁在发单前变化时交易所收不到新单；请求已进入 SENDING/POST 时由版本/状态协议决定可核对结果，不得重复提交。
3. **修复 F-28。** GET 读回必须与最近一次真实校验一致：若网络/凭据失败未能证明授权，不得仅凭状态 ACTIVE 显示 `verified=true`；成功刷新 ACTIVE 后读回应为 true。修正内部准入文档的通过码示例，更新前端通过/失败码映射，确认按钮在 loading、错误、`allowed=false` 时不可用，并验证当前页面与重读接口一致。不得把未验证说成失败永久，或把重试成功说成未经校验的成功。
4. 保持影子默认、真实环境开关关闭、无真实凭据参与测试、旧任务升级后保持影子；复跑 R20-1 原有矩阵，防止修复只覆盖新发现。

### R21-2（AC-6）：成交级账务、停用/回执并发与完整分页恢复闭环

1. **修复 F-22，并覆盖所有写 intent 的路径。** Java 停用与 Python 发单/回执/恢复必须串行化（行锁、版本列、带 `WHERE state IN (...)` 的 CAS 等均可），所有状态变化都验证当前状态；终态 FILLED/CANCELLED/REJECTED 不可被迟到 Accepted/Rejected/Unknown 降级或覆盖；CANCEL_PENDING 不被未确认受理覆盖；晚到信息进入可核对异常/查单，不重发。需确保取消不是只写本地：若交易所仍有挂单，按既有 D3 明确归属安全撤单，不能撤其他任务/不明订单。用真实数据库或确定性交错测试覆盖：Java 读 PENDING 同时 Python CAS SENDING 后 POST；CANCEL_PENDING 后到 Accepted/Rejected/Unknown/PARTIAL；FILLED 后到迟到回执；部分成交停用/撤单；重启恢复；撤销请求重试不重复撤单。
2. **修复 F-24。** REAL 资金桶 P&L、手续费、保证金占用/释放、可用额度与交易归因以实际成交/账本（多笔成交、实际均价、实际费用币种/金额、部分成交后撤单）为准，经幂等键去重；不得按计划订单 qty/price/feeRate 估算，也不得跳过未全部成交的订单。须有独立数值例子并与成交账本/交易所（或测试替身）的实际回执逐项核对；多成交/补推/重启不重复计 P&L 或费用；如果费用币种/永续保证金规则超出支持范围，明确拒绝并保留回执/异常，不能静默近似。
3. **修复 F-25。** 对照官方当前接口契约，为 pending、成交、历史订单等所有影响完整性的列表实现完整分页/游标；不得凭单页空结果或订单 raw FILLED 推导全量。终态只在本订单全部成交已被完整获取并核对后设定；已终态后迟到/补推成交仍要补账、不重复入账、不重发。UNKNOWN 恢复需要按退避/条件可重试，直到确认无单、全部终态或明确待核对；不能第一次空页即永久停止。若“查无此单”可能只是交易所传播延迟，应在保留 UNKNOWN 的同时继续有界退避，且始终阻止同意图重发。
4. **修复 F-27。** 绑定 ordId/恢复成交前，校验返回的账户/场所/合约/方向/开平/订单类型等身份与 intent 一致；不一致不得绑定/记账/转终态，保留可核对异常。
5. 复跑 R20-2 原有协议与账务测试，覆盖正常、拒绝、超时/断连、部分成交、撤单、重复回执、重启恢复、D3 冲突零写、停用不新发、旧影子不回归。

## 必测覆盖、回归与证据

- **并发与持久化：** 使用真实隔离 PostgreSQL 或可证明等价的并发事务测试，至少覆盖 F-22 的交错和 F-25 的跨页/迟到回填；无数据库时不能只用 Mockito/Stub 宣称并发安全。新增测试需失败于旧实现、通过于新实现，并在报告说明如何证明。
- **R21-1 矩阵：** 真实权益 vs 本地手工现金/静态额度、交易所权益下降、无有效快照、价格过期、账户冻结、连接失效、kill/cooldown、D3 冲突、风险限额/资金桶、停用/归档/显式平仓。每个组合记录是否发生 HTTP 外部写，必须为 0 或仅发生授权允许的减仓/撤单。所有请求必须到本地替身，禁止 `api.deepcoin.com`。
- **R21-2 数值：** 开多/平多/开空/平空、张数×ctVal、实际成交均价、部分成交后撤销、多成交、实际手续费和 P&L、保证金占用/释放、资金桶归因。使用独立数值算例，不只是断言状态字段。
- **分页与恢复：** >100 条成交且目标在第 101 条以后、pending >100、首页暂空后下一轮出现、FILLED 后迟到回填、重启不重发/不双计；明确测试交易所分页参数的真实语义，无法确认时 fail-closed。
- **回归：** 受影响范围 Java/Python/Web 全量及 D3、影子、P0 相邻用例；记录实际命令、总数、通过/失败/跳过。本机若无 Docker/PostgreSQL，按事实写未运行及影响，并提交可在有环境处复跑的证据；不得把环境 errors 写成通过。
- **证据目录：** 本轮日志放 `iterations/021/evidence/`，使用假凭据/回环，脱敏 Key/Secret/Passphrase/签名原文。不要提交 `target/`、临时数据库、`.env`、构建产物、`runtime/python/uv.lock`、浏览器截图缓存或 `tradepulse-bootstrap/%SystemDrive%/` 等未跟踪产物；先 `git status` 核对提交清单。

## 交付、提交与报告

1. 开工先按 PIR 2.3.0 拉取、记录并核对基线，更新 `state.yaml` 的 B 字段并在必要时清理未跟踪临时产物；不覆盖 A 的历史/结论。
2. 先形成源码、测试、迁移（如需要）和契约文档提交；把实施报告与真实证据放 `iterations/021/`。通过后更新 `state.yaml`：`phase: READY_FOR_REVIEW`、`status: IMPLEMENTING`、`iteration: 21`、`workspace.current_revision` 为通过测试的新源码 SHA、`artifacts.implementation_report: iterations/021/implementation-report.md`、`next_action` 指向独立 A 第 21 轮评审。不要写 A 的 `review_report` 或结论，不写 `APPROVED`。未达成如实使用 `PARTIAL`/`BLOCKED` 及解除条件。
3. 推送源码与 PIR 文档到 `origin/features/261213-trend-smc-full-chain`，核对远端；不强制推送，不覆盖他人提交。提交/推送后工作区只应剩明确说明的非本任务文件。
4. `iterations/021/implementation-report.md` 至少包含：`# 实施报告`、`## 状态`（真实终态 + `PIR-Checks: {"R21-1":"PASS","R21-2":"PASS"}`，未达成逐项标 FAIL/BLOCKED）、摘要、开工前拉取/远端核验、授权与排除范围（AC-7 未验证、真实开关关闭、无保护单/无真实成交）、关键决策/设计公式、修改文件完整清单、R21-1/R21-2 每条验收映射（代码位置 + 测试/证据 + 结果）、F-22 至 F-28 与 O-1/O-2 逐项关闭证据、实际命令与通过/失败/跳过数、隔离并发/分页/故障注入结果、独立数值账务例子、迁移/回滚（如需）、未运行/限制/偏离、提交与推送 SHA。明确区分 B 自验、独立可复跑证据与未运行；不得把旧轮 evidence 或本轮文档自身当成新代码通过证明。
5. `state.yaml` 中 `artifacts.repair_prompt` 指向 `iterations/021/repair-prompt.md`；A 的历史 `review_report` 保持 `iterations/020/review-report.md`，B 不修改 A 的 history 条目。

**完成标准（B 自检）：** R21-1 与 R21-2 的所有阻断发现（F-23、F-26、F-22、F-24、F-25）及建议项 F-27/F-28 都有代码、确定性测试和可核对证据；真实风控只使用可信交易所口径；停用/回执/恢复在并发、多页、部分成交和迟到数据下不产生未授权新单、丢单、重复账务或永久失联；P0 不回归；报告、证据和状态已提交推送。尚未满足时如实交 `PARTIAL`/`BLOCKED`，并明确未解除的阻塞与复验条件。
