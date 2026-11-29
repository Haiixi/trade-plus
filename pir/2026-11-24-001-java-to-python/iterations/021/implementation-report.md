# 实施报告

## 状态
COMPLETED

## 摘要

第 21 轮（PIR 2.3.0；缺陷修复 2 项 + 原目标增量 1 组；交付优先级 P0）三项必达全部完成，B 逐项自验均有 PASS 证据。

- **修复 1 · 缺失所需后端**：修复版构建器与独立校验器在所需后端种类缺实例、`replayed_on` 列出幻影实例、`backends` 缺失回落为 java、某所需实例零观察四种情形下，一律判该条目对该映射的门槛为假并写明原因；真实存在的一端保留单端观察。评审原样本（删掉行情 results 的全部 Python 后端）在冻结的改动前输入上 dual 4→2，两条品种 GET 保留 measured；真实仓库上 021 条目因两端记录齐全而合法保持，对应的 `missing_python_021` 样本 5→4。
- **修复 2 · 场景与映射错配**：场景只有能落到“该方法 + 完整路径”的**一次**可定位观察（可归属集合恰为所声明的单个映射）才支撑，结论对标记顺序与重复不变；`dual` 声明另须已定位标记覆盖两端。评审原样本及其“调换标记顺序/重复标记”变体、“仅单侧标记”变体全部被拒，检查点矩阵声明保留。原始输入上 as-of 19/20 的判定与冻结的 020 快照逐行一致，行级计数不变。
- **业务增量 · 搜索→详情→公共日线 GET**：Python 公共 API 实现 `GET /api/v1/marketdata/candles` 的日线交付。固定 JAR 与 Python 公共服务在同种子 PG16 双克隆上各 34 步 / 180 条断言全部 PASS，双端零差异，与 020 冻结的 Java 样本零差异；九个日线样本 ca01–ca09 双端一致；esbuild 打包的原前端 `fetchInstruments→fetchInstrument→fetchCandles` 在两端以列表返回的同一 ID 打通详情与日线；零写入、零通知。

计数：Python 注册 31→**32/100**；有具名双端样本的映射 4→**5/100**（candles GET）；Java 已观察 **14/100**（新增 0）；批次整项 0/7。索引末态（as-of 21）measured 14 / partial 77 / pending 9。

同轮返修两项，均由 B 的执行验收发现并复验：修复 2 首版的归属结论依赖标记顺序（仅调换顺序即被判双端通过），已返修为单元素判据；`from`/`to` 时间绑定与 Java 实测有三处不符（无时区、带 offset、空值），已按本轮 Java 实测对齐。

## 工作区与基线

- 任务 ID 和相对批次路径：`2026-11-24-001-java-to-python` / `pir/2026-11-24-001-java-to-python/`，轮次目录 `iterations/021/`。
- 本地任务根目录：`/root/workspace/projects/trade-pulse`，分支 `codex/java-to-python-migration`。
- 提示词基线版本：PIR 2.3.0 自行规划。活动派工 `iterations/021/repair-prompt.md`（SHA-256 `9a49ac750a7cb7b8b6e319cd7c332e081bb8a360bb0880d7dd4b80cbdaf4badc`，首行 `Prompt status: READY`，与 `delivery_planning.dispatch_sha256` 一致）；计划 `iterations/021/plan-v2.3.md`（`439bc7620c266112b172fe4c35323b3348c1a42c3994f0bd9603c3861bceac45`）；来源为第 20 轮 `CHANGES_REQUESTED`（3/4、89/100）。接手时状态 `ITERATING / CHANGES_REQUESTED`、`artifacts.repair_prompt` 指向该文件、021 轮尚无实施报告。
- 当前版本：HEAD `5b55a52d94e4196ab6a0e2b4eeef5d395458dbba`（未变；本轮无提交、无推送）；暂存区 0。
- 已有未提交文件：接手时已跟踪改动 24（`pir/` 外 23 + `state.yaml`）、未跟踪 838（`pir/` 内 805、`pir/` 外 33），与第 20 轮送审清单及评审者输入摘要吻合——`020/evidence/b-acceptance/modified-files.sha256` 323 条 OK，唯一不匹配的 `review-report.md` 其前 3802 字节摘要与清单一致，差异为 A 追加的正式评审。证据：`evidence/b-baseline/workspace-start.json`。
- 本任务负责的修改文件：源码 9 个（8 改 1 增，见下表）；`iterations/021/evidence/` 全部内容；本报告；`state.yaml` 中 B 被允许更新的字段。
- 生成的 PIR 文档：本报告；`evidence/README.md`（入口总览）与 `evidence/step1-status.md`（步骤 1 盘点）；`evidence/b-baseline/`、`evidence/index/`、`evidence/checks/`、`evidence/marketdata-candles/`、`evidence/b-acceptance/`。`repair-prompt.md`、`plan-v2.3.md` 及 `iterations/016`–`020` 全部文件未改动（668 条历史清单复核零差异）。

