# 实施报告

## 状态
COMPLETED

## 摘要

第 20 轮按活动派工 `iterations/020/repair-prompt-v2.md`（SHA-256 `6794b43f…63592`，送审时未变）完成四项必达结果，四项均有 PASS 证据。

- **R1 索引逐映射归属。** replay 类证据支撑一个映射，须同时满足：脚本存在且非空；为这个确切的 `METHOD /完整路径` 声明了场景；每个场景自己的结果能在记录文件里定位到并且通过。B 验收时发现「把场景声明一并伪造」仍能通过，返修后增加「脚本必须以该动词向该完整路径发过请求」的机械定位（构建器与校验器各一套独立实现）。评审者第 19 轮的四组输入由 `[1,0,0,0]` 变为 `[1,1,1,1]`，B 追加的 10 组对抗探针（含两组自洽伪造）全部被拒。两套检查点 DTO 的 `apiSymbol` 更正为 `symbol`，嵌套 record 声明逐层核对。
- **R2 响应顺序与身份场景。** 引擎按各接口的顺序契约比较：通用 Crypto 检查点查询（含内嵌 checkpoints）按请求顺序逐项断言，新增 m33、m34 两个倒序请求步骤证明响应跟随输入；旧 Binance GET 接受合法排列，拒绝重复、缺项、多项与改值。身份三事实成为必达闸门，缺失即退出 1 并点名克隆与事实；a38 诊断补齐邮件归属、角色与签发时钟。
- **R3 最终通知与整组回归。** 每个克隆在 Java 实例停止后取完整的真实 LISTEN 结果，逐条核对数量与载荷，并写入受控参照。迟到事件、漏发、多发、同数改载荷均退出 1，指针与参照不动。冻结值、漏断言、14 个闸门案例、第 18 轮评审者六项输入、搬移（含无旧 `target/`）在最终代码上复跑通过。
- **R4 行情搜索、详情与 K 线回放。** 三条行情 GET 在 Java 上实测，其中两条在 Python 上同种子对照。预期先于请求按 Java 源码写好，K 线 9 步预期与实测全部吻合。B 验收发现一处被归一化掩盖的真实差异：默认 400 错误体的时间戳 Java 为 `…Z`、Python 为 `…+00:00`。已让时间戳形状进入判定，并对 `public_api/errors.py` 做最小修复（`+6/−1`）。另补客户端实际使用的 `encodeURIComponent` 形式 ID 步骤。

索引起点（as-of 19）measured 11 / partial 79 / pending 10、双端 2；末态（as-of 20）**Java 有回放记录 14/100、双端对照 4/100**、Python 注册 31/100 不变，与派工预期零差额。批次整项发版验收仍为 0/7。

实施按 AGENTS.md 委派给三个 `implementer` 并行完成（索引、回放引擎、行情回放），主会话（B）负责调度与执行验收：读 diff、用独立于交付校验器的探针亲自复跑——索引 14 组、引擎 16 个等价驱动场景、行情 10 个探针、Python 全量。未提交、未推送。

## 工作区与基线

- 任务 ID 和相对批次路径：`2026-11-24-001-java-to-python`，`pir/2026-11-24-001-java-to-python/`，第 20 轮，活动指针 `artifacts.repair_prompt: iterations/020/repair-prompt-v2.md`，首行 `Prompt status: READY`
- 本地任务根目录：`/root/workspace/projects/trade-pulse`
- 提示词基线版本：原始干净基线 `8e84954aba4c6ad494aefc87c6c8448e21fc0dfb`；接手时 HEAD `5b55a52d94e4196ab6a0e2b4eeef5d395458dbba`，分支 `codex/java-to-python-migration`
- 当前版本：HEAD 仍为 `5b55a52d94e4196ab6a0e2b4eeef5d395458dbba`（未提交、未推送），暂存区为空；Java 源码、POM、`tradepulse-bootstrap/target/` 与制品缓存未改动
- 已有未提交文件：第 4–19 轮累积的 22 个已跟踪修改与 31 个未跟踪文件（开工摘要见 `evidence/b-acceptance/workspace-start.json`），本轮均未改动；`.zcode/` 与 `runtime/python/tradepulse_runtime/quant/` 属其他工作，未触碰。第 18 轮 78 份、第 19 轮 119 份冻结文件送审时摘要与开工一致，批次内 `iterations/020/` 之外没有文件在本轮被修改
- 本任务负责的修改文件：
  - 源码：`runtime/python/tradepulse_runtime/public_api/errors.py`（修改，本轮前相对 HEAD 无改动）、`runtime/python/tests/test_pir20_default_error_shape.py`（新增）、`runtime/python/tests/test_pir20_java_baseline_functions.py`（新增）
  - 证据：`iterations/020/evidence/` 下 `index/`、`java-baseline/`、`marketdata-read/`、`checks/`、`b-acceptance/`（B 的验收材料）及两份人读文档，共 321 份
  - 本报告；`state.yaml` 的本轮进度字段
