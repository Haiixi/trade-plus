# PIR 2026-12-13-001 第 22 轮修复提示词：封闭许可评估/签发原子性、完整风险快照与超时状态分叉

Prompt status: READY
PIR-Task: 2026-12-13-001-crypto-trade-lifecycle
PIR-Iteration: 22
PIR-Required: ["R22-1", "R22-2"]
目标交接状态: `READY_FOR_IMPLEMENTATION / PLANNED`
acp_source: null

## 接手与范围

你是本轮的 B（修复实施者）。第 21 轮独立 A 评审结论为 `CHANGES_REQUESTED`：P0（AC-1 至 AC-4）保持 PASS，R21-1（AC-5）和 R21-2（AC-6）均 FAIL，AC-7 仍 `UNVERIFIED`，整体 4/7（P1 0/3）。先阅读 [第 21 轮评审报告](../021/review-report.md)、[A 独立验证摘要](../021/evidence/review-r21-verification.txt)、[当前状态](../../state.yaml)、[第 21 轮实施报告](../021/implementation-report.md)和[计划](../../plan.md)，再开始定位。

- 仓库根为当前工作区 `.`，分支 `features/261213-trend-smc-full-chain`。送审源码基线 `318c2abc8d92c2ea95e438e1770018e7c8aecc1e`（父 `9a5cd55538ea7e65acbc7a21594ba06730756185`）；A 文档起点/评审时远端 HEAD `8ea987020633b2441a2096600f2a31997efd9e21`。开工先按 PIR 2.3.0 fetch，核对本地/远端/工作区；不覆盖他人改动，不覆盖 A 的 history。
- **本轮只修复第 21 轮阻断项 F-29、F-30、F-31、F-32，以及同链路 F-33 和非阻断 O-3/O-4/O-5/O-6；不扩大产品范围。** 用户 2026-12-20 选择“暂不做真实下单”，AC-7 保持 UNVERIFIED；不访问真实交易所/测试网，不使用、回显或读取用户真实凭据、真实资金，不开启真实执行部署开关。所有运行只用测试凭据、加密替身、本地回环 HTTP、隔离 PostgreSQL。
- 授权路径仍为 `apps/web/`、`tradepulse-bootstrap/`、`runtime/python/`、`scripts/e2e/`、`docs/superpowers/specs/`、`docs/superpowers/api/`，以及必要的新迁移（当前最高为 `V69`，如需迁移从 `V70` 起，不改历史迁移）。B 只维护 `iterations/022/implementation-report.md`、`iterations/022/evidence/` 和状态中 B 的字段；不改旧报告/提示词/证据、`plan.md` 历史段。
- 保留 P0 的 D3「仅本交易」、归属不明不猜、停用语义、账务/告警以及 AC-5/AC-6 已关闭能力：真实风控取交易所权益（F-23）、实际成交归因（F-24）、真实执行分页/迟到成交/身份核验（F-25/F-27）、停用/回执并发协议（F-22）、verified 读回（F-28）均不得回退。
- **不得以“全量单测通过”代替本轮缺失的交错测试。** F-29 至 F-32 都是事务边界/状态顺序缺陷；必须用确定性交错或真实隔离 PostgreSQL 测试证明修复，测试需在旧实现上失败、新实现上通过。不含真实数据库的证据只能证明纯函数/协议分支，不能冒充并发安全。

## 第 21 轮评审仍开放的证据

全部落在 R21-1/R21-2 已经承诺的范围内，不是新增产品范围：

1. **F-29（P1，AC-5，F-26 残余）：evaluate 与 issue 分属两次独立决策，issue 把未经评估的新门禁写进快照并放行。**
   `InternalExecutionAdmissionController.java:85-91` 先 `evaluate` 再 `permitService.issue`；`RealExecutionAdmissionService` 无事务，`RealExecutionPermitService` 类 `@Transactional(:68-69)`。`issue(:141-219)` 在新事务中重新读取账户/连接/风险状态/限额/分仓/价格等并直接保存为新 gate；`consume(:396-410)` 只比较实时值与这份新 gate。T0 允许→T1 冻结/kill/限额/连接/价格变化→T2 issue 读到新值并签发→T3 consume 自洽通过。
