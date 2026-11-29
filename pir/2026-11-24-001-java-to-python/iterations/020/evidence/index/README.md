# 100 个 Java HTTP 方法映射的证据索引（第 20 轮逐映射归属版）

本目录是第 20 轮必达结果 1 的修复交付物：在第 19 轮工具基础上修正**证据到映射的归属**（第 19 轮评审 P1 第一条）。第 19 轮送审版本已冻结（`iterations/019/evidence/index/`），本目录为复制后修改的独立版本。除本目录与 `iterations/020/evidence/checks/`（以 `index` 命名的文件）外不写批次内任何文件；`iterations/020/evidence/java-baseline/` 与 `marketdata-read/` 归另外两个并行任务所有。

## 与第 19 轮的差异（评审发现 → 修复）

| 评审发现 | 第 19 轮行为 | 第 20 轮修复 |
| --- | --- | --- |
| P1 · 索引校验按登记的 covers 和整份结果的通过标记归属证据；仅给第 8 轮行情记录加 GET /auth/me 关联即可通过；脚本设空也通过 | replay 证据只要有 `covers` + 条目级 `record_status=PASS`（整份标记）就支撑该映射的 measured/dual | **逐映射归属 (a)(b)(c)**：(a) 声明 `script` 且文件存在非空；(b) `mapping_support` 为**这个确切的 `METHOD /完整路径`** 声明至少一个场景（仅 covers 不够）；(c) 每个被声称场景自己的结果能在条目结果文件里**逐份定位**到且通过（require_all 全出现、forbid_any 不出现）。构建器与校验器各自独立重算 (a)(b)(c)，与索引存储值比对，不一致即退出 1 |
| B 验收补充（返修）· 场景声明与「该动词、该完整路径」之间没有机械联系：把 candles 场景冒充给 `/auth/me` 或旧 Binance GET、并把登记视图存储的 `mapping_support_status` 一并写对（自洽伪造），校验器退出 0 | `mapping_support` 只核对「声明的标记文本在记录文件里找得到」，声明与脚本实际请求无关 | **规则 (b) 机械强化**：每个 `mapping_support` 项还必须通过**脚本请求定位**——在条目 `script`（含同目录 import 与其字面量引用加载的 `.py` 场景模块；`tradepulse_runtime` 等安装包不在扫描范围）内按字面量段定位该**完整路径**（静态段按序、不得命中兄弟路由如 `/crypto/checkpoints` vs `/crypto/candles`；允许其后跟查询串、f-string/拼接变量段、URL 前缀），且该路径的请求必须是**该动词**：同行的 `.<method>(`、语句或 ±3 行内的方法名字符串字面量、`client/httpx/requests/session/self` 的 `.<method>(`、或同窗口被调函数（`raw_post`/`post_json`/`get_json` 等）体内发出该方法。定位不到 → 该映射支撑作废，登记视图 `mapping_support_status` 带非空 `failed`（如 `script check: script never requests GET /api/v1/auth/me`），行 `basis`/`missing`/`notes` 写明原因，同一记录对其他映射的支撑保留。定位结果留档：`../checks/index-script-evidence.txt`（13 条目 17 项逐项定位，构建器/校验器两套实现一致） |
| P1 · 整份通过标记（`comparison: MATCH`、`ALL PARITY CHECKS PASSED`、`matrix parity=True`）被当作映射证明 | 条目级 `result_read` 标记同时充当行级证明 | 整份标记仍留在 `result_read` 作条目门，但**不再单独证明任何映射**；行级证明必须来自场景级标记（如 `[PASS] java client ingest result`、`[PASS] parity empty-checkpoints-json`、`day java: status=200`） |
| P1 · ev-016-probe-checkpoints 把检查点矩阵的通过用于写入映射，而同份 UTC 文本里写入的 Java/Python 错误体有差异 | covers 同时列 checkpoints/candles，一份矩阵标记同时背书两行 | 该条目 `mapping_support` 只声明 `/checkpoints` 的四个场景；candles 写入 `excluded_mappings` 并写明原因（同份 `probe-acceptance-*.txt` 的 /candles 观察 5 例双端错误体不同）。**同一份记录对 /checkpoints 已成立的支撑保留** |
| P1 · 两套检查点 expected 把返回的 symbol 写成 apiSymbol | `Xxx{…}` 只查顶层标识符，嵌套 record 声明（`X{items:[Y(f1,…)]}`、`Y(f1,…)`）不核对 | 两处已修正为 `symbol`（依据 `CryptoCheckpoint.java`/`BinanceFuturesCheckpoint.java` record 组件）；expected/inputs 中的嵌套 record 声明**逐层**与 Java record 组件核对；已实测映射进一步与真实响应样本（019 java-baseline `samples.redacted.json`）核对字段名确实出现，错误嵌套名（如 apiSymbol）被拒 |
| 评审四组探针（019 实测三个退出 0） | false-me-with-unrelated-candles-record、passing-replay-script-missing、only-candles-partial-record 全部错误通过 | 四组探针全部退出 1（见 `../checks/check-index.py` 与 `index-probes.txt`） |
| 加分项 · 指针门槛泛化（为第二阶段做准备） | `ev-019-java-baseline` 的逐映射门槛硬编码双 java 克隆 | 稳定指针 + results 逐映射的通用模式：results 顶层可声明 `backends: {名称: {kind: java\|python}}`，条目 `result_read.require_backend_kinds` 声明所需后端种类（`["java"]` / `["java","python"]`，后者只有该映射在两种后端上都 PASS 才支撑）；无 `backends` 时 clones 一律视为 java 实例。已在临时构造的 results 上用构建器与校验器两套实现单测（`../checks/check_index.py` pos5），第二阶段已用于 `ev-020-*` 三条目 |
| 第二阶段 · 并入 020 引擎/行情指针，ev-019 降级 | 末态只有 019 指针；ev-019 是唯一的 replay-java 门槛条目 | 新增 `ev-020-java-baseline`（020 引擎指针，`["java"]`，11 映射）与 `ev-020-marketdata-read-java` / `ev-020-marketdata-read-dual`（行情指针，`["java"]` / `["java","python"]`，三条 / 两条 GET）；`ev-019-java-baseline` 降级为 `test-run`（第 19 轮评审三处放行缺陷），但保留 `superseded_replay_form`（019 期间 replay-java 形态 + 019 指针）——**前后版本及其适用范围**：as-of < 20 的快照按旧形态用 019 指针重判，as-of ≥ 20 按降级形态只作部分证据。as-of 19 起点快照不含任何 020 门内容（EXCLUDED 条目的 gate 为 `present: false, reason: excluded by snapshot cutoff`） |

