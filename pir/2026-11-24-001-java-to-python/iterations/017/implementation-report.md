# 实施报告

## 状态
COMPLETED

## 摘要

第 17 轮按派工修复第 16 轮评审对 `POST /internal/v1/marketdata/crypto/checkpoints` 提出的一项差异：同一顶层已知字段先出现不可绑定的值、随后出现合法值时，Java 返回 400、修复前的 Python 返回 200。修复内容：`router_ingest.py` 的 `/checkpoints` 解析改用 `json.loads(..., object_pairs_hook=_CheckpointObject)`，`_CheckpointObject` 是一个保留成员出现列表的 `dict` 子类（`dict(pairs)` 本身就是「后者覆盖」的最终值语义）；路由对成员列表中每一次出现的 `venue`/`productType`（`_bindable_string`）与 `symbols`（`_bindable_symbols`）逐项做可绑定校验，任一次不可绑定即 400 `Invalid crypto marketdata JSON`，先于一切业务校验；全部可绑定时沿用最终值进入服务层，数字词法、null、Java trim、业务校验顺序与错误消息与第 16 轮完全一致。`/candles` 路由未动。

派工矩阵全部先在未修改代码上取证（探针 87 组 = R 6 + X 25 + K 6 + 回归 50，另含 DST 样本与只读断言；`PIR17_PY_SESSION_TZ=UTC` 与 `America/New_York` 各一轮）。**K 组 Java 实测：Jackson 3 对属性名大小写敏感**（K1/K2/K3 的大小写变体按未知键处理 → 400 `venue must be BINANCE or OKX`；K4/K5 → 400 不可读；K6 `\u0075` 转义键解码为 `venue` → 200），故保持精确匹配、未加大小写折叠。修复前两轮探针各有 9 组不一致（R3/R4、X1/X3/X5/X6/X7/X8/X16），评审复现脚本 `Different responses: ['invalid then valid venue', 'invalid then valid symbols']`、退出 1；修复后同一脚本 `Different responses: []`、退出 0，四轮探针（before/after × UTC/NY）matrix parity=true、dst parity=true、只读断言全部通过。定向回归 63 passed（契约计数 31/100 implemented、69 remaining），无 PG 全量 430 passed、20 skipped、1 项历轮已知失败，`/candles` 完整套件 SUCCESS、退出 0、`listening_after_cleanup=0`。

执行过程偏离与更正：首版 UTC/NY 两次探针因未设置 `PIR17_PY_SESSION_TZ` 实际都以 UTC 会话运行（JSON 内时区字段暴露）。已将 `router_ingest.py` 临时逐字还原到本轮修改前状态（SHA-256 核对等于派工固定的 `c8283f18…`）后重跑真实的 `probe-before-newyork`，再恢复修复版本（SHA-256 复核等于 `9d15678d…` 并复跑单测确认）后重跑真实的 `probe-after-newyork`；被误标的 4 份输出与 2 个孤儿 `run-*` 目录已删除并在「关键决策」中登记。

## 工作区与基线
- 任务 ID 和相对批次路径：`2026-11-24-001-java-to-python`，`pir/2026-11-24-001-java-to-python/`
- 本地任务根目录：`/root/workspace/projects/trade-pulse`
- 提示词基线版本：`8e84954aba4c6ad494aefc87c6c8448e21fc0dfb`（分支 `codex/java-to-python-migration`；派工固定的 9 个文件 SHA-256 于开工时与本轮修改前的文件一致）
- 当前版本：`5b55a52d94e4196ab6a0e2b4eeef5d395458dbba`（未提交、未推送；开工与收工 HEAD 一致）
- 已有未提交文件：第 4–16 轮累积（收工时 `git status --short` 共 64 项 = 23 M + 41 ??，与 `state.yaml` `workspace.current_dirty_files` 逐项同步；暂存区为空）
- 本任务负责的修改文件：见下表
- 生成的 PIR 文档：`iterations/017/implementation-report.md`（本文件）、`iterations/017/evidence/`（评审脚本 before/after 与执行验收复跑输出、探针脚本与修复前后四份输出及 stdout 记录、验收的探针 UTC/NY 两份输出及 stdout 记录、pytest 两份记录、`/candles` 套件输出、探针的 4 个 `run-*` 目录、套件的 1 个 `run-*` 目录与执行验收的两个 `run-*` 目录）

