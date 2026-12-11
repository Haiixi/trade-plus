# 方案

## ACP 规划输入

未提供 ACP 方案；根据用户请求和工作区检查制定方案。

## 目标

落实「双工作流」中工作流 B（平台产品线）的第一轮，来源是
`docs/references/requirements/2026-12-11-parallel-workstreams.md` 第 1.2 节与第 5 节第一轮。
用户可见的结果：

- 行情 K 线图在有后端区域时改用后端 `zones` 作为主要显示，并提供一个区域面板；
- 图上出现当前用户自己的策略产生的后端信号箭头，悬停可看依据；
- 可以为账户配置手续费率；
- 加密现货标的有了最小下单量与步长元数据，计划计算会用它；
- 风控状态行的并发创建不再偶发报错；
- 仓库有统一的检查入口，后端全量测试不必靠命令行传参才能跑完。

受益对象：用图表做研究并用策略订阅做模拟交易的终端用户，以及维护、评审这个平台的开发者。

## 已核验上下文

以下事实分两类标注：「核对」表示规划者亲自读代码、查库或实跑确认；「探索」表示来自只读探索报告、带文件行号但未逐条复核。

1. 需求来源：并行工作流文档第 1.2 节列出 A02、A08、A09、A12、B10、B20、B22、B25、B26、B30–B33、B36–B39、B48 及 C、D、E、F 各组归 B 线；第 5 节第一轮为「B36–B38 图表接现有 zones API；F01/F02 CI 与连接池；A02/A08/A09/A12」。（核对）
2. 后端区域接口：`GET /api/v1/zones` 支持 `instrumentId`、`interval`、`status`（单值）、`direction`、`zoneType`、`page`（默认 0）、`size`（默认 100，夹在 1 到 200），另有 `GET /api/v1/zones/{publicId}`；`ZoneViews.Zone` 的字段全部是字符串（`publicId`、`instrumentId`、`interval`、`zoneType`、`direction`、`top`、`bottom`、`anchorTime`、`confirmedAt`、`status`、`source`、`strength`、`meta`、`anchorIndex`、`confirmIndex`、`expiresAt`、`invalidatedAt`、`createdAt`、`updatedAt`）。（核对 `ZoneController.java:17-40`、`ZoneService.java:65-66`、`ZoneViews.java:12-35`）
3. 区域的唯一写入方是 Python `strategy_runner`，而且只有该标的与周期存在活跃策略时才计算并落库。本机 `zones` 表当前 0 行，`signals` 表 0 行，唯一活跃订阅是 `BINANCE:SWAP:BTC-USDT` 的日线。（探索加查库核对）
4. 本地 SMC 图表对象来自图表脚本 `smc_structure.py`，后端区域来自 `analysis/smc_core.py`，两者不是同一算法。本地对象类别见 `OBJECT_GROUPS`：swing、structure、orderBlock、fvg、equal、zone、prevLevel、prevLevelPreview。（核对 `chartStudyState.ts:520-530`）
5. 信号：没有「按标的加周期查当前用户可见信号」的端点；`signals` 表没有 `public_id`；趋势加 SMC 信号 payload 含 `thesis`、`trend_state`、`zone_id`；平台策略不能被订阅，因此不产生信号。（探索）
6. 前端：`buildChartStudiesView` 产出 `ChartStudiesView`，页面在 `MarketAnalysisPage.tsx:1017` 构建、`:1772` 以 `studies` 传给 `CandleChart`；对象由单个 primitive 绘制，没有对象级悬停；L2 降级会隐藏全部标记（`CandleChart.tsx:2479`）；`apps/web/src` 目前没有调用 `/api/v1/zones`。（核对）
7. 失效口径：看涨区域收盘失效价是下沿减缓冲，看跌是上沿加缓冲；缓冲没有落库，写入方在 A 线目录。`expiresAt` 等于确认时间加有效期乘周期，月线与年线为空。（探索）
8. A09：`RiskStateService.stateOf` 与 `AccountRiskTracker.observe` 是仅有的两处「查不到就插入」，都是独立事务；`risk_states` 的主键就是账户 id；没有处理主键冲突的异常处理器。（核对两处代码）
9. A12：2026-12-08 的产品结论是模拟盘保留、不支持做空和杠杆（风控需求第 16.10 节）。当前模拟盘下单不在下单前校验卖出不超过持仓、买入不超过现金；做空计划被映射成卖出单，先标记已执行，被撮合拒绝后再回退。2026-12-11 用户决定模拟盘真正支持做空和杠杆，A12 已移出本批次，另立批次先出设计；这里的代码现状是该新批次的起点。（探索与用户决定）
10. A02：只有两处按费率计算，`PositionSizer` 默认 0.0005，`StrategyAllocationService` 固定 0.0005；成交表手续费恒为 0；没有任何费率存储。（探索）
11. A08：行情同步从未请求交易所的标的规则接口；`SignalPlanPoller` 生成计划时最小数量、步长、最小名义都传空；`SIZE_TOO_SMALL` 不存在于生产代码。（探索）
12. F01 与 F02：所有分支历史上都没有 CI 配置；测试上下文缓存默认 32 个，每个带一个 10 连接的池，超过 Testcontainers PostgreSQL 的 100 连接上限；缓存上限没有固化在仓库里。（探索）
13. Flyway 只配置了 `locations`，没有开启乱序执行；A 线保留 V55，B 线用 V56 起。（核对 `application.yml:18-20`）
14. 环境：本机用 systemd 从本工作区运行整套服务；JDK 25、Maven 3.8.7、Node 22.23.2、Python 3.12.3；Docker 可用并已缓存 Testcontainers 镜像；Chrome for Testing 位于 `/opt/chrome-testing/chrome-linux64/chrome`，不在 PATH 上；内存 15G（可用约 6G，无交换分区），磁盘剩余约 7.3G。（核对）
15. 基线：前端 lint 0 个 error、13 个 warning，`npm run build` 通过，`tests/*.test.ts` 382 项（381 通过、1 跳过）；后端本次提交涉及的 4 个测试类 68 项通过（2026-12-11 14:13）。（核对）

