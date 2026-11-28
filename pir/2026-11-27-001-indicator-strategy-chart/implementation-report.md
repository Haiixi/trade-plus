# 实施报告

## 状态
COMPLETED

## 摘要

第 1 轮四项必达结果 R1–R4 均有 PASS 证据，交独立 A 评审。

链路已打通：行情页把“一项既有指标 + 手工 Python 超级趋势策略”挂进同一个服务端图表会话，Java 负责鉴权、取数、快照与收盘增量，计算在可终止、无交易凭据的隔离子进程里完成，真实 Lightweight Charts 5.2.0 组件画出两条断线、两组到隐藏 HL2 的填充和六种标记。

| 必达项 | 结果 | 主要证据 |
|---|---|---|
| R1 原码计算 | PASS | Python 71 项语义与宿主用例；1500 根固定行情的逐根时间序列与摘要 |
| R2 可操作的主图 | PASS | Web 24 项新增单测；真实浏览器 13 步场景，连续 8 轮全绿（每轮 102 条断言） |
| R3 收盘增量和回放 | PASS | Java 34 项会话 / 增量 / WS 用例；真实进程链路预演；浏览器端补丁与重连 |
| R4 零交易副作用 | PASS | Java 7 项 + Python 8 项，含三组阳性对照 |

最终复跑：Java 全模块 272 项、提示词点名的回归 32 项、Python 79 + 111 + 93 项、Web 31 项与构建，全部通过。

两处基线事实需要评审者知悉，它们不是本任务引入的：`npm run lint` 在未改动的树上就有 2 个错误；Python 全套件有 2 个既有失败（已用基线导出副本实测确认）。

## 工作区与基线

- 任务 ID 和相对批次路径：`2026-11-27-001-indicator-strategy-chart`，`pir/2026-11-27-001-indicator-strategy-chart`
- 本地任务根目录：`C:\Users\13673\Documents\WorkSpace\dilco\haiixi\trade-pulse`
- 提示词基线版本：原始 HEAD `ae7ce499c592692303375f4d938ceedac4f4977d`；原始材料提交 `7e36ee3c9029866b49acc31df2250848ca367bb3`；接手时 HEAD `85dbcab0a9df1445bcd8bf5ffa6c318de4e3d568`（交接提交，相对来源提交只新增本批次 6 个文件）
- 当前版本：`85dbcab0a9df1445bcd8bf5ffa6c318de4e3d568`，分支 `features/261127_indicator-strategy-optimization`，本轮未产生任何提交
- 已有未提交文件：接手时无（工作区干净）；清单 7 个 Git blob 摘要、两个归档包及其全部成员的摘要均已复核一致
- 本任务负责的修改文件：56 个，其中修改既有文件 8 个、新增 48 个；逐文件摘要见下表与 `evidence/final/workspace-files.sha256`
- 生成的 PIR 文档：`state.yaml`（修改）、本报告、`evidence/environment.md`（新建）、`evidence/final/`（14 个）、`evidence/r1/`（6 个）、`evidence/r2/`（17 个）、`evidence/r3/`（14 个）。既有的 `plan.md`、`implementation-prompt.md`、`evidence/baseline.json`、`evidence/render-baseline.zip`、`input/original-plan.zip` 未改动

## 修改文件