- 生成的 PIR 文档：本报告；`evidence/README.md`；`evidence/step1-status.md`；`evidence/index/README.md`；`evidence/java-baseline/README.md`；`evidence/marketdata-read/README.md`；`evidence/b-acceptance/modified-files.sha256`（全部产物的逐文件摘要）

## 修改文件

完整逐文件 SHA-256 见 `evidence/b-acceptance/modified-files.sha256`（324 条：第 20 轮目录 321 份 + 3 个源码文件；该清单 SHA-256 `268e5f4f09cf2bfee1c7d4fca94557a408a9cf415e3334795fabf2ee54258a5d`）。下表列关键文件，路径相对仓库根。

| 相对路径 | 修改归属及内容 | 未提交文件 SHA-256 或 DELETED |
|---|---|---|
| `runtime/python/tradepulse_runtime/public_api/errors.py` | **本轮修改（R4 双端对照发现的偏离）**：`default_error_body` 的时间戳由 `isoformat(timespec="milliseconds")` 的 `+00:00` 改为与 Java（`java.util.Date` 经 Jackson）一致的 `…Z`。修复前 SHA-256 `314fbd042f31a3702c6948aeda5c9e8ed84d7209288a747ed72f552b068f53e9`，修复前相对 HEAD 零差异（存档 `evidence/marketdata-read/python-fix-before/`） | `b898045b0d583a808ff48210cb4e444a6aec3c8126c19fa71519f24ceee276aa` |
| `runtime/python/tests/test_pir20_default_error_shape.py` | 第 20 轮新增：默认错误体时间戳形状回归（2 例） | `f68d569368596a7b0ef987decda256dc497b6fe834b6c1ca212eb92b55fdc38b` |
| `runtime/python/tests/test_pir20_java_baseline_functions.py` | 第 20 轮新增：引擎纯函数回归（35 例：顺序契约、身份闸门、a38、最终通知、故障、`finalize_listener`、`backends`） | `c7dcc0a6290157527e800faee4c9e6a5687f631646cad47f4cfe23fd421afff0` |
| `pir/…/iterations/020/evidence/index/build_evidence_index.py`、`check_evidence_index.py` | 第 20 轮（019 复制后修改）：逐映射归属 (a)(b)(c)、脚本请求定位、嵌套 record 核对与真实样本核对、逐条目指针门槛（`backends` + `require_backend_kinds`）、`ev-018`/`ev-019` 降级约束 | `8bdfe45a9a0f295077d8f7510d77f008658391e9c7b662469384cbbfe3c16a82` / `ec1a25fafd1c02dfeaef31752c0a13b80d6b6b74ba8668f2af42c50bb369d542` |
| `…/index/annotations/evidence-register.json`、`mappings.json` | 第 20 轮：登记库 78 → 81 条（新增三条 `ev-020-*`，`ev-019-java-baseline` 降级并保留 `superseded_replay_form`）；两处 `apiSymbol → symbol`；11 行追加 `ev-020-java-baseline`，三条行情 GET 行补嵌套声明 | `61b3d1ff325fd901d96a88cefbb11bb4f139c4daf6222a2f4e296b7860a5dd5a` / `c4b2a71168001c3c0ce451a4e104b333d2cbcde4af6ccda972b37fd3a9ed21bd` |
| `…/index/evidence-index.json`、`evidence-index.start.json` | 第 20 轮生成：末态 14/77/9、双端 4；起点 11/79/10、双端 2 | `de7b556896dfe4d7bec457bee7e6c2b7c8343a02c3cb034f3285417cae7a0c1f` / `fbe51c68602ee9357077e5ea2390370364a71434449decbf65a62bb19567a3a8` |
| `…/java-baseline/run_java_baseline.py`、`baseline_common.py`、`scenario_ingest.py`、`scenario_auth.py` | 第 20 轮（019 复制后修改）：顺序契约比较、`REQUIRED_IDENTITY_FACTS` 闸门、最终通知判定与参照条目、新故障 4 类、`finalize_listener`、m33/m34、a38 诊断、顶层 `backends` 键 | `94b9e5af27a50bb2cbac01a66cee284d452f83b2895ed3a38c219d2e1b03cc34` / `e6b1c45c576d4b21827e651e90961fca342c8b4ac6fcf83957e257cc48f986aa` / `faffc48087f9a10c2ae37c09ab988707356d7269911b279e758e1dd8948e6fe3` / `5ad389fc21e94ff9e0bdd1292409f6e4ccce2a1fc8ccb859c7e792a4d5ee7b95` |
| `…/java-baseline/reference.json`、`latest.json` | 第 20 轮生成：参照由 `run-20261127T090926Z-677a55` 建立；指针指向 B 的终验正式运行 `run-20261127T113849Z-5671e8` | `b7553c7e59adfec925336d333c03ead23c8d675161d6b94c63b73b7ad6dfe438` / `d15ba36b1de35e02f4ea7ea25748902387bcb4c6b68b3f2a786c12a9c09e7e40` |
| `…/marketdata-read/run_marketdata_read.py`、`scenario_marketdata.py`、`checks_marketdata_read.py` | 第 20 轮新增：行情只读回放驱动（自持服务锁）、场景与预期先行、反例套件 | `2534a06818263b19a1f64f20dc9d354b95212faf0a69c74646b89d93df2449aa` / `9339b5009790fad0ebc99721344d2bb39f673020f9993d66cdc2c7637f6344a4` / `710216cb6a72283805462d2b668342c6e830c4d42efab13cc596995378ef192e` |
| `…/marketdata-read/reference.json`、`latest.json` | 第 20 轮生成：现行参照由 `run-20261127T105406Z-4390cf` 建立；指针指向 B 的终验正式运行 `run-20261127T113750Z-21faad` | `bc8cfc23f7a9cc9a391f5663090bdf488e5986753bb70aa4fbffc3aec230d2bd` / `a8f9d5f2484401c5fa0b53e597db67d6129636ec1767bf86f7909f1997a39a13` |
| `…/evidence/README.md`、`step1-status.md`、`index/README.md`、`java-baseline/README.md`、`marketdata-read/README.md` | 第 20 轮新增或改写：入口命令、锁约定与清场禁令、步骤 1 现状、各子目录规则 | `b09d326366a877d2a1d042cd9ce9542173f8de1130fb3c08de010cd901a20e38` / `29af09f8d2fe6b40b258081d69b82f143199842408afd92e959643038a0986c3` / `a8d5a5949088bf64bb976b4702c31a7f985a3fc4e957bc94f8e44f2c53b800a9` / `510c718a996f69ed26b29ef5b2644926eafddb34038f6deb2980233080a6ab11` / `5a66ebc3e38a1500d3900c736447d64eea5294f071fdadf4b649995428ee91bc` |
| `…/evidence/b-acceptance/`（29 份） | B 的验收材料：开工基线、修复前复现、三个独立探针脚本及其输出、终验记录 | 见清单；关键：`replay-after/b-drive-results.txt` `a99753526a34458d859f5581425be6492e1f471fb01c663759894e0d551dfdec`、`market-after/b-market-probe-results.txt` `ac35f85cea5b9e8eb21f1ca58fe1ca99d4b6de795e514d7c21fa654f4297e023` |
| `…/evidence/checks/`（27 份）、各 `runs/` 运行目录 | 第 20 轮：索引与引擎的验收套件及输出、正式与反例运行记录（已脱敏） | 见清单 |
| `pir/2026-11-24-001-java-to-python/state.yaml` | 第 20 轮修改：`phase`/`status`/`next_action`、`workspace.current_dirty_files`、`artifacts.implementation_report` | `d259dcc4aadc93436a70ec8535614036fc441449d9cd41523bcd1112e599f1b8`（送审态） |
| `pir/…/iterations/020/implementation-report.md` | 第 20 轮新增：本文件 | 不自列 |

