# PIR 2026-12-13-001 第 34 轮评审补充报告 001 · 对照「MACD 金叉买/死叉卖 · 模拟账户 · ETH」目标的复核

- 结论：**CHANGES_REQUESTED**
- `PIR-AC: {"AC-1":"PASS","AC-2":"PASS","AC-3":"PASS","AC-4":"FAIL","AC-5":"PASS","AC-6":"PASS","AC-7":"UNVERIFIED"}`
- `PIR-Inflight: []`
- `PIR-Failures: {"AC-4":"PRODUCT"}`
- 评审：A（独立评审）；日期：2026-12-24（Asia/Shanghai）；PIR 版本：2.3.0（旧批次，`pir_check.py` 返回 `{"valid": false, "legacy": true}`，按原协议人工复核）
- 性质：对第 34 轮已归档结论的**补充复核**（不改 `iterations/034/review-report.md` 的 ROUND_ACCEPTED 与 R34-1..R34-3 的 PASS），并以本报告作为第 35 轮派工的来源评审
- 复核对象：`b9cdf31cad64b2f08c633ab73513abc6c2598f56`（`git fetch origin` 后本地与远端 `refs/heads/features/261213-trend-smc-full-chain` 一致，ahead/behind 0/0；无新的送审提交）；被测 jar 为 `tradepulse-bootstrap/target/tradepulse-bootstrap-0.1.0-SNAPSHOT.jar`（sha256 前缀 `c753e1dbdedec2ea`，构建于 2026-12-24 00:40:07 +0800，晚于最后一次 Java 主代码改动 `12fee0d`）
- 评审开始时的工作区：`git status --short --untracked-files=all` 仅 1 个未提交改动 `apps/web/src/features/accounts/components/AccountCreateModal.tsx`（+18/−1，2026-12-24 08:12 由已归档的上一 PIR 会话留下）与 1 个既有未跟踪文件 `iterations/013/evidence/r13-2-indicator-ref-attempt-4.txt`；暂存区为空

## 结论

- **CHANGES_REQUESTED**。对照用户 2026-12-24 的目标——「实现 macd 默认参数的金叉买、死叉卖下单开启交易，也就是使用 macd 金叉死叉构建策略，开启模拟账户交易，应用到 eth 上」——在隔离栈上用 HEAD jar 实跑四轮后：
  - **信号层正确**：复制内置 MACD（默认 12/26/9）为自定义指标，金叉买/死叉卖策略在 `BINANCE:SWAP:ETH-USDT` 5m 上逐根 K 线发出正确的 BUY/SELL；A 用投喂的收盘价按模板公式独立复算，20 个信号的 DIF/DEA **逐位一致（误差 < 1e-9）**，且只用了事件当时的 K 线。
  - **自动执行层有两处 S1 阻断缺陷**：F-98——默认账户配置下，不自带宽止损的信号计划全部被分仓层级额度整单拒绝（计划留 DRAFT，零成交），交易级「单笔名义上限」同样只拒不收敛；F-99——每日计划上限会把本交易的反向平仓一起拦掉（实测多头在死叉后未平）。
  - 策略自带 5% 止损时，**金叉自动买入、死叉自动平多在两类模拟账户上都真实成交**（FILLED），资金记账一致；把交易的「单笔风险比例」降到 0.3% 时，不自带止损的最小信号策略同样金叉买入、死叉平多（第 4 轮）——说明目标本身可达，缺的是默认路径的正确性与可诊断性。
- **整体批次进度**：71%（5/7）。AC-1、AC-2、AC-3、AC-5、AC-6 PASS；**AC-4 FAIL**；AC-7 UNVERIFIED。剩余交付：AC-4（F-98、F-99，另带 F-101）、AC-7（外部前提不变）。
- **第 34 轮进度**：本轮交付项 R34-1..R34-3 维持 **3/3 PASS**（源码自第 34 轮送审提交后未变）；本报告不新增本轮必达项，新增发现 S1 两项（F-98、F-99）、S2 三项（F-100、F-101、F-102）。
- **执行者评分**：第 34 轮维持 **96/100**（交付物未变，不追溯扣分）。新发现来自此前未覆盖的场景（以 MACD 交叉策略、ETH 永续、默认风控参数实跑），不是第 34 轮交付的回归。
- 下一步：第 35 轮返修提示词 `iterations/035/repair-prompt.md` 已就绪（R35-1 F-98、R35-2 F-99、R35-3 F-101、R35-4 目标场景回归证据，A 预估约 240 分钟 / 170–330）。F-100（空仓死叉自动开空）需要用户裁决，未进入派工；AC-7 的真实测试环境前提与授权要求不变；真实执行与保护开关默认关闭，不授权真实使用。

## 一、复核缘起、范围与方法

