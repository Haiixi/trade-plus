# 第 8 轮实施报告 — 2026-11-24-001-java-to-python

## 1. 状态与本轮范围

| 项目 | 值 |
| --- | --- |
| 本轮状态 | **COMPLETED**（仅限第 8 轮三个必达条件）；批次整体仍为迁移中 |
| 任务 / 轮次 | `2026-11-24-001-java-to-python`，iteration 8 |
| 批次 | `pir/2026-11-24-001-java-to-python/`（输入：第 7 轮评审、`iterations/008/repair-prompt.md`） |
| 根 / 分支 | `.` / `codex/java-to-python-migration`；原始基线 `8e84954`，HEAD `5b55a52` |
| 覆盖 | 29/100 → **30/100**（新增 `POST /internal/v1/marketdata/crypto/candles`） |
| 范围 | 行情写入 → 数据库 → 提交后通知 → 独立 runner 信号；第 7 轮其余迁移/隔离/UUID 问题按提示词保留待办 |

## 2. 交付内容

### 2.1 签名行情写入（P1 必达 1）

- 新增 `POST /internal/v1/marketdata/crypto/candles`（[router_ingest.py](../../../../runtime/python/tradepulse_runtime/public_api/router_ingest.py)）：HMAC-SHA256 校验 timestamp、nonce、方法、路径与原始 body；5 分钟时钟偏移；进程内 nonce 防重放；`application/json` 限制。
- [crypto_ingest_service.py](../../../../runtime/python/tradepulse_runtime/public_api/crypto_ingest_service.py) 对齐 Java：
  - BINANCE/OKX、SPOT/SWAP 符号与 instrumentId 生成；
  - 5m 对齐、已收盘、OHLCV 精度/scale/正负与一致性校验；
  - 自动建立标的、冲突检测、幂等 UPSERT（仅数值变化返回 changed）；
  - 响应 `received/changed/unchanged/checkpoints`（72h 缺失与 lag）；
  - 提交事务内 `pg_notify('candle_updated', payload)`，回滚自动丢弃；
  - 5m→15m→1h→4h→1d 与 1d→1w/1M/1y 聚合，complete-bucket 才写入并通知。
- Java/Python 同一固定样本（BINANCE SPOT BTCUSDT 5m）对照：状态 200、`received/changed/unchanged`、checkpoint `instrumentId`/`latestOpenTime`/`missingBarsIn72h`、K 线 OHLCV 与 source `BINANCE_SPOT_REST` 全部一致；错误签名与 nonce 重放两端均 401（`java-python-ingest-compare.txt`）。

### 2.2 独立进程收到提交后行情（P1 必达 2）

- 一次性 PG16 克隆库、真实 `uvicorn` 公共入口、真实 `tradepulse-strategy-runner` 进程与独立 LISTEN 观察连接。
- runner 使用 `runtime_sandbox` 受限角色；启动后确认 LISTEN；提交前 observer 已 LISTEN；`SWEEP_INTERVAL_SEC=600` 排除定时扫描。
- 一次签名 POST：HTTP 200，`changed=1`；observer 收到 1 条 `candle_updated`，payload 为 `{"instrumentId":"BINANCE:SPOT:BTCUSDT","interval":"5m","openTime":"…"}`；runner 日志记录该事件；独立 SQL 连接看到 1 条 K 线和 1 条信号。
- 新 nonce 重发同批：`changed=0`，通知仍 1、信号仍 1；同一 nonce 重放 401（`e2e-ingest.txt`、`e2e-runner.txt`、`e2e-observer.txt`）。

### 2.3 失败不留下半笔结果（P1 必达 3）

- 错误签名 401、nonce 重放 401，均无新增 K 线/通知/信号。
- 使用一次性 BEFORE INSERT 触发器对批次第二个 bar 抛错：HTTP 500；同批第一个 bar 也回滚；无 `candle_updated`、无信号，K 线计数保持 1（`e2e-ingest.txt`）。

### 2.4 配套