## 修改文件
| 相对路径 | 修改归属及内容 | 未提交文件 SHA-256 或 DELETED |
|---|---|---|
| `runtime/python/tradepulse_runtime/public_api/router_ingest.py` | 本轮修复（仅 `/checkpoints`）：新增 `_CheckpointObject`（保留成员出现列表的 `dict` 子类）、`_has_unbindable_known_member`；`_parse_checkpoint_payload` 增加 `object_pairs_hook`；路由改为逐次绑定校验后进服务层；`/candles` 路由与解析未动 | `9d15678d678bf4957040096e2e1048ce2a9b367a41872e1fd0dba5ba8f60fec8` |
| `runtime/python/tests/test_public_api_checkpoints.py` | 本轮新增 4 个用例（评审 6 份原文、11 组逐次绑定失败、9 组标量最终值、8 组未知字段与大小写变体，全部原始字节正文），既有 21 个用例断言未动 | `b21e3800038e7382769cad1d7e62fb89ade5383a78a67d9e35d8c78de76e55f3` |
| `pir/2026-11-24-001-java-to-python/iterations/017/evidence/probe-duplicates-r17.py` | 本轮新增：双端重复字段探针（R 6 + X 25 + K 6 + 回归 50 = 87 组，另含 DST 样本、只读 SQL 前后采样与 `candle_updated` LISTEN 断言），复用第 15 轮套件，证据目录指向本轮 | `b7b41ebc0c7e8ae760a5f82693eda51d3ca9641ed743e6599f9e526969b8be23` |
| `pir/2026-11-24-001-java-to-python/iterations/017/implementation-report.md` | 本轮新增：本文件 | 见收工时 `state.yaml` 同步记录 |
| `pir/2026-11-24-001-java-to-python/state.yaml` | 本轮：仅更新 `next_action`、`workspace.current_dirty_files`（与收工 `git status --short` 逐项同步）、`artifacts.implementation_report`（`blocker` 保持 null） | 见收工时 `state.yaml` 同步记录 |

本轮未改动：任何 Java 源码、SQL、POM、`crypto_ingest_service.py`、`store.py`、`public_api/` 其他文件、`.zcode/`、`runtime/python/tradepulse_runtime/quant/`、`iterations/016/` 及更早轮次产物（`reviewer-checkpoints.py`、`probe-checkpoints-r16.py`、`run_checkpoints_suite.py`、`run_ingest_suite.py` 只读复用）、`.env`/密钥。证据均为一次性临时角色与测试常量，已脱敏。

## 关键决策

