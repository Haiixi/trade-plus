# 第 15 轮独立评审

**CHANGES_REQUESTED**。2026-11-26 完成双端取证，2026-11-27 核对最终送审版本并归档。通用 Crypto 检查点已接入真实采集客户端，标准查询与写入流程通过。尚有两个影响返回值的兼容问题。

- **整体批次进度 0%（0/7）**。已注册 31/100 个 HTTP 映射。七项完整发版标准仍有待办。
- **第 15 轮进度 33.3%（1/3）**。路由与客户端流程通过。时间窗口与只读性一项因历史延迟计算失败，输入、签名与回归一项因输入兼容差异失败。[本轮派工](repair-prompt.md)
- **本轮执行者评分 78/100**。从 100 分起评。夏令时回拨使采集器收到错误延迟，扣 13 分。检查点请求的类型绑定和品种规范化改变状态或错误体，扣 9 分。两个问题各计一次。[独立双端观测](evidence/review-endpoints.json)

## 必修问题

**F1 · P1　同一根历史行情的延迟随数据库会话时区改变。** 用一次性 PG16 双库将同一条 BTCUSDT 行情的开盘时刻设为 `2026-11-01T06:25:00Z`，Python 会话设置为 America/New_York。两端都返回这一 UTC 开盘时间和 864 根缺失，但 Java 的 lagSeconds 落在请求时钟界内，Python 超出该界 3599–3600 秒。在签名路由的冻结时钟对照中，参考时刻为 06:40Z，Java Instant 公式得到 600，Python 返回 4200。Python 对会话本地时间加五分钟，落在回拨的重复小时内时偏移发生改变；采集器以 900 秒作为质量告警阈值。应在 UTC 绝对时间上计算五分钟收盘时刻与延迟，并保留零下限。[Python 计算](../../../../runtime/python/tradepulse_runtime/public_api/crypto_ingest_service.py#L177) · [Java 参照](../../../../tradepulse-bootstrap/src/main/java/com/tradepulse/marketdata/ingest/CryptoIngestService.java#L248) · [采集器](../../../../runtime/python/tradepulse_runtime/marketdata_collector/collector.py#L78)

**F2 · P2　检查点输入绑定和文本规范化与 Java 不一致。** 两端处理同一份已签名正文，复现下列差异。应在进入业务校验前，按 Java DTO 对检查点字段进行绑定；保留数字转字符串时的输入词法，使文本规范化与 Java 的 trim、大小写行为一致。[检查点绑定](../../../../runtime/python/tradepulse_runtime/public_api/router_ingest.py#L120) · [文本规范化](../../../../runtime/python/tradepulse_runtime/public_api/crypto_ingest_service.py#L305)

| 输入 | Java | Python |
| --- | --- | --- |
| `venue={}` 或 `productType=["SPOT"]`，其余字段有效 | 400，`Invalid crypto marketdata JSON` | 400，分别返回 venue 或 productType 枚举错误 |
| BTCUSDT 两端带不换行空格 U+00A0 | 400，非法 Binance 品种 | 200，返回 BTCUSDT |
| 原始 JSON 含 `"symbols":[1e2]` | 400，`unsupported BINANCE quote currency: 1E2` | 400，`invalid BINANCE symbol: 1E+2` |

## 本轮与批次验收

| 本轮必达结果 | 判定 | 独立证据 |
| --- | --- | --- |
| AC-1/4 路由与客户端 | PASS | 现有 TradePulseIngestClient 在两端分别完成空查 → 写入同一根已收盘 5m 行情 → 再查。items 顺序、六字段、客户端时间转换、last_quality、四种 venue/product 标识通过。100 个倒序品种均按请求顺序返回。 |
| AC-3/4 时间窗口与只读性 | FAIL | 固定 UTC 样本首尾均计入，缺 862 根、延迟 295 秒。仅窗口外历史时缺 864 且仍返回历史时间。每端独立 LISTEN 在含一次 ingest 的客户端流程中收到 1 条 candle_updated，随后的单独查询收到 0 条；品种、行情计数均维持 (1,1)。F1 的非 UTC 历史样本失败。 |
| AC-1/4 输入、签名与回归 | FAIL | 现有探针的正常与拒绝样本、错签、过期、跨路由重放、原始文本时间戳对照通过。49 项定向 pytest 通过，兼容清单为 31 已注册、69 待办。额外的普通业务输入出现 F2。 |

双端使用真实 Java jar、Python uvicorn 和两个隔离 PG16 克隆库。待测套件的 81 条检查合计全部通过；额外观测单独比较实际业务值。复跑命令为仓库根 `runtime/python/.venv/bin/python -B pir/2026-11-24-001-java-to-python/iterations/015/evidence/review-checkpoints.py`。脚本打印观测结果，判定以 JSON 中的数值和响应为准。定向命令在 `runtime/python` 执行 `.venv/bin/python -B -m pytest -q tests/test_public_api_checkpoints.py tests/test_public_api_ingest.py tests/test_pir11_suite_cleanup.py tests/compat -p no:cacheprovider`。[双端输出](evidence/review-endpoints.json) · [定向输出](evidence/review-pytest.txt)

| 批次标准 | 整项结果 | 剩余交付或证据 |
| --- | --- | --- |
| AC-1 HTTP 与前端 | FAIL | 检查点输入兼容、69 个待迁移映射和 React 全流程。 |
| AC-2 历史身份与密文 | UNVERIFIED | 双向互通及权限的完整样本。 |
| AC-3 数据库与工作进程 | UNVERIFIED | 历史升级、角色和全部事件通道。 |
| AC-4 行情与重算 | FAIL | F1、两套完整采集协议、其余聚合及重算生命周期。 |
| AC-5 交易与计算 | UNVERIFIED | 完整交易、回测、融合、指标计算。 |
| AC-6 实时协议和 Agent | UNVERIFIED | WS、SSE、MCP 和工具授权。 |
| AC-7 接管与回切 | UNVERIFIED | 8080 接管与携带新旧数据回切。 |

## 范围与核验限制

批次 `pir/2026-11-24-001-java-to-python/`，来源 PIR，评审从第 15 轮 READY_FOR_REVIEW / IMPLEMENTING 和 COMPLETED 报告接手。核对原始规则、方案、初始派工、第 14 轮评审、本轮派工及送审附件。[方案](../../plan.md) · [首轮派工](../../implementation-prompt.md) · [来源评审](../014/review-report.md) · [实施报告](implementation-report.md)

分支 `codex/java-to-python-migration`，原始干净基线 `8e84954aba4c6ad494aefc87c6c8448e21fc0dfb`，HEAD `5b55a52d94e4196ab6a0e2b4eeef5d395458dbba`。基线到 HEAD 的改动涉及 69 个文件，暂存区为空，未暂存跟踪改动 23 个。检查了本轮相关未跟踪的路由、服务、测试与证据，以及多轮累积归属。`.zcode/` 与 `runtime/python/tradepulse_runtime/quant/` 属其他工作。

复核期间，路由、测试、双端脚本出现针对原始时间戳和空体处理的同轮更新。11 月 27 日核对了下一轮提示词固定的 8 个文件摘要，并在该版本重跑定向测试，49 项全部通过。真实双端结论沿用 11 月 26 日对相同版本的独立观测。[定向测试记录](evidence/review-pytest.txt) · [独立双端观测](evidence/review-endpoints.json)

送审报告中“每端 81 项”和 `14:10Z` 引用了有误的计数口径及较早样本。实施方最终日志为 Java 38 项、Python 38 项、跨端对照 5 项，合计 81 项通过。该次写入的开盘时间为 `14:30Z`，两端查询延迟均为 565 秒。可选全量 pytest 在最后一批修改前运行，433 通过、2 跳过、1 项既有 OKX 失败。最终版本的验证范围为上述定向和双端检查。[实施方最终日志](evidence/run-20261126T144359Z-02652c/checkpoints-parity.txt) · [全量记录](evidence/pytest-full-pg16.txt)

## 下一轮

第 16 轮修复 F1 和 F2，保留本轮已通过的客户端、UTC 窗口、只读及鉴权回归。[第 16 轮修复派工](../016/repair-prompt.md)
