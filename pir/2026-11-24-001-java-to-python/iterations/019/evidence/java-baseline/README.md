# 第 19 轮 Java 行为基线（11 个映射，判定修复版）

本目录是第 18 轮同套回放的修复版：可追溯到基线提交 `8e84954aba4c6ad494aefc87c6c8448e21fc0dfb` 的 Java 25 制品、两份相同种子克隆的隔离 PG16、真实 HTTP 回放认证 7 个映射与两套行情采集 4 个映射。第 18 轮评审（CHANGES_REQUESTED）指出验收工具本身放行反例；本轮修复 F2/F3/F4（F1 索引修复在 `../index/`，由并行子任务交付）。第 18 轮送审版本冻结在 `../../018/evidence/java-baseline/`，未做任何修改。

## 与第 18 轮的差异（对应评审发现）

| 评审发现 | 修复 |
| --- | --- |
| F2-a 条目数被吞 | 旧 GET 响应与 ingest 内嵌 `checkpoints` 的**原始有序数组是主记录**；按 symbol 的字典只在 symbol 唯一时作为派生视图。断言覆盖：原始条目数、symbol 无重复且集合正确、每一项业务值（`_raw_item_view` / `_view_rows_actual` / 各 expect）。跨克隆与参照比较用**按 symbol 排序后的列表**（重复、缺项、多项、关键值变化都是差异），不再比较字典（`comparable_step`） |
| F2-b 令牌身份 | 令牌按（克隆, 步骤）保存在 `ScenarioContext.issued`，只查**本次实际签发值**（`ctx.issued_value`）；redactor 只是替换表，同别名重签发时旧值进入 historical 且仍参与落盘脱敏，两克隆签发的所有值都被覆盖。真实回放含令牌身份探针（见下） |
| F2-c a38 不一致 | 期望/实际/判定出自同一个纯函数 `scenario_auth.a38_check`：头部恰为 `{"alg": "HS256"}`、声明键集合恰为六项、`exp - iat == 900` |
| F3-a 跨次差异放行 | 删除“与上一个运行目录比较”的逻辑。每次运行与 `reference.json`（受控成功参照）比较，不一致即失败；失败运行绝不可能成为判断基准 |
| F3-b 漏跑放行 | 映射状态从记录数据推导：每个场景模块声明 `REQUIRED_STEPS`（每克隆必须出现的步骤 ID），闸门逐克隆核对：声明步骤全部恰出现一次、无未声明步骤、每步至少一条断言、全部断言 PASS；另核无未声明映射。退出码由全部闸门决定 |
| F4 路径写死 | 所有路径从 `__file__` 推导（`baseline_common.ROOT`、`build_java_artifact.ROOT`），PG 二进制目录可用 `PIR_PG_BIN` 覆盖（默认 `/usr/lib/postgresql/16/bin`）。第 9 轮驱动不改，加载后由 `baseline_common.adapt_suite` 把 `ROOT`/`PY`/`PG_BIN` 覆盖为当前工作区并断言驱动位于当前根内；019 只调用驱动中不依赖写死路径的函数（cleanup/pg_ctl 走 `PG_BIN` 属性）。`--artifact` 真正生效（传入加载函数、校验 JAR 摘要与**固定基线身份**——source_revision、source_tree_digest、从 JAR 重算的 classes_digest、28 份迁移与当前仓库逐字节一致，任一不满足在启动任何集群之前非零退出；固定值由 `baseline_common` 单点定义、构建与回放共用；实际 JAR 绝对路径与 SHA-256 写入 `results.json` 的 `artifact_used`）。旧 `target/` 制品可选：缺失时记录 `legacy_target_jar.status="absent"`、限制写入 `java-artifact.json` 的 `limitations` 列表，不失败。venv 的可编辑安装会把 `tradepulse_runtime` 指回发送方工作区；`baseline_common.ensure_runtime_on_path()` 在导入前把当前根的 `runtime/python` 插到 `sys.path[0]` 并断言解析路径在当前根内，否则报错退出（`scenario_ingest` 的签名模块同规则） |

## 环境条件