## 关键决策

- **复制后修改，旧轮次冻结。** 与第 19 轮处理第 18 轮的方式相同：第 20 轮的全部修正都在 `iterations/020/evidence/` 下由 019 复制后修改得到，评审者第 19 轮的复现脚本固定读取 019，冻结它才能让「修复前」始终可复现（B 的修复前复现见 `b-acceptance/repro-before/`，与评审者记录逐字一致）。
- **索引归属分三层，缺一不可。** (a) 脚本存在且非空；(b) 为确切 `METHOD /完整路径` 声明场景；(c) 每个场景自己的通过标记能在记录文件里定位到。整份记录的通过标记只作条目级的门，不再单独支撑任何映射；`covers` 降为「涉及」清单。B 验收发现仅凭 (b)(c) 仍可把 candles 的标记冒充给别的接口，返修增加第四层：条目的脚本（及其同目录 import）必须以该动词向该完整路径发过请求，动词依据必须出现在路径出现的那条语句内部。
- **降级不丢历史。** `ev-016-probe-checkpoints` 对 candles 的支撑作废（同份记录里写入的 Java/Python 错误体有差异），对 checkpoints 的支撑保留；`ev-019-java-baseline` 降级为 `test-run`，但把 019 期间的 replay 形态与 019 指针保留在条目内，使起点快照（as-of 19）仍能如实重判出 11，末态（as-of 20）改用判定已修复的 `ev-020-java-baseline`。
- **顺序契约按接口显式声明，而不是全局排序或全局不排序。** 依据 Java 源码：`CryptoIngestService` 的 `LinkedHashMap`（请求顺序）与 `BinanceFuturesIngestService` 的 `Map.copyOf`（无跨 JVM 顺序契约）。判定代码对故障注入保持不可知，故障只作用于记录。
- **最终通知取「完整结果」。** `finalize_listener` 在 Java 实例停止并确认退出后等待静默、停掉监听线程、返回全部载荷；每个克隆与期望的两条事件逐条比较，并核对各步通知增量之和。参照里加入通知条目，使「同数改载荷」也会被参照比较拦下。该函数供行情回放复用（零通知断言）。
- **行情回放是独立驱动，只复用引擎原语。** 为了与引擎修复并行开发，行情驱动不 import 正在修改的引擎模块，只使用 `baseline_common` 的稳定原语；每步比对四张表的行数与内容摘要，时间戳只在形状与 Java 实测一致后才约简为 `<ts>`。预期在任何请求发出前按 Java 源码与 `InstrumentCandleApiTest` 写好。
- **被归一化掩盖的差异按真实偏离处理。** 默认 400 错误体时间戳的 `Z` 对 `+00:00` 不是「等价写法」：派工要求比较完整响应字段，前几轮对错误体也是逐字对照。形状进入判定后，对 Python 做最小修复。依据经 B 独立核实：基线制品内 `DefaultErrorAttributes` 以 `new java/util/Date` 存入 `timestamp`。
- **并行与互斥靠约定，并用一次事故补上了缺口。** 三个任务各写各的子目录，真实服务运行经 `/tmp/pir20-services.lock` 串行。17:28:14 引擎实施者在额度中断前执行了一条清场命令，把行情任务正在运行的集群一并停掉（PostgreSQL 日志 `received immediate shutdown request`，系统日志记有 `su postgres -c "pg_ctl -D … stop -m immediate"`）。受影响的运行按设计失败、指针未动、自身资源已清理，重跑通过。此后向全部实施者明确两条规则：会起服务的脚本自己持锁；任何时候不得停止或删除不是本次命令启动的集群、工作目录与进程。本轮余下的全部运行均未再发生干扰。

