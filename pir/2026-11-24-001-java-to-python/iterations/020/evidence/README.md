# 第 20 轮证据目录 · 入口总览

任务 `2026-11-24-001-java-to-python` 第 20 轮（PIR 2.2.1 同轮改派，活动派工 `../repair-prompt-v2.md`）。四个必达结果 R1–R4 的交付分四个子目录：

| 子目录 | 内容 | 详细说明 |
| --- | --- | --- |
| `index/` | 100 个 Java HTTP 映射的逐映射证据索引（构建器、校验器、登记库、起点/末态两份索引文件） | `index/README.md` |
| `java-baseline/` | 引擎 R2/R3 修复：11 个映射的双克隆 Java 基线回放（顺序契约、必达身份事实、最终通知） | `java-baseline/README.md` |
| `marketdata-read/` | 行情 R4：三条行情 GET 的真实只读回放（Java 实测 + 前两条双端对照，零写入零通知） | `marketdata-read/README.md` |
| `checks/` | 索引验收套件（本文「索引」节）与引擎的反例/搬移脚本（引擎 README「环境条件与命令」节） | — |

`step1-status.md` 为步骤 1（冻结基线）现状盘点：起止计数、每个数字的来源、逐映射去向与剩余待办。B 的验收材料在 `b-acceptance/`（含 `b-index-probes.py` 对抗探针）；`review-before-replan.json`、`../repair-prompt*.md`、`../review-report.md` 为派工与评审材料，均不因实施改动。

## 环境前提（两个回放子目录共用）

- Java 25 制品：**缓存命中**的固定基线 jar（`java-baseline/java-artifact.json`：`jar_sha256=be57b060…b017`、classes digest `a01661ae…efb9` 与 18/19 轮一致、source `8e84954a…dfb`；路径 `/tmp/pir19-java-baseline-root/7c09c149f6e8/tradepulse-bootstrap-baseline.jar`）。只运行该 jar，不编译。
- PostgreSQL 16（`PIR_PG_BIN` 可覆盖）、`su postgres` 可用、以 root 运行；一次性集群只监听随机回环端口，数据/套接字目录在一次性 `pir11_work_*` 工作区。
- 项目 venv：`runtime/python/.venv`；纯函数回归见下方索引/引擎命令。

## 服务互斥与清场禁令

- **会起服务的旧脚本必须套锁**：引擎的 `checks/check-replay.py`、`check-auth.py`、`check-replay-gates.py`、`redirect-demo.py`、`relocation-check.py`、引擎/行情的 `run_java_baseline.py`、`build_java_artifact.py` 等沿用引擎 README 的约定——调用方套 `flock -w 3600 /tmp/pir20-services.lock`（同一时刻最多一个临时集群）。
- **自持锁的脚本不要再套 flock 外壳**：`marketdata-read/run_marketdata_read.py` 与 `marketdata-read/checks_marketdata_read.py` 自身 `fcntl.flock` 持有 `/tmp/pir20-services.lock`（检测到已持锁则跳过自锁直接运行）。
- **禁止清场**：任何时候不得停止、删除或「清理」不是你当前这条命令自己启动的集群、`/tmp/pir11_work_*` 工作目录、java/uvicorn/postgres 进程；觉得环境不干净就停下报告。各运行结束时脚本自行清理自己启动的资源。

## 索引（R1 · 纯文件处理，不起服务）

从仓库根执行：