- **逐次绑定用 `object_pairs_hook` 承载成员列表，最终值复用 `dict` 覆盖语义。** `_CheckpointObject(dict)` 在 `__init__` 里保存 `members = list(pairs)`；`dict(pairs)` 对重复键天然「后者覆盖」，所以全部可绑定时传给服务层的 payload 无需再加工，`venue`/`productType`/`symbols` 的最终值（含最后一次出现的数字词法，如 X21 的 `1E2`）直接生效。路由检查函数 `_has_unbindable_known_member` 对 `members` 逐项校验，键名精确匹配；普通 `dict`（每键一值）经 `items()` 行为等价。非对象正文与 JSON null 的分支保持第 16 轮行为。
- **K 组（大小写变体）以真实 Java 实测为准：精确匹配、不改。** 派工要求先探针确认 Jackson 3 是否默认大小写不敏感。实测（修复前后两轮探针一致）：K1 `{"Venue",…,"ProductType",…,"Symbols",…}` 与 K2 全大写 → Java 400 `venue must be BINANCE or OKX`（变体键全部当作未知字段，DTO 三字段为 null 进入服务校验）；K3 `{"venue":"NOPE","Venue":"BINANCE",…}` → Java 400 `venue must be BINANCE or OKX`（`Venue` 未参与绑定，`venue=NOPE` 是唯一已知出现）；K4/K5 → 400 `Invalid crypto marketdata JSON`；K6 `{"ven\u0075e":…}` → 200 BTCUSDT（JSON 转义先解码成真实键名）。对应「保持精确匹配、不改」分支：Python 修复前后与 Java 在 K1–K6 全部一致，单测按此实测值固化。
- **绑定失败先于业务校验，逐组按 Java 实测固化。** X6（`venue:{}` → `"NOPE"`）Java 返回 400 `Invalid crypto marketdata JSON` 而不是 `venue must be BINANCE or OKX`，证明绑定失败优先于服务层枚举校验；X7/X8（合法值之间夹不可绑定值）同为不可读；X9–X15、X20–X22、X25 证明全部可绑定时业务校验只看最终值（`bad!`→`BTCUSDT` 200、`BTCUSDT`→`bad!` 400 `invalid BINANCE symbol: BAD!`、重复品种、null 交替、`1e2`→`[1E2]` 取最终词法、ASCII 空白变体 200）。未知字段嵌套 `venue` 对象（X17）与重复未知键（X18）两端均 200，实现只检查顶层已知键。X1–X25 的 Java 实测与派工预期逐项一致，无偏差。
- **探针只读性按评审要求落实验证。** 行数两次采样一次在全部探针请求之前、一次在之后（中间隔着全部 87 组请求，非连续读取），四轮探针两端均为 (1,1)；独立连接 `LISTEN candle_updated` 在全部探针期间用 `NOTIFY review_complete` 标记计notify数为 0；DST 样本（唯一行情 `open_time` UPDATE 为 `2026-11-01T06:25:00Z`，查询后 finally 恢复）两端 lag 均落在请求前后 UTC 秒算出的界内且 `latestOpenTime`=2026-11-01T06:25:00Z、`missingBarsIn72h`=864。
- **首版 NY 探针时区事故与更正（如实登记）。** 首版 before-NY/after-NY 两次运行漏设 `PIR17_PY_SESSION_TZ`，JSON 记录的会话时区为 UTC，这两份输出及对应 `run-20261126T204536Z-9d4863`、`run-20261126T205021Z-fb2fd8` 已删除。更正路径：把 `router_ingest.py` 临时逐字还原到本轮修改前内容（`sha256sum` 实测等于派工固定的 `c8283f180f82…`，未使用 git stash/checkout）→ 带环境变量重跑 `probe-before-newyork`（tz=America/New_York、9 组不一致、rc=1）→ 从备份恢复修复版本（SHA 复核 `9d15678d…`、复跑 25 项检查点单测确认）→ 带环境变量重跑 `probe-after-newyork`（tz=America/New_York、parity、rc=0）。before-UTC 与 after-UTC 两轮不受影响（UTC 本就是默认会话）。

## 本轮必达结果自验

