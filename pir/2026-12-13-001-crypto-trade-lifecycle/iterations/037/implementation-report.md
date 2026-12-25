# 实施报告

## 状态
COMPLETED
PIR-Iteration: 37
PIR-Checks: {"R37-1":"PASS","R37-2":"PASS","R37-3":"PASS","R37-4":"PASS"}
PIR-Inflight: []
PIR-Evidence: {"R37-1":"evidence/r37-final-web-tests.txt","R37-2":"evidence/r37-final-python-full.txt","R37-3":"implementation-report.md","R37-4":"evidence/r37-final-summary.txt"}

- 真实终态：COMPLETED（第 37 轮计划内交付 F-102：R37-1 MACD 金叉/死叉策略模板与新建入口、R37-2 runner 级测试、R37-3 MACD 模拟盘操作指南、R37-4 回归/证据均已完成并自验，`READY_FOR_REVIEW / IMPLEMENTING`，等待 A 独立复核；不是 A 已验收，不是可上线）。
- 任务：`2026-12-13-001-crypto-trade-lifecycle`，第 37 轮（针对第 34 轮补充评审 `iterations/034/review-supplement-001.md` F-102 与第 36 轮评审 §五建议）。
- 执行者：B（实施者）；本报告由 B 撰写，源码/测试/文档/证据均已完成自验。
- 派工提示词：`iterations/037/repair-prompt.md`（`Prompt status: READY`，`PIR-Iteration: 37`，`PIR-Required: ["R37-1","R37-2","R37-3","R37-4"]`）。
- 来源评审：`iterations/036/review-report.md`（`ROUND_ACCEPTED`，96/100；AC-1..AC-6 PASS、AC-7 UNVERIFIED，整体 6/7），F-102 描述见 `iterations/034/review-supplement-001.md` §三。
- 送审源码：`7d5e84f82a76acb3fe506b9787ce12afba4f12a7`（**S_new**；见 §一）；报告/证据/state 提交：`6ed7bd28e44c3a2bc0b86011e31f487cc205dc16`（R1；随后 R2 仅补记 R1 提交 SHA 并更新 state，当前 HEAD 为 R2，见交付说明）。
- **本轮不解锁真实交易**：AC-7 保持 `UNVERIFIED`；真实执行开关与保护开关默认关闭，不授权真实使用；本轮全部测试与回归零真实凭据、零真实交易所/测试网、零其它外网。F-100（交易方向约束）仍待用户裁决，本轮不涉及、不暗示已支持只做多。

## 一、送审范围、Git 与时间

### 1.1 Git 与工作区

- 仓库：`/root/workspace/projects/trade-pulse`；分支 `features/261213-trend-smc-full-chain`；远端 `origin`。
- 开工前拉取（2026-12-25T07:23:26+08:00）：`git pull --ff-only` 返回 `Already up to date.`；拉取前/后 HEAD 均为 `6beb4b9a055ca73766531bcd2c8423607d0a4c7a`（A 第 36 轮评审 + 第 37 轮派工提交），`git ls-remote origin refs/heads/features/261213-trend-smc-full-chain` 同为 `6beb4b9a...`。被审源码基线为第 36 轮送审源码内容 `a3949e67e166f1a64d3da06ec7eab0b916f18a62`（`git merge-base --is-ancestor a3949e6 HEAD` 成立）。
- 本轮提交并推送源码提交 **S_new**：
  - `7d5e84f82a76acb3fe506b9787ce12afba4f12a7`（2026-12-25T07:34:33+08:00）`feat(r37): add MACD golden/dead cross strategy template, runner tests and paper trading guide (PIR 2026-12-13-001)` — **6 files changed, 1108 insertions(+), 1 deletion(-)**，全部在 `allowed_paths` 内（`apps/web/`、`runtime/python/`、`docs/superpowers/specs/`），不含 `pir/`、不含 `history`、不含 `plan.md`、不改 Java 生产代码、无迁移改动（V73 未改，无 V74）。
  - 推送核对：`git push origin features/261213-trend-smc-full-chain` 成功（`6beb4b9..7d5e84f`）；`git ls-remote origin refs/heads/features/261213-trend-smc-full-chain` 返回 `7d5e84f82a76acb3fe506b9787ce12afba4f12a7`，与本地 HEAD 一致。
- 先失败基线证据：`/tmp/r37-baseline`（`HEAD=0a06be92f4b429e84aea11d935c7e7ba413060d7` 独立 detached worktree；生产代码未改，仅复制本轮两个新测试文件）运行本轮新增测试并保存：
  - `evidence/r37-baseline-fail-web.txt`：`tests 5 / pass 0 / fail 5 / EXIT=1`；失败为 **AssertionError（导出缺失）**——`sampleSource.ts must export strategyTemplateSource`（`actual: 'undefined'`）、`sampleSource.ts must export MACD_CROSS_TEMPLATE`、`strategy_template_label present in DICT`；属引用/导出缺失，不是业务断言失败。
  - `evidence/r37-baseline-fail-python.txt`：`5 failed in 0.31s / EXIT=1`；失败为 **AssertionError（模板真源常量缺失）**——`MACD_CROSS_TEMPLATE not found in /tmp/r37-baseline/apps/web/src/features/strategies/sampleSource.ts`；属引用缺失，不是业务断言失败。
  - 两份日志头均含 HEAD=0a06be9、EXPECTED_S_NEW=7d5e84f、worktree、运行前后 porcelain、完整命令与起止时间。该 worktree 已回收。