## 本轮必达结果自验

命令均从仓库根执行，`py=runtime/python/.venv/bin/python`，`E=pir/2026-11-24-001-java-to-python/iterations/020/evidence`。

| 本轮必达项 / 批次 AC | 验证入口、输入与命令 | 预期与实测结果 | 判定 | 证据位置 |
|---|---|---|---|---|
| R1 · 逐映射核对索引（AC-1/3/4） | (1) 评审者四组输入 `$py -B $E/checks/check-index.py`；(2) B 的 14 组对抗探针 `$py -B $E/b-acceptance/b-index-probes.py`；(3) 实施者套件 `$py -B $E/checks/check_index.py`；(4) `$py -B $E/index/build_evidence_index.py --check`、`--as-of 19`、`check_evidence_index.py`；(5) 指针推进后复跑 (2)(4) | 预期：四组输入全部退出 1；伪造、缺脚本、兄弟路由、动词伪造、嵌套字段名写错全部被拒；正常重建与校验通过；计数由证据重算。实测：(1) `[1, 1, 1, 1]`，修复前为 `[1, 0, 0, 0]`（B 复现）。(2) `SUMMARY 14/14`，其中两组自洽伪造在返修前退出 0、返修后退出 1，原因为 `stored {'supported': True…} vs recomputed {'supported': False…}`。(3) 18 个反例全部拒绝、正例通过、三个指针同时换向仍 `NO-DRIFT`、100 行全行核查零异常。(4) `NO-DRIFT`；`OK: 2 index file(s) validated (rescan=100 mappings)`；起点 `measured=11 partial=79 pending=10 dual_verified=2 registered=31`，末态 `14 / 77 / 9`、`dual_verified=4`；连续构建字节一致；输出不含 `runs/run-`。(5) B 的两次正式运行推进两个指针后，两个索引文件 SHA-256 与推进前相同（末态 `de7b5568…`、起点 `fbe51c68…`），`--check` 仍 `NO-DRIFT` | PASS | `$E/index/`、`$E/checks/index-*.txt`、`$E/checks/check_index.py`、`$E/b-acceptance/final-index-check.txt`、`$E/b-acceptance/repro-before/index-probes-before.txt` |
| R2 · 响应顺序与身份场景（AC-1/2/4） | B 的等价驱动 `$E/b-acceptance/b-drive.py <场景>`（经 `redirect()` 调真实 `main()`，每场景独立进程、临时输出目录）；`$py -B $E/checks/check-auth.py`（锁内）；pytest | 预期：请求顺序被违反即失败，合法换序通过，身份必达情形缺失即非零并点名。实测 16 个场景全部符合预期退出码：`normal` 退出 0（11/11、645 断言零失败、身份三事实均出现）；评审者同款 `generic-order` 退出 1（m09、m34 顺序断言失败，克隆差异与参照差异同时报出）；B 的 `empty-order`（m01、m33）退出 1；`legacy-permutation`（clone-b 旧 GET 真实倒序）**退出 0**；`legacy-duplicate`、`legacy-value` 退出 1；`auth-missing`（评审者替身法令三事实全缺）退出 1，原因逐条为 `clone-a: required identity observation missing: same_value_pair_within_clone (attempts=40)` 等；`fault-drop-identity-a/-b` 退出 1。a38：正常样本期望等于实际，`role`/`email`/`time` 三个单错输入分别显示 `role_is`、`email_is`、`iat_within_clock_tolerance` 不一致。pytest 60 passed | PASS | `$E/java-baseline/`、`$E/b-acceptance/replay-after/b-drive-results.txt`（16 行 `B-DRIVE`，`# overall=0`）、`$E/b-acceptance/engine-checks-rerun/check-auth.txt`、`$E/b-acceptance/repro-before/{generic-order,auth}-before.txt` |
| R3 · 最终通知和整组回归（AC-1/3/4） | 同上驱动的 `late-event`、`late-event-b`、`frozen-value`、`missing-assertions`、三个通知故障；锁内 `$E/checks/check-replay-gates.py`、`check-samples-fixed.py`、`redirect-demo.py`、`relocation-check.py`；索引与契约清单 | 预期：多发、遗漏、同数改载荷均失败且原因可定位；失败运行不推进指针、不改参照；清理正常；既有负例保持有效。实测：`late-event`（评审者方法：独立 PG 连接再提交一条已知事件）退出 1，原因 `clone-a: expected 2 final notifications, recorded 3; extra event(s): {"instrumentId": "BINANCE:SWAP:BTC-USDT", …}`，另有通知增量之和 2≠3 与参照通知条目差异；`late-event-b` 退出 1；`fault-drop-notification`（`recorded 1; missing event(s)…`）、`fault-add-notification`、`fault-mutate-notification-payload`（`final notification #1 payload differs`）均退出 1。以上每个失败场景 `latest_changed=false`、`reference_changed=false`、`listening_ports=[]`、无泄漏目录。`frozen-value`、`missing-assertions` 仍退出 1。闸门 14 案例 `failures=0`（制品身份三类在起集群前被拒；对照与诱饵进程退出 0 并推进指针；其余退出 1 指针持住；不带 `--force` 的重建被拒）。第 18 轮评审者六项输入在 020 函数上全部符合预期。搬移复跑 `failures=0`（副本内回放 11/11 且与参照一致，无旧 `target/` 的变体通过）。索引 `--check` `NO-DRIFT`；契约清单 2 passed | PASS | `$E/b-acceptance/replay-after/b-drive-results.txt`、`$E/b-acceptance/engine-checks-rerun/{check-replay-gates,check-samples-fixed,redirect-demo}.txt`、`$E/b-acceptance/final-relocation-check.txt`、`$E/b-acceptance/repro-before/late-event-before.txt`、`$E/java-baseline/README.md` |
| R4 · 行情搜索、详情与 K 线回放（AC-1/3/4） | (1) 正式运行 `$py -B $E/marketdata-read/run_marketdata_read.py --label B-acceptance-final`；(2) B 的探针 `$E/b-acceptance/b-market-probe.py <场景>`；(3) 实施者套件 `$py -B $E/marketdata-read/checks_marketdata_read.py`；(4) Python 回归 | 预期：Java 3/3 新映射与其中双端 2/2 均有通过记录，整个查询流程零写入、零通知。实测 (1)：`run-20261127T113750Z-21faad` 退出 0——`GET /api/v1/marketdata/instruments`、`GET …/instruments/{instrumentId}` 两端 PASS，`GET …/candles` 仅 Java PASS；276 条断言零失败；`backend_diff_count=0`；两端四张表行数与内容摘要前后一致、全库行数不变；两端完整监听结果均为空；与参照一致；指针推进；清理正常。K 线 9 步预期与实测全部 `match=true`（`to` 严格小于、`from`+`to` 两端包含、默认 limit 300、升序、末条 source/asOf、空结果、400 与 404）。(2) B 的 10 个场景符合预期：`normal` 退出 0；在 HTTP 层直接改真实响应的列表倒序、K 线倒序、改 Python 一个字段、给 Python 多加一个字段、把 Python 时间戳改回 `+00:00`（报 `"<ts>" != "2026-…+00:00"`）均退出 1；场景层真实写入（`zero-write violated on clone-python`）与真实通知（`final notifications not empty for clone-java`）均退出 1；漏步骤、漏断言退出 1；失败场景指针与参照未动。(3) 实施者 9 个反例加正例全部符合预期。(4) 选定集 194 passed（含新回归）；真实 PG 用例在一次性 V28 库上 18 passed | PASS | `$E/marketdata-read/`（正式运行目录、`checks/checks-output.txt`、`checks/rescan-secrets-output.txt`、`python-fix-before/`）、`$E/b-acceptance/market-after/b-market-probe-results.txt`、`$E/b-acceptance/final-official-runs.txt` |