- **缘起**：用户要求「review 当前批次任务改动」，并给出最终目标（见上）。该目标属于 PAPER 路径，不依赖 AC-7 的真实测试环境，而批次此前停在 `REVIEWING / BLOCKED` 只等 AC-7。
- **批次现状（只读核对）**：`state.yaml` 为 `REVIEWING / BLOCKED`、`iteration: 34`、`blocker` 仅 AC-7；第 34 轮 ROUND_ACCEPTED（96/100），F-95..F-97 关闭。现有 PAPER 全链路证据只有 `scripts/e2e/paper_lifecycle_check.py`（SMA3 单均线、仅买入、合成**现货**标的 `BINANCE:SPOT:PIRxxxxxUSDT`、144 项检查）；仓库内没有任何用交叉类指标（均线交叉或 MACD）跑完全链路并同时产生开仓与平仓的测试或脚本，PAPER 链路也从未用过 ETH。
- **代码层事实（A 亲自读码核对，行号以 `b9cdf31` 为准）**：
  - runner 没有内置 MACD；`ctx["indicator"](name)` 只解析本人 ACTIVE 自定义指标、名称大小写敏感（`runtime/python/tradepulse_runtime/strategy_runner/engine.py:162-199`、`db.py:162-189`）。不传参时用指标 `META` 的默认值合并，内置 MACD 模板默认 12/26/9（`BuiltinIndicatorTemplates.java:166-225`）。事件截断保证不读未来 K 线（`engine.py:293-314`、`db.py:65-72`）。
  - 策略输出只有 `side`（BUY/SELL）与 `strength`，其余键进 payload；没有数量、方向或开平字段（`sdk.py:11-36`）。`ctx["params"]` 恒为空（`engine.py:368,387`）。
  - SELL 统一映射为计划方向 SHORT；是平仓还是开空由运行时是否持有本交易的反向仓位决定（`SignalPlanPoller.java:352-363`、`:386-423`、`:1338-1346`）。持多时先按市价平掉本交易多仓，再留一张「等待人工确认开新仓」的 SHORT 草稿（`:811-816`）；空仓时 AUTO 直接开空。
  - 建交易只校验账户/策略/标的资产类别一致，不限制账户类目、交易所或现货/永续；自有/模拟/CRYPTO 账户可用于 ETH 永续。向导账户下拉列出全部账户（含实盘），仅冻结或授权无效者置灰（`TradeCreateModal.tsx:551-578`）。
- **本机现场（只读，未取任何凭据）**：主栈（8080/8091 与 5 个 worker）运行的是 HEAD 对应的 jar 与部署克隆的同一提交，主库 `tradepulse` 已迁到 V72；旧隔离栈（18080/55432）跑的是第 19 轮的 jar。主库 ETH 只有 `BINANCE:SWAP:ETH-USDT`（永续、ACTIVE），5m 实时入库并聚合出 15m/1h/4h/1d；只有一个币圈模拟账户「Hai」（自有/模拟/CRYPTO，2026-12-24 08:24 创建）、一个 Deepcoin 实盘账户、5 个挂在实盘账户上的 ETH 影子交易任务；没有任何 MACD 策略。证据 `evidence/review-034s1-maindb-state.txt`。
- **实跑方法**：用 `scripts/e2e/paper_lifecycle_env.sh` 的环境变量另起一套隔离栈（HEAD jar、独立 PostgreSQL 容器 `tradepulse-macd-review-pg` 于 127.0.0.1:55433、Java 18098、runtime 18099、独立 runner/engine；Flyway 迁到 72/72；关闭会访问外网的定时任务），全部经正式 HTTP API 驱动，不写数据库、不代填信号（隔离库只做过只读查询，用于取证）；K 线经签名摄入接口投递，按内置 MACD 模板公式离线设计成交替的金叉/死叉序列。受「信号须在 K 线收盘后 300 秒内才自动交易」的约束，按真实 5 分钟节奏投递。

## 二、实测结果

对象创建（四轮均通过）：注册用户；`POST /api/v1/accounts` 建「自有/模拟/CRYPTO」与「CRYPTO/模拟/BINANCE」两种账户；`GET /api/v1/custom-indicators/builtins/MACD/template`（默认参数 `fast=12, slow=26, signal=9`，建议名「MACD 副本」）→ `POST /api/v1/custom-indicators`（ACTIVE，warmup 250）；`POST /api/v1/strategies`（PYTHON，ACTIVE，transpile OK）；摄入 K 线自动创建 `BINANCE:SWAP:ETH-USDT`，向导用的 `GET /api/v1/marketdata/instruments?assetClass=CRYPTO&q=ETH` 能搜到；`POST /api/v1/trade-tasks`（5m、金额 1000、AUTO，默认 OFF）→ `/enable`（RUNNING，资金桶已建）。

### 第 1 轮：最小信号（只带 `side`/`strength`，止损走 ATR 回退）

策略源码（`__IND__` 替换为「MACD 副本」）：

```python
def on_bar(ctx):
    pts = ctx["indicator"]("__IND__")
    if not pts or len(pts) < 2:
        return None
    dif_prev = float(pts[-2]["values"]["dif"]); dea_prev = float(pts[-2]["values"]["dea"])
    dif = float(pts[-1]["values"]["dif"]); dea = float(pts[-1]["values"]["dea"])
    if dif_prev <= dea_prev and dif > dea:
        return {"side": "BUY", "strength": "0.6", "reason": "macd_golden_cross", "dif": dif, "dea": dea}
    if dif_prev >= dea_prev and dif < dea:
        return {"side": "SELL", "strength": "0.6", "reason": "macd_dead_cross", "dif": dif, "dea": dea}
    return None
```

T1 = 自有/模拟/CRYPTO 账户（03:15:48Z 开启）；T2 = CRYPTO/模拟/BINANCE 账户（03:20:48Z 开启）。

