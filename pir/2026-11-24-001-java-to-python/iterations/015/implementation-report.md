# 实施报告

## 状态
COMPLETED

## 摘要

第 15 轮计划内交付：在 Python 公共应用实现 `POST /internal/v1/marketdata/crypto/checkpoints`，并用现有 `TradePulseIngestClient` 在隔离的 Java 与 Python 两端完成「查空检查点 → 写入同一根合法已收盘 5m 行情 → 再查」的双端对照。服务层新增公开 `checkpoints` 方法（校验顺序与错误消息对照 Java `CryptoIngestService.checkpoints`），路由层新增 `/checkpoints`（复用与 `/candles` 相同的 `_verify` 签名校验、`_used_nonces` 共享 nonce、415/400 错误映射）。查询只读：不建品种、不写行情、不发通知、无事务。契约清单把该映射移出 backlog：已注册 30→31、待办 70→69、总计 100。

按派工要求，对奇怪输入（symbols 非数组、元素类型、空请求体、非 JSON、Content-Type 错误/缺失）先以真实 Java 探针取证再对齐：第一轮探针发现三处必须对齐的行为，第二轮执行验收又发现三处不一致（时间戳头原始文本签名、JSON `null` 请求体、空请求体判断先于签名校验），均在本轮修复并复验。最终版源码上双端 26 组校验探针 + 6 组原始文本时间戳探针 + 4 组签名探针全部一致（81 项断言全 PASS）。

## 工作区与基线
- 任务 ID 和相对批次路径：`2026-11-24-001-java-to-python`，`pir/2026-11-24-001-java-to-python/`
- 本地任务根目录：`/root/workspace/projects/trade-pulse`
- 提示词基线版本：`8e84954aba4c6ad494aefc87c6c8448e21fc0dfb`（分支 `codex/java-to-python-migration`）
- 当前版本：`5b55a52d94e4196ab6a0e2b4eeef5d395458dbba`（未提交、未推送；开工与收工 HEAD 一致）
- 已有未提交文件：第 4–14 轮累积（见 `state.yaml` `workspace.current_dirty_files`，开工核对六文件 SHA-256 全部一致，暂存区为空）
- 本任务负责的修改文件：见下表
- 生成的 PIR 文档：`iterations/015/implementation-report.md`（本文件）、`iterations/015/evidence/`（对照脚本、回归脚本与运行记录）

## 修改文件
| 相对路径 | 修改归属及内容 | 未提交文件 SHA-256 或 DELETED |
|---|---|---|
| `runtime/python/tradepulse_runtime/public_api/crypto_ingest_service.py` | 本轮：新增公开 `checkpoints(request)`（venue→productType→symbols 数量 1..100→逐个品种→规范化后重复的校验顺序与消息对照 Java）；新增 `_now()` 时钟接缝，`_checkpoints` 改用之（每次计算仍只读一次钟，ingest `_clock_ns` 语义未动） | `262913935b61faad9b75a44abf21b2dcabe17b12a775887671e57a91ba4979c9` |
| `runtime/python/tradepulse_runtime/public_api/router_ingest.py` | 本轮：新增 `POST /checkpoints` 路由（Content-Type 415 → 空体 Spring 默认 400（先于签名校验） → `_verify` → JSON 解析/绑定 400（JSON `null` 体交服务层） → 服务调用，`ApiError` 透传、其余异常包装为 400 `Invalid crypto marketdata JSON`）；新增 `_bindable_symbols` 模拟 Jackson `List<String>` 绑定；`_verify` 规范化串改用时间戳头原始文本（Java `Long.parseLong` 语义、时间窗检查不变），两路由共同生效 | `e74314ec5ed34e733ef86215796da11736ef206faff94427a842d544d9073606` |
| `runtime/python/tests/test_public_api_checkpoints.py` | 本轮新增：11 个用例（空查询只读与 864/-1、ingest 后 863/lag、四组 venue/product 标识、校验顺序与消息、不可读/错类型/null/空体三签名情形、symbols 错型与元素强转、原始文本时间戳两路由、固定时钟窗口边界 862/295、窗口外历史、签名/过期/跨路由 nonce 重放） | `6d013188b13b35509b3ce10545aa8f5bfa2a24710cadcdb0dcebab57b6ec8aaa` |
| `runtime/python/tests/compat/backlog.json` | 本轮：移除 `["POST", "/internal/v1/marketdata/crypto/checkpoints"]`（70→69 项） | `35bdcab09c216e57d9c1fc883de75988404cf73a9b58b799f8d9469e4aee9db9` |
| `runtime/python/tests/compat/test_contract_coverage.py` | 本轮：`IMPLEMENTED` 增加 `("POST", "/internal/v1/marketdata/crypto/checkpoints")`（30→31 项） | `f5f966a764be98e2bba0780ba6e685bd10a09690f76cf67bb9cbad07e0d3860a` |
| `pir/2026-11-24-001-java-to-python/iterations/015/evidence/run_checkpoints_suite.py` | 本轮新增：自包含双端对照脚本（importlib 复用第 9 轮套件的资源/清理，真实 `TradePulseIngestClient` + 26 组校验探针 + 4 组签名探针 + 6 组原始文本时间戳探针） | `e1ba31d6a753ee6aa0994a94510e04b909bbe0de4cd9921dc813e020ef4d33cc` |
| `pir/2026-11-24-001-java-to-python/iterations/015/evidence/full-regression.sh` | 本轮新增：可选的一次性 PG16 全量 pytest 入口（第 13 轮脚本的同型副本，输出全部落在本轮证据目录） | `59bb4d44966d4e8ff98478f7c94c2a119086713d5e1312ea3e5cb70003c2c3d0` |
| `pir/2026-11-24-001-java-to-python/iterations/015/implementation-report.md` | 本轮新增：本文件 | 见收工时 `state.yaml` 同步记录 |
| `pir/2026-11-24-001-java-to-python/state.yaml` | 本轮：仅更新 `phase`、`status`、`next_action`、`workspace.current_dirty_files`（补 `?? runtime/python/tests/test_public_api_checkpoints.py`）与 `artifacts.implementation_report` | 收工时重新计算 |

