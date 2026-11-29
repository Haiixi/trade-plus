# 100 个 Java HTTP 方法映射的证据索引（第 19 轮修复版）

本目录是第 19 轮必达结果 1 的修复交付物：在第 18 轮工具基础上修正证据索引的**契约字段、测试归属与证据分级**（第 18 轮评审 F1 与历史盘点勘误 P2）。第 18 轮送审版本已冻结（`iterations/018/evidence/index/`），本目录为复制后修改的独立版本。除本目录与 `iterations/019/evidence/step1-status.md`、`iterations/019/evidence/checks/` 外不修改批次内任何文件。

## 与第 18 轮的差异（评审发现 → 修复）

| 评审发现 | 第 18 轮行为 | 第 19 轮修复 |
| --- | --- | --- |
| F1 · Agent 工具列表顶层字段写成 `tools` | 无机检 | 每行新增结构化 `response`（dto/fields/shape），由构建器从 Java 源码机械提取；校验器独立重算并比对，`expected`/`inputs` 文字里出现的 `Xxx{字段…}` 也逐一与 record 组件核对 |
| F1 · 回测详情引用了实际请求 `/result` 兄弟路由的测试；指标删除引用了实际请求 `/series` 的测试 | 在整个测试类内做双向前缀匹配 | `java_tests` 改为对象列表（test/kind/request/basis）；`direct` 只在该测试**方法体内**按字面量段逐段匹配动词与完整路由，变量段对应 `+ 表达式`，匹配后不得再紧跟额外字面量段；`{var}` 段不得吞掉兄弟路由的字面量段（如 `/builtins` 对 `/{publicId}`）；`indirect` 必须写 `helper <名称>` 且校验器解析该辅助方法按同一规则核对 |
| F1 · 只留一份含 5 次 FAIL 的历史记录仍判 measured | 只检查文件存在 | 每条 replay 证据必须声明 `result_read`（结果文件模式 + 必含通过标记 + 不得含失败标记）；构建器计算 `record_status`，校验器独立重算；只有 PASS 才支撑 `measured`/`dual_verified` |
| F1 · 给 `/me` 虚加双端验证并改汇总，校验退出 0 | 无独立重算 | `status`、`dual_verified` 与全部汇总计数由登记库派生，校验器独立重算并与文件值比对，不一致即退出 1 |
| P2 · 第 15/17 轮运行归属错误；SUCCESS/演练混入计数 | 登记库条目混杂 | 登记 record 重组：SUCCESS 运行留在 replay 条目并声明标记；注入失败演练拆为 `ev-0XX-lifecycle-drill`；修复前失败记录登记为 `*-before-fix` review-note；第 17 轮 6 份 parity 文件全部登记（详见 `../step1-status.md`） |
| 评审 F2/F3（并行回放工具） | `ev-018-java-baseline` 按指针判 measured | 降级为 `test-run`（判定工具会吞重复项、令牌取错值、差异/漏跑不影响退出码），不再作为任何映射的实测依据；新增 `ev-019-java-baseline` 按新契约逐映射判定 |
| 加分项 · 索引工具在另一工作区运行 | — | 构建器/校验器把当前根的 `runtime/python` 插到 `sys.path` 首位并断言 `tradepulse_runtime.__file__` 解析在当前仓库内（防止复制的 venv 里 editable 安装 finder 把 import 指回发送方工作区）；解析结果作为 `runtime_package` 写入索引输出 |

## 文件清单

| 文件 | 说明 |
| --- | --- |
| `build_evidence_index.py` | 索引构建器（response 机械提取、证据分级、状态派生） |
| `check_evidence_index.py` | 索引校验器（只读；独立重算 record_status/状态/汇总） |
| `annotations/mappings.json` | 100 条人工语义标注（java_tests 为对象列表；response_note 供机械不可解析的响应行使用） |
| `annotations/evidence-register.json` | 证据登记库（78 条；replay 条目带 result_read 与 record_status） |
| `annotations/protocols.json` | 协议端点与四类事件通道单列 |
| `evidence-index.json` / `evidence-index.md` | 末态索引（机读 + 人读表格） |
| `evidence-index.start.json` / `evidence-index.start.md` | 起点快照（`--as-of 18`：忽略第 19 轮一切证据，按修正规则重判截至第 18 轮的证据） |
| `contract-rescan.txt` | 构建器多次运行的标准输出（起点、末态、--check） |
| `index-check.txt` | 校验器与漂移检查输出 |

