# PIR 2026-12-13-001 第 28 轮独立评审报告

- 结论：**CHANGES_REQUESTED**
- 评审：A（独立评审）
- 日期：2026-12-22
- PIR 版本：2.3.0
- 送审实施报告：`iterations/028/implementation-report.md`，报告提交 `0cad10fc238087201654174726da7ab51dd598b3`
- 送审源码：`85ee23d14dd1181dd6f0ecc2dff9899d519e5c7f`（父提交 `cff34e698fa7bb9a0b37578e7744618dc1c3dc95`）
- 送审源码范围：`git diff cff34e698fa7bb9a0b37578e7744618dc1c3dc95..85ee23d14dd1181dd6f0ecc2dff9899d519e5c7f` 共 51 个文件、+16510 / −121（Java、Python、迁移 V71、文档、脚本、1 个 Web 类型文件）
- 评审前状态：`REVIEWING / REVIEWING`（A 暂存未提交的 `state.yaml` 头部改动）；任意时刻启动检查无未提交源码
- 当前状态：**ITERATING / CHANGES_REQUESTED**，整体 6/7；本轮 P1 范围增量（AC-7 前置）不改变各 AC 状态，AC-7 仍 UNVERIFIED

## 结论

CHANGES_REQUESTED

PIR-AC: {"AC-1":"PASS","AC-2":"PASS","AC-3":"PASS","AC-4":"PASS","AC-5":"PASS","AC-6":"PASS","AC-7":"UNVERIFIED"}
PIR-Inflight: []

- **整体批次进度**：**6 / 7 = 85.7%**；P0 4 / 4；P1 2 / 3。第 28 轮是用户 2026-12-22 选择 C 后的 **AC-7 前置能力增量**（保护性止损、两腿互斥、裸仓兜底、异常处置），不改变 AC-1..AC-6 的 PASS 结论，也**不**把 AC-7 或其子项标 PASS。真实执行开关默认关闭，不授权真实使用；AC-5/AC-6 通过不等于可上线。
- **第 28 轮进度**：**1 / 6 = 16.7%**；R28-5 PASS（含 S2 后续项），其余 5 项 FAIL。
- **本轮执行者评分**：**50 / 100**。交付体量与基础工程（模型/迁移/登记/API/适配器/替身/脚本/文档/大量单测）完整且多处长处成立，但核心安全语义存在系统性问题：部分平仓即永久 disarm 保护、REARM 无法恢复、TRIGGERED 零持仓不入账、并发挂腿可重复下单、兜底前不撤保护腿、残余量未撤可超卖、UNKNOWN 被“查不到即未创建”、自动兜底 FAILED 后 REARM 永久卡死、跨语言“全链路”由两套语义不一致的假件替代；同时送审 Java 证据在**未提交工作树**上运行（`Nothing to compile`、`HEAD cff34e6`、日志结束早于源码提交），报告仍写 `PIR-Checks` 全 PASS。工程交付可给基础分，但关键必达项与证据可信度不达标，扣分从重。
- **总体判断**：本轮交付的是一套**尚未达到可安全使用门槛**的保护/兜底能力原型。静态阅读 + 4 个只读审计子代理 + A 逐条核对源码与行号后，确认 11 项 S1 阻断缺陷及若干 S2 项（§四）。既有 AC-1..AC-6 未被本轮改动破坏（回归日志显示 Python 全量 1330 passed / 3 skipped、Java 日志 1576 tests 0 failures，但见 F-62 的证据时效限制），**结论 CHANGES_REQUESTED**；不得把本轮成果描述为“保护能力已可用/已验收”。本轮未触及真实凭据、真实交易所/测试网、真实资金。

## 一、已检查的任务包与证据

- 任务包：`pir/2026-12-13-001-crypto-trade-lifecycle/iterations/028/`；派工 `repair-prompt.md`（PIR-Iteration 28，R28-1..R28-6），实施报告 `implementation-report.md`（COMPLETED，顶部 `PIR-Checks` 全 PASS），证据目录 `evidence/`（11 个文件，见下）。
- 方案与目标：用户 2026-12-22 选择 C → 第 28 轮补齐 AC-7 四项前置能力并准备 AC-7 验收（清单、离线脚本、设计/API 文档），**不解锁真实交易授权**。
- 提交链核对：`8cf522a`（第 27 轮评审）→ `cff34e6`（第 28 轮派工，2026-12-22 20:0x）→ `85ee23d`（源码，22:19:56 +0800，51 files）→ `0cad10f`（报告+证据+state，22:27:10 +0800）；`git merge-base --is-ancestor 85ee23d HEAD` 成立；工作区在本评审开始时仅 A 自己的 `state.yaml` 头部 2 行未提交；远端分支 `features/261213-trend-smc-full-chain` 已推到 `0cad10f`。
- 证据文件（`iterations/028/evidence/`）：`r28-0-ccxt-trigger-order-source.txt`（CCXT `deepcoin.js` 原文 e6fea731 节选）、`r28-main-java-focused.txt`、`r28-main-java-full.txt`、`r28-main-python-unit.txt`、`r28-main-python-integration.txt`、`r28-main-python-full.txt`、`r28-main-web-tsc.txt`、`r28-main-web-node-test.txt`、`r28-main-web-build.txt`、`r28-main-ac7-script-selftest.txt`、`r28-main-ac7-script-selftest-rerun.txt`。
- B 自报与 A 核对的关键数：
  - Java focused：472 tests、0 failures、0 errors、0 skipped，BUILD SUCCESS，03:25 min（日志头注明 `HEAD cff34e6 + uncommitted r28 changes`、`cmd: ... -Dtest='<28 classes>'`，见 F-62）。
  - Java full：1576 tests、0 failures、0 errors、0 skipped，BUILD SUCCESS，36:14 min，finished 2026-12-22T22:18:18+08:00（早于源码提交 22:19:56；日志头注明未提交工作树，见 F-62）。
  - Python：unit 97 passed；integration 21 passed；full 1330 passed、3 skipped（3 个 skip 与第 26 轮相同）。
  - Web：tsc EXIT=0；node test 465 / 464 pass / 1 skip；build 成功。
  - AC-7 脚本：`--plan`、`--rehearsal`、`--verify` 样例 18/18、损坏样例被拒（14 通过 4 失败）；`--preflight` 干净环境 3 通过 6 失败（缺失真实环境项按设计失败）。
