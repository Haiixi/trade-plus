# 第 21 轮编辑前基线（b-baseline）

拍摄时间见 `workspace-start.json` 的 `captured_at`（UTC）。本目录在第 21 轮任何源码改动**之前**生成，
用途：区分"第 21 轮的改动"与"此前各轮遗留的未提交改动"（既有 `M` 跟踪文件，也有 `??` 未跟踪文件——后者没有 git 基线，只能靠本副本）。

## 工作区快照（实测）

- 仓库根：`/root/workspace/projects/trade-pulse`；分支 `codex/java-to-python-migration`
- HEAD `5b55a52d94e4196ab6a0e2b4eeef5d395458dbba`；staged 文件 0
- `git status --short --untracked-files=all` 共 862 行：`M` 24 条（其中 1 条是 `pir/…/state.yaml`）、`??` 838 条（pir/ 下 805 条、pir/ 外 33 条）
- pir/ 外的 `M`：**23 条**（`tracked_modified_outside_pir` 逐条原样记录于 `workspace-start.json`）
- 两个目标目录内：已跟踪改动 **17** 个、未跟踪 **26** 个（`runtime/python/tradepulse_runtime/quant/` 的 6 个未跟踪文件在这两个目录之外，不在基线范围）
- 注意：任务书验证注释写"应为 57（24 个 M + 33 个 ??）"；实测 pir/ 外条目为 **56（23 M + 33 ??）**。24 个 `M` 中有 1 个（`pir/2026-11-24-001-java-to-python/state.yaml`）位于 pir/ 内，被验证命令的 `grep -v pir/` 排除；两目录内 17 个改动文件与任务书预期一致。

## 各文件说明与复核命令

以下命令均在仓库根 `/root/workspace/projects/trade-pulse` 执行，`B` 即本目录：

```sh
B=pir/2026-11-24-001-java-to-python/iterations/021/evidence/b-baseline
```

1. **`workspace-start.json`** —— 结构化快照：分支/HEAD/staged 计数、M 与 ?? 计数及 pir/ 外完整清单、`takeover_checks`（活跃提示词与计划文档 SHA-256、第 20 轮评审输入文件核对、源码摘要核对、第 20 轮 modified-files 清单复验）。复核格式：
   ```sh
   python3 -m json.tool "$B/workspace-start.json" > /dev/null && echo json-ok
   ```

2. **`sha256-source-before.txt`**（77 条）—— `runtime/python/tradepulse_runtime/public_api/` 与 `runtime/python/tests/` 下全部文件（排除 `__pycache__`、`.pytest_cache`）的 SHA-256 清单，路径相对仓库根。生成方式：
   ```sh
   find runtime/python/tradepulse_runtime/public_api runtime/python/tests -type f \
     -not -path '*/__pycache__/*' -not -path '*/.pytest_cache/*' | sort | xargs sha256sum
   ```
   复核：`sha256sum -c "$B/sha256-source-before.txt"` 应全 OK。

3. **`git-diff-before/`**（17 个 `.diff`）—— 两个目录内每个已跟踪且未暂存改动文件（` M`）的 `git diff HEAD -- <path>` 完整输出；文件名把 `/` 换成 `__`。例如 `runtime__python__tradepulse_runtime__public_api__store.py.diff`。

4. **`before/`**（43 个文件 = 17 已跟踪改动 + 26 未跟踪）—— 逐字节副本（`cp --parents`，保持相对路径）。已逐个核对副本 SHA-256 与清单对应行一致（43/43 匹配）。干净的已跟踪文件无副本——git HEAD 即其基线。逐文件复核：
   ```sh
   # 任取一个，例如
   sha256sum "runtime/python/tradepulse_runtime/public_api/store.py" \
     && grep 'store\.py$' "$B/sha256-source-before.txt"
   # 批量核对（python3 一行脚本亦可，本轮已全部核对通过）
   ```

5. **`sha256-history-before.txt`**（668 条）—— `iterations/016`–`020` 全部文件（含 runs，排除 `__pycache__`）的对照基线，用于证明第 21 轮未改动历史证据。复核：
   ```sh
   sha256sum -c "$B/sha256-history-before.txt" | grep -vc ': OK$'   # 应输出 0
   ```