| K 线（UTC 收盘） | 收盘 | 交叉 | T1 结果 | T2 结果 |
|---|---|---|---|---|
| #1 03:20 | 3060 | 金叉 | BUY #1 → 计划 DRAFT（自动执行被拒，名义 744.67） | 未开启 |
| #2 03:25 | 2940 | 死叉 | SELL #2 → 计划 DRAFT（612.45） | SELL #3 → 计划 DRAFT |
| #3 03:30 | 3060 | 金叉 | BUY #4 → 计划 DRAFT（557.21） | BUY #5 → 计划 DRAFT |
| #4 03:35 | 2940 | 死叉 | SELL #6 → `DAILY_SIGNAL_LIMIT: 3/3`（影子 `PLAN_REJECTED`） | SELL #7 → 计划 DRAFT |
| #5 03:40 | 3060 | 无交叉 | 无信号 | 无信号 |
| #6 03:45 | 2940 | 无交叉 | 无信号 | 无信号 |

终态：两个交易均 **订单 0 / 成交 0 / 持仓 0**，现金 10000 不变，任务状态 RUNNING、`ordersCount=0`。6 张计划的计划内校验全部通过（`"allowed": true`：`RISK_TIER_MATCH 风险 1.0% / 3.0%，敞口 0.7447 倍 / 1.0 倍`、`MARGIN_CAP 占用 37.23% ≤ 上限 40.0%`、`RR_MIN`、`CASH_SUFFICIENT`、`LIQ_BUFFER`），`executionNote` 一律为「自动执行被拒：分仓额度 分仓硬顶拦截：LAYER_CAP_EXCEEDED（层级 SATELLITE 额度不足）」，影子单 reason=`AUTO_REJECTED`。计划行实测参数：`equity=1000`（即交易分配金额）、`period=SCALP`、`leverage=2`、`riskLevel=MEDIUM`、`stopSource=ATR`、`riskBudget=10.0`、`stopPct=1.34`。证据 `evidence/review-034s1-run1-*`。

第 5、6 根没有信号是因为按实际投喂序列那里没有发生交叉（A 的预热 K 线第二批 119 根因最后一根尚未收盘被接口整批拒绝，库里只有 200 根预热 K 线并留下一段空缺，使 DIF/DEA 整体下移）；A 用实际序列复算的结果与之一致（`evidence/review-034s1-run1-macd-recompute.txt`），不是系统问题。

### 第 2 轮：同一策略，信号自带 5% 止损 / 15% 止盈

T3 = 自有/模拟/CRYPTO 账户（03:53:49Z 开启）；T4 = CRYPTO/模拟/BINANCE 账户（04:05:48Z 开启，开启时空仓）。

| K 线（UTC 收盘） | 收盘 | 交叉 | T3 结果 | T4 结果 |
|---|---|---|---|---|
| #1 04:05 | 3060 | 金叉 | BUY #10 → 计划 EXECUTED → `BUY/LONG/OPEN` **FILLED** 0.06535947 ETH @ 3060（自动执行）→ 持多 | 开启中 |
| #2 04:10 | 2940 | 死叉 | SELL #13 → `SELL/LONG/CLOSE` **FILLED** @ 2940（多头平掉）；另留 SHORT 草稿「反向信号：已平旧仓，等待人工确认开新仓」 | SELL #14 → 计划 EXECUTED → `SELL/SHORT/OPEN` **FILLED** 0.06802721 @ 2940 → **持空** |
| #3 04:15 | 3060 | 金叉 | BUY #17 → 计划 EXECUTED → `BUY/LONG/OPEN` **FILLED** @ 3060（当日第 3 张计划） | BUY #18 → `BUY/SHORT/CLOSE` **FILLED** @ 3060（空头平掉）；另留 LONG 草稿 |
| #4 04:20 | 2940 | 死叉 | SELL #21 → `DAILY_SIGNAL_LIMIT: 3/3` → **多头未平**（无平仓单） | SELL #22 → 计划 EXECUTED → `SELL/SHORT/OPEN` **FILLED** @ 2940 |
| #5 04:25 | 3060 | 金叉 | BUY #25 → `DAILY_SIGNAL_LIMIT: 3/3` → 多头继续滞留 | BUY #26 → `DAILY_SIGNAL_LIMIT: 3/3` → 空头继续滞留 |

终态：T3 成交 3 笔，仍持多 0.06535947 ETH，现金 10000 → 9892.1568745（一次往返已实现 −7.8431 = 0.06535947 × −120；在持保证金 100 = 名义 200 ÷ 2）；T4 成交 3 笔，仍持空 0.06802721 ETH，现金 9891.8367361。证据 `evidence/review-034s1-run2-*`。

### 第 3 轮：最小信号 + 建交易时设「单笔名义上限」200

T5 = 自有/模拟/CRYPTO 账户，策略与第 1 轮相同（不带止损），仅 `POST /api/v1/trade-tasks` 增加 `maxNotionalPerOrder: "200"`；在第一根死叉 K 线收盘后才开启，使第一个信号是金叉。

| K 线（UTC 收盘） | 收盘 | 交叉 | T5 结果 |
|---|---|---|---|
| #1 04:35 | 2940 | 死叉 | 交易尚未开启（04:35:48Z 开启） |
| #2 04:40 | 3060 | 金叉 | BUY #35 → 计划 DRAFT：「自动执行被拒：超出 AUTO_LIMITED 单笔名义上限 200.000000000000000000」（计划止损 2935.96，即 4.05%；影子 LONG 0.08062015 ETH，名义 246.7，`AUTO_REJECTED`） |
| #3 04:45 | 2940 | 死叉 | SELL #40 → 计划 DRAFT（SHORT），同样被拒（影子名义 230.59） |