本轮未改动：`tradepulse-bootstrap/src/`、POM、迁移 SQL、`marketdata_collector/`（客户端只使用）、`public_api/` 其他文件、`apps/web/`、`ui/`、`docs/superpowers/`、其他批次、此前各轮报告与证据（含 `iterations/009/evidence/run_ingest_suite.py`、`tests/test_pir11_suite_cleanup.py`）、`.zcode/`、`runtime/python/tradepulse_runtime/quant/`。第 4–14 轮未提交改动全部保留。

## 关键决策

- **奇怪输入不靠猜，先跑真实 Java 探针。** 双端对照脚本对全部输入同时打 Java 与 Python（`run-20261126T142047Z-dd9383/checkpoints-parity.txt` 为首轮探针发现记录，`run-20261126T144359Z-02652c/checkpoints-parity.txt` 为最终版源码上的通过记录）。探针事实：
  1. **空请求体**：Java 因 Spring `@RequestBody` 必填校验在进入控制器前拒绝，返回 Spring 默认错误体 `{"status":400,"error":"Bad Request",...}`，而非 JSON 错误契约。Python 路由对零长度请求体改为抛 `StarletteHTTPException(400, "Bad Request")`（渲染为同型默认错误体）。注意：Python `/candles` 对空体当前仍返回 400 `VALIDATION_ERROR`，与 Java 存在同类差异，但 `/candles` 属既有行为、不在本轮改动范围，已列入「未解决问题」。
  2. **`symbols` 为字符串/对象/数字**：Java Jackson 绑定 `List<String>` 失败 → 400 `Invalid crypto marketdata JSON`（此前 Python 会在服务层报 `symbols must contain between 1 and 100 items`）。路由新增 `_bindable_symbols`：`symbols` 存在且不是数组（或元素含结构化值）时报绑定失败。
  3. **标量元素强转**：Java 把 `[123]`、`[true]` 强转为 `"123"`、`"TRUE"` 后进入服务层（400 `unsupported BINANCE quote currency: 123` / `TRUE`）；`[null]` 得 `invalid BINANCE symbol: `。Python `_normalize` 行为一致，无需改动；新增测试固化。
  4. 其余探针开工前已一致：bad venue/product、空/缺失/超长 symbols、规范化重复、非法品种、`{}`、非对象 JSON 体（数组/字符串/数字）、非 JSON、错误与缺失 Content-Type（415，Java 与 Python 均为默认错误体）。