- 时间核对：B 开工 2026-12-22 20:17:55 +0800，结束 22:24:20 +0800，有效约 126 分钟；派工基线 90–240 分钟，B 开工修正 150–300（原因：20 轮 CCXT 触发单证据缺失需重核、Python 无平仓单能力需 Java 内部接口、账务内核抽取、Java 全量 36 分钟串行），上界 300 未超过 A 上界 2 倍 480，未触发中断；实际低于修正下界。时间记录本身完整。
- 评审方式与限制：A 本机**无可用 Docker**（`docker` 不在 PATH，WSL Ubuntu 的 vhdx 缺失），无法自行启动 PostgreSQL/Testcontainers/Maven 复跑；本轮以**静态源码复核 + 对 B 归档原始日志/断言的交叉核对 + 4 个只读子代理独立审计**为主，未将 B 日志当作 A 的运行证据；未验证任何真实交易所/测试网/凭据/资金。A 在 Python venv 内只重跑了 `tests/test_deepcoin_trigger_adapter.py` 等纯替身单测（pass），不触及数据库。

## 二、本轮必达项与批次进度

| 范围 | 必达项及批次 AC | 结果 | 证据或待验证条件 |
|---|---|---|---|
| 本轮 | R28-1 保护域模型与 Java 接入（真实开仓登记 + 只读 API） | **FAIL** | 迁移 V71 四表/约束/索引、`PositionPlanService` 同事务登记（L223/L410/L472-477/L481）、幂等、只读 API 鉴权与归属均静态成立并有 7 项真实 PG 测试；但 R28-1.2 方向校验对非 `LONG/SHORT` 的 `side` fail-open（F-60）、R28-1.3 与平仓路径相容性被破坏——任意部分平仓也置 `cancel_requested_at` 导致剩余持仓保护被永久撤销且裸仓告警被静默（F-44/F-45）、R28-1.4 `allowedActions` 与 POST 语义矛盾（F-58） |
| 本轮 | R28-2 Deepcoin 触发单适配 + 本地替身 | **FAIL** | 适配器五个触发单操作 + HMAC/字段映射/`clOrdId` 幂等、替身触发语义与单测（97 passed）已交；但 UNKNOWN 核对在挂单/历史列表为空（或没有可匹配回显）时直接进入 `_resolve_unknown_not_created`（F-51），把“查不到”当“未创建”，置 REJECTED 并允许人工 REARM 开新代次，违反 R28-2.2「接口不可用或查不到 → 保持 UNKNOWN 并升级 MANUAL_REVIEW，绝不自动重复挂单」的严格口径；此外 `contracts`/`ctVal` 缺失路径与设计文档描述不一致（F-60） |
| 本轮 | R28-3 保护执行器（两腿互斥 + 保护成交入账 + Python 集成） | **FAIL** | 两腿先 STOP 后 TP、成交入账抽取 `_book_perp_fill_locked`、`fills` 去重、Decimal 等静态核对成立；但：零持仓分支永不处理 TRIGGERED 腿导致成交可永不入账/保护永不终态（F-46）；并发挂腿可产生两代重复触发单（F-47）；已触发腿的剩余挂单不撤（F-49）；MARK_RESOLVED 与终态清理不管 TRIGGERED/UNKNOWN 腿（F-53）；“全链路”集成测试为 SQL 播种 + Python 假 Java（F-54） |
| 本轮 | R28-4 裸仓检测、兜底与异常处置 | **FAIL** | 重试/退避/事件/动作表/REST 幂等/`ALERT_ONLY` 基础存在且有测试；但自动兜底前不先撤仍 OPEN 的保护腿（F-48）；任意在途平仓单被当全平复用（F-50）；auto-fallback 固定幂等键且 FAILED 后永不复位，REARM 后再耗尽永久卡 FALLBACK_CLOSE（F-52）；REARM 不清 `cancel_requested_at`（F-45）；FULL_CLOSE 的 Java 响应语义与 Python 假件不一致（F-54） |
| 本轮 | R28-5 AC-7 验收准备（脚本/清单/设计/API 文档） | **PASS** | 清单、`ac7_acceptance_check.py`（--plan/--preflight/--verify/--rehearsal）、脱敏样例证据、保护设计与 API 文档均已交付并有自测日志；`--verify` 对损坏样例正确拒绝。遗留 S2：`--preflight` 的 `network.none`、`write_path.disarmed_by_design` 为常量自证（F-57）；设计与 API 文档个别字段与实现不一致（F-58/F-60）。不阻断 AC-7 离线准备，但须在下一轮一并修正 |
| 本轮 | R28-6 回归、证据、报告格式 | **FAIL** | 报告格式/时间/文件清单基本齐全，日志计数与自报一致；但全部 Java 证据在**未提交工作树**运行（focused 21:26–21:29 / full 21:42–22:18，HEAD `cff34e6 + uncommitted`，日志含 `Nothing to compile`，源码提交 22:19:56、报告 22:27:10），`-Dtest` 仍为占位 `<28 classes>`（实际 27 类），报告却写“对最终源码 85ee23d 串行执行”、PIR-Checks 全 PASS；另有测试统计/断言与覆盖缺口（F-62、F-63） |
| 批次 | AC-1..AC-6 / AC-7 | AC-1..AC-6 **PASS**；AC-7 **UNVERIFIED** | AC-1..AC-6 保持第 27 轮结论；本轮不改 AC。AC-7 仍未授权真实环境；本轮不把它或子项标 PASS。整体 **6 / 7** |

