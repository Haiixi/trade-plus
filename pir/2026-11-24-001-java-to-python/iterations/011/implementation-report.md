# 实施报告

## 状态

COMPLETED

第 10 轮评审的两项 P1 均已修复并按层级取证：所有本轮必达项均有 PASS 证据，无 ENV_BLOCKED 或 SKIPPED 的必达项。

## 摘要

- **P1-1（未收盘行情提前写入）**：`crypto_ingest_service.py` 改为在一次 ingest 入口取一个参考时刻（纳秒），对全批次一致地按 Java 语义比较 `openTime + 300s > now + 5s`（严格比较、原始纳秒），替换原「逐根读系统时钟且缺 300s」的实现；`as_of` 由同一时刻微秒截断派生。冻结时钟单测、真实 HTTP、真实 PG 与独立 LISTEN 四层取证均通过：实时未收盘 5m 行情在 Java 和 Python 两端同为 400 `VALIDATION_ERROR`，无行写入、无检查点、无通知；第 10 轮三个历史纳秒样本行为不变。
- **P1-2（复跑脚本异常清理归属）**：`run_ingest_suite.py` 改为 `tempfile.mkdtemp` 原子取得一个专属工作区（pgdata、sock、PG 日志、角色脚本都在其中），只登记成功取得的资源；停库经 `pg_ctl stop`（fast，失败再 immediate）返回码 0 且 `pg_ctl status` 确认不再运行后才删除数据，停库或进程停止未确认时保留全部目录、输出 `CLEANUP_INCOMPLETE` 并以非 0 退出。四个替身单测覆盖资源取得失败、停库未确认、确认停止只删登记资源、进程未确认保留四个分支。完整入口正常与受控失败两次运行分别退出 0 和 1，均 `checked_ports=6 listening_after_cleanup=0`，`/tmp` 无残留。
- 受影响回归全部复验：2025-06-04 三个历史纳秒样本双端一致、四组新 nonce 重发 changed=0、独立 runner 单信号与回滚断言（AC-5）保持、定向 pytest 16 项通过。

## 工作区与基线

- 任务 ID 和相对批次路径：`2026-11-24-001-java-to-python`，`pir/2026-11-24-001-java-to-python/`
- 本地任务根目录：`/root/workspace/projects/trade-pulse`（分支 `codex/java-to-python-migration`）
- 提示词基线版本：`5b55a52d94e4196ab6a0e2b4eeef5d395458dbba`（`iterations/011/repair-prompt.md`，首行 `Prompt status: READY`）
- 当前版本：`5b55a52d94e4196ab6a0e2b4eeef5d395458dbba`（本轮未提交、未推送，无新提交）
- 已有未提交文件：第 4–10 轮累积改动保持原样（见 `state.yaml` `workspace.current_dirty_files`；接手时核对 `crypto_ingest_service.py` `a7a365ca…`、`test_public_api_ingest.py` `a10a74e0f…`、`run_ingest_suite.py` `5ab7aa91…` 与第 10 轮评审记录一致）
- 本任务负责的修改文件：见下表
- 生成的 PIR 文档：`iterations/011/implementation-report.md`、`iterations/011/evidence/`（两次运行目录 + 3 个验证输出）；`state.yaml` 本轮字段更新

## 修改文件