补充复验与说明：

- **Python 全量回归**（`$E/b-acceptance/b-pg-tests.py tests`，一次性 PG16 集群由基线制品迁移到 V28）：`1 failed, 508 passed, 2 skipped`。唯一失败是 `tests/test_live_okx.py::test_parse_okx_spot_symbol_keeps_hyphen`（`LIVE_SPOT_ONLY` 文案），为第 1 轮起历轮记录在案的既有失败，该模块不在本批次修改范围内；2 个跳过需 `PG_DSN`。输出：`$E/b-acceptance/pytest-full-output.txt`。
- **脱敏**：B 的两次终验正式运行均用本次运行的敏感值对运行目录独立复扫，引擎 `values_checked=49 files=12 total_hits=0`，行情 `values_checked=15 files=16 total_hits=0`；导出文件复扫后删除。第一次引擎正式运行 `run-20261127T113653Z-dd52c2` 的复扫因 B 拼错目录得到 `files=0`，等于未扫，故补跑了 `run-20261127T113849Z-5671e8` 并正确复扫（两次运行均通过，指针指向后者）。记录：`$E/b-acceptance/final-official-runs.txt`、`final-official-runs-engine-2.txt`。
- **清理**：本轮全部真实运行（B 的 16 + 10 + 2 + 搬移 + 闸门 14，及实施者的运行）结束时 `listening_ports=[]`、无 `pir11_work_*` 泄漏、无引用本制品的残留 java 进程。
- **可选检查**：真实 Maven 构建路径未在本轮重跑，搬移验证使用已缓存且摘要核对一致的制品（真实构建路径第 19 轮已覆盖）。Java 的 Maven 测试套件未运行。
- **外部阻塞**：无。

