# 100 个 Java HTTP 方法映射的证据索引

本目录是第 18 轮必达结果 1 的交付物：为批次根 `evidence/api-contract-inventory.json` 的 100 个
Java 方法映射（19 个控制器，96 个 `/api/v1` + 4 个 `/internal/v1`）建立可复核的行为证据索引，
并给出可执行的索引校验命令。除本目录外不修改批次内任何文件。

## 文件清单

| 文件 | 说明 |
| --- | --- |
| `build_evidence_index.py` | 索引构建器（见下） |
| `check_evidence_index.py` | 索引校验器（只读，给评审者用） |
| `annotations/mappings.json` | 100 条人工语义标注（键为 `METHOD /path`；errors/effects 均带源码引用） |
| `annotations/evidence-register.json` | 证据登记库（历轮证据逐项盘点） |
| `annotations/protocols.json` | 协议端点与四类事件通道单列 |
| `evidence-index.json` / `evidence-index.md` | 末态索引（机读 + 人读表格） |
| `evidence-index.start.json` / `evidence-index.start.md` | 起点快照（忽略第 18 轮一切证据） |
| `contract-rescan.txt` | 构建器多次运行的标准输出（起点、末态、--check） |
| `index-check.txt` | 校验器与漂移检查输出 |

## 命令

均从仓库根运行：

```bash
# 生成起点快照（--as-of 17：忽略 iterations/018/ 下的一切证据，含 java-baseline）
runtime/python/.venv/bin/python -B \
  pir/2026-11-24-001-java-to-python/iterations/018/evidence/index/build_evidence_index.py --as-of 17

# 生成末态索引
runtime/python/.venv/bin/python -B \
  pir/2026-11-24-001-java-to-python/iterations/018/evidence/index/build_evidence_index.py

# 漂移检查：在内存重建末态并与磁盘逐字节比较
runtime/python/.venv/bin/python -B \
  pir/2026-11-24-001-java-to-python/iterations/018/evidence/index/build_evidence_index.py --check

# 校验（默认校验末态与起点两个文件；也可显式传 FILE 参数）
runtime/python/.venv/bin/python -B \
  pir/2026-11-24-001-java-to-python/iterations/018/evidence/index/check_evidence_index.py [FILE ...]
```

构建器通过 importlib 复用批次根 `evidence/collect_api_contract.py` 的 `parse_controller`
（绝不调用其 `main()`，避免覆写批次清单），加载前断言清单 SHA-256 等于
`09c6c5db…94e4`；随后在内存重扫 `tradepulse-bootstrap/src/main/java/com/tradepulse/**/*Controller.java`，
断言 19 个控制器、100 个唯一 (method,path)、96+4 前缀计数，并与清单逐条相等。
`python_tests` 由构建器机械提取：`runtime/python/tests/**` 下引用了该映射路径
（路径字面量或含 `{var}` 段的模式）的测试文件相对路径。

## errors / effects 的源码引用与校验规则

- `errors`：对象列表 `{status, code, when, ref}`。`ref` 形如
  `tradepulse-bootstrap/src/main/java/com/tradepulse/…/X.java:行号`，指向抛出该错误的行
  （`new ApiException(ErrorCode.X, HttpStatus.Y`、`ResponseStatusException(HttpStatus.Y`，
  或 ingest 系服务的 `throw validation("…")` 辅助行）。
- `effects`：对象列表 `{text, ref}`，`ref` 指向产生该副作用的行
  （`save/saveAll/saveAndFlush/delete/deleteBy/publishAfterCommit/publish*/pg_notify/`
  `INSERT INTO/jdbcTemplate/…setStatus 等 JPA 脏检查写入/reapStaleRunning/processAsync`）。
  只读行 `effects: []` 且 `readonly: true`，并在 `expected` 中注明「只读/无写副作用/不落库」。