其余第 19 轮规则（java_tests direct/indirect 归属、response 机械提取、errors/effects 引用核对、状态/汇总独立重算、Java 源重扫、Python 注册 31 分母、搬移与确定性）原样保留。

## 文件清单

| 文件 | 说明 |
| --- | --- |
| `build_evidence_index.py` | 索引构建器（response 机械提取、(a)(b)(c) 逐映射归属、状态派生、样本核对） |
| `check_evidence_index.py` | 索引校验器（只读；**独立实现** record_status/场景定位/指针门槛/声明核对/状态汇总重算，不调用构建器的任何判定函数，仅共享 Java 源机械提取辅助） |
| `annotations/mappings.json` | 100 条人工语义标注（schema `pir20-mapping-annotations/1`；本轮修正两处 apiSymbol→symbol，并把 ev-016-probe-checkpoints 加入 candles 行的 evidence 作「涉及」清单） |
| `annotations/evidence-register.json` | 证据登记库（81 条；schema `pir20-evidence-register/1`；replay 条目带 `mapping_support`（逐映射场景声明）与 `excluded_mappings`（作废原因）；三个指针型条目 `ev-020-*` 带各自目录的稳定指针；`ev-019-java-baseline` 降级 test-run 并保留 `superseded_replay_form`；生成标注的一次性脚本保留在 `annotations/apply-register-v2.py`、`annotations/apply-register-phase2.py`、`annotations/apply-mappings-phase2.py`） |
| `annotations/protocols.json` | 协议端点与四类事件通道单列（与 019 相同） |
| `evidence-index.json` / `evidence-index.md` | 末态索引（as-of 20；已并入 `ev-020-java-baseline` 与 `ev-020-marketdata-read-java/dual`） |
| `evidence-index.start.json` / `evidence-index.start.md` | 起点快照（`--as-of 19`：忽略 `iterations/020/` 下一切证据——020 条目 EXCLUDED 且 gate 为 present:false，ev-019 按 superseded 形态用 019 指针重判） |
| `contract-rescan.txt` | 构建器多次运行的标准输出（起点、末态、--check、双次重建 sha256 一致性） |
| `index-check.txt` | 校验器与评审探针的运行记录 |

