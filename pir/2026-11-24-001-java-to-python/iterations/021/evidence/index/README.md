# 100 个 Java HTTP 方法映射的证据索引（第 21 轮：逐映射归属修复 + 021 双端回放登记版）

本目录是第 21 轮交付物：前半段修正第 20 轮正式评审的两处 P1 缺陷（逐映射归属），后半段登记第 21 轮新证据（`ev-021-marketdata-candles-java/dual`，目录 `iterations/021/evidence/marketdata-candles/`）并在**真实仓库**重建索引。第 20 轮版本已冻结（`iterations/020/evidence/index/`），本目录为复制后修改的独立版本，构建器与校验器仍是两套独立实现。除本目录、`iterations/021/evidence/checks/`（`index` 相关文件）与 `iterations/021/evidence/step1-status.md` 外不写批次内任何文件。

## 快照语义（第 21 轮，注册数实时派生）

- 起点 = **as-of 20**：忽略 `iterations/021` 及以后的登记证据（021 两条指针条目 EXCLUDED，条目视图不含门槛与客户端链内容）；
- 末态 = **as-of 21**；
- `--as-of 19` 与 `--as-of 20` 保留，可复现第 19/20 轮判定；
- **python_registered 是实时派生的**：每次构建用当前仓库的 `backlog.json`（68）与实际 OpenAPI 独立比对（32）。因此用本工具复现 as-of 19/20 时，`GET /api/v1/marketdata/candles` 行的 `python_registered=true`、汇总 32/68——与冻结的 020 快照（31/69、该行 false）相比，差异**只有该行注册字段与汇总注册数**（`../checks/registration-rerun-row-compare.txt` 逐项留档），判定字段（status/dual_verified）不变。

## 与第 20 轮的差异（评审发现 → 修复）

| 评审发现（P1） | 第 20 轮行为 | 第 21 轮修复 |
| --- | --- | --- |
| **缺陷 1** · 条目声明的所需后端种类（`require_backend_kinds`）在 results 实例中不全时仍判双端：`required_instances()` 得到的 `missing_kinds` 非空只追加一条 problem 不短路，随后仅剩的 Java 实例仍作为 `required` 逐映射判定，`status=="PASS" and set(required)<=replayed` 放行。评审复现：删掉行情 results 全部 Python 后端，构建/校验退出 0，两条品种 GET 仍 `dual_verified=true`、汇总 4 | `pointer_gate_for`（构建器）与 `recompute_pointer_gate`（校验器）在缺失种类时继续逐映射放行 | **修复 1（降级式）**：所需种类没有实例、`replayed_on` 列出不存在实例（幻影）、`backends` 整体缺失回落为 java-only、或某所需实例对该映射零步骤/零 PASS 断言时，该条目对该映射的门槛一律为假，原因写入门 problems 与条目/行 notes；**真实存在一端的观察保留**——同一指针的 java-only 条目（`["java"]`）继续支撑 measured，dual 条目（`["java","python"]`）不再支撑 `dual_verified`。构建器与校验器两套实现结论一致（`pos6a–pos6d` 单测 + 反例实测）。门槛细节新增 `missing_backend_kinds` 字段；存储门槛伪造（neg19）被校验器拒绝 |
| **缺陷 2** · 同一脚本中其他路由的场景被误认：`mapping_support` 项只分别核对 (b) 脚本某处请求过该动词+完整路径 与 (c) 场景标记文本在记录文件里找得到，二者无机械联系。评审复现：把检查点专属的 `input-matrix-parity` 场景同时登记给 `POST /internal/v1/marketdata/crypto/candles`，工具给出 `supported=true, dual=true`、退出 0 | 场景标记与脚本请求作用域无关，检查点矩阵的摘要行锚在 `main()`（其闭包请求一切） | **修复 2（归属链 + 派生喂给，降级式；第 21 轮执行验收返修后为单元素判据）**：场景只有能关联到**该方法+完整路径的一次**可定位观察才支撑该映射。机械链：**场景标记 → 脚本中输出该标记的字面量片段（≥5 字符、含字母、含非单词字符）所在的可请求作用域（锚点闭包请求集非空才成为候选）→ 各候选作用域实际发出的 (method, path) 集合（既有语句级路径/动词定位 + 有界 def 闭包；模块加载别名 `alias = importlib…/runpy…` 可跨文件解析，任意对象属性永不解析）→ 交集**。**派生喂给对全部候选、全部片段一律计算**（无任何"第一个标记"类位置条件）：候选作用域自身的稀有派生键字面量（全库出现 ≤8 次、非该标记片段、含下划线或非字母数字字符——snake_case 派生键如 empty_raw 算，BINANCE 类载荷词不算）若出现在该作用域文件内的语句里，该语句的外围作用域与其调用的 in-scope def 的请求集一并进入交集——矩阵摘要 `matrix parity=…` 由 `answers…["input matrix"]` 派生，而赋值该键的语句调用 `run_matrix`（只请求 /checkpoints），交集收窄为单元素。**归属判据 = 交集恰为 {所声明映射} 单元素**：宽锚点（交集含多个映射，如某场景只锚在请求双路由的模块作用域）对该集合内每个映射都不可归属、据实降级（neg25）；错配单元素（如 008 的 candles 场景冒充 checkpoints）同样被拒（neg20/neg21）。**结论对标记顺序与重复不变**（neg23/neg24：同一组标记任意排列、去重后结论相同——候选并集与喂给并集均与位置无关）。拒绝输出定位到：方法、完整路径、场景 id、各锚点（文件:行 def 名）与各端实际记录（标记命中行 + java/python/joint 侧标签），全部写入登记视图 `mapping_support_status` 的 `attributions`。通用、数据驱动：无路由清单、无条目特判；自洽伪造（把存储单元一并写对，neg22/neg23/neg24）同样被拒 |
| **执行验收返修 B** · 双端声明缺一端记录仍判双端：`ev-016` 的 checkpoints 场景组只留一条 Java 侧标记、`dual: true` 保持时，修复 2 之前的归属链给出 `supported=true, dual=true`（第 20 轮评审缺陷 1 的标记模式同型问题） | `dual` 只看条目种类与 `dual` 声明，不看已定位标记是否覆盖两端 | **修复 B（双端覆盖，降级式）**：`replay-dual` 条目中 `dual: true` 的场景组，只有**已定位标记覆盖两端**才支撑 `dual`——按现有 `\bjava\b` / `\bpython\b` 文本分类，至少一条 Java 侧或联合（joint，不含两端词）标记，且至少一条 Python 侧或联合标记；只有单侧标记时 `dual=false` 并写入 `dual coverage: the located markers cover only the … side` 原因，该记录对实际观察到那一端的单端支撑（measured）保留（P2a 实测：supported=true, dual=false；neg26/neg27 存储伪造一致仍被校验器拒绝）。**P2b 局限说明**：仅联合标记（如 `matrix parity=True`）按其自身文本同时计入两端，因此保持接受——这是对标记文本的分类，不能证明该文本背后确有逐端观察；若某日记录格式不再含侧别词，双端归属强度以联合标记为上限，如需逐端证明须补充带侧别词的标记 |