## 工作区与基线

- 任务根目录：当前会话目录（`.`）
- 任务 ID 和相对批次路径：`2026-12-11-001-track-b-round1`，`pir/2026-12-11-001-track-b-round1/`
- 所在仓库和原始基线版本：`/root/workspace/projects/trade-pulse`，分支 `features/261211-track-b-platform`，基线 `5eef0b7284258f4f2e90dd054814785f577da555`
- 初始未提交文件及归属：已跟踪文件无改动。未跟踪目录 `.zcode/`、`gui-test-screenshots/`、`gui-test-screenshots-r2/`、`gui-test-screenshots-r11/` 属于用户与既往会话，不是本任务的产物，不要动。
- 允许路径：`apps/web/src`、`apps/web/tests`、`tradepulse-bootstrap/src`、`runtime/python/tradepulse_runtime/execution_engine`、`runtime/python/tests/test_execution_*.py`、`scripts`、`docs`、`README.md`、本批次目录。
- 排除路径：A 线独占的 `runtime/python/tradepulse_runtime/` 下 `analysis`、`strategy_runner`、`backtest`、`chart_scripts`、`transpile`、`strategy_signals.py`、`chart_strategy_transpile.py`、`indicator_transpile.py`；`tradepulse-bootstrap/src/main/resources/platform-scripts`；`V55__instrument_tick_size.sql`；两份需求文档与 `progress-track-a.md`；`ui`；`deploy`。
- 生成的 PIR 文档（与源文件修改分开）：本目录下的 `state.yaml`、`plan.md`、`implementation-prompt.md`，以及后续的实施报告与证据。
- 流程版本：PIR 2.3.0。

## 假设与待解决问题

以下是规划者为推进而采用的默认口径，用户可以在对应轮次派工前推翻。标「阻塞对应轮次」的问题不阻塞第 1 轮。

- 假设 1（工作目录）：用户没有就「B 是否改用独立 worktree」作答，本批按 B 在主工作区规划。2026-12-11 14:10 到 14:16 有另一个会话（疑似 Codex）通过 SSH 在本工作区执行过 pytest，当时没有改动文件。
- 假设 2（B36 的默认关系）：后端有区域时后端区域为主，本地四类对象降为「本地预览」且默认隐藏；后端为空、加载中或失败时本地显示保持现状。
- 假设 3（B37 的范围）：只显示当前用户拥有的策略与策略组合的信号。
- 假设 4（失效价）：显示区域沿，看涨取下沿、看跌取上沿；精确失效价需要 A 线把缓冲写入区域元数据，列为跨线后续项。
- 决定 5（A12，口径已变更）：用户 2026-12-11 决定模拟盘真正支持做空和杠杆，推翻 2026-12-08 的现货口径结论。本批次不再包含 A12，另立批次先出设计；保证金模式、杠杆上限与强平规则在新批次的设计里确认。
- 决定 6（A02，用户 2026-12-11 确认）：每边单一费率、账户级、只用于统计估算，不改成交记账与现金；存量成交不回填。
- 决定 7（A08，用户 2026-12-11 确认）：只对加密现货检查；标的无元数据时跳过检查；沿用 `MIN_QTY` 与 `MIN_NOTIONAL`，不新增拒绝码。
- 决定 8（F01，用户 2026-12-11 确认）：只做仓库内统一脚本，不接待管流水线。
- 待解决，阻塞 A12 新批次：保证金模式、杠杆上限与强平规则。
- 待解决，阻塞收尾：本批改动的提交与推送授权。

