# 第 21 轮证据目录 · 入口总览

任务 `2026-11-24-001-java-to-python` 第 21 轮（返修接管轮，活动派工
`../repair-prompt.md`、计划 `../plan-v2.3.md`）。本轮两部分工作：
（1）索引三件套（构建器/校验器/登记库）按 020 评审意见返修——评审样本、
V1/V4 场景误链接、P2a/P2b 单侧与 joint dual、自洽伪造等全部样本按新行为
拒绝或降级；（2）业务增量「搜索 → 详情 → 公共日线 GET」双端回放与客户端
消费链（`marketdata-candles/`），外加探索性观察暴露的 from/to Instant 参数
绑定 3 处偏离经主会话决定修复。子目录一览：

| 子目录 / 文件 | 内容 | 详细说明 |
| --- | --- | --- |
| `b-baseline/` | **编辑前基线**：工作区起点快照（`workspace-start.json`）、源码/历史证据两份 SHA-256 清单、未提交改动 diff 与副本、改动前冻结副本说明 | `b-baseline/README.md` |
| `index/` | 修复版索引：构建器、校验器、登记库、as-of-20 起点与 as-of-21 末态两份索引文件、契约复扫 | `index/README.md` |
| `checks/` | 索引验收套件（27 反例 + 正例 + 四指针（019/020/021）换向 + 指针泛化单测 + 全 100 行核查）、019 四探针、修复前后反例输出、主会话探针脚本 | 本文「索引」节 |
| `marketdata-candles/` | 双端日线回放与客户端链：31 服务端步 + 3 客户端步的双端零差异回放、esbuild 打包的原前端消费链、18 个探索性绑定探针、绑定修复证据、10 个反例/正例检查 | `marketdata-candles/README.md` |
| `b-acceptance/` | **B（主会话）的验收材料**：真实仓库与冻结副本双场景复跑、反例集与验收套件、探针 9 项预期、双端自验运行、全量离线测试与既有失败证明、收尾快照 | `b-acceptance/README.md` |
| `step1-status.md` | 步骤 1（冻结基线）现状盘点 | 文件自身 |

`../repair-prompt.md`、`../plan-v2.3.md` 为派工材料，不因实施改动；批次根的
`state.yaml` 由 B 按规定字段更新；`../review-report.md` 由独立评审者 A 在评审时
创建，本轮送审时尚不存在。

## 环境前提

- JDK 25 与固定基线 jar：`/tmp/pir19-java-baseline-root/7c09c149f6e8/tradepulse-bootstrap-baseline.jar`
  （SHA-256 `be57b060…f6b017`，与 020 制品记录一致）。**只运行该 jar，不编译**；
  行情驱动启动集群前另核 jar 身份与 28 份迁移逐字节等于仓库。
- PostgreSQL 16（`PIR_PG_BIN` 可覆盖）、`su postgres` 可用、以 root 运行；
  一次性集群只监听随机回环端口，数据/套接字目录在一次性 `pir11_work_*` 工作区。
- 项目 venv：`runtime/python/.venv`；Node 22（客户端链经
  `apps/web/node_modules/.bin/esbuild` 打包后在 Node 中运行）。
- 不触碰 5432 的系统 PostgreSQL、8091/8000/5173 的既有服务。

## 服务互斥与清场禁令（沿用 020 约定）

- **自持锁的驱动不要套 flock 外壳**：`marketdata-candles/run_marketdata_candles.py`
  与 `checks_marketdata_candles.py` 自身 `fcntl.flock` 持有
  `/tmp/pir20-services.lock`（整个运行期间持有；检测到已持锁则跳过自锁直接
  运行）。对它们再套 `flock(1)` 外壳是错误的。
- **会起服务的旧脚本必须套锁**：若调用 020 的引擎脚本（`run_java_baseline.py`、
  `check-replay*.py` 等），调用方套 `flock -w 3600 /tmp/pir20-services.lock`。
- **禁止清场**：任何时候不得停止、删除或「清理」不是你当前这条命令自己启动的
  集群、`/tmp/pir11_work_*` 工作目录、java/uvicorn/postgres 进程；觉得环境不干净
  就停下报告。各运行结束时脚本自行清理自己启动的资源。

## 索引（纯文件处理，不起服务）

从仓库根执行：

```sh
E=pir/2026-11-24-001-java-to-python/iterations/021/evidence
IDX=$E/index
CHK=$E/checks
PY=runtime/python/.venv/bin/python

# 漂移检查（B 终验正式运行推进指针后，复跑确认 NO-DRIFT）
$PY -B $IDX/build_evidence_index.py --check
# 校验（默认校验末态与起点两个文件）
$PY -B $IDX/check_evidence_index.py
# 评审者四组探针（019 移植）：四个用例全部退出 1，脚本整体 exit=0
$PY -B $CHK/check-index.py
# 修复版索引验收套件：27 个反例 + 正例 + 四指针（019/020/021）换向 + 指针泛化单测 + 全 100 行核查
$PY -B $CHK/check_index.py
# 修复前后反例对照输出（静态留档，可重跑生成器对照）
$PY -B $CHK/index-counterexamples.py
# 主会话 9 项预期探针（只读；会把工作区复制 7 次到临时目录，逐场景 build/check）
$PY -B $CHK/main-session-probes.py \
  --source-root "$PWD" \
  --out "${TMPDIR:-/tmp}/pir21-main-session-probes-output.json" \
  --label rerun
# 索引相关纯函数回归（不起服务）
cd runtime/python && .venv/bin/python -B -m pytest -q -p no:cacheprovider tests/compat && cd -
```

## 行情日线（会起服务；自持锁，不要再套 flock 外壳）

```sh
D=$E/marketdata-candles

# 建立受控参照（已有参照且不一致时拒绝覆盖，--force 才替换）
$PY -B $D/run_marketdata_candles.py --establish-reference --label establish-reference
# 正常运行（与参照比较；一致才退出 0 并推进 latest.json）
$PY -B $D/run_marketdata_candles.py --label <名称>
# 全部反例 + 正例（也可单跑，详见目录 README）
$PY -B $D/checks_marketdata_candles.py
```

## B 的验收材料与收尾快照

见 `b-acceptance/README.md`（每个文件的含义与逐条复核命令）。整单复核：

```sh
B=$E/b-acceptance
sha256sum -c $B/sha256-source-after.txt | grep -vc ': OK$'        # 0
sha256sum -c $E/b-baseline/sha256-history-before.txt | grep -vc ': OK$'   # 0
python3 -m json.tool $B/workspace-end.json > /dev/null            # json-ok
```

## 改动前冻结副本（本轮临时资源）

`/tmp/pir21-frozen-asof20/` 是第 20 轮送审后、第 21 轮开工前的工作区冻结副本
（`pir/…/`、`runtime/python/tradepulse_runtime/`、`runtime/python/tests/`、
`tradepulse-bootstrap/src/`，排除 `__pycache__`；两份 SHA-256 清单与基线逐行
一致，见 `b-baseline/workspace-start.json` 的 `frozen_copy` 节）。用途：在
**原始输入**上复现返修后工具的行为与既有失败（如
`b-acceptance/pytest-okx-preexisting-on-frozen.txt` 的 OKX 用例对照），与真实
仓库复跑结果形成「改动前/改动后」对照。它属本轮临时资源，**评审结束后可删除**，
删除不影响任何已归档证据的可复核性（证据中的引用均为输出留档，不依赖该副本存在）。
