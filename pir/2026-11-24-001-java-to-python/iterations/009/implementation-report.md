# 第 9 轮实施报告 — 2026-11-24-001-java-to-python

## 1. 状态与本轮范围

| 项目 | 值 |
| --- | --- |
| 本轮状态 | **COMPLETED**（第 9 轮三个必达结果均实测通过）；批次整体仍为迁移中 |
| 任务 / 轮次 | `2026-11-24-001-java-to-python`，iteration 9 |
| 批次 | `pir/2026-11-24-001-java-to-python/`（输入：第 8 轮评审、`iterations/009/repair-prompt.md`） |
| 根 / 分支 | `.` / `codex/java-to-python-migration`；原始基线 `8e84954`，HEAD `5b55a52` |
| 覆盖 | 30/100（本轮未新增方法，仅修复同一行情入口） |
| 证据 | `iterations/009/evidence/run-20261125T041830Z-009eb4/` |

## 2. 本轮修复

### 2.1 一条安全重跑命令（P1）

- 新增 [run_ingest_suite.py](evidence/run_ingest_suite.py)：从仓库根执行
  ```bash
  runtime/python/.venv/bin/python \
    pir/2026-11-24-001-java-to-python/iterations/009/evidence/run_ingest_suite.py
  ```
  自动创建一次性 PG16 集群（随机回环端口、独立 data/socket/log）、临时角色与空库，用原 Java JAR + Flyway V1–V28 迁移一次后克隆四个隔离库；Java/Python API、LISTEN 与 runner 全部绑定本次端口/库；证据写入唯一 `run-<timestamp>-<hash>/`，正常与异常都只清理本次集群/进程/临时文件。
- 第 8 轮 `run_e2e_ingest.py`、`run_compare_java.py` 保留为历史材料，入口改为直接退出 2 并指向新脚本，防止误运行宿主清理逻辑（`historical-scripts-guard.txt`）。

### 2.2 数据库/通知结果一致（P1）

- **UTC 日线与时区**：288 根 2025-06-01 UTC 5m 在 Java、Python（UTC 会话）、Python（Asia/Shanghai 会话）均生成同一 `1d` 行（open/high/low/close 100/101/99/100，volume 288，`AGGREGATED_5M`），三者均收到 `1d` 通知；Python 桶边界先归一化 UTC。
- **成交量精度**：三根 `12345678901.123456789012345678` 聚合为 `37037036703.370370367037037034`，Java/Python SQL 完全相同；聚合在 80 位 Decimal 上下文中求和。
- **来源更正**：预置正确 OHLCV 但 `source=LEGACY` 的 15m 行，补齐 5m 后 Java/Python 均把来源更新为 `AGGREGATED_5M` 并发送 15m 事件；重复提交 `changed=0` 且无重复事件。
- **时间绑定**：整数秒 `openTime` 两端接受；无时区日期时间两端 400；`.123456789Z` 两端落库为 `.123457`，检查点/主键一致；错误消息均为 `VALIDATION_ERROR / Invalid crypto marketdata JSON`。

### 2.3 采集器与独立消费者复验（P1）

- Compose 渲染后 Settings：仅旧密钥选旧、仅新密钥选新；Python API 以旧密钥启动时合法请求 200、错签 401；新密钥服务同样通过。
- 约束失败：Java/Python 同一触发器错误均返回 **400 `VALIDATION_ERROR`**（Python 入口把服务异常映射为 Java 相同的错误体）；整批回滚，无 K 线/通知/信号；采集器按 `<500` 判为不可重试，两端分类一致。
- 独立 e2e：一次性库内真实公共 API + 受限角色 `strategy_runner` + 独立 LISTEN；成功样本产生 1 条通知与 1 条信号；新 nonce 重发 changed=0；同 nonce 重放/错签 401；强制第二根失败返回 400，无额外 K 线/事件/信号。第 8 轮链路回归保留。

## 3. 验证

| 命令/场景 | 结果 | 证据 |
| --- | --- | --- |
| 隔离 suite（单命令） | **SUCCESS**，30.8s；临时集群/角色/库/进程全部清理 | `run-20261125T041830Z-009eb4/summary.txt` |
| Java vs Python 288 根日线 | UTC/Asia 均 1d，值一致，通知存在 | 同上 |
| 高精度 15m | 两端 `37037036703.370370367037037034` | 同上 |
| 来源更正/重复提交 | `AGGREGATED_5M` + 一次事件；重发 changed=0 | 同上 |
| 时间输入/数据库精度 | int 200、naive 400、nanos `.123457` 两端一致 | 同上 |
| 约束错误 | 两端 400 `VALIDATION_ERROR`，无残留 | 同上 |
| 独立 runner | 信号 1 条；重发/重放/错签/回滚符合预期 | 同上、`strategy-runner.log` |
| 全量（真实 PG16） | **394 passed, 2 skipped, 1 failed**（既有 OKX 文案） | `pytest-full-with-pg.txt` |
| PG 专项 | **18 passed** | `pytest-pg-real.txt` |
| 公共 API 定向（含 7 个 ingest 用例） | **132 passed** | `pytest-public-api.txt` |
| `pytest -s tests/compat` | **30/100**，backlog 70 | `contract-coverage.txt` |
| Java 互操作 / systemd / Flyway | 互操作 0；verify 0；V28 up-to-date | `review-java-interop-rerun.txt`、`systemd-verify.txt`、`flyway-validate.txt` |
| 历史脚本误运行 | 均退出 2 并指向新 suite | `historical-scripts-guard.txt` |

## 4. 原始验收状态

AC-1 FAIL（30/100，React 全流程待验）；AC-2 PARTIAL；AC-3 PARTIAL（本轮行情入口目标/通知/回滚一致，其余事件与迁移守卫仍待）；AC-4 PARTIAL（5m 写入/聚合/通知已验，其它读/重算/WS 未完成）；AC-5 PARTIAL（独立 runner 信号通过）；AC-6 FAIL；AC-7 FAIL（真实 8080 切换未演练）。

## 5. 未运行、未编写与遗留

- **未运行**：完整 Maven/Testcontainers（Docker 0 镜像、registry 不可达）；PG17 Compose；真实 8080 回切；React/WS/SSE/MCP；TLS 握手（沿用评审证书样本）。
- **遗留**：第 7 轮迁移 schema 守卫、测试隔离专用库、指标/回测 UUID 空白差异、确定性双注销交错；其余 67 公共 + 3 内部方法、四类事件、历史升级与部署切换。
- 跳过 2 个 worker 冒烟（`PG_DSN` 未设）；既有 OKX 文案失败保留。

## 6. 环境与清理

- JDK 25.0.3、PostgreSQL 16.14、Docker 29.1.3（0 镜像）、Python 3.12。
- 隔离 suite 的集群、库、角色、端口、临时目录均按本次运行清理；失败试跑目录已删除，仅保留最终成功证据。宿主测试库未写入本轮样本（1 个种子用户、0 K 线/信号，无标记表），临时角色不存在。
- 未提交、未推送。

## 7. 下一步

保留本轮行情入口回归；优先完成第 7 轮遗留的迁移/隔离安全项，再继续行情读取、重算与实时协议。