| 本轮必达项 / 批次 AC | 验证入口、输入与命令 | 预期与实测结果 | 判定 | 证据位置 |
|---|---|---|---|---|
| AC-1/4 重复已知字段绑定（评审 6 份原文） | 仓库根 `runtime/python/.venv/bin/python -B pir/.../iterations/016/evidence/reviewer-checkpoints.py pir/.../iterations/017/evidence/before.json`（修复前）与 `.../after.json`（修复后），stdout+退出码分别存 `before.txt`/`after.txt` | 修复前：81 项基线通过、`Different responses: ['invalid then valid venue', 'invalid then valid symbols']`、退出 1，Python 两例 200 BTCUSDT（Java 均 400 `VALIDATION_ERROR`/`Invalid crypto marketdata JSON`）；修复后：81 项基线通过、`Different responses: []`、退出 0，Python 两例均 400 与 Java 逐字一致；合法重复两例与单例 200 BTCUSDT | PASS | `evidence/before.json`、`evidence/before.txt`、`evidence/after.json`、`evidence/after.txt` |
| AC-1/4 同类补充矩阵（X 组 25 组 + K 组 6 组，原始字节正文） | 探针 `runtime/python/.venv/bin/python -B pir/.../iterations/017/evidence/probe-duplicates-r17.py <输出>.json`，未修改代码先跑 `probe-before-utc`/`probe-before-newyork`（`PIR17_PY_SESSION_TZ=UTC` / `America/New_York`），修复后跑 `probe-after-utc`/`probe-after-newyork`，两端各打 87 组并逐组比对 `(status, code, message)` 或 `(status, [[symbol, instrumentId]…])` | 修复前 9 组不一致（R3/R4、X1/X3/X5/X6/X7/X8/X16，UTC 与 NY 完全相同；X6 为 Python 报业务消息 `venue must be BINANCE or OKX` 而 Java 报不可读）；修复后四轮 `matrix_parity=true, matrix_mismatches=[]`：X1–X8/X16/X19/X24 → 两端 400 不可读（绑定先于业务校验），X9–X15/X20–X22/X25 → 最终值语义（含 X21 最终词法 `1E2`、X12 重复品种、X15 null 终值），X17/X18 未知字段忽略；K1/K2/K3 → 两端 400 `venue must be BINANCE or OKX`（键名大小写敏感）、K4/K5 → 400 不可读、K6 → 200 BTCUSDT | PASS | `evidence/probe-before-utc.json`、`evidence/probe-before-newyork.json`、`evidence/probe-after-utc.json`、`evidence/probe-after-newyork.json`（`case_details` 逐项含原始请求与两端响应）、`evidence/probe-*-utc.txt`、`evidence/probe-*-newyork.txt` |
| AC-1/3/4 时间（DST 样本，真实双端） | 探针内置 DST 样本：UPDATE 唯一行情 `open_time` 为 `2026-11-01T06:25:00Z` → 查询 → finally 恢复；记录 `latestOpenTime`、`missingBarsIn72h`、`lagSeconds` 与请求前后 UTC 秒界 | 四轮探针两端均 `latest=2026-11-01T06:25:00Z`、`missing=864`、`in_range=true`、`dst_parity=true`（修复前 UTC lag Java/Python=2211253/2211256，NY=2211783/2211786；修复后 UTC=2211609/2211613，NY=2211829/2211833，界随请求时刻移动）；既有 DST 单测未动 | PASS | `evidence/probe-after-utc.json`、`evidence/probe-after-newyork.json`（`DST historical checkpoint`）、`evidence/probe-before-*.json`（修复前对照） |
| AC-3/4 只读性 | 每轮探针：行数 SQL 采样一次在全部 87 组请求前、一次在后（期望 (1,1)）；独立连接 `LISTEN candle_updated`+`LISTEN review_complete`，探针结束后标记计数；评审脚本末尾两端 final counts | 四轮探针两端 `rows before probes`=(1,1)、`rows after probes`=(1,1)、`notifications during standalone probes`=0、`readonly_parity=true`；两轮评审脚本 final read-only counts (1,1) | PASS | `evidence/probe-after-utc.json`、`evidence/probe-after-newyork.json`（`rows before/after probes`、`notifications during standalone probes`）、`evidence/after.txt`（final read-only counts） |
| AC-1/3/4 客户端与回归 | 每轮探针/评审脚本内含真实 `TradePulseIngestClient` 空查→写入→再查流程（各 81 项基线断言）；定向回归 `runtime/python` 下 `.venv/bin/python -B -m pytest -q -s tests/test_public_api_checkpoints.py tests/test_public_api_ingest.py tests/test_pir11_suite_cleanup.py tests/compat -p no:cacheprovider`；`/candles` 完整套件 `PIR_EVIDENCE_ROOT=pir/.../017/evidence runtime/python/.venv/bin/python -B pir/.../009/evidence/run_ingest_suite.py` | 四轮探针 + 两轮评审脚本基线各 81 项 PASS、`baseline_failures=[]`；定向回归 63 passed 退出 0（既有 21 + 本轮 4 个检查点用例等），打印 `contract coverage: 31/100 implemented, 69 remaining (api_v1=67, internal_v1=2)`；`/candles` 套件 `SUCCESS elapsed=30.0s`、退出 0、`checked_ports=6 listening_after_cleanup=0` | PASS | `evidence/pytest-targeted.txt`、`evidence/candles-suite.txt`、`evidence/run-20261126T205402Z-425016/`（套件运行目录）、`evidence/probe-*.json`（`baseline_pass_checks`） |
| （无 PG 全量回归） | `runtime/python` 下 `.venv/bin/python -B -m pytest -q -p no:cacheprovider` | `1 failed, 430 passed, 20 skipped`：唯一失败为既有 `tests/test_live_okx.py::test_parse_okx_spot_symbol_keeps_hyphen`（历轮在案），无新增失败（第 16 轮为 426 passed，本轮 +4 为新增检查点用例） | PASS | `evidence/pytest-full.txt` |
| （可选）一次性 PG16 全量 pytest | 参照第 16 轮 `full-regression.sh` 复制一份到本轮 evidence 再运行 | 时间允许才做；该可选检查本轮未执行，标 SKIPPED（第 16 轮的 PG16 全量同样包含本轮改过的 `tests/test_public_api_checkpoints.py`）。被改动的 `/checkpoints` 解析与绑定路径已由定向回归、无 PG 全量，以及在真实 PG16 临时集群上、UTC 与 America/New_York 两种会话时区下的真实双端探针（每轮每端 87 组）覆盖 | SKIPPED（可选检查） | 第 16 轮在案记录 `../016/evidence/pytest-full-pg16.txt`；本轮覆盖入口见上两行 |
| （进程与工作区清理） | 每次套件/探针结束后 `ls -d /tmp/pir11_work_*` 与 `ss -ltnp` 检查 | 六次双端运行（评审 before/after、探针 before-UTC/before-NY/after-UTC/after-NY）与 `/candles` 套件后 `/tmp/pir11_work_*` 均为空；除本机常驻 8091 uvicorn 与系统 postgres 5432 外无本次启动的 postgres/uvicorn/java 监听；各次运行日志含 `listening_after_cleanup=0` | PASS | 各运行 `cleanup done … listening_after_cleanup=0` 行（`evidence/before.txt`、`evidence/after.txt`、`evidence/probe-*.txt`、`evidence/candles-suite.txt`） |
| （B 主会话执行验收复跑） | 定向回归（`runtime/python` 下 `.venv/bin/python -B -m pytest -q -s tests/test_public_api_checkpoints.py tests/test_public_api_ingest.py tests/test_pir11_suite_cleanup.py tests/compat -p no:cacheprovider`，主会话终端在最终源码上复跑，未单独存文件，结果同 `evidence/pytest-targeted.txt`）；评审复现脚本 → `evidence/after-acceptance.json`/`after-acceptance.txt`；探针 UTC 会话 → `evidence/probe-acceptance-utc.json`/`probe-acceptance-utc.txt`（运行目录 `evidence/run-20261126T210024Z-b950fa/`）；探针 America/New_York 会话 → `evidence/probe-acceptance-newyork.json`/`probe-acceptance-newyork.txt`（运行目录 `evidence/run-20261126T210100Z-a3cbe4/`） | 定向 `63 passed`、退出 0、`contract coverage: 31/100 implemented, 69 remaining`。评审脚本 81 项基线通过、`Different responses: []`、`reviewer-rc=0`、`cleanup done … checked_ports=4 listening_after_cleanup=0`：6 份原文两端逐项相同（单例与两例合法重复两端 200 BTCUSDT；`invalid then valid venue`、`invalid then valid symbols`、`valid then invalid venue` 两端均 400 `VALIDATION_ERROR` / `Invalid crypto marketdata JSON`）。UTC 探针 `matrix_parity=true`、`mismatches=[]`（R 6、X 25、K 6、回归 50 四组两端逐项相同）、`dst_parity=true`、`readonly_parity=true`、基线 81 PASS、`probe-utc-rc=0`：DST Java lag 2212252、Python lag 2212256，均 `in_range=true`、`excess_range` [0, 0]、`latestOpenTime`=`2026-11-01T06:25:00Z`、`missing`=864。NY 探针同样全部通过、`probe-ny-rc=0`：DST Java lag 2212288、Python lag 2212291，均 `in_range=true`；两轮两端行数均为探针前 (1,1) → 探针后 (1,1)，探针期间通知 0；三次运行后 `/tmp/pir11_work_*` 为空。验收另核对：派工固定的 9 个文件中本轮未改的 7 个摘要不变（`crypto_ingest_service.py` `8d512cad…`、`store.py` `26cedd3c…`、`test_public_api_ingest.py` `541932c5…`、`backlog.json` `35bdcab0…`、`test_contract_coverage.py` `f5f966a7…`、`016/evidence/reviewer-checkpoints.py` `0d5e6d2c…`、`016/evidence/probe-checkpoints-r16.py` `7c4ad0a5…`），暂存区为空，HEAD 不变，`workspace.current_dirty_files` 64 项与 `git status --short` 逐项一致（23 M + 41 ??） | PASS | `evidence/after-acceptance.json`、`evidence/after-acceptance.txt`、`evidence/probe-acceptance-utc.json`、`evidence/probe-acceptance-utc.txt`、`evidence/run-20261126T210024Z-b950fa/`、`evidence/probe-acceptance-newyork.json`、`evidence/probe-acceptance-newyork.txt`、`evidence/run-20261126T210100Z-a3cbe4/`、`evidence/pytest-targeted.txt` |

