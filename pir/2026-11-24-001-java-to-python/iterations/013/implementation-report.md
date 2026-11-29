# 实施报告

## 状态

COMPLETED

第 12 轮评审的两项 P1（F2 迁移进程停止重试、F3 监听线程退出确认）均先复现、后修复、再复验；本轮必达项全部有 PASS 证据，无 ENV_BLOCKED 或 SKIPPED 的必达项。可选的一次性 PG16 全量回归已对最终版本重跑并留证。

## 摘要

- **F2（迁移进程停止重试）**：`run_ingest_suite.py` 的 `Service.stop()`（L349-374）改为对同一实例可重复调用：terminate 等待（15s）与 kill 等待（5s）均超时时立即返回 False 且**不关闭日志句柄**；确认退出后才一次性 flush+close（带 `closed` 保护）。返回值始终基于 `proc.poll()` 的实际退出状态，因此首次失败后进程已退出的场景，清理重试能确认退出、安全收尾日志并放行集群停止与目录回收；进程仍未退出则保持未确认、保留目录。
- **F3（监听线程退出确认）**：`Listener.stop_listener()`（L327-338）在 `join(timeout=5)` 返回后检查 `is_alive()`，仍存活则抛出 `RuntimeError`。`cleanup()` 现有的逐项容错将监听器名称与错误记入 `cleanup_errors`，继续完成其余监听器、服务和 PG 集群的停止动作，保留恢复目录，并使完整入口返回非 0（`CLEANUP_INCOMPLETE` 携带监听器名与保留路径）。
- **回归**：`test_pir11_suite_cleanup.py` 新增 4 个用例（L226-283 两个真实边界替身、L688-897 四个用例），其中 F2 两个用例使用**真实 `Service`**（真实日志文件句柄、真实 `stop` 方法、真实 SIGTERM/kill/wait/poll 序列）配合**真实 `run_suite`/`cleanup`/`main` 控制流**，仅在外部进程边界与 su/pg_ctl/wait_health 边界替换；F3 两个用例使用**真实 `Listener`（`Thread` 子类）对象**（真实 `start`/`join`/`is_alive`/stop 事件），仅替换其读取动作，观察后释放并回收测试自己的线程。定向回归 36 项通过（原 32 + 新增 4）。完整入口正常退出 0、受控失败退出 1，两次各 6 端口关闭、专属工作区消失。可选一次性 PG16 全量回归 421 passed / 2 skipped / 1 既有失败（OKX，与第 10–12 轮基线一致）。

## 工作区与基线

- 任务 ID 和相对批次路径：`2026-11-24-001-java-to-python`，`pir/2026-11-24-001-java-to-python/`
- 本地任务根目录：`/root/workspace/projects/trade-pulse`（分支 `codex/java-to-python-migration`）
- 提示词基线版本：`5b55a52d94e4196ab6a0e2b4eeef5d395458dbba`（`iterations/013/repair-prompt.md` 首行 `Prompt status: READY`）
- 当前版本：`5b55a52d94e4196ab6a0e2b4eeef5d395458dbba`（本轮未提交、未推送，无新提交）
- 已有未提交文件：第 4–12 轮累积改动保持原样；接手时核对四个文件 SHA-256 全部与派工一致（`run_ingest_suite.py` 9b9e53b9…、`test_pir11_suite_cleanup.py` 83e07b96…、`test_public_api_ingest.py` 541932c5…、`crypto_ingest_service.py` ea3388bd…），暂存区为空，跟踪文件修改清单与派工一致（23 个）
- 本任务负责的修改文件：见下表
- 生成的 PIR 文档：`iterations/013/implementation-report.md`、`iterations/013/evidence/`（8 个验证文件 + 2 个入口运行目录）；`state.yaml` 本轮字段更新

## 修改文件