## 三、阶段进度与执行质量

| 口径 | 上次 → 本次 | 证据与剩余条件 |
|---|---|---|
| 本轮耗时 | 实际 20:17:55–22:24:20 +0800，约 126 分钟；A 评审 22:33–23:35 +0800 约 60 分钟 | 报告计时完整；低于 B 修正下界 150 分钟（不扣分）；无超时检查点需要 |
| 本轮通过 / 必达项 | 第 27 轮 2/2 → 第 28 轮 **1/6 = 16.7%** | R28-5 PASS；R28-1/R28-2/R28-3/R28-4/R28-6 FAIL，主因是 11 项 S1 生产/契约缺陷与证据时效问题 |
| 相关步骤退出条件 | 新增 P1 范围（AC-7 前置）仍在实施中，尚无一项达到“可安全使用”退出条件 | 保护生命周期、两腿互斥/残余量、兜底/UNKNOWN/人工处置需返修并补证 |
| 批次整项通过 | 6/7（85.7%）→ **6/7**（P0 4/4，P1 2/3） | 本轮为 AC-7 前置增量，不改 AC；返修完成后按计划评 AC-7 离线准备与真实环境条件 |
| 执行者评分 | 上次 98 → **50 / 100** | 基础工程与体量 +；核心安全语义多项 S1（详见 §四）、证据时效/报告口径不实 −；未将 S2 全部计入扣分 |

## 四、发现的问题

> 编号从 F-44 起（上一批最后为 F-43）。S1 = 阻断，必须修复并有测试证据；S2 = 重要、须在本批内或明确后置前修正，不单独阻断。所有 S1 均有具体源码位置与静态可复现链路；因本机无 Docker，A 未动态复现，以下以代码路径与对照 B 自报测试（测试未覆盖这些场景）为据。

### S1 阻断

#### F-44 任意平仓（含部分平仓/减仓）失败地置 `cancel_requested_at`，剩余持仓保护被撤销且裸仓告警被静默

- 位置：`PaperPositionService.java:217–238`（`markProtectionCancelRequested(position)` 在**每个**平仓单创建后无条件调用，不区分 `fullClose`）；消费侧 `protection.py:3959–3968`（`cancel_requested_at` 非空 → `_cancel_all_live_legs`）、`:3796–3798`（`_update_naked` 见 `cancel_requested_at` 非空直接清裸仓状态，不告警）。
- 场景：REAL 任务有 1 BTC 持仓 + STOP/TP 两腿，用户/反向信号只平 0.2（或分批平仓、甚至一次 0.2 的“轻微减仓”）。平仓单创建即令整任务保护 `cancel_requested_at=now`；执行器下一轮撤掉全部保护腿（或撤不掉也停止挂新腿、`_attach_missing_legs:2650` 直接 return）；剩余 0.8 仓位从此**没有任何保护**，`_update_naked` 又因闩锁把裸仓状态清掉，没有告警、没有事件表明“保护已失效”，状态最终可能停在 MANUAL_REVIEW/CLOSED 之类与真实脱节的状态。这违反 R28-1.3「停用（不并平仓）后既有持仓的保护仍须有效」与 R28-3.6「任何路径使该任务真实持仓归零 → 撤销两腿并收敛终态」的隐含前提——只有归零才应撤保护；也违反 R28-4.1 裸仓必须持续告警。
- 建议/关闭条件：保护撤销只能由“任务真实持仓即将归零/已归零”的路径触发；部分平仓后必须保持/恢复剩余仓位的保护（或至少显式置裸仓 + 告警 + 可恢复，不允许静默失效）。新增测试：部分平仓后剩余仓位仍被保护腿覆盖且数量正确（或按设计重挂），全平后两腿撤销并 CLOSED；裸仓告警不被闩锁静默。