## 命令

均从仓库根运行：

```bash
# 生成起点快照（--as-of 18：忽略 iterations/019/ 下的一切证据，含 java-baseline 指针）
runtime/python/.venv/bin/python -B \
  pir/2026-11-24-001-java-to-python/iterations/019/evidence/index/build_evidence_index.py --as-of 18

# 生成末态索引
runtime/python/.venv/bin/python -B \
  pir/2026-11-24-001-java-to-python/iterations/019/evidence/index/build_evidence_index.py

# 漂移检查：在内存重建末态并与磁盘逐字节比较
runtime/python/.venv/bin/python -B \
  pir/2026-11-24-001-java-to-python/iterations/019/evidence/index/build_evidence_index.py --check

# 校验（默认校验末态与起点两个文件；也可显式传 FILE 参数）
runtime/python/.venv/bin/python -B \
  pir/2026-11-24-001-java-to-python/iterations/019/evidence/index/check_evidence_index.py [FILE ...]

# 第 19 轮验收套件：反例必须被拒、正例必须通过、全 100 行自动核查
runtime/python/.venv/bin/python -B \
  pir/2026-11-24-001-java-to-python/iterations/019/evidence/checks/check_index.py
```

构建器通过 importlib 复用批次根 `evidence/collect_api_contract.py` 的 `parse_controller`（绝不调用其 `main()`），加载前断言清单 SHA-256 等于 `09c6c5db…f89e4`；随后在内存重扫 `tradepulse-bootstrap/src/main/java/com/tradepulse/**/*Controller.java`，断言 19 个控制器、100 个唯一 (method,path)、96+4 前缀计数，并与清单逐条相等。仓库根、批次根、Java 源码根、测试根均从脚本自身位置推导，代码中没有任何写死的绝对路径；把整个检出搬到另一目录后仍可运行（搬运验证见 `checks/index-relocation.txt`）。

## 行字段含义

| 字段 | 含义 |
| --- | --- |
| `method` / `path` / `key` | HTTP 方法、路径与 `METHOD /path` 键 |
| `controller` / `handler` / `source` | 控制器类、处理方法名（机械提取）、`文件:行号`（注解行） |
| `group` | 控制器分组：auth / marketdata / ingest / custom-indicator / strategy / paper-exchange / agent |
| `identity` / `identity_note` | `anonymous` / `jwt` / `hmac-ingest` 及依据 |
| `inputs` | `mechanical`（参数注解机械提取）、`body_and_params`（人工标注约束）、`consumes` / `produces` |
| `return_type` | 处理方法返回类型（机械提取） |
| `response` | `{dto, fields, shape[, element][, note]}`：响应 DTO 名与其 record 顶层组件名，**构建器从 Java 源码机械提取**；shape ∈ record/array/no-body/map/object/sse/mixed，map/object/sse/mixed 属机械不可解析，必须由标注的 `response_note` 给出依据 |
| `expected` | 状态码、响应 DTO、关键规则；文字中出现的 `Xxx{字段…}` 会被逐一与 Xxx record 的组件核对 |
| `readonly` / `effects` / `errors` | 同第 18 轮（ref 逐语句/窗口核对） |
| `java_tests` | 对象列表 `{test: "Class#method", kind: direct\|indirect, request: "动词 完整路由", basis}`（规则见下） |
| `python_tests` | `runtime/python/tests/` 下引用该路径的测试文件（构建器机械提取，校验器验存在） |
| `evidence` | 证据登记库 id 列表（唯一来源） |
| `status` / `basis` / `missing` | 状态、判定依据（由证据派生）、缺口说明 |
| `python_registered` / `dual_verified` | 注册 31 集合成员；同样本双端对照是否成立（仅 PASS 的 replay-dual 可给） |
| `notes` | 不确定事项（「待核实」）、测试归属纠正说明、基线指针当前状态 |

## java_tests 归属规则（评审 F1 规则 3）