| 相对路径 | 修改归属及内容 | 未提交文件 SHA-256 或 DELETED |
|---|---|---|
| `pir/2026-11-24-001-java-to-python/iterations/009/evidence/run_ingest_suite.py` | F2：`Service.stop()`（L349-374）可重复调用——未确认退出提前返回 False 且保留日志句柄，确认退出后一次性 flush+close（`closed` 保护）；F3：`Listener.stop_listener()`（L327-338）join 超时后 `is_alive()` 检查并抛出诊断错误；模块 docstring（L10-20）补充两条清理语义 | `34529e07282486681fbf8e28029f627acd46a35de5faaa6fe7ebf8672fae0943` |
| `runtime/python/tests/test_pir11_suite_cleanup.py` | 模块 docstring 更新（round-13 覆盖说明）、`import signal/threading/types`；新增 `FakeChildProcess`（L226-254，外部进程边界：poll/send_signal/kill/wait 脚本化）与 `_install_pg_and_process`（L257-283，仅替换 suite 模块视角的 `subprocess.Popen`，`run`/`CompletedProcess`/`TimeoutExpired` 保持真实以支持真实 chgrp/chown）；新增 4 个 round-13 用例（L688-897）：真实 Service 首次停止超时→清理重试确认退出并回收（含克隆 0 次、重复调用断言）、真实 Service 始终未退出→保留目录并报告 migrate-java、真实监听线程 join 超时仍存活→入口非 0/报告名称与保留路径/其余监听器服务集群收尾继续/观察后回收线程、真实监听线程及时退出→正常回收 | `8c6caa276d2db53b48946b8c7a251c9902e3bf136a7e5c8254e2d06f06b4e83d` |
| `pir/2026-11-24-001-java-to-python/state.yaml` | 本轮元数据：`phase/status`、`next_action`、`blocker`、`workspace.current_revision`、`workspace.current_dirty_files`、本轮报告路径与 `artifacts.implementation_report`；未改 `history`、`iteration`、评审结论与派工指针 | `5263b1f124861a95e2f5c185f72bb875c6daa72baaf735c3ad1542a1db7dc80c` |
| `pir/2026-11-24-001-java-to-python/iterations/013/` | 本轮产物：`implementation-report.md` 与 `evidence/`（`review-lifecycle-before.txt`、`review-lifecycle-after.txt`、`pytest-ingest-compat-cleanup.txt`、`entry-runs-port-check.txt`、`entry-run-normal-stdout.txt`、`entry-run-controlled-stdout.txt`、`pytest-full-pg16.txt`、`full-regression.sh`（可选全量回归的归档脚本，实际执行副本仅 Flyway 日志路径不同，见头注）、两个入口运行目录 `run-20261126T105723Z-fa6b05/`（正常）、`run-20261126T105800Z-7a9835/`（受控失败）） | 目录（单件哈希可复核） |

未改动派工排除范围（`tradepulse-bootstrap/src/`、POM、历史迁移 SQL、业务 API 与 `runtime/python/tradepulse_runtime/` 其余实现、`apps/web/`、`ui/`、`docs/superpowers/`、其他批次、历史轮报告与证据、全部敏感配置）；`.zcode/` 与 `runtime/python/tradepulse_runtime/quant/` 未触碰；`iterations/012/evidence/reproduce-f1-f6.py` 未运行、未修改。宿主常驻 8091（PID 151395）、5432 端口 postgres（PID 381744）与既有 `strategy_runner`（PID 151408）未受影响（运行前后 `ss`/`ps` 比对一致）。

## 关键决策

- **F2 以「实际退出状态」为唯一放行依据**：`stop()` 的布尔结果一律取自 `proc.poll()`；超时路径提前 `return False`，日志句柄保留打开。这样同一实例的清理重试（进程此时已退出）走「确认→flush+close→True」，不再触碰已关闭的文件（原 `ValueError: I/O operation on closed file` 路径被消除）；始终未退出时句柄留待进程结束后由运行时回收，不误删恢复数据。正常路径（一次 SIGTERM 即退出）与修复前逐字节等价。
- **F3 挂在真实 `stop_listener` 契约上**：`join(timeout)` 到期正常返回是 Python 语义，必须显式查 `is_alive()`。选择在 `stop_listener` 内抛错而非在 `cleanup` 里重复判断：`cleanup` 现有「逐项容错、不跳过其余停止动作」的机制直接复用，名称与错误进入 `cleanup_errors`，`CLEANUP_INCOMPLETE` 保留目录并驱动 `main()` 返回 1；异常消息含 5s 超时值，便于诊断阻塞读取的真实场景（如 TCP 停滞）。
- **测试真实性边界**：F2 用例不使用第 12 轮的 `StubService`（预决结果替身），而是让真实 `Service` 在真实 `run_suite` 控制流里创建真实日志句柄并执行真实停止序列；只把 `subprocess.Popen` 换成脚本化假子进程（`FakeChildProcess`），并只替换 suite 模块视角的 `subprocess` 命名空间（`run`/`CompletedProcess`/`TimeoutExpired` 保持真实，工作区取得的 `chgrp`/`chown` 仍走真实 `subprocess.run`）。「进程随后退出」通过在 `cleanup` 入口包装器内翻转假子进程状态模拟，与 codex 复现脚本同一手法。F3 用例的真实 `Listener` 线程只有 `run`（读取动作）被替换为等待 `Event`，`start`/`join`/`is_alive`/stop 事件与清理全部真实；测试在观察后 `release.set()` 并 `join` 回收自己的线程，`blocked_read` 另有 30s 上界兜底。
- **受控失败的端口证据**：两次入口的 6 个端口分别从各进程日志的 Tomcat/Uvicorn 启动行与 summary 的 cluster port 提取（`entry-runs-port-check.txt`），退出后逐个 `connect_ex` 确认关闭。
- **全量回归环境修复**：pg_virtualenv 一次性 PG16 集群 TCP 默认 SCRAM 认证，与 jar/JDBC 和 psycopg 的无密码连接冲突；按验收套件自身 `initdb -A trust` 的先例以 `-i '--auth=trust'` 建群，脚本对「Flyway 未完成」有显式中止保护（exit 3），基库 V28 确认（`Successfully applied 28 migrations`）后才克隆测试库并运行 pytest。

