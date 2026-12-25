# MACD 模拟盘操作指南（PAPER × ETH 永续 × 金叉买 / 死叉卖）

> 日期：2026-12-25
> 适用批次：PIR `2026-12-13-001-crypto-trade-lifecycle` 第 37–38 轮（F-102：MACD 金叉/死叉策略模板、runner 级测试与操作指南；第 38 轮修正指南事实错误以匹配当前界面与后端）
> 关联模板真源：`apps/web/src/features/strategies/sampleSource.ts` 的 `MACD_CROSS_TEMPLATE`
> 关联 runner 测试：`runtime/python/tests/test_macd_cross_template.py`
> 关联 web 测试：`apps/web/tests/strategyTemplates.test.ts`

## 一、目标与适用范围

本指南帮助用户从零走通下面这条**纯模拟盘**路径：

> 把内置 MACD(12,26,9) 复制为自定义指标 → 新建 MACD 金叉买 / 死叉卖策略 → 创建 PAPER 模拟账户 → 创建并开启 `BINANCE:SWAP:ETH-USDT` 模拟交易 → 等待已收盘 K 线产生信号 → 在交易明细与账户页核对计划、订单、成交、持仓与日志。

- **只适用于 PAPER 模拟账户**（自有账户 `OWN` 固定 PAPER，或币圈账户 `CRYPTO` 选择「模拟」PAPER）。
- 推荐标的为 `BINANCE:SWAP:ETH-USDT`（5m / 15m 等周期均可）；策略逻辑与周期无关，只要该周期有已收盘 K 线。
- 默认指标参数为 **MACD(12,26,9)**（fast=12 / slow=26 / signal=9）；模板不向 `ctx["indicator"]` 传参，使用自定义指标自身的默认参数。
- **不涉及真实下单、真实凭据或真实资金**。真实执行（REAL）渠道、保护开关、Deepcoin 主网/测试网均不在本指南范围；真实执行与保护开关默认关闭。
- **AC-7 仍为 UNVERIFIED**：按用户 2026-12-24 指示「AC-7 本次先不做，记录一下，等其他全部完成后再做」，真实 Testnet/Demo 本次及其后计划内轮次均暂缓；本指南只验证 PAPER 模拟路径。

## 二、从零操作步骤

### 2.1 登录与入口

1. 使用自己的账号登录平台（本地开发环境默认入口参考各环境地址；测试环境可使用自行注册的测试账号）。
2. 顶部导航主要入口：**指标**（`/indicators`）、**策略**（`/strategies`）、**账户**（`/paper`）、**交易管理**（`/trades`）、**仓位风控**（`/position`）。

### 2.2 复制内置 MACD 为自定义指标（名称保持「MACD 副本」）

`ctx["indicator"]` 只能引用**当前用户自己的、状态为 ACTIVE 的自定义指标**；内置基础指标不能直接被策略引用，所以先复制一份：

1. 打开 **指标** 页（`/indicators`）。
2. 在「**基础指标（内置）**」区域找到 **MACD**（标签为 `MACD`，简介含 12/26/9 默认参数），点击「**复制**」。
3. 复制面板的名称默认预填为 **`MACD 副本`**（与后端 `suggestedName = key + " 副本"` 一致）；参数默认 12 / 26 / 9，保持不改即可。点击「**创建副本**」。
4. 创建完成后，在「**自定义指标（我的）**」中确认：
   - 名称 = `MACD 副本`（或你记下自己改的名称）；
   - 状态为可用 / ACTIVE（无校验错误），且该指标属于当前用户。
5. 如果之后在指标页把名称改成了别的名字（例如 `我的 MACD`），**必须同步修改策略源码里的引用名称**：
   ```python
   pts = ctx["indicator"]("我的 MACD")
   ```
   否则策略收盘处理会报错（见 §4.1）。

对应的正式 API 入口（不要求手工调用，自动化脚本使用）：

- `GET /api/v1/custom-indicators/builtins/MACD/template`：取内置模板源码与 `suggestedName`（默认 `MACD 副本`）；
- `POST /api/v1/custom-indicators`：提交 `name` + `sourceText` 创建自定义指标。

### 2.3 新建 MACD 金叉 / 死叉策略

1. 打开 **策略** 页（`/strategies`），点击右上角「**新建策略**」。
2. 填写：
   - 策略名称（必填）；
   - 资产类别：`CRYPTO`；
   - 方言：`PYTHON`。
3. 方言为 `PYTHON` 时会出现「**策略模板**」下拉，选项为：
   - `默认（双均线交叉）`：与原有新建入口完全一致，填入双均线 `SAMPLE_ON_BAR_SOURCE`；
   - `MACD 金叉/死叉（需先复制 MACD 指标）`：填入 `MACD_CROSS_TEMPLATE` 源码。
4. 选择 `MACD 金叉/死叉` 后，源码框会填入以下逻辑（仍可继续编辑）：
   ```python
   def on_bar(ctx):
       pts = ctx["indicator"]("MACD 副本")
       if len(pts) < 2:
           return {"side": "FLAT"}
       prev_values = pts[-2]["values"]
       last_values = pts[-1]["values"]
       dif_prev = float(prev_values["dif"])
       dea_prev = float(prev_values["dea"])
       dif = float(last_values["dif"])
       dea = float(last_values["dea"])
       if dif_prev <= dea_prev and dif > dea:
           return {"side": "BUY", "strength": "0.6", "reason": "macd_golden_cross"}
       if dif_prev >= dea_prev and dif < dea:
           return {"side": "SELL", "strength": "0.6", "reason": "macd_dead_cross"}
       return {"side": "FLAT"}
   ```
   模板内注释已写明：前提（先复制 MACD、名称一致）、F-100 说明、300 秒新鲜度与每日 3 条上限（详见 §三）。
