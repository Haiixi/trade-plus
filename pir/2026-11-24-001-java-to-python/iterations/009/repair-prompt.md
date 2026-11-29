Prompt status: READY

# 第 9 轮 · 修复并复验同一个签名行情入口

你是任务 `2026-11-24-001-java-to-python` 的实施者。来源为 PIR，无 ACP。批次目录为仓库根的 `pir/2026-11-24-001-java-to-python/`。原目标是用 Python 接管公共 8080，维持客户端、数据、会话与 worker 兼容，最终在隔离环境演练回切。

本轮交付是让现有采集器通过 `POST /internal/v1/marketdata/crypto/candles` 写入 5m 行情，在新建 PG16 实例上与 Java 得到一致的响应、K 线、事件和重试决定，并提供一条可安全重跑的命令。对应 AC-3、AC-4 及策略信号涉及的 AC-5。第 8 轮已独立验证普通提交→通知→受限 runner 的唯一信号、新 nonce 重发、错误签名、nonce 重放及失败事务没有残留。这些样本作为本轮回归。

## 工作区

先核对适用项目规则、原始 `plan.md`、`implementation-prompt.md`、`state.yaml` 和第 8 轮提示词、实施及评审报告。初次领取应为第 9 轮 `ITERATING / CHANGES_REQUESTED`。分支 `codex/java-to-python-migration`。原始干净基线 `8e84954aba4c6ad494aefc87c6c8448e21fc0dfb`，当前预期 HEAD `5b55a52d94e4196ab6a0e2b4eeef5d395458dbba`。第 4–8 轮累积的 43 个业务、测试、部署及文档路径以状态文件的 `workspace.current_dirty_files` 核对。`.zcode/` 和 `runtime/python/tradepulse_runtime/quant/` 已有其他归属。保留未提交工作。同轮接续时核验实施报告、当前版本与记录的文件归属。

本轮主要范围是 `runtime/python/tradepulse_runtime/public_api/`、`runtime/python/tests/`、`docker-compose.yml` 和本批次。原批次还允许与此次迁移有关的 `runtime/python/pyproject.toml`、`runtime/python/Dockerfile`、`deploy/`、`tradepulse-bootstrap/scripts/create_runtime_sandbox_role.sql`、`README.md` 和 `docs/operations/`。Java、历史 SQL、POM、现存 worker/8091、Web/UI、规格草案、其他批次及真实凭据均在修改范围外。真实部署、业务库和在用端口保持原状。本任务不提交或推送。

## 本轮必须能演示的结果

1. **从新实例开始，一条命令完成对照。** 在本机可用的 JDK 25、原 Java JAR、Python 虚拟环境及 PG16 工具下，为本次创建独立集群、空库、临时角色和可用回环端口，使用原始 V1–V28。两端使用同样的种子和签名输入。实例、角色、进程、证据输出和清理都绑定本次调用。当前 `iterations/008/evidence/run_e2e_ingest.py` 与 `run_compare_java.py` 含宿主库清理逻辑，应作为历史材料保留，并在可执行入口明确指向替代实现或阻止误运行；不得原样运行。正常结束和中途失败均仅清理新建资源，再次执行不覆盖前轮证据。记录从仓库根开始的命令。
2. **同一请求的数据库与通知结果一致。** 以第 8 轮 `evidence/review-day.txt`、`review-rollup.txt`、`review-http.txt` 为样本。核对两端 HTTP、检查点、独立 SQL 及 LISTEN 输出。对 2025-06-01 UTC 日的 288 根 5m，在 UTC 和 Asia/Shanghai 会话时区均生成同一日线及通知。三根成交量均为 `12345678901.123456789012345678` 的行情必须精确得到 `37037036703.370370367037037034`。补齐历史缺失的 5m，既有 15m 若仅来源过旧，也应更正来源并发送相应事件。验证再次提交的记录数和事件数。时间输入对照整数秒 `1704067200`、不带时区的日期时间、`.123456789Z`，检查 Java 的接受范围及数据库精度。覆盖该入口原有的 5m 更新语义。
3. **用现有采集器和独立消费者复验。** 给渲染后的 Compose 公共服务分别配置临时旧密钥、临时新密钥，验证合法请求成功、错误签名拒绝。安排同批第二条写入发生与 Java 相同的事务约束错误，两端均应回滚并返回同样的业务错误，使既有采集器的重试分类相同。最后在该临时库启动实际公共 API 与受限角色的独立 runner，确认 LISTEN 就绪，核对成功样本及重发、错签、已用 nonce、回滚样本的事件和信号。第 8 轮成功输出见 `iterations/008/evidence/review-chain.txt`。

关键实现位于 `crypto_ingest_service.py`、`store.py`、`router_ingest.py`、`config.py` 和 Compose 的公共服务环境。Java 参照为 `marketdata/ingest/` 下的 `CryptoIngestController`、`CryptoIngestService` 和 `BinanceFuturesCandleRollupService`。重试分支见 `runtime/python/tradepulse_runtime/marketdata_collector/clients.py`。各处以目标版本的端到端可观察行为为准。

## 其余验收与报告

批次基准为 30/100 个 HTTP 映射。其余工作包含 AC-1 的前端与剩余 HTTP、AC-2 的完整存量密文与身份、AC-3 的部署迁移目标/测试隔离及其他通知、AC-4 的其余采集/聚合/重算、AC-5 的 PAPER/Book 与交易、AC-6 的 WS/SSE/MCP、AC-7 的接管与回切。第 7 轮的迁移 schema、通用测试隔离、UUID、注销交错继续单独追踪。此次修复只围绕已派发的行情入口。

将 `iterations/009/implementation-report.md` 和脱敏的 `iterations/009/evidence/` 写入原批次。逐项记录三个必达结果的环境、固定输入、命令、预期/实得、退出码及相对证据路径，注明历史证据、基线、文件归属、偏离与待办。运行相关回归及 `runtime/python` 下的 `.venv/bin/python -m pytest -qs tests/compat`。可修复项在本轮修复并复验，暂停时记录 PARTIAL、版本、文件归属和明确下一步，保持 `IMPLEMENTING / IMPLEMENTING`。只有剩余必达项依赖确实不可用的外部条件时记录 `IMPLEMENTING / BLOCKED` 与恢复动作。全数实测通过后保存 COMPLETED，更新为 `READY_FOR_REVIEW / IMPLEMENTING`，交独立评审。