## F2 / F3 修复前复现与修复后复验

复现入口（codex 提供的独立脚本，仓库根运行）：
`runtime/python/.venv/bin/python -B pir/2026-11-24-001-java-to-python/iterations/012/evidence/review-lifecycle.py`

| 项 | 修复前复现（`evidence/review-lifecycle-before.txt`） | 修复后复验（`evidence/review-lifecycle-after.txt`，对最终版脚本生成） |
|---|---|---|
| F2 迁移进程停止重试 | `CLEANUP_INCOMPLETE`：`unconfirmed_processes=['migrate-java']`，`cleanup_errors=['service migrate-java: ValueError: I/O operation on closed file.']`；`F2 waits: 2 final poll: 0 clones: 0 work exists: True`——进程实际已退出（final poll 0）却因重试刷新已关闭句柄被判未确认，工作区遗留 | `cleanup done evidence=… checked_ports=2 listening_after_cleanup=0`；`F2 waits: 2 final poll: 0 clones: 0 work exists: False`；`F2 original body failure: migration service migrate-java exit not confirmed; …` 保留原始迁移失败；无 `CLEANUP_INCOMPLETE`、无 `ValueError` |
| F3 监听线程退出确认 | `F3 main: 0 listener alive: True other service stops: 1 work exists: False`——`join(timeout=5)` 到期线程仍存活，入口返回 0 并删除了工作区 | `F3 main: 1 listener alive: True other service stops: 1 work exists: True`；`CLEANUP_INCOMPLETE … cleanup_errors=['listener delayed: RuntimeError: listener thread did not exit within the 5s stop timeout']` 报告监听器名称与保留路径；其余服务停止动作继续执行 |

本轮测试对「真实部分」与「替换部分」的划分：

| 用例 | 真实 | 替换（仅边界） |
|---|---|---|
| `test_migrate_real_service_stop_retry_confirms_exit_and_recycles`（L695） | 真实 `Service` 类、真实日志文件句柄、真实 `stop()`（SIGTERM→wait→kill→wait→poll 全序列）、真实 `run_suite`/`cleanup`/`main` 控制流、真实工作区取得（chgrp/chown） | 外部进程（`FakeChildProcess`：poll=None→清理入口翻转为 0，两个 wait 均超时）；su/pg_ctl/wait_health；同一实例三次 `stop()`（False→清理重试 True→显式第三次 True）与克隆 0 次均有断言 |
| `test_migrate_real_service_never_exits_preserves_workdir`（L743） | 同上 | 外部进程（poll 恒 None）；两次尝试（首次 + 清理重试）共 4 次 wait、2 次 SIGTERM、日志句柄保持打开、目录保留、`unconfirmed_processes=['migrate-java']` 均有断言 |
| `test_registered_listener_alive_after_join_preserves_and_reports`（L783） | 真实 `Listener`（`Thread` 子类）对象、真实 `start`/`join(timeout=5)`/`is_alive`/stop 事件、真实 `cleanup`/`main`、真实服务停止路径 | 仅替换两个线程的 `run` 读取动作（一个阻塞等待 `Event`，一个立即返回）；真实 `Service` 配已退出假子进程；观察后 `release.set()`+`join` 回收测试自己的线程 |
| `test_registered_listener_timely_exit_recycles_normally`（L859） | 同上（及时退出分支） | 同上 |