2. **F-30（P1，AC-5，F-26 残余）：`position_allocations` 变化不进入许可，也不使旧 token 失效。**
   `OrderRiskEvaluator.java:186-195,225-229` 仍用 `allocationService.configFor(account)` 的 core/satellite/reserve、leverage、riskTier；`PositionAllocationService.java:57-78` 可更新，`PositionAllocationController.java:65-71` 暴露 PUT。`RealExecutionPermitService` 的 gate(:756-782)只含 strategy allocation，无 position allocation；更新不撤销 token。
3. **F-31（P1，AC-5）：30 秒 token 可跨过行情新鲜期。**
   `RealExecutionAdmissionService.java:971-994` 新鲜上限 `max(3×barInterval, 5min)`、`:499-512` 只在 evaluate 当下判 stale；permit TTL 固定 30 秒（`RealExecutionPermitService.java:211-212`），gate `:803-810` 只存价格字段；consume `:455-459` 只判 token 到期，`:365-370,:408-410` 只比较价格相等，未按 K 线 `openTime+allowedAge` 重验；Python 本地/交易所快照也不读行情。准入时接近截止的 K 线在 30 秒后可跨过新鲜期仍被发送。
4. **F-32（P1，AC-6）：consume 超时/丢响应与 Java 晚提交竞争，导致订单 REJECTED 而意图 SENDING/UNKNOWN 永久分叉。**
   `admission_api.py:35,207-234` 超时下限 5 秒，异常统一返回 `CONSUME_UNAVAILABLE`；`real_execution.py:967-987` 读一次库，若未见已消费 SENDING 就调用 `_reject_real_intent`。该函数 `:176-195` 先 `db.reject_order` 写订单 REJECTED，再以 `expected_state="PENDING"` 更新 intent，最后 commit；订单更新与 intent 条件更新不原子，intent CAS 0 行也不报错回滚。Java 若在客户端超时后稍晚提交 `consume`，就会把该 PENDING intent 置 SENDING，而订单已是 REJECTED，且交易所零请求。恢复只会到 UNKNOWN，不会自动收敛为一致状态。
5. **F-33（P2，AC-6 恢复效率）：** `real_execution.py:1532-1548` 的 `_recover_unknown` 每轮按 created_at 拉目标合约全部 fills，不按 ordId/clOrdId 精确查询；每页 100/约 1.1s，100k 上限、同毫秒满页会 `PAGINATION_INCOMPLETE`；`ReadFailed` 无退避。`main.py:169-179` 的 reconcile 与领单/强平同一个 worker 串行，可能长期占用/延迟。
6. **非阻断但需处理：** O-3 实施报告称 `tradepulse-bootstrap/%SystemDrive%/` 不存在，实际有 4 个未跟踪 `.db`（不可提交，清理/忽略并更正报告）；O-4 Web `enumLabels.ts` 缺 8 个新许可码映射（`INTENT_MISSING`、`INTENT_NOT_PENDING`、`ADMISSION_CONTEXT_MISSING`、`ADMISSION_PERMIT_INVALID`、`REVOKED`、`CONSUMED`、`EXPIRED`、`ADMISSION_CONSUME_BUSY`，映射方式按可见性决定并说明）；O-5 `state.yaml:298` Web 摘要漏写 1 skipped（实际 464 tests/463 pass/1 skip，报告正文已正确）；O-6 三条 Playwright 用例首次 setup 前缺 `assertPageLoaded`，若不用它作本轮主证则可在报告说明并修断言/重跑，不得继续用可能缓存旧页的假阳性证明交互。

## 本轮必达结果

### R22-1（AC-5）：许可从一次受保护的准入决定产生，覆盖全部门禁且不超过行情新鲜期

