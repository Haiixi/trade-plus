# 实施报告

## 状态
COMPLETED
PIR-Iteration: 33
PIR-Checks: {"R33-1":"PASS","R33-2":"PASS","R33-3":"PASS"}
PIR-Inflight: []
PIR-Evidence: {"R33-1":"evidence/r33-clean-r33-tests.txt","R33-2":"evidence/r33-clean-r33-tests.txt","R33-3":"evidence/r33-clean-99-zero-external-network.txt"}

- 真实终态：COMPLETED（第 33 轮计划内交付 R33-1..R33-3 已完成并自验，`READY_FOR_REVIEW / IMPLEMENTING`，等待 A 独立复核；不是 A 已验收，不是可上线）。
- 任务：`2026-12-13-001-crypto-trade-lifecycle`，第 33 轮（AC-7 离线工具与演练计划内交付，不执行真实下单）。
- 执行者：B（实施者）；本报告由 B 撰写，源码/测试/文档/证据均已完成自验。
- 派工提示词：`iterations/033/repair-prompt.md`（`Prompt status: READY`，`PIR-Iteration: 33`，`PIR-Required: ["R33-1","R33-2","R33-3"]`）。
- 派工来源：用户 2026-12-23 明确指示「明确推进 AC-7」+ A 第 32 轮独立评审 `iterations/032/review-report.md`（`ROUND_ACCEPTED`，96/100，AC-1..AC-6 PASS、AC-7 UNVERIFIED，整体 6/7）。
- 送审源码：`ad8ce71ccb03c9718458b16e4f8488434309c45c`（S_new）；报告/证据/state 提交：`46743fcadf07630226f8c5b0ac1be41d0b1e1963`（R1；随后 R2 仅更新本行以记录 R1 的提交 SHA，当前 HEAD 为 R2，见交付说明）。
- **本轮不解锁真实交易**：AC-7 保持 `UNVERIFIED`，真实执行开关与保护开关默认关闭，不授权真实使用；AC-1..AC-6 保持 PASS，整体 6/7。

## 一、送审范围、Git 与时间

### 1.1 Git 与工作区

- 仓库：`/root/workspace/projects/trade-pulse`；分支 `features/261213-trend-smc-full-chain`；远端 `origin`。
- 拉取前/后 SHA：开工前 `git rev-parse HEAD` = `d9cef671bc09a7b19538bef55619666eaa2c2b9c`（A 第 33 轮派工提交），执行 `git pull --ff-only` 输出 `Already up to date.`，拉取后仍为 `d9cef671bc09a7b19538bef55619666eaa2c2b9c`；无分叉、无待拉取提交。
- 源码基线：被审源码 S = `f6700248736cf2458c143d867fabd454375d1db9`（第 32 轮送审源码）；本轮源码提交 S_new = `ad8ce71ccb03c9718458b16e4f8488434309c45c`（2026-12-23T22:57:04+08:00，父提交 `d9cef671bc09a7b19538bef55619666eaa2c2b9c`），已推送；推送后 `git ls-remote origin refs/heads/features/261213-trend-smc-full-chain` 与本地 S_new 一致。
- 源码提交范围（`git show --numstat`）：**3 files changed, +3114 / −0**，全部在 `allowed_paths` 内，无 `pir/` 进入源码提交：
  - `scripts/e2e/ac7_evidence_export.py`（新增，1670 行）
  - `runtime/python/tests/test_r33_ac7_evidence_export.py`（新增，1395 行）
  - `docs/superpowers/specs/2026-12-22-ac7-acceptance-checklist.md`（+49 行）
- 未改 Java 生产代码、迁移（V71/V72 保持）、`apps/web/`、`plan.md`、`history`、`iterations/032/` 及更早历史文档；既有未跟踪文件 `pir/2026-12-13-001-crypto-trade-lifecycle/iterations/013/evidence/r13-2-indicator-ref-attempt-4.txt` 保留、未触碰、未提交。
- 干净树证据：`/tmp/r33-clean` 为 S_new 的独立 detached worktree，所有 clean 日志 `git rev-parse HEAD` = S_new、`git status --porcelain` 运行前后均为 `[]`；临时 worktree 已删除，`git worktree list` 仅剩主检出；临时容器 `tradepulse-r33-clean-pg` 已删除，`docker ps` 仅剩既有 `tradepulse-paper-e2e-pg`（未触碰）。`iterations/033/evidence/` 全部日志与脚本已归档。

### 1.2 时间与预估

