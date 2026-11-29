# 实施报告

## 状态

COMPLETED

第 11 轮评审 F1–F6 全部先复现、后修复、再复验；本轮必达项均有 PASS 证据，无 ENV_BLOCKED 或 SKIPPED 的必达项。

## 摘要

- **F1（停库确认）**：`run_ingest_suite.py` 新增 `pg_ctl status` 退出码分类（0=运行、3=已停、其余/通常 4=未知，`_cluster_status` + `PG_STATUS_*` 常量）。启动前登记 `start_attempted`，启动失败按实际状态分类；仅 status=3 才算确认停止。清理时对「状态未知」的启动尝试复判一次：确认为运行则停止本次集群并验证退出后正常回收，确认为已停则正常回收，仍未知则保留恢复数据、输出路径与状态码、完整入口非零退出。
- **F2（迁移服务）**：`migrate.stop()` 返回 False 时不再解除登记，中止克隆并抛出可诊断错误；进入清理（可重试收尾），清理对登记服务重试停止，重试确认后才回收；始终未确认则保留工作区并报告 `migrate-java` 与非零退出。
- **F3（监听器）**：监听线程改为启动成功后才登记（未启动的线程不进清理表）；`cleanup()` 对每个监听器、每个服务、集群停止逐项容错，单个异常不跳过其余停止动作；`cleanup_errors` 汇总进 `CLEANUP_INCOMPLETE`，保留目录并反映在退出状态。
- **F4（工作区权限）**：取消 `0o777`；work_dir 改为 `root:postgres 0o770`（无关账户无任何权限，postgres 经组权限穿越并在其中创建 PG 日志），pgdata/sock 改为 `postgres:postgres 0o700`；root 写入的角色脚本改用 `O_CREAT|O_EXCL|O_NOFOLLOW` 独占创建（`_write_exclusive`）；部分取得失败仍只清理登记路径。
- **F5（删除核对）**：删除不再使用 `ignore_errors=True`；逐路径删除并收集路径+错误，删除后核对全部登记路径确已消失，残留时输出 `CLEANUP_FAILED` 诊断（含路径与错误）并返回失败，完整入口非零。
- **F6（as_of 精度）**：`crypto_ingest_service._datetime_from_ns` 由微秒截断改为微秒四舍五入（进位到下一秒），与项目 pgJDBC 42.7.11 `setTimestamp(Timestamp.from(instant))` 绑定逐例一致；一次 ingest 仍只取一次时钟，收盘判定与通知继续用原始纳秒。
- 回归：定向 pytest 32 项通过（含本轮新增 16 项）；完整入口正常 0 / 受控失败 1，两次均 `checked_ports=6 listening_after_cleanup=0`；6 月 4 日历史三纳秒样本、四组新 nonce 重发、独立 runner 单信号与事务回滚断言保持通过；可选一次性 PG16 全量回归 417 passed / 2 skipped / 1 既有失败。

## 工作区与基线

- 任务 ID 和相对批次路径：`2026-11-24-001-java-to-python`，`pir/2026-11-24-001-java-to-python/`
- 本地任务根目录：`/root/workspace/projects/trade-pulse`（分支 `codex/java-to-python-migration`）
- 提示词基线版本：`5b55a52d94e4196ab6a0e2b4eeef5d395458dbba`（`iterations/012/repair-prompt.md` 首行 `Prompt status: READY`）
- 当前版本：`5b55a52d94e4196ab6a0e2b4eeef5d395458dbba`（本轮未提交、未推送，无新提交）
- 已有未提交文件：第 4–11 轮累积改动保持原样；接手时核对第 11 轮四个 SHA-256 全部一致（`crypto_ingest_service.py` 67289859…、`test_public_api_ingest.py` 0cc71fa8…、`test_pir11_suite_cleanup.py` 9eed46a8…、`run_ingest_suite.py` f126d1c5…），暂存区为空
- 本任务负责的修改文件：见下表
- 生成的 PIR 文档：`iterations/012/implementation-report.md`、`iterations/012/evidence/`（2 个运行目录 + 8 个验证文件）；`state.yaml` 本轮字段更新

## 修改文件