| 相对路径 | 修改归属及内容 | 未提交文件 SHA-256（当前工作区字节） |
|---|---|---|
| `apps/web/src/features/markets/chartStudiesApi.ts` | 本任务·新增：图表会话 HTTP 契约的 TypeScript 类型与请求函数（artifacts / compile / sessions / snapshot / release） | `92143704415165ba183e05403cda479e83e53abd31b49bd24c40e5de1f91674e` |
| `apps/web/src/features/markets/chartStudyRender.ts` | 本任务·新增：纯函数：断线序列数据、标记排序与降级映射、填充区段、传给图表组件的视图模型 | `1699c6254fe90911d7a2685e3f0f719d2dccb867b30414258cedd2db13c747f5` |
| `apps/web/src/features/markets/chartStudyState.ts` | 本任务·新增：纯函数：快照与补丁的归并（按版本忽略重复、识别缺口）及选择器 | `2b8d0dbc93d75f83580182a6b43997b793ff4cc0e308cce046758151dc4e70f1` |
| `apps/web/src/features/markets/components/CandleChart.tsx` | 本任务·修改：`studies` 图层渲染（线序列、填充图元、标记、信号图例）；修复切周期后视口停滞（既有缺陷）；主图自定义价格刻度调用加保护（既有缺陷） | `76349b1ebc9a77748f6e851e44bfebee46168817e72aede14d0b4ead33e7051d` |
| `apps/web/src/features/markets/components/ChartStudyLayers.tsx` | 本任务·新增：图层面板：状态、序列 / 填充 / 事件组的显示开关与计数 | `d13916b0cf6c5a6091f38bcf220988f48481ac02dba247cab14bd815f43cff9f` |
| `apps/web/src/features/markets/components/ChartStudyPicker.tsx` | 本任务·新增：“信号策略”选择器与“导入到图表”编译对话框 | `05d5e27d85f9587059e35bb8142cbd2d3f6661e7d450934dc3c1aea1accbb291` |
| `apps/web/src/features/markets/components/IndicatorPicker.tsx` | 本任务·修改：导出 `PickerShell` 供新选择器复用（1 行） | `4b1c9a307f7adc03400ebe32b9ec2f339b26f27f9e25b1bf3b53a8d09c09c449` |
| `apps/web/src/features/markets/pages/MarketAnalysisPage.tsx` | 本任务·修改：会话接线、产物加载、策略参数行（显示默认值）、会话 K 线并回；会话激活时主图自定义指标改由会话计算 | `8e3e523208ed964396709f862bfb177ae575ba0aaf2d2754af3ad3b91245c190` |
| `apps/web/src/features/markets/useChartStudies.ts` | 本任务·新增：会话生命周期 hook：请求代次守卫、快照重同步、会话重建、重连后重发订阅 | `836d90913af7420ebd2cffb5c03d8cb510d2ea3330816add8e7269ba6494158d` |
| `apps/web/src/features/markets/ws.ts` | 本任务·修改：帧回调、图表订阅跟踪、每次连接（含重连）重发订阅 | `b3cd1f41e7a4a849ad11ff12a6c4938cf5c3e8571ed102e9d8754c4c25078e42` |
| `apps/web/src/features/markets/wsSubscriptionTracker.ts` | 本任务·新增：订阅跟踪（纯类） | `4a9d297b58479dfa90eb96679479527db7cb1bcb27184edee33a90eec0fa52a4` |
| `apps/web/tests/browser/chart-studies.e2e.mjs` | 本任务·新增：真实浏览器端到端驱动（CDP，13 步，输出证据与截图） | `7ef1e951d5cb34f8711a395e0f3d60cbe626df1a2fc5d6f229b567fc9b45f6cd` |
| `apps/web/tests/chartStudyRender.test.ts` | 本任务·新增：渲染数据构建单测（10 例） | `8948e74b33c59533baf3960d73e0dbc8377b761c46cd3573e5d21a1606243c5f` |
| `apps/web/tests/chartStudyState.test.ts` | 本任务·新增：快照 / 补丁归并单测（9 例） | `ea8c2712e8401de4426729f0aed003d9de57b83cec0e6f5dfcce4d8152f3ba6e` |
| `apps/web/tests/wsSubscriptionTracker.test.ts` | 本任务·新增：订阅跟踪单测（5 例） | `5b4d5efd01267df61316005022f649f4450565bbe26f152b86091e4b6e86b336` |
| `docs/superpowers/api/2026-11-27-indicator-strategy-chart-api.md` | 本任务·修改：追加“第 1 轮实现范围”两节（HTTP 部分、收盘增量与 WebSocket）；补产物列表的 `params` 字段 | `d39eb251f4e91435f8f8fb58c121f5dcaf497e9925661a260dfc94c9a3f9fd1c` |
| `runtime/python/tests/chart_testkit.py` | 本任务·新增：确定性行情生成器、参考运行辅助、证据导出（非测试模块） | `02ba9a7b68389dcb55fb0bf186bb429e7d0ac4f1f3b2bf4258e7b2cb0265d3e1` |
| `runtime/python/tests/test_chart_compute.py` | 本任务·新增：图表计算宿主单测（49 例） | `648082300c83b2d50aa07ed5d3220717102007d73694dccf1b81d37f074c794e` |
| `runtime/python/tests/test_chart_studies_no_trade_side_effects.py` | 本任务·新增：Python 侧零交易副作用与阳性对照（8 例） | `a00a69166fa328893d9ec031420fb9a8ca61f27346a39bfe7183533149a3e6e1` |
| `runtime/python/tests/test_chart_supertrend_reference.py` | 本任务·新增：参考策略语义测试（22 例） | `da137770ef2c4cd7e9f40bea0b8ef8aeb3e09520644a609d59025c5659f8c09b` |
| `runtime/python/tradepulse_runtime/chart_compute.py` | 本任务·新增：图表计算宿主：静态校验、沙箱、逐根会话、隔离子进程、命令行入口 | `d216db49bef017c99b4911aec123bc8a3394948f69f40069c8e58086de1ede33` |
| `runtime/python/tradepulse_runtime/chart_scripts/__init__.py` | 本任务·新增：图表脚本加载入口 | `7373ba49346d81129581adc9a30e209d72025d71ce0d6163b86663bcd80cce7d` |
| `runtime/python/tradepulse_runtime/chart_scripts/supertrend_special_patterns.py` | 本任务·新增：超级趋势特殊形态策略的手工 Python 参考实现 | `2ed3443a26076d2c1f36649d0de8b88df089b5f9fd376c62d40cfd549f456e2e` |
| `tradepulse-bootstrap/src/main/java/com/tradepulse/chart/api/ChartApiException.java` | 本任务·新增：图表接口异常（扩展错误体） | `9033af4b310bf1822c9b49a49d2f3b8e59693e8aeef9ef5c8654ab05971540a0` |
| `tradepulse-bootstrap/src/main/java/com/tradepulse/chart/api/ChartApiExceptionHandler.java` | 本任务·新增：图表接口错误渲染 | `fcd01f61dbf976ee22b3a6e7dfb8bd8a4119e3136c1e6db99dfde9fd656095cd` |
| `tradepulse-bootstrap/src/main/java/com/tradepulse/chart/api/ChartStudyController.java` | 本任务·新增：5 个 HTTP 端点 | `565b57b4a36761489dd86b4cf08adaf065fe946f03a807876932a7f4ff8392eb` |
| `tradepulse-bootstrap/src/main/java/com/tradepulse/chart/domain/ChartArtifact.java` | 本任务·新增：私有图表产物实体 | `d090cd71f5047fafc5e6fa69ef9426c37513a9fc3ac5c972387e5beddf558728` |
| `tradepulse-bootstrap/src/main/java/com/tradepulse/chart/dto/request/CompileChartStudyRequest.java` | 本任务·新增：编译请求 DTO | `bd5d10ec850d41dda030d28e07ad447c49f98fbe2a0fe9bbde9ac43d41d2c037` |
| `tradepulse-bootstrap/src/main/java/com/tradepulse/chart/dto/request/CreateChartSessionRequest.java` | 本任务·新增：建会话请求 DTO | `c004dc96c8d008bf1855883a8087f6d195d75c772cc29cbc64c42271cc5c1cbe` |
| `tradepulse-bootstrap/src/main/java/com/tradepulse/chart/repo/ChartArtifactRepository.java` | 本任务·新增：产物仓储 | `692a28beca1a7bba622ae8d2ebefcb9a88560ff36dd491a35e1055489eb8b066` |
| `tradepulse-bootstrap/src/main/java/com/tradepulse/chart/service/ChartIncrementService.java` | 本任务·新增：收盘增量：折叠新 K 线、窗口滑动、源数据修订与预算超限时重算 | `43a91d854346e92fbca2a9c9440972ac8b05b95a56a8578ff740fb8cd72e57d8` |
| `tradepulse-bootstrap/src/main/java/com/tradepulse/chart/service/ChartPythonClient.java` | 本任务·新增：Python 计算子进程桥接（环境白名单、墙钟超时与终止、输出上限） | `a76b104b8f5fa3937db86bf91a6d4d1662177e6df9f63150837e7451866c76d7` |
| `tradepulse-bootstrap/src/main/java/com/tradepulse/chart/service/ChartSession.java` | 本任务·新增：内存会话模型与快照重建 | `ab3191e26640dbd88a439d7a622ee06e859c56589fec89ed136457adc3f96bb3` |
| `tradepulse-bootstrap/src/main/java/com/tradepulse/chart/service/ChartSessionRegistry.java` | 本任务·新增：会话登记、删除墓碑、幂等键、空闲回收 | `9e5b275f8da1125ce23eb4aea5f5a4d7f52b503db498271905dca5212af7fb9b` |
| `tradepulse-bootstrap/src/main/java/com/tradepulse/chart/service/ChartSessionRemovalListener.java` | 本任务·新增：会话移除回调接口 | `eadcdf5e810c58b5d3e2eb74a9a63a220d1193a946bc71a1fdcea40aa7c2acbd` |
| `tradepulse-bootstrap/src/main/java/com/tradepulse/chart/service/ChartStudyService.java` | 本任务·新增：编译、会话创建、快照、释放 | `2e7476a4f9bbd83a9bd6ce4cbacb3b720ebab24ce11f8237224c0fbc1897f416` |
| `tradepulse-bootstrap/src/main/java/com/tradepulse/chart/support/ChartBarClock.java` | 本任务·新增：收盘时间推算与对外时间格式 | `bb71dc609e97cbb68af447f0638d41af30687bf79f6c9cc232d012b2cca05ba6` |
| `tradepulse-bootstrap/src/main/java/com/tradepulse/chart/ws/ChartWsDispatcher.java` | 本任务·新增：`chart.*` 帧分发与补发 | `0ecd3a0ae8f63b01865d5811fa6527c0f3c3babb90d51ed4e7f42390cc1b823e` |
| `tradepulse-bootstrap/src/main/java/com/tradepulse/chart/ws/ChartWsFrames.java` | 本任务·新增：帧与操作装配 | `2849a77a310634198d403c0f5d88baf94ca5348520335430e3b2c80add42bff4` |
| `tradepulse-bootstrap/src/main/java/com/tradepulse/chart/ws/ChartWsResetNotifier.java` | 本任务·新增：会话移除时向订阅者发送重置 | `fd199866888f27f7a3752d340d1c02c0e391ab62add00f93f23feecf117a8683` |
| `tradepulse-bootstrap/src/main/java/com/tradepulse/chart/ws/ChartWsSubscriptions.java` | 本任务·新增：WS 订阅登记 | `d634b27916b7fefdb2578ede466ca6baafa797d51be7f9afea34f0b3b532c99b` |
| `tradepulse-bootstrap/src/main/java/com/tradepulse/chart/ws/WsSessionSend.java` | 本任务·新增：按 WS 会话加锁发送 | `b269e23438032a659e32f2929d0a7dafe52cfd9b80283e99b1092cd76b8c3319` |
| `tradepulse-bootstrap/src/main/java/com/tradepulse/marketdata/ws/CandleNotifyListener.java` | 本任务·修改：K 线推送之后把收盘通知交给图表增量服务（独立异常隔离） | `37d32c097e375fcfcd3237dbb0098355ad929a39e7a694ed6fe55ff3734a1e34` |
| `tradepulse-bootstrap/src/main/java/com/tradepulse/marketdata/ws/CandlePushService.java` | 本任务·修改：发送改用按会话加锁的助手 | `9cf8c35e5a6724bded8419c2caf153a1d29a996d5f445c7c1f4c788c7ada10f6` |
| `tradepulse-bootstrap/src/main/java/com/tradepulse/marketdata/ws/MarketdataWsHandler.java` | 本任务·修改：先按 `type` 键分流图表帧；连接关闭时清理图表订阅；`handleTextMessage` 放宽为 public 以便测试 | `55056301a3bf41c9396b96a8b67c989ad2eecdf0dd7644c641ec8a3d757a5b09` |
| `tradepulse-bootstrap/src/main/resources/db/migration/V29__chart_artifacts.sql` | 本任务·新增：迁移：`chart_artifacts` 表 | `31ecbb719c6978cc71911a70f8bf0e8a98342dfca105439af463d4e81f98f5d4` |
| `tradepulse-bootstrap/src/test/java/com/tradepulse/chart/ChartNotifyChainApiTest.java` | 本任务·新增：通知链集成测试（1 例） | `789114ae2b16e0dce705c302abd99160d50ad210c2c509adce7c6027f3744956` |
| `tradepulse-bootstrap/src/test/java/com/tradepulse/chart/ChartPackageIsolationTest.java` | 本任务·新增：包隔离静态守卫（4 例） | `31c1c9daa882c970b7d03ba2c9075351df50fd16ccd5114ae320f2c6b95cc1f6` |
| `tradepulse-bootstrap/src/test/java/com/tradepulse/chart/ChartStudiesApiTest.java` | 本任务·新增：HTTP 接口集成测试（16 例） | `0a802a596cc6929dd11521271b2e670775aacd7b54df014401f6c870fa26492f` |
| `tradepulse-bootstrap/src/test/java/com/tradepulse/chart/ChartStudiesBudgetApiTest.java` | 本任务·新增：取数上限与计算预算测试（2 例） | `22157bebf8257f83fbb6c37a5171b75e1d5057475698da1937d09a8e1d01b4a3` |
| `tradepulse-bootstrap/src/test/java/com/tradepulse/chart/ChartStudiesIncrementApiTest.java` | 本任务·新增：收盘增量、重连补发、窗口滑动测试（9 例） | `0121ddd06fa6f19b6f389fb73305856892cce59d0d1f62422cfa3088d6df1b70` |
| `tradepulse-bootstrap/src/test/java/com/tradepulse/chart/ChartStudiesNoTradeSideEffectsApiTest.java` | 本任务·新增：零交易副作用集成测试与阳性对照（1 例） | `268749a3bdf7421a41c0287858177edf358c789ba4d3f99841459bbe9556d59e` |
| `tradepulse-bootstrap/src/test/java/com/tradepulse/chart/ChartStudiesWsSocketApiTest.java` | 本任务·新增：真实 WebSocket 套接字测试（1 例） | `9e582e98d104de75bfa02d05ec5b50106f610734b00a727094a8ce91160e2ad9` |
| `tradepulse-bootstrap/src/test/java/com/tradepulse/chart/ChartWsTestSupport.java` | 本任务·新增：图表测试支撑（数据生成、夹具、mock WS、补丁应用） | `57d44df929011a511de2496dae48be879e4143da2a9521157e30bd086da0e5bc` |
| `tradepulse-bootstrap/src/test/java/com/tradepulse/chart/service/ChartPythonClientTest.java` | 本任务·新增：Python 桥接单测（5 例） | `b58f3e4bcd0d01cc96fa9b0d14d03dcde8a913b28db6343c2dd86d1ca95881b6` |
| `tradepulse-bootstrap/src/test/java/com/tradepulse/chart/service/ChartWorkerEnvironmentIsolationTest.java` | 本任务·新增：计算进程环境隔离测试（2 例） | `7867ce020a524029add9f4693905088bd1356f85b2e0eaeb0006d6816b665098` |

