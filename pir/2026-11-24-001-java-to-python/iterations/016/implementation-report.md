# 实施报告

## 状态
COMPLETED

## 摘要

第 16 轮按派工修复第 15 轮评审对 `POST /internal/v1/marketdata/crypto/checkpoints` 提出的两项差异并全部取证：

- **F1（P1）**：`crypto_ingest_service._checkpoints` 在取到 `latest` 后先归一到 UTC（aware → `astimezone(timezone.utc)`；naive 按 UTC 处理，与 `marketdata_service.iso_instant` 既有约定一致），再算 `latest + 5min`、与 `now` 相减并保留 `max(0, …)` 下限。psycopg 返回的会话时区 aware 值（夏令时回拨重复小时内 `fold=1`）不再进入墙钟运算。`latestOpenTime`、`missingBarsIn72h` 定义不变，`store.py` 未改（探针证明墙钟问题只发生在服务层计算）。
- **F2（P2）**：`/checkpoints` 路由按真实 Java（Jackson 3 + `CryptoCheckpointRequest(String venue, String productType, List<String> symbols)`）先做 DTO 绑定再进服务层——`venue`/`productType`（`_bindable_string`：字符串/null/数字/布尔可绑定，对象与数组含空容器不可绑定）与 `symbols`（既有 `_bindable_symbols`）三处全部可绑定才调用服务，任一处不可绑定即 400 `Invalid crypto marketdata JSON`；路由改用保留输入词法的解析（`_RawNumber`：`1e2`→`1e2`、`-0`→`-0`、`1.50`→`1.50`），`parse_constant` 拒绝 `NaN`/`Infinity`；`_normalize` 改为 Java `String.trim` 语义（两端仅去码点 ≤ 0x20）再 `upper()`，与 `/candles` 共用（`/candles` 的 symbol/transport 同步对齐属派工预期内，其 DTO 绑定逻辑未动）。

全部输入探针先跑未修改代码取证（50 组矩阵：B 9、E 4、S 7、N 15、W 12、D 1、Z 2，另有 F1 DST 1 项与可选 `/candles` 观察 10 项；`PIR16_PY_SESSION_TZ` UTC 与 America/New_York 各一轮），再在修复后代码上以同一脚本复跑：修复前 21 组矩阵不一致（纽约样本 lag 超界 3600 秒），修复后两组探针 matrix parity=true、dst parity=true、退出 0，评审脚本 81 项基线检查 before/after 均 PASS。定向回归 59 passed，契约计数保持 31/100 implemented、69 remaining。

## 工作区与基线
- 任务 ID 和相对批次路径：`2026-11-24-001-java-to-python`，`pir/2026-11-24-001-java-to-python/`
- 本地任务根目录：`/root/workspace/projects/trade-pulse`
- 提示词基线版本：`8e84954aba4c6ad494aefc87c6c8448e21fc0dfb`（分支 `codex/java-to-python-migration`；派工列出的 8 个复验 SHA-256 于开工时与本轮修改前的文件一致）
- 当前版本：`5b55a52d94e4196ab6a0e2b4eeef5d395458dbba`（未提交、未推送；开工与收工 HEAD 一致）
- 已有未提交文件：第 4–15 轮累积（`state.yaml` `workspace.current_dirty_files` 63 项，与 `git status --short` 一致；暂存区为空）
- 本任务负责的修改文件：见下表
- 生成的 PIR 文档：`iterations/016/implementation-report.md`（本文件）、`iterations/016/evidence/`（评审脚本 before/after 与执行验收复跑记录、探针脚本与修复前后两轮四份输出及验收两份输出、pytest 记录、可选 PG16 全量记录、探针的四个 `run-*` 运行目录、`/candles` 套件的 `run-*` 目录与验收的两个 `run-*` 目录）