| 相对路径 | 修改归属及内容 | 未提交文件 SHA-256 或 DELETED |
|---|---|---|
| `pir/2026-11-24-001-java-to-python/iterations/009/evidence/run_ingest_suite.py` | F1：状态常量（L92-93）、`_cluster_status`（L154）、`stop_cluster` 仅 status=3 放行（L159-180）、`Resources.start_attempted/rc/status/outcome_unknown`、启动登记与分类（L468-490）、清理未知启动分支复判（L228-249）；F2：迁移退出确认才解除登记、中止克隆（L515-523）；F3：监听器启动后登记（L586-592）、cleanup 逐项容错与 `cleanup_errors` 汇总（L187-266）；F4：`acquire_workspace` 权限 0770/0700（L116-145）、`_write_exclusive`（L147-151）、sandbox_role.sql 独占创建；F5：删除核对与 `CLEANUP_FAILED`（L267-285）；5c 段桶起点同一次读时计算并显式断言 `is not a closed 5m candle` | `9b9e53b9729479cddfcac975738b47ee742ce6f3d4edce8a2f65b3597c785c23` |
| `runtime/python/tradepulse_runtime/public_api/crypto_ingest_service.py` | F6：`_datetime_from_ns`（L343-357）微秒四舍五入进位，对齐 pgJDBC 42.7.11 Timestamp 绑定；收盘判定（原始纳秒）与通知不变 | `ea3388bd24b99cfda9c1e6607ee1fbfb4e416d7baeb527864f427d4bd6b0af3a` |
| `runtime/python/tests/test_pir11_suite_cleanup.py` | 重写为 18 项：保留并适配第 11 轮 4 个分支测试；新增 F1 六个注入场景（start 非零+status=4、status=3 对照、stop rc=0+status=4、明确停库失败保留、启动被中断仍未知保留、中断后复判为运行→停库验证回收）、F2 两个观察（重试成功回收、始终未退出保留并报告服务名）、F3 两个场景（中间监听器启动失败只登记已启动且其余停止动作全部执行、已启动监听器清理抛错不跳过其余停止）、F4 三个（权限矩阵、部分取得失败不删外来路径、独占创建不跟随符号链接）、F5 两个（删除失败路径+错误诊断、正常删除确不存在）；全部驱动 main/run_suite/cleanup 真实控制流，仅在 pg_ctl/进程停止/监听器边界替换。验收修复：`pwd`/`grp` 改为容错导入（缺失平台收集不失败）；套件脚本缺失时整文件跳过（`pytestmark` skipif，原因含解析路径）；驱动真实工作区取得的 10 个用例加 `requires_workspace_acquisition` 标记（非 root 或本机无 postgres 账户/组时跳过并说明所需条件），用例断言与行为未改 | `83e07b96a5835624e86df8d17f4f58f83e1bfb27b5800770d8634b19f00dc1b9` |
| `runtime/python/tests/test_public_api_ingest.py` | F6：新增 2 个冻结时钟用例（as_of `.123457` 舍入、`.999999900` 进位到 `00:14:56`；时钟只读一次、通知 openTime 不变） | `541932c557d62ac9eb2ef04e5333e4d5de768eb289898b571c89ded3be39c4df` |
| `pir/2026-11-24-001-java-to-python/state.yaml` | 本轮元数据：`phase/status`、`next_action`、`blocker`、`workspace.current_revision`、`workspace.current_dirty_files`、`source_status`、本轮报告路径与 `artifacts.implementation_report`；未改 `history`、`iteration`、评审结论与下一轮派工指针 | `50c0fe33680f8c92019322559511eb2c2a78580fd2fdaff3203d1ece3761ab63` |
| `pir/2026-11-24-001-java-to-python/iterations/012/evidence/` | 本轮证据：`reproduce-before.txt` / `reproduce-after.txt` / `reproduce-f1-f6.py`（F1–F6 修复前后同脚本复现对照；`reproduce-after.txt` 于验收修复后对最终版脚本重新生成，2026-11-26T10:20:30Z，退出 0）、`pgjdbc-binding-check.txt` + `.jsh`（项目 pgJDBC 42.7.11 绑定对照）、`pytest-ingest-compat-cleanup.txt`（同日 10:20:22Z 重新生成，32 passed）、`pytest-full-pg16.txt`（17:54Z，晚于最终版脚本，且验收修复 1 在本机不改变执行结果，未重跑）、`flyway-pir-review.log`、`env-check.txt`（已更新：残留复核 + 跳过条件验证记录）、两个运行目录 `run-20261126T094815Z-8bcab4`（正常）、`run-20261126T094859Z-7181a1`（受控失败） | 目录（单件哈希可复核） |