摘要按当前工作区字节计算；本机 `core.autocrlf=true`，以上文件在工作区均为 CRLF。

## 关键决策

- **计算放在可终止的子进程。** 每次计算拉起一个 `python3 -m tradepulse_runtime.chart_compute`，环境只保留白名单变量（`PG_DSN` 与 `TRADEPULSE_*` 不下发），墙钟超时后强制结束。现有指标运行时是进程内线程超时，线程无法终止，本任务没有改动它，而是为新图表脚本另建宿主。
- **参考策略以私有图表产物挂载，不做产品预置。** 超级趋势原稿的分发授权仍是定稿中的未决事项，所以策略通过行情页的“导入到图表”编译成用户私有产物，再由会话按属主引用。
- **固定计算起点与预热裁剪。** 会话把计算起点固定下来并随快照返回（`historyStart`），后续 K 线从这个起点续算；各研究只发布预热期满之后的输出，未满时状态为 `warmingUp`。发布窗口最多 2,000 根，超出时滑出最旧的 K 线并发删除操作。
- **增量按数据库状态幂等。** 收盘通知只带开盘时间，服务端重新读取 K 线后比较：没有变化不发帧，已有 K 线被修订或计算预算超限时整窗重算并换代。一个通知只产生一个补丁。
- **v1 既有指标进入会话。** `sourceRef.kind=indicator` 复用现有计算通道，把稀疏点转成带空值的序列点，所以同一屏上的既有指标与策略共享同一份快照和修订号。
- **WS 先按 `type` 键分流。** 旧协议（`action` 键）的原有路径保持不变；同一连接上 K 线帧与图表帧通过按会话加锁的发送助手互斥写出。
- **交易隔离靠构造，并用测试守住。** 图表包只依赖 `auth`、`marketdata`、`indicator`、`config`、`web`；静态守卫测试检查源码里没有对交易包、交易仓储、数据库与通知发布器的引用。
- **前端不重算策略。** 页面只做快照与补丁的归并和坐标投影；隐藏的 HL2 不建库内序列，只作为填充的另一侧读取数值。
- **浏览器验证走生产入口。** 数据通过已有的 CSV 导入接口写入，每根 K 线自然触发收盘通知；策略通过页面导入；登录走真实表单。
- **修复了三处页面原有缺陷。** 它们都被浏览器实测暴露，且都在允许路径内：切周期后视口停在旧缩放级别；纯线型主图指标会因价格刻度不存在而抛异常、中断整个渲染效果；断线重连后 K 线订阅不再重发。

