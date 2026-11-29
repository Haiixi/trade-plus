# 第 21 轮 · B（主会话）验收材料

主会话（代理 B）在实施方交付后**亲自复跑**的验收证据：索引三件套在真实仓库与
改动前冻结副本上各跑一遍、反例集与验收套件双场景复跑、主会话探针 9 项预期、
双端日线驱动自验运行一次、真实仓库全量离线测试一次，以及该全量测试中唯一失败
（`tests/test_live_okx.py::test_parse_okx_spot_symbol_keeps_hyphen`）**属既有问题**
的冻结副本对照证明。除 `pytest-okx-preexisting-on-frozen.txt` 由本轮证据打包时
补跑外，其余均为 B 在收尾快照（`workspace-end.json` 的 `captured_at`）之前实测。

## 文件清单

| 文件 / 目录 | 内容 | 实测结果 |
| --- | --- | --- |
| `main-session-rerun-frozen/` | B 在**改动前冻结副本** `/tmp/pir21-frozen-asof20` 上用返修后工具复跑（输入为 as-of-20 的证据树，故计数是 31/100、dual 2→4 等 020 末态口径） | `01` --check NO-DRIFT + 校验器 OK + 019 四探针全部退出 1；`02` 反例集 12 样本 48 项检查全 PASS；`03` 验收套件 62 PASS |
| `main-session-rerun-real-repo/` | B 在**真实仓库**上用返修后工具复跑（含 021 双端指针，计数 32/100、dual_verified=5） | `01` 四探针 `[1,1,1,1]`；`02` 反例集 **13 样本 58 项检查**全 PASS（比冻结场景多 `missing_python_021` 样本：021 dual 条目被拔掉 python 侧后正确降级 5→4）；`03` 验收套件 **62 PASS**；`04` 主会话探针 **9 项预期**全 PASS（`ALL_EXPECTATIONS_MET=True`，每个场景 build/check 双 0） |
| `self-verify-run/` | B 亲自重跑双端日线驱动的 stdout（`b-self-verify-1.log`）与指针前后对照（`latest-before-self-verify.json` 指向 `run-20261127T151923Z-f5a148` → `latest-after-self-verify.json` 指向 `run-20261127T191905Z-efa9f7`） | 运行标签 `b-self-verify-1`，目录 `runs/run-20261127T191905Z-efa9f7`，退出 0、耗时 43.5s；**180+180=360 条断言全部 PASS**（`assertions.json total=360 failed=0`）；31 步双端零差异、零写入、零通知、冻结 Java 闸门 0 差异；重跑后索引 `--check` 仍 NO-DRIFT |
| `pytest-full-output.txt` | B 在真实仓库跑的**全量离线测试** | **1 failed / 540 passed / 20 skipped**（61.84s，退出 1）；唯一失败 `tests/test_live_okx.py::test_parse_okx_spot_symbol_keeps_hyphen`（期望 `UNSUPPORTED_INSTRUMENT`、实际 `LIVE_SPOT_ONLY`） |
| `pytest-okx-preexisting-on-frozen.txt` | **既有失败证明**：`PYTHONPATH` 指向改动前冻结副本，只跑 `tests/test_live_okx.py`（本轮证据打包时补跑） | `tradepulse_runtime` 解析到 `/tmp/pir21-frozen-asof20/runtime/python/tradepulse_runtime/__init__.py`（确证被测为冻结副本）；同一用例以相同方式失败：**1 failed / 7 passed**、退出 1 —— 该失败与本轮 8 个改动文件无关，改动前就存在 |
| `sha256-source-after.txt` | 收尾源码清单：`runtime/python/tradepulse_runtime/public_api/` 与 `runtime/python/tests/` 全部文件（排除 `__pycache__`、`.pytest_cache`），与 `../b-baseline/sha256-source-before.txt` 同口径 | 78 条 = before 77 + 新增 `tests/test_public_api_marketdata_candles.py`；逐条 `sha256sum -c` 全 OK |
| `sha256-history-check.txt` | 016–020 历史证据对照清单复核（命令与统计） | `sha256sum -c ../b-baseline/sha256-history-before.txt`：668/668 OK，**非 OK 0 条** |
| `workspace-end.json` | 收尾快照：git 状态、两份源码清单对照（changed/added/removed）、历史复核结果、与 `../b-baseline/workspace-start.json` 的计数对照 | HEAD 仍 `5b55a52d…8dbba`；暂存 0；changed 8、added 1、removed 0（见下） |
| `modified-files.sha256` | 第 21 轮目录（除 `implementation-report.md` 与本清单自身）+ 本轮改动/新增源码文件的 SHA-256 清单，`sha256sum -c` 可复核 | 见清单首部注释；评审可整单复核 |