## 命令

均从仓库根运行：

```bash
# 生成起点快照（--as-of 19：忽略 iterations/020/ 下的一切证据）
runtime/python/.venv/bin/python -B \
  pir/2026-11-24-001-java-to-python/iterations/020/evidence/index/build_evidence_index.py --as-of 19

# 生成暂定末态索引
runtime/python/.venv/bin/python -B \
  pir/2026-11-24-001-java-to-python/iterations/020/evidence/index/build_evidence_index.py

# 漂移检查：在内存重建末态并与磁盘逐字节比较
runtime/python/.venv/bin/python -B \
  pir/2026-11-24-001-java-to-python/iterations/020/evidence/index/build_evidence_index.py --check

# 校验（默认校验末态与起点两个文件；也可显式传 FILE 参数）
runtime/python/.venv/bin/python -B \
  pir/2026-11-24-001-java-to-python/iterations/020/evidence/index/check_evidence_index.py [FILE ...]

# 第 20 轮验收套件：18 个反例（019 六个 + 020 一期四个 + 返修五个 + 第二阶段三个）必须被拒、
# 正例通过、指针稳定性 + 指针泛化单测 + 全 100 行自动核查
runtime/python/.venv/bin/python -B \
  pir/2026-11-24-001-java-to-python/iterations/020/evidence/checks/check_index.py

# 评审者四组探针（019 评审 check-index.py 的逐字移植）：四个用例全部退出 1
runtime/python/.venv/bin/python -B \
  pir/2026-11-24-001-java-to-python/iterations/020/evidence/checks/check-index.py

# B 的 14 组对抗探针（b-acceptance 材料只读，含返修前曾放行的两组自洽伪造）：
# 全部 14/14 满足预期
runtime/python/.venv/bin/python -B \
  pir/2026-11-24-001-java-to-python/iterations/020/evidence/b-acceptance/b-index-probes.py

# 索引搬移验证（另一绝对目录 + 副本自带 venv：模块解析、--check、重建字节一致、校验）
runtime/python/.venv/bin/python -B \
  pir/2026-11-24-001-java-to-python/iterations/020/evidence/checks/index-relocation.py
```

构建器仍通过 importlib 复用批次根 `evidence/collect_api_contract.py` 的 `parse_controller`（绝不调用其 `main()`），加载前断言清单 SHA-256 等于 `09c6c5db…f89e4`；随后在内存重扫 `tradepulse-bootstrap/src/main/java/com/tradepulse/**/*Controller.java`，断言 19 个控制器、100 个唯一 (method,path)、96+4 前缀计数，并与清单逐条相等。仓库根、批次根、Java 源码根、测试根均从脚本自身位置推导（层级与 019 相同：构建器 `parents[6]`、校验器 `HERE.parents[5]` 指向仓库根），代码中没有任何写死的绝对路径；`iterations/019/evidence/java-baseline` 指针保持冻结引用。