- **只读性**：服务方法不开事务、不调 `ensure_instrument`/`upsert_candle`/`_notify`；两端的品种数/行情数在检查点查询前后保持不变（对照脚本在查询前后 `SELECT count(*)` 断言）。
- **时钟接缝**：`_checkpoints` 由直接 `datetime.now(timezone.utc)` 改为模块级 `_now()`，一次计算一次读钟，语义不变；ingest 的 `_clock_ns` 与既有测试未动。固定时钟测试分别冻结 `_clock_ns`（ingest 收盘校验）与 `_now`（检查点窗口）。
- **nonce 共用**：`/checkpoints` 直接复用 `router_ingest._verify` 与模块级 `_used_nonces`，两个路由天然共享 nonce 存储与 300 秒过期语义（对应 Java 两路由共用同一 authenticator 实例）。
- **执行验收第二轮修复（三处与真实 Java 的不一致）**：
  1. **签名使用时间戳头原始文本**：Java `String.join("\n", timestampHeader, nonce, ...)` 用头的原始文本（`Long.parseLong` 接受前导零和正号）；原 `_verify` 先解析成整数再用 `str(timestamp)` 参与规范化串。修复为规范化串改用 `timestamp_header` 原文，时间窗检查仍走 `parse_java_long`。`_verify` 由两个路由共用，`/candles` 一并对齐（规范化十进制文本的既有客户端行为不变，`signed_headers` 产物相同）。
  2. **JSON `null` 请求体交服务层**：Java Jackson 把体 `null` 绑定为 null 对象并交给 `checkpoints(null)`，返回 400 `venue must be BINANCE or OKX`。路由的不可读判断改为仅作用于「非对象且非 null」的体；`/candles` 在此场景两端本就一致，未改。
  3. **空请求体判断先于签名校验**：Spring 在进入控制器（及签名校验）之前拒绝缺失请求体，与凭证无关。`/checkpoints` 的零长度体判断移到 `_verify` 之前，三种凭证情形（正确/错签/过期）均为 400 默认错误体，与 Java 实测一致。
- **对照脚本**：`importlib` 加载 `iterations/009/evidence/run_ingest_suite.py`（加载前 `PIR_EVIDENCE_ROOT` 指向本轮 evidence），复用其 `Resources`、`acquire_workspace`、`Service`、`start_python_api`、`wait_health`、`cleanup`、`query`、`su`；临时 PG16 集群随机回环端口、一次性角色 `pir_test`、Java 显式 `SERVER_ADDRESS=127.0.0.1`；真实 jar/Flyway 迁移基线库后克隆双库。对照脚本先跑只读探针再写入，探针体保持不可写（nonce 燃烧请求用坏 JSON 体、原始文本时间戳的 `/candles` 探针用未来未收盘 K 线证明验证通过且不落库），最终双端品种/行情计数 (1,1)。

## 本轮必达结果自验