## 阶段进度

本轮推进的是原方案步骤 1「冻结基线」：验收工具能拒绝错误归属、倒序、多余通知与未达成的身份情形；行情页的搜索、详情、K 线三条读取链路取得可独立复跑的 Java 实测，其中两条完成双端对照。

| 口径 | 本轮起点 | 送审时 | 说明 |
|---|---|---|---|
| 本轮必达项 | 0/4 | 4/4 | R1–R4 均有 PASS 证据 |
| 修复项 / 必达数 | 0/3 | 3/3 | 第 19 轮评审的三项返修（R1–R3） |
| 原目标增量 / 必达数 | 0/1 | 1/1 | R4：Java 新增 3 个映射、其中 2 个双端 |
| 静态方法/路径 | 100/100 | 100/100 | 19 个控制器、96 + 4，重扫与冻结清单逐条相等 |
| 有回放记录的 Java 映射 | 11/100 | 14/100 | 新增 `GET /api/v1/marketdata/instruments`、`…/instruments/{instrumentId}`、`…/candles` |
| 可复跑的双端对照 | 2/100 | 4/100 | 新增两条 instruments GET；candles GET 的 Python 实现留待后续 |
| 只有测试源码或部分证据 | 79/100 | 77/100 | 两个品种 GET 升为实测 |
| 完全没有样本 | 10/100 | 9/100 | `instruments/{instrumentId}` 升为实测 |
| Python 已注册 | 31/100 | 31/100 | 本轮不新增路由；OpenAPI 与契约清单复核一致 |
| 整项发版验收 | 0/7 | 0/7 | 本轮不交付发版项 |

逐映射去向（集合去重）：状态变化的只有 3 行；另 11 行（认证 7、旧 Binance Futures 2、通用 Crypto 2）状态不变，实测依据由已降级的 `ev-019-java-baseline` 切换为 `ev-020-java-baseline`，通用 Crypto 两行的双端场景支撑全部保留。步骤 1 的退出条件仍差：其余 86 个映射的可回放 Java 样本（策略/回测/订阅/Book 26，行情其余 23，PAPER/交易所 15，Agent 12，自定义指标 10），历史密文与回测种子，WS/SSE/MCP 的真实传输样本，以及其余三类事件通道。

## 相对于提示词的偏离