## 范围

### 范围内

- B10 与 B36、B38：图表读后端区域、区域面板（第 1 轮）。
- B37：后端信号箭头与悬停依据，含新增信号查询接口（第 2 轮）。
- A09 与 C33：风控状态行并发创建；A02 与 E03：账户手续费率；A08 与 C31：加密现货最小下单量与步长元数据（第 3 轮）。
- F01 与 F02：统一检查脚本（仓库内 `scripts/ci.sh`）、测试上下文缓存固化、一次全量后端测试实跑（第 4 轮）。
- 仓库文档约定要求的 design、api、plan 三件套与 README 入口；`progress-track-b.md`。

### 范围外

- 托管流水线（Gitee Go、GitHub Actions）的接入。
- 模拟盘真正的做空、杠杆、保证金与强平（A12）：用户 2026-12-11 决定支持，另立批次，不在本批。
- 区域或信号的 WebSocket 推送。
- 区域接口的时间范围、多状态、游标扩展。
- A 线的全部目录，以及 `ui/`、`deploy/`。
- 探索中发现但不在第一轮清单里的问题：V49 之后同账户同标的多行持仓与单条查询不匹配、策略 runner 补算游标重启后卡住、`runtime_sandbox` 角色脚本缺授权。建议另立批次。

## 验收标准

- [ ] AC-1: 区域接口对当前标的与周期返回至少一条有效区域时，K 线图把这些区域画成价格带（锚点取 `anchorTime`，起点不早于 `confirmedAt`），本地研究层的订单块、缺口、摆动点、突破线四类对象默认不再绘制；打开本地预览后这四类以预览样式叠加，其余本地对象不受影响。通过 `apps/web/tests/marketZoneModel.test.ts` 的合并用例与 `apps/web/tests/browser/market-zones.e2e.mjs` 的后端有区域阶段验证。
- [ ] AC-2: 区域接口加载中、返回空或请求失败时，图表绘制与改动前一致，本地研究层不被隐藏或改样式；区域面板显示数据来源（加载中、后端无区域、后端不可用），失败时提供重试。通过同上单测与浏览器脚本的空数据、失败阶段验证。
- [ ] AC-3: 区域面板对每条区域显示类型、方向、状态、价格区间、锚点时间、有效期倒计时与失效价；`expiresAt` 为空显示无有效期，已过有效期显示已过期；失效价看涨取下沿、看跌取上沿。通过单测与浏览器脚本的行内文本断言验证。
- [ ] AC-4: 图上以箭头标出当前用户自己的策略与策略组合在该标的与周期产生的后端信号（买入在 K 线下方、卖出在上方）；鼠标停在信号所在 K 线时展示 thesis（趋势方向、触发结构、区域类型与状态）。通过前端单测与浏览器脚本验证。
- [ ] AC-5: `GET /api/v1/signals` 按标的、周期与可选时间范围返回当前用户拥有的策略或策略组合的信号（含 payload），不返回其他用户的信号；`limit` 上限 200；未认证返回 401。通过新增 Java API 测试验证。
- [ ] AC-6: 两个线程同时首次为同一账户取风控状态时都成功返回且不抛异常，`risk_states` 中该账户只有一行。通过 `RiskStateConcurrencyTest` 验证。
- [ ] AC-8: 可为账户设置每边手续费率（可选，0 到 1 之间，不含 1，非法值返回 400）；未设置时仓位计算沿用 0.0005；设置后仓位计算的预期盈亏与该账户资金桶的盈亏估算使用该费率。通过账户管理与仓位计算的 Java 测试验证。
- [ ] AC-9: 加密现货标的同步时把最小下单量、数量步长、最小名义金额落库（迁移号不小于 V56）；计划计算在请求未显式传参时用该元数据做数量取整与 `MIN_QTY`、`MIN_NOTIONAL` 检查；标的无元数据时行为与现状一致。通过同步服务与仓位计划服务的 Java 测试验证。
- [ ] AC-10: 在仓库根执行 `mvn -pl tradepulse-bootstrap test`（不带 `-DargLine`）可以跑完全量后端测试且无失败；测试上下文缓存上限固化在仓库内。通过该命令的退出码与汇总行验证。
- [ ] AC-11: `scripts/ci.sh` 存在，`backend`、`frontend`、`python` 三段可分别执行，任一段失败时脚本以非零退出；README 写明用法。通过分别执行三段验证。
- [ ] AC-12: `docs/references/requirements/progress-track-b.md` 记录第一轮各项状态与本批次路径；需求总文档和并行工作流文档未被修改。通过文件存在、内容与各轮结果一致、两份文档无 diff 验证。

