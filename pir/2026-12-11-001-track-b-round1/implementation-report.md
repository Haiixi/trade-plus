# 实施报告

## 状态

COMPLETED

## 摘要

第 1 轮（B10、B36、B38）按提示词完成，范围是纯前端与文档，没有改 Java、Python、数据库，也没有重启服务。行情 K 线图在接口返回有效区域时以后端区域为主，本地四类同类对象默认隐藏并可按「本地预览」叠加；接口加载中、为空或失败时图表视图原样返回；新增区域面板逐行显示类型、方向、状态、价格区间、锚点时间、有效期倒计时与失效价。文档三件套、README 入口与 `progress-track-b.md` 已落盘。

执行验收中发现并修复了一个必须修的问题：浏览器脚本在页面布局尚未稳定时点击，4 次复跑有 2 次失败。修复后先构建再连跑 5 次全部通过，每次 51 项断言全过、点击均为一次生效。

## 工作区与基线

- 任务 ID 和相对批次路径：`2026-12-11-001-track-b-round1`，`pir/2026-12-11-001-track-b-round1/`
- 本地任务根目录：`/root/workspace/projects/trade-pulse`
- 提示词基线版本：`5eef0b7284258f4f2e90dd054814785f577da555`（分支 `features/261211-track-b-platform`）
- 当前版本：`5eef0b7284258f4f2e90dd054814785f577da555`，本轮没有提交，全部改动未提交
- 已有未提交文件：`.zcode/`、`gui-test-screenshots/`、`gui-test-screenshots-r2/`、`gui-test-screenshots-r11/`，属于用户与既往会话，本任务没有触碰
- 本任务负责的修改文件：见下表 16 个文件
- 生成的 PIR 文档：本目录下的 `state.yaml`、`plan.md`、`implementation-prompt.md`、`implementation-report.md`，以及 `evidence/`

## 修改文件

