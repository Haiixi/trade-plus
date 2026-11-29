# 步骤 1 现状 · 第 21 轮（021 双端回放登记后）

日期：2026-11-28。范围：批次 `pir/2026-11-24-001-java-to-python/`。数据来源：`index/evidence-index.start.json`（as-of 20 起点，021 条目 EXCLUDED）与 `index/evidence-index.json`（as-of 21 末态），两者均由 `index/build_evidence_index.py` 从登记库派生并通过 `index/check_evidence_index.py` 独立重算校验（见 `index/index-check.txt`、`index/contract-rescan.txt`）。**python_registered / python_backlog 每次构建按当前仓库实时派生**（`backlog.json` 68 + 实际 OpenAPI 32）；因此本工具复现 as-of 19/20 时 candles GET 行注册字段为 true、汇总 32/68，与冻结 020 快照（31/69、该行 false）的唯一差异即此（`../checks/registration-rerun-row-compare.txt` 逐项留档）。

## 1. 起止计数与每个数字的来源

| 数字 | 起点（as-of 20，021 条目 EXCLUDED） | 末态（as-of 21） | 来源 |
| --- | --- | --- | --- |
| 总行数 | 100 | 100 | 每次构建独立重扫 19 个控制器并与冻结清单（SHA-256 `09c6c5db…f89e4`）逐条相等 |
| measured | **14** | **14** | auth 7 + 采集 4 由 `ev-020-java-baseline`（020 引擎指针，双 java 克隆 74 步/克隆、645 断言全 PASS）支撑；三条行情 GET 由 `ev-020-marketdata-read-java`（java 单端）+ 021 条目追加**具名场景**支撑（li01–li17、de01–de05、ca01–ca09 在两端逐步 PASS，逐映射门槛 + 具名场景双重核实）；crypto 2 行由 replay-dual 场景支撑（020 归属修复作废的 4 条 candles 声明均有其余支撑，行不变） |
| partial | **77** | **77** | 不变 |
| pending | **9** | **9** | 不变（backtests×2、agent messages、custom-indicators 列表、exchange connections/{id}、DELETE category instrument、paper stats、paper orders、strategy-books signals） |
| dual_verified | **4** | **5** | 起点：crypto candles/checkpoints（ev-008/009/015/017 场景）+ 两条 instruments GET（`ev-020-marketdata-read-dual`）。末态：**+ candles GET** 经 `ev-021-marketdata-candles-dual`（java+python 双实例逐映射门槛 + 具名场景 ca01–ca09 双端全 PASS——日线九步本次首次双端运行） |
| python_registered / backlog | **32 / 68** | **32 / 68** | `backlog.json` 68 + 实际 OpenAPI 独立比对；candles GET 已注册（公共实现落地），待办 69 → 68 |

## 2. 本轮登记（登记库 81 → 83 条）

| 条目 | kind | 指针/脚本 | 口径 |
| --- | --- | --- | --- |
| `ev-021-marketdata-candles-java` | replay-java | `iterations/021/evidence/marketdata-candles/latest.json`（`run_marketdata_candles.py`） | 三条行情 GET，`require_backend_kinds: ["java"]`；`named_scenarios` 具名声明 li01–li17 / de01–de05 / ca01–ca09，构建器对照 results `declared_required_steps` 与逐实例 PASS 断言核实（定位不到即门槛假）、校验器独立重算；`client_chain` 声明 cl01–cl03，核实结果在条目视图 `client_chain_state` 单列（两端逐步 PASS 计数、ids_equal/close/as_of 匹配、sql_unchanged、ok/reasons；不含运行目录名与令牌） |
| `ev-021-marketdata-candles-dual` | replay-dual | 同上 | 同 covers、同 named_scenarios；`require_backend_kinds: ["java","python"]`——三条 GET 须双端每实例都满足门槛才支撑 dual_verified，candles GET 由此获得双端声明 |