5. 也可以不使用下拉，手工粘贴模板源码（与下拉填入的是同一份真源）；若改过指标名，记得同步改 `ctx["indicator"](...)`。
6. 点击「**创建**」提交。创建后确认：
   - 策略状态为 `ACTIVE`（运行中）；
   - 最新版本方言为 `PYTHON`，编译/转译状态 OK；若语法有误会保存为 `ERROR` 并展示错误，可修改源码后重试。
7. 切换方言（`PINE_SCRIPT` / `PINE_LIKE` / `AISCRIPT`）时，源码会回到原有的对应示例，并重置模板为默认；切回 `PYTHON` 默认为双均线示例。

对应正式 API：`POST /api/v1/strategies`，请求体含 `name`、`assetClass: "CRYPTO"`、`dialect: "PYTHON"`、`sourceText`。

### 2.4 创建 PAPER 模拟账户

1. 打开 **账户** 页（`/paper`），点击「**新建账户**」。
2. 三步向导：
   - 第 1 步「选择类别」：
     - **自有账户**（`OWN`）：平台内部模拟资金，**固定 PAPER**；后续第 3 步选择市场 `CRYPTO`；
     - **币圈账户**（`CRYPTO`）：连接交易所的账户，可选模拟或实盘；本指南必须选「**模拟**（PAPER）」。
   - 第 2 步「选择模式」：
     - 自有账户固定显示模拟，直接点「下一步」；
     - 币圈账户选择「**模拟**（PAPER）」；**不要选择「实盘」**（实盘需要真实交易所授权并会影响真实资金）。
   - 第 3 步「填写信息」：填写账户名称、虚拟资金（例如 `10000`），提交「**创建账户**」。
3. 创建后确认账户类别为自有账户 / 币圈账户、模式为 PAPER、市场为 CRYPTO、余额/现金为填写的金额。

对应正式 API：`POST /api/v1/accounts`，请求体示例（自有账户）：
```json
{"category": "OWN", "assetClass": "CRYPTO", "name": "我的 MACD 模拟账户", "cash": "10000"}
```
币圈模拟账户则传 `"category": "CRYPTO", "mode": "PAPER", "venue": "BINANCE", ...`。

### 2.5 创建并开启 ETH 永续模拟交易

1. 打开 **交易管理** 页（`/trades`），点击「**新建交易**」。
2. 填写表单：
   - **账户**：选 §2.4 创建的模拟账户（PAPER；不要选实盘账户）；
   - **策略**：选 §2.3 创建的 `ACTIVE` 策略；
   - **标的**：搜索并选择 `BINANCE:SWAP:ETH-USDT`（交易向导按代码或名称搜索）；
   - **周期**：`5m` 或 `15m`（也可选其它周期，取决于你希望的信号频率）；
   - **金额**：该交易占用的资金桶金额（例如 `1000`；同一账户同一策略的多个交易共享资金桶，首个交易确定桶金额，后续交易在剩余额度内设子额度）；
   - **自动执行方式**：
     - `自动执行`（AUTO）：信号生成后由轮询器自动建计划并**立即尝试自动执行**（受每日上限、额度、冷却等闸门约束；只有被拒才保留 `DRAFT` 并记 `AUTO_REJECTED` 影子记录；空仓死叉自动开空见 §3.2）；
     - `人工确认`（MANUAL）：信号只生成计划并保持 `DRAFT`（记 `MANUAL` 影子记录），不自动执行；等待人工在「仓位风控」页「我的计划」中审批/拒绝（审批后为 `APPROVED`，再点「执行」）或删除。
   - 高级（可选）：`riskPct`（单笔风险比例）、`maxNotionalPerOrder`（单笔名义上限）、`maxAutoOrdersPerDay`（每日自动下单笔数上限）等；不填使用默认值。
3. 点击「**创建**」。新交易默认 **未开启（OFF）**。
4. 在交易列表中找到该交易，点击「**开启**」：
   - PAPER 账户会**直接调用启用，不弹确认框、不要求勾选风险声明**；若校验未通过，会弹出「**开启校验未通过**」列表逐条列出原因（账户/策略/金额/行情等，含 `messageZh`/`hintZh`）并给出账户/策略/编辑修复入口，修复后重试；
   - 只有实盘（LIVE）账户点「开启」才会弹出确认框，需要勾选「**我已了解自动交易风险，同意开启**」并点击「**确认**」；后端仅对 `live && AUTO && !acknowledgedRisk` 返回 `RISK_ACK_REQUIRED`。
5. 开启成功后确认交易状态为「运行中」（RUNNING），且列表/详情显示正确的账户、策略、标的、周期与执行方式。

对应正式 API：