- 干净树证据：`/tmp/r37-clean` 为 S_new 的独立 detached worktree（`git rev-parse HEAD` = `7d5e84f...`，`git status --porcelain` 运行前后均为 `[]`；仅在 gitignore 范围内准备 `apps/web/node_modules` 软链与 `runtime/python/.venv` 目录内 venv 条目软链，不改变任何跟踪文件）；全部日志见 `evidence/r37-final-*`。运行结束后临时 worktree、临时 PG 容器已回收（见 §六）。
- 未触碰：`iterations/036/` 及更早文档/证据、`history`、`plan.md` 已裁决结论、V73 及更早迁移、REAL 渠道实现（准入/保护单/执行模式/闸门顺序/每日上限/收敛）、未跟踪用户文件 `docs/issues/2026-12-24-pir-2026-12-13-001-regression-audit.md` 与 `iterations/013/evidence/r13-2-indicator-ref-attempt-4.txt`（保持未跟踪未提交）、主栈（8080/8091/5432 及 worker）、旧隔离栈（18080/18091/55432）、部署克隆 `/root/workspace/projects/trade-pulse-deploy`。

### 1.2 时间与预估

- A 派工预估：约 **90 分钟（60–150 分钟）** 有效工作。
- B 开工：**2026-12-25T07:23:26+08:00**（`state.yaml` 更新为 `phase: IMPLEMENTING` / `status: IMPLEMENTING` / `iteration: 37`，`workspace.current_revision` 保留 `a3949e6` 至源码完成）；B 确认 A 区间：**约 90 分钟（60–150 分钟）**，未修正上界。
- 主要节点（+08:00）：
  - 07:23–07:34 读码/设计，实施 R37-1（模板源码、纯函数、表单模板选择、i18n）、web 测试、R37-2 runner 级测试、R37-3 操作指南；开发期定向验证通过（web 新测试 5/5；web 全量 476/475/0/1；`tsc -b` EXIT=0；runner 新测试 5 passed in 7.59s）。
  - 07:34:33 提交并推送源码 **S_new `7d5e84f`**。
  - 07:35 基线 `0a06be9` 独立 worktree 先失败取证（web 5 failed、Python 5 failed，均为引用缺失）；回收基线 worktree。
  - 07:36–07:37 建立 S_new 干净 worktree `/tmp/r37-clean`，web 测试 476/475/0/1、`tsc -b` EXIT=0。
  - 07:37–07:50 Java 定向 364/0/0/0（07:37:10–07:39:28）与 Java 全量 1641/0/0/0（07:39:34–07:50:30）。
  - 07:51–07:59 新 PG 迁移 V1..V73 73/73（66 表，V73 列 `reversal_pending_confirmation:boolean:NO:false`，V74 无）、R34 带 PG 21 passed（28.36s）、Python 全量 1524 passed / 14 skipped（431.60s）。
  - 07:59–08:00 容器清理（`docker rm EXIT=0`；`docker ps` 仅剩既有 `tradepulse-paper-e2e-pg`，r37 容器为空）与 worktree 回收（`git worktree remove EXIT=0`）。
  - 08:00–08:03 证据归档、报告撰写、state 更新与提交。
- 结束：**2026-12-25T08:03:00+08:00**（本报告落盘时间；随后 R1 提交、R2 补记 R1 SHA）。
- 有效工作：**约 40 分钟**（07:23 → 08:03，含读码/实施、开发期定向、基线先失败、干净树全量回归、证据归档与报告；其中干净树串行回归约 23 分钟（07:36–07:59））。
- 预估 vs 实际：实际约 40 分钟，低于 A 的 60–150 分钟区间下界，主要因本轮不改 Java 生产代码、Java 定向与全量较第 36 轮更快，且 Python 全量复用本地 PG 串行完成；无需超时预警。

## 二、是否触及真实凭据 / 真实交易所 / 其它外网（逐项如实）

1. **真实凭据：否。** 未使用、读取或回显任何真实 Deepcoin 凭据或用户凭据；本轮测试仅使用仓库既有假值/夹具与本地测试进程；隔离 PostgreSQL 使用随机 throwaway 口令（`openssl rand -hex 12`，仅存在于运行时环境变量，未写入日志/证据；证据中 `PG_DSN` 已 `<redacted>`）。
2. **真实交易所或测试网：否。** 未向 Deepcoin 或任何交易所真实/测试网端点发起请求；未发送任何真实下单/撤单/触发单/设置杠杆/保证金/持仓模式/划转请求；未读取真实资金。REAL 相关回归仅由本地 Java/Python 测试夹具执行（本轮未改 REAL 代码，未启动隔离栈，未做任何真实交易所连通）。
3. **其它外网：测试与回归期间零外网访问。**
   - Maven 全部以 `-o` 离线运行；Java 测试数据库为本地 Testcontainers PostgreSQL（本地 Docker）与本地临时容器 `tradepulse-r37-final-pg`（`--pull=never`，仅绑定 `127.0.0.1` 随机端口 32801）；Python 测试使用同一本地 PG；web 测试与 `tsc -b` 为本地 node 进程。
   - 本轮未启动隔离栈（R35-4 脚本未改、未实跑），因此未做第 35 轮式 `ss` 连接采样；按提示词 §六.3 如实说明。
   - 证据日志中可能出现的 `https://javadoc.io`、`https://docs.pytest.org`、`https://github.com`、`http://cwiki.apache.org` 等均为工具链提示/警告文本，不是测试进程发起的网络请求。
   - 为交付要求执行了 `git pull/push`（Gitee 远端，交付操作，不属于测试/回归进程，不涉及真实 Deepcoin 凭据）。