- **委派方式。** 实施按 AGENTS.md 交给三个 `implementer` 子智能体并行完成，主会话负责调度、读 diff 与亲自复跑。这是会话内的分工，不改变派工的交付范围。
- **实施者额度中断与一次资源干扰。** 三个实施者在 17:49 因 5 小时使用上限同时中断，主会话核对磁盘现场后让原实施者带着上下文续做，已完成部分未重做。中断前引擎实施者的清场命令停掉了行情任务的集群（见「关键决策」），受影响的运行 `run-20261127T092738Z-fde6d4` 作为失败记录保留。
- **R1 多一轮返修。** 实施者首次交付后，B 的对抗探针发现自洽伪造仍可通过；返修增加脚本请求定位并收紧了动词窗口（实施者自查发现首版窗口过宽会让邻近行的 GET 借到别的路径）。
- **R4 多一轮返修，并涉及一处共享的 Python 源码。** 实施者首次交付时把时间戳格式差异记为「仅诊断、不比较」。B 认为这是被归一化掩盖的真实偏离，要求形状进入判定并最小修复。修复落在 `public_api/errors.py` 的 `default_error_body`，它是所有非 `ApiException` 默认错误体共用的渲染（中间件 500 与兜底处理器也走它），严格说超出「这两个入口直接使用的路由、服务或数据读取」的字面范围；B 判定它与这两个入口的 400 路径直接相关、且方向与 Java 全局一致，故予采纳，并在此明确说明。同一返修还补了 `encodeURIComponent` 形式的 ID 步骤（de05）与步骤的后端标记。
- **引擎 `results.json` 增加顶层 `backends` 键。** 这是 B 在验收时为索引的通用指针门槛补充的契约字段，只增一键，不影响任何判定。
- **索引 11 行的 evidence 列表追加了 `ev-020-java-baseline`。** 第二阶段派工原写「其余 97 行不动」，但按本轮的归属规则 `covers` 不再产生行级支撑，不加则末态会退回 2 个 measured。实施者如实报告了这处偏离。
- **B 自身探针的两处失误，均已更正并重跑。** (1) 等价驱动首版在同一进程里连跑 17 个场景，前一场景的猴子补丁泄漏到后面的场景，第 3 个场景起结果失真；改为每场景独立进程后重跑，报告采用重跑结果。(2) 首版的旧 GET 换序探针在记录第一条观察后返回了未改动的响应，被引擎的进程内顺序稳定断言正确拒绝；修正探针后该场景按预期通过。另有两处命令拼接失误（引擎复扫目录、索引 `--check` 参数）已在证据文件内注明并补跑。
- **`checks/` 下引擎检查输出早于最终代码。** `check-replay-*-output.txt`、`check-auth-output.txt`、`check-replay-gates-output.txt`、`redirect-demo-output.txt`、`relocation-check-output.txt`、`replay-fault-demos-output.txt` 的时间戳为 17:18–17:46，早于 `backends` 键的加入。实施者报告称恢复后已重跑，但这些落盘文件没有更新。B 没有改动它们，而是在最终代码上亲自复跑，输出放在 `$E/b-acceptance/engine-checks-rerun/` 与 `$E/b-acceptance/final-relocation-check.txt`；本报告的自验结论以 B 的复跑为准。
- **顶层 README 的一处小修正。** 引擎命令段里评审者四个反例会启动真实服务，原稿漏写 `flock` 外壳，B 直接补上（4 行）。
- **证据布局。** 运行目录全部保留：引擎 4 个（建立参照、实施者正式运行、B 的两次终验运行），行情 11 个（首版参照、失败存档、中间版本、现行参照与三次正式运行、B 的终验运行）。行情反例的原始运行目录在 `/tmp/pir20-md-check-*`（26 个，42 MB），被 `checks/checks-output.txt` 引用，属可丢弃产物，B 未删除。

## 未解决问题与风险

- 其余 86 个映射仍没有可回放的 Java 基线；`GET /api/v1/marketdata/candles` 的 Python 公共实现尚未开始。
- `errors.py` 的修复改变所有默认错误体的时间戳渲染。现有 `tests/test_public_api_*.py`、契约清单与全量回归均通过，没有既有消费方依赖旧格式；WS、SSE 等通道的错误体未逐一目检。
- 行情详情的成员分类只用了一个分类验证；多个成员分类时的返回顺序（Java 侧 `findByInstrumentId` 无显式排序）尚无样本。
- 互斥与「禁止清场」是约定而非强制：旧脚本依赖调用方套 `flock`，本机上的其他会话若在同一台机器上运行回放，仍可能互相计入对方的残留进程与工作目录。实施者留下的一批临时文件在仓库外（`/tmp/pir20-check-*.txt`、`/tmp/pir20-md-check-*` 等），B 做了启发式扫描，未发现令牌或口令形态的内容。
- 第 18、19 轮记录的 Java 行为事实继续有效：注册请求两个字段同时非法时 Bean Validation 先报哪个字段在不同 JVM 实例间不稳定；旧 Binance Futures 检查点 GET 的数组顺序没有跨 JVM 契约；V2 迁移固定插入一个默认用户。本轮新增：默认错误体的 `timestamp` 恒为三位毫秒加 `Z`。
- 构建不是字节级可复现的，基线身份以源码树摘要和类摘要为准。运行目录下的 `*.log`（已脱敏）受 `.gitignore` 的 `*.log` 规则忽略，将来提交批次时不会入库。
- Python 全量的既有失败 `test_live_okx.py::test_parse_okx_spot_symbol_keeps_hyphen` 未修复，不在本轮范围。需 `PG_DSN` 的 2 个集成用例未运行。
- Java 的 Maven 测试套件、真实 Maven 构建路径本轮未运行。
- 跨端认证对照仍只有第 5 轮的评审文本，没有可复跑入口；本轮行情回放里 Java 签发的 Bearer 在 Python 上可用，是这条链路的一个真实样本，但不是对照套件。