1. **修复 F-29。** 评估与签发必须基于同一个受保护的准入决定：可在同一事务/同一锁序中完成全部门禁读取、校验与 token/gate 落库；或由 `issue` 在锁住必要条件后重新执行完整评估，只对**重新校验后的真实结果**签发。不得在 evaluate 已返回的旧 `result` 上附着一份新读到的未校验 gate。若 `issue` 复用 `evaluate` 的纯读函数，必须保证其锁和隔离足以防止评估/签发之间的变化；若使用版本/CAS，必须让任一相关写入使旧评估/旧 token 失效。**特别注意：** `TradeTask`/账户等对象必须在同一事务内以受保护方式读取，不能把控制器预加载的旧对象字段与 issue 新读字段混成一份“自洽”快照。
2. **修复 F-30。** 将影响真实风险的所有分仓配置（至少 core/satellite/reserve 比例、leverage、riskTier 及默认配置值/生效版本）纳入 gate；在 consume 重新读取并比较，或通过同一账户/配置锁/版本使更新原子失效所有待消费许可。仅对 OPEN/加仓风险门禁生效时，CLOSE 合法减仓不得被新配置误杀。分仓 PUT 入口须走同一协议。更新 API/设计文档说明。
3. **修复 F-31。** gate 保存该行情可用的明确截止时刻（如 openTimeMicros + allowedAgeMillis）或等价约束；consume 重新检查真实时间不超过截止。token 的 `expiresAt` 不得晚于价格新鲜截止（或 consume 同时校验证书/新鲜期）。过期应返回稳定错误码并零外部写。明确 CLOSE 行情新鲜度策略并测试，不能以“30 秒还没过”代替新鲜期。
4. **补足 F-26 的原有矩阵。** 评估/签发之间或签发/消费之前发生停用、冻结、熔断/冷却、限额收紧、连接失效、执行模式变更、D3 占用、桶预算、持仓归属、价格/K 线变化时，零新开仓发送；合法 CLOSE/停用并平仓路径仍只能作用于本交易归属资产，不能靠漏检。
5. **修 O-4 / O-3，并交付可复跑证据。** Web 许可相关错误码有中文/界面处理或明确仅内部；不得提交 `%SystemDrive%` 缓存，删除/忽略并更正报告。

### R22-2（AC-6）：consume 不确定结果可恢复，订单与意图不能永久分叉

1. **修复 F-32。** 消除“客户端超时/丢响应 → Python 先写 orders REJECTED → Java 稍后提交 SENDING”的窗口。至少做到：UNAVAILABLE 不得先改 orders 为 REJECTED；应在可重试或原子协议下确认 permit 未被消费且 intent 仍 PENDING，才能把 order 和 intent **一起**置为拒绝终态；若 permit 已被消费/已进入 SENDING，不得再写拒绝或再次发送，应按既存 permit 的单一后续路径核对/发送/撤单，并保证至多一次外部提交。可回滚认领保留 PENDING 重试，或新增幂等的取消/查询准备协议；选择须在设计/报告中解释状态机、提交顺序与失败恢复。**禁止**用更长的 HTTP 超时掩盖竞态，也不能把 `REJECTED` 订单留成 `SENDING/UNKNOWN` intent。
2. **交错与故障注入：** 真实数据库（隔离 PostgreSQL/Testcontainers）或可证明等价的事务测试，至少覆盖：consume HTTP 超时但 Java 随后提交；响应丢失但已提交；超时且 Java 未执行/未提交；超时后重试同一 token/重新走准入；迟到 Java 请求在 Python 重试或拒绝后到达；极限并发。断言每个交错最终 `(orders.status,intent.state)` 一致、无重复外部下单、无永久 UNKNOWN。测试须对旧实现可失败。
3. **修 F-33。** 为 UNKNOWN 成交恢复使用 ordId/clOrdId 精确查询或持久游标，不能每轮全量重扫；对可重试 ReadFailed 加有界退避/单轮预算；reconcile 不应无限饿死领单/平仓。保留 F-25 的分页完整性、已终态迟到成交吸收与无重发，不能为性能牺牲正确性。给出大历史/持续 ReadFailed 的时间或查询次数证据。
4. **修 O-5 / O-6 的测试/报告记录。** Web 摘要如实写 464 tests/463 pass/1 skip；Playwright 若要作为证据先补加载断言并重跑，否则在报告明确非本轮主证及其边界。
5. **回归：** 复跑 R21-2 原有正常受理、部分成交、撤单、重复回执、超时、恢复、身份核验、实际成交归因，以及 R21-1 的准入矩阵；P0 的 D3/影子/停用/账务不得回归。

## 必测覆盖、回归与证据