- A 派工预估：约 **70 分钟（45–120 分钟）** 有效工作。
- B 开工：**2026-12-23T22:45:29+08:00**（`state.yaml` 更新为 `phase: IMPLEMENTING` / `status: IMPLEMENTING` / `iteration: 33`）；源码提交 S_new：**2026-12-23T22:57:04+08:00**；干净树证据运行：**2026-12-23T22:59:48–23:09:58+08:00**（其中 Python 全量 414.12s）。
- 报告撰写、state 更新与提交：**23:10–2026-12-23T23:15:00+08:00**；结束：**2026-12-23T23:15:00+08:00**。
- 有效工作：**约 30 分钟**（`22:45:29` → `2026-12-23T23:15:00+08:00`，含实现、开发期自验、干净树证据、文档与报告；实际低于 A 预估值，也低于 A 基线 45 分钟下限，原因是复用既有真实 PG/回环替身夹具与第 32 轮 clean-runner 模式，且本轮无 Java/迁移改动未跑 Maven）。预估 vs 实际：实现+自验约 12 分钟、干净树回归约 10 分钟、文档与报告约 5 分钟，另有检查/收尾约 3 分钟。

## 二、是否触及真实凭据 / 真实交易所 / 其它外网（逐项如实）

1. **真实凭据：否。** 未使用、读取或回显任何真实 Deepcoin 凭据或用户凭据。测试仅使用仓库既有测试假值（本地假 Deepcoin 服务器与 fixture 的测试假凭据）、测试子进程内临时哨兵环境变量（仅用于验证不泄漏，未写入任何日志/证据），以及一次性本地 PostgreSQL 容器的随机 throwaway 口令（仅存在于运行时环境变量，未写入任何日志；零外网扫描 `pw_lines=0`、`test_sentinels=0`、`header_like=0`）。
2. **真实交易所或测试网：否。** 未向 Deepcoin 或任何交易所真实/测试网端点发起请求；未发送任何真实下单/撤单/触发单/设置杠杆/保证金/持仓模式/划转请求；未读取真实资金。全部交易所 HTTP 仅指向 `127.0.0.1` 回环 `FakeDeepcoinServer` 与 `FakeAdmissionServer`。
3. **其它外网：证据运行期间 0 次（测试/脚本进程）。** 证据：
   - `evidence/r33-clean-99-zero-external-network.txt`：**PASS**；最后生成，扫描其余全部 10 份 `r33-clean-*.txt`（唯一未扫描为扫描文件自身并已声明）；逐份 `feishu_send_failed=0`、`feishu_host=0`、`deepcoin_host=0`、`other_external_host=0`、`pw_lines=0`、`test_sentinels=0`、`header_like=0`、`unexpected_hosts=[]`、统一字段 OK、HEAD=S_new、前后 porcelain 为空；唯一非回环主机名是 `docs.pytest.org`（pytest 警告页脚文本，未请求）；显式检查 `open.feishu.cn`/`api.deepcoin.com`/`gitee.com`/`github.com`/`binance.com`/`okx.com`/`binancefuture.com` 计数均为 0。
   - `evidence/r33-clean-connections-observed.txt`：575 次采样，归属本次运行进程的观测 `loopback=428`、`EXTERNAL=0`、`host-interface=0`、`docker-bridge=0`、`RESULT: PASS`；日志另记录与本轮无关的本机其它进程（zcode-cli/jdcloudservice/server/等）的外部连接名称与计数，均不属于本次运行进程。
   - 开发期内测试进程也只连接 `127.0.0.1` 的假服务与本地 PG 容器；为交付要求执行了 `git push origin features/261213-trend-smc-full-chain`（Gitee 远端，非测试进程、非交易所，不涉及真实 Deepcoin 凭据）。

## 三、R33-1 AC-7 脱敏证据导出器 — PASS

### 3.1 交付文件与结构

- `scripts/e2e/ac7_evidence_export.py`（新增）：
  - 快照校验/环境别名/精确字段白名单/禁止字段与凭据样式值扫描：`validate_environment_alias`（:248）、`validate_snapshot`（:257）、`load_snapshot`（:345）。
  - 只读 DB 查询：`_read_dsn`（:362）、`_fetch_rows`（:372）显式列查询；`export_evidence`（:1529）设置 `conn.read_only = True`、`SET LOCAL TIME ZONE 'UTC'`、事务内 `SHOW transaction_read_only` 必须为 `on`，只执行 SELECT。
  - 证据映射与推导：`_build_order_meta`（:542）、`_normalize_fills`（:658）、`_summarize_order`（:738）、`_derive_close_path`（:865）、`build_evidence`（:921）。
  - 原子写出与 CLI：`atomic_write_json`（:1578）、`build_parser`（:1608）、`main`（:1631）；`--out` 必填并采用同目录临时文件 + `fsync` + `os.replace`，失败清理临时文件、不触碰既有输出；`--dsn-env` 默认 `PG_DSN`，只从环境变量读 DSN，无命令行 DSN 参数。