- 校验器按**语句**核对错误引用（非宽窗口）：从引用行向上最多 8 行定位语句开头
  （`new ApiException(`、`new ResponseStatusException(`，或 `validation(`/`invalidJson(`/`
  `unauthorized(`/`upstream(` 辅助调用），向下取到括号配平；要求 `ErrorCode.<code>` 与
  `HttpStatus.<status>` 都出现在这一条语句里。辅助调用按其固定语义接受
  （`validation(`/`invalidJson(` → VALIDATION_ERROR/400、`unauthorized(` → UNAUTHORIZED/401、
  `upstream(` → UPSTREAM_ERROR 且语句内须有 HttpStatus 字面量）；
  `GlobalExceptionHandler.java:24-25`（MethodArgumentNotValidException → 400 VALIDATION_ERROR）
  与 `SPRING_DEFAULT`（`ResponseStatusException(` + 状态码名）按保留规则接受。
- 效果引用按 ±4 行窗口核对写入/发布标记（save/saveAll/saveAndFlush/delete/deleteBy/
  publish*/pg_notify/INSERT INTO/jdbcTemplate/脏检查 setXxx/reapStaleRunning/processAsync）。
  任一 ref 不成立 → 退出 1。
- 源码里找不到依据的说法不写成事实：移到 `notes` 并标「待核实」。
  Spring 框架层行为（参数绑定 400、消息转换 415）无项目源码行可引，一律记在 `notes`。

## 状态判定规则

- **measured（已实测）**：存在至少一条 kind 为 `replay-java` / `replay-dual` 的登记库证据，
  覆盖该映射且其脚本与结果记录文件都真实存在；或引用第 18 轮 `ev-018-java-baseline`
  且 `java-baseline/latest.json` 的 `exit_code == 0`、`results.json` 中该映射
  `status == PASS` 且 `replayed_on` 含两个克隆。
- **partial（部分）**：无 replay 证据，但有 Java 测试方法（`java_tests` 非空）或
  kind 为 `probe-java` / `test-run` / `sql-sample` / `python-unit` 的登记证据；
  `missing` 说明差哪一份证据（默认：可复跑 replay 运行记录）。
- **pending（待采集）**：两者皆无；`missing` 必填。

`dual_verified`：存在同样本 Java/Python 对照记录（kind=replay-dual 且 covers 含该映射）才为 true。

## 登记库 kind 集合

`replay-java` | `replay-dual` | `probe-java` | `test-run` | `sql-sample` | `python-unit` |
`review-note` | `static-inventory`。只有 replay-* 可标 `replayable: true`（脚本在批次内且有带
通过/退出码的结果记录）；`static-inventory` 表示静态清单/扫描产物（非 Java 行为证据，
不参与行为状态判定）；评审者一次性手工操作、无脚本可复跑的记录标 `review-note`。

## 行字段含义

| 字段 | 含义 |
| --- | --- |
| `method` / `path` / `key` | HTTP 方法、路径与 `METHOD /path` 键 |
| `controller` / `handler` / `source` | 控制器类、处理方法名（机械提取）、`文件:行号`（注解行） |
| `group` | 控制器分组：auth / marketdata / ingest / custom-indicator / strategy / paper-exchange / agent |
| `identity` / `identity_note` | `anonymous` / `jwt` / `hmac-ingest` 及依据 |
| `inputs` | `mechanical`（参数注解机械提取）、`body_and_params`（人工标注约束）、`consumes` / `produces` |
| `return_type` | 处理方法返回类型（机械提取） |
| `expected` | 状态码、响应 DTO、关键规则（排序/分页/幂等/边界；只读行注明只读） |
| `readonly` | true 表示无写副作用（`effects` 必为空） |
| `effects` | `{text, ref}` 列表：写哪些表、提交后发哪些事件/通知，ref 指向写入/发布行 |
| `errors` | `{status, code, when, ref}` 列表：适用的状态码 + ErrorCode + 触发条件，ref 指向抛出点 |
| `java_tests` | `Class#method` 列表（校验器解析文件、方法名与路径/处理方法名引用） |
| `python_tests` | `runtime/python/tests/` 下引用该路径的测试文件（构建器机械提取，校验器验存在） |
| `evidence` | 证据登记库 id 列表（唯一来源） |
| `status` / `basis` / `missing` | 状态、判定依据、缺口说明 |
| `python_registered` / `dual_verified` | 注册 31 集合成员；同样本双端对照是否成立 |
| `notes` | 不确定事项（「待核实」）与无源码行可引的框架层行为 |

## 起止计数（本轮实际观测）

- 起点快照（as-of 17）：**measured 2 / partial 93 / pending 5**，registered 31 / backlog 69，
  `dual_verified` 2。measured 为 `POST /internal/v1/marketdata/crypto/candles`（ev-008/009）与
  `POST /internal/v1/marketdata/crypto/checkpoints`（ev-015/016/017）。
- 末态（`java-baseline/latest.json` 已由并行子任务发布，exit_code==0，11 映射 PASS 双克隆）：
  **measured 11 / partial 86 / pending 3**（认证 7 + 采集 4 升级为 measured；
  pending 仅剩 `GET /api/v1/backtests/{publicId}/equity`、
  `GET /api/v1/paper/accounts/{publicId}/stats`、`GET /api/v1/strategy-books/{publicId}/signals`）。

## 校验器检查范围

1. 总集：恰好 100 行；`summary` 计数与逐行一致；分组计数一致。
2. 重复：`(method, path)` 无重复；行内证据引用无重复。
3. 悬空引用：`source` 文件存在且该行号确实是该映射注解（同一解析函数复核）；处理方法名存在；
   登记库每条 script/record 路径存在（`evidence/`、`iterations/` 前缀相对批次根，其余相对仓库根）；
   每个 `java_tests` 条目解析到存在的测试文件 + 方法名 + 路径字面量片段或处理方法名引用；
   每个 `python_tests` 文件存在；证据 id 全部可解析；`protocols`/`event_channels` 的证据 id 亦可解析。
4. errors/effects 引用核对（见上节）；readonly 与 effects 空列表一致性。
5. 声称已验证却缺证据：measured 行至少一条可验证 replay 依据；依赖 `ev-018-java-baseline` 的
   行要求 `latest.json` exit_code==0、PASS、双克隆；partial/pending 行 `missing` 非空。
6. 独立重扫 Java 源码键集合与索引一致；`inventory_sha256` 与 `java_source_digest` 与当前仓库一致。
7. Python 注册 31 / 待办 69 与 `backlog.json` 和实际 OpenAPI（`create_app().openapi()`）一致。

## 与并行 Java 基线回放的契约

构建器末态模式运行时解析 `iterations/018/evidence/java-baseline/latest.json`
（`{"schema":"pir18-java-baseline-latest/1","run_dir":…,"results":…,"exit_code":0}`）。
存在且 `exit_code == 0` 且其 `results` 文件存在时，`results.json` 中 PASS 且双克隆回放的
映射记为 measured。**确定性索引输出只包含稳定指针**：登记库 `ev-018-java-baseline` 的
`record` 恒为 `["iterations/018/evidence/java-baseline/latest.json"]`，不写入具体运行目录——
基线成功重跑（latest.json 换指向新运行目录）后 `--check` 仍无漂移；指针失效
（exit_code!=0 或 results 文件缺失）时校验器报错、依赖基线的 measured 行失去依据。
不存在时保持起点状态。`--as-of 17` 始终忽略该证据。