## 修改文件

完整清单（`iterations/021/` 下除本报告与清单自身以外的全部文件，加本轮改动/新增的源码文件，共 299 条）见 `evidence/b-acceptance/modified-files.sha256`，可在仓库根 `sha256sum -c` 复核。

| 相对路径 | 修改归属及内容 | 未提交文件 SHA-256 或 DELETED |
|---|---|---|
| `runtime/python/tradepulse_runtime/public_api/router_marketdata.py` | 本轮：新增 `GET /candles` 路由、`_instant_param`；`_int_param` 的 default 放宽为可空。此前各轮的改动保留（编辑前字节见 `evidence/b-baseline/before/`） | `390bb7aca10c339c335212b4fe37661c25237e5e4b725af570d1131d79f3b72d` |
| `runtime/python/tradepulse_runtime/public_api/marketdata_service.py` | 本轮：周期白名单与错误消息、`list_candles`（校验顺序 interval→标的→取数）、`_resolve_bars`/`_load_native`（镜像 Java `loadNative` 四分支）、`_clamp_limit`/`_trim_tail`、`_candle_response` | `f8c2a3ace28e30b28859c31a3576d5f3572f75265a5a430bd6f6e7ae5dea59e6` |
| `runtime/python/tradepulse_runtime/public_api/store.py` | 本轮：`candles_exist`/`candles_ascending`/`candles_newest`/`candles_before`/`candles_between_inclusive` 五个只读查询（按 `instrument_id`+`interval` 过滤，同 Java） | `f954e90162f8c517277b4c8e3cf82ad8fb26c7717e6b803b02f31c2ffd22f8f5` |
| `runtime/python/tradepulse_runtime/public_api/spring_binding.py` | 本轮：新增 `parse_spring_instant`（`@DateTimeFormat(iso = ISO.DATE_TIME) Instant` 规则：offset 必需且被尊重、空串由路由转 null）；首版按 `InstantFormatter` 语义实现，经双端实测后重写（修复前副本见 `evidence/marketdata-candles/python-fix-before/`） | `34b5ba2695702e68dcda8805bdd264ffa5b93d62a481d7e6f7e5f22a3016b655` |
| `runtime/python/tradepulse_runtime/public_api/errors.py` | 本轮：`ErrorCode` 新增 Python 过渡性标记 `NOT_IMPLEMENTED`（501） | `a2f2600906613f77dcd2aa104ce23a0eaa53318bb6d33fe3c0d5146038e2cb58` |
| `runtime/python/tests/test_public_api_marketdata_candles.py` | 本轮新增：服务层与路由层离线测试，含 ca01–ca09 字面量期望、绑定/鉴权/501 边界 | `7c0dd552484cdf62f6d5a59c48ef1613e7183fd324c6fe166825db8a214abe58` |
| `runtime/python/tests/conftest.py` | 本轮：`MemoryAuthStore` 增加对应的五个内存实现 | `29915f44ec2af7a9db9ac7e0b1e2494abdd1054dba5acd839b2a5987e03a2850` |
| `runtime/python/tests/compat/test_contract_coverage.py` | 本轮：`IMPLEMENTED` 加入 candles GET | `772214e02e80e376168a1fbc9c770bb4f235a3c99f3e4964c3580b35e922857d` |
| `runtime/python/tests/compat/backlog.json` | 本轮：删除 candles GET 待办条目（69→68） | `54800b18909bf9711d319695b1708c1f6835cf387a84b5dc7cd5d9e9120dbd1a` |
| `pir/…/iterations/021/evidence/index/build_evidence_index.py` | 本轮新建（基于 020 版复制后修改）：修复 1 门槛、修复 2 归属链与单元素判据、双端覆盖、具名场景核实、客户端链单列、021 指针条目 | `fd0ad072a1dc31f78bab6f908d05bf919f84c575303e3a761ec340977fc1a9bf` |
| `pir/…/iterations/021/evidence/index/check_evidence_index.py` | 本轮新建：同一规则的独立实现，不调用构建器判定代码 | `c6ef385eda6c086dde242f82524a7ecd042134777423e7630c05b1ed587e980e` |
| `pir/…/iterations/021/evidence/index/annotations/evidence-register.json` | 本轮新建：自 020 复制（81 条）并登记 `ev-021-marketdata-candles-java/dual`（83 条） | `7712718ec0d669695b8873b36b7d8f6c4ffe045dc1b49231e1943198ed6c5943` |
| `pir/…/iterations/021/evidence/index/annotations/mappings.json` | 本轮新建：三条行情 GET 行追加 021 证据，candles 行写明交付范围与后续边界 | `70938e2b5ff2b00769c7aeea17f25751ad9715e9bae89f5006e3a4f8a2c0495c` |
| `pir/…/iterations/021/evidence/index/evidence-index.json` / `.start.json` | 本轮生成：末态 as-of 21 / 起点 as-of 20 | `ba45d37def52f53f38433b9badf3457c80039f1e86f4d980b521ceea50f84201` / `536e975aab54dff0bf113f8ddd036888699d422fd41e0a8f7a7d109ec24cfe3f` |
| `pir/…/iterations/021/evidence/marketdata-candles/run_marketdata_candles.py` | 本轮新建（基于 020 行情驱动改造）：日线在双端执行、冻结 Java 样本闸门、被测代码身份、客户端链、18 个探索性探针 | `ce82bf579081b40ded42ac3de2556b0541f829d2da5bf29e9d1d43cac5399017` |
| `pir/…/iterations/021/evidence/marketdata-candles/latest.json` / `reference.json` | 本轮生成：稳定指针（指向 `runs/run-20261127T191905Z-efa9f7`）/ 受控参照（建立于 `run-20261127T145455Z-2ed986`，绑定修复后保留未重建） | `c2df9968241eb1bb2721be5b9c29f79ee1c470a6e373703878245907c82973fa` / `c2268226c0707801268eb4ab74b298f11fa66368345425da6751be0d1207e7fd` |
| `pir/…/iterations/021/evidence/checks/check_index.py`、`check-index.py`、`index-counterexamples.py`、`index-relocation.py`、`main-session-probes.py` | 本轮新建：索引验收套件（27 反例）、019 四探针移植、反例集（13 样本）、搬移验证、B 的验收探针 | 见清单 |
| `pir/…/iterations/021/evidence/b-baseline/`、`b-acceptance/`、`step1-status.md`、`README.md` | 本轮生成：编辑前基线、B 的验收材料与收尾快照、步骤 1 盘点、入口总览 | 见清单 |
| `pir/…/state.yaml` | B 按规定更新：本轮 `phase`/`status`/`next_action`/`workspace.current_*`/`source_status`/`artifacts.implementation_report`；`history`、`iteration`、评审指针与下一轮派工未动 | 清单按惯例不含 |