AC-7（模拟盘现货限制显式化）已于 2026-12-11 按用户决定移出本批次：模拟盘改为真正支持做空和杠杆，另立批次。其余编号保持不变。

## 按交付优先级排定结果（多步骤新批次）

本批次采用 PIR 2.3.0 的分级交付。P0 是「图表与执行使用同一份后端数据」这条核心链路，P1 是第一轮其余必达项。

| 交付优先级 | 涉及的原方案步骤 | 可验收结果及对应批次 AC | 验证入口、输入与预期 | 依赖及拟派轮次 |
|---|---|---|---|---|
| P0 | 步骤 1 | 图表读后端区域并降级本地四类对象：AC-1；空、加载、失败时的回退与来源标注：AC-2；区域面板：AC-3 | 单测 `marketZoneModel.test.ts` 全过；浏览器脚本三阶段退出 0 且证据全为通过；`npm run build`、`npm run lint` 不退化 | 第 1 轮，无前置依赖 |
| P0 | 步骤 1 | 文档三件套与进度文件：AC-12 | 同 slug 的 design、api、plan 存在，README 有入口；`progress-track-b.md` 状态与实际一致 | 第 1 轮 |
| P0 | 步骤 2 | 信号查询接口：AC-5；信号箭头与悬停依据：AC-4 | Java API 测试全过；前端单测与浏览器脚本的后端有信号阶段通过 | 第 2 轮，依赖第 1 轮通过独立评审 |
| P1 | 步骤 3 | 风控状态并发：AC-6；账户手续费率：AC-8；最小下单量元数据：AC-9 | `RiskStateConcurrencyTest` 与账户、仓位、同步相关 Java 测试全过；迁移只用 Testcontainers 验证 | 第 3 轮，全部 P0 通过后；带迁移的改动不得用本机运行实例验证，除非该库已执行 V55 |
| P1 | 步骤 4 | 测试连接池固化与全量实跑：AC-10；统一检查脚本：AC-11 | 不带参数的全量后端测试退出 0；`scripts/ci.sh` 三段各自通过或按预期失败 | 第 4 轮；全量测试需要 Docker 与足够内存 |

## 可选增强（有交付优先级 P2 时）

- 接入托管流水线（待用户选定平台）。
- 区域接口增加时间范围、多状态与游标，替代「最新 200 条」。
- 为信号增加稳定的 `public_id`。
- A 线把区域缓冲写入元数据后，面板显示精确的收盘失效价。
- 面板行悬停时高亮图上对应区域。
- V49 之后多行持仓与单条查询不匹配的修正。

## 实施方案

每一步都对应上表的一轮；每轮只做该轮的必达项。

1. **第 1 轮，图表读后端区域与区域面板（纯前端）。**
   - 新增区域接口客户端、纯函数模型、取数 hook、区域面板组件。
   - 页面在现有图表视图之上合并后端区域：有有效区域时后端区域为主，本地四类对象默认隐藏，可开本地预览；否则原视图原样返回。
   - 面板逐行显示类型、方向、状态、价格区间、锚点时间、倒计时、失效价，并显示数据来源与重试。
   - 验证：单测、构建、lint、无头浏览器脚本（拦截接口返回夹具，不写数据库）。
2. **第 2 轮，后端信号上图。**
   - 后端在 `strategy` 包新增只读查询接口（不放进 `chart` 包，`ChartPackageIsolationTest` 禁止该包引用策略仓储），按当前用户拥有的策略或策略组合过滤。
   - 前端把信号转成箭头标记，悬停时在现有信号图例里展示 thesis；后端信号箭头不受 L2 降级隐藏。
   - 验证：Java API 测试、前端单测、浏览器脚本。