补充说明：探针 87 组/端/轮 = R 6 + X 25 + K 6 + 回归 50；四轮探针两端各 87 组共 696 次探针请求，外加评审脚本 6 组 × 两端 × 两轮。所有双端套件串行运行；证据中的错误消息、状态码与业务值均与 JSON 内记录逐项核对后写入本表。

## 相对于提示词的偏离

- **首版 NY 探针漏设 `PIR17_PY_SESSION_TZ`**（before-NY 与 after-NY 实际以 UTC 会话运行）：已删除误标的 4 份输出（`probe-before-newyork.json/.txt`、`probe-after-newyork.json/.txt` 首版）与 2 个孤儿运行目录（`run-20261126T204536Z-9d4863`、`run-20261126T205021Z-fb2fd8`），通过临时还原路由（SHA 核对）后重新取证。现存的 `probe-before-newyork.*`/`probe-after-newyork.*` 与对应 `run-20261126T205234Z-5d4f54`、`run-20261126T205322Z-cb100a` 均为真实 America/New_York 会话运行。该偏离及更正已在「关键决策」登记。
- 可选 PG16 全量回归未执行（SKIPPED，理由见上表）；其余必达项与派工一致，X 组与 K 组的 Java 实测均与派工预期相符（K 组落入「保持精确匹配、不改」分支）。