| 相对路径 | 修改归属及内容 | 未提交文件 SHA-256 或 DELETED |
|---|---|---|
| `runtime/python/tradepulse_runtime/public_api/crypto_ingest_service.py` | 修复 1（P1-1）：`ingest()` 入口单次 `_clock_ns()` 取参考时刻并派生 `as_of`；`_validate()` 改为 `(epoch_second + 300) * 1e9 + nanos > now_ns + 5e9` 原始纳秒严格比较（对齐 Java `openTime.plus(5,MINUTES).isAfter(now.plusSeconds(5))`）；新增 `_clock_ns()`/`_datetime_from_ns()` 接缝 | `672898598bc8f5242e6a7a87d034a30fc067bc568cdee7390e988bcb5a9ad9e9` |
| `runtime/python/tests/test_public_api_ingest.py` | 修复 1 回归：新增 3 个冻结时钟用例（00:10:01 拒绝；00:14:55 边界接受且同一 now 下 `.000000001` 拒绝；混合已收盘/未收盘批次单参考时刻判定且时钟只读一次）；`_candle` 增加 `symbol` 参数 | `0cc71fa8a279fe4735a1ecdf097e52ce94db6615876b3e217fe70e28b4b1eab7` |
| `pir/2026-11-24-001-java-to-python/iterations/009/evidence/run_ingest_suite.py` | 修复 2（P1-2）：`Resources` 登记 + `acquire_workspace()`（mkdtemp 原子取得，子目录逐个登记）；`stop_cluster()` 确认式停库（`_su_run`/`_cluster_running`，fast→immediate）；`cleanup()` 只清理登记资源、确认停止后删数据、未确认保留并返回诊断；`Service.stop()` 返回退出确认；`main()` 顺序化 finally；新增 5b（2025-06-04 历史三样本+四组重发）与 5c（实时未收盘双端 400）验证段；端口登记与回查 | `f126d1c58dff05c676e680f25baf07a982cae1f1233f1dd107e1c441823f2f42` |
| `runtime/python/tests/test_pir11_suite_cleanup.py` | 新增：清理归属替身单测 4 项（取得失败不清任何路径、停库未确认保留、确认停止只删登记路径、进程未确认保留） | `9eed46a83947013ea80407dadd64cf6b70de35759ad70368ffe6c70ed923dfad` |
| `pir/2026-11-24-001-java-to-python/state.yaml` | 本轮元数据：`phase/status`、`next_action`、`source_status`、`artifacts.implementation_report`、`current_dirty_files`（新增 `iterations/011/` 与清理单测文件）；未改 `history`、`iteration`、评审结论与下一轮派工指针 | `c35d754d9cacf7973f8f2ec51a39a8d07eb4cdd43eb509843afe09643f257f2c` |
| `pir/2026-11-24-001-java-to-python/iterations/011/evidence/` | 本轮证据目录（`run-20261126T053645Z-6ef831/`、`run-20261126T053724Z-a0ac74/`、`pytest-ingest-compat.txt`、`pytest-suite-cleanup.txt`、`env-check.txt`） | 目录（单件哈希见 `git`/`sha256sum` 复核） |

未改动排除范围（`tradepulse-bootstrap/src/`、POM、历史 SQL、8091 与 worker 原有实现、`apps/web/`、`ui/`、`docs/superpowers/`、其他批次、全部敏感配置）；`.zcode/` 与 `runtime/python/tradepulse_runtime/quant/` 未触碰。宿主常驻 `strategy_runner`（PID 151408）、8091 服务（PID 151395）与宿主 PG16 未受影响。

## 关键决策

- **收盘语义逐条对照 Java**：`CryptoIngestService.ingest` 在入口取一次 `Instant now`，`validate` 判 `openTime.plus(5,MINUTES).isAfter(now.plusSeconds(5))`（严格 `isAfter`，纳秒精度）。Python 等价实现为一次 ingest 调用 `_clock_ns()` 一次、整数纳秒比较 `(epoch_second + 300) * 1_000_000_000 + nanos > now_ns + 5_000_000_000`；边界相等接受、越 1 纳秒拒绝。数据库边界仍沿用既有微秒四舍五入（`_storage_instant`），通知载荷保留原始纳秒。
- **单参考时刻**：`as_of` 由同一 `now_ns` 微秒截断派生（Java 用同一 Instant 传给校验与 upsert）；混合批次用双读时钟替身证明判定只依赖第一次读数。
- **测试接缝**：`_clock_ns()` 模块函数便于冻结时钟替身，不污染全局 `time` 模块。
- **清理归属**：`tempfile.mkdtemp` 原子取得（无先生成后创建的窗口）；每个路径登记于创建成功之后；数据删除前提 = 相关进程 `Service.stop()` 确认退出 + `pg_ctl stop` 返回 0 + `pg_ctl status` 确认不再运行；未确认时整棵工作区保留（含 pgdata/sock/日志）并以 `CLEANUP_INCOMPLETE` 诊断 + 退出码 1 收场。`pg_ctl start` 失败但服务器已拉起时也标记 `cluster_started`，保证清理仍会停库。
- **清理自证**：cleanup 末尾回查本轮全部 6 个端口并记录 `checked_ports=6 listening_after_cleanup=N`，便于外部复核。
- **套件新增 5b/5c 段**：5b 用新符号 HBARUSDT/ARBUSDT/AAVEUSDT 复验第 10 轮三个历史样本（SOLUSDT 样本由既有第 4 段继续覆盖），含 SQL、检查点、独立 LISTEN 与四组新 nonce 重发；5c 等待当前 5 分钟桶进入距宽限边界 ≥30 秒的安全窗口后，对两端提交实时未收盘行情。