未改动排除范围（`tradepulse-bootstrap/src/`、POM、历史迁移 SQL、worker 与 8091 原有实现、`apps/web/`、`ui/`、`docs/superpowers/`、其他批次、全部敏感配置）；`.zcode/` 与 `runtime/python/tradepulse_runtime/quant/` 未触碰。宿主常驻 8091（PID 151395）与既有 `strategy_runner` 未受影响。

## 关键决策

- **未知状态保守化**：pg_ctl status=4（数据目录不可访问）与其它非 0/3 退出码一律归为「未知」；未知时绝不删除，且在启动失败与清理两侧都记录本次启动尝试（rc、status rc），诊断中携带两者与数据目录路径。
- **「随后确认为运行」的处置**：清理对未知启动尝试只复判一次；status=0 说明服务器确实被本次 initdb+start 拉起（该数据目录仅本次使用），因此可以停止本次集群并验证 status=3 后回收；复判为 3 则直接正常回收；复判仍未知则保留。故障注入覆盖了三条分支。
- **迁移服务收尾可重试**：未确认退出时不删除登记、不克隆（避免从可能仍在写的基库模板克隆），直接进入清理；清理按登记顺序重试 stop，「重试成功→回收」与「始终未退出→保留+非零」两种观察都有断言。
- **权限模型**：postgres 对 work_dir 仅需组穿越 + 组写（创建 PG 日志），pgdata/sock 独占 0700，角色脚本 root:root 0644 供组读取；无关账户（非 root、非 postgres 组）对所有条目无写权限。root 写入用 O_EXCL|O_NOFOLLOW，天然抵抗抢占式符号链接。
- **删除即核对**：`shutil.rmtree` 失败逐路径收集 `path: ExcType: message`；删除后再 `exists()` 复核登记路径集合，两者任一非空即 `CLEANUP_FAILED` + 诊断返回值 + 完整入口 1。
- **F6 只动存储边界**：`_datetime_from_ns` 是 now→as_of 的唯一转换点；`_validate` 的原始纳秒比较、通知 `instant.text` 均未改动，既有冻结时钟边界测试原样通过。
- **5c 段加固**（派工要求）：实时样本桶起点从产生 offset 的同一次 `int(now.timestamp())` 派生，消除跨秒错位；拒绝原因显式断言为 `candles[0] is not a closed 5m candle`。
- **清理分支测试的环境跳过条件**（验收修复）：整文件在批次套件脚本缺失时跳过（`pytestmark = skipif(not SUITE_PATH.exists())`，原因给出解析路径）；`pwd`/`grp` 用 try/except ImportError 容错导入，缺失平台（如 Windows）收集不失败；凡会经 `main()`/`acquire_workspace()` 真实执行 `chgrp postgres`/`chown postgres` 的 10 个用例统一加 `requires_workspace_acquisition` 标记，条件为 `IS_ROOT and LOCAL_POSTGRES_AVAILABLE`（`os.getuid()==0` 且 `pwd.getpwnam("postgres")`/`grp.getgrnam("postgres")` 均存在；无 `os.getuid` 的平台视为非 root），跳过原因写明「需要 root 与本机 postgres 账户和组」。其余 8 个用例只触碰登记路径与替换边界，不依赖特权，保持无条件执行。用例断言与行为未改动；本机 18 项全部执行。

## F1–F6 修复前复现与修复后复验