## 三、本轮必达项自验结果

| 本轮必达项 | 验证入口、输入与命令 | 预期与实测结果 | 判定 | 证据位置 |
|---|---|---|---|---|
| R37-1 MACD 金叉/死叉策略模板与新建入口 | 干净树 web 全量 `node --experimental-strip-types --test tests/*.test.ts`（含新增 `tests/strategyTemplates.test.ts` 5 项）与 `./node_modules/.bin/tsc -b`；基线 `0a06be9` 先失败 | **PASS**：模板真源 `sampleSource.ts` 新增 `MACD_CROSS_TEMPLATE`（PYTHON `on_bar(ctx)`，`ctx["indicator"]("MACD 副本")` 不传参、`macd_golden_cross`/`macd_dead_cross`、无 import、仅 side/strength/reason）与纯函数 `strategyTemplateSource`；新建表单 PYTHON 方言提供模板下拉（默认双均线 / MACD 金叉死叉），切换方言保留既有示例；4 个 i18n 键中英双语；新增 web 测试 5 项全过；web 全量 476 tests / 475 pass / 0 fail / 1 skipped（基线 471/470/0/1，+5）；`tsc -b` EXIT=0 | PASS | `evidence/r37-final-web-tests.txt`、`evidence/r37-final-web-tsc.txt`；基线 `evidence/r37-baseline-fail-web.txt` |
| R37-2 runner 级测试（加载模板真源、真实运行器/指标路径） | 干净树 `cd runtime/python && .venv/bin/python -m pytest -q -rs -p no:cacheprovider tests/test_macd_cross_template.py`（全量亦含）；基线 `0a06be9` 先失败 | **PASS**：`runtime/python/tests/test_macd_cross_template.py` 直接从 `apps/web/src/features/strategies/sampleSource.ts` 提取 `MACD_CROSS_TEMPLATE`（自检含 `on_bar` 与 `ctx["indicator"]`），使用与内置模板同公式/默认 12/26/9 的 MACD 自定义指标夹具与 `handle_candle`/`make_indicator_fn`/`compute_series` 真实路径；5 用例全过（07:59 全量含在内：Python 1524 passed / 14 skipped，较第 36 轮 1519/14 +5）；基线 5 failed（引用缺失：模板常量未导出） | PASS | `evidence/r37-final-python-full.txt`、`evidence/r37-baseline-fail-python.txt` |
| R37-3「MACD 模拟盘操作指南」 | 新增 `docs/superpowers/specs/2026-12-25-macd-paper-trading-guide.md`（306 行）并核对源码事实（内置复制名、模板入口、账户/交易表单、B23/额度/ATR/冷却/反向平仓口径） | **PASS**：文档覆盖 §一目标与 PAPER 范围、§二完整界面/API 操作步骤与一致性核对、§三金叉/死叉、F-100 空仓死叉自动开空与当前规避、持多死叉平本交易多仓/反向草稿 DRAFT、B23 3 条只排除仍 DRAFT 的 PAPER 反向草稿、额度收敛与 sizeMultiplier 顺序、默认 ATR 回退止损、冷却/权限先于反向平仓、§四常见问题（指标引用报错、AUTO_REJECTED/PLAN_REJECTED/DAILY_SIGNAL_LIMIT/COOLDOWN/额度/REVERSAL_CLOSE_FAILED、切换 AUTO/MANUAL 的 acknowledgedRisk）、§五 R35-4 脚本与证据（明确属第 35 轮、非第 37 轮新证据）及 R37-1/R37-2 测试入口、§六 F-100 待裁决/AC-7 仍 UNVERIFIED/真实执行默认关闭 | PASS | `docs/superpowers/specs/2026-12-25-macd-paper-trading-guide.md`；本报告 §三 R37-3 |
| R37-4 回归、干净树证据与报告 | 干净树串行回归（web、tsc、Java 定向/全量、PG V1..V73、R34 带 PG、Python 全量）+ 基线先失败 + 报告/证据/state | **PASS**：web 476/475/0/1 EXIT=0；`tsc -b` EXIT=0；Java 定向 364/0/0/0 BUILD SUCCESS；Java 全量 1641/0/0/0 BUILD SUCCESS；PG V1..V73 73/73、66 表、V73 列存在、无 V74；R34 带 PG 21 passed；Python 1524 passed/14 skipped；worktree porcelain 前后 `[]`、EXIT 全 0；基线先失败 web 5 failed / Python 5 failed；临时容器与 worktree 已回收；E2E 未重跑理由见 §四 | PASS | `evidence/r37-final-summary.txt`、`evidence/r37-final-*.txt`、`evidence/r37-baseline-fail-*.txt` |