- `POST /api/v1/trade-tasks`（`accountPublicId`、`strategyPublicId`、`instrumentId: "BINANCE:SWAP:ETH-USDT"`、`interval`、`amount`、`executionMode` 等），创建后 `enabled=false`；
- `POST /api/v1/trade-tasks/{publicId}/enable`（body 可带 `{"acknowledgedRisk": true}`；仅实盘 + AUTO 且未声明时返回 `RISK_ACK_REQUIRED`，PAPER 不需要）开启交易；
- 标的可先用 `GET /api/v1/marketdata/instruments?assetClass=CRYPTO&q=ETH` 确认可检索。

### 2.6 等待已收盘 K 线产生信号

- 策略运行器只在**K 线收盘后**用该事件及之前的数据评估 `on_bar(ctx)`；不会在盘中提前触发，也不读未来 K 线。
- 事件 K 线需要足够的历史 K 线：内置 MACD 模板的 `META.warmup = 250` 只是指标/图表窗口的稳定性建议，**不是运行器的硬门槛**；运行器默认按 `BARS_WINDOW=300` 根取到事件 K 线并在事件处本地截断（不读未来）。MACD 第一个 `dif`/`dea` 点需要 **34 根** K 线（`slow=26` + `signal=9`），模板取最近两点，故至少需要 **35 根**已收盘 K 线才能产生信号；`pts` 不足 2 根时模板返回 `FLAT`，不产生信号。建议该周期累计 250 根以上历史以获得更稳定的指标，但未满 250 根并非「一定无点」。
- 信号产生后，计划轮询器只处理**收盘后 300 秒新鲜度窗口内**且**不早于交易生效时间**的信号（默认 `tradepulse.execution.signal-plan-max-age-seconds: 300`）；超出窗口的信号记日志 `SIGNAL_STALE`、早于生效时间的记 `SIGNAL_BEFORE_TASK_ENABLED`，两者都直接跳过（不建计划、不记影子）、不补单。
- 每根 5m/15m K 线收盘后，等待几秒到几十秒（取决于行情入库与轮询周期）即可在信号/计划页看到结果。若长期无信号，先到交易明细的「**运行诊断**」检查行情是否停更、策略是否 ACTIVE、运行器是否已处理最新 K 线。

### 2.7 查看链路与一致性核对

在 **交易管理 → 交易 → 明细** 中，依次查看以下页签（同一笔交易归因）：

| 页签 | 看什么 |
|---|---|
| **信号** | 记录时间（`createdAt`，即信号写入时间；接口虽有 `barTime` 字段，当前表格只显示 `createdAt`，不是 K 线时间）、方向（BUY/SELL）、强度、触发原因（`macd_golden_cross` / `macd_dead_cross`）、止损/止盈（模板不携带，显示 `—`） |
| **计划** | 计划状态（DRAFT / APPROVED / EXECUTED / REJECTED / EXPIRED 等）、方向、入场、止损、止盈、手数、结论（执行备注、收敛说明） |
| **订单** | 自动/手动订单、方向/类型、价格、数量、状态（FILLED 等）、拒绝原因、关联信号 |
| **成交** | 每笔成交的所属订单、方向、价格、数量、手续费 |
| **持仓** | 本交易关联的标的、方向、数量、开仓均价、现价、浮动盈亏（按交易归属展示） |
| **运行日志** | 生命周期事件与 `AUTO_REJECTED` / `PLAN_REJECTED` / `MANUAL` / `POSITION_PERIOD` 等拦截记录的统一时间线（时间倒序合并） |

> 注：「**影子订单**」页签仅实盘（LIVE）账户显示（`liveOnly`），PAPER 明细不显示该页签；PAPER 的未执行/拦截记录看「**运行日志**」与「**运行诊断**」（最近拦截、最近一次执行链路，见 §4.2）。

手工确认型的计划可在 **仓位风控** 页（`/position`）的「我的计划」中操作：`DRAFT` 可「**审批**」或「**拒绝**」（也可「删除」）；审批后状态变为 `APPROVED`，再点「**执行**」（前端先调用 `POST /api/v1/risk/precheck` 取得 `orderToken`，再调用 `POST /api/v1/position-plans/{publicId}/execute`）。当前后端就绪时该页的「自动执行方式」卡片是**只读展示**（提示「自动执行方式已统一移到『交易管理』，这里只读展示当前配置」并给出前往 `/trades` 的按钮），没有执行模式编辑控件或风险声明勾选框；可编辑控件仅在旧后端降级（legacy）分支出现。交易明细的「计划」页签用于核对状态与结果。

**一致性核对方法（现金、保证金、持仓）：**

1. **成交 ↔ 持仓**：在「成交」页按方向汇总数量；做多持仓数量 = 开多买入成交数量 − 平多卖出成交数量；做空相反；开仓均价为对应开仓成交的加权平均。持仓页签与账户页「当前持仓」应一致（同一标的、方向、数量、开仓均价）。
2. **计划 ↔ 订单 ↔ 成交**：计划状态 `EXECUTED` 时应能对应到一条 `FILLED` 订单；订单数量 = 其下所有成交数量之和；计划里的止损/止盈会由系统在缺失时自动推导（§三.5），成交页是否产生平仓单取决于后续反向信号或手动平仓。
3. **现金 / 保证金 / 权益**：
   - PAPER 按保证金持仓记账：开仓只占用保证金（`保证金 = 名义 / 杠杆`，1 倍时即全额名义，行为等同现货），现金相应减少；平仓按比例退回保证金并结算盈亏，现金增加「退回保证金 + 盈亏」；
   - 账户页权益 = 现金 + Σ（有效保证金 + 浮动盈亏）；1 倍多头退化为「现金 + 数量 × 标记价」；
   - 全平后持仓行消失，现金 = 初始资金 + 已实现盈亏（PAPER 成交手续费写入恒为 0，现金不扣手续费、无滑点，模拟结果偏乐观；账户费率/默认 `0.0005` 仅用于计划估算的 `computed.fees` 与资金桶统计估算，不等于实际现金扣除）。
