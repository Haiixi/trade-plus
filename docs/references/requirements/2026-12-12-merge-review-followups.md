# 合并后评审遗留问题（2026-12-12）

## 范围与状态说明

本文列出 `merge/track-ab-20261212`（HEAD `89c711e`）合并 Track A、Track B-local、`features/261211-track-b-platform` 之后，整体评审中**尚未修复**的问题。已修复项见 `progress-track-b.md` 的「2026-12-12 合并后评审修复」一节，本文不重复。文中的文件路径与行号均基于 `89c711e` 核对。

状态含义：

- **待决定**：方案涉及产品口径或负责人决策，本轮未获授权，需要拍板。
- **待用户确认**：实现已按默认值落地，但口径需要用户本人确认。
- **可直接修**：方案明确，只是本轮未获授权，不需要再讨论口径。
- **待文档负责人更新**：受保护文档，按并行开发约定本轮不改。

## 汇总

| 序号 | 问题 | 优先级 | 来源 | 状态 |
| --- | --- | --- | --- | --- |
| 1 | 同一策略订阅多个标的时，K 线被静默跳过 | P1 | 合并前基线既有 | 待决定 |
| 2 | 源码里有硬编码的数据库连接串（含口令） | P1 | 合并前基线既有 | 待决定 |
| 3 | 策略运行服务的启动追赶实际不生效 | P1 | 合并前基线既有 | 待决定 |
| 4 | 反向信号平仓的资金桶范围不一致（B22） | P2 | 两条平仓链路合并后并存 | 待决定 |
| 5 | 告警规则表和详情缺 4 种事件 | P2 | 合并后两条线各自演进 | 可直接修 |
| 6 | 交易明细不区分开空 / 平空 | P2 | A12 之后的已知缺口 | 可直接修 |
| 7 | Agent / MCP 下单工具不能显式开空或指定开平 | P2 | A12 之后的已知缺口 | 待决定 |
| 8 | A12 四项产品口径未确认 | P2 | A12 规划假设 | 待用户确认 |
| 9 | 测试访问真实外部服务 | P3 | 合并前基线既有 | 待决定 |
| 10 | Python 检查缺「未定义名字」规则 | P3 | 流程 | 待决定 |
| 11 | GitHub Actions 工作流不会执行 | P3 | 流程 | 待决定 |
| 12 | 仓库里跟踪了产物文件 | P3 | 合并前基线既有 | 待决定 |
| 13 | `permission_states` 先查后插 | P3 | 合并前基线既有 | 低优先级，待决定 |
| 14 | 主需求文档状态过时（受保护，未修改） | P3 | 文档维护 | 待文档负责人更新 |

## P1（正确性 / 安全）

### 1. 同一策略订阅多个标的时，K 线被静默跳过

- **现象**：一个策略同时订阅两个标的（同周期）时，每根 K 线只有先处理的那一个标的会被评估，另一个直接跳过、不产生信号。
- **证据**：`runtime/python/tradepulse_runtime/strategy_runner/executor.py:38-52`，模块命名空间按 `(strategy_id, 源码哈希)` 缓存，与标的、周期、订阅无关（缓存声明在 `:25`，`run_on_bar` 只接收 `strategy_id`，见 `:71-77`）；平台脚本用模块级变量去重：`tradepulse-bootstrap/src/main/resources/platform-scripts/pure_trend.py:15,30,39-41`、`pure_smc.py:15,37,46-48`、`trend_smc_combo.py:37,158,168-170`。多个订阅共用同一个模块命名空间，也就共用了这个变量。
- **复现**：2026-12-12 已在内存里复现（数据库访问全部打桩，复现脚本未入库）：用 `handle_candle` 让同一个 `strategy_id` 先后处理 BTC-USDT 与 ETH-USDT 同一 `open_time` 的 K 线，第一个返回 1 个信号，第二个返回 0；换成两个不同的 `strategy_id` 作对照，两个都返回 1。
- **影响**：任何多标的订阅的策略都少评估 K 线，且没有任何日志。
- **来源**：合并前基线既有。
- **建议**：缓存键加入标的 / 周期 / 订阅，或让每次 `run_on_bar` 的模块级状态按订阅隔离；同时补一个多订阅的回归用例。需要先确认期望语义。
- **状态**：待决定。

### 2. 源码里有硬编码的数据库连接串（含口令）