| 本轮必达项 / 批次 AC | 验证入口、输入与命令 | 预期与实测结果 | 判定 | 证据位置 |
|---|---|---|---|---|
| AC-1/4 路由与客户端 | 仓库根：`runtime/python/.venv/bin/python -B pir/2026-11-24-001-java-to-python/iterations/015/evidence/run_checkpoints_suite.py`（临时 PG16 + Java jar + Python uvicorn，各随机回环端口）。真实 `TradePulseIngestClient` 对每端执行：查空（BTCUSDT/SOLUSDT）→ `client.ingest` 同一根已收盘 5m 行情（2026-11-26T14:10:00Z）→ 再查 | 每端 81 项断言全 PASS，退出 0。空查：双方 JSON 逐键序相等（items 顺序=请求顺序、六字段、latestOpenTime=null、missing=864、lag=-1）；客户端转换 `{'BTCUSDT': None, 'SOLUSDT': None}`、`last_quality` 各 864/-1。再查：双方 latestOpenTime=`2026-11-26T14:10:00Z`、missing=863、lag 落在各自请求前后读时界；客户端转出对应 datetime、quality 863/正 lag。四组标识 BINANCE SPOT/SWAP、OKX SPOT/SWAP 的 instrumentId 逐字相等 | PASS | `iterations/015/evidence/run-20261126T144359Z-02652c/checkpoints-parity.txt`（81 PASS / 0 FAIL）、`summary.txt`、`java-api.log`、`python-api.log` |
| AC-3/4 时间窗口与只读性 | 单测（`runtime/python` 下 `.venv/bin/python -B -m pytest -q tests/test_public_api_checkpoints.py -p no:cacheprovider`）：固定 `_clock_ns`=2026-11-26T09:14:55Z ingest 首尾两根、固定 `_now` 同刻查询。窗口 [11-23 09:10Z, 11-26 09:05Z] 含首尾；仅首尾各一条时缺 862、latest=右端、lag=295；窗口外旧 bar（11-23 09:05）latest 仍返回、缺 864；查询前后 store 行数/事件数断言。双端只读计数见对照脚本 | 单测 11 项全 PASS：862/295/864 与窗口端点含入精确命中；空查询不建品种（`store.instruments == []`）。双端：空状态计数 (0,0)、全程查询后 (1,1)、查询不产生事件 | PASS | `evidence/pytest-checkpoints-ingest-compat.txt`；`run-20261126T144359Z-02652c/checkpoints-parity.txt`（final read-only counts） |
| AC-1/4 输入、签名和回归 | 对照脚本 26 组校验探针（bad venue/product、空/缺失/超长 symbols、规范化重复、非法品种、`{}`、元素 null/123/true/对象、symbols 字符串/对象、体 数组/字符串/数字/null、空体、坏 JSON、空体错签、空体过期、错/缺 Content-Type）+ 4 组签名探针（错签、过期、跨路由 nonce 重放两方向）+ 6 组原始文本时间戳探针（前导零/正号 × `/checkpoints` 200 与 `/candles` 未收盘 400、非法文本 401 两路由）。单测覆盖同一矩阵。定向回归：`runtime/python` 下 `.venv/bin/python -B -m pytest -q tests/test_public_api_checkpoints.py tests/test_public_api_ingest.py tests/test_pir11_suite_cleanup.py tests/compat -p no:cacheprovider` | 最终源码上 `parity validation-probes`、`parity auth-probes`、`parity raw-timestamp-probes` 均 PASS（双端归一化逐项相等）。null 体双端 `(400, VALIDATION_ERROR, venue must be BINANCE or OKX)`；空体三签名情形双端均 `(400, <default>, Bad Request)`；前导零/正号双端 `/checkpoints` 200、`/candles` 400 `not a closed 5m candle`、非法文本 401。跨路由重放双向 401。定向回归 49 passed 退出 0；契约打印 `contract coverage: 31/100 implemented, 69 remaining (api_v1=67, internal_v1=2)` | PASS | `run-20261126T144359Z-02652c/checkpoints-parity.txt`；`evidence/pytest-checkpoints-ingest-compat.txt`；探针发现记录 `run-20261126T142047Z-dd9383/` 与首轮通过记录 `run-20261126T142416Z-e20094/`（历史对照） |
| （执行验收三处修复复验） | 同一双端对照脚本的 `null-body`、`empty-body`/`empty-body-wrong-signature`/`empty-body-expired`、`checkpoints/candles-leading-zero`/`plus-prefix`/`illegal-text` 探针；单测 `test_unreadable_and_wrongly_typed_bodies_match_java`、`test_timestamp_header_raw_text_is_signed_like_java`（前导零与正号在两路由各至少一例，非法文本两路由 401） | 三处修复后双端逐项一致：原始文本签名（`0<秒>`、`+<秒>`）两路由验证通过（`/checkpoints` 200、`/candles` 400 未收盘）；JSON `null` 体 → `venue must be BINANCE or OKX`；空体三凭证情形均 400 默认错误体。`_verify` 修复同样作用于 `/candles`（原始文本探针在 `/candles` 上通过） | PASS | `run-20261126T144359Z-02652c/checkpoints-parity.txt`；`evidence/pytest-checkpoints-ingest-compat.txt` |
| （完整套件回归）`/candles` 流程不受影响 | 仓库根两次（最终源码）：`PIR_EVIDENCE_ROOT=pir/.../iterations/015/evidence runtime/python/.venv/bin/python -B pir/.../iterations/009/evidence/run_ingest_suite.py`；第二次加 `PIR10_FAIL_BEFORE_ROLE=1` | 第一次退出 0，`SUCCESS`，`checked_ports=6 listening_after_cleanup=0`，专属工作区消失；第二次在指定位置受控失败退出 1（`intentional failure before sandbox role creation`），`checked_ports=6 listening_after_cleanup=0`，`/tmp` 无 `pir11_work_*` 残留 | PASS | `evidence/run-20261126T144533Z-769f12/`（正常）、`evidence/run-20261126T144606Z-de55e0/`（受控失败） |
| （可选）一次性 PG16 全量 pytest | `pg_virtualenv -t -v 16 -i '--auth=trust' bash pir/.../iterations/015/evidence/full-regression.sh`（Flyway V1–V28 迁移基线库后克隆测试库） | `1 failed, 433 passed, 2 skipped`，pytest-rc=1。唯一失败 `tests/test_live_okx.py::test_parse_okx_spot_symbol_keeps_hyphen` 为第 13 轮全量记录在案的同一既有失败（该轮 `1 failed, 421 passed`），文件属基线提交 `0e78981`、本轮未触碰；与本轮改动无关 | PASS（无新增失败） | `evidence/pytest-full-pg16.txt`、`evidence/full-regression-20261126T142757Z/flyway-migrate.log`；对照 `../013/evidence/pytest-full-pg16.txt` |