#### F-45 REARM 不清 `cancel_requested_at`（及旧兜底引用）→ 人工恢复在双重入口都不可用

- 位置：`PositionProtectionActionExecutor.java:151–186`（`applyRearm` 只重置 status/cancel? 不写 `cancelRequestedAt` 为 null，不清旧 `fallbackOrderId`/旧 fallback action/retry 之外字段）；消费侧 `protection.py:2650`、`:2850`（`cancel_requested_at` 非空拒绝挂腿/resize）、`:3959–3968`（每轮再撤腿）、`:3796–3798`（清裸仓）。
- 场景：保护因外部撤腿/重试耗尽/UNKNOWN 进入 MANUAL_REVIEW，用户 POST `REARM` 返回 200；执行器 `_attach_missing_legs` 到 L2650 因 `cancel_requested_at` 非空直接 `return`，永不挂新腿；而该字段可能来自 F-44 的部分平仓或 F-52 的旧兜底流程。R28-4.4 要求 REARM「清零重试、重置 next_retry_at=now，执行器用新代次 client_order_id 重新挂保护」——实际永远不再挂。裸仓告警同时被静默。
- 关闭条件：REARM 在合法状态下彻底解除“撤腿闩锁”并让执行器用**新代次** clOrdId 重挂（旧腿保留审计、不重发）；非法状态仍 409/422；新增集成测试覆盖“平仓/兜底标记后 → MANUAL_REVIEW → REARM → 新代次 ATTACHED”（双入口 REST 与调度各一次）。

#### F-46 零持仓分支永不处理 `TRIGGERED` 腿 → 成交可能永不入账、保护永不终态

- 位置：`protection.py:3980–3984`（`pos_qty <= 0` 先 `_handle_zero_position` 后 **return**，不再调用 `_monitor_legs`）；`_handle_zero_position:3708–3766` 只处理 PENDING（本地取消）与 OPEN（撤腿），`blockers` 包含 `TRIGGERED`（L3761）→ `_clear_naked` 后 return；`_transition_closed` 永不执行。
- 场景：保护腿（STOP 或 TP）触发成交后，本地持仓归零；下一轮 `pos_qty<=0` 直接进入零持仓分支，`TRIGGERED` 腿既不入账（`_monitor_legs:3034–3039` 的 fills 收集不执行），也不满足 CLOSED 条件，保护卡在 ATTACHED/FALLBACK_CLOSE + TRIGGERED 腿。手册/文档宣称的「成交入账→持仓归零→CLOSED」在自然路径不可达，除非外部另有代付结算。R28-3.5/3.7① 核心验收。
- 关闭条件：零持仓时也必须对 TRIGGERED/已成交腿执行成交查询与入账，随后正常终态；补“保护腿触发并成交 → 跑一轮 → fills/positions/accounts/allocations/orders 更新 + protection CLOSED”的集成测试，禁止依赖人工改库。

#### F-47 并发挂腿可产生重复代次并各发一张触发单

- 位置：`protection.py:2647–2679`（`plan_leg_attachment`、`attempt_no`/`clOrdId` 在锁外计算）；`2700–2719` 锁内只检查保护 status ∈ ATTACHING/RETRY_WAIT 与 `cancel_requested_at`，按 `MAX(attempt_no)` 把 attempt 顺延后插入新 PENDING 腿；`2766` 在锁外 `_submit_leg` 发 HTTP。
- 场景：两个扫描（两个 worker 或重入/重启重叠）同时看到“无腿”并各自 `CREATE_NEW`。第一个进入锁插入 attempt 1 PENDING 并提交、退出锁准备发单；第二个随后进入锁，保护仍 ATTACHING，`MAX=1` → 插入 attempt 2（新 `clOrdId`）并提交、退出锁发单。交易所因此收到**两张同方向同触发的 STOP（或 TP）单**。唯一键/幂等只对同一 `clientOrderId` 有效，不同 attempt 无效。R28-3.3/3.4 要求重复轮询/共存不重复下腿。
- 关闭条件：锁内除了保护状态，还要以“该腿是否已有在同一生命周期有效的腿/在途代次”判定为 SKIP 或等待，不得重复创建；或把“选代次+插腿+发单入队/状态转换”合成同一串行化临界区并防止两个 worker 同时提交。补真实双连接/双线程并发测试：同一保护两路同时扫描 → 交易所替身每腿至多 1 张触发单、1 条腿记录、无重复 `clOrdId`。

#### F-48 自动 FULL_CLOSE 兜底前不先撤仍存活的保护腿 → 超卖/反向开仓