| 相对路径 | 修改归属及内容 | 未提交文件 SHA-256 或 DELETED |
|---|---|---|
| `apps/web/src/features/markets/marketZonesApi.ts` | 代码 implementer，新增：区域接口客户端与 `MarketZone`、`MarketZoneList` 类型 | `78fd5de1c6f5f0afc3ecc652573326c07ec2088c2ab5aa0b4357fae8e5c802a9` |
| `apps/web/src/features/markets/marketZoneModel.ts` | 代码 implementer，新增：纯函数模型（有效区域判定、区域转图表对象、来源判定、合并视图、倒计时、失效价、面板排序、刷新键） | `d5dd816cf2e30dee9ace02f17dbc1bf86cfbd31aae0adbd881d7ea3b5950c1ef` |
| `apps/web/src/features/markets/useMarketZones.ts` | 代码 implementer，新增：取数 hook（切换即取、防抖后台刷新、失败清空、过期响应丢弃） | `4dd42815be816e22fb425e8068c3684479e4eca8fa2f7fdc947ff03b3f34fbe0` |
| `apps/web/src/features/markets/components/MarketZonePanel.tsx` | 代码 implementer，新增：区域面板；验收修正展开函数（副作用移出状态更新函数） | `b5df4fe3e53e374656c6468e2d74b5e6c1909f24187e66a1f5f73754dce88108` |
| `apps/web/src/features/markets/marketZones.css` | 代码 implementer，新增：面板样式，窄屏卡片堆叠 | `239301159bfeef2194a654cc6f78145d52780ef95756fe23dd55d50cf70111e9` |
| `apps/web/src/features/markets/pages/MarketAnalysisPage.tsx` | 代码 implementer，修改：调用 hook、合并视图、只替换传给 `CandleChart` 的视图、渲染面板；保持 CRLF | `655871f24c21f6109ba678215b5edcc9131796f15f440b7e7384034bb45a9301` |
| `apps/web/src/shared/i18n.tsx` | 代码 implementer，修改：`DICT` 新增 29 条 `market_zone_` 前缀的中英文案 | `1eb2251568a249921a2c9b2062f0e52e96b4dd818314900c7aca78f4c7634f2a` |
| `apps/web/src/shared/enumLabels.ts` | 代码 implementer，修改：新增区域状态、类型、方向三张映射 | `f30f14d46aed6d58a567864ad6b90429fcbafd366d4523b2cef38c8ac422f5c9` |
| `apps/web/tests/enumLabels.test.ts` | 代码 implementer，修改：三张新映射加入校验清单 | `8e49dc5b5415defff7db713fbdf4474d2b3c0d77d910da3b26b23ea75492397d` |
| `apps/web/tests/marketZoneModel.test.ts` | 代码 implementer，新增：模型单测 17 项 | `e02f2eb29424a0728242d01970d35f772f3d19630e6295033effb6b0363a43d1` |
| `apps/web/tests/browser/market-zones.e2e.mjs` | 代码 implementer，新增：四阶段浏览器脚本；验收修正点击稳定性，并由 B 将「恰好一次点击」断言改为记录 | `6a60d80c7a8039937161f3808b5a9a91ae82f2e2aadcd5883cf6972216ec862b` |
| `docs/superpowers/specs/2026-12-11-market-zones-chart-design.md` | 文档 implementer，新增：设计文档；验收修正来源徽标文案 | `257e81857c9c1de6f8f19d0a42172cbe5a4acd910cd5e8dec7043edaffa96120` |
| `docs/superpowers/api/2026-12-11-market-zones-chart-api.md` | 文档 implementer，新增：接口与前端约定文档；验收修正标题 | `d0b459be6badcc3e547707e4dd7c4c3421f6ee9d9e93e53077084e7e0f129ab2` |
| `docs/superpowers/plans/2026-12-11-market-zones-chart.md` | 文档 implementer，新增：中文实施计划；按用户 2026-12-11 的决定修订后续轮次 | `3532269c7aa87babaadc5208fd97c31accf8b0524244231dea566c289cc0a7f2` |
| `docs/references/requirements/progress-track-b.md` | 文档 implementer，新增：工作流 B 进度文件；按用户决定修订轮次表 | `66cf17662f08ed3f6305fb259902284a424ead840cc2129fc7db10c0c30d2789` |
| `README.md` | 文档 implementer，修改：第 7 节的规格、API、计划清单各加一条入口，共 3 行 | `6e89c495edc0245b1bc38f321f23efc3eaf49a0ddd02316b313767f52af3e350` |

范围核对：`git status --short --untracked-files=no` 只有上表 5 个已跟踪文件；排除路径（`tradepulse-bootstrap`、`runtime/python`、`deploy`、`ui`、`scripts`、平台策略脚本、V55、两份需求文档、`progress-track-a.md`）没有新增或修改；`CandleChart.tsx`、`chartStudyRender.ts`、`chartStudyState.ts`、`renderBudget.ts` 没有 diff。

## 关键决策

- 合并逻辑放在新文件的纯函数里，在页面层完成；只替换传给 `CandleChart` 的那一个视图，`ChartStudyLayers` 等其余使用处不变。没有修改图表渲染相关的 4 个文件。
- 锚点时间无法解析的区域不能在时间轴上定位，合并时丢弃；接口返回的区域在面板里全部列出，包括已失效、已过期和价格非法的。
- 区域状态样式：`ACTIVE` 实线且最醒目，`MITIGATED` 虚线并隐藏标签，`PROVISIONAL` 点线并隐藏标签。
- 新增导出 `lastClosedCandleOpenTime`，用最新一根已收盘 K 线的开盘时间作为刷新键。
- 浏览器脚本每次点击前等元素位置连续 3 次稳定，点击后校验效果，未生效最多重试 3 次，5 处点击全部适用。重试成功不算失败，3 次都失败才是致命错误。
- 面板窄屏卡片堆叠的断点取 900px（7 列表格）。
- 文档与实现不一致时以实现为准修改文档。

## 本轮必达结果自验