- JDK 25 与 Maven 3.8.7（`~/.m2` 含离线依赖；离线失败时 `--online` 重试并记录）。
- PostgreSQL 16：`PIR_PG_BIN`（默认 `/usr/lib/postgresql/16/bin`）；系统用户 `postgres`（`su postgres`）；以 root 运行。
- 项目虚拟环境 `runtime/python/.venv`（Python 3.12，httpx、psycopg、pytest）。
- 不触碰 5432 的系统 PostgreSQL 与 8091/8000/5173 的现有服务；临时集群只监听随机回环端口，数据/套接字目录在一次性工作区内（`pir11_work_*`），Java 进程强制 `SERVER_ADDRESS=127.0.0.1`、随机 `SERVER_PORT`、`SPRING_DATASOURCE_URL` 指向本集群。正常与失败运行都经第 9 轮驱动的 `cleanup` 确认；无法确认时保留目录并非零退出。同一时刻最多一个临时集群。
- 制品缓存：`<系统临时目录>/pir19-java-baseline-<user>/<source_tree_digest 前 12 位>/tradepulse-bootstrap-baseline.jar`；缓存命中时重验（28 份迁移与仓库逐字节一致）后复用，`--no-reuse` 强制重建。

## 从仓库根执行的命令

```sh
J=pir/2026-11-24-001-java-to-python/iterations/019/evidence/java-baseline
C=pir/2026-11-24-001-java-to-python/iterations/019/evidence/checks

# 1) 构建可追溯制品（基线/HEAD/工作树三方一致；git archive 流摘要必须等于
#    7c09c149f6e869194de2a8f3b03a91b943e9f4ef81bdc1f8261d2bb297d91ab0；
#    JAR 内 28 份迁移与仓库逐字节一致；classes_digest 与第 18 轮
#    a01661ae...9f8efb9 的相等性如实记录，不同机器编译的字节差异不是失败）
runtime/python/.venv/bin/python -B $J/build_java_artifact.py          # [--online] [--no-reuse]

# 2) 建立受控成功参照（只在本次运行通过全部内部闸门后写入 reference.json；
#    已有参照且本次运行与它不一致时会被拒绝——先打印差异，加 --force 才替换）
runtime/python/.venv/bin/python -B $J/run_java_baseline.py --establish-reference --label establish-reference

# 3) 正常运行（默认与参照比较；一致才退出 0 并推进 latest.json）
runtime/python/.venv/bin/python -B $J/run_java_baseline.py --label <说明>

#    一步构建并回放：--build；指定制品：--artifact PATH。加载时按固定基线身份
#    核验（source_revision / source_tree_digest / 从 JAR 重算 classes_digest /
#    JAR 内 28 份迁移与当前仓库逐字节一致），任一不满足在启动任何集群之前
#    非零退出；实际使用的 JAR 绝对路径与 SHA-256 记入 results.json 的
#    artifact_used。构建脚本的限制（如缺旧 target 制品）记在 java-artifact.json
#    的 limitations 列表里
#
#    脱敏复扫辅助通道（可选）：PIR19_SECRETS_DUMP=<evidence 树之外的路径>
#    运行结束时把本次全部口令/令牌/密钥原文写到该路径；**复扫完成后必须删除
#    该 dump 文件**（敏感值导出，不属于证据）
runtime/python/.venv/bin/python -B $J/rescan_secrets.py <dump.json> <run-dir>

# 4) 故障注入验证（验证专用；故障只作用于已记录的观测，在判定之前注入）
runtime/python/.venv/bin/python -B $J/run_java_baseline.py \
  --fault 'drop-steps=POST /api/v1/auth/logout-all@clone-b'    # 漏掉一个克隆的映射
#   KIND: drop-steps=<映射或路径后缀>@<clone|both>      只删步骤（断言保留）
#         drop-assertions=<映射>@<clone|both>            只删断言（步骤保留）
#         mutate-notification=<步骤ID>@<clone|both>      变更已记录的通知计数
#         add-step=<映射>@<clone|both>                   追加未声明步骤
#   “参照被改”反例 = 先篡改 reference.json 再正常运行（见 checks/check-replay-gates.py）

# 5) R7 全部反例与正例（经真实入口；含两个不启动集群的制品身份反例、
#    establish 拒绝/force 替换两案例）
runtime/python/.venv/bin/python -B $C/check-replay-gates.py

# 5b) 等价驱动示范：通过 run_java_baseline.redirect() 重定向后用被改参照跑
#     真实入口（预期退出 1、指针不写、参照文件不变）
runtime/python/.venv/bin/python -B $C/redirect-demo.py

# 6) 评审者六项输入对照（冻结 018 vs 修复版）
runtime/python/.venv/bin/python -B $C/check-samples-fixed.py

# 7) 搬移验证（另一绝对路径副本、副本自身 venv；含缺旧 target 制品变体）
runtime/python/.venv/bin/python -B $C/relocation-check.py
```