## 修改文件
| 相对路径 | 修改归属及内容 | 未提交文件 SHA-256 或 DELETED |
|---|---|---|
| `runtime/python/tradepulse_runtime/public_api/crypto_ingest_service.py` | 本轮 F1+F2：`_checkpoints` 把 `latest` 归一到 UTC 后再做 +5min/相减/下限（naive 按 UTC）；`_normalize` 改为 Java `trim`（≤ U+0020）语义，两路由共用 | `8d512cad47cd307049694fe2ce8d7589ab2facb764d0cbd285e424f8242bc1fd` |
| `runtime/python/tradepulse_runtime/public_api/router_ingest.py` | 本轮 F2（仅 `/checkpoints` 路由）：新增 `_RawNumber`（保留数字原始词法的 `str` 子类）、`_reject_constant`、`_parse_checkpoint_payload`、`_bindable_string`；`/checkpoints` 解析改词法保留并先校验 `venue`/`productType`/`symbols` 三处可绑定再进服务层；`/candles` 路由解析与绑定逻辑未动 | `c8283f180f82c5dd396f5ba281b130729d1ac0e229bf9fa52b757d4a04cf97e5` |
| `runtime/python/tests/test_public_api_checkpoints.py` | 本轮：新增 10 个用例（F1 四个：纽约 fold=1、UTC aware、naive、未来行情零下限；F2 六个：结构化 venue/product 不可绑定、绑定先于业务校验 B3–B5+E1/E2、标量 S1–S5、数字词法 N1–N5/N9/N10、`[NaN]`/`[Infinity]` 不可读、trim W1/W2/W5/W7/W8/W11），既有 11 个用例断言未动 | `369f096c37c0e8a9424b116f0cab46995cff8f58d8590ef5dd803c4ee607ccd2` |
| `pir/2026-11-24-001-java-to-python/iterations/016/evidence/probe-checkpoints-r16.py` | 本轮新增：双端输入矩阵探针（B/E/S/N/W/Z/D 共 50 组：B 9、E 4、S 7、N 15、W 12、D 1、Z 2，另有 F1 DST 1 项、可选 `/candles` 观察 10 项与只读 SQL/LISTEN 断言），复用第 15 轮套件，证据目录指向本轮 | `7c4ad0a563722197d122fdd2010ff24cdac3a2dc38e73517da1ee8604513be15` |
| `pir/2026-11-24-001-java-to-python/iterations/016/evidence/full-regression.sh` | 本轮新增：可选一次性 PG16 全量 pytest 入口（第 15 轮同型副本，数据库名 pir16_*，输出落本轮） | `e608cfeccd4bd51d1ffb70e1cf4a6add2f60583cd79a16fe325ea4b1dcec2996` |
| `pir/2026-11-24-001-java-to-python/iterations/016/implementation-report.md` | 本轮新增：本文件 | 见收工时 `state.yaml` 同步记录 |
| `pir/2026-11-24-001-java-to-python/state.yaml` | 本轮：仅更新 `phase`、`status`、`next_action`、`artifacts.implementation_report`（`current_dirty_files` 与开工一致，收工复核 `git status --short` 仍为 63 项） | 见收工时 `state.yaml` 同步记录 |

本轮未改动：任何 Java 源码、SQL、POM、`store.py`、`marketdata_collector/`（客户端只使用）、`public_api/` 其他文件、`.zcode/`、`runtime/python/tradepulse_runtime/quant/`、`iterations/015/` 及更早轮次产物（`run_checkpoints_suite.py`、`review-checkpoints.py`、`run_ingest_suite.py` 只读复用）、`.env`/密钥。证据均为一次性临时角色与测试常量，已脱敏。

## 关键决策