| 项 | 修复前复现（第 11 轮输入，`evidence/reproduce-before.txt`） | 修复后复验（`evidence/reproduce-after.txt` + 定向回归 + 真实入口） |
|---|---|---|
| F1 停库确认 | start rc=1/status=4、被信号杀死的 start（rc=-2）、stop rc=0 后 status=4：三种场景 pgdata 全部被删、`cleanup done`、停库调用 0 次 | 三种未知场景全部 `CLEANUP_INCOMPLETE`，pgdata 保留，诊断含 `status rc=4` 与数据目录路径，入口非零；status=3 对照正常回收；中断后复判为运行→停库 1 次、验证 status=3 后回收；真实入口两次 `cleanup done checked_ports=6 listening_after_cleanup=0` |
| F2 迁移服务 | `migrate.stop()` False 后仍解除登记：登记数 0、stop 总数 1、克隆照常、pgdata 已删 | 未确认退出时中止克隆并保留登记（cleanup entry 含 migrate-java）；重试成功场景 stop 总数 2、确认后回收 `cleanup done`；始终未退出场景保留工作区、`unconfirmed_processes=['migrate-java']`、入口非零 |
| F3 监听器 | 中间监听器未启动：cleanup `join()` 抛 `cannot join thread before it is started`，其余监听器 0 次停止、服务 0 次停止、pg_ctl 0 次 | 未启动线程不进登记表；启动失败时已启动监听器/全部服务/集群的停止全部执行，回收正常，入口以原始错误非零退出；已启动监听器清理抛错场景：其余三个监听器与四个服务各停止 1 次、集群停止 1 次，`CLEANUP_INCOMPLETE` 含 `listener python-utc`，目录保留、退出非零 |
| F4 工作区权限 | work_dir 实测 `0o777` group root，pgdata/sock `0o755` | work_dir `0o770` group postgres、pgdata/sock `0o700` uid=postgres（测试断言无关账户无权限、postgres 可穿越可建日志）；真实入口中 postgres 实际创建 PG 日志（evidence `postgres.log`）、经 sock_dir 建 socket、读取角色脚本（runner 正常取到角色与信号）；`_write_exclusive` 独占创建且不跟随符号链接有注入断言；部分取得失败（chown 注入失败）只清理登记路径，外来目录保留 |
| F5 删除失败 | 注入 `os.rmdir` PermissionError 后 `cleanup` 返回 None 并记 `cleanup done`，work_dir 仍在 | 返回诊断含路径与 `PermissionError`，`CLEANUP_FAILED` 记录 `removal_errors` 与 `remaining`，完整入口返回 1；对照场景（无注入）删除后登记路径确不存在、`cleanup done` |
| F6 行情写入精度 | 冻结 `00:14:55.123456789Z`/`.999999900Z`：as_of 落库 `.123456`/`.999999`（截断），与 Java pgJDBC `.123457`/`00:14:56` 不一致 | 同一冻结时刻经签名 POST：as_of `2025-06-04T00:14:55.123457`/`2025-06-04T00:14:56`，与项目 pgJDBC 42.7.11 `setTimestamp` 绑定逐例一致（`evidence/pgjdbc-binding-check.txt`：同一 jar 驱动类输出相同两个值）；真实入口中 Java 经 pgJDBC 42.7.11 写同一纳秒模式存储 `.123457` 与进位整秒（run summary `historical storage` 行）；时钟单读与通知原始精度断言保持 |

## 本轮必达结果自验