- **证据**：`runtime/python/scripts/smoke_p2_signal.py:112` 和 `:370`，默认值是一条含口令的连接串，主机 `117.72.111.152`，库 `tradepulse`。该主机在测试守卫里被列为禁止访问的共享 / 生产库：`tradepulse-bootstrap/src/test/java/com/tradepulse/support/RefuseSharedDatasourceEnvironmentPostProcessor.java:13`（`FORBIDDEN_HOST`），守卫逻辑在 `:18-27`。
- **来源**：合并前基线既有。引入提交为 `cc1f251`（2026-08-07），由 `git log --format='%h %ad' --date=short -S'117.72.111.152' -- runtime/python/scripts/smoke_p2_signal.py | tail -1` 核对。
- **同类情况**：`runtime/python/tests/test_chart_smc_realdata.py:145` 在测试源码里写了本机开发库的默认口令，用 `psql` 连 `localhost` 的 `tradepulse` 库做只读查询；连不上或 K 线数量不符即跳过（2026-12-12 在本机为跳过）。
- **影响**：凭据留在仓库和工作区历史里。
- **建议**：改成只读环境变量；轮换该口令（需要负责人操作）；是否清理历史另行评估。
- **状态**：待决定。

### 3. 策略运行服务的启动追赶实际不生效

- **现象**：服务重启后本应补跑错过的 K 线，但追赶总是从最老的 K 线开始，而这些 K 线超出引擎的处理窗口被跳过，游标不前进，于是每 31 秒空转一次（`SWEEP_INTERVAL_SEC` 默认 30 秒，`runtime/python/tradepulse_runtime/strategy_runner/app.py:49`）。
- **证据**：`strategy_runner/app.py:164-197`（`_sweep_once`，游标为空时按 `SWEEP_BACKFILL_LIMIT` 取 50 根，`:170`），`strategy_runner/db.py:246-281`（`after is None` 分支 `ORDER BY open_time ASC LIMIT 50`，即最老的 50 根，`:258-268`），`strategy_runner/engine.py:222,231-242`（只处理最近 300 根窗口内的 K 线，窗口外返回 `None`，调用方不推进游标）。线上日志里 2026-12-11 一天出现 1117 次 `sweep catch-up … 50 bar(s) after None`（2026-12-12 统计线上日志）。
- **影响**：停机或重启期间错过的 K 线不会补跑。
- **来源**：合并前基线既有。
- **建议**：追赶改为取游标之后最近的 N 根，或把窗口外的 K 线直接跳过并推进游标。
- **状态**：待决定。

## P2（功能缺口）

### 4. 反向信号平仓的资金桶范围不一致（B22）

- **证据**：`tradepulse-bootstrap/src/main/java/com/tradepulse/position/service/SignalPlanPoller.java:346-384`，`closeOppositeLong` 用 `findAllByAccountIdAndInstrumentId`（`:347-348`）平掉账户下该标的**所有资金桶**的反向持仓；`position/service/PositionPlanService.java:343-360`，`executeReverseSignalCloseOnly` 只平计划所在资金桶的那一行（反向持仓由 `positionOfBucket` 按计划资金桶查出，`:431-446`），数量不超过计划手数（`:351-354`）。
- **影响**：同一个反向信号，信号链路平全部桶，计划链路只平本桶。
- **来源**：两条平仓链路合并后并存。
- **建议**：先由产品确定口径（倾向「只平本资金桶」，与计划链路一致），再改 `closeOppositeLong` 并补用例。
- **状态**：待决定。

### 5. 告警规则表和详情缺 4 种事件

- **证据**：后端会发出 `PERMISSION_CHANGED`、`DIRECTION_VETOED`、`REVERSAL_WATCH`（`permission/service/PermissionStateService.java:132,154,178`）和 `MTF_CONFLICT`（`SignalPlanPoller.java:454`），`alert/support/AlertTexts.java:34-37` 已有中文名；但 `apps/web/src/features/alerts/pages/AlertsPage.tsx:56-71` 的 `EVENT_TYPES` 没有这 4 种，`alert/service/AlertEventDetailService.java:47-70` 的 `RISK_TYPES` 与处理建议表也没有。
- **影响**：这 4 种事件只能按默认规则发送，前端不能配置级别和静默；详情页没有处理建议。
- **来源**：合并后两条线各自演进。
- **建议**：前端 `EVENT_TYPES` 补 4 项；后端详情把 4 种类型纳入 payload 标签渲染并补建议动作；补对应测试。
- **状态**：可直接修。

### 6. 交易明细不区分开空 / 平空

