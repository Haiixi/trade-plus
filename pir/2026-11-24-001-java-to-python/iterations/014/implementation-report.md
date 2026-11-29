# 实施报告

## 状态

COMPLETED

第 13 轮评审的唯一必修问题（P2：最后一次等待超时后跳过退出状态检查）已按「先复现、再修复、再复验」完成：codex 正反两样本由修复前的误判翻转为修复后的正确判定，新增 2 个走真实 `Service.stop()` 的回归用例（正例在未修复代码上实测失败），全部本轮必达项均有 PASS 证据，无 ENV_BLOCKED 或 SKIPPED。

## 摘要

- **修复（AC-3/4 最终退出判定）**：`run_ingest_suite.py` 的 `Service.stop()`（L349-374）中，kill 后最后一次 `wait(timeout=5)` 抛出 `TimeoutExpired` 的分支原来直接 `return False`；现改为 `pass` 落入既有最终 `poll()` 判定（L370-374），与通常退出路径共用同一判定：poll 返回退出码→确认退出、flush+close 日志（带 `closed` 保护）、返回 True，清理随后放行集群停止与工作区回收，入口保留原始迁移失败；poll 返回 None→保持未确认、日志句柄与工作区保留、报告 `migrate-java`、非 0 退出。正常路径（一次 SIGTERM 即退出）逐字节等价。
- **回归**：`test_pir11_suite_cleanup.py` 新增 Round-14 段（L793-961）：`FinalWaitExitBoundary`（L802-841，沿用评审者在进程边界安排退出时机的手法——每次 `wait` 以 timeout 0 委托真实子进程、信号/kill 为 no-op、在第 4 次 wait 关闭子进程 stdin 并以 `waitid(WEXITED|WNOWAIT)` 让内核记录退出码但不收割，随后仍抛 `TimeoutExpired`）与两个用例，均走真实 `Service`（真实日志文件句柄、真实 stop 方法）在真实 `run_suite`/`cleanup`/`main` 控制流中执行，覆盖「最终等待超时时进程已退出」与「最终等待超时时进程仍在运行」两个样本，并对同一实例断言重复调用。正例在未修复代码上实测 FAILED，恢复修复后通过。
- **复验**：定向回归 38 项通过（原 36 + 新增 2）；清理回归 F2 迁移原始样本回收工作区、F3 监听器存活原始样本保留工作区且套件入口返回 1；两个 PG16 真实入口正常退出 0、受控失败于指定位置（run_suite L1026）退出 1，两次各 6 个端口关闭、专属工作区消失；/tmp 无本轮残留。

## 工作区与基线

- 任务 ID 和相对批次路径：`2026-11-24-001-java-to-python`，`pir/2026-11-24-001-java-to-python/`
- 本地任务根目录：`/root/workspace/projects/trade-pulse`（分支 `codex/java-to-python-migration`）
- 提示词基线版本：`5b55a52d94e4196ab6a0e2b4eeef5d395458dbba`（`iterations/014/repair-prompt.md` 首行 `Prompt status: READY`）
- 当前版本：`5b55a52d94e4196ab6a0e2b4eeef5d395458dbba`（本轮未提交、未推送，无新提交）
- 已有未提交文件：第 4–13 轮累积改动保持原样；接手时核对四个文件 SHA-256 全部与派工一致（`run_ingest_suite.py` 34529e07…、`test_pir11_suite_cleanup.py` 8c6caa27…、`test_public_api_ingest.py` 541932c5…、`crypto_ingest_service.py` ea3388bd…），暂存区为空，跟踪文件修改 23 个与派工一致
- 本任务负责的修改文件：见下表
- 生成的 PIR 文档：`iterations/014/implementation-report.md`、`iterations/014/evidence/`（8 个验证文件 + 2 个入口运行目录）；`state.yaml` 本轮字段更新

## 修改文件