`workspace-end.json` 的源码对照（改动恰为派工允许的范围）：

- **changed（8）**：`public_api/errors.py`、`public_api/marketdata_service.py`、
  `public_api/router_marketdata.py`、`public_api/spring_binding.py`、
  `public_api/store.py`（各含 before/after SHA-256）、
  `tests/compat/backlog.json`、`tests/compat/test_contract_coverage.py`、
  `tests/conftest.py`；
- **added（1）**：`tests/test_public_api_marketdata_candles.py`；
- **removed：空**。

## 在仓库根复核（可复制命令）

```sh
E=pir/2026-11-24-001-java-to-python/iterations/021/evidence
B=$E/b-acceptance
PY=runtime/python/.venv/bin/python

# 两份清单逐条复核：
sha256sum -c $B/sha256-source-after.txt | grep -vc ': OK$'
#   → 应输出 0（收尾清单与当前树逐条一致）
sha256sum -c $E/b-baseline/sha256-source-before.txt | grep -vc ': OK$'
#   → 对「改动后的」当前树预期恰为 8 条非 OK（FAILED 的即本轮改动的 8 个文件：
#     errors/marketdata_service/router_marketdata/spring_binding/store.py 与
#     compat/backlog.json、compat/test_contract_coverage.py、conftest.py）；
#     各文件编辑前的字节副本在 $E/b-baseline/before/
# 历史证据 016–020 未被改动（应输出 0）
sha256sum -c $E/b-baseline/sha256-history-before.txt | grep -vc ': OK$'

# 索引三件套（返修后工具，真实仓库输入）
$PY -B $E/index/build_evidence_index.py --check          # NO-DRIFT
$PY -B $E/index/check_evidence_index.py                  # OK: 2 file(s)
$PY -B $E/checks/check-index.py                          # 019 四探针，各退出 1，脚本整体 exit=0
$PY -B $E/checks/index-counterexamples.py                # 反例集，exit=0
$PY -B $E/checks/check_index.py                          # 验收套件，exit=0（62 PASS）
# B 的 9 项预期，exit=0（会把工作区复制 7 次到临时目录；--source-root 指向被复制的仓库根）
$PY -B $E/checks/main-session-probes.py \
  --source-root "$PWD" \
  --out "${TMPDIR:-/tmp}/pir21-main-session-probes-output.json" \
  --label rerun

# 全量离线测试（唯一失败为既有 OKX 用例，见下条对照）
cd runtime/python && .venv/bin/python -B -m pytest -q -p no:cacheprovider tests && cd -

# 既有失败对照（不依赖仓库内代码；PYTHONPATH 指向改动前冻结副本）
cd /tmp/pir21-frozen-asof20/runtime/python
PYTHONPATH=/tmp/pir21-frozen-asof20/runtime/python $PY -B -m pytest -q -p no:cacheprovider tests/test_live_okx.py
cd -   # 预期同样 1 failed（同用例、同断言），证明失败早于本轮改动

# 双端驱动自验运行（自持锁，勿套 flock；会起临时集群）
D=$E/marketdata-candles
$PY -B $D/run_marketdata_candles.py --label <名称>       # 与参照一致才推进 latest.json
```

注：探针/反例/验收套件为纯文件处理，不占服务互斥锁；`check-index.py` 的
四个探针自身必须各退出 1（负例被拒），脚本整体退出 0 表示全部按预期拒绝。
双端驱动与会起服务的脚本约定见 `$D/README.md`（自持锁，不要再套 flock 外壳）。

## 与任务书数字的对照

| 项 | 任务书预期 | 实测 |
| --- | --- | --- |
| 验收套件 | 62 PASS | 62（真实仓库与冻结副本各 62） |
| 反例集 | 13 样本 58 项检查 | 真实仓库 13/58；冻结副本 12/48（无 021 dual 条目可拔，少 `missing_python_021` 样本，属输入差异非工具差异） |
| 主会话探针 | 9 项预期 | 9/9，`ALL_EXPECTATIONS_MET=True` |
| 双端自验 | 180+180 条断言 | total=360、failed=0、双端各 163 服务端断言 + 17 客户端断言 |
| 全量离线测试 | 1 failed / 540 passed / 20 skipped | 一致（61.84s）；失败用例在冻结副本上同样失败（1 failed / 7 passed） |