终态：订单 0 / 成交 0 / 持仓 0，现金 10000 不变，任务状态 RUNNING、`ordersCount=0`；任务日志两条「超出 AUTO_LIMITED 单笔名义上限 200.000000000000000000」（该交易此后仍处开启状态，05:00Z 的死叉又生成第三张同样被拒的计划，见 `review-034s1-plans-computed.txt`）。**结论：交易级「单笔最大名义」不会缩小计划**——计划仍按「风险预算 ÷ 止损比例」反推数量（名义 246.7 / 230.59），该上限只在自动执行阶段把超限计划整单拒绝（`PositionPlanService.java:903-909`），与分仓层级额度一样「只拒不收敛」。对照（读码，未实跑）：订阅执行配置里的 `maxNotional`（「子额度」）会经 `resolveMaxNotional` 折算成风险比例、在计划阶段与周期风险取小（`SignalPlanPoller.java:710-727`、`:932-943`）；交易级 `maxNotionalPerOrder` 没有接入这条路径。证据 `evidence/review-034s1-run3-*`。

### 第 4 轮：最小信号 + 建交易时降低交易风险比例（`riskPct: "0.3"`）

T6 = 自有/模拟/CRYPTO 账户，策略与第 1 轮相同（不带止损），仅 `POST /api/v1/trade-tasks` 增加 `riskPct: "0.3"`；创建后立即开启（04:47:46Z）。账户为新建的自有/模拟/CRYPTO 账户（名称沿用脚本里的「MACD review2 OWN」，与第 2 轮的账户不是同一个）。

| K 线（UTC 收盘） | 收盘 | 交叉 | T6 结果 |
|---|---|---|---|
| #1 04:55 | 3060 | 金叉 | BUY #46 → 计划 EXECUTED（`riskBudget=3.0`、止损 2932.5 即 4.17%、名义 72.0）→ `BUY/LONG/OPEN` **FILLED** 0.02352941 ETH @ 3060（自动执行）→ 持多 |
| #2 05:00 | 2940 | 死叉 | SELL #52 → `SELL/LONG/CLOSE` **FILLED** 0.02352941 @ 2940（多头平掉）；另留 SHORT 草稿「反向信号：已平旧仓，等待人工确认开新仓」 |

终态：成交 2 笔，持仓 0，现金 10000 → 9997.1764708（一次往返已实现 −2.8235292 = 0.02352941 × −120），任务状态 RUNNING。**结论：降低交易「单笔风险比例」在 HEAD 上可行**（A 实测）——风险预算 3.0 → 名义 72.0，低于卫星层额度 240，自动执行通过。代价是仓位只有风险预算 10 时的 30%，且用户需要预先知道额度公式；止损更窄时要降得更多（按公式推算、未实跑：5m 上真实行情的回退止损约 0.11% 时，风险比例需降到约 0.026% 以下）。证据 `evidence/review-034s1-run4-*`。

### 连接采样与外网

隔离栈运行期间（2026-12-24 11:04–13:03 +0800）用 `ss -tnpH state established` 每 2 秒对隔离栈四个进程（Java、runtime、strategy runner、execution engine）的已建立 TCP 连接采样，三段首尾重叠、覆盖四轮实跑（`evidence/review-034s1-conn-sampler.py`、`review-034s1-conn-sampler.txt`）：合计 **4009 次采样、52239 次 loopback 连接、非 loopback 0 次**。未覆盖：隔离栈启动后的最初约 60 秒（11:03:36–11:04:34）。主栈、旧隔离栈与部署克隆的进程不在采样范围内，结论只对隔离栈成立。

### 证据索引（`iterations/034/evidence/`）

| 文件 | 内容 |
|---|---|
| `review-034s1-env-up.txt` | 隔离栈拉起输出（容器、端口、PID） |
| `review-034s1-maindb-state.txt`、`review-034s1-maindb-eth-atr.txt` | 主库只读查询结果（账户/策略/交易计数与状态；ETH 各周期 ATR） |
| `review-034s1-macd-offline-design.txt`、`review-034s1-macd-recompute-scripts.py` | 离线序列设计与第 1 轮复算脚本 |
| `review-034s1-run1-macd-recompute.txt`、`review-034s1-run2-macd-recompute.txt`、`review-034s1-macd-recompute-run34.py`、`review-034s1-run34-macd-recompute.txt` | 四轮信号的独立复算输出（7 + 9 + 2 + 2 = 20 个，全部一致） |
| `review-034s1-run1-driver.py`、`review-034s1-run2-driver.py`、`review-034s1-run3-driver.py`、`review-034s1-run4-driver.py` | 四轮驱动脚本（正式 API + 签名投递 K 线） |
| `review-034s1-run1-out.txt`、`review-034s1-run2-out.txt`、`review-034s1-run3-out.txt`、`review-034s1-run4-out.txt` | 四轮原始输出 |
| `review-034s1-run1-evidence.json`、`review-034s1-run2-evidence.json`、`review-034s1-run3-evidence.json`、`review-034s1-run4-evidence.json` | 四轮结构化结果（逐根 K 线的信号/计划/订单/成交/持仓） |
| `review-034s1-java-gates.txt` | Java 日志摘录：额度拒绝、每日上限、冷却拒单、反向平仓 |
| `review-034s1-plans-computed.txt` | 隔离库 17 张信号计划的定仓字段（只读查询） |
| `review-034s1-conn-sampler.py`、`review-034s1-conn-sampler.txt` | 连接采样脚本与三段结果 |
| `review-034s1-teardown.txt` | 隔离栈回收输出与回收前后端口对比 |
| `review-034s1-web-check.txt` | `apps/web` 的 `tsc -b` 与 node 测试结果 |