4. **核对无重复/无遗漏**：同一信号只会生成一条同归因计划（幂等）；同一根 K 线重复通知不会重复产生信号；如果看到计划/运行日志中有拦截记录，结合「运行日志」与「运行诊断」中的原因码定位（§4.2；PAPER 明细不显示「影子订单」页签）。
5. 需要精确到字段级核对时，可使用只读正式 API（例如 `GET /api/v1/accounts/{publicId}` 查看现金、`GET /api/v1/trade-tasks/{publicId}` 及其页签数据、`GET /api/v1/position-plans/{publicId}` 查看计划计算结果与 `executionNote`）；不要直接改库。

## 三、行为解释（看到什么、为什么）

### 3.1 金叉 / 死叉与信号

- 策略取自定义指标 `MACD 副本` 最近两个点（对应最近两根已处理 K 线，包含当前事件 K 线）的 `dif` 与 `dea`：
  - `dif_prev <= dea_prev and dif > dea` → 金叉，返回 `BUY`，`reason = macd_golden_cross`；
  - `dif_prev >= dea_prev and dif < dea` → 死叉，返回 `SELL`，`reason = macd_dead_cross`；
  - 其它情况返回 `FLAT`；`pts` 不足 2 根返回 `FLAT`，不产生信号。
- 模板只返回 `side` / `strength` / `reason`，不强制 `stop` / `target`；也不读取未来 K 线，不 `import` 其他模块。
- 默认参数来自复制后的内置 MACD：`fast=12 / slow=26 / signal=9`（`META.params` 默认值）。如果你在指标页改了副本的默认参数，策略会跟随该自定义指标的默认值；模板本身不传参。
- 指标名称在策略内被写死为 `MACD 副本`；改名必须同步改策略源码里的 `ctx["indicator"](...)`，否则策略报错（§4.1）。

### 3.2 空仓死叉在 AUTO 下会自动开空（F-100 待裁决）

- **F-100（交易方向约束）仍待用户裁决**：MACD 金叉买 / 死叉卖在**空仓**遇到死叉时，`SELL` 信号在 AUTO / AUTO_LIMITED 自动执行模式下会立即尝试**自动开空**（`SELL / SHORT / OPEN` FILLED）。这是既有产品行为，不是本轮新增能力。
- 本指南与模板**不支持也不暗示「只做多」**：权限闸门（如 `LONG_ONLY`）先于反向平仓执行，用「仅多」权限会连死叉平仓一起拦掉，无法表达「只做多」。
- **当前可用规避**：
  - 把交易执行方式设为 **人工确认（MANUAL）**：信号只生成 `DRAFT` 计划并记 `MANUAL` 影子记录，不自动开空；可在「仓位风控」审批/拒绝（审批后执行）或删除该草稿；
  - AUTO / AUTO_LIMITED 下在 `dispatch` 阶段会**立即尝试 `autoExecute`**，只有被拒才会保留 `DRAFT`（并记 `AUTO_REJECTED` 影子记录），所以**不能靠「在 AUTO 下忽略草稿」来避免自动开空**；要避免空仓死叉自动开空，必须用 MANUAL（或修改策略逻辑使其不在空仓发出死叉 `SELL`）。
- 该行为是否改为按交易限定方向（只做多 / 只做空 / 双向，默认双向保持既有行为）由用户另行裁决后派工，本指南不替用户作决定。

### 3.3 持多遇死叉：先平本交易多仓，反向开仓停 DRAFT

- 当本交易**正持有反向持仓**（例如持多遇到死叉 `SELL`）时，PAPER 渠道先执行**本交易反向自有持仓平仓**：只平 `trade_task_id` 属于本交易的持仓（D3「仅本交易」）。
  - 不会平掉同账户、同标的、同策略其它交易的持仓，也不会追认或平掉归属不明的存量持仓；账户级人工平仓保留并安全消歧。