3. **第 3 轮，风控状态并发、手续费率与最小下单量元数据。**
   - A09：仓储层增加 `INSERT … ON CONFLICT (account_id) DO NOTHING`，两处取状态都改为先插入后读取；新增真实数据库的并发测试。
   - A02：账户增加可空费率列，解析顺序为账户费率、默认 0.0005；接入仓位计算与资金桶盈亏两处，只用于估算。
   - A08：新增标的交易规则表，在加密行情同步入口填充；计划计算在请求未传参时读取元数据，只对加密现货检查，缺元数据时跳过。
   - 迁移编号从 V56 起，A02 与 A08 各用一个。
   - 验证：Java 测试。带迁移的改动只用 Testcontainers 验证，不用本机运行实例。
4. **第 4 轮，统一检查脚本与测试连接池。**
   - F02：在测试类路径根新增 `spring.properties` 固化 `spring.test.context.cache.maxSize=8`；实跑一次不带参数的全量后端测试。
   - F01：新增仓库内脚本 `scripts/ci.sh`，三段分别执行后端、前端、Python 检查；README 写明用法。不接待管流水线。
   - 验证：全量命令退出 0；三段脚本行为符合预期。

## 风险与依赖

- **同一工作区可能有另一个会话在活动。** 2026-12-11 14:10 到 14:16 观察到通过 SSH 执行的命令和一次 pytest。实施期间每批写入前后核对工作区，发现来历不明的改动就停。
- **本机服务直接运行本工作区的代码。** 前端改动会被开发服务器即时加载，实施过程中可能出现短暂的中间状态。
- **本机没有真实的后端区域数据。** 「后端有区域」只能靠浏览器脚本拦截接口返回夹具来验证；真实数据要等有活跃订阅的标的收盘。
- **本地与后端是两套算法。** 本地预览不能承诺与后端区域几何一致，界面文案不能暗示两者相同。
- **渲染预算。** 后端区域对象会计入现有对象预算，数量多时会触发既有的降级分级。
- **区域状态可能过期。** 没有活跃订阅时后端不刷新区域，面板必须以 `expiresAt` 与当前时间比较为准。
- **迁移顺序。** V56 先于 V55 进入任何库，会让 A 线之后无法启动。这是第 4 轮的硬门禁。
- **内存与磁盘。** 本机可用内存约 6G、无交换分区、磁盘剩约 7.3G，后端测试必须限堆，不能并行跑多个 Maven 进程。
- **外部依赖。** CI 平台、A02 与 A08 的口径已由用户在 2026-12-11 确认。仍待确认的是提交与推送授权，以及 A12 新批次的保证金模式、杠杆上限与强平规则；两者都不阻塞本批第 1、2 轮。

## 验证计划

- 前端：`cd apps/web && node --experimental-strip-types --test tests/*.test.ts`（0 失败，用例数不少于基线加新增）；`npm run build` 退出 0；`npm run lint` 0 个 error 且 warning 不超过 13。
- 前端界面：`CHROME_BIN=/opt/chrome-testing/chrome-linux64/chrome node apps/web/tests/browser/market-zones.e2e.mjs --out <目录>`，退出 0 且证据文件全部通过。
- 后端（第 2 轮起）：`MAVEN_OPTS=-Xmx768m mvn -pl tradepulse-bootstrap -Dtest=<测试类> -Dsurefire.failIfNoSpecifiedTests=false -DargLine="-Xmx2g -XX:MaxMetaspaceSize=640m -Dspring.test.context.cache.maxSize=3" test`。
- 行尾：`file` 命令确认 CRLF 文件在改动后仍是 CRLF，`git diff --stat` 的行数与改动规模相称。
- 范围：`git status --short --untracked-files=no` 与 `git diff --stat` 只出现允许路径内的文件。

## 修订记录

- 2026-12-11（第 1 轮实施期间）：用户确认 A02 为账户级单一费率、只用于估算；A08 只对加密现货检查、缺元数据时跳过、沿用现有拒绝码；CI 只做仓库内脚本。用户决定 A12 改为「模拟盘真正支持做空和杠杆」，移出本批次另立批次，原 AC-7 撤掉。第 3 轮合并为 A09 + A02 + A08，原第 5 轮提前为第 4 轮，本批次由 5 轮变为 4 轮。第 1、2 轮的内容与验收标准不受影响。