## 三、发现的问题

### F-98 [S1] AUTO 信号计划在默认配置下被分仓层级额度整单拒绝，普通策略不自动成交；交易级单笔名义上限同样只拒不收敛

- 对应 AC-4（风控拒绝须有正确动作、归因与可操作诊断），类型 PRODUCT；来源：首次以默认风控参数 + ATR 回退止损的策略实跑（此前 PAPER 全链路证据使用的测试策略自带 7% 止损，恰好落在可行区间）。证据 `evidence/review-034s1-run1-*`。
- **成因**：信号计划以交易分配金额为权益、按周期档风险比例定风险预算（剥头皮 1%、短线 2%、波段 3% 再与账户上限取小），默认杠杆 2（`SignalPlanPoller.buildPlanRequest:911` 起、`SizingInput.java:58`、`PositionSizer.compute:26-60`）；`PositionSizer` 只对保证金占用上限收敛，分仓层级额度要到自动执行预检才检查（`OrderRiskEvaluator` → `AllocationCalculator.checkOpen:82-110`）。卫星层额度 = 权益 × L × u_cap × 卫星比例，默认中风险、2 倍杠杆、卫星 30% 时为权益的 **24%**（实测 240）。名义 = 权益 × 风险% ÷ 止损%：
  - 1m/5m/15m（风险 1%）：止损须在 4.17%–8% 之间才能通过（8% 为 `max_stop_pct` 默认上限）；A 实测（构造 K 线）的 ATR 回退止损为 1.34%–1.79%，真实行情下更窄，必被拒。
  - 30m/1h/4h/1d（风险 2%）：任何 ≤ 8% 的止损名义都 ≥ 权益的 25%，**默认配置下不可能自动执行**（按公式推算，A 未实跑）。
  - 1w 及以上归底仓层，但周期档默认不允许自动执行（设计 D6）。
- **按真实行情推算（未实跑）**：主库 ETH 永续最近 14 根已收盘 K 线的 ATR(14) 为 5m 2.33、15m 5.19、1h 14.40、4h 38.19、1d 87.85（价格约 1535；`evidence/review-034s1-maindb-eth-atr.txt`）。套用周期档 ATR 倍数中值（剥头皮 0.75、短线 1.25、波段 2.0）后，5m/15m/1h/4h 的回退止损约为 0.11% / 0.25% / 1.17% / 4.94%，名义远超卫星层额度 240（前三档还会先按保证金上限收敛到 800）；1d 的回退止损约 11.2%，超过 8% 上限，计划在创建阶段即以 `STOP_TOO_WIDE` 被拒。即默认配置下，不带显式止损的信号策略在 1m–1d 的任何周期上都不能自动执行。
- **影响**：用户按最自然的方式写 MACD 金叉/死叉策略并开启交易后，信号与计划都正常产生，却零成交；任务状态一直是 RUNNING、订单数 0。拒绝原因只出现在计划备注、任务日志与「影子」页签，且没有说明额度上限或该怎么调整。分配金额多少不影响结论（额度与风险预算同比例缩放）。
- **HEAD 上已有的可行绕行**（A 实测）：① 策略信号自带 4.17%–8% 的止损（第 2 轮，金叉买/死叉卖均成交）；② 建交易时把「单笔风险比例」调低（第 4 轮，`riskPct: "0.3"` 即 0.3% 时金叉买/死叉卖均成交）。**不可行**：建交易时设「单笔名义上限」（`maxNotionalPerOrder`，第 3 轮零成交）。两条可行路径都要求用户预先知道额度公式；按真实行情推算（未实跑），5m 上回退止损约 0.11% 时风险比例要降到约 0.026% 以下才能把名义压到额度内。
- **关闭条件**：见 `iterations/035/repair-prompt.md` R35-1——PAPER 渠道的信号计划在计划阶段按「层级剩余额度 / 交易 `maxNotionalPerOrder` / 订阅 `maxNotional`」三者取小收敛数量并自动执行，收敛可追溯；无法收敛时的拒绝原因可操作；REAL 渠道不变；真实 PG + 执行引擎测试与先失败后通过证据。

### F-99 [S1] 每日计划上限拦截本交易的反向平仓；待人工确认的反向草稿占用额度

- 对应 AC-4，类型 PRODUCT；来源：首次在持仓状态下触发每日上限（第 2 轮 T3 第 4 根 K 线）。证据 `evidence/review-034s1-run2-*`。
- **成因**：`SignalPlanPoller.handleSignal` 的闸门顺序是 权限 → 结构化拒单 → 冷却 → **每日上限**（`:314`）→ REAL 准入 → **反向平仓**（`:352-363`）→ 建计划。`dailySignalCapRejection`（`:436-454`）按订阅统计当日全部计划，≥3 即把信号整体丢弃，统计里包含反向信号留下的「等待人工确认开新仓」草稿（`:811-816`）。
- **实测**：金叉开多（计划 1）→ 死叉平多并留草稿（计划 2）→ 金叉开多（计划 3）→ 第二个死叉被 `DAILY_SIGNAL_LIMIT: 3/3` 拒绝，**多头未平**；下一个金叉同样被拒，持仓继续滞留，交易仍显示 RUNNING。交叉信号交替出现，MACD 在 5m/15m 上一天交叉 3 次以上很常见，短周期上「死叉卖」因此不可靠。
- **关闭条件**：R35-2——本交易持有反向持仓时平仓先于每日上限；上限只计自动开仓计划（用结构化标记区分反向草稿）；被拒的开新仓部分仍记 `PLAN_REJECTED` 影子；MANUAL/AUTO、D3 回归与 REAL 渠道不变的测试及先失败后通过证据。

