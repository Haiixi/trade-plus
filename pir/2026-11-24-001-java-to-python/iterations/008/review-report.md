# 第 8 轮独立评审

**CHANGES_REQUESTED** · 2026-11-25。签名行情写入、提交后通知和独立策略进程生成信号均已复现。未通过的必达条件涉及同一采集入口的 Java 兼容性，以及在新临时库上复跑验收的交付方式。

任务 `2026-11-24-001-java-to-python`，来源 PIR。分支 `codex/java-to-python-migration`，原始基线 `8e84954aba4c6ad494aefc87c6c8448e21fc0dfb`，评审 HEAD `5b55a52d94e4196ab6a0e2b4eeef5d395458dbba`。43 个业务、部署、文档及测试路径有跨轮未提交改动，另有先前记录的未跟踪目录。相对原始基线检查 Java、历史 SQL、POM、Web/UI 及规格目录的跟踪文件，无差异。[方案](../../plan.md) · [首次派工](../../implementation-prompt.md) · [前轮评审](../007/review-report.md) · [本轮派工](repair-prompt.md) · [实施报告](implementation-report.md)

## 三项必达的独立验证

| 本轮必达结果 | 实测与判定 |
| --- | --- |
| 同一行情输入的 HTTP、检查点、K 线和聚合副作用与 Java 相符 | **FAIL**。已收盘的普通 5m 样本在两端都返回 200，5m 成交量保留 18 位小数。完整 UTC 日、历史补录、高精度聚合和部分开盘时间输入产生不同记录或事件。[双端 HTTP/SQL](evidence/review-http.txt) · [日线](evidence/review-day.txt) · [回补与精度](evidence/review-rollup.txt) |
| 提交事件被独立受限 runner 消费，可从新临时库复跑 | **业务行为 PASS，交付的复跑入口 FAIL**。独立实例中运行真实 uvicorn、观察连接及受限角色的 runner，确认 LISTEN 后发请求。HTTP 200、changed=1，信号精确匹配策略、标的、5m 开盘时刻及 runner ID。新 nonce 重发 changed=0，累计一根行情、一条事件、一条信号。审核使用专用实例及改编后的临时脚本，第 8 轮附带入口绑定宿主默认实例。[进程与 SQL 输出](evidence/review-chain.txt) |
| 失败请求及事务回滚后无部分写入 | **事务行为 PASS，错误响应兼容 FAIL**。错签和重放返回 401。强制第二根写入失败，第一根也回滚，观察者与 runner 均无额外输出。真实 Java 对相同约束错误返回 400，Python 返回 500，现有采集器由此作出不同的重试决定。[回滚与事件](evidence/review-chain.txt) · [双端错误响应](evidence/review-http.txt) |

## 需要修改

以下 Python 路径以 `runtime/python/tradepulse_runtime/public_api/` 为根。

| 等级 | 位置与影响 | 修复验收 |
| --- | --- | --- |
| P1 | 本轮 `evidence/run_e2e_ingest.py:43`、`run_compare_java.py:31` 使用固定库名、宿主 PG 默认实例及现成模板库。前者还删除集群角色，并会清空三个已归档日志。直接执行可能影响同实例的其他任务。 | 提供一条从本轮创建的临时集群、空库及 V1–V28 起步的命令，显式绑定端口、角色、输出和清理范围。历史脚本留档并清楚指向安全入口。验证正常完成与中途异常后均仅清理本次资源。 |
| P1 | `crypto_ingest_service.py:196`、`:398` 以 SQL 返回时间的本地午夜划分日桶。PG 会话时区为 Asia/Shanghai 时，288 根完整 UTC 日的输入均获 200。Java 得到一根成交量为 288 的 UTC 日线，Python 只生成至 4h，日线缺失。 | 在 UTC 计算日历边界，按相同输入对照 SQL 和通知。用数据库会话时区 UTC 与 Asia/Shanghai 对照完整日。 |
| P1 | `crypto_ingest_service.py:214` 累加成交量时按 Python 默认 Decimal 上下文舍入。相同三根 5m 生成的 15m 成交量，Java 为 `37037036703.370370367037037034`，Python 为 `37037036703.370370367037037040`。 | 聚合采用足够的精度，两个服务写入的完整十进制值应相等。 |
| P1 | `store.py:731` 的更新谓词只比较 OHLCV。历史 15m 价格、成交量正确但来源过时时，补齐缺失 5m，Java 把来源改回 `AGGREGATED_5M` 并通知 15m。Python 保留历史来源，遗漏 15m 事件。 | 区分原始 5m 与派生行情的变更语义。对照首次回补的来源和通知，以及随后重复提交的静默行为。 |
| P1 | `router_ingest.py:88` 调用在事务异常时返回通用 500。Java `CryptoIngestController.java:63` 对实测的相同约束错误返回 400 和 `VALIDATION_ERROR`。现有采集器在 `marketdata_collector/clients.py:100` 将 500 标记为可重试。 | 在该入口对照相同失败的状态码和错误体，同时维持全批回滚。覆盖采集器对响应的分类。 |
| P1 | `docker-compose.yml:74` 会把未配置的新密钥变量渲染成空字符串。`config.py:125` 因该变量存在而忽略旧变量。仅配置旧变量的采集器向此部署提交合法签名时实得 401。 | 使部署模板与配置解析在仅有旧变量时选中预期密钥，以临时新旧密钥分别通过实际 HTTP 入口验证。 |
| P2 | `crypto_ingest_service.py:349` 对开盘时间的接受范围和落库精度不同。Java 接受整数秒 `1704067200`，Python 返回 400。无时区日期时间仅 Python 接受。带 `.123456789Z` 的同一输入最终写入的小数秒分别为 `.123457` 和 `.123456`，影响时间主键及检查点。 | 对齐 Java 的 JSON 时间绑定和 PostgreSQL 可见精度，核对 HTTP、SQL、检查点及重放。 |

## 测试、范围和后续

- 在本次新建的 PG16 集群运行 V1–V28，并行对照时使用等价的隔离库、真实 Java JAR 和 Python HTTP 服务。受限 runner 及 LISTEN 观察者使用独立连接。临时实例均已关闭。集群准备和清理已经替换为本轮隔离路径，避免调用归档脚本的宿主清理逻辑。
- 项目虚拟环境执行 `python -m pytest -q -m 'not integration' -p no:cacheprovider`，372 通过、1 项既有 OKX 文案断言失败、20 项集成用例未选。另跑 `tests/test_public_api_ingest.py tests/compat` 共 5 项通过，HTTP 方法和路径登记为 **30/100**。实施者报告的 18 项通用 PG 专项本次未全量复跑。第 7 轮缺陷和已通过的历史检查沿用原记录。
- 部署核验使用 `docker compose --env-file /dev/null --profile python-api config --format json` 和合成配置。将渲染后的公共服务环境交给真实 Settings，再向带内存存储的实际路由提交签名请求。仅指定旧密钥返回 401，仅指定新密钥返回 200。此处验证的是模板及入口组合。
- 批次仍有 67 个公共和 3 个内部 HTTP 方法待迁移。AC-1 未通过，AC-2、AC-3、AC-4、AC-5 有部分独立证据。AC-6 实时协议和 AC-7 接管回切尚未通过。七项发版标准均未完整通过。PG17 容器与正式切换不属本轮派工。

第 9 轮继续验收同一个行情入口，保留已验证的独立 runner 成果。[第 9 轮修复提示词](../009/repair-prompt.md)