未运行的检查：无（三项必达 + 完整套件两次 + 可选全量均已运行）。测试全部实际执行，无跳过的新增项；`2 skipped` 为既有 PG_DSN 集成冒烟（历史行为）。

## 相对于提示词的偏离

- 无功能性偏离。三点执行说明：
  1. 派工验证命令列为 `tests/test_public_api_ingest.py tests/compat` 加「本轮新增的测试文件」；定向证据另纳入了 `tests/test_pir11_suite_cleanup.py`（第 14 轮清理回归，49 passed 含本轮 11 项），以同时覆盖清理套件不受影响的证据。
  2. 双端对照脚本的探针顺序为先只读探针后写入，第一轮运行（`run-20261126T142047Z-dd9383`）暴露三处差异后按 Java 实测对齐复跑通过；执行验收独立复验再发现三处不一致（原始文本签名、null 体、空体先于签名），在同一轮修复并把对应场景补入探针后在最终源码上重跑全部入口（`run-20261126T144359Z-02652c` 及两次完整入口为最终证据，此前运行目录保留作历史对照）。
  3. `_verify` 的原始文本签名修复由 `/candles` 与 `/checkpoints` 共用，属派工「与 `/candles` 一致」的对齐要求，非范围外改动。

## 归一化与保留差异

- 对照脚本归一化的动态部分只有三种：`lagSeconds`（按各端请求前后读时界替换为 `<lag>`；空品种 -1 保留为 `<missing>`）、Spring 默认错误体的 `timestamp`/`path` 字段（归一化为 `(status, "<default>", error)` 三元组）、签名探针的响应时点。其余一切（状态码、错误码、错误消息全文、JSON 键序、items 顺序、六个字段值、instrumentId 映射）逐字比较。
- 保留的行为差异（非本轮引入、本轮按范围说明未改）：Python `/candles` 对空请求体（带 JSON Content-Type）在签名正确时返回 400 `VALIDATION_ERROR` 而非 Spring 默认 `Bad Request`，签名错误时返回 401，而 Java 两种情况都是 400 默认错误体；`/checkpoints` 的同场景本轮已修复为先于签名返回默认错误体。`/candles` 为前序轮次既有行为，本轮保持不动。

## 未解决问题与风险

- `/candles` 空请求体与 Java 的既有差异（见上），属后续可修复项，不阻塞本轮。
- 可选全量 pytest 的唯一失败为既有 `test_live_okx` 用例，历轮记录一致；未修复（不在本轮范围）。
- 双端对照的动态 lag 依赖同机时钟（脚本与服务同宿主），已在断言中用请求前后读时界约束；跨机部署时该界需重估。

## 建议评审重点

1. `router_ingest.py` 三处执行验收修复：`_verify` 规范化串使用时间戳头原始文本（`parse_java_long` 时间窗检查保留）、`/checkpoints` 空体判断先于 `_verify`、JSON `null` 体放行至服务层；`_bindable_symbols` 与空体 400 的 Java 对齐依据（最终探针记录 `run-20261126T144359Z-02652c`）；`/candles` 空体保留差异是否接受为后续待办。
2. `crypto_ingest_service.checkpoints` 的校验顺序与只读性（与 Java 源码逐行对照）；`_now()` 接缝对 ingest 语义无影响。
3. 固定时钟窗口测试的边界值（862/295/864）与派工场景的一致性。
4. 契约清单移动是否正确（31/69/100）。
5. 对照运行记录链（发现 `run-...2047Z` → 首轮通过 `run-...2416Z` → 最终 `run-...4359Z`）与最终两次完整入口（`run-...4533Z`、`run-...4606Z`）的工作区回收证据。