### F-100 [S2 · 待用户裁决] 空仓时的反向信号在 AUTO 下自动开新仓

- 实测（第 2 轮 T4）：空仓遇到死叉 → `SELL/SHORT/OPEN` FILLED，自动开空；随后金叉把空头平掉并留下 LONG 草稿等人工确认，不自动开多。
- 对「金叉买、死叉卖」的影响：交叉信号交替出现，**开启交易后的第一个交叉决定后续整条路径**——先金叉则一直是「买→卖」，先死叉则变成「开空→平空」。策略无法表达「只做多」：信号没有方向字段，`permission` 闸门又先于反向平仓执行，用 `LONG_ONLY` 会连死叉平仓一起拦掉（`:290-298` 在 `:352` 之前）。
- 这是产品语义取舍，不是对既有验收项的违反：是否新增按交易限定方向（只做多/只做空/双向）的能力，以及权限闸门与反向平仓的先后关系，需用户裁决后另行派工。未裁决前的规避方式：使用 MANUAL 执行模式（开仓计划需人工确认；按代码反向平仓不受执行模式影响，`SignalPlanPoller.java:352-356`，A 未实跑 MANUAL），并忽略空仓死叉留下的开空草稿。

### F-101 [S2] 自有账户新建向导在 HEAD 上是死路

- 对应 AC-1 相关；来源：评审工作区未提交改动时发现，批次基线 `be19862` 即存在（提交 `7e228e5`/`53acffc`，非本批次引入）。`AccountCreateModal.tsx:276-285` 在 `category === 'OWN'` 时只渲染不可点的「模拟」卡片，`:597-603` 底部只有「取消」，界面上无法进入第 3 步。
- **工作区未提交改动的评审**（+18/−1，A 亲自读码）：第 2 步新增「上一步」（回第 1 步）与自有账户「下一步」（→ `pickMode('PAPER')` → 第 3 步），第 3 步「上一步」统一回第 2 步。行为正确，与后端「自有账户仅模拟」一致；i18n 键 `accounts_create_next` / `accounts_create_back` 已存在（`apps/web/src/shared/i18n.tsx:1285-1286`）；类型上无风险（`setStep` 入参与 `pickMode` 签名均匹配）。遗留：未提交、未补测试（`apps/web` 现有 36 个测试均为纯函数 node:test，无组件渲染夹具）、由已归档会话的子智能体在无派工的情况下直接改了源码，并在部署克隆留下一份相同副本。
- **关闭条件**：R35-3——纳入版本控制、把步骤流转抽成纯函数并补回归测试、`tsc -b` 与既有 web 测试通过。

### F-102 [S2] 没有 MACD 金叉/死叉策略模板；runner 无内置 MACD

- 对应 AC-1（可由业务入口配置）的可用性缺口，非阻断。策略页只有均线交叉、Pine、AIScript 三个示例，没有示例使用 `ctx["indicator"]`，仓库内搜不到「金叉」「死叉」。要让 `ctx["indicator"]("MACD")` 生效，必须先在指标页把内置 MACD 复制为自定义指标且名称完全一致（界面默认名「MACD 副本」）。
- 处置：列为计划内下一轮候选（模板 + runner 级测试 + 操作指南），不在第 35 轮范围。

### 附带观察（不计缺陷）

- 自动执行被拒（`AUTO_REJECTED`）与每日上限拒绝（`PLAN_REJECTED`）只体现在计划备注、任务日志和「影子」页签，交易状态保持 RUNNING；用户从交易列表看不出「已开启但不会成交」。
- PAPER 成交按信号 K 线收盘价成交、手续费记 0、无滑点，模拟结果偏乐观。
- 新建交易时，实盘账户与模拟账户在同一个下拉里混排（只按「实盘/模拟」后缀区分）。
- 冷却闸门（`reversalCooldownRejection`，`SignalPlanPoller.java:458-474`）按**账户 × 标的**取最近一张以 STOP 结算的影子单，不区分交易，代码注释写明「不依赖持仓是否真实存在」。实测：第 1、3 轮的交易从未成交，其后续信号仍以 `COOLDOWN_3_BARS: 止损后仅 N/3 根，暂停反向开仓` 拒单（12:05 的 #8/#9，12:55 的 #41/#42、#45；`evidence/review-034s1-java-gates.txt`）。该闸门与每日上限一样排在反向平仓之前（`:308` 早于 `:352`）；「持仓期间同账户同标的出现止损影子单」的场景 A 未实跑。其作用域与先后关系建议随 F-100 一并裁决，不在第 35 轮范围。

## 四、对本批次的再判定