### R37-1 实施要点（MACD 模板、入口与 i18n）

- **模板真源放置位置与单一真源**：`apps/web/src/features/strategies/sampleSource.ts:36-76`（`StrategyTemplateId`、`DEFAULT_STRATEGY_TEMPLATE`、`MACD_CROSS_TEMPLATE`）。R37-2 的 Python 测试直接读取本文件并正则提取 `MACD_CROSS_TEMPLATE`（测试内自检含 `on_bar` 与 `ctx["indicator"]`），Python 侧没有另抄模板，避免双份漂移。
- **模板逻辑**：`pts = ctx["indicator"]("MACD 副本")`（不传参，使用自定义指标默认 12/26/9）；`len(pts) < 2` 返回 `{"side":"FLAT"}`；取最后两点 `values["dif"]`/`values["dea"]` 判断 `dif_prev <= dea_prev and dif > dea → BUY / macd_golden_cross`、`dif_prev >= dea_prev and dif < dea → SELL / macd_dead_cross`；其它返回 `FLAT`；仅返回 `side`/`strength`/`reason`，不携带 stop/target/dif/dea；无 `import`；只使用 `ctx["indicator"]` 当时可知序列，不读未来 K 线。
- **模板注释**：已写明先复制内置 MACD 为自定义指标并保持名称「MACD 副本」一致（改名需同步修改引用）、金叉买/死叉卖、空仓死叉在 AUTO 下自动开空属 F-100 待裁决（可用 MANUAL 或忽略草稿）、300 秒新鲜度与单订阅每日 3 条开仓计划、缺省止损走既有 ATR 回退。
- **新建入口选择方式**：`StrategiesPage.tsx:841-861` 在 `form.dialect === 'PYTHON'` 时显示「策略模板」下拉（`default`/`macd_cross`），选择后调用纯函数 `strategyTemplateSource(f.dialect, template)` 填入源码且仍可编辑；切换方言时（`:825`）重置模板为默认并调用既有 `sampleSourceForDialect(dialect)`，PINE/PINE_LIKE/AISCRIPT 示例不变；`startCreate`（`:397`）重置模板默认，复制策略/平台策略路径与提交流程不受影响。
- **纯函数与 i18n**：`sampleSource.ts:144-157` `strategyTemplateSource`；新增 i18n 键 `strategy_template_label`、`strategy_template_default`、`strategy_template_macd_cross`、`strategy_template_hint`（`i18n.tsx:914-923`，中英双语）。
- **web 测试**（`apps/web/tests/strategyTemplates.test.ts`，5 项）：默认入口为既有双均线示例（:24）；MACD 模板含 `ctx["indicator"]("MACD 副本")`、不传参、`len(pts) < 2`、BUY/SELL 与 reason、仅 side/strength/reason、注释要点（:38）；切换方言回既有示例（:75）；无 import/无 tab/无动态执行/括号平衡/仅一个 `on_bar`（:102）；i18n 新键存在且中英非空（:122）。
- **真源校验**：`test_template_extracted_from_web_source_passes_runner_static_load`（`test_macd_cross_template.py:364`）从 web 真源提取并 `ast.parse`/`compile`，检查无 `Import`/`ImportFrom`、不向 `ctx["indicator"]` 传参、包含 `F-100`/`MANUAL`/`300`/`3 条`。

### R37-2 runner 级测试要点（序列、无未来、名称失败、默认参数）