- 平仓成功后，反向开新仓的计划会停在 `DRAFT` 等待人工确认（`reversal_pending_confirmation = true`），**不会自动开空**；在「仓位风控」的「我的计划」中可先审批（变 `APPROVED`）再执行（执行前经预检取令牌），也可直接拒绝或删除；API 侧对应 `approve` / `reject` / `execute`。持空遇金叉同理（先平本交易空仓，反向开多草稿待确认）。
- 如果反向平仓本身失败（`REVERSAL_CLOSE_FAILED`），会记 `PLAN_REJECTED` 拦截记录（见「运行日志」/「运行诊断」，§4.2）并停止开新仓，需按原因处理。
- **PAPER 闸门顺序**（先于反向平仓的规则）：权限闸门 → 结构化拒单 → **冷却期** → 本交易反向自有持仓平仓（D3）→ **B23 每日开仓计划上限** → 建计划 / 反向草稿。也就是说：
  - 权限不满足（如 `VETO_LONG` / `VETO_SHORT` / `DIRECTION_VETOED`、`OBSERVE`、仓位乘数为 0 / `MTF_PERMISSION` 等）、结构化校验失败，或处于**冷却期**（止损离场后 3 根 K 线内暂停反向开仓）时，信号可能连平仓都不执行，只记拦截记录。注意 `BOTH_REDUCED`（多空半仓）是**允许**状态（`sizeMultiplier = 0.5`，见 §3.5），不属于拒绝；
  - 冷却期按账户 × 标的的最近一张以 `STOP` 结算的影子单计算（不区分交易）；如被 `COOLDOWN_3_BARS` 拒绝，等冷却结束后再看新 K 线信号。
- 反向平仓先执行；若其后的开新仓部分触发每日上限，平仓单保持有效（归因与 D3 不变），开新仓部分只记 `PLAN_REJECTED` 影子（原因含 `DAILY_SIGNAL_LIMIT`），不落计划。

### 3.4 B23 每日上限（默认 3 条）口径

- 单订阅每日最多 **3 条开仓计划**（B23，默认 3；超过后只记 `PLAN_REJECTED` 影子 `DAILY_SIGNAL_LIMIT: 3/3`，不建计划、不下单）。
- **只排除**「`reversal_pending_confirmation = true` 且 `status = 'DRAFT'`」的 **PAPER 反向等待确认草稿**：
  - 3 条 PAPER 反向等待确认草稿仍在 DRAFT 时不占 3/3 名额；
  - 草稿一旦离开 DRAFT（审批、执行、拒绝、过期、回退等），标记清除并**重新计入**每日上限；
  - 普通开仓计划（含 MANUAL 执行模式生成的普通开仓计划）照常计入；
  - REAL 渠道的反向草稿不打该标记，继续按基线计入每日上限（REAL 渠道行为本轮未改）。
- 上限只作用于**开新仓**部分；反向平仓在其之前执行（见 §3.3）。

### 3.5 计划阶段额度收敛与默认 ATR 回退止损

- **PAPER 普通开仓计划**在计划阶段按有效单笔最大名义收敛（只缩小、不放大；反向等待确认草稿不做计划阶段收敛，人工确认执行时仍由预检按权威额度校验）：
  - 基础风险比例先取 `min(周期档风险, 账户单笔风险上限, 交易 riskPct, 订阅 execution_json.maxNotional 折算出的风险比例)`，再乘以权限仓位乘数 `sizeMultiplier`（0..1，例如多空半仓为 0.5）；
  - 有效单笔最大名义 `effectiveMaxNotional = min(层级剩余额度, 总池剩余额度, 生效 maxNotionalPerOrder, 订阅 execution_json.maxNotional)`；其中 `生效 maxNotionalPerOrder` 取 `trade_tasks.maxNotionalPerOrder` 与自动执行期生效的 `execution_modes` 共享行（按账户×策略×标的 → 账户×策略 → 账户×标的 → 账户默认回退解析，见 §4.3）上限的较小者（任一为空取另一，都空则不限）；
  - 收敛后若数量为 0、低于最小量或最小名义，或仍触发非额度类阻断，则在计划阶段拒绝（不落计划）并记 `PLAN_REJECTED` 拦截记录（见「运行日志」/「运行诊断」，§4.2），原因包含有效上限、收敛前后名义、失败检查码与可操作建议（如降低交易 `riskPct`、让策略携带更宽止损）；
  - 计划 `computed.convergence` 与计划执行备注、`PLAN_CONVERGED` 日志记录收敛原因（如 `LAYER_CAP` / `MAX_NOTIONAL_PER_ORDER` / `SUBSCRIPTION_MAX_NOTIONAL` / `POSITION_CAP`）、上限与收敛前后数量/名义，便于核对。
- **止损 / 止盈默认推导**：模板不携带 `stop` / `target`，系统按以下优先级推导：
  - 止损：信号 `payload.stop`（须在亏损侧）→ 区域沿（如携带 `zoneTop`/`zoneBottom`）→ **ATR(14) × 周期档 ATR 区间中值回退**；
  - 止盈：信号 `payload.target`（须在盈利侧）→ 止损距离 × 周期最小盈亏比；
  - 无足够 K 线计算 ATR（默认 ATR 窗口 14、至少需要 15 根 K 线）且无有效止损时会计划失败并记 `PLAN_REJECTED`。确保标的已有足够历史 K 线。
- 权益 / 额度口径与自动执行预检一致；计划与执行使用同一有效上限来源（R36-1/R36-3 口径）。
- 其它既有风控照常生效：单笔风险 / 保证金 / 杠杆、账户风险限额（日亏损、回撤、连亏等）、权限闸门、冷却期、每日自动下单笔数上限（`maxAutoOrdersPerDay`，与 B23 独立）。

## 四、常见问题与排查

### 4.1 策略报错：指标引用不可用

交易明细「运行诊断」/ 策略页错误信息可能显示：

- `策略引用的指标「MACD 副本」不存在（已删除或已改名）`
- `策略引用的指标「MACD 副本」状态为 ERROR，不可用`
- `策略引用的指标「MACD 副本」不可用；当前有效指标 N 个`