- `direct`：校验器在该测试**方法体内**查找请求调用（`get(`/`post(`/`put(`/`patch(`/`delete(`/`multipart(`，`multipart` 按 POST 计；URL 为单个 String 变量时按方法内局部变量或类内常量解析一层），取第一个参数表达式，把字符串字面量段与 `+ 表达式` 段按顺序与映射路径逐段匹配：每个静态段必须按序出现为字面量，`{var}` 段对应一个 `+ 表达式` 段或内联字面量段，段数必须恰好相等（即匹配之后不得再紧跟额外的 `/字面量` 段）；`{var}` 段不得匹配兄弟路由在该位置固定的字面量段（如 `/api/v1/custom-indicators/builtins` 不会命中 `/api/v1/custom-indicators/{publicId}`）。请求动词必须一致。查询串（`?…`）忽略。
- `indirect`：`basis` 必须含 `helper <名称>`；校验器在同类中找到该辅助方法、按 direct 规则核对其方法体内确有同动词同完整路由的请求，并确认测试方法在 ≤3 跳内调用它；同时要求测试方法体内**没有**直接命中（否则应为 direct）。
- 第 19 轮点名的三处已按实际方法纠正：Agent 工具列表（`AgentApiTest#listTools_returnsItems` 直发 `GET /api/v1/agent/tools`，断言 `$.items`）；回测详情（**没有任何测试直接请求该路由**，`result_beforeWorker_returns404` 属于 `GET /api/v1/backtests/{publicId}/result`，详情行降为 pending）；自定义指标删除（`create_validSource_persistsActiveWithMeta` 直发 `DELETE /api/v1/custom-indicators/{publicId}`，其余测试的删除经 `cleanupIndicator` 辅助方法，不再列为该行测试）、series 与库内删除各自对应实际方法。
- 全部 100 行逐条重判：服务层直调的集成测试（`CryptoIngestServiceIntegrationTest`、`BinanceFuturesIngestServiceIntegrationTest`、`BinanceFuturesIngestAuthenticatorTest`）不发 HTTP 请求，从 java_tests 移至登记库 `ev-019-java-service-tests`（probe-java，只支持 partial）。

## 证据分级与派生量（评审 F1 规则 1/2）

- 每条 `replay-java` / `replay-dual` 登记条目声明 `result_read`：`results` 为 record 内的结果文件模式（fnmatch 通配），`require_all` 为必须出现的通过标记，`forbid_any` 为不得出现的失败标记；`ev-019-java-baseline` 的 `result_read` 为 `{mode: java-baseline}`（见下）。
- 构建器据此计算每条 `record_status`（PASS / FAIL / UNKNOWN，另有快照截断的 EXCLUDED），写入索引；**只有脚本、结果、映射三者对应且 record_status=PASS 的证据才能支撑 `measured` 或 `dual_verified`**；FAIL/UNKNOWN 一律不算。
- 校验器**独立重算**每条 record_status、每行 status/dual_verified 与全部汇总计数，与文件中的存储值比对，不一致即退出 1。四个反例（失败记录充当实测、虚加双端、兄弟路由测试、响应字段写错）与「手工升级状态」「结果文件缺失」均被拒绝（见 `../checks/check_index.py`）。
- `partial`：无 PASS replay 证据，但有归属成立的 java_tests，或有覆盖该映射且文件在场的 probe-java / test-run / sql-sample / python-unit 证据；`pending`：两者皆无，`missing` 必填。review-note / static-inventory 不参与行为状态判定。

## 与并行 Java 基线回放的契约（ev-019-java-baseline）

- `script` = `iterations/019/evidence/java-baseline/run_java_baseline.py`；`record` 恒为稳定指针 `iterations/019/evidence/java-baseline/latest.json`（具体运行目录不进确定性输出，`--check` 在基线成功重跑后仍无漂移）。条目的 `baseline_gate` 只记门槛判定布尔值（`pointer_exit_code`、`results_present`、`reference_present`、`clones_ok`、逐映射 `gate`）与 `passing` 映射键清单，`record_status_detail` 同理只写判定文字——两者都不含运行目录名或断言计数等随运行变化的值；`checks/check_index.py` 的 pos4 以「序列化输出不得出现 `runs/run-`」与「副本内指针换向等价成功运行后 `--check` 仍 NO-DRIFT」守卫这一点。
- 指针形如 `{"schema":"pir19-java-baseline-latest/1","run_dir":"runs/<name>","results":"runs/<name>/results.json","exit_code":0,"reference":"reference.json",…}`。条目级 `record_status`：指针存在且 `exit_code==0`、results 与 reference.json 可解析 → PASS，否则 FAIL/UNKNOWN。一个映射因它计为 `measured` 还需逐映射门槛：该映射 `status == "PASS"`、`replayed_on` 含 clone-a 与 clone-b，且每个克隆对该映射在 results 顶层 `assertions` 列表（记录含 `id/clone/mapping/result`）中至少有一条 PASS 断言、其 id 去克隆前缀后对应至少一个步骤 id。指针不存在时这些映射保持起点状态，校验不报错；指针存在但条件不满足时该映射不得标 measured。
- `ev-018-java-baseline` 保留在登记库但降级为 `test-run`（评审 F2/F3：归一化吞条目数、跨克隆令牌取错值、跨运行差异与整克隆漏跑不影响退出码），其 record 为 `iterations/018/evidence/java-baseline/latest.json`，只作追溯。