| 相对路径 | 修改归属及内容 | 未提交文件 SHA-256 或 DELETED |
|---|---|---|
| `pir/2026-11-24-001-java-to-python/iterations/009/evidence/run_ingest_suite.py` | `Service.stop()`（L349-374）内 kill 等待超时分支（L366-373）：`return False` 改为 `pass` + 更新注释，落入 L370 既有最终 `poll()` 判定；其余未动 | `86444b20bb8d236d051af7f6f884f5221830cc0f266b250b76dce2aaf265984e` |
| `runtime/python/tests/test_pir11_suite_cleanup.py` | 模块 docstring 增加 round-14 覆盖说明、`import sys`；新增 `FinalWaitExitBoundary`（L802-841）与 `_final_wait_child`（L843-848）；新增 2 个用例（L852-905、L907-961）：真实 Service 在真实 main 流程中，最终等待超时时刻进程已退出→确认退出、日志关闭、工作区回收、入口保留原始迁移失败、克隆 0、同一实例重复调用返回 True；进程仍在运行→未确认、日志与工作区保留、报告 migrate-java、重复调用返回 False | `b97ce4d118958251118404524143363e17f8c4acc15afe4fe5556a4bf5c0d681` |
| `pir/2026-11-24-001-java-to-python/state.yaml` | 本轮元数据：`phase`（READY_FOR_REVIEW）、`status`（IMPLEMENTING）、`next_action`、`source_status`（本轮检查点与报告路径）、`workspace.current_revision`（不变）、`workspace.current_dirty_files`（不变）、`artifacts.implementation_report`；未改 `history`、`iteration`、评审结论与派工指针 | `f38efd13478b298ba273dcf5df4ce1faed2ade9d2f0dc5d99bebf58cf1ac9d20` |
| `pir/2026-11-24-001-java-to-python/iterations/014/` | 本轮产物：`implementation-report.md` 与 `evidence/`（`reviewer-final-poll-before.txt`、`reviewer-final-poll-after.txt`、`review-lifecycle-after.txt`、`pytest-ingest-compat-cleanup.txt`、`entry-run-normal-stdout.txt`、`entry-run-controlled-stdout.txt`、`entry-runs-port-check.py`、`entry-runs-port-check.txt`、入口运行目录 `run-20261126T122237Z-d3248d/`（正常）、`run-20261126T122332Z-d095d3/`（受控失败）） | 目录（单件哈希可复核） |

未改动派工排除范围（业务 API 与 `runtime/python/tradepulse_runtime/` 其余实现、`tradepulse-bootstrap/src/`、所有 POM、历史迁移 SQL、`apps/web/`、`ui/`、`docs/superpowers/`、其他 PIR 批次、历史轮报告与证据含 `iterations/013/evidence/` 全部文件、所有敏感配置）；`.zcode/` 与 `runtime/python/tradepulse_runtime/quant/` 未触碰；`iterations/012/evidence/reproduce-f1-f6.py` 与 `iterations/013/evidence/full-regression.sh` 未运行、未修改；未提交、未推送。宿主常驻 8091（uvicorn，PID 151395）、5432 postgres（PID 381744）与既有 `strategy_runner`（PID 151408）未连接、未停止（运行前后 `ss`/`ps` 比对一致）。/tmp 无 `pir11_work_*` 残留；`/tmp/tmp.bE1PH9t4GS`（空目录，创建于本轮开始前 17:51 本地）为前序工作残留，非本轮产生，未删除。

## 关键决策

