# 步骤 1（冻结基线）现状 · 第 18 轮实施者 B 盘点

日期：2026-11-27。范围：批次 `pir/2026-11-24-001-java-to-python/`，原始干净基线 `8e84954aba4c6ad494aefc87c6c8448e21fc0dfb`，HEAD `5b55a52d94e4196ab6a0e2b4eeef5d395458dbba`。本文只陈述本轮实施者实际打开并核实过的材料；未打开的文件不在此断言。

## 1. 存量核对（逐项打开核实）

### 1.1 制品可追溯性（本轮新增，`java-baseline/java-artifact.json`）

- Java 源码、POM 与 `tradepulse-bootstrap/src/main/resources`（含 V1–V28）在基线提交、HEAD、当前工作区三者间 `git diff --quiet` 均无差异（`tradepulse-bootstrap/scripts/` 有已知未提交改动，不在比较范围）。
- 从 `git archive 8e84954…` 导出源码在 /tmp 离线构建（`mvn -o -q -DskipTests package`）成功。制品 `jar_sha256=301dfece…ac31243e`、`source_tree_digest=7c09c149f6e8…97d91ab0`、`classes_digest=a01661ae70aa8b122428f30f458b278cca652508af11f09aa3250087a9f8efb9`。
- 历轮证据使用的旧制品 `tradepulse-bootstrap/target/tradepulse-bootstrap-0.1.0-SNAPSHOT.jar`（sha256 `7128551bb4e0e43ef8aa1e16e7e03c68897f6939fd4bff82b753bc720f7fa4e0`，mtime `2026-10-16T06:16:00.205969+00:00`，UTC，与 `java-artifact.json` 记录一致）的 `classes_digest` 与新建基线制品**完全相等**，两者 `BOOT-INF/classes/db/migration/` 下 28 个 SQL 也均与仓库逐字节一致。结论：**历轮 Java 行为证据与本轮基线制品类级等价**（JAR 字节不等仅来自 zip 时间戳，不影响类与迁移内容）。历史 Java 观测可视为同一行为基线的样本。

### 1.2 `iterations/005/review-report.md`（V22→V28 历史“账号、策略、订阅、PAPER 订单、跨端会话”样本）

- 评审报告第 45 行描述：在 PG16 用原 Flyway 迁至 V22，写入账号、策略及版本、订阅、PAPER 账户和订单，再迁至 V28（6 项），validate 成功；前后核对 public_id、用户归属、源码、周期、订单幂等键、数量 2.125 与价格 3.75 一致。
- 实际证据文件（全部为一次性评审运行记录文本，**没有可复跑脚本**）：
  - `005/evidence/review-local-pg16.txt`：临时集群创建、Java 注册临时账号（201）、分页绑定样本（含全角/十六进制/越界）、自选与自定义指标绑定样本、`text/plain 415`、Python 用 Java JWT /me 200、双向 refresh 轮换/重放（200/401）、改密后旧 JWT/refresh 均 401、分组 ID/名称可见性 True、pytest `370 passed, 2 skipped, 1 failed`（失败为既有 OKX 文案断言）。**未见 V22 种子注入 SQL 或逐行核对输出的存留**——V22→V28 样本核对只在评审报告正文叙述。
  - `005/evidence/flyway-validate.txt`：V28 重启 validate 通过（28 migrations OK）。
  - `005/evidence/contract-coverage.txt`：契约清单测试 2 passed，覆盖 22/100。
- 结论：005 的认证行为样本（注册/登录/refresh 轮换/改密的**Java 单端**语义）本轮已在隔离双克隆基线中以真实 HTTP 重放（认证 7 映射）；但 005 证据中的 **Java↔Python 跨端对照**（Python 用 Java JWT、Java 读 Python 写入的分组、双向改密接续）仍只有评审文本叙述、无可复跑入口，本轮未重放，属于步骤 1 仍缺的固定样本；**V22→V28 历史订单/策略/订阅固定样本同样只有文本叙述，无独立可复跑入口**。

### 1.3 `iterations/009/`（通用 Crypto 行情双端 + 聚合 + 事件 + 回滚）