| 本轮必达项 / 批次 AC | 验证入口、输入与命令 | 预期与实测结果 | 判定 | 证据位置 |
|---|---|---|---|---|
| AC-1 有有效区域时以后端区域为主，本地四类默认隐藏，可开本地预览 | `cd apps/web && node --experimental-strip-types --test tests/marketZoneModel.test.ts`；浏览器脚本第 2 阶段（夹具 4 条区域） | 单测合并用例全过；来源为 `backend`，行数 4，本地预览开关出现，关闭再打开显示后画布像素差异 4467（5 次运行一致），截图可见价格带与 `OB`、`FVG`、`SWING` 标签 | PASS | `evidence/iter1-acceptance/final/run1/evidence.json`；`final/run1/phase2-fixtures-zones-on.png` |
| AC-2 加载中、空、失败时图表显示不变并标明来源 | 同上单测的来源判定与合并用例（返回同一个引用）；浏览器脚本第 1、3、4 阶段 | 真实接口返回 0 条时徽标为「后端无区域」且行数为 0；HTTP 500 时徽标为「后端不可用」、重试按钮出现、K 线画布仍有内容；空列表时空态出现 | PASS | `evidence/iter1-acceptance/final/run1..5/evidence.json`；`final/run1/phase3-error.png` |
| AC-3 面板逐行显示类型、方向、状态、区间、锚点、倒计时、失效价 | 单测 `zoneCountdown`、`zoneInvalidationPrice`、`sortZonesForPanel`；浏览器脚本第 2 阶段的行内文本 | 看涨订单块失效价等于 `bottom`，看跌缺口失效价等于 `top`；订单块显示剩余时间，摆动点显示「无有效期」，已失效行显示「已失效」 | PASS | 同上 `evidence.json` 第 2 阶段 |
| AC-12 进度文件存在，需求文档未被改动 | `ls docs/references/requirements/progress-track-b.md`；`git diff --stat --` 两份需求文档 | 文件存在，轮次表与批次当前方案一致；两份需求文档 diff 为空 | PASS | 命令输出，见本报告范围核对 |
| 文档三件套与 README 入口，内容与实现一致 | 三份文档存在；`git diff --stat -- README.md`；逐项对照 `data-testid`（15 个）、存储键（3 个）、接口参数、来源徽标文案 | 全部一致；README 只增 3 行；验收中修正了设计文档的两个徽标文案与 API 文档标题 | PASS | `docs/superpowers/` 下三份文档；`git diff -- README.md` |
| 回归：构建、lint、全量单测、行尾 | `npm run build`；`npm run lint`；`node --experimental-strip-types --test tests/*.test.ts`；`file` 页面文件 | 构建退出 0；lint 0 个 error、13 个 warning（与基线持平）；单测 402 项，401 通过、1 跳过、0 失败（基线 382 加新增 20）；页面仍为 CRLF | PASS | 命令输出，由 B 在最终文件上亲自复跑 |

补充说明：

- 浏览器脚本最终由 B 亲自复跑：先 `npm run build`，再连跑 5 次，每次退出 0、51 项断言全过，每次 6 个点击动作都是一次生效，等待位置稳定最长约 0.66 秒；运行后没有残留的 Chrome 进程与临时目录。证据在 `evidence/iter1-acceptance/final/run1..5/`。
- 首次验收的失败证据保留在 `evidence/iter1-acceptance/`：根目录的 `evidence.json` 与 `run2/` 是退出 1 的两次运行，`run3/`、`run4/` 是修复前通过的两次。implementer 修复后的 5 次运行在 `evidence/iter1-impl-fix/run1..5/`，其脚本版本比最终版本多一条「恰好一次点击」断言。implementer 的首次运行在 `evidence/iter1-impl/`。
- 凭据扫描：全部 `evidence.json` 不含种子口令、邮箱、令牌或内部令牌字样；扫描命中的 10 个文件只是备注名「password input: focus」与输入框的 `name` 属性 `password`，属于字段名。
- 浏览器脚本通过界面登录，在本地库产生了正常的会话记录，这是提示词允许的唯一例外；脚本自身只发 GET 请求。