- **证据**：`apps/web/src/features/trades/components/TradeDetail.tsx:508,551,716,750,789,808,842` 一律用 `SIDE_LABELS`（买 / 卖，其中 `:842` 是成交行）；`apps/web/src/shared/enumLabels.ts:308-313` 已定义 `LONG:OPEN` / `LONG:CLOSE` / `SHORT:OPEN` / `SHORT:CLOSE`（开多 / 平多 / 开空 / 平空），交易明细没有用上（`apps/web/src/features/paper/pages/PaperPage.tsx:1807-1813` 已在使用）。订单行后端已返回 `direction` / `positionEffect`（`tradepulse-bootstrap/src/main/java/com/tradepulse/paper/dto/response/OrderResponse.java:27-30`），但前端 `TradeOrderItem` 类型（`apps/web/src/features/trades/types.ts:236-263`）尚未声明这两项；信号、计划、成交行目前只带 `side`。
- **影响**：空头开仓显示「卖」、空头平仓显示「买」，容易看反。
- **来源**：A12 之后的已知缺口。
- **建议**：订单行补声明并优先显示 `ORDER_DIRECTION_LABELS`；信号 / 计划 / 成交行若也要区分，需要后端先补 `direction` / `positionEffect`。
- **状态**：可直接修。

### 7. Agent / MCP 下单工具不能显式开空或指定开平

- **证据**：`tradepulse-bootstrap/src/main/java/com/tradepulse/agent/service/AgentToolService.java:267-280`，`CREATE_PAPER_ORDER` 用的是 10 个参数的兼容构造（`paper/dto/request/CreateOrderRequest.java:30-56`），没有 direction 和 positionEffect；工具参数表同样只有 8 个字段（`AgentToolService.java:534-548`）。
- **影响**：智能体下单无法表达「开空 / 平空 / 平多」，只能靠后端按买卖方向推断。
- **来源**：A12 之后的已知缺口。
- **建议**：工具参数补这两个字段并透传给 13 参数的 `CreateOrderRequest`，补工具调用测试。
- **状态**：待决定。

### 8. A12 四项产品口径未确认

- **现象**：逐仓、多空并存、在强平价触发强平且不收强平费并退回保证金、仅加密货币账户——这四项仍是规划假设。默认值写在 `docs/superpowers/specs/2026-12-11-paper-margin-short-leverage-design.md:57-60`（P1-P4 行）。
- **证据**：`docs/references/requirements/progress-track-b.md:24` 记录 A12 已实现并验收；`:123` 记录四项口径待用户确认，实现按默认取值落地；`docs/references/requirements/2026-11-29-strategy-alert-position-risk-requirements.md:1336` 也注明这四项在用户确认前均为规划假设。
- **影响**：若产品口径与默认值不同，撮合、保证金和强平相关实现需要返工。
- **来源**：A12 规划假设。
- **建议**：请用户逐项确认；确认前不改行为。
- **状态**：待用户确认。

## P3（工程卫生）

### 9. 测试访问真实外部服务

- **证据**：后端全量一次会产生 589 条 `飞书发送失败：400` 日志（2026-12-12 的一次后端全量；日志来自 `alert/service/FeishuWebhookClient.java:68`）。按给定命令 `git grep -ln "open.feishu.cn\|FEISHU_WEBHOOK\|feishu" -- tradepulse-bootstrap/src/test | head -12` 得到 7 个文件；忽略大小写为 8 个（多 `FeishuAppClientTest`）：`AlertChannelConfigEncryptionApiTest`、`AlertChannelCryptoTest`、`AlertChannelKindApiTest`、`AlertConfigServiceKindTest`、`AlertDispatcherUnsupportedKindTest`、`FeishuAppClientTest`、`RateAndFeishuTest`、`AlertChannelKindsTest`。其中会创建启用状态 `FEISHU_WEBHOOK` 渠道的是两个 Spring API 测试（`AlertChannelConfigEncryptionApiTest.java:117-128` 用种子用户创建；`AlertChannelKindApiTest.java:292-302` 创建渠道，其测试发送只覆盖 EMAIL / WECOM 这类不支持的类型）。这些渠道配置指向 `open.feishu.cn` 的假路径；若同测试上下文的其它用例发布事件并走到该用户，投递会发起真实请求。具体哪条用例触发这 589 条日志未逐条定位。其余 6 个是纯单元测试或已用 mock（`RateAndFeishuTest` 只测静态方法，不发请求）。
- **Python 侧**：Python 测试不访问外网。`runtime/python/tests` 下没有直接发起网络调用的代码；`test_binance_user_stream.py`、`test_live_broker_guards.py` 等使用 `httpx.MockTransport` 或 `MagicMock`（`test_binance_user_stream.py:143,174`，`test_live_broker_guards.py:214`）。此项只涉及后端飞书告警链路。
- **影响**：测试依赖网络，外网受限时变慢或失败，还会向第三方发无效请求。
- **来源**：合并前基线既有。
- **建议**：Spring 测试里 mock `FeishuWebhookClient`（或默认禁用外部渠道投递），或把 webhook 指向本地桩；Python 侧维持现有 mock 即可。
- **状态**：待决定。

