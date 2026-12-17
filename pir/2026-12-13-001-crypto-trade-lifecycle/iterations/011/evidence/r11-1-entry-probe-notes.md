# R11-1 入口探测断言调整说明（手写）

依据：`iterations/011/repair-prompt.md` R11-1、第 11 轮必达预期 B1/B3/B7，以及主会话在本轮准备期间的书面口径更新：
冻结审计文案的「暂停交易」个数改为 `total = 冻结前已存在的开启交易暂停数 + 冻结时导入的存量订阅数`；
`total > 0` 时输出 `；暂停交易 {total} 个（解冻后不自动恢复）`；导入数 `M > 0` 时再追加
`；其中冻结时导入存量订阅 {M} 个`；不再输出「暂停交易 0 个」；`M = 0` 时文案与第 10 轮一致。
早期任务说明里的「N 只数冻结前已存在的开启交易」「追加；冻结时导入存量订阅 M 个」已按该更新作废。

文件：`pir/2026-12-13-001-crypto-trade-lifecycle/iterations/011/evidence/r11-1-entry-probe.py`
（由 `iterations/010/evidence/r10-1-entry-probe.py` 复制改名，除下列 L1 段和新增只读 SQL helper 外，
L2–L4、R1–R4、D1–D4、X 对照与边界 A/B 的断言逐字未动。）

## 1. 新增只读 SQL helper（不改变任何断言，仅新增读取口径）

原第 10 轮 L1 只通过 HTTP 断言「首次 GET 列表恰 1 项」，无法区分该项来自「冻结事务导入」还是
「首次列表懒导入」，也无法确认冻结提交时（未列表前）交易已落库。为按 B1/B3 断言，新增：

- 文件：`r11-1-entry-probe.py` 第 428–491 行（`_pg_conn` 434、`pg_query_rows` 446、
  `db_tasks_for_account` 467、`db_task_events` 481）。
- 连接信息从隔离 `env.sh` 的 `PG_DSN` 解析 user/dbname/port，强制端口 `55432`；
  经 `docker exec -i tradepulse-paper-e2e-pg psql -X -v ON_ERROR_STOP=1 -tA -F '\t' -c` 只做 SELECT；
  不输出连接串与口令；失败只报 rc。
- 用途：读取 `trade_tasks`（origin/enabled/suspended_reason/execution_mode/amount/桶 publicId）
  与 `trade_task_logs` 的 `string_agg(event order by created_at,id)`。属于只读查询，不写库。

## 2. L1 断言调整（逐处）

| # | 位置（现文件行号） | 第 10 轮原断言 | 第 11 轮新断言 | 依据 |
|---|---|---|---|---|
| 1 | `run_r11_1_pre_boundary` 第 817–822 行（新增，原无） | 无（第 10 轮未检查冻结前交易表） | 「L1 冻结前只读 SQL：该账户下尚无交易行（存量订阅未建交易）」：`db_tasks_for_account(l1_acc)` 恰 0 条 | B1：冻结事务导入的是「尚无交易」的存量订阅；确认前置条件成立（02 节诊断表：冻结前无交易行） |
| 2 | 第 825–838 行（新增，原无） | 无（原只在列表 200 后断言 1 项，无法证明冻结时已导入） | 「L1 冻结提交后（未调用列表）只读 SQL 恰 1 条交易：origin=IMPORTED、enabled=true、suspendedReason=ACCOUNT_FROZEN、executionMode=AUTO、amount=1000、挂原资金桶」 | B1：冻结一个账户时，若其下有「ACTIVE、PAPER/LIVE、绑定本账户、尚无交易」的存量订阅，冻结事务内为每个建一条 IMPORTED 交易；金额/桶/执行方式与懒导入一致 |
| 3 | 第 839–845 行（新增，原无） | 无 | 「L1 冻结提交后（未调用列表）只读 SQL 日志序列为 IMPORTED、SUSPENDED」 | B1：日志依次 `IMPORTED`、`SUSPENDED` |
| 4 | 第 846–856 行（新增，原无） | 无（第 10 轮不检查冻结审计文案） | 「L1 冻结审计文案：暂停交易总数含导入（「暂停交易 1 个（解冻后不自动恢复）」+「其中冻结时导入存量订阅 1 个」，M=1），且不含「暂停交易 0 个」」 | B1 + 主会话口径更新：`total = 既有暂停数 + 导入数`；`；暂停交易 {total} 个（解冻后不自动恢复）`；M>0 时追加 `；其中冻结时导入存量订阅 {M} 个`；M=0 时与第 10 轮一致 |
| 5 | 第 857–865 行（原第 754–762 行） | 「L1 冻结后首次 GET /api/v1/trade-tasks 返回 200 且恰 1 项」 | 文案改为「L1 冻结后首次 GET /api/v1/trade-tasks 返回 200 且恰 1 项（不重复导入）」，断言本身不变（200 且恰 1 项） | B3：冻结之后任何时候第一次打开列表都显示这条暂停交易，且不重复导入 |
| 6 | 第 866–880 行（新增，原无） | 无（原仅取 `items[0].publicId`，不核对与冻结导入的是同一条、不核对列表视图状态） | 「L1 首次列表项即冻结时导入的那条交易：publicId 一致、status=PAUSED、pauseReason=ACCOUNT_FROZEN、accountStatus=FROZEN、origin=IMPORTED」 | B1/B3：列表视图 `status=PAUSED`、`pauseReason=ACCOUNT_FROZEN`；与冻结提交时 SQL 记录同一条 |
| 7 | 第 881–896 行（新增，原无） | 无（第 10 轮仅 L1 恢复成交后才再查列表 2 次） | 「L1 再次 GET 列表幂等：返回 200 仍恰 1 项且 publicId 一致；只读 SQL 仍 1 条交易、日志仍为 IMPORTED、SUSPENDED」 | B3：重复查询幂等（仍 1 条、日志不变） |
| 8 | 第 897–930 行（原第 763–799 行） | 原有 L1 详情/日志断言（IMPORTED、PAUSED、ACCOUNT_FROZEN、amount 1000、原桶、订阅 ACTIVE/PAPER、AUTO、日志恰 IMPORTED,SUSPENDED） | 断言内容未改，仅 `tasks["L1"]` 赋值移到首次列表项校验之后 | 保持原不变量不放宽 |
| 9 | 第 931–940 行（原第 800–809 行） | 原有解冻后仍 PAUSED/ACCOUNT_FROZEN/accountStatus=ACTIVE 断言 | 未改 | B2 |