## 关键决策

- **并行分工与冻结副本**：索引修复（纯文件处理）与 Python 实现（源码）同时进行。索引工具会把 Python 注册数与实际 OpenAPI 逐项比对，为了让“原始 020 输入”上的验证不受并行改动影响，编辑前冻结了一份工作区副本 `/tmp/pir21-frozen-asof20/`；修复 1/2 的原件判定、as-of 19/20 复现与“修复前/后”探针对照都在该副本上完成，之后再在真实仓库登记重建。该副本属本轮临时资源，评审后可删除。
- **取数上限以 Java 源码为准**：`CandleService.list` 传入 `resolveBars` 的是 `clampLimit` 之后的值（缺省 300），因此任何分支至多返回最新 300 根，不存在“未给 limit 则全量”。派工说明里我写错了这一点，实施者按源码实现，ca08（305→300）印证。
- **派生周期返回 501**：`1w`/`1M`/`1y` 且无原生 bar 时 Java 由日线聚合，本轮不交付聚合（派工明确归后续批次）。Python 返回可识别的 `501 NOT_IMPLEMENTED`，而不是看似成功的空数组或错误数据。
- **绑定偏离按本轮 Java 实测修复**：探索性探针发现 `to` 的无时区、带 offset、空值三种形式双端不一致。这属于本轮自己写出的绑定代码与 Java 不符（当时单测还钉住了错误行为），且已有本轮实测样本，故在本轮修复并保留原参照重跑；新增 7 个邻近探针里仍不一致的小写 `t`/`z` 形式没有客户端会产生，按派工约定留作后续边界。
- **修复 2 采用单元素判据**：首版用“派生喂给”把矩阵摘要收窄到检查点，但只对第一个标记计算，调换顺序即被绕过。返修后对全部标记的锚点与喂给统一求交集，并要求交集恰为所声明的单个映射；喂给启发式只会让交集变小，出错方向是保守的（多降级、不放行）。
- **双端声明须有两端记录**：仅带 Java 侧标记的场景组原本也能判双端，这是评审缺陷 1 在标记模式下的同类问题，一并修复。
- **登记后的真实仓库计数**：Python 注册数由当前仓库实时派生，所以在改动后的仓库里复现 as-of 19/20 时，candles GET 行的注册字段为 true；与冻结 020 快照相比判定字段零差异，差异仅该行注册字段与汇总注册数（`checks/registration-rerun-row-compare.txt`）。