## 本轮必达结果自验

| 本轮必达项 / 批次 AC | 验证入口、输入与命令 | 预期与实测结果 | 判定 | 证据位置 |
|---|---|---|---|---|
| R1 / AC-01 · 原码计算 | 在 `runtime/python` 运行 `python -m pytest -q tests/test_chart_compute.py tests/test_chart_supertrend_reference.py`；真实子进程 `python3 -m tradepulse_runtime.chart_compute`；固定行情 1500 根（种子 20261127，5 分钟 UTC，起点 2026-01-01T00:00:00Z） | 71 项通过。ATR 在第 0–8 根为空、第 9 根为前 10 个真实波幅的均值、之后 Wilder 递推；第 0–8 根最终轨道为 0.0（原码 `nz` 行为）；形态在 t 确认 t−5，t−1 无标记，t 收盘同时出现形态与开仓；空头止盈恒为入场价的 96.4%；多头目标夹取；TD 倒数到 13 后保持、平仓仍需仓位与收益条件；整段、逐根、子进程逐根三种路径同终点逐值相同。数据集上首个 ATR 在第 9 根，六类事件 30 / 31 / 30 / 31 / 30 / 31，`buy_e` 最长连续 41 根、`sell_e` 44 根 | PASS | `evidence/r1/reference_run.csv`、`reference_summary.json`、`dataset-1500-5m.json`、`cli-demo.json`、`pytest-chart-files.txt`；`evidence/final/python-chart-tests.txt` |
| R2 / AC-01 · 可操作的主图 | 仓库根 `node --experimental-strip-types --test`（5 个测试文件）；`apps/web` 下 `npm run build`；`node apps/web/tests/browser/chart-studies.e2e.mjs --out <仓库外目录>`，真实后端 + Vite + 无界面 Chrome | 单测 31 项通过（24 项新增），构建退出码 0。浏览器 13 步全部通过，连续 8 轮：挂载后快照含 `bull`、`bear`、`hl2`（`hl2` 不可见）与两组填充，`bull` / `bear` 各含 148 / 152 个空值；面板计数与快照一致；像素计数看涨线 2089、看跌线 2167、两组填充 25912 / 25671、标记 1484 / 1497、既有指标 405；关闭形态组后标记像素由 1650 / 1557 降至 1242 / 1193；移除策略后策略相关像素全部为 0，既有指标仍有 494；全部取消后为 0。B 逐张查看了挂载、缩放、收盘增量、开关、改参、切周期、切标的、移除、清空的截图 | PASS | `evidence/r2/final-run/`（12 张截图、`evidence.json`、`SUMMARY.txt`）、`stability-runs.txt`、`implementer-final-runs/`；`evidence/final/web-*` |
| R3 / AC-01 · 收盘增量和回放 | `mvn -pl tradepulse-bootstrap "-Dtest=Chart*Test,CandleNotifyListenerApiTest,MarketdataWsHandshakeInterceptorTest" test`；`evidence/r3/real-process-smoke.mjs`（真实 HTTP + WebSocket）；浏览器第 5、6、9、10 步 | Java 图表相关 41 项通过。快照同一状态边界重复读取字节一致；`limit` 上限 2,000（2300 根时返回 2000 根）；同一根重复通知不发帧、修订号不变；断开后以最后已应用的修订号重新订阅，补发的补丁与原帧一致；源数据修订后换代重算，快照等于新建的钉起点会话；实时快照叠加补丁等于事后新建的同起点会话。真实进程预演：导入 26 根后先到 26 个 `candle` 帧，再到一个 `chart.patch(1→2)`，含 26 个 `candle.delete`、104 个 `series.point.delete`、3 个 `event.delete`、26 个 `candle.upsert`、104 个 `series.point.upsert`、2 个 `event.upsert`，两个事件正是第 445 根的 `reversalUp` 与 `openLong`；浏览器端补丁后的两个同根事件、悬停图例（触发 21:05、收盘确认 21:10）均已核对 | PASS | `evidence/r3/real-process-smoke.txt`、`real-process-smoke-idempotent.txt`、`surefire-after-r3b/`；`evidence/final/java-*`；`evidence/r2/final-run/` |
| R4 / AC-02 · 零交易副作用 | `mvn -pl tradepulse-bootstrap "-Dtest=ChartStudiesNoTradeSideEffectsApiTest,ChartPackageIsolationTest,ChartWorkerEnvironmentIsolationTest" test`；`pytest -q tests/test_chart_studies_no_trade_side_effects.py` | 同一用户同时持有 OFF、PAPER、模拟 LIVE 三个有效订阅时跑完挂载、5 根收盘、重复通知、重连、改参、历史回放、退出：`signals`、`orders`、`fills`、持仓的行数与摘要增量为 0，三个订阅的执行配置字节一致，`signal_created` / `order_created` / `strategy_changed` 零通知，三个通知发布器的 spy 零调用。阳性对照：真实接口下一张模拟盘手工单使 `orders` +1 并收到 `order_created`；暂停 / 恢复策略被探针与 spy 记录；`signal_created` 渠道探针能收到消息。Python 侧 5 个交易写边界探针零调用，阳性对照记录到 PAPER 路径的 `insert_signal_order`。计算进程环境不含 `PG_DSN` 与 `TRADEPULSE_*` | PASS | `evidence/final/java-full-module.summary.log`、`python-chart-tests.txt` |