## 起止计数与每个数字的来源

| 数字 | 起点（as-of 18） | 末态 | 来源 |
| --- | --- | --- | --- |
| 总行数 | 100 | 100 | 独立重扫 Java 源码并与冻结清单逐条相等 |
| measured | **2** | **11**（认证 7 + 采集 4；`ev-019-java-baseline` 指针 exit_code==0 且 11 映射逐门槛 PASS 后升级） | 起点：`ev-008-compare-java`、`ev-009-ingest-suite`、`ev-015-checkpoints-suite`、`ev-016-*`、`ev-017-*` 中 record_status=PASS 的 replay-dual 覆盖（candles + checkpoints）。末态另加 `ev-019-java-baseline` 逐映射门槛 |
| partial | **88** | **79**（88 − 9：7 条认证 + 2 条旧 Binance Futures 采集从 partial 升为 measured；crypto 两行原已 measured） | 有归属成立 java_tests 的 86 行 + `ev-019-java-service-tests`（probe-java，4 条采集映射）+ `ev-018-java-baseline`（降级 test-run，覆盖 11 条认证/采集映射）等部分证据 |
| pending | **10** | **10**（change-password 在起点即为 partial 而非 pending，故基线升级不改变 pending 数） | 见 `evidence-index*.md` 缺口明细；逐行列出 |
| dual_verified | **2** | **2**（基线为 replay-java，不改变双端口径） | 仅 candles/checkpoints 有 PASS 的 replay-dual 记录；`/me` 等其余 98 行无 replay-dual PASS 记录 |
| python_registered | 31 | 31 | `backlog.json` 69 + 实际 OpenAPI 独立比对 |

与第 18 轮数字的差异：第 18 轮起点 2/93/5、末态 11/86/3。起点 93→88 的逐行去向：7 行因测试归属纠正 partial→pending，2 行（change-password、bf-checkpoints）因降级后的 `ev-018-java-baseline`（test-run）在 as-of 18 内提供部分证据而 pending→partial；末态 measured 集合与 018 相同，但判定路径换为 `ev-019-java-baseline` 逐映射门槛 + record_status=PASS 证据；末态 pending 3→10 为同 7 行归属纠正。逐行清单见 `../step1-status.md` §2。每个索引文件内 `summary` 与逐行由校验器独立重算。

## 校验器检查范围

1. 总集：恰好 100 行；`summary` 计数与逐行一致（状态、分组、注册、双端）。
2. 重复：`(method, path)` 无重复；行内证据引用无重复。
3. 悬空引用：`source` 文件存在且该行号确实是该映射注解、动词与方法一致、handler/return_type 与源码一致；登记库每条 script/record 路径存在；replay 条目 `result_read.results` 模式必须命中其 record；`ev-019`/`ev-018` 的 record 必须恰为稳定指针，`ev-018` 必须保持非 replay 类别；每个 `java_tests` 条目按归属规则核对（direct 方法体匹配 / indirect 辅助方法匹配 + ≤3 跳可达）；每个 `python_tests` 文件存在；证据 id 全部可解析；protocols/event_channels 的证据 id 亦可解析。
4. errors/effects 引用核对（同第 18 轮：语句级错误引用、窗口级效果引用）；readonly 与 effects 一致性。
5. response 独立重算：dto/fields/shape 与源码机械提取一致；机械不可解析 shape 必须有 note；`expected`/`inputs` 文字中的 `Xxx{字段…}` 与 Xxx record 组件逐一核对。
6. 状态独立重算：record_status（每条登记条目）→ 每行 measured/partial/pending 与 dual_verified → summary；任何不一致退出 1。
7. 独立重扫 Java 源码键集合与索引一致；`inventory_sha256`、`java_source_digest`、`runtime_package.tradepulse_runtime` 与当前仓库一致。
8. Python 注册 31 / 待办 69 与 `backlog.json` 和实际 OpenAPI（`create_app().openapi()`）一致。