- **测试文件**：`runtime/python/tests/test_macd_cross_template.py`（5 用例，直接加载 web 真源；不复制模板）。
- **指标夹具**：`MACD_SOURCE` 与 `BuiltinIndicatorTemplates.java:166-170` 同公式（`_ema` 以 SMA 为种子、DIF 从 slow-1 起、DEA=EMA(DIF,signal)），行 `params_schema` 默认 12/26/9、`series` dif/dea/hist。
- **交叉序列**（`test_template_emits_golden_and_dead_cross_signals_only_on_event_bars`，:377）：360 根 5m K 线 = 250 根 3000 平台预热 + 110 根周期 40/振幅 100 正弦；独立离线复算得到 6 个交叉（251 金叉 BUY、265 死叉 SELL、286 金叉 BUY、306 死叉 SELL、326 金叉 BUY、346 死叉 SELL；≥2 金叉且 ≥2 死叉）；按事件顺序 0..359 调 `handle_candle`（`_cutoff_fetch_bars` 模拟真实截止窗口），断言 `recorder.errors == {}`、`len(signals) == len(expected)`、`_signal_signature(signals) == expected`（:401），其余时点无信号；每条 `strength == "0.6"`、`payload == {"reason": ...}`（无 stop/target/dif/dea）。
- **无未来泄漏**（`test_template_uses_only_data_up_to_event_when_library_has_future_bars`，:409）：事件取首个金叉 251，`fetch_bars` 故意忽略 `up_to` 返回全部 360 根（含 265/306 等未来死叉）；模板策略仍返回 `BUY`/`macd_golden_cross`；同事件 `LOOKAHEAD_PROBE_SOURCE` 返回 `bar_open_time == 2026-12-01T...`、`last_point_open_time ==` 事件 K 线 open_time（:448）、`dif`/`dea` 与事件时点离线复算一致（`rel=1e-9`）；证明指标与 `ctx["bar"]` 只到事件时点。
- **默认参数与显式 params 一致**（`test_default_indicator_params_equal_explicit_12_26_9_on_runner_path`，:454）：`make_indicator_fn` 不传参与传 `{"fast":12,"slow":26,"signal":9}` 的 `default_pts == explicit_pts`，尾点数值等于 12/26/9 离线复算；同事件经 `handle_candle` 的探针策略 `default_values == explicit_values`、长度一致、last openTime 为事件 K 线，证明不传参即默认 12/26/9。
- **名称不匹配 / 改名失败隔离**（`test_renamed_or_missing_indicator_fails_clearly_and_isolates_other_strategy`，:511）：自定义指标改名为 `MACD 改名` 后，直接调用 runner 指标工厂触发 `IndicatorReferenceError`（`exc.name == "MACD 副本"`、`active_count == 1`、`str(exc) == "策略引用的指标「MACD 副本」不可用；当前有效指标 1 个"`），`describe` 含 `不存在（已删除或已改名）` 与 `当前有效指标 1 个`；经 `handle_candle` 模板策略（id=1）记错且无信号，引用新名的策略（id=2）正常返回 `BUY`/`renamed_ok`，断言 `set(recorder.errors) == {1}`（:550），不影响其它策略。
- **静态加载**：模板无 `import`、`ast.parse`/`compile` 成功，并通过 `handle_candle` 真实执行路径运行。
- **先失败后通过**：基线 `0a06be9` 上 5 项全部 `AssertionError: MACD_CROSS_TEMPLATE not found in ...sampleSource.ts`（引用缺失，非业务断言）；修复后 5 passed（合并全量 Python 1524 passed/14 skipped）。

### R37-3 操作指南要点

- 文件：`docs/superpowers/specs/2026-12-25-macd-paper-trading-guide.md`（306 行，位于 `docs/superpowers/specs/`；仅新增，不改历史文档）。
- 结构：§一目标与适用范围（PAPER、`BINANCE:SWAP:ETH-USDT` 5m/15m 等、默认 MACD(12,26,9)、不涉及真实下单/真实凭据/AC-7，AC-7 按用户 2026-12-24 指示暂缓保持 UNVERIFIED）；§二从零步骤（复制内置 MACD 默认名「MACD 副本」并确认 ACTIVE → 新建策略 PYTHON 选模板/粘贴源码并确认 ACTIVE → 三步创建 PAPER 模拟账户（OWN 固定 PAPER 或 CRYPTO 选模拟）→ 新建 ETH 永续交易并开启（AUTO/MANUAL，勾选风险声明）→ 等待已收盘 K 线 300s 新鲜度产生信号 → 交易明细信号/计划/订单/成交/持仓/影子/日志与仓位风控页面查看；含现金/保证金/持仓一致性核对：成交汇总=持仓、订单=FILLS 合计、权益=现金+Σ(有效保证金+浮动盈亏)、全平后现金=初始+已实现盈亏-手续费）；§三行为解释（金叉 BUY/死叉 SELL、空仓死叉 AUTO 自动开空属 F-100 待裁决且当前规避 MANUAL/忽略草稿、不支持 LONG_ONLY 只做多、持多死叉先平本交易多仓 D3 仅本交易后反向草稿停 DRAFT 待人工确认、PAPER 闸门顺序权限→结构化→冷却→反向平仓→B23、B23 3 条只排除仍在 DRAFT 的 PAPER 反向草稿且离开 DRAFT/REAL 照常计入、计划阶段额度/单笔名义收敛与订阅 maxNotional 先折算再乘 sizeMultiplier 顺序、交易/执行模式行 maxNotionalPerOrder 取小、默认 ATR(14)×周期档中值回退止损与最小盈亏比止盈）；§四常见问题与排查（指标引用报错文案与处理、AUTO_REJECTED/PLAN_REJECTED/DAILY_SIGNAL_LIMIT/COOLDOWN_3_BARS/额度拒绝/REVERSAL_CLOSE_FAILED 可操作提示、切换 AUTO/MANUAL 的 `acknowledgedRisk` 与执行模式行上限清除语义）；§五可复现验证入口（指向 R35-4 脚本 `scripts/e2e/macd_eth_paper_cross_check.py` 与 `iterations/035/evidence/e2e-final/`，明确 6 组固定断言且属于第 35 轮证据不作为第 37 轮新证据；指向 R37-1/R37-2 测试与命令）；§六边界与未验证项（F-100 待裁决、AC-7 暂缓且 UNVERIFIED、真实执行与保护开关默认关闭、不授权真实使用）。

## 四、干净树回归与验证证据（S_new=`7d5e84f`，串行执行）