补充受影响项的复验结果：

- 既有行为回归：`CustomIndicatorApiTest` 14 项、`StrategyApiTest` 18 项（提示词原命令）、`PaperApiTest` 17 项、`CandleNotifyListenerApiTest` 1 项、`MarketdataWsHandshakeInterceptorTest` 3 项，均通过；Python 既有四个文件 93 项、计划列出的六个文件 111 项通过；Web 既有 `trendMacd`、`crosshairSync` 7 项通过。
- Java 全模块：272 项，0 失败、0 错误、0 跳过，`BUILD SUCCESS`。
- `npm run lint`：退出码 1，恰为基线的 5 个既有问题（2 个错误、3 个警告），所在 5 个文件本任务均未改动；本任务触及的 15 个 Web 文件单独 lint 退出码 0。
- Python 全套件（额外检查）：353 通过、2 跳过、2 失败。两个失败在基线提交的导出副本上同样失败（`evidence/final/python-whole-suite-note.txt`）。

## 阶段进度

- 本轮交付优先级 P0，第 1 轮。本轮必达项 4/4 通过。
- 批次验收项（B 自评，待 A 独立核验）：AC-01、AC-02 的第 1 轮必达部分有 PASS 证据；AC-03（渲染预算）与 AC-04（模板语义）是同级待派项；AC-05 至 AC-12 属 P1，未派工。
- 新增测试：Python 79 项（3 个文件）、Java 41 项（9 个测试类）、Web 单测 24 项（3 个文件）、浏览器端到端驱动 1 个（13 步）。
- 耗时：派工生效于 2026-11-27 22:04，报告写于 2026-11-28 09:10（本地时间），约 11 小时，含环境搭建约 45 分钟。浏览器验证子任务占约 4.5 小时，其中实施者两次因额度超限中断；中断后遗留的驱动笔误由 B 修正并重跑稳定性验证，这部分返工约 40 分钟。