- 位置：`protection.py:3200–3255`（`_handle_retry_exhausted` 建 action 并切 FALLBACK_CLOSE，不调用 `_cancel_all_live_legs`）；`3960–3968` 只有 `cancel_requested_at` 非空才撤全部活腿；纯单腿失败（例如 STOP 被拒、TP 仍 OPEN）时并无该标记；`_monitor_legs:3122–3158` 仅在其他腿已成交时才撤兄弟腿。
- 场景：重试耗尽自动市价全平（FULL_CLOSE）开始执行时，若 TP 仍 OPEN，平仓单市价卖出全部仓位；随后 TP 触发再卖一次 → 净超卖/反向开仓。R28-3.3 两腿互斥、R28-4.3 兜底安全。
- 关闭条件：进入自动兜底前先确保所有活腿撤销并确认终态（或至少把仍在途腿纳入处置并禁止其成交导致超卖）；补测试：TP 仍 OPEN 时触发 FULL_CLOSE → 替身确认 TP 在平仓成交前已撤/或平仓量扣减；最终持仓 = 0、无反向仓、无超卖成交。

#### F-49 已触发腿的剩余未成交挂单不撤，部分成交后可继续成交造成超卖

- 位置：`protection.py:3031–3039`（TRIGGERED 只查成交，不撤剩余量）；`3120–3158`（成交后只撤“非 triggered”兄弟腿，不撤已触发腿自身残余）；`_book_collected_fills:2929–3003`。
- 场景：TP 市价单部分成交（比如 0.6/1.0），系统把该腿标 TRIGGERED，随后撤掉 STOP；TP 剩余 0.4 的市价单仍挂在交易所。之后本地持仓已按 0.6 入账但残余 0.4 继续成交（或外部平仓后成交）→ 总平仓量 > 原持仓，产生反向仓位/超卖，只能事后发现。R28-3.3「任一腿成交 → 必须撤销另一腿」「两腿都成交时校验总平仓量不超过该任务持仓量，超卖必须显式异常/人工」。
- 关闭条件：任一腿出现任意成交（含部分）后，必须撤销该腿剩余未成交委托（市价单残留）并在入账前/后做总平仓量不超过持仓量的校验与显式人工处置；补测试：模拟部分成交两笔、残留单再成交 → 本地账本/交易所替身均不得超卖，或超卖必须被显式拒绝/人工告警并有事件。

#### F-50 自动兜底复用任意在途平仓单，不校验数量/是否覆盖全仓 → 未全平却已 APPLIED/FALLBACK_CLOSE

- 位置：`PositionProtectionCloseSupport.java:102–127`（`findInFlightCloseOrder` 匹配本任务任意未终态平仓委托，不验数量≥剩余持仓/是否已成交部分）；`PositionProtectionActionExecutor.java:267–291` 把 EXISTING_CLOSE 作为成功返回；`protection.py:3328–3392`（`applied=true` → action APPLIED、写 `fallback_submitted`、置 `fallback_order_id`）；`:3489–3557`（`_monitor_fallback` 仅等 intent 终态/超时告警）。
- 场景：任务本来就有挂着的部分平仓单（例如 0.2/1.0 的减仓限价/市价单），自动兜底调用 FALLBACK_CLOSE 时 Java 返回 EXISTING_CLOSE，Python 记为 APPLIED/已提交；这个单只平 0.2 就成交/撤销，剩余 0.8 仍在裸奔，保护却停在 FALLBACK_CLOSE，既不再派发也不强制全平（只可能在超时后 naked_alert）。R28-4.3「立即全平该任务真实持仓…必须幂等…走既有真实平仓链路」。
- 关闭条件：兜底必须把“覆盖该任务剩余全部持仓”的平仓单视为成功；已有部分平仓单不能作为兜底完成，也不能被复用/关闭，应在其终态后再下全平（幂等键与在途判定配合）。补真实 Java（或真实契约替身）测试：存在部分平仓单时 FALLBACK_CLOSE → 最终下全平单并持仓归零；重复调用不产生第二张全平单。

#### F-51 UNKNOWN 腿在挂单/历史列表为空（或列表中无可匹配 `clOrdId`）时被当作“确定未创建”，REARM 可重发 -> 双触发单风险

- 位置：`protection.py:1823–1869`（`pending`/`history` 均成功返回但未匹配；仅当“列表非空且所有行都没有 `clOrdId`”才 ambiguous；**空列表** → ambiguous=False → `_resolve_unknown_not_created`）；`1584–1641` 置腿 REJECTED、保护 MANUAL_REVIEW，注明 `UNKNOWN_RESOLVED_NOT_CREATED`、REARM required。
- 场景：创建触发单请求超时（例如交易所其实已受理，但响应丢），随后的列表查询因分页窗口、索引延迟、参数/过滤不匹配、或交易所不返回新单而为空 → 系统把腿当“确定未创建”并允许 REARM → 用新代次 `clOrdId` 再下一张，原单可能仍在交易所挂单 → 双触发单。直接违反 R28-2.2 的原文要求「接口不可用或**查不到** → 保持 `UNKNOWN` 并升级 `MANUAL_REVIEW`/告警，绝不自动重复挂单；只有证据证明前次未创建/已撤销且经人工 REARM 才开新代次」。
- 关闭条件：空列表/无匹配不得推断未创建；只有在交易所给出**明确否定证据**（如可查证的订单不存在/已撤销且覆盖全部时间窗、或请求方有确定的失败响应/业务错误码）时才可收敛，否则保持 UNKNOWN + 告警 + 不允许自动重发（人工 REARM 亦须遵守“只有证实旧单无效”）；补单测覆盖空列表、`clOrdId` 不回显、分页越界等。