- `009/evidence/run_ingest_suite.py`：**可复跑**（自包含 harness；临时 PG16、一次性角色、`Service`/`Listener`/`cleanup`，是本轮 `java-baseline` 套件复用的基座）。
- 两个成功运行记录：`run-20261125T041830Z-009eb4`（SUCCESS，30.8s）与 `run-20261125T044702Z-b26998`（SUCCESS，30.3s），含 java/python×3/strategy-runner 日志与 postgres.log。
- 覆盖：288 根 5m→1d 聚合与 `candle_updated` 通知、15m 高精度金额、stale 校正、Instant 绑定与微秒存储、纳秒决策、历史 2025-06-04 三个评审样本重放（changed=0 幂等）、未收盘拒绝（400 `VALIDATION_ERROR` + 零副作用）、触发器强制失败回滚、Compose 新旧密钥渲染、e2e 信号、错签/重放 401。

### 1.4 `iterations/015/`（通用 Crypto checkpoints 双端 parity）

- `015/evidence/run_checkpoints_suite.py`：**可复跑**（importlib 复用 009 harness）。
- 运行记录：`run-20261126T144533Z-769f12`（SUCCESS，30.2s）、`run-20261126T142539Z-ec7ef4`（SUCCESS，30.6s）；`run-20261126T144359Z-02652c` FAILED（修复前 5 项 parity 差异）；`run-20261126T142618Z-38cf7b` 与 `run-20261126T144606Z-de55e0` 为注入失败的清理/角色守卫演练（`FAILED RuntimeError: intentional failure …`，cleanup 均 `listening_after_cleanup=0`）。
- 覆盖：checkpoints 6 字段顺序、`missingBarsIn72h=864→863`、`lagSeconds=-1/界限`、19 个校验用例、错签/过期/跨路由 nonce 401、原始时间戳头探针（前导零/加号/非法文本）、BINANCE/OKX SPOT/SWAP instrumentId 对照、查询零写入。

### 1.5 `iterations/017/`（重复字段绑定修复的独立评审）

- `017/evidence/probe-duplicates-r17.py` 与 `probe-acceptance-utc.json`/`probe-acceptance-newyork.json`：独立评审者双端探针，修复后 UTC 与纽约两个时区 0 差异（第 17 轮评审 ROUND_ACCEPTED）。
- `017/evidence/` 下 7 个 `run-20261126T2*` 目录（复用 015 脚本家族，summary 首行为 `round15 EVIDENCE_DIR=…/017/…`）：`204344Z`、`204941Z`、`205234Z`、`205322Z`、`210024Z`、`210100Z` 共 6 个目录的 `checkpoints-parity.txt` 均以 `ALL PARITY CHECKS PASSED` 结束；`205402Z` 目录无该文件（中间态运行）。

### 1.6 本轮新增（`iterations/018/evidence/java-baseline/`）

- `build_java_artifact.py` + `java-artifact.json`：可追溯制品（见 1.1）。
- `run_java_baseline.py`（+ `baseline_common.py`、`scenario_auth.py`、`scenario_ingest.py`）：两份相同种子克隆上回放认证 7 映射 + 两套行情采集 4 映射，共 11 个映射，真实 HTTP + SQL + `candle_updated` LISTEN，逐映射步骤、扁平断言、脱敏样本、克隆比较、跨运行比较，退出码反映业务差异。
- `latest.json`：最近一次成功运行的指针（schema `pir18-java-baseline-latest/1`）。
- `README.md`：评审者从仓库根复跑的命令、环境条件、产物与归一化规则说明。

## 2. 步骤 1 仍需要的固定样本（按原方案步骤 1 清单对照）

已可重放（固定输入，动态凭据每次运行随机、业务时间以 `aligned` 归一）：

| 样本 | 现状 | 证据 |
| --- | --- | --- |
| 两个用户 + 历史会话（注册/登录/轮换/单注销/全端注销/改密） | 已可重放（A/B/C 三用户、种子双会话、`token_version` 0→1→2；注意 V2 迁移固定插入默认用户 `guojiawei@tradepulse.local`，`public_id=11111111-1111-1111-1111-111111111111`、bcrypt 口令哈希，任何迁移后的库都含这一行，用户数基准为 3） | 本轮 `java-baseline/latest.json` 所指运行目录的 `results.json`（映射 1–7） |
| K 线（通用 Crypto + 旧 Binance Futures 采集、检查点、幂等、拒绝、回滚、历史口径） | 已可重放（空查/写后读/写后查、错签/过期/nonce 重用/未收盘/未对齐/批内重复/坏 JSON/415、混合批次回滚、旧 GET 跨 venue 历史口径） | 本轮 `java-baseline/latest.json` 所指运行目录的 `results.json`（映射 8–11） |
| `candle_updated` 事件（成功写入 1 条、拒绝与查询 0 条） | 已可重放（独立 LISTEN 连接） | 本轮 `java-baseline/latest.json` 所指运行目录的 `notifications-*.jsonl` |
| 历轮通用行情行为（聚合、纳秒、时区、重复字段） | 已可重放 | 009/015/017 上述脚本与运行目录 |