- **F1 归一化放在取值点、只动一次。** `latest_candle_open_time` 返回后立即归一；此后 `+5min`、与 `now` 相减、`iso_instant(latest)` 全部使用同一 UTC 值。`timezone.utc` 是固定偏移，不存在 fold 问题；`count_candles` 的窗口参数本来就由 `_now()` 派生（UTC），无需处理。真实双端纽约会话探针从「lag 超界 3600 秒」变为「落在界内（excess −1..0）」。
- **F2 空容器按真实 Java 固化，不靠猜。** 探针（E 组）实测 Jackson 3 对 `String` 字段收到 `[]`（E1/E2）与元素收到 `[]`/`{}`（E3/E4）均为 400 `Invalid crypto marketdata JSON`（不当作 null），`_bindable_string` 据此排除全部 list/dict。
- **数字词法用 `str` 子类直接承载原始 token。** `json.loads` 的 `parse_int`/`parse_float` 收到的就是文档原文，`class _RawNumber(str)` 让既有 `_normalize(str(value))` 无改动地拿到原文；响应侧不经过该类型。`/checkpoints` 专用，`/candles` 的 `parse_float=Decimal` 按派工保留（其 `symbol:1e2` 差异记录为已知遗留）。
- **`_normalize` trim 语义两路由共用外溢是预期内对齐。** `/candles` 的 symbol/transport 因此与 Java trim 一致（`transport:"\u00a0REST\u00a0"` 在 Java 原本就是 400 `transport must be REST or WS`，修复后 Python 同样拒绝而不是写成 REST）；`/candles` 的 DTO 绑定逻辑未触碰。
- **派工矩阵 S6 预期与 Java 实测不符，以 Java 为准。** 派工预期 `{"venue":" binance\t","productType":" swap ","symbols":[" btc-usdt "]}` 为 200 `BINANCE:SWAP:BTC-USDT`；真实 Java 返回 400 `invalid BINANCE symbol: BTC-USDT`（BINANCE 品种正则 `^[A-Z0-9]{2,32}$` 不接受连字符）。Python 修复前后都与 Java 一致（同一条 400 消息），无需修改，探针 parity 通过。
- **探针只读性靠「完全相同的合法已收盘 K 线」保证。** 可选 `/candles` 观察里唯一可能被接受的请求（`transport:"\u00a0REST\u00a0"` 修复前的 Python 侧）复用套件当次 ingest 的 `open_time` 与全部数值，即使被接受也是同值 upsert（changed=0、无通知）；其余观察都在写入前报错。每轮探针 SQL 断言品种/行情计数 (1,1) 不变、独立查询期间 `candle_updated` 通知数为 0。

## 本轮必达结果自验