#### F-52 auto-fallback 单一幂等键 + FAILED 后永不复位 → REARM 后再次耗尽永久卡 FALLBACK_CLOSE

- 位置：`protection.py:3201–3236`（`AUTO_FALLBACK_KEY="auto-fallback"`，`ON CONFLICT (protection_id, action, idempotency_key) DO NOTHING` 后回查旧行，不检查旧行状态）；`3259–3265`/`3281–3282`（`_dispatch_fallback_action` 只在 protection=FALLBACK_CLOSE 且唯一 action 行 PENDING 时才派发）；`3394–3442`（Java 拒绝 → action FAILED、保护 MANUAL_REVIEW）；`_handle_retry_exhausted` 只插 `ON CONFLICT DO NOTHING`。
- 场景：第一次自动兜底被 Java 拒（如 `FALLBACK_IN_FLIGHT`/短暂 4xx/风控临时拒绝）→ 唯一 action 行 FAILED、保护 MANUAL_REVIEW。人工 REARM 后重试再耗尽 → `ON CONFLICT DO NOTHING` 命中旧 FAILED 行 → 保护 FALLBACK_CLOSE 但 `_dispatch_fallback_action` 见 action 非 PENDING 直接 return，**永远不再派发**（无失败事件、无超时后人工处置提示之外的动作）。R28-4.3「平仓失败/未知 → MANUAL_REVIEW，不无限反复下单」不是“永久失效”；R28-4.4 要求 REARM 后可恢复。
- 关闭条件：每次兜底周期使用可区分的幂等键（或 REARM 时显式重置旧动作/生成新周期）且保留同周期重复调用幂等；补测试：FAILED → REARM → 再耗尽 → 能再次派发并成功；同周期重复不产生第二张平仓单。

#### F-53 `MARK_RESOLVED` / 终态清理不校验腿状态，`TRIGGERED`/`UNKNOWN` 腿残留 → 交易所活单被本地 CLOSED 掩盖

- 位置：`PositionProtectionActionExecutor.java:220–258`（`applyMarkResolved` 只验 pos>0 拒绝，未检查任何腿是否处于 TRIGGERED/UNKNOWN/OPEN 等，直接 CLOSED + `cancelRequestedAt=now`）；`protection.py:2307–2338`（`_cleanup_terminal_legs` 只处理 PENDING/OPEN）；`3652` 起的 `_transition_closed` 不检查腿。
- 场景：STOP 触发后 `TRIGGERED`（成交还没被拉取）且用户/系统把持仓平到 0 → 此时 `MARK_RESOLVED` 通过 → 保护 CLOSED；但交易所 TRIGGERED 单可能仍有残余量成交，且 `TRIGGERED` 腿不入账/不清理（见 F-46）。R28-4.4 说“MARK_RESOLVED 仅在真实持仓=0 时允许”，但并不意味着可以跳过腿终态；否则 CLOSED 是假收敛。
- 关闭条件：MARK_RESOLVED/自动 CLOSED 前必须核对并收敛全部腿（无 OPEN/PENDING/UNKNOWN/TRIGGERED/CANCEL_* 在途），或显式进入需要人工的异常态并告警；补测试：TRIGGERED/UNKNOWN 腿存在时 MARK_RESOLVED 被拒/不自动 CLOSED；终态清理覆盖所有非终态。

#### F-54 跨语言“全链路”由两套语义不一致的假 Java 替代，且 Python 错误路径与真实 Java 响应冲突（AC-7 前置核心接缝未验）