| AC | 此前 | 本次 | 依据 |
|---|---|---|---|
| AC-1 业务对象真实关联 | PASS | PASS | 沿用第 5 轮通过及历轮回归；本次另行实测两类模拟账户、MACD 指标、策略与 ETH 永续交易均可由正式 API 创建并开启。F-101 为基线前既有死路，另案修复 |
| AC-2 收盘事件只用当时可知数据 | PASS | PASS | 沿用；本次以默认参数 MACD 独立复算 20 个信号逐位一致，进一步加强 |
| AC-3 一笔可归因的模拟成交 | PASS | PASS | 沿用第 5 轮通过；本次第 2、4 轮在 ETH 永续上复现 FILLED 开仓与平仓、现金与保证金一致 |
| AC-4 运行、停用和异常可解释 | PASS | **FAIL** | F-98（额度类拒绝使默认配置下 AUTO 计划不可执行且诊断不可操作）、F-99（每日上限拦截本交易反向平仓） |
| AC-5 实盘准入和路由一致 | PASS | PASS | 本次未触及，沿用第 27 轮通过 |
| AC-6 成交、对账与恢复 | PASS | PASS | 本次未触及，沿用第 27 轮通过 |
| AC-7 外部测试环境成交可核对 | UNVERIFIED | UNVERIFIED | 外部前提与授权要求不变；用户当前目标不依赖它 |

AC-4 的 FAIL 来自此前未覆盖的场景，不是对第 4..19 轮已验场景的推翻：人工确认、冻结、停用与恢复等既有证据仍然有效。恢复条件：R35-1 与 R35-2 经 A 独立复核通过。

## 五、待用户裁决

1. **F-100 交易方向**：是否新增按交易限定方向（只做多 / 只做空 / 双向；建议默认双向以保持既有交易行为）？这决定「金叉买、死叉卖」能否表达为严格只做多。未裁决前不派工。
2. **部署克隆现场**：`/root/workspace/projects/trade-pulse-deploy` 里的未提交弹窗改动与仍在运行的 Vite 开发服务器（5173）是否由用户自行收尾。本批不触碰。
3. **AC-7**：真实 Testnet/Demo 仍需用户提供环境、测试账户/资产、凭据注入方式与书面授权；在用户当前目标下可以继续搁置。

## 六、建议（不阻断）

- 把自动执行被拒、每日上限拒绝这类「不会成交」的原因在交易列表/详情显著位置提示，而不只是计划备注与影子页签（R35-1 已要求原因可操作，展示位置可随 F-102 的操作指南一并考虑）。
- 新建交易的账户下拉按模拟/实盘分组或加醒目标识，避免与实盘账户混选。
- 第 36 轮候选：MACD 金叉/死叉策略模板、runner 级测试与「MACD 模拟盘操作指南」（F-102）。

## 七、核验限制

- 30m/1h/4h/1d 的额度结论是按实测参数与代码公式推算，未实跑（隔离栈只有 5m 的 ETH K 线）；真实行情下的结论基于主库最近 14 根 K 线的 ATR，同样是推算。
- 四轮都使用按 MACD 公式构造的 K 线，验证的是机制与记账正确性；真实行情下的成交频率、滑点与盈亏不在本次范围。
- 第 1 轮的预热 K 线有 119 根空缺（A 的投递时序失误），已用实际序列复算核对，不影响结论。
- A 未重跑 Maven 全量与 Python 全量回归（本轮没有源码变更）；对未提交的弹窗改动，`apps/web` 的 `./node_modules/.bin/tsc -b` 退出 0（14 秒，无报错）；`node --experimental-strip-types --test tests/*.test.ts` 465 项：464 通过 / 0 失败 / 1 既有跳过，与第 26、28 轮基线一致。未跑 `vite build`、eslint 与组件渲染测试（仓库没有组件测试夹具，弹窗改动本身没有断言覆盖）。证据 `evidence/review-034s1-web-check.txt`。
- 未连接任何真实交易所/测试网、未使用真实凭据；主库只做只读查询（仅计数、状态与名称，未取任何凭据列），未在主栈创建任何对象；AC-7 保持 UNVERIFIED。
- `state.yaml` 为旧版 2.3.0，结构校验器只返回 legacy，字段变化靠人工复核（候选文件已做 YAML 解析与逐项 diff）。

## 八、并行审查分工与采纳

- **用户授权**：沿用 2026-12-23 用户原话「授权你开启子智能体审查」（记录于第 34 轮评审报告 §七；A 在已归档的上一会话首条用户消息中核对到同一句）。本批次为 `pir_version: 2.3.0`（旧协议），子智能体只做只读信息收集，结论由 A 亲自作出。
- 三个只读 Explore 子智能体均由 A 创建，不修改源码/测试/批次文档，不提交/推送；A 对支撑结论的关键事实亲自读码并实跑复核。

| 编号 | 收集范围 | 返回要点 | A 的核对与采纳 |
|---|---|---|---|
| T-01 | MACD 实现、策略脚本 API、信号→计划语义、事件时点 | 内置 MACD 默认 12/26/9、runner 只认本人自定义指标；SELL 持多先平后留草稿、空仓 AUTO 开空；无金叉/死叉模板 | A 亲自读 `engine.py`、`sdk.py`、`SignalPlanPoller.java`、`PermissionGate.java` 核对，并在第 2 轮实跑中逐项复现；采纳 |
| T-02 | 向导可选标的、建交易/开启校验、PAPER 撮合、行情管线、账户弹窗流程与后端 | 资产类别一致即可、不限制账户类目；PAPER 无 BTC/ETH 或现货/永续限制；采集器只采 5m；HEAD 弹窗自有账户是死路 | A 亲自读向导与 `TradeTaskService` 相关段落核对，并用正式 API 实测两类账户建 ETH 永续交易；采纳 |
| T-03 | 端到端证据、交叉类策略覆盖、ETH 出现位置、各轮证据与运行手册 | 唯一真实全链路证据是 SMA3 仅买入 + 合成现货；无交叉类指标的全链路开平仓证据；PAPER 链路未用过 ETH | A 亲自读 `paper_lifecycle_check.py` 与 `paper_lifecycle_env.sh`，据此设计并完成四轮实跑；采纳 |