## 参照与指针的语义

- `reference.json`（schema `pir19-java-baseline-reference/1`）由一次通过全部内部闸门的运行用 `--establish-reference` 写入：归一化可比步骤（每克隆每步一条，令牌抽象、顺序无关数组排序、原始条目数保留）、该次 `results.json` 的 SHA-256、制品身份（jar_sha256/classes_digest/source_revision/source_tree_digest）与声明清单。
- **防误用保护**：已有参照且本次运行与它不一致（步骤不等或制品身份不符）时，`--establish-reference` 会先打印与现有参照的差异并**拒绝覆盖**（非零退出）；只有再给 `--force` 才会替换。参照不存在时照旧建立。与现有参照一致的运行可直接重立，无需 `--force`。
- 默认运行与参照比较：可比步骤逐条相等才算一致；不一致退出 1，差异定位到（克隆, 步骤 ID）。**制品身份是闸门**：参照与本运行制品的 `source_tree_digest`、`classes_digest` 必须一致，否则失败并写入 `failure_reasons`；JAR 字节摘要是否一致单独记录为 `jar_bytes_match_reference`（信息项——不同机器重建的 JAR 字节可以不同，类字节一致即可比）。`latest.json` 带 `reference_artifact_identity_matches`、`jar_bytes_match_reference` 与 `reference_results_sha256`。
- `latest.json`（成功指针）只在完全成功的运行后推进；失败运行后，指针与参照保持原样有效。没有“上一次运行”比较：失败运行不会成为任何后续判断的参考。

## 退出码

- `0`：11 个映射在两个克隆上按声明清单完整出现（无缺失/重复/未声明步骤，每步有断言）、全部断言 PASS（含令牌身份探针断言）、克隆间归一化观测零差异、与参照一致、清理确认（集群确认停止、端口无监听、无 Java 进程残留、无 `pir11_work_*` 残留）。
- `1`：以上任一不成立。`results.json` 的 `failure_reasons` 逐条给出可定位原因（缺哪些步骤、哪条断言、哪个克隆差异、参照哪一步不一致、清理哪里未确认）；`summary.txt` 末尾含 traceback。
- `2`：`--fault` 参数无法解析（未启动任何集群）。

## 残留进程检查口径

“无 Java 进程残留”只统计**可执行名（`comm`）恰为 `java`** 且命令行包含**本次运行实际使用的那个 JAR 的绝对路径**的进程（`baseline_common.java_processes_running_with`，直接读 `/proc`）。不做文件名全局匹配：命令行、编辑器或并行脚本里 merely 提到这个文件名的非 Java 进程（如 `sh -c 'sleep 300' <jar>`）不会被计入，`decoy-process` 反例验证了这一点。

## 故障注入（仅用于验证）

故障在回放完成后、判定开始前作用于**已记录的观测**；判定代码对故障一无所知。`mutate-notification` 会对该步已记录的通知计数断言做一致修改（计数 +1 且该条记录判定翻为 FAIL），克隆比较同时可见。`check-replay-gates.py` 逐一演示：参照被改（m01 `missingBarsIn72h` 864→863）、漏掉一个/两个克隆的整映射、只删断言、只删步骤、变更通知、多出未声明步骤，以及不加故障的正例；打印每次退出码、指针/参照前后状态、定位原因与清理结果。

## 令牌身份（F2-b）

每个克隆每步把服务器实际签发的 access/refresh 原值存入该克隆的 `issued` 表；后续步骤按（克隆, 步骤）别名取值。真实回放末尾的探针用有界重试（≤40 次登录）构造三种情形并把事实记入 `results.json` 的 `token_identity`：clone-a 两次同秒登录得到字节相同的令牌（同值对）、克隆 B 首个值强制不同于 clone-a（跨克隆异值）、克隆 B 越过秒界后取得不同值（同克隆异值）；探针断言另验证 issued 存储按克隆隔离、redaction 覆盖两克隆全部签发值（含同别名历史值）。无法构造时如实记录尝试次数与原因（不是失败）。落盘证据只有事实与计数，无令牌原文。

## 归一化规则