- Settings/Compose 增加 `TRADEPULSE_CRYPTO_MARKETDATA_INGEST_SECRET`（兼容旧 `TRADEPULSE_BINANCE_FUTURES_INGEST_SECRET`）；Compose 透传给公共 API。
- 新增内存/HTTP 单测：签名成功、幂等、重放/错签、非法 JSON、未对齐/未收盘、三根 5m 聚合成 15m。
- 覆盖清单更新为 **30/100**（67 公共 + 3 内部待办）。

## 3. 验证

| 命令/场景 | 结果 | 证据 |
| --- | --- | --- |
| Java vs Python 同一 5m 签名样本 | 状态/响应/checkpoint/K 线/source 全部 MATCH；重放与错签均 401 | `java-python-ingest-compare.txt` |
| Python HTTP → PG → 通知 → 独立 runner | 200、1 条通知、1 条信号；重发 changed=0；nonce 重放 401 | `e2e-ingest.txt`、`e2e-runner.txt`、`e2e-observer.txt`、`e2e-api.txt` |
| 强制回滚 | 500，无 K 线/通知/信号残留 | `e2e-ingest.txt` |
| 全量（真实 PG16） | **390 passed, 2 skipped, 1 failed**；失败为既有 OKX 文案 | `pytest-full-with-pg.txt` |
| PG 专项 | **18 passed** | `pytest-pg-real.txt` |
| 公共 API 定向（含 ingest） | **128 passed** | `pytest-public-api.txt` |
| `pytest -s tests/compat` | **30/100**，backlog 70 | `contract-coverage.txt` |
| Java 互操作夹具 | 退出 0 | `review-java-interop-rerun.txt` |
| Flyway 重启 | V28、up to date、health 200 | `flyway-validate.txt` |
| Compose 渲染 | ingest secret 透传、db-config-check 依赖、目标一致 | `compose-config.txt` |
| systemd / git | verify 0；`git diff --check` 0，排除范围无变更 | `systemd-verify.txt`、`git-checks.txt` |

## 4. 原始验收状态

AC-1 FAIL（30/100，React 全流程未跑）；AC-2 PARTIAL；AC-3 PARTIAL（本轮行情写入/通知/受限 runner 链路通过；迁移 schema 守卫、测试隔离与四类事件完整证据仍待第 7 轮遗留项）；AC-4 PARTIAL（5m 写入/聚合已交付，ingest 读取/重算/WS 未完成）；AC-5 PARTIAL（信号链路已通，PAPER/Book 未验）；AC-6 FAIL；AC-7 FAIL（真实 8080 切换未演练）。

## 5. 未运行、未编写与遗留

- **未运行**：Maven/Testcontainers（Docker 0 镜像、registry 不可达）；PG17 Compose；真实 8080 停启/回切；React/WS/SSE/MCP；同一主机/端口/库名但不同 PG 实例的双实例实验；TLS 握手（沿用评审证书样本）。
- **未编写**：迁移前 schema 目标校验修复（第 7 轮 P1 遗留）、测试隔离专用库增强（第 7 轮 P1 遗留）、指标/回测 UUID 空白差异（第 7 轮 P2 遗留）、四类事务事件与历史升级完整矩阵。
- **跳过**：2 个 worker 冒烟（`PG_DSN` 未设）；PG 专项 18 项全部执行。
- **既有失败**：OKX 文案断言。

## 6. 环境与清理

- JDK 25.0.3、PostgreSQL 16.14、Docker 29.1.3（0 镜像）、Python 3.12。
- 本轮 e2e/对照使用的一次性库均已删除；临时 `runtime_sandbox` 角色在取证后删除；测试库 `tradepulse_test` 仅保留种子用户（无 K 线/信号/策略），标记表不存在。
- 未提交、未推送。

## 7. 下一步

保留本轮行情写入与通知回归；按第 7 轮遗留先修迁移 schema 守卫/测试隔离，再继续行情读取、指标重算、WS 与策略/PAPER/Agent 链路。