## 第 21 轮登记条目（ev-021-marketdata-candles-java/dual）

`iterations/021/evidence/marketdata-candles/` 的稳定指针（`latest.json` → `runs/run-…/results.json`，schema `pir21-marketdata-candles-results/1`）登记为两条指针型条目（iteration 021）：

| 条目 | kind | kinds | covers | 具名场景 |
| --- | --- | --- | --- | --- |
| `ev-021-marketdata-candles-java` | replay-java | `["java"]` | 三条行情 GET | li01–li17 / de01–de05 / ca01–ca09 |
| `ev-021-marketdata-candles-dual` | replay-dual | `["java","python"]` | 三条行情 GET | 同上 |

- **具名场景核实**：条目 `named_scenarios` 按映射具名声明本轮通过的场景；构建器对照 results 的 `declared_required_steps` 与逐实例（clone-java / clone-python）PASS 断言逐步核实（声明了但 results 定位不到的场景使该映射支撑作废），校验器独立重算同一结论；通过的具名场景写入对应行 `basis` 的「具名场景 …」字段。
- **客户端链单列**：条目 `client_chain` 声明 `CLIENT apps/web/src/features/markets/api.ts` 的 cl01–cl03（搜索→详情→日线）；构建器/校验器独立核实两端每步 PASS 断言、results `client_chain.comparisons` 的 `ids_equal`/`close_matches_detail`/`as_of_matches_detail` 与 `sql_unchanged`，核实结果写入登记条目视图的 **`client_chain_state`** 字段（`evidence_register[].client_chain_state`，含 backends/sql_unchanged/ok/reasons；不含运行目录名与令牌）。CLIENT 伪映射不在 100 行键集合内。
- 门槛细节同 020 泛化契约：`pointer_gate` 的 `gate`/`passing` 只含判定布尔与映射键（含 CLIENT 键的门槛布尔，因其同样来自 results.mappings），`runs/run-…` 目录名不出现。

修复 2 的机制对既有合法声明的唯一影响（据实降级，未放宽任何规则保数）：4 个 candles 声明无法再机械归属而作废，**行级计数不变**（crypto candles 行仍有 8 条 replay-dual 支撑，measured/dual 保持）：