处理：

1. 到 **指标** 页确认当前用户存在名为 `MACD 副本` 的**自定义指标**（不是仅内置目录项），状态为 ACTIVE / 可用；
2. 名称必须与策略内 `ctx["indicator"]("...")` **完全一致**（含空格与大小写）；若指标改过名，要么改回名称，要么同步修改策略源码并保存新版本；
3. 检查指标自身是否 ERROR（源码/参数错误）并先修复指标；
4. 连续 5 次报错会把策略状态置为 `ERROR`（**不是**自动暂停）；交易侧会把非 `ACTIVE` 策略推导为交易暂停（`ERROR` → 暂停原因「策略出错」，`PAUSED` → 「策略已暂停」）。修复后在策略页点「**恢复**」（`PAUSED` / `ERROR` 且最新版本转译 OK 时可恢复为 `ACTIVE`），或保存新版本（仅当当前为 `ERROR` 且新版本转译 OK 时自动置 `ACTIVE`；`PAUSED` 状态下保存新版本不会自动恢复，仍需点「恢复」）。等待下一根**新的**收盘 K 线（旧 K 线不补单）。

### 4.2 自动执行被拒 / 拦截记录 / 运行日志与运行诊断

PAPER 交易明细**不显示「影子订单」页签**（该页签仅 LIVE 账户可见）；拦截/影子记录看「**运行日志**」（把生命周期日志与 `AUTO_REJECTED` / `PLAN_REJECTED` / `MANUAL` / `POSITION_PERIOD` 等影子记录按时间倒序合并）与「**运行诊断**」（最近拦截、最近一次执行链路）。常见可操作项：

| 原因码 / 现象 | 含义 | 处理建议 |
|---|---|---|
| `AUTO_REJECTED` | AUTO / AUTO_LIMITED 下已建计划并调用自动执行 `autoExecute` 时抛出异常（如风控/额度/预检等被拒）；计划保留 `DRAFT` 并记该影子记录 | 看「运行日志」/「运行诊断」中的原因明细；核对交易处于「运行中」、额度与风控预检；交易暂停/关闭、账户冻结、执行模式 MANUAL 不走 AUTO_REJECTED（见下两行）；修复后用下一根新 K 线信号重试 |
| `PLAN_REJECTED` + `DAILY_SIGNAL_LIMIT: n/3` | 单订阅当日开仓计划已达 B23 上限 3 条 | 等待次日 UTC 自然日或新的订阅；不要通过反复重放同一根 K 线绕过；反向等待确认草稿仍在 DRAFT 时不计入，离开 DRAFT 后重新计入 |
| `PLAN_REJECTED` + `COOLDOWN_3_BARS` | 止损离场后 3 根 K 线冷却期，暂停反向开仓（按账户 × 标的） | 等冷却期结束（3 根 K 线）后再看新信号；冷却在权限/结构校验之后、反向平仓之前 |
| `PLAN_REJECTED` + `LAYER_CAP` / `MAX_NOTIONAL_PER_ORDER` / `SUBSCRIPTION_MAX_NOTIONAL` / `POSITION_CAP` / `LIMIT_NOT_MET` | 计划阶段按有效单笔最大名义收敛后仍不可行（数量 0 / 最小量 / 最小名义 / 非额度阻断） | 按拒绝原因中的建议：降低交易 `riskPct`、提高交易或执行模式行 `maxNotionalPerOrder`、增加桶/层级额度、或让策略携带更宽止损；查看计划收敛前后名义与 `computed.convergence` |
| `REVERSAL_CLOSE_FAILED` | 反向平仓失败，停止开新仓 | 查看「运行日志」/「运行诊断」与订单失败原因（额度/预检/行情等），修复后再等新信号 |
| `MANUAL` 影子记录 / 原因「交易未开启或已暂停，未自动执行」 | 计划生成时交易未开启或已暂停，未自动执行（计划留 `DRAFT`） | 开启/恢复交易；恢复后的旧计划不会自动补执行，等待新 K 线信号 |
| `MANUAL` 影子记录 / 原因「账户已冻结，未自动执行」 | 账户冻结时计划不自动执行（计划留 `DRAFT`） | 解冻账户后恢复交易；冻结期间旧计划不补执行，等待新 K 线信号 |
| 日志 `SIGNAL_STALE` / `SIGNAL_BEFORE_TASK_ENABLED`；诊断提示 `STALE_SIGNAL` / K 线陈旧 / 运行器进度落后 | 信号 K 线收盘超出 300 秒新鲜窗口或早于交易本次生效时间，直接跳过（不建计划、不记影子）；也可能是行情停更、策略运行器未处理最新已收盘 K 线 | 恢复行情/策略运行器；旧 K 线不补单，等待新收盘 K 线；确认策略为 ACTIVE 且没有报错 |
| 指标 MACD 点不足 | 该周期尚无足够历史 K 线（MACD 首点需 34 根，模板取最近两点至少需 35 根；`warmup=250` 只是稳定性建议，不是硬门槛） | 等更多 K 线入库（重放历史 K 线请用正式 ingest 入口），或选择历史更充分的周期/标的；历史累计 250 根以上更稳定 |