## 本轮必达结果自验

| 本轮必达项 / 批次 AC | 验证入口、输入与命令 | 预期与实测结果 | 判定 | 证据位置 |
|---|---|---|---|---|
| 修复 1 · 缺失所需后端（步骤 1，AC-1/3/4） | 冻结副本与真实仓库各跑一遍：`checks/index-counterexamples.py`（样本 `java_only`、`missing_java`、`phantom_instance`、`backends_missing`、`zero_observation`；真实仓库另有 `missing_python_021`）、`checks/check_index.py`（pos6a–d、neg19）、`index/build_evidence_index.py --check`、`index/check_evidence_index.py` | 预期：构建与独立校验均不再接受两条品种 GET 的双端声明；正常原件继续通过；其他路由有效证据保留。实测：`java_only` 的旧索引被校验器拒绝（exit 1），重建后降级——dual 条目 `clones_ok=false`、`missing_backend_kinds=['python']`、品种 GET 保留 measured；冻结副本 dual 4→2，真实仓库因 021 条目保持 5，`missing_python_021` 则 5→4 且 candles GET 保留 measured。其余四个变体同样“旧索引拒 + 重建一致 + 原因指明”。原始输入上 as-of 19/20/21 的逐行判定与冻结 020 快照一致（measured 11/14/14，dual 2/4/4） | PASS | `checks/after-fix-counterexamples.txt`、`checks/index-full.txt`、`checks/v2-row-compare.txt`；B 复跑：`evidence/b-acceptance/main-session-rerun-frozen/02-counterexamples.txt`、`…-real-repo/02-counterexamples.txt` |
| 修复 2 · 场景与映射关联（步骤 1，AC-1/3/4） | 同一反例入口的 `matrix_link`、`matrix_reversed`、`matrix_duplicated`、`matrix_forged_index`、`dual_java_side_only`、`dual_python_side_only`、`dual_joint_only`；`checks/check_index.py` neg20–neg27；`checks/main-session-probes.py`（9 项预期）；019 四探针 `checks/check-index.py` | 预期：拒绝或降级具体声明，保留检查点矩阵与其他运行对 candles 的有效观察，输出可定位方法/路径/场景/各端记录。实测：评审原样本与调换顺序、重复标记变体给出逐字相同的拒绝原因（定位到 `probe-checkpoints-r16.py` 的文件、行与函数）；仅 Java 侧或仅 Python 侧标记时 `supported=true, dual=false` 并写明覆盖缺口；仅联合矩阵标记保持双端；自洽伪造的索引被校验器拒绝。检查点四场景声明在所有变体下不变，candles 行 measured/dual 不变。套件 62 PASS / 0 FAIL，27 反例全拒；四探针退出码 `[1,1,1,1]`；探针 9/9 | PASS | `checks/after-fix-counterexamples.txt`、`checks/index-full.txt`、`checks/index-probes.txt`、`checks/main-session-probes/`（含修复前后输出与首版工具字节）；B 复跑：`evidence/b-acceptance/main-session-rerun-*/` |
| 业务增量 · 搜索→详情→公共日线 GET（步骤 1–3，AC-1/3/4） | `evidence/marketdata-candles/run_marketdata_candles.py --label <名称>`（固定 JAR `be57b060…b017` + Python 公共服务 + 一次性 PG16 双克隆，真实 Bearer）；`checks_marketdata_candles.py`（10 用例）；离线 `pytest tests/compat tests/test_public_api_marketdata*.py tests/test_pir20_default_error_shape.py tests/test_spring_binding.py` | 预期：九个日线样本及消费链双端通过，零写入零通知。实测（最终运行 `b-self-verify-1` 与 `final-run-3/4` 一致）：Java 34 步/180 条、Python 34 步/180 条全部 PASS，双端差异 0，与 020 冻结 Java 样本差异 0；ca01–ca09 逐端 5–6 条断言全过；两端四表计数与内容摘要前后一致，`candle_updated` 通知 0；客户端链两端均选中 `BINANCE:SPOT:BTCUSDT`，详情与 K 线请求携带同一 ID，K 线 5 根升序，末条 `close=109.35`、`asOf` 与详情一致。离线 90 passed；反例 10/10；脱敏复扫 0 命中。指针推进后索引 `--check` 仍 NO-DRIFT | PASS | `evidence/marketdata-candles/latest.json` 及其运行目录（`results.json`、`client-chain.json`、`exploratory-binding.json`、`java-frozen-compare.json`）、`checks/checks-output.txt`、`checks/rescan-secrets-output.txt`、`README.md`；B 自验：`evidence/b-acceptance/self-verify-run/`、`pytest-full-output.txt` |