- 位置：`test_protection_integration.py`（SQL 直接播种任务/计划/订单/保护，`FakeProtectionActionHandler`/假 HTTP 替身返回自拟 JSON；无真实 Java 进程/PG 共用）；`test_protection_executor_unit.py:262–281`、`test_protection_integration.py:467–552`（`NO_POSITION` 被假件映射为 `applied=false` + `MANUAL_REVIEW`）；真实 Java `PositionProtectionActionExecutor.java:267–291` 对无持仓的 FALLBACK_CLOSE 返回 `applied=true, code=NO_POSITION, STATUS 不变`；`protection.py:3328–3392` 对 `applied=true` 一律 APPLIED/写 fallback_submitted，且 `_monitor_fallback` 只在 intent 终态或超时告警；`:3616–3640` 为零持仓 FALLBACK_CLOSE 发 `fallback_filled`（没有真实兜底成交也可发）。
- 场景/后果：R28-4.3 要求兜底“通过既有市价全平…走现有真实提交器/账本/风控/归因/对账/幂等”。真实 Java 返回 `NO_POSITION` 时 Python 假件的处理分支与真实实现相反：若 Python 本地仍认为持仓>0（视图不一致、部分平仓残留等），下一轮继续 FALLBACK_CLOSE 但 action 已 APPLIED → 不再派发、直到超时才 naked_alert，期间裸仓；若 pos=0 则可能发无对应成交的 `fallback_filled` 事件。整套“全链路”测试并没有验证真实 Java 的鉴权、DTO、状态机与幂等键行为，不能作为 R28-4 的闭环验收证据。报告 §一却称“真实全链路”。
- 关闭条件：用真实 Java + 真实 PostgreSQL 跑至少一条跨语言端到端（可用隔离库/Testcontainers，Python 执行器以 HTTP 调真实 Spring 的内部接口；不需真实交易所），或至少在可控集成测试中让 Python 直接对准运行中的真实 `PositionProtectionActionExecutor`；统一 NO_POSITION/EXISTING_CLOSE/APPLIED/FAILED 的契约并写进 API 文档；补充：真实 Java 返回 NO_POSITION 时 Python 不得 APPLIED/不得发 fallback_filled；`EXISTING_CLOSE` 非覆盖全仓时 Python 不得算成功（配合 F-50）。

### S2 重要（须在本轮或返修中一并处理）

- **F-55 双份 `fallback_submitted`/`fallback_failed` 审计事件**：Java `PositionProtectionActionExecutor.java:376–377/475–476` 与 Python `protection.py:3377–3390/3429–3441` 各写一次同名事件，查询/审计出现重复。建议只由一侧（建议 Java 领域事件 + Python 记录其本地动作结果，事件名区分）落 `protection_events`。
- **F-56 内部接口所有非 200 一律 `unavailable` 无限退避**：`admission_api.py:206–213` 不区分 4xx（鉴权错误/路径错误/契约错误）与 5xx/超时；401 配置错会永远退避并只记 warning，没有 FAILED 终态/告警升级。建议 4xx 永久错误显式置失败并告警，指数退避只用于可恢复错误。
- **F-57 `--preflight` 自证式通过**：`scripts/e2e/ac7_acceptance_check.py:314–318` 将 `network.none` 硬编码 True、`write_path.disarmed_by_design` 恒真，未实际检查配置/环境。建议从实际配置读取（真实开关/网络开关/token 是否为空/凭据存在与否）并保持不打印秘密。
- **F-58 `allowedActions` 与调用结果不一致**：`TradeTaskQueryService.java:178–180` 计算 `REARM` 时未考虑 `hasInFlightFallback`；在途自动兜底时 GET 宣称可 REARM，POST 却 409 `FALLBACK_IN_FLIGHT`。建议查询与动作执行共用同一规则函数并补 API 测试。
- **F-59 武装真实执行即同时开启保护轮询与自动全平，无独立保护开关**：`main.py:105–129/240–245` 保护执行器随真实执行主开关启用；运营上无法“只观察不自动兜底”。建议提供独立保护扫描/自动兜底开关并写进文档（默认关闭自动兜底由用户显式开启）。
- **F-60 方向校验 fail-open 与 `contracts` 缺失行为文档不一致**：`PositionProtectionRegistrar.java:210–212` 非 `SHORT` 即按 `LONG`（`side=null/foo/SELL` 均被当 LONG）；设计文档称 `contracts` 缺失/非法会抛异常但代码未校验 `contracts`（`PositionProtectionRegistrar.java:125–131/152`、设计 §5）。建议严格白名单（LONG/SHORT，必要时显式映射 BUY/SELL 并核对一致）并对 `contracts` 缺失给明确拒绝/人工诊断。
- **F-61 审计历史级联删除与执行器过宽权限**：`V71__position_protection.sql:12–14/99/113` 中 `trade_task_id/entry_order_id` 与事件/动作随保护/订单/任务 `ON DELETE CASCADE`，删除订单或任务会静默删掉全部安全审计；`create_runtime_executor_role.sql:53–55` 给执行器四表 `DELETE`、事件表 `UPDATE` 超出运行所需。建议明确审计留存策略（归档/软删/限制硬删）并收紧为事件 append-only、动作/保护按需最小权限。
- **F-62 报告/证据口径不实（R28-6）**：见 §二 R28-6；具体：证据在未提交树运行（日志头 `HEAD cff34e6 + uncommitted`，`Nothing to compile`，full 结束 22:18:18 < 源码提交 22:19:56），并非报告 §七所称“最终源码 85ee23d 对应工作区执行”；`-Dtest='<28 classes>'` 是占位，实际 27 类（2 新 + 25 回归）；报告写“26 个回归类”与“28 类”自相矛盾；这些属于证据可复现性问题。要求：在**提交后的干净工作树**重跑 Java 定向与全量（及受影响 Python 集成）并以 `git status --porcelain` 为空 + `git rev-parse HEAD` 记录起止，证据文件写实际命令与 SHA；报告 `PIR-Checks` 与结论按实际更新。
- **F-63 测试覆盖/断言弱于报告宣称**：`test_protection_integration.py:878–898` 超卖断言只在注释，没有断言 `fills` 实际条数/总量；重启/与提交器共存用例是单线程顺序执行或新连接（`test_protection_integration.py:262–306/467–552`），非并发；`PositionProtectionRegistrationIntegrationTest.java:322–338` 的“同事务原子性”只测落库前校验拒绝，没有真实 DB 失败回滚；均不能支撑“已证明不超卖/无重复/原子回滚”的结论，请补断言与真实并发用例。
- **F-64 模块头注释过时**：`protection.py:13–14` 写“未武装时仅做只读查询与本地状态维护”，与实现（武装时触发单、兜底等）相反，建议同步注释。
- **F-65 文档/证据表述**：报告 §三称触发单“字段集合恰为 CCXT 契约”，实际 `deepcoin.py:497–509` 额外发送 `clOrdId`（可接受，但表述应统一为“CCXT 字段 + 派工新增 clOrdId（真实交易所是否接受未验证）”）；设计/API 文档中 `contracts` 等字段与实际实现核对后统一。