### 10. Python 检查缺「未定义名字」规则

- **证据**：仓库没有 Python 静态检查：`scripts/ci.sh:48-58` 的 python 段只跑 `pytest`；`runtime/python/pyproject.toml:19-22` 的 dev 依赖只有 `pytest`，`:35-39` 也没有 lint 配置；项目的 Python 虚拟环境里也没有安装 ruff / pyflakes / mypy / flake8。`strategy_runner/engine.py` 曾引用未定义的 `_dec_str`（修复前在 `8f7e947^:runtime/python/tradepulse_runtime/strategy_runner/engine.py:246`），因此一路进了线上，已由 `8f7e947` 修复（现在 `strategy_runner/db.py:24` 定义了该函数）。
- **影响**：NameError 这类错误只能靠测试或线上暴露。
- **来源**：流程。
- **建议**：`scripts/ci.sh` 的 python 段增加 `ruff check --select F821`（或 pyflakes）；沙箱核心（`analysis/`）和 `chart_scripts/`、`platform-scripts/` 里由宿主注入的名字用按文件豁免处理。
- **状态**：待决定（要新增依赖）。

### 11. GitHub Actions 工作流不会执行

- **证据**：`.github/workflows/ci.yml:3-5` 对所有分支的 push 和 PR 触发，但仓库远端是 Gitee（`git remote -v` 为 `git@gitee.com:tp_6/trade-pulse.git`）。
- **影响**：该文件只是留档，实际检查靠仓库内的 `scripts/ci.sh`。
- **来源**：流程。
- **建议**：删除或改造成 Gitee Go / 自建 runner 的配置，并在文档中写明实际 CI 入口；保留留档则加注释。
- **状态**：待决定。

### 12. 仓库里跟踪了产物文件

- **证据**：`apps/web/` 下 23 个端到端截图 / 文本文件（`git ls-files apps/web | grep -E '\.(png|txt)$'`，如 `01-candles-before-mount.png`、`gap-probe.txt`），以及 `.zcode/plans/plan-sess_1801e0c0-22ef-4812-945c-4334b7fc980b.md`。
- **影响**：仓库体积增大，评审 diff 被产物噪声干扰。
- **来源**：合并前基线既有。
- **建议**：`git rm --cached` 移出版本库并加入 `.gitignore`；需要归档的截图另行存放。
- **状态**：待决定。

### 13. `permission_states` 先查后插

- **证据**：`tradepulse-bootstrap/src/main/java/com/tradepulse/permission/service/PermissionStateService.java:51-65`，按归属键查不到再 `save`，没有 `ON CONFLICT`；唯一约束见 `db/migration/V60__permission_states.sql:21`（`uq_permission_states_key`）。
- **影响**：只在多实例部署时可能出现主键冲突（与 A09 修过的 `risk_states` 是同一类问题）。
- **来源**：合并前基线既有（B30-B33 权限状态）。
- **建议**：改成 upsert（`INSERT ... ON CONFLICT`）并补并发用例。
- **状态**：低优先级，待决定。

### 14. 主需求文档状态过时（受保护，未修改）

- **证据**：`docs/references/requirements/2026-12-11-master-unfinished-requirements.md` 第 15 行 A02 仍为未完成、第 21 行 A08 仍为未完成、第 25 行 A12 仍写「限制仍在」、第 191 行 F02 仍写「本机无 Docker，只编译」、第 200 行 F11 提到的 `/actuator/metrics` 现在需要登录（`2f75c03`）。
- **影响**：主需求文档与合并后代码状态不一致，后续排期容易误判。
- **来源**：文档维护。
- **建议**：由文档负责人按合并后实际状态更新；并行开发期间按约定不改该文档。
- **状态**：待文档负责人更新。
