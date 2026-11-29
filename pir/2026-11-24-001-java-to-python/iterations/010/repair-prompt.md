Prompt status: READY

# 第 10 轮 · 完成签名行情的时间兼容与隔离验收

你是批次 `pir/2026-11-24-001-java-to-python/` 的第 10 轮实施者。任务 ID 为 `2026-11-24-001-java-to-python`，来源 PIR，无 ACP。原目标是由 Python 接管公共 8080，维持客户端、数据库、令牌和独立 worker 兼容，并在隔离环境演练回切。本轮以 `POST /internal/v1/marketdata/crypto/candles` 的一次 Java/Python 对照为交付，涉及 AC-3、AC-4 及 AC-5 的策略信号回归。

## 工作区

在当前 TradePulse 仓库根读取本地项目规则、原始 `plan.md` 和 `implementation-prompt.md`、第 9 轮提示词、实施报告、评审及证据，核对 `state.yaml`。初次领取为第 10 轮 `ITERATING / CHANGES_REQUESTED`。原始干净基线为 `8e84954aba4c6ad494aefc87c6c8448e21fc0dfb`，预期当前提交为 `5b55a52d94e4196ab6a0e2b4eeef5d395458dbba`，分支为 `codex/java-to-python-migration`。第 4–9 轮累积未提交改动按 `workspace.current_dirty_files` 核对。`.zcode/` 和 `runtime/python/tradepulse_runtime/quant/` 属已有其他工作。同轮接续时结合实施报告核对本轮改动归属。

本轮涉及 `runtime/python/tradepulse_runtime/public_api/`、`runtime/python/tests/`、本 PIR 批次的复跑入口、轮次产物和状态。原批次另外允许与迁移有关的 `runtime/python/pyproject.toml`、`runtime/python/Dockerfile`、根 Compose、`deploy/`、`tradepulse-bootstrap/scripts/create_runtime_sandbox_role.sql`、`README.md`、`docs/operations/`。Java、原始迁移 SQL、POM、现有 8091 与 worker 实现、Web/UI、其他批次和敏感配置都在修改范围外。隔离验证使用一次性凭据和数据库实例。保留历史报告、证据与用户改动，不提交或推送。

## 本轮必达

1. **一次写入在 Java 与 Python 得到相同的决定、存储值和通知。** 用 V1–V28 的两份等价新库、相同的固定 5m 签名请求及请求前已 LISTEN 的独立观察连接，验证 `2025-06-04T00:10:00.123456789Z`、`00:10:00.999999900Z`、`00:09:59.999999900Z`（同日）。第一个样本两端应接受且首次通知保留九位小数，SQL 与检查点应为 `.123457Z`。第二个样本 Java 接受，SQL 舍入至下一秒，通知保留输入纳秒。第三个样本 Java 拒绝，库内无该根行情、无通知。按 Java 行为处理输入时刻、对齐校验、同批重复时刻和 JDBC/PG 存储精度。核对 HTTP 状态/业务错误、SQL、检查点、原始通知；用新 nonce 重发成功样本，核对幂等性。证据基准为 `iterations/009/evidence/review-nanoseconds.txt`。
2. **一条命令能在同一台服务器上独立重复运行。** 修正第 9 轮 `evidence/run_ingest_suite.py` 的固定 `/tmp/pir9_sandbox_role.sql`，使正常与提前失败路径上的文件写入、清理仅作用于本次创建的资源。为 Java 迁移和对照 API 显式配置回环监听，显式设置并检查日线两组 PG 会话时区。允许复用本轮入口和已有用例，正常结果见第 9 轮 `evidence/run-20261125T044702Z-b26998/summary.txt` 和 `evidence/review-timezones.txt`。用正常运行及创建角色前的可控异常验证专属集群、端口、进程、文件和证据的归属与清理。只使用本次创建的独立资源验证。

之前已经通过的部分本轮沿用现有回归，包含 288 根 5m 的 UTC 日线、高精度成交量、历史来源更新和通知、旧/新密钥、采集器对 400 的处理、受限 runner 生成唯一信号和回滚静默。与改动无关的发版待办保留在原方案，包括 AC-1 剩余 HTTP 与 React、AC-2 历史密文、AC-3 迁移守卫/通用测试隔离/其他发布通道、AC-4 其余采集与重算、AC-5 完整交易与计算、AC-6 WS/SSE/MCP、AC-7 接管与回切。

## 报告

在 `iterations/010/implementation-report.md` 记录两个必达项的预期、实得、从仓库根开始的命令、退出码、版本、修改归属和相对证据路径。脱敏证据写入 `iterations/010/evidence/`。记录受影响的 Python 测试及 `tests/compat` 结果，说明既有失败、未验证项和偏离。可修复的缺口在同轮继续补齐，检查点写 PARTIAL 并保持 `IMPLEMENTING / IMPLEMENTING`。若仅余确实不可用的外部依赖，记录恢复条件并设 `IMPLEMENTING / BLOCKED`。两项均有实测通过证据后写 COMPLETED，设 `READY_FOR_REVIEW / IMPLEMENTING` 并交独立评审。