### 4.3 切换 AUTO / MANUAL 与风险声明（`acknowledgedRisk`）

- **交易自身的执行方式**（新建/编辑交易里的「自动执行方式」）：
  - `自动执行`（AUTO）/ `人工确认`（MANUAL）。交易开启时，后端会按任务配置同步共享执行模式行：AUTO 且无任何限额（`maxNotionalPerOrder` 与 `maxAutoOrdersPerDay` 都为空）→ `AUTO`；AUTO 且任一限额非空 → `AUTO_LIMITED`；MANUAL → `MANUAL`。
  - 开启中**可以修改**：名称、备注、金额、`riskPct`、`maxNotionalPerOrder`、`maxAutoOrdersPerDay`、自动执行方式（AUTO/MANUAL）等；开启中**需要先关闭再改**：账户、策略、标的、周期、执行通道（影子/真实）与执行连接。编辑表单的锁定说明（`trades_locked_fields_note`）里的「执行方式」指**执行通道**（真实/影子），不是 AUTO/MANUAL。开启中改自动执行方式或限额会同步写入共享 `execution_modes` 行（任务上限为空会清空共享行旧上限）。
  - 人工确认模式下的普通开仓计划保持 `DRAFT`；到 **仓位风控** 页「我的计划」先「**审批**」或「**拒绝**」（审批后为 `APPROVED`），再点「**执行**」（前端先 `POST /api/v1/risk/precheck` 取得 `orderToken`，再 `POST /api/v1/position-plans/{publicId}/execute`）；也可调用正式 API（`approve` / `reject` / `execute`，`execute` 必须带预检签发的 `orderToken`）。不要期望在 `DRAFT` 直接执行。
- **账户/策略/标的一级的自动执行模式行**（`PUT /api/v1/execution-modes`；当前 `/position` 页面只读展示，legacy 旧后端降级分支才有编辑控件）：
  - 解析顺序（`ExecutionModeService.resolve`，由高到低）：账户×策略×标的精确行 → 账户×策略（`instrumentId=null`）→ 账户×标的（`strategyId=null`）→ 账户默认（策略/标的均为 null）→ 未命中时新建默认行（`mode=MANUAL`、`maxAutoOrdersPerDay=3`）；
  - 切到 `AUTO` / `AUTO_LIMITED` 时，API 必须传 `acknowledgedRisk: true`（`ExecutionModeService` 校验，否则报错）；当前 `/position` 页面只读、不显示风险声明勾选框，修改执行模式请走 API 或交易编辑（开启中可改）；legacy 编辑分支（仅旧后端降级可见）的勾选框文案为「我已了解自动执行风险（切换自动必须勾选；长线档不允许自动执行）」；
  - `PUT /api/v1/execution-modes` 的 `maxNotionalPerOrder` 区分「请求体缺该 key / 未提供」（保持旧值）与「显式 `null` 或空串」（清空旧值）。当前 `/position` 页面只读，且 legacy 编辑分支清空字段会发送 `undefined`（`JSON.stringify` 省略该键），后端视为未提供并**保留旧值**；真正清空路径是交易编辑把 `maxNotionalPerOrder` 留空并保存（发送 `null`，开启中会同步以显式清空共享行），或调用 API 显式传 `null` / 空串；
  - 交易开启/编辑时任务上限为空会同步清空共享执行模式行旧值，避免计划与执行上限不一致。
- 界面上 `限额自动`（AUTO_LIMITED）/ `全自动`（AUTO）会在数秒内尝试自动执行新信号计划以及最近 5 分钟内手动保存的草稿计划；被拒原因写入计划执行备注与影子记录（`AUTO_REJECTED`，PAPER 在「运行日志」/「运行诊断」查看，无「影子订单」页签）。
- 风险声明：PAPER 单笔开启不弹确认框、不要求勾选（后端仅 `live && AUTO && !acknowledgedRisk` 校验 `RISK_ACK_REQUIRED`）；LIVE 单笔开启确认框需勾选「我已了解自动交易风险，同意开启」；账户页批量开启弹窗仅在包含实盘交易（`liveCount > 0`）时才显示风险声明勾选框并要求勾选。通过 API 切 `AUTO` / `AUTO_LIMITED` 必须传 `acknowledgedRisk: true`。本指南只针对 PAPER，不需要也不应提供真实交易所凭据。

### 4.4 常见展示差异

- 交易列表不直接显示「不会成交」，PAPER 要看**明细 → 运行日志 / 运行诊断**中的 `AUTO_REJECTED`、`PLAN_REJECTED`、`MANUAL` 等原因及「最近拦截」「最近一次执行链路」；「影子订单」页签仅 LIVE 账户显示，PAPER 不显示。
- 信号表「止损/止盈」显示 `—` 是正常的（MACD 模板不携带止损/止盈；计划阶段会按 ATR/盈亏比推导并写入计划）。
- 账户页「可用（未分配）」与「权益」口径不同：权益含现金 + 有效保证金 + 浮动盈亏；资金桶金额是预算/归因口径，不等于账户现金余额。
- PAPER 信号计划按信号 K 线收盘价（手动计划按计划入场价）成交、无滑点；**PAPER 成交手续费写入恒为 0，现金不扣手续费**；账户费率/默认 `0.0005` 仅用于计划 `computed.fees` 与资金桶统计估算。模拟结果偏乐观，不代表真实成交。