- **R22-1 交错：** 用事务/锁屏障在 evaluate 后、issue 前改变账户冻结、kill/cooldown、风控限额、连接、执行模式、D3 占用、桶预算、策略/订阅、分仓配置、行情；覆盖 issue 后 consume 前变化；每个场景记录外部 HTTP 写次数必须 0（合法减仓除外），并保留原有合法允许场景的通过证据。
- **F-30 数值：** 签发后分别改 core/satellite/reserve、leverage、riskTier；旧 token 必须拒绝，重新准入按新配置计算；CLOSE 路径不被错误拒绝。
- **F-31 时钟：** 冻结时钟覆盖准入时剩余新鲜期 >/<30 秒、consume 恰在新鲜截止前/后、无新 K 线/新 K 线到达；期望按合同精确判定且零外部写。
- **F-32 故障注入：** HTTP server/代理层延迟提交超过客户端超时、连接中断但后端提交、后端未执行、重试同 token；用隔离数据库断言订单/意图最终状态、外部请求数、是否可收敛。不得只断言内存 mock。
- **F-33 规模：** 大历史+目标订单、持续 ReadFailed、同毫秒满页；功能 F-25 原用例仍全部通过。
- **回归与计数：** Java/Python/Web/离线全链按事实记录命令、总数、通过/失败/跳过。A 本轮只独立跑了 Python focused 184 pass；本机 Docker 不可用，不能把 B 的 Java 1443 自验改写成 A 实跑。B 需提交可在有环境处复跑的证据，并明确哪些是纯测试/隔离 DB/未运行。
- **证据目录：** `iterations/022/evidence/`；仅假凭据/本地回环；脱敏 Key/Secret/Passphrase/签名原文；不提交 `target/`、临时数据库、`.env`、构建产物、`runtime/python/uv.lock`、浏览器缓存或 `%SystemDrive%` 残留。提交前 `git status --short --untracked-files=all` 核对。

## 交付、提交与报告

1. 开工按 PIR 2.3.0 拉取并记录基线，更新 `state.yaml` 的 B 字段，核对并清理未跟踪缓存；不覆盖 A 的评审/history。
2. 先形成源码、测试、迁移（如需要）与契约文档提交；实施报告/证据放 `iterations/022/`。通过后更新 B 字段：`phase: READY_FOR_REVIEW`、`status: IMPLEMENTING`（按本项目 state 词表，不写 A 的结论）、`iteration: 22`、`workspace.current_revision` 为通过测试的源码 SHA、`artifacts.implementation_report: iterations/022/implementation-report.md`、`next_action` 指向独立 A 第 22 轮评审。不得写 `APPROVED`；未达应用 `PARTIAL`/`BLOCKED` 及解除条件。
3. 提交并推送源码、PIR 文档到 `origin/features/261213-trend-smc-full-chain`，核对远端；不强制推送，不改历史提交。
4. `iterations/022/implementation-report.md` 至少含：`# 实施报告`、`## 状态`（真实终态 + `PIR-Checks: {"R22-1":"PASS","R22-2":"PASS"}`，未达成逐项 FAIL/BLOCKED）、开工/远端核对、授权与排除范围（AC-7 UNVERIFIED、真实开关关闭、无真实凭据/真实下单）、设计决策与事务/锁序、关键修改完整清单、R22-1/R22-2 逐项映射（代码位置+测试/证据+结果）、F-26/F-29/F-30/F-31/F-32 及 F-33/O-3/O-4/O-5/O-6 逐项证据、实际命令/总数/通过失败跳过、隔离并发/故障注入证据、限制与提交推送 SHA。不得把 B 自验写成 A 实跑，不得把离线协议说成真实成交。
5. `state.yaml` 中 `artifacts.repair_prompt` 由 A 更新为 `iterations/022/repair-prompt.md`；B 不修改 A 已写字段与旧轮结论，只按 PIR 状态规范更新本轮的实现/交接字段。

**完成标准（B 自检）：** F-29 至 F-32 全部有代码、确定性交错/隔离 DB 测试和可复跑证据；许可基于同一受保护准入决定，真实风险/行情/分仓等全部有效约束在消费前仍成立；consume 不确定结果为可恢复且不使订单/意图永久分叉；F-33 及 O-3 至 O-6 有处理或明确非阻断说明；P0 和已关闭能力不回归；报告、证据、状态已提交推送。任一项未满足即如实 `PARTIAL`/`BLOCKED`，不得降级 A 的阻断项或宣布可上线。