先失败基线证据（`/tmp/r37-baseline`，HEAD=`0a06be9`，生产代码未改，仅复制本轮两个测试文件；HEAD 的源码内容与 `a3949e6` 一致）：

| 日志 | 命令（摘要） | 结果 | 关键断言行 |
|---|---|---|---|
| `evidence/r37-baseline-fail-web.txt` | `node --experimental-strip-types --test tests/strategyTemplates.test.ts` | **tests 5 / pass 0 / fail 5，EXIT=1**（引用/导出缺失导致 AssertionError，非业务断言失败） | `sampleSource.ts must export strategyTemplateSource`（`actual: 'undefined'`）、`sampleSource.ts must export MACD_CROSS_TEMPLATE`、`strategy_template_label present in DICT` |
| `evidence/r37-baseline-fail-python.txt` | `.venv/bin/python -m pytest -q -rs -p no:cacheprovider tests/test_macd_cross_template.py` | **5 failed in 0.31s，EXIT=1**（模板常量缺失导致 AssertionError，非业务断言失败） | `tests/test_macd_cross_template.py:144: AssertionError: MACD_CROSS_TEMPLATE not found in /tmp/r37-baseline/apps/web/src/features/strategies/sampleSource.ts`（5 项相同入口） |

最终干净树 `/tmp/r37-clean`（detached `S_new=7d5e84f82a76acb3fe506b9787ce12afba4f12a7`，`git status --porcelain` 每份日志运行前后均为 `[]`，仅在 `.gitignore` 忽略范围内准备 `apps/web/node_modules` 软链与 `runtime/python/.venv` 目录内 venv 条目软链，不改变任何跟踪文件；见 `evidence/r37-final-00-worktree.txt`）：

| 日志 | 实际命令（摘要） | 结果 |
|---|---|---|
| `r37-final-00-worktree.txt` | `git rev-parse HEAD; git status --porcelain; git log -1; migration tail; toolchain check` | HEAD=`7d5e84f...`、父=`6beb4b9...`、`is-ancestor` yes、迁移 73/73（尾 V73，无 V74）、worktree venv python 导入 `/tmp/r37-clean/runtime/python/tradepulse_runtime/__init__.py`、`.venv`/`node_modules` ignored yes、porcelain before/after `[]`、EXIT=0 |
| `r37-final-web-tests.txt` | `node --experimental-strip-types --test tests/*.test.ts`（07:36:40–07:36:42） | **tests 476 / pass 475 / fail 0 / skipped 1；EXIT=0**（较基线 471/470/0/1 新增 5 项全过） |
| `r37-final-web-tsc.txt` | `./node_modules/.bin/tsc -b`（07:36:48–07:37:02） | **EXIT=0**（无错误输出） |
| `r37-final-java-targeted.txt` | `PAPER_ENGINE_PYTHON=... mvn -o -B -pl tradepulse-bootstrap -Dtest='SignalPlanPoller*,PositionPlanService*,TradeTask*,ExecutionMode*' test`（07:37:10–07:39:28） | **Tests run: 364, Failures: 0, Errors: 0, Skipped: 0；BUILD SUCCESS；EXIT=0**（包含 SignalPlanPollerTest 34、DailyCapReversal 11、QuotaConvergence 15、PositionPlanServiceTest 34、TradeTask*、ExecutionMode* 等） |
| `r37-final-java-full.txt` | `PAPER_ENGINE_PYTHON=... mvn -o -B -pl tradepulse-bootstrap test`（07:39:34–07:50:30） | **Tests run: 1641, Failures: 0, Errors: 0, Skipped: 0；BUILD SUCCESS；EXIT=0**（与第 36 轮 1641 一致，本轮未改 Java 生产/测试） |
| `r37-final-pg-migrate.txt` | 临时容器 `tradepulse-r37-final-pg`（`--pull=never`，127.0.0.1:32801）逐条 `sort -V` 应用迁移 + 计数 + V73 列检查（07:51:41–07:51:49） | **migrations applied: 73 of 73；tables: 66；v73 column: `reversal_pending_confirmation:boolean:NO:false`；V74 present: no；EXIT=0** |
| `r37-final-r34-tests-pg.txt` | `PG_DSN=postgresql://postgres:<redacted>@127.0.0.1:32801/tradepulse pytest -q -rs -p no:cacheprovider tests/test_r33_ac7_evidence_export.py`（07:51:49–07:52:18） | **21 passed in 28.36s；EXIT=0** |
| `r37-final-python-full.txt` | `PG_DSN=... pytest -q -rs -p no:cacheprovider`（全量，07:52:18–07:59:32） | **1524 passed, 14 skipped, 35 warnings in 431.60s (0:07:11)；EXIT=0**（较第 36 轮 1519/14 skipped 新增 5 项全过） |
| `r37-final-cleanup.txt` | `docker rm -f tradepulse-r37-final-pg` + `docker ps` + `docker ps -a --filter name=r37` + worktree porcelain（07:59:32） | **docker rm EXIT=0；docker ps 仅剩既有 `tradepulse-paper-e2e-pg`；r37 容器空；worktree porcelain `[]`** |
| `r37-final-cleanup-worktree.txt` | `git worktree remove --force /tmp/r37-clean` + `git worktree list` + 路径检查（08:00:34–08:00:35） | **remove EXIT=0；worktree list 仅主工作树；`/tmp/r37-clean` 不存在；`/tmp/r37-baseline` 不存在** |
| `r37-final-summary.txt` | 汇总行 | **SUMMARY targeted=0 java_full=0 pg_migrate=0 r34=0 py_full=0 web_test=0 tsc=0**（EXIT 全部 0） |