## 本轮必达结果自验

| 本轮必达项 / 批次 AC | 验证入口、输入与命令 | 预期与实测结果 | 判定 | 证据位置 |
|---|---|---|---|---|
| F2（AC-3/4）迁移进程停止重试 | 仓库根：`runtime/python/.venv/bin/python -B pir/.../012/evidence/review-lifecycle.py`（修复前、修复后各一次）；`runtime/python` 下 `.venv/bin/python -B -m pytest -q tests/test_pir11_suite_cleanup.py`（真实 Service 两用例） | 保留真实 Service/日志句柄/stop 方法，进程边界注入两次等待超时；原始迁移中止、克隆 0；清理时已退出→确认退出、日志安全收尾、集群停止与目录回收、入口保留原始迁移失败；最终轮询未退出→保留目录、报告 migrate-java、非 0 退出；同一实例重复调用有断言。复现脚本输出由 before 翻转为 after（见上节）；pytest 两用例 passed | PASS | `evidence/review-lifecycle-before.txt`、`evidence/review-lifecycle-after.txt`、`evidence/pytest-ingest-compat-cleanup.txt` |
| F3（AC-3/4）监听线程退出确认 | 同上复现脚本；同上 pytest（真实 Thread 两用例） | 已登记真实 Thread 在 join 等待期限内保持存活→等待返回后仍存活：完整入口非 0（rc=1）、报告监听器名称与保留路径、其余监听器/服务/PG 停止动作继续；观察后测试释放并回收自己的线程；及时退出→成功回收；第 12 轮「中途启动失败」「显式清理异常」两用例继续通过（36 项 0 failed）。复现输出由 before 翻转为 after（见上节） | PASS | 同上 |
| AC-1/3/4/5 受影响定向回归 | `runtime/python` 下 `.venv/bin/python -B -m pytest -q tests/test_pir11_suite_cleanup.py tests/test_public_api_ingest.py tests/compat -p no:cacheprovider` | 原 32 项 + 新增 4 项 = 36 passed，退出 0，无失败无跳过；本机（root、postgres 账户/组、脚本存在）全部执行 | PASS | `evidence/pytest-ingest-compat-cleanup.txt` |
| 完整入口·正常 | 仓库根：`PIR_EVIDENCE_ROOT=$PWD/pir/.../013/evidence runtime/python/.venv/bin/python -B pir/.../009/evidence/run_ingest_suite.py` | 退出 0，`SUCCESS elapsed=29.8s`，`cleanup done … checked_ports=6 listening_after_cleanup=0`；工作区消失、/tmp 无 `pir11_work_*` 残留 | PASS | `evidence/entry-run-normal-stdout.txt`、`evidence/run-20261126T105723Z-fa6b05/`、`evidence/entry-runs-port-check.txt` |
| 完整入口·受控失败 | 同上入口，另加 `PIR10_FAIL_BEFORE_ROLE=1` | 退出 1，失败于 `intentional failure before sandbox role creation`（run_suite L1022），`cleanup done … checked_ports=6 listening_after_cleanup=0`；工作区消失 | PASS | `evidence/entry-run-controlled-stdout.txt`、`evidence/run-20261126T105800Z-7a9835/` |
| 两次入口 6 端口关闭 | 退出后从各进程日志（Tomcat/Uvicorn 行）与 summary 提取端口，逐个 `connect_ex` 复核 | 正常与受控各恰好 6 个端口（pg/migrate/java/py/py-tz/e2e），`open_after_exit=False` ×12 | PASS | `evidence/entry-runs-port-check.txt` |
| 第 12 轮已通过行为保留 | 同一正常入口运行（summary 断言行） | 停库保护与删除诊断（cleanup done，无 CLEANUP_*）；冻结 as_of 舍入：`historical storage` 两端 `.123457` 与 `00:10:01.000000`；未收盘实时样本两端 400 `candles[0] is not a closed 5m candle` 且无行/检查点/通知；未对齐历史样本两端 400；时区 java=Asia/Shanghai、python-utc=UTC、python-asia=Asia/Shanghai（timezone 行）；compose secret 回退 OK；四组新 nonce 重发 `changed=0`（历史重发行）；独立 runner 恰 1 条信号（`e2e signal: [(1,)]`）；错签/重放 401 与强制回滚无残留（`e2e rollback: no candle/event/signal residue`） | PASS | `evidence/run-20261126T105723Z-fa6b05/summary.txt`、`evidence/entry-run-normal-stdout.txt` |
| 可选：一次性 PG16 全量回归（最终版本） | `pg_virtualenv -t -v 16 -i '--auth=trust' bash pir/2026-11-24-001-java-to-python/iterations/013/evidence/full-regression.sh`：临时集群（用后销毁）、jar Flyway 建 V1–V28 基库（`Successfully applied 28 migrations`）、克隆 pir13_test、`TRADEPULSE_TEST_PG_DSN` 指向一次性库、`env -u PG_DSN .venv/bin/python -B -m pytest -q -ra --tb=line -p no:cacheprovider tests/`。实际执行时的副本仅 Flyway 日志路径不同（当时写 `/tmp/pir13-flyway.log`，归档版写脚本同目录 `flyway-migrate.log`） | 实测 1 failed / 421 passed / 2 skipped（54.9s），包装退出 1 与之一致；失败项为既有 `tests/test_live_okx.py::test_parse_okx_spot_symbol_keeps_hyphen`（与第 10/11/12 轮基线逐字一致），2 skipped 为 PG_DSN 未设的 runner 集成冒烟；421 = 417 + 本轮新增 4；集群 `Dropping cluster 16/regress` 后销毁，仅剩宿主 5432 | PASS（可选项，已于最终版本上重跑） | `evidence/pytest-full-pg16.txt`、`evidence/full-regression.sh` |
| 范围与宿主残留（自证） | 两次入口与全量回归退出后：`ls /tmp`（pir11_work 计数 0）、`ss -ltnp`（8091/5432 均为宿主既有进程，PID 与接手时一致）、`pg_lsclusters`（仅宿主 16/main）、`ps`（无本轮 java/uvicorn/postgres/runner/pg_virtualenv 残留） | 无残留；常驻 8091 与既有 strategy_runner 未触碰 | PASS | 本报告「修改文件」末段记录；`evidence/entry-runs-port-check.txt` |