- CLI：`python scripts/e2e/ac7_evidence_export.py --task-public-id <UUID> --environment <别名> --snapshot <path> --out <path> [--dsn-env PG_DSN]`。
- 输出字段：严格只含模板允许字段（`schemaVersion=1`、`kind=ac7_offline_evidence`、`generatedAt` UTC、`environment`、`note`、`account`、`task`、`orders`、`fills`、`protections`、`accounting`、`disableCheck`）；顶层与嵌套均按白名单构建，写出前再次做 `ac7._scan_forbidden` + 凭据样式值扫描。`events` 仅输出 `eventType`/`actor`，不输出 `detail`/`reason`；未读取 `exchange_secrets`、`raw_last_response`、`last_detail`、`last_error`（保护行）/`notes` 等敏感列，仅保护腿 `last_error` 用于模板 `lastError`，经安全短文本校验（含 URL/凭据样式/换行/超过 500 字符即 fail-closed）。
- 数值格式化：所有数值用 `Decimal`；`_dec_str` 输出无科学计数法、去多余尾零的十进制字符串（`0.003000`→`0.003`、`1E+2`→`100`、`0`→`0`）。
- 离线/静态边界：脚本不导入任何 `FORBIDDEN_NETWORK_MODULES`（`ac7.analyze_network_imports(exporter_source) == []` 已测试）；不访问任何外部主机、不解析交易所 URL；未修改 `ac7_acceptance_check.py` 既有语义，仅复用其 schema 常量、方向映射与脱敏扫描函数。

### 3.2 快照字段与含义

| 快照字段 | 必填 | 含义 / 导出器校验 |
| --- | --- | --- |
| `environment` | 是 | 脱敏环境别名（正则 `^[A-Za-z0-9][A-Za-z0-9_.:-]{0,63}$`），须等于 `--environment` |
| `accountPublicId` | 是 | 任务所属账户 public UUID，须与 `accounts.public_id` 一致 |
| `venueBalanceBefore`/`After` | 是 | 外部交易所 USDT 余额前后（脱敏值）；差值须等于本地现金差 |
| `cashBefore` | 是 | 本地现金交易前值；须满足 `accounts.cash = cashBefore + ΣrealizedPnl - Σfee` |
| `positionQuantityBefore`/`After` | 是 | 入场后/平仓后基础持仓数量；须分别等于 `fills` OPEN 基础合计与 0，且 `openBase-closeBase=after` |
| `disabledAt` | 否 | UTC ISO-8601（带时区）；省略时取 `trade_task_logs` 最近 `event='DISABLED'`，无则 fail-closed |
| `note` | 否 | 脱敏说明；含 DSN/Authorization/DC-ACCESS/Bearer/私钥等即拒绝且不回显 |

快照拒绝未知字段、凭据类键/值、完整 DSN、`Authorization`/`Bearer`/`DC-ACCESS-`、私钥样式内容；错误只打印错误类别与安全字段名，不打印 DSN、环境变量值、数据库行值或快照敏感值。

### 3.3 DB 表/列到证据的映射与关键推导