补充复验：

- 受影响回归：`tests/test_public_api_*.py tests/test_spring_binding.py` 207 passed / 18 skipped（跳过的是需要 `TRADEPULSE_TEST_PG_DSN` 的用例）；全量离线 540 passed / 20 skipped / 1 failed。唯一失败 `tests/test_live_okx.py::test_parse_okx_spot_symbol_keeps_hyphen` 与本轮无关：LIVE/OKX 代码未被触碰，且同一用例在改动前的冻结副本上同样失败（`evidence/b-acceptance/pytest-okx-preexisting-on-frozen.txt`）。
- 可选检查（不计入必达）：18 个探索性绑定探针在最终运行中 17 个双端一致，剩余 ex16 见“未解决问题”。
- 真实服务相关的环境未受阻；无需 ENV_BLOCKED 或 SKIPPED 项。

## 阶段进度

- 交付优先级 P0；涉及原步骤 1（逐映射证据与索引）和步骤 2–3 的日线读取链路。
- 本轮必达 **3/3**（修复 2/2，增量 1/1 组），均由 B 自验。阶段计数：Python 注册 31→32/100（分母 100，本轮首次通过 1）；具名双端样本映射 4→5/100（本轮首次通过 1，即 candles GET）；Java 已观察 14/100（本轮新增 0，重复观察 3 条行情 GET）；批次整项验收 0/7，退出条件未变。
- 索引末态（as-of 21）：measured 14 / partial 77 / pending 9，dual_verified 5，注册 32、待办 68；起点（as-of 20）dual 4。步骤 1 尚缺 86 个映射的 Java 回放记录（strategy 26、marketdata 23、paper-exchange 15、agent 12、custom-indicator 10），盘点见 `evidence/step1-status.md`。
- 同级待办（由 A 按 `plan-v2.3.md` 派发）：旧采集端检查点与已收盘 bar 投递、真实 worker 到 PAPER 成交、最小单写回切。
- 修复 2 的健全规则使 4 个条目对 candles 写入映射的 7 条场景级声明无法再机械归属而作废（candles 写入藏在 `TradePulseIngestClient.ingest`，不在脚本扫描范围），行级计数不变；逐项见 `evidence/index/README.md`。
- 用时（墙钟区间，依据文件时间、运行目录时间戳与各实施者返回的时长；+08:00）：接手与基线 11-27 21:55–22:11；Python 实现 22:12–22:28；双端回放首轮 22:53–23:06；绑定修复与复跑 23:13–23:27；索引修复首版 22:12–00:19；B 的探针发现 00:20–00:37；修复 2 返修 00:30–02:07（实施者时长 101 分钟）；B 在冻结副本复验 02:08–02:25；真实仓库登记与重建 02:24–03:18（54 分钟）；B 终验 03:19–03:34。缺陷修复轨道的实施者时间约 282 分钟（首版 127 + 返修 101 + 登记重建 54），原目标增量轨道约 68 分钟（实现 17 + 回放与客户端链 33 + 绑定修复与复跑 18），两条轨道并行推进。累计返工工时无法从记录可靠拆分，记为未知。