## 行字段含义

同第 19 轮 README（`method/path/key/controller/handler/source/group/identity/inputs/return_type/response/expected/readonly/effects/errors/java_tests/python_tests/evidence/status/basis/missing/python_registered/dual_verified/notes`）。020 变化：

- `basis`（measured 行）逐证据写明「场景 <id 列表> 于结果文件逐份定位通过」，可追溯到具体场景；
- 支撑被作废的行（如 candles 行对 ev-016-probe-checkpoints）在 `notes`/`missing` 写明作废原因，登记库视图对应条目带 `mapping_support_status`（重算的支持/双端布尔）与 `excluded_mappings`；
- 登记库视图新增字段不影响 mappable 行结构，`required_fields` 不变。

## 证据分级与派生量（020 规则全文）

- 每条 `replay-java` / `replay-dual` 登记条目声明 `result_read`（条目门）与 `mapping_support`（逐映射场景声明）；`covers` 保留为「涉及」清单——replay 条目 covers 里列出的每个 100 行映射，要么在 `mapping_support` 中、要么在 `excluded_mappings` 中写明作废原因，校验器按此结构核对。
- **脚本请求定位（规则 b 的机械强化）**：每个 `mapping_support` 项还要求条目 `script` 确实以该动词向该完整路径发过请求。定位器在脚本（连同同目录 import 与其字面量引用加载的 `.py` 场景模块；`tradepulse_runtime` 等安装包不在扫描范围，路由装饰器无法替任何脚本「伪造」请求）内按字面量段匹配该**完整路径**——静态段按序出现、不得命中兄弟路由（`/crypto/checkpoints` 不会命中 `/crypto/candles`）、允许其后跟查询串/f-string/拼接变量段、允许 URL 前缀（`http://host:8086{PATH}`）；命中后还须与**动词**机械关联：出现行的 `.<method>(`（httpx/requests/TestClient 风格，大小写不敏感）、语句或 ±3 行内的方法名字符串字面量（`"POST"`/`"GET"`，辅助函数以方法名为参数的风格）、窗口内 `client/httpx/requests/session/self` 的 `.<method>(`，或同窗口被调函数体内发出该方法、或函数名即含该动词（`raw_post`/`post_json`/`get_json`），或合并字面量常量（`MAPPING_ME = "GET /api/v1/auth/me"`）。定位不到 → 该映射支撑作废，原因（如 `script check: script never requests GET /api/v1/auth/me`）写入登记视图 `mapping_support_status.failed` 与行 `basis`/`missing`/`notes`，**同一份记录对其他映射已成立的支撑保留**。13 个带 `mapping_support` 条目的 17 项逐项定位结果（路径字面量位置、动词依据、两套实现一致性）留档在 `../checks/index-script-evidence.txt`。
- 场景 scope：`scenario.in` 为 record 内的结果文件模式（fnmatch，缺省 = `result_read.results`）；**每个**匹配文件都必须满足该场景的全部标记。`dual: true` 表示该组场景含双端（Java+Python）各自的通过观察，只有 `replay-dual` 条目的 dual 场景组成立才支撑 `dual_verified`。
- 构建器计算每条 `record_status`（PASS/FAIL/UNKNOWN/EXCLUDED）与每条目 `mapping_support_status`；只有 script 可用、record_status=PASS、脚本请求定位成功且该映射场景全定位通过的证据才支撑 `measured`；脚本未请求该动词+路径、场景失败/未定位时该证据对该映射的支撑作废并在行 `missing`/`notes` 与登记库视图写明原因，**同一份记录对其他映射已成立的支撑保留**。
- 校验器**独立重算**每条 record_status、mapping_support_status（含脚本请求定位，独立扫描实现）、指针门槛、每行 status/dual_verified 与全部汇总计数，与文件中的存储值比对，不一致即退出 1；嵌套 record 声明与真实响应样本核对同样有两套实现（构建器 die、校验器 err）。15 个反例（019 六个 + 020 一期四个：apiSymbol 嵌套错名、covers-only 支撑、场景缺失/失败、支持状态被篡改；+ 返修五个：两种自洽伪造、兄弟路由伪造、动词伪造、换脚本）与 4 个评审探针、B 的 14 组对抗探针均被拒（见 `../checks/index-full.txt`、`index-probes.txt`、`../b-acceptance/b-index-probes.py` 输出）。
- `partial`：无 PASS replay 证据，但有归属成立的 java_tests，或有覆盖该映射且文件在场的 probe-java / test-run / sql-sample / python-unit 证据；`pending`：两者皆无，`missing` 必填。review-note / static-inventory 不参与行为状态判定。