| 证据部分 | 数据来源表/列 | 关键推导 / 校验（导致 fail-closed 的条件） |
| --- | --- | --- |
| `task` | `trade_tasks`（id/public_id/account_id/instrument_id/execution_channel/execution_connection_id/enabled）、`exchange_connections`（public_id/venue/status/account_id）、`order_submit_intents.inst_id`、`position_protections.inst_id` | 任务须存在且 `execution_channel='REAL'`；连接 `venue='DEEPCOIN'`、`status='ACTIVE'` 且绑定同账户；`inst_id` 取意图+保护唯一一致值，存在映射（BTC/ETH→`*-USDT-SWAP`）时校验一致；`direction` 取 OPEN 订单与保护唯一一致方向；缺失/冲突 fail-closed |
| `account` | `accounts`（public_id/mode/asset_class/currency/cash）、快照值 | `mode='LIVE'`/`asset_class='CRYPTO'`/`currency='USDT'`；快照 `accountPublicId` 必须一致 |
| `orders[]` | `orders`（public_id/client_order_id/venue_order_id/order_source/order_type/position_effect/direction/side/status/quantity/price/created_at/venue/account_id/instrument_id/trade_task_id）；`order_submit_intents`（contracts/contract_value/filled_contracts/avg_fill_px/fee_total/fee_ccy/realized_pnl）；保护腿+`position_protections`（contracts/contract_value）；`fills` 汇总 | 查询任务全部订单（`created_at,id` 稳定排序），要求 `venue='DEEPCOIN'`、同账户同标的、方向/开平/买卖侧合法一致；`contracts`/`contractValue` 取意图或保护腿+保护合约值，二者并存须一致；`quantity == contracts*contractValue`；`filledContracts`/`feeTotal`/`avgFillPx`/`feeCcy` 由该订单 `fills` 十进制汇总/加权均价计算并与意图/腿累计字段核对；无来源/冲突 fail-closed；状态按 DB 值输出（生产 `CANCELLED`，`--verify` 兼容 `CANCELED`） |
| `fills[]` | `fills`（venue/venue_trade_id/order_id/quantity/price/fee/created_at/direction/position_effect/fee_ccy/contracts/realized_pnl） join `orders.trade_task_id` | 仅任务订单成交、`created_at,id` 稳定排序；`venue='DEEPCOIN'`、`venueTradeId` 唯一、`feeCcy='USDT'`；`direction`/`position_effect` 必须非空（为空 fail-closed，AC-7 数据应非空）；`side`/`posSide` 按四组合推导（同 `--verify` 口径）；`baseQuantity=quantity` 须等于 `contracts*订单contractValue`；`realizedPnl` 缺失/`contracts` 非正整数 fail-closed |
| `protections[]` | `position_protections`（public_id/status/fallback_mode/direction/entry_order_id/entry_price/stop_price/take_profit_price/planned_quantity/contracts/contract_value/fallback_order_id/closed_at/created_at/venue/account_id/instrument_id/connection_id）；`protection_legs` 全代次；`protection_events`（id 升序 event_type/actor）；`fills` | 至少一条保护；`positionQuantity=planned_quantity`，须等于 `contracts*contractValue` 与入场订单 `fills` 基础数量合计；保护账户/标的/连接与任务一致；`closePath`：有 `fallback_order_id`/`fallback_filled`→`FALLBACK_CLOSE`（与腿成交/其它非保护平仓冲突则 fail-closed）；否则腿成交或 `leg_triggered`/`fill_booked` 且腿成交基础/张数合计匹配保护数量→`PROTECTION_LEG`（不匹配 fail-closed）；否则非保护平仓成交基础=保护数量→`MANUAL_CLOSE`（不等 fail-closed）；否则 `NONE`（由 `--verify` 拒绝平仓证据）；腿字段按模板全量映射，`filledContracts`/`feeTotal`/`realizedPnl`/`avgFillPx` 与 `fills` 汇总逐项核对；腿累计冲突/腿缺对应订单/fail-closed |
| `accounting` | 快照 `cashBefore`、`accounts.cash`、`fills` 汇总、`positions`（`trade_task_id` 且 `quantity<>0`） | `feesTotal`/`realizedPnlTotal` 由 fills 十进制汇总；要求任务相关 `positions` 无未平仓行后 `marginNetChange="0"`；cash/position/venue 快照算术不一致 fail-closed |
| `disableCheck` | `trade_tasks.enabled`、`trade_task_logs`（event='DISABLED'）、`orders.created_at`、`order_submit_intents.created_at/last_submitted_at` | 要求 `enabled=false`；`disabledAt` 取快照或最近 DISABLED 日志；`newSubmissionsAfterDisable` 为真实整数：按订单去重统计 `orders.created_at > disabledAt` 或 `order_submit_intents.created_at/last_submitted_at > disabledAt` 的任务订单数（不硬编码 0；非 0 时输出实际值，由 `--verify` 判 `disableCheck.no_new_submissions` FAIL） |

失败判定（非零退出、不写半成品）：参数/环境别名非法、快照读取/JSON/缺失/未知/敏感字段或值、DSN 环境变量缺失、DB 连接/查询/只读校验失败、任务不存在/非 REAL/连接或账户非法/仍 enabled、缺订单/成交/保护/腿/事件、合同来源缺失或冲突、方向/instId 不一致、订单/腿累计与 fills 冲突、fill 字段缺失/venue/feeCcy/方向非法、该任务仍有未平仓、缺 `disabledAt`、快照 account/position/cash/venue 不匹配、输出写入失败。stdout 仅输出结果类别与数量摘要（orders/fills/protections/newSubmissionsAfterDisable），stderr 只输出 `[FAIL] 错误代码: 安全字段/字段名`，不输出 DSN/环境变量值/敏感值。