results 要点：schema `pir21-marketdata-candles-results/1`；`backends` 声明 clone-java(java)/clone-python(python)，各 34 声明步骤（31 服务端 + cl01–cl03 客户端链）、180 条断言全 PASS；`zero_write`（前后表计数与摘要不变）、`final_notifications` 为空、cleanup 干净；`client_chain.comparisons` 两端 `ids_equal=true`（列表选中 ID == 详情请求 ID == K 线查询 ID）、`close_matches_detail`/`as_of_matches_detail=true`、`sql_unchanged=true`。指针经等价成功运行换向后索引输出不变（`checks/check_index.py` pos4b 已把 019/020/021 四个指针同时换向验证）。

## 3. 逐行变化（本轮全部变化，集合去重）

行级 `status`/`dual_verified` 相对 as-of 20 起点**只变化 1 行**（其余 99 行不变）：

| METHOD /path | 从 → 到 | 新增证据 | 说明 |
| --- | --- | --- | --- |
| `GET /api/v1/marketdata/candles` | measured（020 起）不变；**dual 否 → 是** | `ev-021-marketdata-candles-java`、`ev-021-marketdata-candles-dual` | 9 步（ca01–ca09）双端同输入逐步零差异；两条 021 条目同时在 `annotations/mappings.json` 加入三行 evidence，candles 行 notes 写明本轮交付范围与后续批次边界（见下） |

支撑路径追加但状态/双端不变的 2 行：两条 instruments GET 的 basis 追加 021 条目的具名场景（li01–li17 / de01–de05，双端）；原有 020 支撑不变。crypto 2 行的支撑路径在 020 归属修复后已经收窄（4 条 candles 声明作废、其余支撑保持），本轮不变。

**020 归属修复的存量影响**（第 21 轮前半段，已登记在案）：`ev-015-checkpoints-suite` / `ev-016-reviewer-checkpoints` / `ev-017-probe-duplicates` / `ev-017-rerun-checkpoints-suite` 四个条目对 candles 的场景级支撑作废（`flow-write` 锚点闭包只请求 /checkpoints；candles 写藏在 `TradePulseIngestClient.ingest`，扫描范围外）；行级无影响。

**candles GET 行的交付范围与边界**（已写入 `annotations/mappings.json` 该行 notes）：本轮双端样本覆盖日线 `interval=1d` 固定样本（ca01–ca09）与客户端链；原生其他周期未经双端样本验证；派生周期（1w/1M/1y 无原生 bar）Python 返回 501；`from`/`to` 小写 `t`/`z` 形式双端不一致（Java 200 / Python 400）——均属后续批次边界，不影响本行已登记的映射契约。

## 4. 剩余待办（步骤 1 退出前）

**86 个映射尚无 Java 回放记录**（100 − 14），按控制器分组（与 020 版口径一致，市场数据组本轮未再出列）：

| 分组 | 剩余 | 说明 |
| --- | --- | --- |
| strategy（Backtest/Strategy/StrategyBook/StrategySubscription） | 26 | 含回测作业/策略版本/订阅执行/Book 融合等事件链 |
| marketdata（其余） | 23 | categories CRUD、cn-trend、import、indicators、sync、watchlists 等（020 出列的三条行情 GET 已计入 measured） |
| agent | 12 | 会话/工具/LLM 替身链路 |
| paper-exchange | 15 | 账户/连接/订单/成交持仓 |
| custom-indicator | 10 | 自定义指标 CRUD/transpile/recompute |

步骤 1 后续按原计划继续补其余 HTTP 映射、历史密文/回测种子、WS/SSE/MCP 与其余事件通道；candles GET 的派生周期与 `from`/`to` 小写 `t`/`z` 绑定差异列入后续批次。后续派工次序以 `iterations/021/plan-v2.3.md` 的 P0 表为准（旧计划“等待全部 100 项 Java 回放后再接续旧 Binance GET”的调度条件已在该计划中解除），由独立评审者 A 在评审后派发。

其他口径不变：整项发版验收仍为 0/7（AC-1…AC-7）；`dual_verified 5/100` 只统计已登记、可重复执行且逐映射门槛 PASS 的双端对照；Actuator health/info、WS、SSE、MCP 与四类事件通道不在 100 分母内（索引 protocols 节单列）。