## 稳定指针契约（指针型条目，020 泛化并已投入使用）

指针型条目 = `result_read` 为 `{mode: "java-baseline", require_backend_kinds: [...]}` 的 replay 条目，`record` 恒为各自目录的稳定指针 `latest.json`（门槛读该指针自身目录，三个条目互不依赖全局常量）：

| 条目 | 指针 | kinds | covers |
| --- | --- | --- | --- |
| `ev-020-java-baseline` | `iterations/020/evidence/java-baseline/latest.json` | `["java"]` | 认证 7 + 采集 4（11 映射）+ `protocol:java-baseline` |
| `ev-020-marketdata-read-java` | `iterations/020/evidence/marketdata-read/latest.json` | `["java"]` | 三条行情 GET |
| `ev-020-marketdata-read-dual` | 同上 | `["java","python"]` | 仅两条 instruments GET |

- 条目级 `record_status`：指针存在且 `exit_code==0`、results 与 reference.json 可解析 → PASS。一个映射因它计为 `measured` 还需逐映射门槛：该映射 `status == "PASS"`、`replayed_on` 覆盖每个所需后端实例，且每个实例对该映射在 results 顶层 `assertions` 列表（`{id: "<实例>:<step>.<kind>", clone, mapping, result}`）中至少有一条 PASS 断言、其 id 去实例前缀后对应至少一个步骤 id。
- results 顶层声明 `backends: {名称: {kind: "java"|"python"}}`（引擎缺省亦把 clones 视为 java 实例）；`["java","python"]` 的条目只有当该映射在两种后端的**每个**实例上都满足门槛才支撑——因此 dual 条目无法为仅 java 回放的 candles GET 背书（反例 neg16）。
- 指针不存在/条目被快照截断时相关映射保持起点状态，校验不报错；确定性输出只含门槛布尔、后端名与映射键清单（`runs/run-` 模式不得出现），B 的终验正式运行把任一指针推进到等价成功运行后 `--check` 仍 NO-DRIFT（`checks/check_index.py` pos4b 同时换向三个指针验证）。
- 降级条目 `ev-018-java-baseline` 与 `ev-019-java-baseline`（均 `test-run`，只作追溯/部分证据）：record 保留各自的冻结 019/018 指针；ev-019 额外带 `demoted_in_iteration: "020"` 与 `superseded_replay_form`（019 期间的 replay-java 形态 + 019 指针）——as-of < 20 的快照按该形态用 019 指针重判，as-of ≥ 20 按降级形态处理。两个形态与其适用范围都保留在条目内。

## 起止计数与每个数字的来源