### 3.4 R33-1 验证与测试覆盖（PASS）

- 新增测试 `runtime/python/tests/test_r33_ac7_evidence_export.py`：
  - 纯单元（5 条，无 PG/无网络）：脚本无禁用网络模块静态分析、Decimal 格式、快照校验（正常规范化、省略 disabledAt、环境不一致、缺字段、非法 UUID/时间、未知字段、敏感键、Bearer/DC-ACCESS/DSN/Authorization 值拒绝且不回显）、无 DSN CLI 安全失败且不泄漏（EXIT=1、不写输出）、敏感快照 CLI 写入前拒绝（EXIT=1、不回显哨兵、不写输出）。
  - 真实 PG 集成（7 条，`@pytest.mark.integration`，复用 `test_protection_integration.py` 的真实 PG + 回环假 Deepcoin/准入夹具）：完整长链正向导出+`--verify` 通过（见 R33-2）；停用后新提交计数非 0 → `--verify` FAIL；错误 task/非 REAL/非 LIVE/仍 enabled/快照 account/位置/现金/交易所余额不匹配/环境不一致 fail-closed；缺 fills、缺 protections、未平仓 fail-closed；敏感快照（键/值）拒绝且不回显；既有 out 文件在失败时保持不变、无临时半成品；out 为目录/父目录不存在时写入失败无半成品；所有子进程 stdout/stderr 与输出文件均检查无哨兵/测试凭据/DSN 口令/Authorization/DC-ACCESS/私钥。
  - 未使用 mock 数据库：所有 DB 路径测试使用真实隔离 PostgreSQL（V1..V72）；正向测试同时直接调用 `verify_evidence` 全部 PASS（18/18）且 CLI `--verify` 退出码 0。
- 关键日志：
  - `evidence/r33-clean-r33-tests.txt`：**12 passed in 17.96s**（5 单元 + 7 集成）。
  - `evidence/r33-clean-python-unit.txt`：**225 passed, 7 deselected in 31.62s**（既有 220 + 新增 5 单元）。
  - `evidence/r33-clean-python-integration.txt`：**103 passed, 5 deselected in 129.50s**（既有保护集成 96 + 新增 7 集成）。
  - `evidence/r33-clean-python-full.txt`：**1510 passed, 14 skipped, 35 warnings in 414.12s**（基线 1498/14 skipped + 12 新增）。

## 四、R33-2 真实 PG + 回环替身 AC-7 全链路离线证据闭环演练 — PASS

- 测试：`runtime/python/tests/test_r33_ac7_evidence_export.py`
  - 复用夹具 `ac7_chain`（:585）与同事务种子 `_seed_entry_order_intent_and_protection`（:401）；正向测试 `test_r33_2_full_chain_rehearsal_exports_and_verifies`（:842），负向测试 `test_r33_2_post_disable_submission_is_counted_and_verify_fails`（:1055）。
  - 真实隔离 PostgreSQL：`evidence/r33-clean-pg-migrate.txt` 记录 V1..V72 **72/72** 应用、**66** 张表、V72 **5** 个 `fk_p_*_restrict` 外键约束；临时容器 `tradepulse-r33-clean-pg` 运行后已删除。
  - 本地回环替身：`FakeDeepcoinServer` + `FakeAdmissionServer` 仅监听 `127.0.0.1`；`fx`/`stack` 夹具在测试内临时武装真实开关、测试后恢复，不修改默认配置；测试凭据为仓库假值。