## 未解决问题与风险

- **`/candles` 的 DTO 绑定同类差异（本轮范围外，未改）**。第 16 轮已登记的观察仍适用：`venue:{}`、`candles[0].symbol:{}`、`transport:["REST"]`、`symbol:1e2` 数字词法、`candles:"BTCUSDT"`/`candles:["BTCUSDT"]` 等异常输入两端状态码或错误文本不同；`/candles` 空请求体与 Spring 默认 400 的既有差异（第 15 轮在案）。本轮未触碰 `/candles` 路由。
- 可选无 PG 全量的唯一失败 `test_live_okx` 为历轮在案既有失败，未修复（不在本轮范围）。
- 双端对照的动态 lag 界依赖同机时钟（沿用第 15 轮约定）；DST 断言另有冻结时钟单测与固定 06:40Z 对照兜底（第 16 轮引入，未动）。
- HTTP 映射仍为 31/100，批次完整发版标准 0/7，其余差异按批次 backlog 跟踪。

## 建议评审重点

1. `router_ingest.py` 的重复字段绑定：`_CheckpointObject`（`members` 保留出现列表）+ `_parse_checkpoint_payload` 的 `object_pairs_hook` + `_has_unbindable_known_member` 逐项校验 + 路由先绑定后服务的顺序；`/candles` 路由逐字未动（该文件为未跟踪文件，`git diff` 不适用，可逐段对照 `/candles` 路由函数体与第 16 轮报告登记的摘要 `c8283f180f82…` 所对应版本）。
2. K 组 Java 实测值（键名大小写敏感：K1/K2/K3 → 400 `venue must be BINANCE or OKX`，K4/K5 → 400 不可读，K6 → 200）与单测 `test_unknown_members_and_key_case_variants_stay_ignored_like_jackson` 的固化是否一致。
3. 证据链：`before.json`（2 组不同响应、退出 1）→ 修复 → `after.json`（零差异、退出 0）；四份探针 JSON 的 `matrix_mismatches`（修复前各 9 组、修复后空）、`dst_parity`、`readonly_parity` 与 `case_details` 中每项原始请求；NY 两轮为事故更正后的重跑（时区字段 America/New_York）。
4. 新增 4 个单测全部使用原始字节正文（`raw_body=`），覆盖评审 6 份原文、X1–X8/X16/X19/X24 逐次绑定失败、X9–X15/X20–X22/X25 最终值语义；既有 21 个用例断言未动（定向 63 passed）。
5. 契约计数保持 31/100（`evidence/pytest-targeted.txt`），无 PG 全量仅有历轮已知 `test_live_okx` 失败，`/candles` 套件 SUCCESS 且端口清理为 0。