- 动态值用固定别名：用户 UUID → `<userA>`/`<userB>`/`<userC>`；令牌 → `<access:步骤>`/`<refresh:步骤>`（比较时抽象为 `<access>`/`<refresh>` 标记）；口令/密钥/nonce 同第 18 轮。
- 行情业务时间运行开始固定一次（`aligned`）；`lagSeconds` 界内归一 `<lag>`；框架错误时间戳界内归一 `<ts>`；`expiresIn` 必须恰为 900。
- 检查点类数组：记录层保留原始顺序与原始条目数（`items`/`count`/`symbols`/`duplicate_symbols`/`order`，字典视图仅在唯一时给出）；断言按结构化行（计数 + 重复列表 + 排序后的 `[symbol, …]` 行）；比较层用排序后的完整条目列表 + 条目数。
- SQL 快照只记计数与状态字段；口令哈希与令牌哈希不落盘。落盘前后各做一次脱敏扫描（含 historical 值），替换计数记入 `results.json`。

## 产物（`runs/run-*/`）

`runs/` 送验时保留**三个**目录，各自角色：

1. **建立参照的运行**（`--establish-reference` 的那次）：`reference.json` 的 `established_from` 指向它，参照的 `results_sha256` 可在该目录的 `results.json` 上复核——受控成功参照因此可对账，不可被静默替换（替换需 `--force`，且替换者的运行目录同样保留）。
2. **final-run-1 / final-run-2**：其后的两次正常运行，均与参照一致；`latest.json` 指向其中最新一次。

更早的运行目录在送验前删除。`--establish-reference` 拒绝覆盖时（未加 `--force`）本次运行的目录仍留在 `runs/` 下供定位，但指针与参照不被改动。

| 文件 | 内容 |
| --- | --- |
| `results.json` | schema `pir19-java-baseline-results/1`：`artifact_used`（实际 JAR 路径/SHA-256）、每映射步骤/断言/覆盖明细/原因、全部断言、`token_identity`、克隆与参照比较、`fault_injection`、清理核验、`failure_reasons`、`exit_code` |
| `assertions.json` | 扁平断言列表（每克隆逐条 PASS/FAIL，含探针断言） |
| `compare.json` | 克隆差异 + 参照比较（第 18 轮的“与上次运行比较”已删除） |
| `samples.redacted.json` | 每映射代表性脱敏样本 |
| `summary.txt`、`java-clone-*.log`、`seed-java.log`、`postgres.log`、`notifications-*.jsonl` | 进度日志（失败含 traceback）、服务/集群日志、LISTEN 原始载荷 |
| `sanitize-report.json` | 两轮脱敏替换计数 |

## 检查脚本（`../checks/`）

| 脚本 | 作用 |
| --- | --- |
| `check-replay-gates.py` | R7 全部反例与正例，共 14 个案例，经 `main()` 真实入口（重定向一律走 `run_java_baseline.redirect()`）：3 个**不启动集群**的制品身份反例（`artifact-wrong-tree-digest`、`artifact-wrong-classes`、`artifact-corrupt-jar`——自洽记录指向非 JAR 文件，必须干净拒绝且无调用栈）、`decoy-process` 正例（argv 里带 JAR 路径的**非 Java** 进程存活期间运行不得被判失败）、establish 拒绝/force 替换两案例，以及原有的 8 个真实回放反例与正例（对照/改参照/漏映射一克隆/两克隆/只删断言/只删步骤/改通知数/加未声明步骤）。输出退出码/指针/参照前后/清理结果；本目录 `reference.json` 建立后运行 |
| `redirect-demo.py` | 等价驱动最小示范：`run_java_baseline.redirect(runs_dir=…, latest_json=…, reference_json=…)` 重定向后调用真实 `main()`，用被篡改的参照副本对照真实观测（预期退出 1、指针不写、参照文件不变）。**等价驱动必须走 `redirect()`**；`run_java_baseline` 模块上没有可赋值的同名属性 |
| `check-samples-fixed.py` | 评审者六项输入分别送入冻结 018（跑其原脚本）与修复版函数，输出并排保存；含 R3 全部条目反例与 R7 的函数级反例 |
| `relocation-check.py` | 另一绝对路径构造同版检出副本，从副本根、用副本 venv 执行构建/索引/双克隆回放，打印各模块根目录、`tradepulse_runtime`/签名模块真实解析路径、实际 JAR 路径与 SHA-256；缺旧 `target/` 变体验证受支持路径；结束清理副本 |
| `reviewer-check-samples-018-output.txt`、`check-samples-fixed-output.txt`、`check-replay-gates-output.txt` | 上述脚本留存的输出 |