- 全链路事实（全部由既有正式执行/保护模块产生，除测试夹具初始化与 Java 停用端点持久化语义外不直接写伪造成交/保护状态）：
  1. 夹具在同一 PostgreSQL 事务内写入入场订单（PLAN/OPEN/MARKET，`orders.client_order_id` 与意图 `TP...` 一致）+ `order_submit_intents`（PENDING，含 admission token/gate 快照）+ `position_protections`（PENDING，stop=90000/target=110000/contracts=3/ctVal=0.001）+ `protection_events(registered)`，镜像 Java `PositionProtectionRegistrar.registerRealEntry` 的同事务字段/事件语义。
  2. `engine.process_order`/`real_execution.process_real_order` 向本地假 Deepcoin + 假准入提交入场单；假服务 `fill_order(3, 100000, fee 0.09)`；`real_execution.reconcile_real_intents` 将入场成交按真实账务内核入账（订单 FILLED、意图累计、持仓 0.003、账户现金 939.91、开场手续费 0.09）。
  3. `protection.run_protection_scan` 挂出 STOP_LOSS/TAKE_PROFIT 两腿（`TPP...S/T` 14 位 clientOrderId），保护 PENDING→ATTACHING→ATTACHED，两腿 OPEN，假服务挂单 2 条。
  4. 假服务 `tick("110000")` 触发止盈腿成交（不直接改 DB）；下一轮 `run_protection_scan` 识别触发、撤销止损腿、成交入账、持仓归零、保护 CLOSED；断言止盈腿 FILLED、止损腿 CANCELLED、订单状态/成交/事件齐全、假服务挂单清空、最终现金 1029.811。
  5. 停用任务（不并平仓）：按 Java 停用端点持久化语义更新 `trade_tasks.enabled=false` 并写 `trade_task_logs(event='DISABLED')`；`disabledAt` 取日志时间；停用后无新订单/意图。
  6. 假交易所余额外部事实：初始替身 USDT 余额设为 1000；按假交易所自身两笔成交（方向/价格/数量/手续费）独立计算并更新假余额为 1029.811（`_apply_fake_fills_to_balance` :318；非编造，delta 29.811 = 30 − 0.189 与本地现金差一致）；快照 `positionQuantityBefore=0.003`/`After=0` 来自 DB fills 汇总；`cashBefore=1000` 来自 DB。
  7. 调用导出器生成临时 `ac7-evidence.json`（不提交仓库），`verify_evidence` **18/18 PASS**，CLI `--verify` 退出码 0、`Summary: 18 passed, 0 failed, 18 total`；证据字段与 DB/替身事实一致（订单 3 条：入场 FILLED、止损 CANCELLED、止盈 FILLED；成交 2 条：入场 fee 0.09、平仓 fee 0.099、realizedPnl 30；保护 CLOSED/closePath `PROTECTION_LEG`/两腿/10 类事件；accounting cash 1000→1029.811/fees 0.189/realized 30/marginNetChange 0；disableCheck 0）。省略 `disabledAt` 从 DISABLED 日志推导与显式提供 `disabledAt` 两种快照均通过。
  8. 证据 `note` 明确 `OFFLINE REHEARSAL ONLY ... NOT real AC-7 evidence`，环境别名 `OFFLINE_REHEARSAL_FAKE_VENUE`；所有事件仅 `eventType`/`actor`，JSON 无 `detail`/`reason`；输出/日志无测试凭据/哨兵/DSN 口令/Authorization/DC-ACCESS。
- 负向验证（真实 PG + 回环替身）：
  - 在 `disabledAt` 之后插入一条新任务订单及其 `order_submit_intents`（created_at/last_submitted_at 在停用后）再导出：导出器按真实事实输出 `newSubmissionsAfterDisable=1`（订单 4 条），`verify_evidence` 与 CLI `--verify` 明确失败：`[FAIL] disableCheck.no_new_submissions: disableCheck.newSubmissionsAfterDisable=1 != 0`，`Summary: 17 passed, 1 failed, 18 total`，退出码非 0，证明不会无条件通过。
  - R33-1 负向测试另覆盖错 task/非 REAL/非 LIVE/缺保护/缺成交/未平仓/快照不匹配/敏感快照/输出失败等 fail-closed。
- 离线演练边界：该演练产物不改名为 `ac7-evidence.json`、不提交为真实证据；日志与报告均标注 offline rehearsal/fake venue；**真实 AC-7 仍为 UNVERIFIED**。

## 五、R33-3 文档与干净树回归证据 — PASS

### 5.1 文档更新

- `docs/superpowers/specs/2026-12-22-ac7-acceptance-checklist.md`：在 §4.4 下新增 §4.4.1（:143 起，+49 行），补充 `ac7_evidence_export.py` 调用示例、快照字段与含义、只读/离线/脱敏保证、DB 映射/closePath/disableCheck 口径、失败判定、与 `--verify` 串联、模板/示例占位假数据边界，并明确离线演练/导出器不能替代真实 AC-7、当前仍 `UNVERIFIED`。未改已有授权边界、未写入真实凭据/账户。

### 5.2 干净树回归（S_new `ad8ce71...` 的独立 worktree）

所有日志位于 `iterations/033/evidence/`，统一含 started/HEAD/expected S/worktree/porcelain before/cmd/EXIT/porcelain after/finished；运行前后 porcelain 均为空、HEAD=S_new：