### E2E 回归说明（未重跑）

- 本轮未修改 `scripts/e2e/macd_eth_paper_cross_check.py` 或 `scripts/e2e/` 下任何文件（S_new 6 文件不包含 `scripts/e2e`）；F-102 模板/指南覆盖由 R37-1 web 测试与 R37-2 runner 级测试在干净树验证（模板与 runner 加载同一真源，指标计算/执行路径与正式运行器一致）。
- 按提示词 §六.2，原则上不要求重跑完整 R35-4 隔离栈 E2E；第 35 轮 R35-4 证据（`iterations/035/evidence/e2e-final/`，264 项断言/6 组固定断言）保留但不冒充第 37 轮新证据。本轮未启动隔离栈，因此无新的连接采样（non-loopback 采样），零外网说明见 §二。

## 五、修改文件（S_new `7d5e84f`，6 files）

| 文件（绝对路径以仓库根为基准） | 说明 | SHA-256 |
|---|---|---|
| `apps/web/src/features/strategies/sampleSource.ts` | R37-1 `StrategyTemplateId`、`DEFAULT_STRATEGY_TEMPLATE`、`MACD_CROSS_TEMPLATE`（模板唯一真源）与 `strategyTemplateSource` 纯函数（`sampleSourceForDialect` 保持既有行为） | `e97fb33b5d1279c17e359d4e3d727010d4a8301ab29f359094f081ce7580b512` |
| `apps/web/src/features/strategies/pages/StrategiesPage.tsx` | R37-1 新建表单 PYTHON 方言模板下拉（默认双均线 / MACD 金叉死叉）、选择填源码仍可编辑、切换方言重置模板并回到既有示例、`startCreate` 重置模板 | `0df88a9dd329c634b5b84886751354288dbc55946cfb83690827fb8c4a149f8a` |
| `apps/web/src/shared/i18n.tsx` | R37-1 新增 4 个中英双语 i18n 键（`strategy_template_label` / `_default` / `_macd_cross` / `_hint`） | `d8648e6120a22897b8b2bddce8a4a193d4a5d9a3728a74951175ee1c797bb8af` |
| `apps/web/tests/strategyTemplates.test.ts` | R37-1 新增 web 测试 5 项（默认模板、MACD 源码内容、方言切换、无 import/静态检查、i18n 键） | `dda51670f2bab68759b073cf3f985918bd36d07457b9c4a1f9128e14ff4d7042` |
| `runtime/python/tests/test_macd_cross_template.py` | R37-2 新增 runner 级测试 5 项（加载 web 真源、交叉序列、无未来泄漏、默认=显式 12/26/9、名称失败隔离、静态加载） | `5bcca9ce14741bde40d3f113daf00426c59e2046c5aa7fbb109943d2f83996c3` |
| `docs/superpowers/specs/2026-12-25-macd-paper-trading-guide.md` | R37-3 新增「MACD 模拟盘操作指南」306 行 | `fe868b1d074ad86ffd9890341109cdbaadc76368393ef9d991ffd097d1e7b8fd` |

- 批次文档（随 R1 报告提交推送）：`iterations/037/implementation-report.md`、`iterations/037/evidence/*`、`state.yaml`。
- 未触碰：`iterations/036/` 及更早文档/证据、`history`、`plan.md`、V73 及更早迁移、任何 Java 生产/测试代码、REAL 渠道行为；未跟踪用户文件 `docs/issues/2026-12-24-pir-2026-12-13-001-regression-audit.md` 与 `iterations/013/evidence/r13-2-indicator-ref-attempt-4.txt` 保持未跟踪未提交；未使用 `git add -A`（暂存前后用 `git diff --cached --name-only` 核对）。

## 六、后台任务与子代理台账