| 本轮必达项 / 批次 AC | 验证入口、输入与命令 | 预期与实测结果 | 判定 | 证据位置 |
|---|---|---|---|---|
| F1（AC-3/4）四个注入场景 + 两个保留样本 | `runtime/python` 下 `.venv/bin/python -m pytest -q tests/test_pir11_suite_cleanup.py`（18 项，全部驱动 main/cleanup 真实控制流，pg_ctl 边界替换） | start 非零+status=4、中断仍未知、stop rc=0+status=4、明确停库失败：pgdata 保留、`CLEANUP_INCOMPLETE` 含状态码与路径、无删除调用；status=3 与确认停止：正常回收；中断后复判运行：停库 1 次并验证后回收。实测 18 passed，退出 0 | PASS | `evidence/pytest-ingest-compat-cleanup.txt`（2026-11-26T10:20:22Z 对最终版脚本重新生成）、`evidence/reproduce-before.txt` / `evidence/reproduce-after.txt`（10:20:30Z 重新生成，F1a–F1d 段） |
| F2（AC-3/4）两种观察 | 同上命令（migrate stop 注入 [False,True] 与 [False]，main 级驱动） | 首次 stop False → 中止克隆、登记保留；重试成功 → 回收 `cleanup done`；始终未退出 → 保留工作区、报告 `migrate-java`、`unconfirmed_processes` 非空 | PASS | 同上（`test_migrate_first_stop_unconfirmed_then_retry_succeeds`、`test_migrate_never_exits_preserves_workdir_and_reports_name`；证据为重新生成后的同一文件） |
| F3（AC-3/4）监听器异常不跳过停止 | 同上命令（StubListener 边界替换，main 级驱动） | 中间监听器 start 失败：仅已启动者登记，java/python-asia/e2e 服务×4/集群全部停止，回收完成，退出以原始错误非零；已启动监听器 stop 抛错：四个监听器各 1 次停止、服务各 1 次、集群 1 次，`CLEANUP_INCOMPLETE` 含监听器名，目录保留 | PASS | 同上（`test_listener_start_failure_registers_only_started_and_stops_rest`、`test_started_listener_cleanup_error_does_not_skip_remaining_stops`；证据为重新生成后的同一文件） |
| F4（AC-3/4）工作区权限 | 同上命令（`acquire_workspace` 实际 chown/chgrp + 权限矩阵断言；chown 注入失败 + `_write_exclusive` 注入）；真实入口两次 | 实测 work_dir 0770 root:postgres、pgdata/sock 0700 postgres、无关账户无权限、postgres 组可穿越可写（真实入口中 postgres 创建日志/socket、读取角色脚本成功）；独占创建不跟随符号链接；部分取得失败不删外来路径 | PASS | 同上（`test_workspace_permissions_exclude_unrelated_accounts` 等，证据为重新生成后的同一文件）+ `evidence/run-20261126T094815Z-8bcab4/postgres.log`（postgres 所写日志副本）、`evidence/env-check.txt` |
| F5（AC-3/4）删除失败可诊断 | 同上命令（os.rmdir 注入 PermissionError + 无注入对照） | 注入：返回诊断含路径+错误、`CLEANUP_FAILED`、目录保留；对照：目录确不存在、`cleanup done` | PASS | 同上（`test_removal_failure_reports_path_and_error_and_preserves`、`test_normal_removal_leaves_no_registered_path_behind`；证据为重新生成后的同一文件） |
| F6（AC-1/3/4）两个冻结时刻 | 1) `runtime/python` 下 `.venv/bin/python -m pytest -q tests/test_public_api_ingest.py`；2) `runtime/python/.venv/bin/python -I pir/.../012/evidence/reproduce-f1-f6.py`（签名 POST + 内存存储）；3) jshell + 项目 fat jar 内 postgresql-42.7.11.jar 的 `TimestampUtils.toString(Calendar, Timestamp)` | now=`00:14:55.123456789Z` → as_of `00:14:55.123457`；now=`00:14:55.999999900Z` → as_of `00:14:56`；pgJDBC 42.7.11 绑定同两值；时钟读 1 次、通知原始 openTime 不变 | PASS | `evidence/pgjdbc-binding-check.txt`、`evidence/reproduce-after.txt`（F6 段，10:20:30Z 重新生成）、`evidence/pytest-ingest-compat-cleanup.txt`（10:20:22Z 重新生成） |
| F6 对照（真实双端写入） | 完整入口 5b 段：Java/Python 签名 POST 同两纳秒模式，SQL `to_char(...US)` | Java（pgJDBC 42.7.11 实际写入）`.123457` 与 `00:10:01.000000`，Python 相同——与 F6 修复后 Python as_of 舍入规则一致 | PASS | `evidence/run-20261126T094815Z-8bcab4/summary.txt`（`historical storage` 行） |
| AC-3/4/5 完整入口两次（正常 + 受控失败） | 仓库根：`PIR_EVIDENCE_ROOT=$PWD/pir/.../012/evidence runtime/python/.venv/bin/python -B pir/.../009/evidence/run_ingest_suite.py`；第二次加 `PIR10_FAIL_BEFORE_ROLE=1` | 正常：退出 0，`SUCCESS elapsed=29.7s`；受控：退出 1，失败于 `intentional failure before sandbox role creation`；两次 `cleanup done checked_ports=6 listening_after_cleanup=0`，专属运行目录消失；时区 java=Asia/Shanghai、python-utc=UTC、python-asia=Asia/Shanghai；Java JDBC 连接 `127.0.0.1` 回环 | PASS | `evidence/run-20261126T094815Z-8bcab4/`、`evidence/run-20261126T094859Z-7181a1/` |
| 实时未收盘样本（双端拒绝原因断言） | 同上入口 5c 段（桶起点与 offset 同一次读时派生） | 两端均 400 且消息恰为 `candles[0] is not a closed 5m candle`，无行写入、无检查点字段、无新通知 | PASS | 两个 run 目录 `summary.txt`（`unclosed live` 行） |
| 已通过回归保留（历史三纳秒样本 + 四组重发） | 同上入口 5b 段 | `00:10:00.123456789Z`→存储 `.123457`、`.999999900Z`→`00:10:01.000000`、`.999999900Z`@00:09:59 两端 400 未对齐；四组新 nonce 重发 `changed=0 unchanged=1`，通知数各 +1 保持 | PASS | 同上 summary 与 `notifications-*.jsonl` |
| AC-5 独立 runner 单信号与事务回滚 | 同上入口 e2e 段 | runner LISTEN 就绪、e2e ingest 200/changed=1、信号恰 1 条、重发 changed=0、同体重放 401、错签 401、强制回滚 400 且无 K 线/事件/信号残留 | PASS | `evidence/run-20261126T094815Z-8bcab4/summary.txt`（`e2e` 行）、`strategy-runner.log` |
| 定向回归 | `cd runtime/python && .venv/bin/python -m pytest -q tests/test_public_api_ingest.py tests/compat tests/test_pir11_suite_cleanup.py` | 32 passed（ingest 12 + compat 2 + cleanup 18），退出 0，无失败无跳过；本机（root、postgres 账户/组、脚本存在）清理分支 18 项全部执行、0 skipped。证据于验收修复后对最终版脚本重新生成（2026-11-26T10:20:22Z） | PASS | `evidence/pytest-ingest-compat-cleanup.txt` |
| 清理分支测试跳过条件（自证，可选） | 1) 以 `nobody`（uid 65534，真实非 root）运行测试文件与套件脚本的 /tmp 副本；2) `sys.modules` 屏蔽 `pwd`/`grp` 模拟缺失平台；3) 测试文件副本置于仓库外使 `SUITE_PATH` 解析落空 | 1) 8 passed / 10 skipped，跳过原因含 `root=False`；2) 收集成功、8 passed / 10 skipped，原因含 `pwd/grp importable=False`；3) 18 skipped，原因 `batch suite script not found: <路径>`。本机对照 18 passed / 0 skipped。验证副本已删除 | PASS | `evidence/env-check.txt` 第 5 条 |
| 环境残留检查（自证，可选） | 两次入口退出后：`ls /tmp`、`ss -ltnp`、`ps`；验收修复后按最终版复现脚本重跑并再次复核 | 无 `pir11_work_*` 残留（运行自身与复现脚本「故意保留」目录均在运行结束后即时清理，末次复核为空）；回环仅 sshd/containerd/node 宿主既有监听；无本轮 java/uvicorn/postgres/runner 残留；常驻 8091 属既有服务未触碰 | PASS | `evidence/env-check.txt`（已更新） |
| 可选：一次性 PG16 全量回归 | `pg_virtualenv -t -v 16` 临时集群（用后销毁），jar Flyway 建 V1–V28 基库，`TRADEPULSE_TEST_PG_DSN` 指向一次性库，`env -u PG_DSN … .venv/bin/python -B -m pytest -q -ra --tb=line -p no:cacheprovider` | 实测 1 failed / 417 passed / 2 skipped；失败项为既有 `tests/test_live_okx.py::test_parse_okx_spot_symbol_keeps_hyphen`（与第 10/11 轮基线一致），2 skipped 为 PG_DSN 未设的 runner 集成冒烟；集群 5433 已销毁。证据生成于最终版脚本之后（17:54Z）；验收修复 1 仅新增跳过标记，在本机（root、postgres 就绪）不改变任何用例的执行结果，故未重跑 | PASS（可选项） | `evidence/pytest-full-pg16.txt`、`evidence/flyway-pir-review.log` |