| 日志 | 实际命令（摘要） | 结果 |
| --- | --- | --- |
| `r33-clean-00-worktree.txt` | worktree/HEAD/工具链/迁移数量证明 | HEAD=S_new，72 个迁移，porcelain 空，EXIT=0 |
| `r33-clean-pg-migrate.txt` | 一次性 `postgres:16-alpine`，V1..V72 psql 迁移 | **72/72 applied，66 tables，5 RESTRICT**，EXIT=0；容器已删除 |
| `r33-clean-r33-tests.txt` | `pytest tests/test_r33_ac7_evidence_export.py`（含集成） | **12 passed in 17.96s**，EXIT=0 |
| `r33-clean-python-unit.txt` | 既有 6 个单元文件 + R33 纯单元 `-m "not integration"` | **225 passed, 7 deselected in 31.62s**（基线 220 + 5），EXIT=0 |
| `r33-clean-python-integration.txt` | `-m integration tests/test_protection_integration.py tests/test_r33_ac7_evidence_export.py` | **103 passed, 5 deselected in 129.50s**（基线 96 + 7），EXIT=0 |
| `r33-clean-python-full.txt` | `pytest -q -rs -p no:cacheprovider` 全量 | **1510 passed, 14 skipped, 35 warnings in 414.12s**（基线 1498/14 skipped + 12 新增），EXIT=0；14 skipped 为 11 个既有跨语言驱动节点 + 3 个既有策略跑者跳过，与基线一致 |
| `r33-clean-ac7-rehearsal.txt` | `ac7_acceptance_check.py --rehearsal`（未配置环境） | 内置好样例 18/0 通过、故意损坏样例 14/4 拒绝，Rehearsal PASS，EXIT=0 |
| `r33-clean-ac7-preflight-unconfigured.txt` | `ac7_acceptance_check.py --preflight --expect-armed disarmed`（未配置环境） | **EXIT=1**（6 passed/7 failed，缺必需环境变量属预期），未输出任何环境变量值 |
| `r33-clean-connections-observed.txt` | 连接采样器（无自身连接） | 575 次采样，归属运行观测 `loopback=428`、`EXTERNAL=0`，RESULT PASS，EXIT=0 |
| `r33-clean-98-final.txt` | 最终状态（扫描前写入） | HEAD=S_new、cleanup 记录、各日志 EXIT 汇总，EXIT=0 |
| `r33-clean-99-zero-external-network.txt` | 零外网扫描（最后生成，唯一未扫描自身） | **RESULT: PASS**；扫描 10 份日志（含 98-final/connections），无外网主机/凭据/哨兵/密码；统一字段/HEAD/porcelain 全部 OK；EXIT=0 |

- 未运行项及原因：
  - **Java/Maven 回归未运行**：本轮未改任何 Java 源码、迁移或 `pom.xml`，源码提交仅 3 个非 Java 文件；按提示词「如 Java 未改，明确列为未重跑项并说明不适用」，不重跑 Maven（也满足 4 vCPU/16GB 同一时刻仅一个重型命令约束）。
  - Web/npm 构建未运行：无 `apps/web/` 改动，不适用。
  - 真实 Deepcoin Testnet/Demo 下单/触发单/真实网络未执行：本轮明确禁止，且缺少用户确认的测试环境/账户/资产/凭据注入/另行书面授权。
  - 既有跨语言 Python 驱动节点 11 个仍由 Java 驱动跳过、3 个策略跑者环境跳过（与第 32 轮基线一致，未新增跳过）。
- 已知限制与未验证项：
  - 真实 Deepcoin Testnet/Demo 的端点/触发单字段/clOrdId 接受性/触发语义/真实成交与手续费/余额与持仓变化/停用后交易所侧无新提交/真实波动下保护表现均未验证；AC-7 仍 `UNVERIFIED`，整体 6/7。
  - 本报告中的真实 PG 演练未启动 Java 进程：保护登记夹具镜像 Java `PositionProtectionRegistrar` 同事务字段/事件，但 Java 侧登记/停用端点本身未在本轮重新执行（Java 未改，沿用第 32 轮）；真实环境仍需 Java 服务与用户授权。
  - 离线演练中替身余额由假交易所自身成交按 `ctVal/仓位/手续费` 独立模拟更新（假服务器本身不自动变更余额）；已在测试与报告明确，不冒充真实交易所余额。
  - 导出器对快照/DB 采取严格 fail-closed（未知快照字段拒绝、`lastError` 过长/含 URL 拒绝、订单 `quantity` 必须等于 `contracts × contractValue`、非保护平仓部分成交拒绝等）；真实环境如遇未覆盖形态会明确失败而非静默补零。
  - 真实 AC-7 证据仍需操作者提供环境/账户/资产/脱敏外部快照并获书面授权后另行执行与评审；导出器不联网、不替代真实交易所事实证明。

