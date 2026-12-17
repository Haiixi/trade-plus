# 第 1 轮独立评审 · 数字货币模拟交易

## 结论

**CHANGES_REQUESTED**。隔离库实测，交易开启前已经收盘的行情在开启后触发了两笔模拟成交。策略的行情窗口修复有效，但乱序补发仍可用到未来的策略状态。

- **整体批次进度 14.3%（1/7）**。AC-1 通过。AC-2、AC-3 需修复，AC-4 的运行控制与 AC-5 至 AC-7 的实盘交付待实施。
- **第 1 轮进度 33.3%（1/3）**。本轮新增独立通过的整项为账户、指标、策略和交易的业务关联。已实测正确的均线值及三笔账务作为局部证据保留。
- **本轮执行者评分 60/100**。开启前收盘的行情触发自动交易扣 20 分，有状态策略乱序产生错误信号扣 12 分，单笔与幂等验收的结论超出实际证据扣 8 分。后续计划项不扣分。

## 必须修复的问题

### 1. P0 · 首次开启后，补算历史行情触发了真实的模拟成交（AC-3）

专用数据库 `tradepulse_e2e` 中，任务 1 的 CREATED、ENABLED 事件分别在北京时间 2026-12-13 23:03:48、23:03:55。查询订单关联的信号，以 5m 周期从开盘时间推得收盘时间。三张单的信号均在 23:17:56 补写，订单均在 23:17:58 创建并成交。

| 订单 | K 线收盘（北京时间） | 和开启时间的关系 | 收盘到建单 |
|---|---|---|---|
| 7 | 22:55 | 开启前已收盘 | 1,378 秒 |
| 8 | 23:00 | 开启前已收盘 | 1,078 秒 |
| 9 | 23:05 | 开启后收盘 | 778 秒 |