- **最小修复：超时路径汇入既有最终 `poll()`**。第 13 轮已把 `stop()` 的布尔结果统一建立在 `proc.poll()` 上，唯一缺口是最后一次等待超时分支提前 `return False` 绕过了它。将 `return False` 改为 `pass` 后，该分支与「kill 等待正常返回」的路径共用 L370 的同一判定与日志收尾，两类场景（退出落在等待窗口内 / 仍在运行）无需新增分支即可正确分类。正常退出路径的代码不经过此分支，行为逐字节不变（清理回归与两个入口复验佐证）。
- **测试沿用评审者的确定性退出时机手法**。正例的退出发生在「清理重试的最后一次 wait」内部：`wait` 委托真实子进程 timeout 0 必然抛 `TimeoutExpired`，在该次抛出前关闭子进程 stdin 使其确定退出（EOF→exit 0），并以 `waitid(WEXITED|WNOWAIT)` 确认内核已记录退出码 0 但不收割——这样随后的 `poll()` 才能观察到退出码。全程无 sleep、无时序偶然。负例不安排退出，子进程在两次停止尝试期间始终存活。
- **测试真实性与替换边界**。真实部分：`Service` 类、真实日志文件句柄、真实 `stop()` 全序列（poll→SIGTERM→wait→kill→wait→poll）、真实 `run_suite`/`cleanup`/`main` 控制流、真实工作区取得（chgrp/chown）、真实 helper 子进程（`python -I -c` 读 stdin）。替换部分仅两处边界：外部进程的信号/kill 被边界吸收（保留子进程到计划观察点）；su/pg_ctl/wait_health 脚本化（`_install_pg_and_process`，其中 `subprocess.run`/`CompletedProcess`/`TimeoutExpired` 保持真实）。同一 `Service` 实例的重复调用在两个用例中均有断言（正例第三次调用返回 True、负例返回 False 且日志保持打开）。
- **回归测试有效性自证**：实施过程中临时将修复回退为 `return False`，在未修复代码上运行两个新用例——正例 FAILED（`log_closed` 断言失败）、反例通过；恢复修复后两者通过。证明用例真实捕获该缺陷而非恒真断言。（此次回退仅存在于验证瞬间，最终源码不含 TEMP-REVERT 内容；`reviewer-final-poll-after.txt` 于恢复后的最终版源码上重新生成。）
- **证据生成顺序**：`reviewer-final-poll-before.txt` 在修复前生成；其余全部证据（含 after 复现）在最终版源码上生成。端口核查辅助脚本随证据归档（`entry-runs-port-check.py`），未留在 /tmp。

## 修复前复现与修复后复验

复现入口（codex 提供的独立脚本，仓库根运行）：
`runtime/python/.venv/bin/python -B pir/2026-11-24-001-java-to-python/iterations/013/evidence/reviewer-final-poll.py`

| 样本 | 修复前（`evidence/reviewer-final-poll-before.txt`） | 修复后（`evidence/reviewer-final-poll-after.txt`，对最终版源码生成） |
|---|---|---|
| 正例：进程在最终等待超时时已退出（child_poll 0，退出码 0） | `log_closed False work_exists True`，summary 为 `CLEANUP_INCOMPLETE unconfirmed_processes=['migrate-java']`——进程实际已退出却被误判未确认，日志不关、工作区遗留 | `log_closed True work_exists False`，summary 为 `cleanup done … listening_after_cleanup=0`，`FAILED RuntimeError … clone aborted`（原始迁移失败保留）——退出经最终 poll 确认、日志收尾、工作区回收 |
| 反例：进程仍在运行（child_poll None） | `log_closed False work_exists True`，`CLEANUP_INCOMPLETE unconfirmed_processes=['migrate-java']` | 与修复前一致（保持保留：日志打开、工作区保留、报告 migrate-java、非 0） |
| 两个样本共同 | `clones 0`（首次迁移均已中止） | `clones 0`（不变） |

本轮新测试对「真实部分」与「替换部分」的划分：