| 本轮必达项 / 批次 AC | 验证入口、输入与命令 | 预期与实测结果 | 判定 | 证据位置 |
|---|---|---|---|---|
| AC-1/3/4 时间（F1，冻结时钟与真实双端） | 仓库根 `runtime/python/.venv/bin/python -B pir/.../iterations/015/evidence/review-checkpoints.py pir/.../iterations/016/evidence/review-endpoints-before.json`（修复前）与 `...-after.json`（修复后）；探针 `PIR16_PY_SESSION_TZ=America/New_York runtime/python/.venv/bin/python -B pir/.../016/evidence/probe-checkpoints-r16.py .../probe-inputs-before-newyork.json`（修复前）与 `...-after-newyork.json`（修复后）；单测 `test_lag_ignores_session_timezone_across_dst_fall_back` 等 4 项 | 修复前：Python DST 样本 lag 超界 excess [3600,3600]（纽约探针 in_range=false），Java 界内（excess [0,0]）；修复后：评审脚本 Python excess [-1,0]、latestOpenTime=2026-11-01T06:25:00Z、missing=864，纽约探针 in_range=true、dst_parity=true、退出 0；UTC 探针修复前后均界内（UTC 会话本就无 fold 问题）；单测断言 fold=1、lagSeconds=600、未来行情 0 | PASS | `evidence/review-endpoints-before.json`、`evidence/review-endpoints-after.json`、`evidence/probe-inputs-before-newyork.json`、`evidence/probe-inputs-after-newyork.json`、`evidence/probe-inputs-after-utc.json`、`evidence/pytest-targeted.txt` |
| AC-1/4 输入与错误体（F2） | 同上评审脚本（结构化 venue/product、NBSP 品种、`1e2` 四项对照）；探针矩阵 B1–B9、E1–E4、S1–S7、N1–N12（含 N7b/N12a–c）、W1–W12、D、Z1–Z2 共 50 组（B 9、E 4、S 7、N 15、W 12、D 1、Z 2）在两端各打一遍并逐组比对 `(status, code, message)` 或 `(status, [symbol, instrumentId])`；单测 6 个 F2 用例（原始字节 body） | 修复前 21 组不一致（B1/B2/B3/B7/B8、E1/E2、N1/N2/N4/N9、N12a–c、S7、W1/W3/W4/W5/W7/W11）；修复后 `matrix_parity=true, matrix_mismatches=[]`：结构化字段与空容器 → 两端 400 `Invalid crypto marketdata JSON`（绑定先于业务校验，含 B3/B4/B5 组合）；标量 S1–S5 进业务校验消息一致；`1e2`/`1E2`→`1E2`、`-0`、`1.50`、`1e400`、25/40 位整数、`true/false`、`null` 词法一致；`[NaN]`/`[Infinity]`/`[-Infinity]` 两端不可读；NBSP/NEL/EN QUAD/U+3000 保留报错、控制字符 ≤ 0x20 两端剥离；重复键 D 两端 200；Z1 100 个倒序品种按请求顺序、Z2 101 个同消息 | PASS | `evidence/probe-inputs-before-utc.json`、`evidence/probe-inputs-after-utc.json`（`matrix_mismatches` 字段逐项列名）、`evidence/review-endpoints-after.json`、`evidence/pytest-targeted.txt` |
| AC-3/4 只读性 | 每轮探针在 LISTEN `candle_updated` 下：客户端流程含 1 次 ingest 计 1 条通知；随后的全部矩阵探针与独立查询计 0 条；SQL 计数探针前后均 (1,1)；评审脚本末尾两端 final counts (1,1) | 四轮探针（before/after × UTC/NY）与两轮评审脚本全部满足：独立查询通知 0、计数 (1,1) 不变 | PASS | `evidence/probe-inputs-after-newyork.json`（`notifications during standalone queries`、`rows before and after standalone queries`）、`evidence/review-endpoints-after.txt`（final read-only counts） |
| AC-1/3/4 客户端与回归 | 评审脚本内含真实 `TradePulseIngestClient` 空查→写入→再查流程（每轮 81 项基线断言）；定向回归 `runtime/python` 下 `.venv/bin/python -B -m pytest -q -s tests/test_public_api_checkpoints.py tests/test_public_api_ingest.py tests/test_pir11_suite_cleanup.py tests/compat -p no:cacheprovider`；`/candles` 完整套件 `PIR_EVIDENCE_ROOT=pir/.../016/evidence runtime/python/.venv/bin/python -B pir/.../009/evidence/run_ingest_suite.py` | 评审脚本 before/after 各 81 项 PASS、退出 0（修复前 81 项通过但额外观测暴露 F1/F2，修复后观测一致）；定向回归 59 passed 退出 0，打印 `contract coverage: 31/100 implemented, 69 remaining (api_v1=67, internal_v1=2)`；`/candles` 套件 SUCCESS、退出 0、`checked_ports=6 listening_after_cleanup=0` | PASS | `evidence/review-endpoints-before.txt`、`evidence/review-endpoints-after.txt`、`evidence/pytest-targeted.txt`、`evidence/run-20261126T201541Z-1ddc27/summary.txt` |
| （无 PG 全量回归） | `runtime/python` 下 `.venv/bin/python -B -m pytest -q -p no:cacheprovider` | `1 failed, 426 passed, 20 skipped`：唯一失败为既有 `tests/test_live_okx.py::test_parse_okx_spot_symbol_keeps_hyphen`（历轮在案），无新增失败 | PASS | `evidence/pytest-full.txt` |
| （可选）一次性 PG16 全量 pytest | 仓库根 `pg_virtualenv -t -v 16 -i '--auth=trust' bash pir/.../016/evidence/full-regression.sh`（Flyway V1–V28 迁移 pir16_base 后克隆 pir16_test） | `flyway-migrated-flag=1`；`1 failed, 444 passed, 2 skipped`，pytest-rc=1，唯一失败同上既有用例，无新增失败 | PASS（可选检查） | `evidence/pytest-full-pg16.txt`、`evidence/full-regression-20261126T201641Z/flyway-migrate.log` |
| （B 主会话执行验收复跑） | 定向回归（`runtime/python` 下 `.venv/bin/python -B -m pytest -q tests/test_public_api_checkpoints.py tests/test_public_api_ingest.py tests/test_pir11_suite_cleanup.py tests/compat -p no:cacheprovider -s`，主会话终端复跑，结果同 `evidence/pytest-targeted.txt`）；评审脚本 → `evidence/review-endpoints-acceptance.json`/`.txt`；探针 UTC 会话 → `evidence/probe-inputs-acceptance-utc.json`、`evidence/probe-acceptance-utc.txt`（运行目录 `evidence/run-20261126T202227Z-47ec66/`）；探针 America/New_York 会话 → `evidence/probe-inputs-acceptance-newyork.json`、`evidence/probe-acceptance-newyork.txt`（运行目录 `evidence/run-20261126T202302Z-623a8e/`） | 定向 `59 passed`、退出 0、`contract coverage: 31/100 implemented, 69 remaining`。评审脚本 81 PASS / 0 FAIL、`ALL PARITY CHECKS PASSED`、`reviewer-rc=0`、`cleanup done … listening_after_cleanup=0`：Python 与 Java 四项观测逐字相同（结构化 venue/product → 400 `Invalid crypto marketdata JSON`；NBSP → `invalid BINANCE symbol: \u00a0BTCUSDT\u00a0`；`1e2` → `unsupported BINANCE quote currency: 1E2`），DST 两端 `latestOpenTime`=2026-11-01T06:25:00Z、`missing`=864、`lagSeconds` 同为 2209943、`excess_range` [0,0]，100 品种顺序一致，行数 [1,1]→[1,1]，通知 1/0。UTC 探针 `matrix_parity=true`、`mismatches=[]`、`dst_parity=true`、基线 81 PASS、`probe-utc-rc=0`：DST Java lag 2209976（界 [2209975, 2209976]）、Python lag 2209978（界 [2209978, 2209978]），均 `in_range=true`。NY 探针 `matrix_parity=true`、`mismatches=[]`、`dst_parity=true`、基线 81 PASS、`probe-ny-rc=0`：DST Java lag 2210010、Python lag 2210012，均 `in_range=true`、`excess_range` [0,0]；两轮 Python 独立查询期间通知 0、行数 (1,1)；三次运行后 `/tmp/pir11_work_*` 为空、`listening_after_cleanup=0`。验收另核对：派工固定的 8 个文件中未改动的 5 个摘要不变（store.py、test_public_api_ingest.py、backlog.json、test_contract_coverage.py、run_checkpoints_suite.py），`iterations/015/evidence/review-checkpoints.py` 修改时间仍为 2026-11-26 22:48（未被改动），暂存区为空，`workspace.current_dirty_files` 63 项与 `git status --short` 逐项一致 | PASS | `evidence/review-endpoints-acceptance.json`、`evidence/review-endpoints-acceptance.txt`、`evidence/probe-inputs-acceptance-utc.json`、`evidence/probe-acceptance-utc.txt`、`evidence/run-20261126T202227Z-47ec66/`、`evidence/probe-inputs-acceptance-newyork.json`、`evidence/probe-acceptance-newyork.txt`、`evidence/run-20261126T202302Z-623a8e/` |