| 编号 | 类型 | 目的及写入范围 | 启动时间 | 预计耗时 | 状态 | 结果核对与证据位置 |
|---|---|---|---|---|---|---|
| B-01 | 前台验证（无子代理） | 开发期定向验证：web 新测试 5/5、web 全量 476/475/0/1、`tsc -b` EXIT=0、Python 新测试 5 passed in 7.59s（主工作区，仅临时日志/缓存） | 07:28 | 约 3 分钟 | 已完成 | 输出 5 pass/5 passed/476 tests/EXIT=0；无后台任务 |
| B-02 | 前台验证（无子代理） | 基线 `0a06be9` 独立 worktree `/tmp/r37-baseline` 先失败取证（web 5 failed、Python 5 failed） | 07:35 | 约 1 分钟 | 已完成，worktree 已回收 | `evidence/r37-baseline-fail-web.txt`、`evidence/r37-baseline-fail-python.txt` |
| B-03 | 后台命令（无子代理） | S_new 干净 worktree `/tmp/r37-clean` 串行回归前半：worktree 证明、web 测试、tsc、Java 定向、Java 全量（`mvn -o -B -pl tradepulse-bootstrap test`） | 07:36:24 | 约 15 分钟 | 已完成（exit 0，07:50:30） | 后台任务 ID `exec_59d10604-d2ac-4c07-b8ff-9e0e971a5807`；`evidence/r37-final-00-worktree.txt`、`r37-final-web-*.txt`、`r37-final-java-targeted.txt`、`r37-final-java-full.txt` |
| B-04 | 后台命令（无子代理） | S_new 干净 worktree 串行回归后半：临时 PG 容器 `tradepulse-r37-final-pg` V1..V73 迁移、R34 带 PG、Python 全量、容器清理与 worktree cleanup | 07:51:39 | 约 9 分钟 | 已完成（exit 0，08:00:35） | 后台任务 ID `exec_af1e3591-3684-4e3c-89b9-35cc9fad1f1a`；`evidence/r37-final-pg-migrate.txt`、`r37-final-r34-tests-pg.txt`、`r37-final-python-full.txt`、`r37-final-cleanup*.txt`、`r37-final-summary.txt` |

- 本轮未创建子智能体（无 implementer/Explore 分发）；无遗留后台任务或临时容器/worktree（B-03/B-04 均已退出；`tradepulse-r37-final-pg` 已删除，`/tmp/r37-clean` 与 `/tmp/r37-baseline` 已回收；`docker ps` 仅剩既有 `tradepulse-paper-e2e-pg` 未触碰）。`PIR-Inflight: []`。

## 七、未运行项、限制与未验证项

- **未运行完整 R35-4 E2E 隔离栈**：理由见 §四（本轮未改 `scripts/e2e/`，模板/指南由 R37-1/R37-2 干净树测试覆盖；沿用第 35 轮证据且不冒充第 37 轮新证据）；未启动隔离栈故无新的连接采样（non-loopback 未采样），测试/回归期间零外网见 §二。
- **AC-7 仍 UNVERIFIED**：真实 Testnet/Demo 外部前提与另行书面授权不变；用户 2026-12-24 指示「AC-7 本次先不做，记录一下，等其他全部完成后再做」，本轮及后续计划内轮次不派工 AC-7；批次 AC 状态不由本轮改变（A 第 36 轮复核为 AC-1/2/3/5/6 PASS、AC-4 PASS、AC-7 UNVERIFIED，整体 6/7）。
- **F-100（交易方向约束）仍待用户裁决**：本轮不新增按交易限定方向能力，不改权限闸门与反向平仓先后关系；模板与指南如实说明空仓死叉在 AUTO 下自动开空属待裁决既有行为，并给出当前规避（MANUAL 执行模式或忽略空仓死叉草稿），不暗示已支持只做多。
- **真实凭据 / 真实交易所或测试网**：均未触及（见 §二）；真实执行开关与保护开关保持默认关闭，不授权真实使用；未读取真实资金。
- **真实执行与保护开关 / REAL 渠道行为**：本轮未改；AC-7 相关真实下单、保护触发等仍未执行；AC-5/AC-6 通过不等于可上线。
- **模板名称写死前提**：模板默认引用 `MACD 副本`（与复制内置 MACD 的默认名称一致），不做内置 MACD 回退（不要求将 MACD 内置进 runner `ctx`）；若用户改名必须同步修改策略源码，指南与模板注释已明确说明，runner 测试已覆盖改名后的清晰报错与隔离。
- **指标夹具参数**：R37-2 测试夹具按内置 MACD 模板同公式、默认 12/26/9 提供（不从 Java 源码动态解析），已在测试中断言 `params_schema` 默认映射为 12/26/9，且默认/显式/离线复算三方一致。
- **R35-4 既有脚本小项与第 36 轮遗留非阻断观察**（`--scenario full` SKIPPED 语义、9 次 RESET 副作用、`reversalManual` 草稿确认后额度重算等）不在本轮范围，未处理。
- 未运行项：无其它未运行检查；所有必跑项见 §四（web 测试、`tsc -b`、Java 定向/全量、PG 迁移、R34 带 PG、Python 全量均在 S_new 干净树实跑）。

## 八、需主会话 A 复核/裁决事项

- 无超出派工范围、需要主会话拍板的冲突或公共接口决策；请重点复核：
  1. R37-1 模板真源位置/内容（`sampleSource.ts:36-76`）与新建入口模板选择（`StrategiesPage.tsx:841-861`）、方言切换与 `startCreate` 不回归；
  2. R37-2 测试是否满足「直接加载 web 真源」「≥2 金叉 + ≥2 死叉」「无未来泄漏」「默认=显式 12/26/9」「名称不匹配清晰隔离」；5 用例与全量 Python 1524/14 skip；
  3. R37-3 指南是否完整覆盖 §五 1–6 项与 F-100/AC-7/真实执行边界；
  4. 干净树日志头/计数、基线先失败日志均如实分类为引用缺失（非业务断言失败），以及 E2E 未重跑理由与边界。