| 用例 | 真实 | 替换（仅边界） |
|---|---|---|
| `test_migrate_exit_at_final_wait_timeout_confirms_and_recycles`（L852） | 真实 `Service` 类、真实日志文件句柄、真实 `stop()`（poll→SIGTERM→wait→kill→wait→poll 全序列）、真实 `run_suite`/`cleanup`/`main` 控制流、真实工作区取得（chgrp/chown）、真实 helper 子进程（`python -I` 读 stdin，EOF 确定退出） | 外部进程边界（`FinalWaitExitBoundary`：wait 以 timeout 0 委托并在第 4 次 wait 安排退出 + `waitid(WNOWAIT)`；send_signal/kill 为 no-op）；su/pg_ctl/wait_health 脚本化。断言：克隆 0、waits=4、日志关闭、集群停止、工作区回收、`cleanup done` 无 `CLEANUP_INCOMPLETE`、入口保留 `clone aborted` 原始失败、同一实例重复调用 True |
| `test_migrate_alive_at_final_wait_timeout_preserves_workdir`（L907） | 同上（无退出安排，子进程全程存活） | 同上（exit_at_wait=None）。断言：克隆 0、waits=4、重复调用 False、日志保持打开、`unconfirmed_processes=['migrate-java']`、工作区保留、无删除 |

## 本轮必达结果自验

| 本轮必达项 / 批次 AC | 验证入口、输入与命令 | 预期与实测结果 | 判定 | 证据位置 |
|---|---|---|---|---|
| AC-3/4 最终退出判定（codex 两样本） | 仓库根：`runtime/python/.venv/bin/python -B pir/.../013/evidence/reviewer-final-poll.py`（修复前、修复后各一次，after 对最终版源码生成） | 正例（最终超时时已退出，退出码 0）：关闭日志、集群确认停止后回收工作区、保留原始迁移失败、非 0；反例（仍在运行）：报告 migrate-java、保留日志与工作区；两样本克隆 0。实测与预期一致（见上节对照表），复现脚本自身退出码 0（其观测值打印在输出中） | PASS | `evidence/reviewer-final-poll-before.txt`、`evidence/reviewer-final-poll-after.txt` |
| AC-3/4 新增回归（真实 Service.stop） | `runtime/python` 下：`.venv/bin/python -B -m pytest -q tests/test_pir11_suite_cleanup.py -k final_wait`（修复后）；同命令在临时回退修复的未修复代码上运行一次 | 修复后 2 passed；未修复代码上正例 FAILED / 反例 passed（用例有效性）；同一 Service 实例重复调用断言（True/False）均含 | PASS | 本报告「修复前复现与修复后复验」节；临时回退验证未单独存档（过程性检查，结论记录于此） |
| AC-3/4 清理回归 | 仓库根：`runtime/python/.venv/bin/python -B pir/.../012/evidence/review-lifecycle.py` | 第 12 轮迁移原始样本回收工作区（`F2 … final poll: 0 clones: 0 work exists: False`、`cleanup done`、原始迁移失败保留）；监听器存活原始样本保留工作区且套件入口返回 1（`F3 main: 1 listener alive: True … work exists: True`、`CLEANUP_INCOMPLETE cleanup_errors=['listener delayed: …']`）；脚本退出码 0 | PASS | `evidence/review-lifecycle-after.txt` |
| AC-1/3/4/5 定向回归 | `runtime/python` 下：`.venv/bin/python -B -m pytest -q tests/test_pir11_suite_cleanup.py tests/test_public_api_ingest.py tests/compat -p no:cacheprovider` | 原 36 项 + 新增 2 项 = 38 passed，退出 0，无失败；本机（root、postgres 账户/组、脚本存在）全部执行，无跳过 | PASS | `evidence/pytest-ingest-compat-cleanup.txt` |
| 完整入口·正常（改动触及正常流程使用的停止方法，故重跑） | 仓库根：`PIR_EVIDENCE_ROOT=$PWD/pir/.../014/evidence runtime/python/.venv/bin/python -B pir/.../009/evidence/run_ingest_suite.py` | 退出 0，`SUCCESS elapsed=30.4s`，`cleanup done … checked_ports=6 listening_after_cleanup=0`；专属工作区消失、/tmp 无 `pir11_work_*`；关键行为行与第 13 轮存档输出一致（grep 对比 SAME-BEHAVIOR-LINES） | PASS | `evidence/entry-run-normal-stdout.txt`、`evidence/run-20261126T122237Z-d3248d/` |
| 完整入口·受控失败 | 同上入口，另加 `PIR10_FAIL_BEFORE_ROLE=1` | 退出 1，失败于指定位置（traceback：`run_suite` L1026 `intentional failure before sandbox role creation`），`cleanup done … checked_ports=6 listening_after_cleanup=0`；专属工作区消失 | PASS | `evidence/entry-run-controlled-stdout.txt`、`evidence/run-20261126T122332Z-d095d3/` |
| 两次入口 6 端口关闭 | 退出后运行 `evidence/entry-runs-port-check.py`（从 summary 与各进程日志提取端口，逐个 `connect_ex`） | 正常与受控各恰好 6 个端口（cluster/migrate/java/py/py-tz/e2e），`open_after_exit=False` ×12，脚本退出 0 | PASS | `evidence/entry-runs-port-check.py`、`evidence/entry-runs-port-check.txt` |
| 范围与宿主残留（自证） | 两次入口退出后：`ls /tmp`（pir11_work 计数 0）、`ss -ltnp`（8091/5432 为宿主既有进程，PID 与接手时一致）、`ps`（无本轮 java/uvicorn/postgres/runner 残留） | 无本轮残留；常驻 8091（PID 151395）、5432 postgres（PID 381744）、strategy_runner（PID 151408）未触碰 | PASS | 本报告「修改文件」末段记录；`evidence/entry-runs-port-check.txt` |

