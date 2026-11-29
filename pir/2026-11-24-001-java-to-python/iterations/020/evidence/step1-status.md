# 步骤 1（冻结基线）现状 · 第 20 轮第二阶段盘点

日期：2026-11-27。范围：批次 `pir/2026-11-24-001-java-to-python/`，原始干净基线 `8e84954aba4c6ad494aefc87c6c8448e21fc0dfb`。本文只陈述本轮实施者**实际打开并核实**的材料；未打开的文件不在此断言。数据来源：`index/evidence-index.start.json`（as-of 19 起点）与 `index/evidence-index.json`（as-of 20 末态），两者均由 `index/build_evidence_index.py` 从登记库派生并通过 `index/check_evidence_index.py` 独立重算校验（见 `index/index-check.txt`、`index/contract-rescan.txt`）。

## 1. 起止计数与每个数字的来源

| 数字 | 起点（as-of 19） | 末态（as-of 20） | 来源 |
| --- | --- | --- | --- |
| 总行数 | 100 | 100 | 每次构建独立重扫 19 个控制器并与冻结清单（SHA-256 `09c6c5db…f89e4`）逐条相等 |
| measured | **11** | **14** | 起点：auth 7 + ingest 4 由 `ev-019-java-baseline`（019 指针逐映射门槛）支撑，crypto 2 行另有多条 replay-dual 场景支撑。末态：11 行改由 `ev-020-java-baseline`（020 指针，双 java 克隆 74 步/克隆，645 断言全 PASS）支撑；新增 `GET /api/v1/marketdata/instruments`、`GET /api/v1/marketdata/instruments/{instrumentId}`、`GET /api/v1/marketdata/candles` 由 `ev-020-marketdata-read-java`（clone-java 上 PASS）支撑 |
| partial | **79** | **77** | instruments 与 candles GET 两行升为 measured；其余各行不变（归属成立的 java_tests 或 probe/test-run 类证据） |
| pending | **10** | **9** | `GET /api/v1/marketdata/instruments/{instrumentId}` 升为 measured；其余 9 行不变（backtests×2、agent messages、custom-indicators 列表、exchange connections/{id}、DELETE category instrument、paper stats、paper orders、strategy-books signals） |
| dual_verified | **2** | **4** | 既有 crypto candles/checkpoints（ev-008/009/015/017 系列场景支撑）保持；新增两条 instruments GET 经 `ev-020-marketdata-read-dual`（java+python 双实例逐映射门槛，`backend_diff_count=0`）。candles GET 本次仅 clone-java 回放，**不**获得双端声明（反例 `checks/check_index.py` neg16） |
| python_registered | **31** | **31** | `backlog.json` 69 + 实际 OpenAPI 独立比对；三条行情 GET 中前两条本就注册（registered），candles GET 仍在 backlog（Python 公共实现留待后续迁移） |

## 2. 逐映射去向（本轮全部变化，集合去重）

状态发生变化的只有 3 行（其余 97 行状态与双端标记不变）：

| METHOD /path | 从 → 到 | 新增证据 | 说明 |
| --- | --- | --- | --- |
| `GET /api/v1/marketdata/instruments` | partial → measured；dual 否 → 是 | `ev-020-marketdata-read-java`（java 实例门槛）、`ev-020-marketdata-read-dual`（双实例门槛） | 17 步（li01–li17）双端同输入逐步零差异；真实样本 14 个 InstrumentResponse 字段与 `PageResponse{items,page,size,total}` 逐一核对（`annotations/mappings.json` 已补机械可核对嵌套声明） |
| `GET /api/v1/marketdata/instruments/{instrumentId}` | pending → measured；dual 否 → 是 | 同上 | 5 步（de01–de05）双端零差异；InstrumentResponse 全 14 字段 + CategorySummaryResponse 全 5 字段（de01 含 SYSTEM 分类样本）核对 |
| `GET /api/v1/marketdata/candles` | partial → measured；dual 否 → 否 | `ev-020-marketdata-read-java`（仅 java） | 9 步（ca01–ca09）仅 clone-java 回放；CandleListResponse/CandleResponse 全 11 字段核对；双端声明留待 Python 公共实现迁移后 |