未运行的检查：无。所有必达项与两个可选检查均已实际运行；`20 skipped`（无 PG 全量）与 `2 skipped`（PG16 全量）为既有 PG_DSN 集成冒烟的固定行为。每次双端套件结束后确认 `/tmp` 无 `pir11_work_*` 残留、无本次启动的 postgres/uvicorn/java 监听（`run-*` 目录与 `cleanup done ... listening_after_cleanup=0` 日志在案）。

## 相对于提示词的偏离

- **矩阵 S6 的派工预期与 Java 实测不符**：派工写「预期 200、symbol=BTC-USDT、instrumentId=BINANCE:SWAP:BTC-USDT（待 Java 实测确认）」，真实 Java 返回 400 `invalid BINANCE symbol: BTC-USDT`。按派工「凡 Java 实测与矩阵预期不符一律以 Java 为准」处理：Python 行为已一致，无需改码，单测不固化 S6 的 200 断言（其 ASCII trim 部分由 W9/W10 覆盖）。
- **探针脚本首版缺陷（已修复并重新取证）**：包装 `run_side` 时未先捕获原函数，导致无限递归、约 85 个嵌套 LISTEN 连接把一次性集群连接耗尽。该失败运行的工作区已被套件 finally 清理（`listening_after_cleanup=0`），其输出目录与 JSON 已删除，修复后重新取证（上文 before/after 数字全部来自修复后的探针运行）。
- 探针 stdout 的完整记录落在本轮 `run-*` 目录（checkpoints-parity.txt、java-api.log、python-api.log、postgres.log、summary.txt）与 `probe-runs-summary.txt`（各轮关键输出行与退出码）；评审脚本完整 stdout+退出码按要求存于 `review-endpoints-before.txt` / `review-endpoints-after.txt`。评审脚本的原始服务器日志沿用第 15 轮脚本设计落在一次性临时目录（自动清除），探针的服务器日志按派工要求固定在本轮 `run-*` 目录。