子智能体之间、以及与 B 自验之间没有分歧；它们的返回只是线索，F-98 与 F-99 均由 A 在实跑中首次发现，不来自子智能体结论。

## 九、后台任务与子代理

| 编号 | 类型 | 目的及写入范围 | 启动时间 | 预计耗时 | 状态 | 结果核对与证据位置 |
|---|---|---|---|---|---|---|
| T-01 | 排查子智能体（Explore，只读） | MACD/策略/信号语义 | 2026-12-24 10:39 +0800 | 约 10 分钟 | 已回收 | 见 §八 |
| T-02 | 排查子智能体（Explore，只读） | ETH 标的/账户/向导/撮合/行情 | 2026-12-24 10:39 +0800 | 约 10 分钟 | 已回收 | 见 §八 |
| T-03 | 排查子智能体（Explore，只读） | 端到端证据与运行手册 | 2026-12-24 10:39 +0800 | 约 10 分钟 | 已回收 | 见 §八 |
| A-01 | 前台命令（A 亲自） | 拉起隔离栈（独立容器/端口/运行目录），写入 `/tmp/tradepulse-macd-review` | 2026-12-24 11:03 +0800 | 约 1 分钟 | 已结束 | `evidence/review-034s1-env-up.txt` |
| A-02 | 前台命令（A 亲自） | 主库只读查询并固化为证据 | 2026-12-24 11:14 +0800 | < 1 分钟 | 已结束 | `evidence/review-034s1-maindb-state.txt` |
| A-03 | 后台命令（A 亲自） | 第 1 轮驱动（6 根实时 K 线） | 2026-12-24 11:09 +0800 | 约 37 分钟 | 已回收 | `evidence/review-034s1-run1-*` |
| A-04 | 后台命令（A 亲自） | 第 2 轮驱动（5 根实时 K 线） | 2026-12-24 11:53 +0800 | 约 33 分钟 | 已回收 | `evidence/review-034s1-run2-*` |
| A-05 | 后台命令（A 亲自） | 第 3 轮驱动（3 根实时 K 线；首次因脚本元组笔误 1 秒内退出，修正后重启） | 2026-12-24 12:27 +0800 | 约 19 分钟 | 已回收 | `evidence/review-034s1-run3-*` |
| A-06 | 后台命令（A 亲自） | 隔离栈进程连接采样三段 | 2026-12-24 11:04 / 12:28 / 12:47 +0800 | 至隔离栈回收 | 已回收 | `evidence/review-034s1-conn-sampler.txt` |
| A-07 | 前台命令（A 亲自） | 离线 MACD 复算（设计序列 + 四轮 20 个信号逐个核对）、隔离库只读查询（计划定仓字段）、Java 闸门日志摘录 | 2026-12-24 11:15–13:03 +0800 | < 1 分钟/次 | 已结束 | `evidence/review-034s1-macd-*`、`review-034s1-run34-macd-recompute.txt`、`review-034s1-plans-computed.txt`、`review-034s1-java-gates.txt` |
| A-08 | 后台命令（A 亲自） | 第 4 轮驱动（2 根实时 K 线） | 2026-12-24 12:47 +0800 | 约 14 分钟 | 已回收 | `evidence/review-034s1-run4-*` |
| A-09 | 前台命令（A 亲自） | 隔离栈回收（`paper_lifecycle_env.sh down`）与回收前后端口/PID 对比 | 2026-12-24 13:03 +0800 | 约 10 秒 | 已结束 | `evidence/review-034s1-teardown.txt` |
| A-10 | 前台命令（A 亲自） | `apps/web` 的 `tsc -b`（重型命令，隔离栈回收后单独运行）与 web node 测试 | 2026-12-24 13:03–13:04 +0800 | 约 20 秒 | 已结束 | `evidence/review-034s1-web-check.txt` |

`PIR-Inflight: []`：下正式结论前，上表任务全部结束，隔离栈已回收（见 §十）。

## 十、下一步行动

- 结论 `CHANGES_REQUESTED`；AC-4 FAIL（F-98、F-99），F-101 随本轮修复，F-100 待用户裁决，F-102 留待计划内下一轮。
- 已按第 35 轮派工：`iterations/035/repair-prompt.md`（READY，R35-1..R35-4）；`plan.md` 追加「第 35 轮说明」（仅追加，已裁决结论未改）；`state.yaml` 切到 `ITERATING / CHANGES_REQUESTED`、`iteration: 35`，登记工作区未提交的弹窗改动，AC-7 的外部前提由 `blocker` 改记为 `open_questions` 与约束中的待办。
- 隔离栈回收：四轮结束后以与拉起时相同的环境变量执行 `paper_lifecycle_env.sh down`（13:03:14–13:03:17 +0800；脚本逐个核对 PID 与容器归属后停止 4 个进程、删除容器 `tradepulse-macd-review-pg`）。回收前后的端口监听对比只少了 18098/18099/55433；主栈（8080/8091/5432）、旧隔离栈（18080/18091/55432）与部署克隆的 Vite 开发服务器（5173）的进程 PID 均未变；未遗留镜像或卷。证据 `evidence/review-034s1-teardown.txt`。
- 本报告与证据由 A 提交并推送到 `features/261213-trend-smc-full-chain`；提交 SHA 与远端核对结果附在给用户的回复中。B 开工前拉取即可取得本轮派工。