| 数字 | 起点（as-of 19） | 末态（as-of 20） | 来源 |
| --- | --- | --- | --- |
| 总行数 | 100 | 100 | 独立重扫 Java 源码并与冻结清单逐条相等 |
| measured | **11** | **14** | 起点：auth 7 + ingest 4 由 `ev-019-java-baseline`（superseded 形态，019 指针逐门槛）支撑，crypto 2 行另有多条 replay-dual 场景支撑。末态：11 行改由 `ev-020-java-baseline`（020 引擎指针）支撑；`GET /api/v1/marketdata/instruments`（partial→measured）、`GET /api/v1/marketdata/instruments/{instrumentId}`（pending→measured）、`GET /api/v1/marketdata/candles`（partial→measured）由 `ev-020-marketdata-read-java` 支撑 |
| partial | **79** | **77** | instruments 与 candles GET 两行升为 measured，其余不变 |
| pending | **10** | **9** | `GET /api/v1/marketdata/instruments/{instrumentId}` 升为 measured，其余 9 行不变 |
| dual_verified | **2** | **4** | 既有 crypto candles/checkpoints 场景支撑保持；新增两条 instruments GET 经 `ev-020-marketdata-read-dual`（双实例逐门槛，backend_diff_count=0）。candles GET 仅 clone-java 回放，不得由 dual 条目背书（反例 neg16） |
| python_registered | 31 | 31 | `backlog.json` 69 + 实际 OpenAPI 独立比对；三条行情 GET 前两条本就注册，candles GET 仍在 backlog |

与一期/返修后自报计数（11/79/10、dual 2、注册 31）逐行比较：只有上述 3 行状态/双端变化，其余 97 行不变；支撑路径变化（ev-019 降级 → ev-020-java-baseline、ev-016 对 candles 的作废延续）见 `../step1-status.md` §2。返修时的「17 项既有合法支撑全部保持」在本轮重建后继续成立（crypto 行的双端场景支撑全部保留）。逐映射去向与剩余待办（86 个映射无 Java 回放，按组分布）见 `../step1-status.md`。

## 校验器检查范围

1. 总集：恰好 100 行；`summary` 计数与逐行一致（状态、分组、注册、双端）。
2. 重复：`(method, path)` 无重复；行内证据引用无重复。
3. 悬空引用：`source` 文件存在且该行号确实是该映射注解、动词与方法一致、handler/return_type 与源码一致；登记库每条 script/record 路径存在，replay 条目 script 必须存在非空（规则 a）；replay 条目 `result_read.results` 模式必须命中其 record；`ev-018`/`ev-019` 必须保持非 replay 类且 record 恰为各自的冻结指针（ev-019 另须携带 superseded_replay_form 且其形态通过指针契约核对）；三个 `ev-020-*` 指针条目的 record 必须恰为各自目录的稳定指针、kinds 合法（dual 条目必须保持 replay-dual）；`mapping_support` 结构（每个场景有 id、require_all 非空、scope 模式命中 record）与 covers 完整性（每个 100 行 covers ∈ mapping_support ∪ excluded_mappings）；**脚本请求定位**（每个 `mapping_support` 项在其脚本范围内定位到该动词 + 完整路径的请求，独立实现，独立于构建器）；每个 `java_tests` 条目按归属规则核对；每个 `python_tests` 文件存在；证据 id 全部可解析；protocols/event_channels 的证据 id 亦可解析。
4. errors/effects 引用核对（语句级错误引用、窗口级效果引用）；readonly 与 effects 一致性。
5. response 独立重算：dto/fields/shape 与源码机械提取一致；机械不可解析 shape 必须有 note；`expected`/`inputs` 文字中的 `Xxx{…}` 与 `Xxx(…)`（含嵌套 `X{items:[Y(…)]}`）与 Xxx record 组件逐一核对，已实测映射再与真实响应样本核对。
6. 状态独立重算（独立实现，不共享构建器判定代码）：record_status（每条登记条目）→ mapping_support_status（每条 replay 条目）→ 每行 measured/partial/pending 与 dual_verified → summary；指针门槛逐条目重算（按快照适用形态；EXCLUDED 条目的 gate 为非 present 的截断占位）并与存储 `pointer_gate` detail 比对；任何不一致退出 1。
7. 独立重扫 Java 源码键集合与索引一致；`inventory_sha256`、`java_source_digest`、`runtime_package.tradepulse_runtime` 与当前仓库一致。
8. Python 注册 31 / 待办 69 与 `backlog.json` 和实际 OpenAPI（`create_app().openapi()`）一致。