```sh
IDX=pir/2026-11-24-001-java-to-python/iterations/020/evidence/index
CHK=pir/2026-11-24-001-java-to-python/iterations/020/evidence/checks
PY=runtime/python/.venv/bin/python

# 生成起点快照（as-of 19：忽略 iterations/020 下一切证据，沿用 019 指针）
$PY -B $IDX/build_evidence_index.py --as-of 19
# 生成末态索引（as-of 20：并入 020 引擎/行情指针）
$PY -B $IDX/build_evidence_index.py
# 漂移检查（B 的终验正式运行推进指针后，只需复跑本命令确认 NO-DRIFT）
$PY -B $IDX/build_evidence_index.py --check
# 校验（默认校验末态与起点两个文件）
$PY -B $IDX/check_evidence_index.py [FILE ...]
# 索引验收套件：18 个反例 + 正例 + 三指针换向 + 指针泛化单测 + 全 100 行核查
$PY -B $CHK/check_index.py
# 评审者四组探针（019 评审 check-index.py 移植）：四个用例全部退出 1
$PY -B $CHK/check-index.py
# B 的 14 组对抗探针（只读）
$PY -B pir/2026-11-24-001-java-to-python/iterations/020/evidence/b-acceptance/b-index-probes.py
# 索引搬移验证（另一绝对目录 + 副本 venv）
$PY -B $CHK/index-relocation.py
# 索引相关的纯函数回归（不起服务）
cd runtime/python && .venv/bin/python -B -m pytest -q -s tests/compat -p no:cacheprovider
```

## 引擎（R2/R3 · 会起服务，按上方锁约定）

从仓库根执行（`J`/`C`/`PY` 定义与引擎 README 一致；此处照录入口，参数详见 `java-baseline/README.md`）：

```sh
J=pir/2026-11-24-001-java-to-python/iterations/020/evidence/java-baseline
C=pir/2026-11-24-001-java-to-python/iterations/020/evidence/checks
PY=runtime/python/.venv/bin/python

flock -w 3600 /tmp/pir20-services.lock $PY -B $J/build_java_artifact.py
# 建立受控参照（不一致拒绝覆盖，--force 才替换）
flock -w 3600 /tmp/pir20-services.lock $PY -B $J/run_java_baseline.py --establish-reference --label establish-reference
# 正常运行（与参照比较；一致才退出 0 并推进 latest.json）
flock -w 3600 /tmp/pir20-services.lock $PY -B $J/run_java_baseline.py --label <名称>
# 故障注入验证（记录层，判定不可知）
flock -w 3600 /tmp/pir20-services.lock $PY -B $J/run_java_baseline.py --fault 'drop-notification=clone-a'

# 评审者四类反例（每个都会启动一次性集群与 Java 实例，必须套锁）
flock -w 3600 /tmp/pir20-services.lock $PY -B $C/check-replay.py generic-order
flock -w 3600 /tmp/pir20-services.lock $PY -B $C/check-replay.py late-event
flock -w 3600 /tmp/pir20-services.lock $PY -B $C/check-replay.py frozen-value
flock -w 3600 /tmp/pir20-services.lock $PY -B $C/check-replay.py missing-assertions
flock -w 3600 /tmp/pir20-services.lock $PY -B $C/check-auth.py
flock -w 3600 /tmp/pir20-services.lock $PY -B $C/check-replay-gates.py
flock -w 3600 /tmp/pir20-services.lock $PY -B $C/redirect-demo.py
$PY -B $C/check-samples-fixed.py
flock -w 3600 /tmp/pir20-services.lock $PY -B $C/relocation-check.py
cd runtime/python && .venv/bin/python -B -m pytest -q -p no:cacheprovider \
  tests/test_pir20_java_baseline_functions.py tests/compat tests/test_pir19_java_baseline_functions.py
```

## 行情（R4 · 自持锁，不要再套 flock 外壳）

```sh
D=pir/2026-11-24-001-java-to-python/iterations/020/evidence/marketdata-read
py=runtime/python/.venv/bin/python

# 建立受控参照
$py -B $D/run_marketdata_read.py --establish-reference --label establish-reference
# 正常运行（与参照比较；一致才退出 0 并推进 latest.json）
$py -B $D/run_marketdata_read.py --label <名称>
# 全部反例 + 正例（也可单跑：positive reverse-items mutate-value drop-step
#   drop-assertions inject-write add-notification python-deviation ts-format）
$py -B $D/checks_marketdata_read.py
# 指定制品记录
$py -B $D/run_marketdata_read.py --artifact <path-to-java-artifact.json> --label <名称>
```