L1 原有检查（第 10 轮 756–809 行）全部保留；新增的第 1–4、6–7 项只会更严，不会放宽。

## 3. 其它脚本的可疑断言排查结果（未修改）

### 3.1 `r11-1-trade-control.py`（纯改名，断言不变）

逐项检索 `冻结`、`暂停交易`、`存量`、`GET /api/v1/trade-tasks`、`import`、`audit`：
- 没有「冻结后交易表为空」「冻结不导入存量订阅」之类编码旧行为的断言；
- 冻结针对的是 A2 账户上已通过 `POST /api/v1/trade-tasks` 创建并 `enable` 的 T2（交易与订阅在冻结前已存在，
  冻结时 `importRunningSubscriptionsOnFreeze` 按 `existsBySubscriptionId` 跳过，M=0），
  其断言（T2 冻结后 PAUSED/ACCOUNT_FROZEN、SUSPENDED 日志、解冻后仍暂停、恢复后成交）与第 11 轮行为兼容；
- 脚本不对冻结审计文案做断言，因此口径更新不影响它；
- 结论：无需调整，未修改任何断言。

### 3.2 入口探测未修改的断言

- L2（导入先行再冻结）：M=0 场景，冻结前已有 1 条开启交易；新口径 `total=1+0=1`，断言
  `"暂停交易 1 个" in audit.detail` 仍成立（不要求子串独占）；日志 IMPORTED→SUSPENDED 不变。未改。
- 关于审计口径更新：L1（M=1）已按新文案断言 `暂停交易 1 个（解冻后不自动恢复）` + `其中冻结时导入存量订阅 1 个`；
  L2/D1–D4 的 M=0 场景文案与第 10 轮完全一致，原断言不需要改；不存在断言「暂停交易 0 个」的检查
  （D1/D2 的审计断言用正则取不到 N 时按 0 处理并与实际 0 比较，仍成立）。
- L3/L4（首次列表 ‖ 冻结并发）：断言双方 200、恰 1 条 IMPORTED 暂停交易、日志 IMPORTED,SUSPENDED、
  解冻后仍暂停。第 11 轮冻结事务先导入后列表懒导入在锁内幂等跳过，结果集合一致；未改。
- R1–R4（批量恢复）：与冻结导入无关；未改。
- D1–D4 + X（冻结与删除并发）：M=0 场景，审计断言 `re.search(r"暂停交易 (\d+) 个")` 与实际被暂停
  交易数比较；新口径 `total = 既有暂停数 + 0`，且 `total=0` 时不再出现「暂停交易」子串、正则取不到时
  `audit_n` 记为 0，与 `expected_n=0` 相符。未改。
- `l1_import_created_at = first_event_time(l1_logs, "IMPORTED")`（第 10 轮遗留变量）仍保留未使用，已保留原样，无断言影响。
- 顶部 docstring 已同步更新 L1 描述（非断言）。

### 3.3 发现但由主会话处理的冲突（仅记录）

- `iterations/010/evidence` 下的受保护测试 `r10c` L426 旧断言 `tradeTaskRepository.findByUserId(ctx.userId())`
  为空与 B1 冲突，主会话已批准并记录在 `r11-1-protected-r10c-change.txt`；本轮证据脚本不改 Java 测试。
- B7 响应错误码：`ErrorCode` 枚举无 `ACCOUNT_FROZEN`，按任务说明 B7 与当前后端实现使用
  `{"code":"VALIDATION_ERROR","message":"ACCOUNT_FROZEN","messageZh":"账户已冻结，暂不能开启自动交易，请先解冻账户"}`，
  422 精确匹配该响应体。