| 条目 | 映射 | 场景 | 锚点（文件:行） | 原因 |
| --- | --- | --- | --- | --- |
| `ev-015-checkpoints-suite` | `POST /internal/v1/marketdata/crypto/candles` | `flow-write-accepted-both-sides` | `iterations/015/evidence/run_checkpoints_suite.py:263 def run_side[ client ingest result]` | 锚点闭包只请求 /checkpoints；真正的 candles 写藏在 `TradePulseIngestClient.ingest`（`tradepulse_runtime` 按设计在脚本扫描范围之外），旧文本无法细分归属 |
| `ev-016-reviewer-checkpoints` | 同上 | `flow-write-accepted-both-sides` | `review-checkpoints.py:1 module[[PASS]]`；`run_checkpoints_suite.py:263 def run_side` | 同上 |
| `ev-017-probe-duplicates` | 同上 | `flow-write-accepted-both-sides`、`raw-timestamp-parity` | `run_checkpoints_suite.py:263 def run_side`；`…:523 def main[raw-timestamp-probes]`（喂给 `run_matrix`） | 同上；raw-timestamp 场景锚在 main，派生喂给收窄后交集只含 /checkpoints |
| `ev-017-rerun-checkpoints-suite` | 同上 | `flow-write-accepted-both-sides` | `run_checkpoints_suite.py:263 def run_side` | 同上 |

同一份记录对 /checkpoints 的全部支撑保持不变。`ev-015`/`ev-017-rerun-checkpoints` 的 `post-write-state-parity` 对 candles 的场景级归属在单元素判据下不再成立（锚点 `main:523` 经派生喂给收窄后交集只含 /checkpoints），但这两个条目的 candles 项原本就因 `flow-write` 作废，条目级结论不变。修复 B 未产生新的场景级降级（全部既有 dual 声明的已定位标记都覆盖两端或含联合标记）。以上全部在重建后的 `evidence-index.json` 登记视图 `mapping_support_status[...].failed` 与行 `notes` 中可追溯。

## 文件清单

| 文件 | 说明 |
| --- | --- |
| `build_evidence_index.py` | 索引构建器（020 全部机械提取 + 修复 1 门槛降级 + 修复 2 场景归属链/派生喂给 + as-of 19/20/21 快照语义） |
| `check_evidence_index.py` | 索引校验器（**独立实现** record_status/场景定位/归属链/指针门槛/声明核对/状态汇总重算，不调用构建器任何判定函数） |
| `annotations/evidence-register.json` | 证据登记库（020 的 81 条 + 本轮新增 `ev-021-marketdata-candles-java` / `ev-021-marketdata-candles-dual`；两条 021 条目带 `named_scenarios`（具名场景）与 `client_chain`（客户端链声明）） |
| `annotations/mappings.json` | 100 条人工语义标注；三条行情 GET 行追加 021 证据 id，candles GET 行 notes 写明本轮交付范围（日线 ca01–ca09 双端、客户端链通过）与后续批次边界（原生其他周期未双端、派生周期 1w/1M/1y Python 501、from/to 小写 t/z 双端不一致 Java 200 / Python 400） |
| `evidence-index.json` / `.md` | 末态索引（as-of 21；真实仓库，注册 32，dual 5） |
| `evidence-index.start.json` / `.md` | 起点快照（as-of 20；021 条目 EXCLUDED，dual 4，注册 32 实时派生） |
| `contract-rescan.txt` | 清单 SHA-256 + as-of 19/20/末态/--check + 双次重建 SHA-256 一致性 |
| `index-check.txt` | 校验器、019 四探针、验收套件、反例复跑、搬移验证、主会话探针的汇总运行记录 |

## 命令

均从仓库根运行（工具仓库根从脚本自身位置推导，无写死绝对路径）：