## 六、后台任务与子代理台账

| 编号 | 类型 | 目的及写入范围 | 状态 | 结果/证据 |
| --- | --- | --- | --- | --- |
| B-R33-1 | 实施任务（本会话） | 新增导出器/测试/文档；写入 `scripts/e2e/`、`runtime/python/tests/`、`docs/superpowers/specs/` | 已完成 | 源码提交 `ad8ce71...` |
| B-R33-2 | 干净树证据运行（后台 shell 命令） | 运行 `r33-clean-evidence-runner.sh`；只在 `/tmp/r33-clean` 与临时容器/日志目录操作 | 已完成（exit 0，于 23:09:58 结束） | 10 份 clean 日志 + 采样器 + runner/sampler 脚本 |
| 无其他 | 子代理/后台任务 | 未派发子代理；未遗留后台任务 | - | `PIR-Inflight: []` |

交接时无运行中的后台任务或子代理；临时容器/worktree 已清理；`PIR-Inflight: []`。

## 七、修改文件清单（按路径）

- 源码/测试/文档（已随 S_new `ad8ce71` 提交推送）：
  - `scripts/e2e/ac7_evidence_export.py`（新增 1670 行）
  - `runtime/python/tests/test_r33_ac7_evidence_export.py`（新增 1395 行）
  - `docs/superpowers/specs/2026-12-22-ac7-acceptance-checklist.md`（+49 行，§4.4.1）
- 本轮交付（随报告/证据/state 提交推送）：
  - `pir/2026-12-13-001-crypto-trade-lifecycle/iterations/033/implementation-report.md`
  - `pir/2026-12-13-001-crypto-trade-lifecycle/iterations/033/evidence/r33-clean-evidence-runner.sh`
  - `pir/2026-12-13-001-crypto-trade-lifecycle/iterations/033/evidence/r33-conn-sampler.py`
  - `pir/2026-12-13-001-crypto-trade-lifecycle/iterations/033/evidence/r33-clean-00-worktree.txt`
  - `pir/2026-12-13-001-crypto-trade-lifecycle/iterations/033/evidence/r33-clean-pg-migrate.txt`
  - `pir/2026-12-13-001-crypto-trade-lifecycle/iterations/033/evidence/r33-clean-r33-tests.txt`
  - `pir/2026-12-13-001-crypto-trade-lifecycle/iterations/033/evidence/r33-clean-python-unit.txt`
  - `pir/2026-12-13-001-crypto-trade-lifecycle/iterations/033/evidence/r33-clean-python-integration.txt`
  - `pir/2026-12-13-001-crypto-trade-lifecycle/iterations/033/evidence/r33-clean-python-full.txt`
  - `pir/2026-12-13-001-crypto-trade-lifecycle/iterations/033/evidence/r33-clean-ac7-rehearsal.txt`
  - `pir/2026-12-13-001-crypto-trade-lifecycle/iterations/033/evidence/r33-clean-ac7-preflight-unconfigured.txt`
  - `pir/2026-12-13-001-crypto-trade-lifecycle/iterations/033/evidence/r33-clean-connections-observed.txt`
  - `pir/2026-12-13-001-crypto-trade-lifecycle/iterations/033/evidence/r33-clean-98-final.txt`
  - `pir/2026-12-13-001-crypto-trade-lifecycle/iterations/033/evidence/r33-clean-99-zero-external-network.txt`
  - `pir/2026-12-13-001-crypto-trade-lifecycle/state.yaml`（本轮 B 进度字段：IMPLEMENTING→READY_FOR_REVIEW/IMPLEMENTING、artifacts.implementation_report、workspace.current_revision=S_new、current_dirty_files=[]、next_action）
- 未触碰：`pir/.../iterations/013/evidence/r13-2-indicator-ref-attempt-4.txt`（保持未跟踪）；`iterations/032/` 及更早历史评审/实施报告、`history`、`plan.md` 已裁决结论、Java/迁移/Web 均未改。

## 八、工作区剩余改动

报告/证据/state 提交并推送后，工作区仅剩既有未跟踪文件 `pir/2026-12-13-001-crypto-trade-lifecycle/iterations/013/evidence/r13-2-indicator-ref-attempt-4.txt`（保留不触碰不提交）；其余 tracked 文件干净，`workspace.current_revision` 为 S_new `ad8ce71ccb03c9718458b16e4f8488434309c45c`，`current_dirty_files` 为 `[]`。等待 A 第 33 轮独立复核；A 复核后由 A 决定 AC-7 状态与是否下发后续轮次；**B 不自动开始下一轮**。
