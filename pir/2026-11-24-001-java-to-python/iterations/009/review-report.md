# 第 9 轮独立评审

**CHANGES_REQUESTED** · 2026-11-25。上一轮发现的日线缺失、15m 成交量舍入、历史来源更正、约束错误响应和旧密钥失效均已复验通过。仍需修复行情时间过早舍入，以及验收脚本对共享临时文件的写入与删除。

任务 `2026-11-24-001-java-to-python`，来源 PIR，分支 `codex/java-to-python-migration`，原始基线 `8e84954aba4c6ad494aefc87c6c8448e21fc0dfb`，评审 HEAD `5b55a52d94e4196ab6a0e2b4eeef5d395458dbba`。工作区内有第 4–9 轮累积的未提交改动。原始基线至当前的 Java、历史 SQL、POM、Web/UI 和规格目录无跟踪文件差异。[方案](../../plan.md) · [首次派工](../../implementation-prompt.md) · [上轮评审](../008/review-report.md) · [本轮派工](repair-prompt.md) · [实施报告](implementation-report.md)

| 本轮必达 | 独立判定及依据 |
| --- | --- |
| 一条命令在专属的新 PG16 实例完成对照和清理 | **部分通过。** 在仓库根运行提交的 `run_ingest_suite.py`，为 Java 显式设置回环绑定。30.3 秒退出 0，写入新的运行目录。正常退出和迁移服务启动后受控抛出异常两种情况下，专用 PG 端口均关闭，数据目录均移除。另有一个固定文件未按调用隔离，详见下文。[正常运行](evidence/run-20261125T044702Z-b26998/summary.txt) · [异常清理](evidence/review-cleanup-failure.txt) |
| 双端 HTTP、数据库与通知一致 | **部分通过。** 完整 UTC 日的 288 根 5m 生成成交量 288 的日线及通知。高精度 15m 成交量与 Java 完全一致。历史来源更正后发出 15m 通知，重复提交静默。整数秒、缺时区和纳秒样本的常规 HTTP/SQL 检查通过。独立 LISTEN 暴露了同一纳秒样本的事件载荷差异，邻近整秒的输入还产生相反的接受决定。[运行摘要](evidence/run-20261125T044702Z-b26998/summary.txt) · [纳秒对照](evidence/review-nanoseconds.txt) |
| 现有采集器的配置、重试决定及独立 runner | **通过。** 使用实际 Compose 渲染结果、采集器客户端、FastAPI 路由和内存存储补验，单设旧或新密钥均可写入，重发 changed=0，错签返回 401，400 约束错误归为不可重试。真实 PG16 集成中两端均完整回滚，独立受限 runner 消费已提交行情，验证清理后无回滚事件或额外信号。[采集器独验](evidence/review-collector.txt) · [PG16 及进程实测](evidence/run-20261125T044702Z-b26998/summary.txt) |

## 需要修改

1. **P1 · 行情开盘时间在校验和发布事件之前损失纳秒。** `runtime/python/tradepulse_runtime/public_api/crypto_ingest_service.py:327` 先将输入舍入至数据库的微秒精度，再用于对齐检查和通知。对原派工样本 `00:10:00.123456789Z`，两端 SQL 与检查点均为 `.123457Z`，重发均无新增事件。首次 `candle_updated.openTime` 在 Java 保留 `.123456789Z`，Python 却发出 `.123457Z`。在全新等价库中，`00:10:00.999999900Z` 在 Java 返回 200、Python 返回 400，`00:09:59.999999900Z` 在 Java 返回 400、Python 返回 200 并实际写入。修复时用原始时刻执行 Java 的校验、批内去重和事件序列化，在数据库边界才应用对应的存储精度。按三个样本逐项核对 HTTP、SQL、检查点、原始事件及相同样本重发。[真实双端对照](evidence/review-nanoseconds.txt)
2. **P1 · 验收脚本清理范围跨越本次调用。** `iterations/009/evidence/run_ingest_suite.py:565` 向固定的 `/tmp/pir9_sandbox_role.sql` 写入授权脚本，`:733` 在退出时无条件尝试删除它。即使在创建该文件前就退出，执行流仍会到达删除逻辑。并行运行可能覆盖或删除另一次运行的输入。这一项通过直接核对代码确认。修复时直接读取仓库脚本或使用独占临时目录，按本次资源归属进行清理，并在脚本内为 Java 的迁移及对照进程显式配置回环监听。用正常和受控提前失败两条路径验证，证据写入不同目录。[清理入口](evidence/run_ingest_suite.py)

## 验证范围和批次进度

- 按上轮原样补回一根缺失的 5m 行情，Java 与 Python 均更正历史来源，并分别发布一条 5m 和一条 15m 通知。再次提交得到 changed=0，无额外事件。[历史数据回补](evidence/review-history.txt)
- 提交脚本中标为 `python-utc` 的连接继承数据库默认时区。本机新建 PG16 的默认值实测为 `Asia/Shanghai`。评审另在匹配连接上用 `SHOW TimeZone` 确认 UTC 和 Asia/Shanghai，向两套实际 Python 服务及 Java 再次发送同一批 288 根行情。三组均生成相同 UTC 日线和原始通知。建议将已验证的时区条件写回复跑入口。[显式时区对照](evidence/review-timezones.txt)
- 仓库根执行 `runtime/python/.venv/bin/python pir/2026-11-24-001-java-to-python/iterations/009/evidence/run_ingest_suite.py`。独立复跑补设 `SERVER_ADDRESS=127.0.0.1`，脚本自身仅显式设置 Java 端口。使用本次创建的 PG16 实例和 Java/Flyway V1–V28。额外时间样本亦在两份新建的 V28 库上发送真实签名 HTTP，每次请求前建立独立 LISTEN。
- 在项目虚拟环境运行 `pytest -qs tests/test_public_api_ingest.py tests/compat`，9 项通过，登记 30/100 个 HTTP 映射。非集成套件 376 项通过，1 项既有 OKX 错误文案断言失败，20 项集成用例未选。本轮独立运行了上述隔离集成入口，通用 PG 专项 18 项沿用实施报告。
- 其余 67 个公共、3 个内部方法及发版级验收继续跟踪。AC-2 至 AC-5 有部分证据。AC-1 全部接口与前端、AC-6 实时与 Agent、AC-7 接管回切仍未通过，完整通过为 0/7。PG17 容器及正式切换未在本次复核。[第 10 轮派工](../010/repair-prompt.md)