runner 首次补扫可从最早的 bar 开始。计划轮询器校验信号的写库时间，任务守卫校验当前开关。刚补写的信号可以同时通过两处检查。修复应保留历史行情用于指标预热，按任务生效时间与事件收盘时间约束所有自动交易副作用。正常开启后新鲜信号应仍可成交。派工须同时复核已有 300 秒信号新鲜度配置在延迟补写时的语义。[补扫](../../runtime/python/tradepulse_runtime/strategy_runner/app.py#L184) · [取历史时间](../../runtime/python/tradepulse_runtime/strategy_runner/db.py#L266) · [信号年龄检查](../../tradepulse-bootstrap/src/main/java/com/tradepulse/position/service/SignalPlanPoller.java#L237) · [任务守卫](../../tradepulse-bootstrap/src/main/java/com/tradepulse/position/service/SignalPlanPoller.java#L949)

### 2. P1 · 迟到的 K 线读取了未来事件留下的策略状态（AC-2）

收盘价 10 至 14，策略保存上次三期均线。顺序处理第 1、2、3、4、5 根时没有 SELL。改按 1、2、4、5、3 处理，第 3 根得到正确的当前均线 11，却把第 5 根留下的 13 当作上期值，错误发出 SELL。两次均无策略执行异常。复现替换了数据库读写，实际运行指标计算与策略执行器。

策略模块按策略和源码摘要缓存，通知入口直接处理迟到事件，游标可回退。已有回归用无状态策略比较同一时点的 SMA，未覆盖策略内部状态。修复应保证有状态策略按事件时序求值，保留合法跨 bar 状态，兼顾迟到时应该发出信号的正例以及重复通知。[缓存](../../runtime/python/tradepulse_runtime/strategy_runner/executor.py#L81) · [游标](../../runtime/python/tradepulse_runtime/strategy_runner/app.py#L96) · [复现脚本](evidence/review-r1-ordering.py)

### 3. P1 · 验收未演示一次跨阈值只产生一单，复投持仓证据缺值（AC-3）

测试策略最终版本 v5 对每根 `close > sma` 的 bar 返回 BUY。任务 1 实际有 7、8、9 三张不同订单，分别来自三根行情。三单本身不说明同一根被重复撮合。复投前后的订单数、成交数和现金相同，但两行 `pos_qty` 均为空。批次内缺少可从新任务复跑的端到端命令及任务详情 API 的逐项断言。需使用先不触发、只跨越一次的输入或策略，在新任务上核对零单、一单、复投后一单，以及非空持仓、保证金、费用和现金。[首轮要求](implementation-prompt.md) · [三张订单](evidence/ac3-final-chain.txt) · [复投记录](evidence/ac3-idempotency-before.txt)

## 核验记录

评审日期为 2026-12-14。PIR 自行规划，第 1 轮，批次 `pir/2026-12-13-001-crypto-trade-lifecycle/`。已核对 [计划](plan.md)、[活动派工](implementation-prompt.md)、[实施报告](implementation-report.md) 和六份实施附件。基线和当前 HEAD 均为 `be198625602b82572dfd27949afd4f08a233f338`。基线至 HEAD 无改动，暂存区为空，未暂存变更为 runner 查询、事件入口、指标测试和角色 SQL 四个文件，另有未跟踪的角色测试。五份 SHA-256 均与 B 的报告一致。三处原有未跟踪截图目录已按基线排除。评审产物单列，本轮 A 未编辑业务代码。

| 验收项 | 结果 | 独立核验及剩余条件 |
|---|---|---|
| AC-1 业务对象和开启配置 | PASS | 在专用 PG 按任务 public ID 联查，账户 CRYPTO/PAPER，账户、策略、指标同属任务用户。指标 ACTIVE，策略 v1–v5 均引用该指标，最终样例 v5 使用 n=3。创建后有单独 ENABLED 日志，开启前建单数为 0，开启后为 AUTO、ACTIVE 订阅与资金桶 1（额度 1000）。B 报告记录正式 HTTP 创建及 OFF 回应，已有 MockMvc 用例覆盖默认关闭。开启后回放的副作用计入 AC-3。 |
| AC-2 时点、信号和角色 | FAIL | 第 3 根 SMA=11、第 5 根=13，库中回放记录与单测一致。源代码使指标、HTF 与区域计算共用截至该时点的窗口。角色 SQL 覆盖当前 runner 对指标和区域的读写，隔离库已有该角色写入信号的证据。有状态乱序决策复现失败。 |
| AC-3 唯一可归因成交 | FAIL | 隔离库实际有完整订单与资金桶持仓。三笔数量合计 2.12167538，加权均价 201.9966996412，费用为 0，现金 9785.714287765 加占用 214.285712235 等于初始 10000。证据支持三笔的账务正确；仍缺任务启用边界、单次触发与完整的复投断言。 |
| AC-4 停用、恢复、诊断与隔离 | UNVERIFIED | 后续 P0。仅与首次成交直接相关的陈旧行情开单边界提前修复，完整生命周期待原计划派工。 |
| AC-5 实盘准入 | UNVERIFIED | 后续 P1。需确认场所及产品后验证准入和路由。 |
| AC-6 实盘回报和账务 | UNVERIFIED | 后续 P1。需验证回报、重试及对账。 |
| AC-7 测试网成交 | UNVERIFIED | 后续 P1。需测试环境真实成交与外部对账。 |

独立复跑了 B 报告的 Python 定向套件（132 项通过）、Web 定向用例（Node 22 同进程测试运行器，33 项通过）。以下命令在本次送审版本退出 1，结果为 `ordered [] delayed [(3, 'SELL', 13.0, 11.0)]`。

```bash
runtime/python/.venv/bin/python -B pir/2026-12-13-001-crypto-trade-lifecycle/evidence/review-r1-ordering.py
```

本次直接只读核对 B 留存的隔离库，未重新创建账户或投递行情。Java 沿用现有 Surefire 的 4 项通过记录，未重新运行。测试库读的是当时任务的持久化结果，无法从最终持仓反推复投前空字段的值。下列只读查询可复查订单时点（数据库输出为 UTC，报告表内已换算北京时间）。

```sql
SELECT o.id, s.bar_time + interval '5 minutes' AS bar_closed,
       l.created_at AS task_enabled, s.created_at AS signal_written,
       o.created_at AS order_created, f.quantity, f.price, f.fee
FROM orders o JOIN fills f ON f.order_id = o.id
JOIN position_plans p ON p.order_public_id = o.public_id
JOIN signals s ON s.id = p.signal_id
JOIN trade_task_logs l ON l.trade_task_id = o.trade_task_id AND l.event = 'ENABLED'
WHERE o.trade_task_id = 1 ORDER BY o.id;
```

## 交接

步骤 1 新增独立通过 1 项，步骤 2、3 各有局部改进，整项增量均为 0。本轮计划内交付 1 轮，已执行的缺陷修复轮为 0。首条符合验收条件的模拟成交尚待复验。首轮同轮修复耗时未记录。第 2 轮派工为缺陷修复，要求修复以上三项并回归 AC-1。后续 AC-4 的完整验收仍在同级计划内。[第 2 轮派工](iterations/002/repair-prompt.md)

## 2026-12-14 补充重审 · 整体需求与已交付代码

**CHANGES_REQUESTED**。按 PIR 3.0.0 的影响复审方法，核对了七项原始验收标准、五份已交付文件和当前第 2 轮派工。补充确认一项首轮漏检的权限问题 F-04。实测代码仍是第 1 轮送审版本。

- **整体批次进度 14.3%（1/7）**。只有 AC-1 已通过，AC-2、AC-3 有实测失败，AC-4 至 AC-7 待整项验收。
- **被重审的第 1 轮进度 33.3%（1/3）**，本次新增通过 0 项。活动第 2 轮三项修复尚无实施报告或新增源码差异，已关闭 0/3，暂不评分。
- **第 1 轮复审评分 55/100**。开启前行情触单扣 20 分，未来状态产生错误信号扣 12 分，单笔与复投验收证据不全扣 8 分，本次查实的超范围信号读取权限扣 5 分。此前 60 分是第一次评审的记录。

### 关键发现和关闭条件

| 编号与严重性 | 本次核验 | 关闭条件 |
|---|---|---|
| F-01 · P0，原问题 1，AC-3 | 对原隔离库任务 1 重新执行上文只读查询。启用时间为 23:03:55，订单 7、8 对应 22:55、23:00 已收盘的行情，均为 FILLED。这是启用后补算历史行情产生的下单副作用。 | 用开启前、开启后新鲜、开启后陈旧三组收盘事件，证明预热不触发自动开仓或平仓，新鲜合法信号仍能成交。对应 R2-1。 |
| F-02 · P1，原问题 2，AC-2 | 重跑前述乱序脚本。顺序输入无信号，迟到输入在第 3 根错误发出 SELL，上一期值为未来第 5 根的 13，当前为 11。SQL 截止能修正 SMA，模块状态仍跨事件。 | 顺序、迟到、重复三组逐时点决策一致。用迟到 bar 应发信号的正例检查修复，保留正常有状态策略语义。对应 R2-2。 |
| F-03 · P1，原问题 3，AC-3 | 隔离库同一任务仍为 3 个不同 bar、3 张成交订单，原复投前后两行均缺持仓数量。三单账务可复核，缺“零单→一单→复投仍一单”的同任务证据。 | 用一个新任务只跨阈值一次，保存唯一单号、成交总量、非空持仓和资金前后值。对应 R2-3。 |
| **F-04 · P1，首轮漏检，AC-2 的最小权限约束** | 变更将 `runtime_sandbox` 对 `signals` 的授权扩大到整表 SELECT。隔离库确认表级 SELECT 和对 `payload` 的读取权限均为真。PG 16.16 中用同构临时表与相同唯一索引验证，保留 INSERT，仅授四个冲突键列的 SELECT，重复键两次写入仍只保留一行，payload 不可读。现有测试却要求表级 SELECT。 | 按实际冲突键收窄授权，并让重复运行角色脚本能收回先前授予的整表读取权。验证首次安装及已有授权两种状态下，写信号、去重均成功，信号正文不可读。纳入 AC-2 后续复验。 |

F-04 涉及的四列是 `strategy_id`、`instrument_id`、`interval` 和 `bar_time`。这是对授权宽度的核查，未发现或推断用户数据已被访问。[写入与冲突键](../../runtime/python/tradepulse_runtime/strategy_runner/db.py#L303) · [角色授权](../../tradepulse-bootstrap/scripts/create_runtime_sandbox_role.sql#L38) · [现有授权断言](../../runtime/python/tests/test_strategy_runner_role_sql.py#L64)

### 需求到当前代码的覆盖

| 业务结果 | 当前证据与下一验收边界 |
|---|---|
| 账户、指标、策略与交易配置（AC-1，PASS） | 正式 API 可建 CRYPTO/PAPER 账户、SMA 指标及引用它的私有策略，新建任务为 OFF，单独开启后绑定订阅、资金桶和 AUTO 模式。本次重查任务 1 的订阅和资金桶均 ACTIVE。浏览器点击流程尚未实测。 |
| 模拟交易（AC-2、AC-3，FAIL） | 本轮代码实际修改了事件窗口与角色授权，并补了相应测试。计划、撮合及账务路径已产生可归因成交。F-01 至 F-04 决定这条链路能否作为可重复、安全的自动执行样例。 |
| 运行管理（AC-4，UNVERIFIED） | 交易详情诊断按是否存在历史 K 线判断行情就绪。PAPER 反向信号在 MANUAL/AUTO 派发前枚举同账户同标的反向持仓。后续需用停更、人工确认、冻结、停用恢复和两个资金桶验证动作及可见原因。[诊断](../../tradepulse-bootstrap/src/main/java/com/tradepulse/trade/service/TradeTaskDiagnosisService.java#L154) · [反向处理](../../tradepulse-bootstrap/src/main/java/com/tradepulse/position/service/SignalPlanPoller.java#L346) |
| 实盘准入（AC-5，UNVERIFIED） | 现行需求明确采用影子运行。任务 LIVE 订阅省略连接 ID，轮询器写影子后返回。接通真实执行时，需落实首次限额、风险确认、有效授权、策略阶梯与冻结保护，并验证存量影子任务升级后不会自动发单。[业务约定](../../docs/references/requirements/2026-12-09-account-trade-management-requirements.md#L523) · [任务配置](../../tradepulse-bootstrap/src/main/java/com/tradepulse/trade/service/TradeTaskService.java#L863) · [分流](../../tradepulse-bootstrap/src/main/java/com/tradepulse/position/service/SignalPlanPoller.java#L290) |
| 实盘记账（AC-6，UNVERIFIED，有已知阻断） | 离线调用实际 `apply_live_fill` 仍因 `allocation_id` 未定义而中断。独立的 OKX 样例只返回受理单号时被解析为 `OKX_RESPONSE_NO_FILL`。后续需把成功受理、部分成交、超时、重复回报、恢复与对账分开验证。[成交回写](../../runtime/python/tradepulse_runtime/execution_engine/engine.py#L322) · [回执解析](../../runtime/python/tradepulse_runtime/execution_engine/live_broker.py#L182) |
| 外部成交（AC-7，UNVERIFIED） | 尚无由本向导触发的交易所测试网成交记录。首发场所和产品待定，若目标为趋势/SMC 永续，须按永续的开平仓及杠杆语义验证。AC-7 的交付证据是选定产品的测试网成交及外部账实核对；主网上线另需安排。[计划边界](plan.md#L45) |

### 版本、验证与接续

新技能的 `pir_check.py check` 识别本批协议为 2.3.0，退出 1 并返回 `legacy: true`，依兼容规则人工复核。基线至 HEAD、暂存区均无差异。工作区四份已跟踪改动及一份新增测试的 SHA-256 与首轮送审表逐项一致。已核对原方案、两轮提示词、首轮实施报告和证据目录。重审追加到原轮报告；活动派工仍为第 2 轮。F-04 随 AC-2 记录至后续正式评审，届时核对关闭证据或统一派修。

本次独立复跑 Python 定向用例 **139 项**（首轮 132 项加策略执行器 7 项）、Java Testcontainers **4 项**、Web 定向用例 **33 项**，均通过。另行运行的乱序反例退出 1。数据库核验使用首轮隔离环境；权限对照使用临时表并回滚。本次未创建新的端到端交易，交易所验证仅使用离线回执。