## 相对于提示词的偏离

1. **测试环境。** 本机没有 JDK 25、Docker 引擎和可用的 `python3`。B 在仓库外搭建了隔离工具链（Temurin JDK 25.0.5.1、本地 PostgreSQL 16.10、`python3` 垫片），并通过 `SPRING_DATASOURCE_*` 环境变量把测试数据源指向本地实例，替代 Testcontainers。测试配置与拒绝共享库的守卫均未改动。详见 `evidence/environment.md`。
2. **`npm run lint` 未达到退出码 0。** 未改动的基线已是退出码 1，本任务没有新增问题，也没有修改这两个既有错误所在的文件。
3. **接口草案之外的少量协议补充。** 新增 `GET /api/v1/chart-studies/artifacts`（页面需要列出可挂载的产物）；建会话请求与快照增加可选的 `historyStart`，用于钉住计算起点；新增 `chart.error`、`chart.unsubscribed` 两种帧；重置原因扩充为 `REPLAY_EXPIRED`、`SOURCE_REVISED`、`WINDOW_EXPIRED`、`SESSION_EXPIRED`、`SESSION_CLOSED`；新增 422 `COMPUTATION_TOO_LARGE` 与 429 `RATE_LIMITED`；产物列表带 `params`。均已写入接口文档追加章节。
4. **`POST /sessions/{id}/history` 未实现。** 按计划属于 AC-07（P1），本轮明确留待后续。
5. **`sourceRef.kind=strategy` 与 `language=pine` 返回 422。** Pine 编译属于 AC-06，本轮按计划使用手工 Python。
6. **改动既有文件。** 除新增文件外，修改了 8 个既有文件：Web 4 个、接口文档 1 个、`marketdata/ws` 下 3 个。后三者是接线所需的最小改动：收盘通知交给图表增量服务、发送改用加锁助手、WS 分发器先按 `type` 键分流并把 `handleTextMessage` 放宽为 public 以便测试。
7. **修复页面原有缺陷。** 见“关键决策”最后一条。它们不是本任务引入的，但不修复就无法在真实页面上完成验收。
8. **会话激活时主图既有指标的取数路径变化。** 有策略会话时，“主图 → 自定义”里勾选的指标改由会话计算并渲染，不再走旧的序列接口；没有策略会话时页面行为与原来一致。
9. **派工说明的一处笔误。** B 给 R1 的说明把空头持仓的 TD 子条件误写为 `sell_e`，实施者按原码实现为 `buy_d or buy_e` 并主动指出，B 已核对正确。
10. **由 B 直接完成的小改动。** `ChartStudyService.listArtifacts` 增加 `params` 字段（服务 2 行）及其测试断言（2 行）；`chart_compute.py` 输出事件时深拷贝标记样式（1 行）；接口文档补 `params` 字段说明（1 行）；浏览器驱动修正一处作用域外的变量名并补全一处请求正文转交（各 1 行）。均属单文件不超过 5 行的琐碎修改，后两处发生在实施者因额度耗尽中断之后。
11. **行情日历。** 收盘时间按“开盘时间 + 周期”推算，不感知交易所休市与午休；A 股日线的收盘时间因此不是真实收市时刻。日历属于 AC-09。
12. **TradingView 对照。** 原平台数据未到，R1 的数值与信号是本地因果回放，未经原平台逐根对照。