> 本轮无关闭的上一轮 F 项（上一批 F-41/F-42 已于第 27 轮关闭）；以上 F-44..F-54 为新增 S1，F-55..F-65 为新增 S2。

## 五、建议（返修顺序）

1. 优先修 F-44/F-45/F-46/F-53/F-49：这些是保护生命周期主路径，修不完其余兜底都无意义；先为每个场景写失败测试再改生产代码。
2. 再修 F-47/F-48/F-50/F-52：并发与兜底安全；把兜底做成“先撤全部活腿→在全仓平仓在途下追单→归零才 CLOSED”，并把自动兜底周期幂等键改为可重入。
3. 修 F-51 的 UNKNOWN 证据口径（宁停不猜）；同步收窄 REARM 的合法条件。
4. 建立真实跨语言接缝测试（F-54）：真实 Java + 真实 PG + Python 执行器 HTTP，至少覆盖 FALLBACK_CLOSE 的 NO_POSITION/EXISTING_CLOSE/成功/拒绝/UNKNOWN；否则 AC-7 前置验收只能判 PARTIAL。
5. 在提交后的干净树重跑并重出证据（F-62），同步修 F-63 断言；最后统一文档（F-55..F-61、F-64、F-65）。

## 六、核验限制

- 本机无 Docker（`docker` CLI 不在 PATH；WSL Ubuntu vhdx 缺失），A **未自行复跑** Maven/Testcontainers/Python 集成/Web；以上结论来自静态源码审计（含逐条 read 复核）与对 B 日志、报告、测试断言的交叉核对；未做运行时复现，个别 S1 的触发概率取决于并发时序，但代码路径明确存在。
- 未验证任何真实交易所/测试网/真实凭据/真实资金；AC-7 保持 UNVERIFIED。本轮不授权真实使用。
- 4 个只读审计子代理提供了问题线索；结论中引用的每条代码行号均由 A 亲自 read 核对后写入；未把子代理报告直接当作最终结论。

## 七、后台任务与子代理

| 编号 | 类型 | 目的及写入范围 | 启动时间 | 结果核对 |
|---|---|---|---|---|
| T-01 | 子代理 `java-audit`（只读） | 审计 Java 保护域/动作/兜底/锁务；不改文件 | 2026-12-22 约 22:35（+0800） | 已回收；其 S1 线索（F-44/45/46/48/50/52、S2 F-56..F-61）经 A 逐条读源码核实后采用 |
| T-02 | 子代理 `seam-docs`（只读） | 审计跨语言契约/文档/AC-7 脚本/证据；不改文件 | 约 22:35 | 已回收；F-51/F-54/F-55/F-57/F-58 等经 A 复核采用 |
| T-03 | 子代理 `tests-audit`（只读） | 审计测试覆盖、断言行、证据可复现性；不改文件 | 约 22:35 | 已回收；F-62/F-63 及 F-51/F-54 的测试线索经 A 复核采用 |
| T-04 | 子代理 `python-audit`（只读） | 审计 Python 保护执行器/并发/状态机；不改文件 | 约 22:35 | 已回收；F-46/F-47/F-49/F-51 等经 A 复核采用 |

- 评审期间后台任务/子代理均只读且均已结束，无写到工作区的未回收任务；`PIR-Inflight: []`。

## 八、下一步行动

- 结论 `CHANGES_REQUESTED`；下一轮为 **第 29 轮**，只针对 §四 的 11 项 S1 与相关 S2/证据缺口返修，不扩大范围、不重设计已通过部分（迁移 V71 基础结构、开仓登记事务/幂等与只读 API 鉴权归属可保留）。真实凭据/真实交易所/真实资金继续禁止，AC-7 保持 UNVERIFIED。
- 已生成 `iterations/029/repair-prompt.md`；B 先拉取本评审提交再实施，修复时给失败测试/场景与最终断言行，更新实施报告并提交推送，重新交 A 独立复核。
- 本轮 A 评审文档将写入 `iterations/028/review-report.md`、`iterations/029/repair-prompt.md` 并更新 `state.yaml`；提交并推送成功后才算交接，实际 SHA 与远端核对结果见评审交接回复。
