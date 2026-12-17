# 第 6 轮独立评审 · 交易运行控制

## 结论
CHANGES_REQUESTED

- **整体批次进度 42.9%（3/7）**。AC-1 至 AC-3 回归通过，P0 为 75%（3/4）。AC-4 仍有启停与诊断问题，AC-5 至 AC-7 待实盘阶段。
- **第 6 轮进度 33.3%（1/3）**。R6-1 人工确认通过。R6-2 冻结与恢复、R6-3 关闭与再开启未通过。原计划第 4 步第一组新增通过 1 项。
- **执行者评分 72/100**。从 100 分扣 F-07 失效计划仍可建单 18 分、F-08 已取消订单被当成执行成功 6 分、F-09 冻结原因误报 4 分。同因跨场景只扣一次。

## 必修问题

### F-07 · 缺陷严重性 P0 · 关闭或暂停交易后仍可用原信号计划开仓

R6-2、R6-3 → AC-4。B 核验了轮询器、冻结时执行拒绝和重新投递行情。A 在相同生命周期内追加对已生成计划的直接执行，首次确认任务状态约束未覆盖该入口。需求规定关闭立即生效、解冻后需显式恢复，原计划要求停用及恢复期间不得补开陈旧订单。[冻结规则](../../../../docs/references/requirements/2026-12-09-account-trade-management-requirements.md#L270) · [启停规则](../../../../docs/references/requirements/2026-12-09-account-trade-management-requirements.md#L418) · [本轮派工](repair-prompt.md#L27)

仓库根运行 `python3 -B pir/2026-12-13-001-crypto-trade-lifecycle/iterations/006/evidence/review-control.py`。使用一次性源码副本、Spring MockMvc 和 Testcontainers，复用 TradeTaskApiTest 登录、账户、订阅、任务和信号夹具。5m、现金 10000、额度 1000、收盘 100、止损 93、目标 121。由真实轮询器建计划，逐例重新预检。以下均为独立账户，预期原信号零新增开仓单。[复现脚本](evidence/review-control.py)

| 场景 | 实测 |
|---|---|
| MANUAL 已批准，默认关闭，再调用 execute | enabled=false，HTTP 200，计划变 EXECUTED，出现一张 NEW |
| 同样关闭，重新开启后执行旧计划 | HTTP 200，出现一张 NEW |
| AUTO 冻结期产生草稿，解冻但尚未恢复，批准后调用 execute | pause=ACCOUNT_FROZEN，HTTP 200，出现一张 NEW |
| 同样解冻未恢复，直接调用 auto-execute | pause=ACCOUNT_FROZEN，HTTP 200，出现一张 NEW |
| 恢复后再批准并执行冻结期旧计划 | HTTP 200，出现一张 NEW |

复现仅证明真实建单。该测试库未运行 Python 撮合。手动和自动执行均能绕过轮询器的任务检查。执行逻辑校验计划状态、令牌与风控，写订单后才回填任务 ID。关闭条件为所有交易关联信号计划的开仓入口在建单前核验任务仍可执行、信号属于本次生效区间。关闭、暂停及重新开启前的旧计划均应被拒，任务继续保持正确状态。回归当前有效信号、无任务的手动计划、合法减仓及并发关闭。[手动执行](../../../../tradepulse-bootstrap/src/main/java/com/tradepulse/position/service/PositionPlanService.java#L216) · [自动执行](../../../../tradepulse-bootstrap/src/main/java/com/tradepulse/position/service/PositionPlanService.java#L532) · [现有轮询守卫](../../../../tradepulse-bootstrap/src/main/java/com/tradepulse/position/service/SignalPlanPoller.java#L989)

### F-08 · 缺陷严重性 P1 · 已撤单计划重执返回虚假成功

R6-3 → AC-4。隔离库任务 73 订单 16 为 CANCELLED，计划 27 已由对账回退为 APPROVED。A 在上面脚本的 disabled、reopened 两组中分别于关闭后和再开启后执行回退计划。均返回 HTTP 200，计划改为 EXECUTED，订单列表仍只有原 CANCELLED，零新增订单。该路径与 F-07 产生 NEW 的路径有别。

同一 clientOrderId 命中原订单时创建服务返回既有对象，计划服务直接标记 EXECUTED，仓位页会显示已执行。关闭时保留撤单事实，重试结果、订单和计划状态须一致。连续对账不得反复回退并误报成功，合法幂等重放仍须保持唯一。[撤单回退](../../../../tradepulse-bootstrap/src/main/java/com/tradepulse/position/service/PositionPlanReconciler.java#L108) · [已有订单](../../../../tradepulse-bootstrap/src/main/java/com/tradepulse/paper/service/PaperService.java#L389) · [计划状态](../../../../tradepulse-bootstrap/src/main/java/com/tradepulse/position/service/PositionPlanService.java#L324) · [前端提示](../../../../apps/web/src/features/position/pages/PositionPage.tsx#L528)

### F-09 · 缺陷严重性 P1 · 自动交易冻结被诊断为等待人工确认

R6-2 → AC-4。任务 72 是 AUTO，冻结期计划 23、26 的说明为“账户已冻结，未自动执行”。B 的 afterUnfreeze 快照中账户状态正常，交易仍因冻结暂停，LAST_REJECTION 却指示“执行方式为人工确认，信号生成计划后等待人工执行”。当前诊断按 MANUAL 影子枚举直接返回固定文案。A 用本机 Chrome 渲染实际 TradeDetail，回放该诊断，页面同时显示“恢复”和上述人工执行提示。该提示可能引导用户执行仍受暂停限制的计划。

关闭时须区分真实人工等待和因冻结或暂停未执行。解冻后应说明仍需恢复，并正确展示上一次拦截原因。复核诊断、最近执行链路及真实 MANUAL 正例。[诊断](../../../../tradepulse-bootstrap/src/main/java/com/tradepulse/trade/service/TradeTaskDiagnosisService.java#L295) · [详情渲染](../../../../apps/web/src/features/trades/components/TradeDetail.tsx#L468) · [离线 Chrome 复现](evidence/review-ui.py)

## 版本、输入和证据

2026-12-15，独立 A 复核 `pir/2026-12-13-001-crypto-trade-lifecycle`，第 6 轮计划内交付。3.0 检查器识别为 legacy，按 2.3.0 人工核对。[原计划](../../plan.md) · [首次派工](../../implementation-prompt.md) · [来源评审](../005/review-report.md) · [活动派工](repair-prompt.md) · [实施报告](implementation-report.md)

分支 `features/261213-trend-smc-full-chain`，基线和 HEAD 同为 `be198625602b82572dfd27949afd4f08a233f338`。基线至 HEAD 和暂存区差异为空。11 份未暂存和 6 份未跟踪中，外部 chart_compute.py 单列。其余 16 份完整摘要与第 5、6 轮一致。三个原截图目录排除。B 本轮只新增取证材料，24 份附件摘要前 16 位全部匹配。实施报告 SHA-256 为 `4c13f48f9e563dc3520f8240ab9a0ef25ca04ca892486b87b86df94d791e7c80`。三个问题均来自既有实现，本轮首次覆盖对应行为。

- A 核对三次完整运行 JSON，分别通过 145/157、226/226、226/226。终轮的 226 项覆盖常规时间线。F-07 和 F-08 补测了旧计划执行，F-09 核查诊断具体内容。[最终运行](evidence/r6-1-trade-control-20261215T042754Z.json) · [时序日志](evidence/r6-1-trade-control.txt)
- A 只读联查 tradepulse_e2e 的任务、订阅、信号、计划、订单、成交、持仓、账户和日志。任务 71 人工单 15 成交 1.2755102，另一份计划仍 DRAFT。任务 72 冻结期两份计划无订单，显式恢复后订单 17 成交 1.24223602。任务 73 有两笔成交、一笔撤销，持仓 2.49651142，均价 114.44541485，现金 9857.14285743 加保证金 142.85714257 为 10000。三任务均已关闭，订阅 PAUSED/OFF，资金桶归属匹配，三账户现金加保证金分别为 10000。任务 73 重投前后 19 个字段一致。[终态证据](evidence/r6-1-db-final-state.txt)
- A 复跑 Web 六组测试 122 通过，Python strategy_runner 定向 73 通过、2 项因 PG_DSN 未设置跳过。B 的 Java 八类 128 项、Python 全量 804 通过 20 跳过及模拟回归 144 项均有记录。[回归](evidence/r6-1-regress.txt) · [链路](evidence/r6-1-real-chain/paper_lifecycle_20261215T002007Z.json)
- A 使用 `python3 -B pir/2026-12-13-001-crypto-trade-lifecycle/iterations/006/evidence/review-ui.py`，将最终详情结合时间点状态及原诊断 JSON 回放到真实组件。Chrome 显示三组关闭、恢复、开启按钮，点击各触发一次回调。离线回放无法验证登录到后端的完整点击流程。Java 探针退出码反映测试运行是否完成，按 REVIEW 行判定行为。早期试验用 1d 夹具，改为 5m 时旧止损参数触发计划限制，最终采用与 5m 样例一致的 7% 止损和 1000 额度。

## 进度与裁决

| 范围 | 判定 | 依据 |
|---|---|---|
| R6-1 人工确认 | PASS | 运行中等待零单，主动批准执行唯一成交，重复请求 409、重投无新增。停用后的旧计划计入 R6-3 |
| R6-2 冻结恢复 | FAIL | 冻结时执行 422，常规恢复有效，F-07、F-09 仍阻断 |
| R6-3 关闭再开启 | FAIL | 正常关闭撤单、保仓、过滤旧 bar 通过，F-07、F-08 仍阻断 |
| AC-1 | PASS | 配置、订阅和账户归属复核通过 |
| AC-2 | PASS | 策略时点与失败重试定向回归通过 |
| AC-3 | PASS | 任务 52 上穿唯一成交和复投通过 |
| AC-4 | FAIL | 当前组 1/3，另待停更、指标失效、断线重启、异常诊断及多桶隔离 |
| AC-5 | UNVERIFIED | 实盘准入与影子兼容待验 |
| AC-6 | UNVERIFIED | 实盘账务与恢复待验 |
| AC-7 | UNVERIFIED | 交易所测试环境成交与核对待验 |

本轮为计划内交付，修复派工 0 项。第 5 轮 1/1 → 第 6 轮 1/3，步骤 4 第一组新增 1 项，整项增量 0。P0 3/4，批次 3/7。累计执行计划交付 2 轮、修复 4 轮。本轮约 5.5 小时为取证与验证，产品修复耗时 0。首次核心链路通过见第 5 轮，首交精确时间及累计返工用时未知。

经正式 API 调整自建账户的卫星层为 40% 可用于构造待撤订单。首轮默认 30% 的 LAYER_CAP_EXCEEDED 保留为风控对照。冻结预检签发令牌而执行拒绝属于提示一致性建议，冻结时确实拒绝新开仓。同令牌重执先判状态返回 409，符合本轮零重复要求。上述三项不扣分。

## 后续交接

第 7 轮合并修复 F-07 至 F-09，优先执行入口、对账结果与诊断一致性。恢复及异常诊断均依赖计划状态，先核实上述边界再扩大故障注入。多桶反向范围 D3 仍待决定，P1 在全部 P0 独立通过后派发。