## 相对于提示词的偏离

- 复现脚本（`evidence/reproduce-f1-f6.py`）在 F2「重试成功」观察里让假 `createdb` 放行以使流程越过克隆；两次观察均以 main 级真实控制流驱动，仅替换 pg_ctl/进程/监听器边界，与派工「在真实 suite 控制流中替换」一致。
- F6 的 pgJDBC 对照采用两条独立证据：项目 fat jar 内 postgresql-42.7.11.jar `TimestampUtils` 的实际绑定文本（jshell 实测）+ 完整入口中真实 Java 进程经 pgJDBC 42.7.11 落库的 `historical storage` 行；未对 Java 进程注入冻结时钟（第 10/11 轮评审已确立 Java 侧目标值 `.123457`/`00:14:56`，本轮以驱动类与真实落库双重对照）。
- 第 11 轮的 `test_confirmed_stop_removes_only_registered_resources` 断言从「逐路径删除调用列表相等」改为「删除调用集合 ⊆ 登记集合 + 登记路径确不存在」：新实现下父目录删除已覆盖已登记子目录且删除后逐路径核对存在性，断言仍覆盖同一行为。
- 验收修复（同轮）：清理分支测试增加环境跳过条件（见关键决策），用例断言与行为未改；`pytest-ingest-compat-cleanup.txt` 与 `reproduce-after.txt` 因早于最终版脚本而重新生成（含生成时间戳与退出码），`env-check.txt` 相应更新；`reproduce-before.txt` 与带库全量回归证据保持原样（前者是修复前记录，后者晚于最终版脚本且修复 1 在本机不改变执行结果）。
- 无其他偏离；未修改派工允许清单之外的任何文件（复现脚本与证据均在本批次 `iterations/012/` 内）。