## 五、可复现验证入口

> 以下入口都属于本仓库的离线/本地回环验证，不需要真实凭据，不访问真实交易所或测试网。第 35 轮 E2E 证据仅作为第 35 轮结果保留，**不作为第 37 轮新证据**；第 37 轮自身的回归证据见 `pir/2026-12-13-001-crypto-trade-lifecycle/iterations/037/implementation-report.md` 与 `iterations/037/evidence/`。

1. **模板与新建入口纯函数 + 静态检查（第 37 轮 R37-1）**
   - 文件：`apps/web/src/features/strategies/sampleSource.ts`（`MACD_CROSS_TEMPLATE`、`strategyTemplateSource`、`DEFAULT_STRATEGY_TEMPLATE`）
   - 测试：`apps/web/tests/strategyTemplates.test.ts`
   - 命令（`apps/web` 目录）：
     ```bash
     node --experimental-strip-types --test tests/strategyTemplates.test.ts
     ./node_modules/.bin/tsc -b
     ```
2. **runner 级测试：模板真源 × 真实指标计算/执行路径（第 37 轮 R37-2）**
   - 文件：`runtime/python/tests/test_macd_cross_template.py`
   - 直接读取 `apps/web/src/features/strategies/sampleSource.ts` 的 `MACD_CROSS_TEMPLATE`（单一真源，测试内自检包含 `on_bar` 与 `ctx["indicator"]`），使用与内置模板同公式、同默认 12/26/9 的 MACD 自定义指标夹具和与运行器一致的 `handle_candle`/`make_indicator_fn`/`compute_series` 路径。
   - 覆盖：≥2 次金叉 BUY（`macd_golden_cross`）与 ≥2 次死叉 SELL（`macd_dead_cross`）、其余时点无信号；库/窗口含未来 bar 时无未来泄漏（事件时点及之前数据）；指标名称不存在/改名时 `IndicatorReferenceError` 清晰报错且不影响其它策略；不传参与显式 12/26/9 一致；无 `import` 且可编译执行。
   - 命令（`runtime/python` 目录，无 PG 依赖）：
     ```bash
     .venv/bin/python -m pytest -q -rs -p no:cacheprovider tests/test_macd_cross_template.py
     ```
3. **第 35 轮 R35-4 端到端脚本与证据（仅作历史参照）**
   - 脚本：`scripts/e2e/macd_eth_paper_cross_check.py`（默认 `--scenario full` 需隔离栈与 `TRADEPULSE_CRYPTO_MARKETDATA_INGEST_SECRET`；`--dry-run` 可离线验证锯齿序列、模板前提与断言）。
   - 证据：`pir/2026-12-13-001-crypto-trade-lifecycle/iterations/035/evidence/e2e-final/`（6 组固定断言：金叉 BUY→FILLED→多仓；持多死叉→平多 FILLED、不自动开空、反向草稿 DRAFT；最小信号 ATR 默认止损按层级收敛 FILLED；`maxNotionalPerOrder=200` 收敛 ≤200 FILLED；同日第 3 条开仓计划后反向先平多、开仓影子 `DAILY_SIGNAL_LIMIT`；信号新鲜度 ≤300s；共 264 项断言，属于第 35 轮证据）。
   - 第 37 轮未修改该脚本，未重跑完整隔离栈 E2E（理由与干净树回归见 `iterations/037/implementation-report.md`）；如后续需要实跑，请使用独立的隔离栈端口/数据库/容器，不要触碰主栈或部署克隆，并关闭外网定时任务。
4. **本地回归基线**（第 37 轮干净树，供复核）：
   - web 全量：`node --experimental-strip-types --test tests/*.test.ts`、`./node_modules/.bin/tsc -b`；
   - Python 全量：`pytest -q -rs -p no:cacheprovider`（需要本地 PostgreSQL 的测试跳过策略见仓库既有约定）。

## 六、边界与未验证项（务必阅读）

- **F-100（交易方向约束）仍待用户裁决**：本指南不提供「只做多」能力，也不改变空仓死叉在 AUTO / AUTO_LIMITED 下自动开空的既有行为；AUTO / AUTO_LIMITED 下信号会立即尝试自动执行，被拒才留 `DRAFT`，不能靠忽略草稿规避；当前规避为 **MANUAL** 执行模式（或修改策略逻辑使其不在空仓发出死叉 `SELL`）。若后续用户裁决新增方向约束，需另行派工。
- **AC-7 仍为 UNVERIFIED**：按用户 2026-12-24 指示「AC-7 本次先不做，记录一下，等其他全部完成后再做」，本次及后续计划内轮次均不派工 AC-7；真实 Testnet/Demo 成交核对的前提（已确认环境、测试账户/资产、凭据注入方式与另行书面授权）仍全部未满足。
- **真实执行与保护开关默认关闭**：本指南不授权真实使用，不涉及真实 Deepcoin 凭据、真实下单、真实资金、测试网或任何其它外网访问；真实执行渠道行为本轮未改。
- 模拟结果（无滑点、按信号 K 线收盘价/计划入场价成交、PAPER 成交手续费恒为 0 且不从现金扣除；账户费率/默认 `0.0005` 仅用于计划估算与统计估算）偏乐观，不能替代真实交易所成交与资金核对。