## 阶段进度

- 交付优先级 P0，对应原方案步骤 1 的前端部分与文档部分。
- 实施：代码 implementer 约 70 分钟（代码、单测、浏览器脚本及其验证），文档 implementer 约 29 分钟（三件套、README、进度文件），两者按文件划分并行。
- 首次验收：范围、单测、构建、lint 通过；浏览器脚本 4 次复跑 2 次失败，发现设计文档两个徽标文案与实现不一致，以及面板展开函数的副作用写在状态更新函数里。
- 修复用时：代码 implementer 约 11 分钟（脚本点击稳定性、展开函数、单测格式），文档 implementer 约 2 分钟（徽标文案）。依据是子智能体的运行时长记录。
- 复验：B 对最终文件亲自复跑全部验证，结果见上表。
- 同级待办：无。后续轮次（第 2 轮 B37，第 3 轮 A09 加 A02 加 A08，第 4 轮 F01 加 F02）在本轮通过独立评审后派工。

## 相对于提示词的偏离

- 新增导出 `lastClosedCandleOpenTime`。提示词要求刷新键取最新一根已收盘 K 线的开盘时间，页面需要一个可单测的判定函数，放在新文件里，附带 1 个用例。
- 浏览器脚本的行内文案断言使用中文（界面默认语言）。英文文案由 `enumLabels` 与 `i18n` 的双语单测保证，没有在界面上逐条验证。
- 设计文档的来源徽标文案以实现为准（「后端区域」「区域加载中」）。提示词规定了来源的四种取值，没有规定徽标原文。
- 面板窄屏断点取 900px。提示词只要求窄屏卡片堆叠、不横向溢出。
- B 在验收中对浏览器脚本做了一行修改：implementer 新增的「展开面板只需要点击一次」断言会在需要重试时让脚本失败，与修复要求里「未生效可以重试」的本意不一致，改为写入记录。该文件的最终哈希对应修改后的版本，最终 5 次复跑在修改后的版本上执行。
- 没有影响必达项的偏离。

## 未解决问题与风险

- 本机数据库没有区域数据，「后端有区域」只用拦截接口返回的夹具验证过。真实数据要等有活跃订阅的标的收盘后复核。
- 过期判定有两处时钟：图上是否绘制区域用的当前时间只在首次加载和刷新键变化时更新，面板的倒计时每秒更新。区域在两根 K 线之间到期时，面板先显示「已过期」，图上要到下一根已收盘 K 线才停止绘制。
- 取数 hook 返回的 `error` 没有传给面板，失败时只显示来源徽标、回退提示和重试按钮；hook 里有一处中文兜底文案，不会展示。
- 证据目录约 9.6MB，其中截图 80 张。如果本批次要提交，建议只保留最终一次运行的截图。
- 工作区全部改动未提交，提交与推送尚未获得授权。
- 模拟盘做空与杠杆（A12）已移出本批次，另立批次 `pir/2026-12-11-002-paper-short-leverage/`，停在规划阶段，等用户确认四项产品口径。

## 建议评审重点

- `marketZoneModel.ts` 的 `mergeMarketZones`：关闭显示或没有可见区域时是否严格返回同一个引用；排序约定（价格带在前、后端先于本地、锚点升序）；本地预览样式的改写是否与既有对象绘制约定一致。
- `MarketAnalysisPage.tsx` 的接线是否只替换了传给 `CandleChart` 的视图，`chartStudiesView` 的其他用法是否保持不变。
- `useMarketZones.ts` 在 React StrictMode 双执行与标的、周期切换时的请求代次处理。
- 浏览器脚本的 `waitStableRect` 与 `clickVerified`：位置比较按 0.01px 取整，是否足够严格；重试成功不算失败的处理是否合适。
- 「未解决问题与风险」里过期判定两处时钟不一致的边界是否需要在本轮处理。
- 文档与实现的一致性，特别是 `docs/superpowers/api/2026-12-11-market-zones-chart-api.md` 对 401 处理的描述。