## 未解决问题与风险

已发生的遗留：

- 驱动里 `lastSnapshot()` 仍按数组末位取快照。在会话频繁重建的步骤里已改为按订阅帧定位，其余步骤 8 轮未出问题，但这是一个已知的薄弱点，可能造成偶发失败。
- 同一根 K 线上叠放的两个标记（“进”与“开多”），上面标记的文字会被下面标记的箭头部分遮挡。两个事件都可见，没有丢弃或合并。

潜在风险：

- 标记的视觉降级：图表库没有标签形状，`labelUp` / `labelDown` 画成上下箭头；`tiny` 与 `small` 都按最小尺寸；库的内建标记不支持文字颜色，白字没有生效。
- 计算进程的地址空间上限只在 POSIX 生效，Windows 上没有等价限制。“无网络”是靠沙箱规则（禁止 import、内置白名单）保证的，没有操作系统级的网络隔离。
- 会话保存在进程内存里，服务重启后会话丢失，客户端需要重建。
- 当页面加载的历史多于 300 根时，`limit` 会随之增大，发布窗口可能把预热期包含进来，于是开头的 K 线没有策略输出。浏览器验证里标的 A 就是这样（`limit=420`，前 120 根无输出）。
- 开发模式下 React StrictMode 会让会话创建请求发出两次，第一个会话随即被释放。生产构建没有这个现象。
- Java 图表测试的行情种子以 2026-11-25 为起点，2300 根 5 分钟线会延伸到未来几天；`asOf` 相关用例用的是过去时刻，目前不受影响，建议后续改成过去的基点。
- 图例会列出悬停 K 线上的全部事件，包括已被显示开关隐藏的组。