## 相对于提示词的偏离

- 无实质偏离。补充说明两点：其一，F2 用例中「进程随后退出」经 `cleanup` 入口包装器翻转假子进程状态模拟，与评审复现脚本 `review-lifecycle.py` 的同一手法一致（真实进程的 SIGTERM 无害化不可依赖时序）；其二，可选全量回归的建群参数使用 `-i '--auth=trust'`（与验收套件自身 `initdb -A trust` 一致）解决 pg_virtualenv 默认 SCRAM 与无密码 JDBC/psycopg 连接的冲突，脚本含「Flyway 未完成即中止」保护。
- 未修改派工允许清单之外的任何文件；`iterations/012/evidence/reproduce-f1-f6.py` 未运行、未修改（其 F4 分支会在系统临时目录遗留工作区）。

## 未解决问题与风险

- `Service.stop()` 未确认退出时日志句柄保持打开，直到进程确认退出（重试收尾）或套件进程结束由运行时回收；「始终未退出」场景下这是有意设计（保留恢复能力），句柄生命周期以套件进程退出为上界。
- `test_pir11_suite_cleanup.py` 中经真实工作区取得的用例（含本轮两个真实 Service 用例）在非 root 或无本机 postgres 账户/组的环境按既有标记跳过；本轮两个真实 Thread 用例无特权要求，任何环境都执行。
- 全量回归的 1 项既有 OKX 失败与 2 项 runner 冒烟跳过沿用基线，非本轮引入。

## 建议评审重点

- `run_ingest_suite.py` L349-374：`Service.stop()` 的「未确认提前返回、句柄保留；确认后一次性 flush+close」——是否存在首次未确认、重试仍未确认但第三次确认的路径未被覆盖（当前 `cleanup` 只重试一次，句柄保持打开是预期行为）。
- `run_ingest_suite.py` L327-338：`stop_listener()` 抛错后 `cleanup` 的既有逐项容错是否完整覆盖「其余监听器、服务与 PG 收尾继续 + 名称与路径报告 + 非 0」。
- `test_pir11_suite_cleanup.py` L226-283：`FakeChildProcess` 与 `_install_pg_and_process` 的替换边界是否恰为「外部进程 + su/pg_ctl/wait_health」，真实 `chgrp`/`chown` 是否仍走真实 `subprocess.run`。
- 复现对照：`evidence/review-lifecycle-before.txt`（两项缺陷原样复现，与第 12 轮 `iterations/012/evidence/review-lifecycle.txt` 一致）与 `evidence/review-lifecycle-after.txt`（两项全部翻转，对最终版脚本生成）的成对对照。