未运行的检查：第 13 轮一次性 PG16 全量 pytest 回归（`full-regression.sh`，派工明确排除，不重跑）；`reproduce-f1-f6.py`（派工排除，未运行）。第 12 轮迁移原始样本经 `review-lifecycle.py` 复验，覆盖清理回归要求。

## 相对于提示词的偏离

- 无实质偏离。补充说明两点：其一，为验证新增用例的有效性，实施中曾将修复临时回退为 `return False` 运行一次两个新用例（正例 FAILED、反例 passed），随即恢复为最终修复；最终源码与 SHA-256 以「修改文件」表为准，after 复现证据在恢复后的最终版源码上重新生成。其二，端口核查辅助脚本首轮误将 `postgres.log`/`strategy-runner.log` 当作监听进程日志，修正后重跑（脚本最终版随证据归档；修正仅涉及证据脚本，不涉及被测代码）。

## 未解决问题与风险

- 「最终等待超时时进程仍在运行」场景下日志句柄保持打开，直到进程确认退出（后续重试收尾）或套件进程结束由运行时回收；与第 13 轮确立的语义一致（保留恢复能力），非本轮引入。
- 新增两个用例带 `requires_workspace_acquisition` 标记，非 root 或无本机 postgres 账户/组的环境按既有约定跳过（本轮环境全部执行，无跳过）。
- `FinalWaitExitBoundary` 中 `waitid(WNOWAIT)` 后若调用方不 poll（假想的更糟实现），子进程将以僵尸状态残留至测试 finally 的 `child.wait()` 收割；两个用例的 finally 均确保子进程被回收，无泄漏。

## 建议评审重点

- `run_ingest_suite.py` L366-373：kill 等待超时分支由 `return False` 改为落入 L370 `poll()`——确认「退出落在等待窗口内」与「仍在运行」两类场景的判定、日志收尾与目录回收/保留均与通常退出路径一致，且正常路径（等待正常返回）不受影响。
- `test_pir11_suite_cleanup.py` L802-841：`FinalWaitExitBoundary` 的退出时机安排（stdin EOF + `waitid(WEXITED|WNOWAIT)`）是否确为确定性、无时序依赖；L852/L907 两用例的真实/替换边界是否恰为「外部进程 + su/pg_ctl/wait_health」。
- 成对对照：`evidence/reviewer-final-poll-before.txt`（与第 13 轮 `iterations/013/evidence/reviewer-final-poll.txt` 观测一致）与 `evidence/reviewer-final-poll-after.txt`（正例翻转、反例不变）。
- 清理回归与两次入口的端口/工作区证据：`evidence/review-lifecycle-after.txt`、`evidence/entry-runs-port-check.txt`。