尚缺的固定样本（步骤 1 退出条件尚不能关闭的部分）：

1. **密文**：交易所连接与 Agent 设置的 AES-GCM 密文**经业务入口**（Java `SecretCrypto`/`ExchangeConnectionController`/Agent 设置接口）的固定密文读写样本，以及与 Python `secrets_crypto.py` 的互通对照（AC-2 的历史密文归属验证）。
2. **回测**：`backtest_job_created` 事件的固定回测样本（输入行情、结果、幂等、取消）。
3. **策略/订阅/Book**：`strategy_changed` 事件、订阅执行配置、Book 融合决议的固定样本（005 的 V22 种子叙述尚无独立复跑入口）。
4. **PAPER/交易所**：`order_created` 事件、`clientOrderId` 幂等、成交/持仓/风险规则的固定样本。
5. **Agent**：LLM 替身（固定上游响应）、会话/消息/工具调用的固定样本。
6. **WS/SSE/MCP**：真实协议帧与事件样本（K 线推送帧、SSE 命名事件、MCP 两种传输的握手/列工具/调用），区分模拟会话与真实传输。
7. **内置指标与重算**：indicators 计算舍入、任务入队互斥（已有 RUNNING 任务 409）、过期回收后可再入队、心跳、取消（AC-4 后半部分）。

## 3. 下一批待办与分母

分母：**100 个唯一 HTTP 方法映射**（`evidence/api-contract-inventory.json`，SHA-256 `09c6c5db3f633b06f1363ef9813e0b3877c867dda8fe5fd2a9dfca8d952f89e4`；96 公共 + 4 内部，19 个控制器）。分组计数由清单文件推导（非手算），推导命令：

```sh
runtime/python/.venv/bin/python - <<'EOF'
import json
from collections import Counter
inv = json.load(open("pir/2026-11-24-001-java-to-python/evidence/api-contract-inventory.json"))
print(Counter(e["controller"] for e in inv["endpoints"]))
EOF
```

- **本轮已可回放（Java 单端基线）**：11 个 = AuthController 7 + CryptoIngestController 2 + BinanceFuturesIngestController 2。
- **其余 89 个**（按 Java 控制器分组，与第 18 轮派工一致）：
  - 行情/分类/自选/指标及自定义指标 **36**：CandleController 1、CnTrendController 1、SyncController 2、ImportController 1、InstrumentController 2、CategoryController 7、WatchlistController 7、IndicatorController 5、CustomIndicatorController 10；
  - 策略/订阅/Book/回测 **26**：StrategyController 8、StrategySubscriptionController 5、StrategyBookController 7、BacktestController 6；
  - PAPER/交易所 **15**：PaperController 10、ExchangeConnectionController 5；
  - Agent **12**：AgentController 12。
- **口径区分**（四个数各自独立）：
  - Python 已注册 **31/100**：仅表示 Python 路由存在（第 17/18 轮评审记录的 OpenAPI 与契约清单测试吻合）；
  - 其中做过**双端行为对照**的完整映射 **2/100**：通用 Crypto 的 `POST /candles` 与 `POST /checkpoints`（依据 015–017 轮的双端 parity 脚本与运行记录）；
  - **Java 单端可回放 11/100**：本轮基线（`java-baseline/latest.json` 指向的运行）；历轮双端脚本另覆盖通用行情行为的若干断言（009/015/017），但属于上述 2/100 的证据来源；
  - **整项发版验收 0/7**（AC-1…AC-7，第 17/18 轮评审一致记录）。
  - 旧 Binance Futures GET 的 Python 实现是步骤 1 验收后的首项候选；Java↔Python 跨端会话/改密对照仍只有评审文本、无可复跑入口（见第 2 节缺口）。
- Actuator health/info、WS、SSE、MCP 与四类事件通道不在 100 分母内，按原方案单列；本轮只覆盖 `candle_updated` 单一通道的写入/查询/拒绝语义。