支撑路径改变但状态不变的 11 行（认证 7 + bf 2 + crypto 2）：

- **`ev-019-java-baseline` 降级为 `test-run`**（第 20 轮；理由：第 19 轮评审证明其判定工具在通用检查点顺序、身份必达情形、收尾通知三处放行错误输入）。末态这 11 行的实测依据改由 `ev-020-java-baseline` 提供；ev-019 的 019 指针与 replay 形态保留在条目内（`superseded_replay_form`，适用范围 as-of < 20），因此 as-of 19 起点快照仍按 019 指针重判出 11 measured——前后版本及其适用范围都在登记库条目内。
- **`ev-016-probe-checkpoints` 对 candles 的作废**（一期已记录）延续：crypto candles 行的双端声明仍由 ev-008/009/015/017 场景支撑，checkpoints 行由 ev-015/016/017 场景支撑；本轮新增的 `ev-020-java-baseline`（replay-java）为两行追加 Java 单端实测依据，不改变双端口径。
- ev-018 维持 `test-run` 降级（第 19 轮 F2/F3），只作追溯。

## 3. 本轮新证据（登记库 78 → 81 条）

| 条目 | kind | 指针/脚本 | 口径 |
| --- | --- | --- | --- |
| `ev-020-java-baseline` | replay-java | `iterations/020/evidence/java-baseline/latest.json`（`run_java_baseline.py`） | 11 映射（认证 7 + 采集 4），`require_backend_kinds: ["java"]`；identity_gate 三组令牌条件齐备、final_notifications 每克隆 2/2、clone_diff_count=0 |
| `ev-020-marketdata-read-java` | replay-java | `iterations/020/evidence/marketdata-read/latest.json`（`run_marketdata_read.py`） | 3 条行情 GET，`["java"]`；zero_write、双后端 final_notifications 为空 |
| `ev-020-marketdata-read-dual` | replay-dual | 同上 | 仅 2 条 instruments GET，`["java","python"]`；某映射须双端都 PASS 才支撑（candles 不在 covers，反例 neg16） |

指针以稳定 `latest.json` 为依据：B 的终验正式运行把任一指针推进到等价成功运行后，索引输出不变（`checks/check_index.py` pos4b 已把三个指针同时换向验证；`runs/run-…` 目录名不出现在任何序列化输出）。

## 4. 剩余待办（步骤 1 退出前）

**86 个映射尚无 Java 回放记录**（100 − 14），按控制器分组：

| 分组 | 剩余 | 说明 |
| --- | --- | --- |
| strategy（Backtest/Strategy/StrategyBook/StrategySubscription） | 26 | 含回测作业/策略版本/订阅执行/Book 融合等事件链 |
| marketdata（其余） | 23 | categories CRUD、cn-trend、import、indicators、sync、watchlists 等 |
| agent | 12 | 会话/工具/LLM 替身链路 |
| paper-exchange | 15 | 账户/连接/订单/成交持仓 |
| custom-indicator | 10 | 自定义指标 CRUD/transpile/recompute |

（019 评审记录的原分组口径为 36/26/15/12 → 本轮行情 3 项出列后，市场数据组由 26 降至 23，总余量 89 → 86；各组与原四组框选的控制器一一对应，总数以本表为准。）步骤 1 后续按原计划继续补其余 HTTP 映射、历史密文/回测种子、WS/SSE/MCP 与其余事件通道；达到退出条件后接续旧 Binance GET 的 Python 实现及双端对照。

其他口径不变：整项发版验收仍为 **0/7**（AC-1…AC-7）；`dual_verified 4/100` 只统计已登记、可重复执行且逐映射门槛 PASS 的双端对照；Actuator health/info、WS、SSE、MCP 与四类事件通道不在 100 分母内（索引 protocols 节单列）。