## 建议评审重点

从仓库根执行。会启动一次性 PG16 集群与 Java/Python 服务，结束后自行清理；除标注「自持锁」的脚本外都要套 `flock -w 3600 /tmp/pir20-services.lock`。请不要停止或清理不是本次命令启动的集群、`/tmp/pir11_work_*` 目录或进程。

```sh
E=pir/2026-11-24-001-java-to-python/iterations/020/evidence
py=runtime/python/.venv/bin/python

# 索引（纯文件处理）
$py -B $E/index/build_evidence_index.py --check                 # NO-DRIFT
$py -B $E/index/check_evidence_index.py                          # OK: 2 index file(s)
$py -B $E/checks/check-index.py                                  # 评审者四组输入，期望 [1, 1, 1, 1]
$py -B $E/b-acceptance/b-index-probes.py                         # B 的 14 组，期望 14/14
$py -B $E/checks/check_index.py                                  # 18 反例 + 正例 + 三指针换向

# 引擎（R2/R3）；每条约 1 分钟
flock -w 3600 /tmp/pir20-services.lock $py -B $E/java-baseline/run_java_baseline.py --label reviewer-rerun   # 退出 0，推进指针
flock -w 3600 /tmp/pir20-services.lock $py -B $E/checks/check-replay.py generic-order       # 退出 1
flock -w 3600 /tmp/pir20-services.lock $py -B $E/checks/check-replay.py late-event          # 退出 1
flock -w 3600 /tmp/pir20-services.lock $py -B $E/checks/check-auth.py                        # 退出 0（内含真实入口全跑）
flock -w 3600 /tmp/pir20-services.lock $py -B $E/checks/check-replay.py frozen-value         # 退出 1
flock -w 3600 /tmp/pir20-services.lock $py -B $E/checks/check-replay.py missing-assertions   # 退出 1
$E/b-acceptance/run-all.sh                                      # B 的 16 场景等价驱动，期望 overall=0，约 20 分钟
$py -B $E/index/build_evidence_index.py --check                 # 指针推进后应仍 NO-DRIFT

# 行情（R4）；自持锁
$py -B $E/marketdata-read/run_marketdata_read.py --label reviewer-rerun     # 退出 0，推进指针
$py -B $E/marketdata-read/checks_marketdata_read.py                          # 9 反例 + 正例
$E/b-acceptance/run-market-all.sh                                           # B 的 10 个探针，期望 overall=0
$py -B $E/index/build_evidence_index.py --check                 # 仍 NO-DRIFT

# 回归
(cd runtime/python && .venv/bin/python -B -m pytest -q -p no:cacheprovider \
  tests/test_pir20_default_error_shape.py tests/test_pir20_java_baseline_functions.py tests/compat)
flock -w 3600 /tmp/pir20-services.lock $py -B $E/b-acceptance/b-pg-tests.py tests   # Python 全量，一次性 V28 库；期望 1 failed（既有）/ 508 passed / 2 skipped
```

- 想复现「修复前」：`019/evidence/review/` 下的评审者脚本固定读取冻结的 019 版本，仍会给出 `[1, 0, 0, 0]`、`generic-order` 退出 0、`late-event` 退出 0；B 的复现记录在 `$E/b-acceptance/repro-before/`。
- 对抗索引时，建议连场景声明一起伪造（不只是 `covers`），这正是 B 在验收中补上的那类输入。
- 对行情回放，建议直接在 HTTP 层改真实响应（倒序、改一个字段、多一个字段、改时间戳形状），并在场景跑完后经独立连接写入一行或发一条 `candle_updated`，而不只是用驱动的 `--fault`。
- `errors.py` 的修复只有 6 行，值得对照 `marketdata-read/python-fix-before/` 与 `run_marketdata_read/scenario_marketdata.py` 里的形状断言看一眼。