## 未解决问题与风险

- `pg_ctl stop -t 60` 的最坏超时窗口（两次尝试约 2 分钟）维持第 11 轮实现；本轮实测停库均秒级完成。
- 复现脚本在 `/tmp` 留下的「故意保留」场景目录（F1 未知保留、F2 未确认保留、F3 清理失败保留、F5 删除失败保留）在验收修复后的重新生成运行结束后已再次清理并复核为空（`env-check.txt` 第 1 条）；评审者复跑脚本会再产生同类目录，需自行清理。
- 清理分支测试的 10 个用例在非 root 或无本机 postgres 账户/组的环境会跳过（原因写明所需条件）；此类环境下 F4 的真实 chown/chgrp 断言与 F1–F3 中经 `main()` 驱动的场景不会执行，需在满足条件的环境复核（本机已全量执行）。
- 全量回归的 1 项既有 OKX 失败与 2 项 runner 冒烟跳过沿用基线，非本轮引入（失败项与第 10/11 轮记录逐字一致）。

## 建议评审重点

- `run_ingest_suite.py`：`stop_cluster` 仅认 status=3（L159-180）、清理未知启动复判三分支（L228-249）、启动登记与分类（L468-490）——是否还有「状态未知但删除」的可达分支。
- `cleanup()`（L187-266）：监听器/服务/集群逐项容错后 `cleanup_errors` 是否可能被遗漏（例如 pg_log 复制失败静默路径是否影响「退出状态反映失败」的语义——当前复制失败不影响数据安全，仅丢证据副本）。
- F2 中止克隆的落点（L515-523）：报错信息与登记保留是否满足「可重试收尾」。
- F4 权限矩阵（L116-145）：`0o770 root:postgres` 是否满足「无关账户不可写」且覆盖 postgres 建日志/建 socket/读角色脚本的真实路径。
- F6：`_datetime_from_ns`（crypto_ingest_service.py L343-357）与 `evidence/pgjdbc-binding-check.txt` 的绑定对照。
- 证据：`reproduce-before.txt`（六项全部复现）与 `reproduce-after.txt`（全部翻转）的成对对照。