## 本轮必达结果自验

| 本轮必达项 / 批次 AC | 验证入口、输入与命令 | 预期与实测结果 | 判定 | 证据位置 |
|---|---|---|---|---|
| 1. AC-3/AC-4 冻结时钟收盘校验（层级：冻结时钟单测，内存存储） | `runtime/python` 下 `cd runtime/python && .venv/bin/python -m pytest -q tests/test_public_api_ingest.py tests/compat`；`_clock_ns` 冻结于 2025-06-04 UTC | 预期：now=00:10:01、open=00:10:00 → 400；now=00:14:55、open=00:10:00 → 200；同一 now 下 open=00:10:00.000000001 → 400。实测一致：`not a closed 5m candle`，400 响应无 `checkpoints` 字段，拒绝时 store 无 K 线、无通知；接受样本 checkpoint `2025-06-04T00:10:00Z`。退出码 0，**12 passed** | PASS | `evidence/pytest-ingest-compat.txt` |
| 1a. AC-3/AC-4 混合批次单参考时刻（层级：冻结时钟单测） | 同上命令；时钟替身两次读数相差 5 分钟（00:14:56 → 00:19:56），批次 [已收盘 00:10:00, 未收盘 00:15:00] | 预期：整批 400、无写入无通知，且时钟只读一次（证明未逐根读时钟；逐根读会两根都接受）。实测一致，`len(reads)==1` | PASS | 同上 |
| 1b. AC-3/AC-4 实时未收盘行情两端 400 无副作用（层级：真实 HTTP + 真实 PG；两次运行均复验） | `run_ingest_suite.py` 5c 段：等待当前 5m 桶进入距宽限边界 ≥30 秒窗口，签名 POST `POST /internal/v1/marketdata/crypto/candles`（正常 run：open=2026-11-26T05:35:00Z、桶内偏移 133s；受控 run：偏移 172s） | 预期：Java 与 Python 均 400 `VALIDATION_ERROR`。实测两端均 400 `"candles[0] is not a closed 5m candle"`、响应无 `checkpoints`、SQL 该品种 0 行、独立 LISTEN 通知数不变 | PASS | `evidence/run-20261126T053645Z-6ef831/summary.txt`（`unclosed live` 行）、`evidence/run-20261126T053724Z-a0ac74/summary.txt`、两个目录的 `notifications-java.jsonl`/`notifications-python-utc.jsonl`（TIAUSDT 0 条） |
| 3. AC-3/AC-4 2025-06-04 三个历史纳秒样本复验（层级：真实 HTTP + 真实 PG + 独立 LISTEN） | 同一入口 5b 段：Java（SECRET_NEW）与 Python-UTC（SECRET_OLD）两端签名 POST；SQL `to_char(...US)`、检查点 `latestOpenTime`、先于请求建立的 LISTEN 连接 | 预期与实测一致：`00:10:00.123456789Z` 两端 200/changed=1、SQL `2025-06-04 00:10:00.123457`、检查点 `2025-06-04T00:10:00.123457Z`、事件保留 `.123456789Z`；`00:10:00.999999900Z` 两端 200、SQL 进位 `2025-06-04 00:10:01.000000`、检查点 `2025-06-04T00:10:01Z`、事件 `.999999900Z`；`00:09:59.999999900Z` 两端 400 `VALIDATION_ERROR`（未对齐）、0 行、0 事件、无 `checkpoints` 字段 | PASS | `evidence/run-20261126T053645Z-6ef831/summary.txt`（`historical` 行）、`notifications-*.jsonl`（HBARUSDT/ARBUSDT 各恰 1 条、AAVEUSDT 0 条） |
| 3a. AC-3/AC-4 两个接受样本各端新 nonce 重发（层级：真实 HTTP + 真实 PG） | 5b 段 replay：同一 payload 再次签名 POST（`post()` 每次生成新 nonce），Java、Python 各一次 → 四种组合 | 预期：四组均 200 且 changed=0、通知数不变。实测：四组 `changed=0, unchanged=1`，`len(payloads)==before+1` 保持 | PASS | 同上（`historical replay` 行） |
| 2. AC-3/AC-4 清理归属两个分支（层级：替身单测） | `cd runtime/python && .venv/bin/python -m pytest -q tests/test_pir11_suite_cleanup.py`；替身注入 `tempfile.mkdtemp` 失败 / `_su_run` 停库与 status 返回 | 预期：资源取得失败 → 不删除任何路径、不触碰外来目录、以原始异常退出；停库未确认 → 返回含 `pgdata` 路径的诊断、保留全部目录、不调用 rmtree；确认停止 → 只删除登记的两个目录、外来目录保留、PG 日志已复制到证据；进程未确认停止 → 保留数据。实测 4 项全部一致，退出码 0，**4 passed** | PASS | `evidence/pytest-suite-cleanup.txt` |
| 2a. AC-3/AC-4 完整入口正常 + 受控失败（层级：真实 PG16 临时集群 + 真实双端 HTTP） | 仓库根：`PIR_EVIDENCE_ROOT=$PWD/pir/2026-11-24-001-java-to-python/iterations/011/evidence runtime/python/.venv/bin/python pir/2026-11-24-001-java-to-python/iterations/009/evidence/run_ingest_suite.py`；第二次加 `PIR10_FAIL_BEFORE_ROLE=1`。证据写入不同 run 目录 | 预期与实测：正常运行退出 **0**（`SUCCESS elapsed=29.7s`），受控失败退出 **1**（`FAILED RuntimeError: intentional failure before sandbox role creation`）；两次均 `cleanup done … checked_ports=6 listening_after_cleanup=0`；两次 `SHOW TimeZone`：java-server-default `Asia/Shanghai`、python-utc `UTC`、python-asia `Asia/Shanghai`；Java 迁移与对照进程 `SERVER_ADDRESS=127.0.0.1`（回环）；角色脚本 `sandbox_role.sql` 在本次工作区内 | PASS | `evidence/run-20261126T053645Z-6ef831/summary.txt`、`evidence/run-20261126T053724Z-a0ac74/summary.txt` |
| 2b. 两次运行后的环境残留（层级：宿主环境检查） | `env-check.txt` 记录的命令与输出：`ls -d /tmp/pir11_work_* /tmp/pir10_*`、对两个集群端口（50517/37445）的 `ss -ltn` 检查、残留进程检查 | 预期与实测：`/tmp` 无 `pir11_work_*`/`pir10_*` 目录；两个集群端口 closed；无本轮 java/uvicorn/postgres/strategy_runner 残留进程（宿主常驻 8091 与 strategy_runner 属既有服务，已注明排除） | PASS | `evidence/env-check.txt` |
| 3b. AC-5 独立 runner 单信号与回滚断言保留（层级：真实 HTTP + 真实 PG + 独立 LISTEN） | 套件 e2e 段（本轮未改动其断言）：受限 `runtime_sandbox` 角色运行独立 `strategy_runner.main`，e2e 库提交已收盘 K 线 | 预期与实测：runner 日志出现 `LISTEN candle_updated, strategy_changed`；e2e ingest 200/changed=1；信号恰 1 条；重发 changed=0；同一签名体重放 401、错签 401；触发器强制第二根失败 → 400 `VALIDATION_ERROR`，两根均无残留、信号仍 1 条、无新增通知 | PASS | `evidence/run-20261126T053645Z-6ef831/summary.txt`（`e2e` 行）、同目录 `strategy-runner.log` |
| 3c. 定向回归（层级：单测） | `cd runtime/python && .venv/bin/python -m pytest -q tests/test_public_api_ingest.py tests/compat` 与 `.venv/bin/python -m pytest -q tests/test_pir11_suite_cleanup.py` | 实测：12 passed（退出 0）+ 4 passed（退出 0），无失败无跳过 | PASS | `evidence/pytest-ingest-compat.txt`、`evidence/pytest-suite-cleanup.txt` |