基线上既有、本任务未处理：

- `npm run lint` 的 2 个既有错误（`features/agent/assistantContent.ts`、`markets/components/IntradayTrendChart.tsx`）。
- Python 全套件的 2 个既有失败：`test_live_okx.py` 的一处期望与实现不一致，`test_sync_cn_sina_data.py` 需要 Windows 符号链接特权。

## 建议评审重点

- R1 参考实现与 Pine 原码的逐行对应，特别是四处原码行为的保留：第 0–8 根最终轨道为 0.0、空头止盈 96.4%、多头目标的两次夹取、TD 倒数到 13 后不复位。
- 隔离边界：`ChartPythonClient.workerEnvironment()` 的白名单，以及 `ChartPackageIsolationTest` 的静态守卫是否覆盖了所有交易入口。
- R4 阳性对照是否足以证明每一类探针都能观测到交易路径。
- 接口草案之外的协议补充（见偏离第 3 条）是否可以接受。
- 三处页面原有缺陷的修复是否恰当，尤其是 `CandleChart.tsx` 里“按序列身份判断是否为向前翻页”的逻辑。
- 浏览器证据：`evidence/r2/final-run/` 的 12 张截图与 `SUMMARY.txt` 的网络帧；稳定性记录 `stability-runs.txt` 及其中如实写下的失败经过。