6. **`workspace-start.json` 内 `takeover_checks`** 的实测结果：
   - `iterations/021/repair-prompt.md` SHA-256 = `9a49ac750a7cb7b8b6e319cd7c332e081bb8a360bb0880d7dd4b80cbdaf4badc`，**匹配**；首行 `Prompt status: READY`。
   - `iterations/021/plan-v2.3.md` SHA-256 = `439bc7620c266112b172fe4c35323b3348c1a42c3994f0bd9603c3861bceac45`，**匹配**。
   - 第 20 轮 `evidence/review/workspace.json` 的 `review_input` 六文件：前五个整文件 SHA-256 全部相等；`iterations/020/review-report.md` 按**前 3802 字节**计算 = `6d8c74df9a7303f34479e61e5bba0b659d5cf719743190150c3e50172187651e`，**匹配**（`prefix_len=3802`）。该文件现大小 12528 字节、整文件 SHA-256 `96389b87…`。
   - `source_sha256` 三文件（`public_api/errors.py`、`tests/test_pir20_default_error_shape.py`、`tests/test_pir20_java_baseline_functions.py`）**全部相等**。

### 关于 `iterations/020/review-report.md` 前 3802 字节的说明

第 20 轮的 modified-files 清单与 review workspace.json 生成时，`review-report.md` 尚未含正式评审正文。
评审者 A 之后追加了"## 第 20 轮正式评审"标题及后续内容，故该文件整文件摘要与旧清单不同——**这是预期的追加，不是历史证据被改动**。
判据：其**前 3802 字节**（到正式评审标题之前，含其前一个换行）的 SHA-256 同时等于
(a) review workspace.json `review_input` 记录值、(b) 第 20 轮 `b-acceptance/modified-files.sha256` 中的摘要，均为 `6d8c74df…`。

### 第 20 轮 modified-files 清单复验的实测与任务书差异

`sha256sum -c iterations/020/evidence/b-acceptance/modified-files.sha256`（仓库根执行）实测：
校验条目 **324**（清单 328 行 = 4 行 `#` 注释 + 324 条摘要；注释自述"321（第 20 轮目录）+ 3（源码）"与 324 一致），
**323 条 OK，唯一 FAILED 是 `pir/…/iterations/020/review-report.md`**，且该文件前 3802 字节 SHA-256 与清单内摘要相等（见上）。
任务书写"预期 327 条 OK"：327 = 328 行 − 1（review-report 行），是把 4 行 `#` 注释也计入了条数；sha256sum 实际跳过注释行，故实测 OK 为 323。清单数据本身无异常。

## 冻结副本（改动前工作区）

- 绝对路径：**`/tmp/pir21-frozen-asof20/`**（新建时该目录不存在；总大小 46M，已排除全部 `__pycache__`，副本内 `__pycache__` 计数为 0）。
- 内容（相对仓库根同名路径）：
  - `pir/2026-11-24-001-java-to-python/`（整个批次目录）
  - `tradepulse-bootstrap/src/`
  - `runtime/python/tradepulse_runtime/`
  - `runtime/python/tests/`
- 复制方式：`tar -cf - --exclude='__pycache__' <四目录> | tar -C /tmp/pir21-frozen-asof20 -xf -`。
- **两份清单比较结论（均完全一致）**：
  1. 对副本内 `runtime/python/tradepulse_runtime/public_api/` 与 `runtime/python/tests/` 重生成清单（77 条），与本目录 `sha256-source-before.txt` 逐行 diff：**完全一致**。
  2. 对副本内 `iterations/016`–`020` 重生成清单（668 条），与本目录 `sha256-history-before.txt` 逐行 diff：**完全一致**。
- 复核命令（在副本内重生成后与主清单 diff）：
  ```sh
  B=pir/2026-11-24-001-java-to-python/iterations/021/evidence/b-baseline
  (cd /tmp/pir21-frozen-asof20 && find runtime/python/tradepulse_runtime/public_api runtime/python/tests \
    -type f -not -path '*/__pycache__/*' -not -path '*/.pytest_cache/*' | sort | xargs sha256sum) \
    | diff "$B/sha256-source-before.txt" - && echo source-identical
  (cd /tmp/pir21-frozen-asof20 && find pir/2026-11-24-001-java-to-python/iterations/0{16,17,18,19,20} \
    -type f -not -path '*/__pycache__/*' | sort | xargs sha256sum) \
    | diff "$B/sha256-history-before.txt" - && echo history-identical
  ```
- 该副本属第 21 轮临时资源，轮末由主会话清理；本轮不清理它。
- 拍摄时点说明：副本在 `sha256-source-before.txt`、`git-diff-before/`、`before/`、`sha256-history-before.txt` 已写入之后、`workspace-start.json` 与本 README 写入之前拍摄；两份比较范围（016–020 与两源码目录）不受此顺序影响。