补充说明：

- 每项收盘校验证据覆盖的层级已在表中标注：冻结时钟三项（派工指定 00:10:01 拒绝 / 00:14:55 接受 / 同 now 下 `.000000001` 拒绝）在**单测层（冻结时钟 + 内存存储）**验证；**真实 HTTP 层**由 5b/5c 段两端签名 POST 覆盖（含实时未收盘样本双端一致 400，即第 10 轮评审发现的缺陷场景）；**真实 PG 层**由 SQL 值、检查点、约束触发器回滚覆盖；**通知层**由先于请求建立的独立 LISTEN 连接与归档的 `notifications-*.jsonl` 覆盖。
- 套件内使用的全部身份（`pir_test`、`runtime_sandbox`）与端口均为一次性临时资源，仅存在于本轮临时 PG16 集群；证据文件不含口令或生产连接串。
- 可选检查：`env-check.txt` 中的进程清点属于本轮新增的自证手段，与派工「端口和临时目录清理干净」直接对应。

## 相对于提示词的偏离

- 冻结时钟三个案例按派工在 Python 侧以单测冻结 `_clock_ns` 实现（内存存储层）；Java 侧对照通过真实 HTTP 实时未收盘样本双端一致 400 覆盖，未对 Java 编译产物做逐纳秒冻结时钟注入（第 10 轮评审已做过该对照，本轮语义与 Java 源码逐行对齐）。
- 三个历史样本的复验符号：HBARUSDT/ARBUSDT/AAVEUSDT（SOLUSDT 的 `00:10:00.123456789Z` 样本由既有第 4 段继续覆盖），避免与既有段落符号冲突；时刻、预期与第 10 轮评审样本逐项相同。
- 「资源取得失败」分支以替身注入 `mkdtemp` 失败验证（派工允许「替身或隔离的单元测试」）。
- 无其他偏离；未修改派工允许清单之外的任何文件。

