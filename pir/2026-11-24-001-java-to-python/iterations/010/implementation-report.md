# 第 10 轮实施报告 — 2026-11-24-001-java-to-python

## 1. 状态与本轮范围

| 项目 | 值 |
| --- | --- |
| 本轮状态 | **COMPLETED**（两个必达项均实测通过） |
| 任务 / 轮次 | `2026-11-24-001-java-to-python`，iteration 10 |
| 批次 | `pir/2026-11-24-001-java-to-python/`（输入：第 9 轮评审、`iterations/010/repair-prompt.md`） |
| 根 / 分支 | `.` / `codex/java-to-python-migration`；基线 `8e84954`，HEAD `5b55a52` |
| 覆盖 | 30/100（本轮只修同一行情入口） |
| 证据 | 正常：`iterations/010/evidence/run-20261125T054857Z-8f32db/`；受控失败：`iterations/010/evidence/run-20261125T055001Z-67961e/` |

## 2. 修复与验证

### 2.1 纳秒时间语义（P1）

- `crypto_ingest_service` 现在保留原始 `Instant`：输入解析得到 `(epochSecond, nanos)`，对齐/收盘/批内去重/通知都使用原始时刻；只有数据库写入使用四舍五入到微秒的存储值；事件载荷使用 Java `Instant.toString` 等价格式（0/3/6/9 位小数）。
- 三个样本在 Java/Python 两端一致：
  - `2025-06-04T00:10:00.123456789Z`：均 200；SQL/检查点 `.123457Z`；原始通知 `.123456789Z`；新 nonce 重发 changed=0。
  - `2025-06-04T00:10:00.999999900Z`：均 200；SQL 进位到 `00:10:01.000000`；检查点 `00:10:01Z`；原始通知 `.999999900Z`。
  - `2025-06-04T00:09:59.999999900Z`：epochSecond 未对齐，两端均 400；无 K 线、无通知。
- 原始 LISTEN 载荷已分别保存到 `notifications-java.jsonl` / `notifications-python-utc.jsonl`，DOT/LINK 两行逐字一致。

### 2.2 复跑入口隔离（P1）

- `run_ingest_suite.py` 不再使用固定 `/tmp/pir9_sandbox_role.sql`：每次运行创建专属 `/tmp/pir10_work_<hash>/`，授权脚本、PostgreSQL 日志与所有临时文件均在其中；清理只删除本次目录。
- Java 迁移与对照进程显式 `SERVER_ADDRESS=127.0.0.1`；Python UTC/Asia 连接显式设置 `timezone`，脚本日志记录三组 `SHOW TimeZone`（Java 默认 Asia/Shanghai、Python UTC、Python Asia）。
- 正常路径与受控提前失败（`PIR10_FAIL_BEFORE_ROLE=1`，在创建沙箱角色前抛出）均在 finally 中停止进程、关闭并移除临时集群、删除工作目录；失败运行证据独立。两次运行后无残留端口/库/角色/临时目录。
- 命令（仓库根）：
  ```bash
  PIR_EVIDENCE_ROOT=$PWD/pir/2026-11-24-001-java-to-python/iterations/010/evidence \
    runtime/python/.venv/bin/python \
    pir/2026-11-24-001-java-to-python/iterations/009/evidence/run_ingest_suite.py
  # 受控失败：
  PIR10_FAIL_BEFORE_ROLE=1 PIR_EVIDENCE_ROOT=… 同上
  ```

## 3. 回归与验证

| 场景/命令 | 结果 | 证据 |
| --- | --- | --- |
| 隔离 suite 正常 | **SUCCESS**，29.6s；临时集群/端口/库/角色/进程/工作目录清理 | `run-20261125T054857Z-8f32db/summary.txt` |
| 隔离 suite 提前失败 | 退出 1，`cleanup done`；仅保留独立证据目录，系统无临时残留 | `run-20261125T055001Z-67961e/summary.txt` |
| 纳秒三样本 | 决定/SQL/检查点/原始通知逐项一致；重发 changed=0 | 同上、`notifications-*.jsonl` |
| 288 根日线（UTC/Asia） | 三组均 1d volume 288 + 1d 通知 | 正常 run summary |
| 高精度 15m | 两端 `37037036703.370370367037037034` | 正常 run summary |
| 来源更正/重复提交 | `AGGREGATED_5M` + 一次 15m 事件；重复 changed=0 | 正常 run summary |
| 约束错误 | 两端 400 `VALIDATION_ERROR`，无残留 | 正常 run summary |
| 独立受限 runner | 1 条信号；重发/重放/错签/回滚符合预期 | 正常 run summary、`strategy-runner.log` |
| 全量（真实 PG16） | **394 passed, 2 skipped, 1 failed**（既有 OKX 文案） | `pytest-full-with-pg.txt` |
| PG 专项 | **18 passed** | `pytest-pg-real.txt` |
| 定向（含 7 个 ingest 用例） | **132 passed** | `pytest-public-api.txt` |
| 契约 | **30/100**，backlog 70 | `contract-coverage.txt` |
| 互操作/systemd/Flyway/Compose | 互操作 0；verify 0；V28 up-to-date；compose 0 | 对应证据文件 |

## 4. 原始验收状态

AC-1 FAIL（30/100、React 未验）；AC-2 PARTIAL；AC-3 PARTIAL（本轮时间/通知/隔离增强）；AC-4 PARTIAL（5m 写入/聚合/通知已验，其它读与重算未完成）；AC-5 PARTIAL（独立 runner 信号通过）；AC-6 FAIL；AC-7 FAIL。

## 5. 未运行与遗留

- 未运行：完整 Maven/Testcontainers（Docker 0 镜像、registry 不可达）、PG17 Compose、真实 8080 回切、React/WS/SSE/MCP、TLS 握手。
- 遗留：第 7 轮迁移 schema 守卫、通用测试隔离、指标/回测 UUID 空白差异、确定性双注销交错；其余 67 公共 + 3 内部方法、四类事件、历史升级与部署切换。
- 跳过 2 个 worker 冒烟（`PG_DSN` 未设）；既有 OKX 文案失败保留。

## 6. 环境与清理

- JDK 25.0.3、PostgreSQL 16.14、Docker 29.1.3（0 镜像）、Python 3.12。
- 两次 suite 均只清理自身临时集群/库/角色/端口/工作目录；宿主测试库未写入本轮样本（1 个种子用户、0 K 线/信号），无临时角色或标记表。
- 未提交、未推送。

## 7. 下一步

保留本轮时间与隔离回归；按批次待办继续第 7 轮迁移/测试隔离安全项及剩余接口、事件与实时协议。