## 未解决问题与风险

- **`/candles` 的 DTO 绑定同类差异（本轮范围外，未改）**。修复后代码上的可选观察（`probe-inputs-after-newyork.json` 的 `candles binding observations`，两端全部零写入）：
  - `venue:{}`：Java 400 `Invalid crypto marketdata JSON`，Python 400 `venue must be BINANCE or OKX`；
  - `candles:[{…,"symbol":{}},{…,"symbol":{}}]`：Java 400 `Invalid crypto marketdata JSON`，Python 400 `invalid BINANCE symbol: {}`；
  - `transport:["REST"]`：Java 400 `Invalid crypto marketdata JSON`，Python 400 `candles[0].transport must be REST or WS`；
  - `"symbol":1e2`：Java 400 `unsupported BINANCE quote currency: 1E2`，Python 400 `invalid BINANCE symbol: 1E+2`（`/candles` 按派工保留 `parse_float=Decimal`，数字词法差异与 `/checkpoints` 修复前相同）；
  - `candles:"BTCUSDT"` 与 `candles:["BTCUSDT"]`：Java 400 `Invalid crypto marketdata JSON`，Python 分别报 `candles must contain between 1 and 500 items` / `candles[0] is required`。
  - 已一致项：`"symbol":"\u00a0BTCUSDT\u00a0"`（本轮 trim 对齐后一致）、`"transport":"\u00a0REST\u00a0"`、`candles:[null]`、完全相同 K 线的批量重复。
- `/candles` 空请求体与 Spring 默认 400 的既有差异（第 15 轮已在案），本轮未触碰。
- 可选全量的唯一失败 `test_live_okx` 为历轮在案既有失败，未修复（不在本轮范围）。
- 双端对照的动态 lag 界依赖同机时钟（沿用第 15 轮约定）；F1 断言另有冻结时钟单测与固定 06:40Z 对照兜底。

## 建议评审重点

1. `crypto_ingest_service._checkpoints` 的 UTC 归一化位置：归一发生在 +5min、与 `now` 相减和 `iso_instant` 之前，naive 走 `replace(tzinfo=UTC)`；`latestOpenTime`/`missingBarsIn72h` 定义未变，`store.py` 未改。
2. `router_ingest.py` 的 `/checkpoints` 解析与绑定顺序：`_parse_checkpoint_payload`（`_RawNumber` 保留词法、`parse_constant` 拒绝非标准记号）→ `venue`/`productType`/`symbols` 三处可绑定 → 服务层；`/candles` 路由未动。E 组空容器结论来自真实 Java（E1–E4 均 `Invalid crypto marketdata JSON`）。
3. `_normalize` 的 Java trim 语义（≤ U+0020）对 `/candles` symbol/transport 的外溢是否接受为对齐（W7/W8/W11 与 `/candles` transport NBSP 观察）。
4. 探针证据链：`probe-inputs-before-{utc,newyork}.json`（21 项 mismatch 列表、纽约 lag in_range=false）→ 修复 → `probe-inputs-after-{utc,newyork}.json`（parity=true、dst_parity=true、退出 0）；对应 `run-*` 目录的服务器日志与逐项探针输出。
5. S6 的 Java 实测值（400 `invalid BINANCE symbol: BTC-USDT`）与派工预期的差异，以及单测对 B3–B5 绑定先于校验、`[NaN]` 不可读、fold=1 断言的固化。
6. 契约计数保持 31/100（`evidence/pytest-targeted.txt`），`/candles` 完整套件与两次全量回归均只有既有 `test_live_okx` 失败。