```bash
# 起点快照（as-of 20；--as-of 19 复现第 19 轮状态）
runtime/python/.venv/bin/python -B \
  pir/2026-11-24-001-java-to-python/iterations/021/evidence/index/build_evidence_index.py --as-of 20
# 末态索引（as-of 21）
runtime/python/.venv/bin/python -B \
  pir/2026-11-24-001-java-to-python/iterations/021/evidence/index/build_evidence_index.py
# 漂移检查
runtime/python/.venv/bin/python -B \
  pir/2026-11-24-001-java-to-python/iterations/021/evidence/index/build_evidence_index.py --check
# 校验（末态 + 起点）
runtime/python/.venv/bin/python -B \
  pir/2026-11-24-001-java-to-python/iterations/021/evidence/index/check_evidence_index.py
# 验收套件（27 反例：019 六个 + 020 十二个 + 021 返修五个 [顺序/重复/宽锚点/单侧 dual×2] + 正例 + 指针稳定性/泛化 + 修复 1 单测 pos6a-d + 全 100 行核查）
runtime/python/.venv/bin/python -B \
  pir/2026-11-24-001-java-to-python/iterations/021/evidence/checks/check_index.py
# 评审者四组探针（全部退出 1）
runtime/python/.venv/bin/python -B \
  pir/2026-11-24-001-java-to-python/iterations/021/evidence/checks/check-index.py
# 评审者两个反例对修复版工具的复跑 + V1/V4（顺序/重复）与 P2a/P2b/P2c（单侧/联合 dual）新增样本
runtime/python/.venv/bin/python -B \
  pir/2026-11-24-001-java-to-python/iterations/021/evidence/checks/index-counterexamples.py
# 搬移验证（另一绝对目录副本：模块解析探针、NO-DRIFT、重建字节一致、校验）
runtime/python/.venv/bin/python -B \
  pir/2026-11-24-001-java-to-python/iterations/021/evidence/checks/index-relocation.py
# 主会话验收探针（B 的自验材料，原样收录；--source-root 指向被复制的仓库根）
runtime/python/.venv/bin/python -B \
  pir/2026-11-24-001-java-to-python/iterations/021/evidence/checks/main-session-probes.py \
  --source-root /root/workspace/projects/trade-pulse \
  --out pir/2026-11-24-001-java-to-python/iterations/021/evidence/checks/main-session-probes/after-fix-real-repo-output.json \
  --label after-fix-real-repo
```

## 起止计数与每个数字的来源（真实仓库，021 登记后）

| 数字 | as-of 19（复现，实时注册 32） | as-of 20（起点，实时注册 32） | as-of 21（末态） | 来源 |
| --- | --- | --- | --- | --- |
| 总行数 | 100 | 100 | 100 | 独立重扫 Java 源码并与冻结清单逐条相等（清单 SHA-256 断言不变） |
| measured | 11 | 14 | 14 | auth 7 + 采集 4：as-of 19 经 ev-019 superseded 形态、as-of ≥20 经 ev-020-java-baseline；3 条行情 GET：as-of ≥20 由 ev-020-marketdata-read-java（+ 021 条目追加具名场景支撑）；crypto 2 行由 replay-dual 场景支撑（修复 2 作废的 4 条 candles 声明均有其余支撑） |
| partial / pending | 79 / 10 | 77 / 9 | 77 / 9 | 同 020 末态 |
| dual_verified | 2 | 4 | **5** | as-of 20：crypto candles + checkpoints（场景支撑）+ 两条 instruments GET（ev-020-marketdata-read-dual）；末态 + candles GET 经 `ev-021-marketdata-candles-dual`（java+python 双实例逐映射门槛 + 具名场景 li/de/ca 全核实） |
| python_registered / backlog | **32 / 68** | **32 / 68** | **32 / 68** | 每次构建用**当前仓库** `backlog.json`（68）与实际 OpenAPI 独立比对；与冻结 020 快照（31/69）相比仅 candles GET 行注册字段与汇总注册数不同（`../checks/registration-rerun-row-compare.txt`） |

## 校验器检查范围（相对 020 的增量）

1. 020 全部范围保留（schema `pir21-evidence-index/1`；起点快照期望 `start-as-of-20`、末态 `end-state`/`as_of=21`；指针条目常量容纳 020 三条与 021 两条，021 dual 条目必须保持 replay-dual）。
2. 修复 1：重算指针门槛时逐条核对 `missing_backend_kinds`、幻影 `replayed_on`、实例覆盖与逐实例步骤/PASS 断言；存储 `pointer_gate` 细节（含 `missing_backend_kinds`）与重算不一致即退出 1。
3. 修复 2：每个场景独立重算归属链（锚点候选 + 派生喂给 + 交集），重算的 `attributions`（锚点、可归属请求集、各端标记命中行与侧标签）与存储值逐字段比对；声明无法归属的存储 `supported=true` 一律拒绝。
4. 021 登记：`named_scenarios`（键为 covers 内的 METHOD /path、值为非空步骤 id 列表）与 `client_chain`（CLIENT 映射 + 非空步骤 id）声明结构校验；门槛逐映射核实具名场景在 results 的 `declared_required_steps` 与每必需实例的 PASS 断言中定位（缺失即门槛假，原因写入门 problems）；`client_chain_state`（两端逐步 PASS 计数、ids_equal/close/as_of 匹配、sql_unchanged、ok/reasons）独立重算并与存储逐字段比对。