## 相对于提示词的偏离

- **超出九个冻结样本的绑定修复**：派工把“其余边界”归后续批次验收。B 在探索性观察拿到 Java 实测后，决定在本轮修复 `from`/`to` 的三处偏离（无时区、带 offset、空值），理由是它们属于本轮自己写出的代码与 Java 不符，且有本轮样本可对照。修复前后证据、保留参照的重跑与 18 个探针结果均在 `evidence/marketdata-candles/`。
- **修复 2 增补“双端须有两端记录”**：派工只点名场景与映射的关联。B 的探针发现仅带单侧标记的场景组同样能判双端，属同一原则下的同类缺口，一并修复并加了反例。
- **未更新文档**：`docs/operations/python-public-api.md` 的已实现端点表没有 candles 行。该路径不在本轮派工允许范围内，留给后续轮次同步。
- 其余按派工执行；登记数、双端样本数与 Java 观察数均按行级证据得出，未做强行校准。

## 未解决问题与风险

- **派生周期未交付**：`1w`/`1M`/`1y` 无原生 bar 时 Python 返回 501，Java 返回日线聚合结果。原生其他周期走同一取数路径，但尚无双端样本验证。
- **绑定边界**：小写 `t`/`z` 形式双端不一致（Java 200，Python 400）；未探测的时间形式（如带时区 ID）行为未验证。现有前端只发送 `…Z` 形式（`to` 取自上一页响应的 `openTime`），不影响已验证的消费链。
- **客户端链的范围**：在 Node 中运行打包后的原模块函数，覆盖函数级消费契约；整个 React 页面的验收仍在 AC-1 待办。
- **归属规则的局限**：侧别按标记文本里的 `java`/`python` 分类，联合标记按其文本同时计入两端，不能证明文本背后确有逐端观察；喂给启发式基于字面量共现，可能把个别合法声明判为不可归属（方向保守）。
- **注册数实时派生**：索引复现历史快照时 Python 注册字段取自当前仓库，复现 as-of 19/20 会与冻结 020 文件有 3 个字段不同，已在 `evidence/index/README.md` 与 `step1-status.md` 说明。
- **运行目录**：实施方在绑定修复后删除了两次自己的中间正式运行（当时闸门均通过，仅探索性差异标记用了修正前的时间戳归一），以重跑的两次替代；已在 `evidence/marketdata-candles/README.md` 如实记录。修复前的探索性实测以保留的 `run-20261127T150523Z-79aefd` 为准。
- **既有失败**：`test_parse_okx_spot_symbol_keeps_hyphen` 早于本轮存在，未处理。
- **临时资源**：`/tmp/pir21-frozen-asof20/`（改动前冻结副本）与 `/tmp/pir21-candles-check-*`（反例检查的临时运行目录，被 `checks-output.txt` 引用）保留至评审结束，之后可删除。

## 建议评审重点

- 修复 2 的判据与启发式：`evidence/index/build_evidence_index.py` 的 `scenario_attribution` 及校验器的独立实现；用 `checks/main-session-probes.py` 复跑 9 项预期，并对照 `checks/main-session-probes/before-fix-output.txt`（首版工具下 V1、V4、P2a 不满足）。
- 修复 1 在真实仓库与冻结副本上的差异：021 条目使两条品种 GET 在 `java_only` 样本下仍为 dual，属合法保持；`missing_python_021` 才是 021 指针的对应反例。
- 日线交付的边界处理：派生周期 501 与小写 `t`/`z` 差异是否接受为后续批次边界。
- 绑定规则的依据：`to=2026-06-03T08:00:00+08:00` 折算 UTC、无时区 400、空串按 null，均以本轮 Java 实测为准（`exploratory-binding.json` ex01/ex02/ex04 修复前后对照）。
- 重跑 `evidence/marketdata-candles/run_marketdata_candles.py` 后执行索引 `--check`，确认指针推进到等价成功运行后仍 NO-DRIFT。
- 4 个条目的场景级降级是否可接受（行级计数不变，原因逐项列在 `evidence/index/README.md`）。