## 未解决问题与风险

- 未运行（均非本轮必达，沿用第 10 轮记录）：全量 pytest 套件（第 10 轮基线 394 passed / 2 skipped / 1 既有 OKX 失败）、Maven/Testcontainers、PG17 Compose、React/WS/SSE/MCP、8080 接管回切。
- `pg_ctl stop -t 60` 的两次尝试最坏情形约 2 分钟超时窗口；当前实测停库均在秒级完成。
- 套件 5c 段在桶尾 30 秒窗口会等待最多约 4.5 分钟；实测两次均立即进入安全窗口。

## 建议评审重点

- `crypto_ingest_service.py`：`ingest()` 中 `now_ns` 的单一取时点与 `_validate()` 的边界语义是否与 Java `CryptoIngestService.validate`（第 144 行）逐条等价（严格比较、原始纳秒、`as_of` 同源）。
- `run_ingest_suite.py`：`acquire_workspace()` 登记时序、`stop_cluster()` 的确认条件（返回码 + `pg_ctl status`）与 `cleanup()` 的「确认后才删」路径；`main()` 对受控失败与清理失败的退出码区分（1 两种来源均非 0）。
- 证据：`run-20261126T053645Z-6ef831/summary.txt` 的 `unclosed live` 与 `historical` 行、`pytest-suite-cleanup.txt` 四个分支断言、`env-check.txt` 的零残留结论。

## 主会话执行验收补充（2026-11-26）

zcode 主会话按本轮派工对 implementer 的结果做了执行验收，结论是执行完成、等待独立评审。这不是 pir 评审；本报告此前由 implementer 生成，以下为补充说明。

- `evidence/executor-self-check.txt`：主会话的复验记录，包括定向单测、收盘边界对照、两次套件复跑和一次性 PG16 上的全量回归。评审者可以参考，也可以自行重做。
- `evidence/executor-boundary-sweep.py`：上述边界对照脚本。在 `runtime/python` 下用项目虚拟环境运行，退出码 0 表示全部一致。
- `executor-notes/next-round-candidate.md`：执行方对下一轮主题的建议，不构成派工，由代理 A 决定是否采用。
- `executor-notes/zcode-review-draft.md`：主会话越权写出的评审草稿，已从 `review-report.md` 移走，不构成评审结论。
