# P3.6 信号驱动 PAPER + 现网加固 实现计划

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** V10 `execution_json` + `PUT .../execution` + execution_engine 信号下单撮合 + 策略说明 Tab 配置 + `/paper` 策略归因；Task 0 加固现网。

**Architecture:** strategy_runner 写信号并发 `signal_created`；execution_engine LISTEN/sweep 后 INSERT `orders(NEW)`（价= candle close，`client_order_id=sig:{strategyPublicId}:{barTime}`），再走既有 `process_order`。Java 只维护配置与查询。

**Tech Stack:** Flyway V10、Spring Boot（strategy/paper）、Python `tradepulse_runtime.execution_engine`、Vite React（strategies + paper）。

**相关文档：** [design](../specs/2026-08-10-p3-paper-signal-design.md)、[api](../api/2026-08-10-p3-paper-signal-api.md)

## Global Constraints

- `execution_json`：`mode`=`OFF`|`PAPER`；PAPER 必填 `accountPublicId` + `qty`（字符串）
- 全自动；固定 qty；配置在策略说明 Tab
- 写单在 **execution_engine**；手动 PAPER API 不变（price 仍必填）
- `orders.price` 保持 NOT NULL（信号单写入 close）
- CN_STOCK：`PUT execution` 时 qty 须为 100 正整数倍，否则 **400**；撮合层保留 100 倍 REJECTED 防御
- `client_order_id`：`sig:{strategyPublicId}:{barTimeIso}`（ISO 用 UTC `Z`，与信号 `bar_time` 一致）
- 缺 candle / 配置错误 / 账户不匹配：**不建单** + 日志
- git commit：**仅在用户明确要求时执行**（本仓库约定）

## 文件地图

| 路径 | 职责 |
| --- | --- |
| `V10__candles_intraday_intervals_comment.sql` | 对齐远程已有 V10（COMMENT only） |
| `V11__strategy_execution_json.sql` | execution_json 列 + COMMENT |
| `scripts/create_runtime_executor_role.sql` | 补 SELECT signals/strategies；INSERT orders |
| `Strategy` + DTO/Controller/Service | execution 读写 |
| `OrderResponse` + PaperService | `strategyPublicId` |
| `execution_engine/signal_orders.py`（或 `db.py`+`main.py`） | 信号 → 意向单 |
| `apps/web/.../strategies` | 说明 Tab 表单 |
| `apps/web/.../paper` | 订单展示 strategy |
| `scripts/smoke_p3_paper_signal.py` | 冒烟 |
| README | 四 worker + 本刀 |

---

### Task 0: 现网加固

**Files:**
- Modify: `tradepulse-bootstrap/src/test/java/com/tradepulse/strategy/StrategyApiTest.java`
- Modify: `README.md`（四进程启动与角色）
- Modify: `tradepulse-bootstrap/scripts/create_runtime_executor_role.sql`（权限预留；可与 Task 3 同改）
- Modify: `tradepulse-bootstrap/scripts/create_runtime_sandbox_role.sql`（核对注释即可）

- [ ] **Step 1: 403 测试**

在 `StrategyApiTest` 增加：用户 A 创建策略；用户 B（若无第二用户则注册/用另一 seed；若仅单用户则创建临时用户或 skip 文档化）对 `POST .../versions` → **403**。

若测试库仅有一个 seed 用户：先 `POST /api/v1/auth/register` 第二个邮箱再 login，或复用既有「他人策略」测法（参考 `getDetail_otherUsersStrategy_returns403`）。

```java
@Test
void addVersion_otherUsersStrategy_returns403() throws Exception {
    // create strategy as seed user; login as other; POST versions → 403
}
```

- [ ] **Step 2: 跑测**

```bash
mvn -q -pl tradepulse-bootstrap -Dtest=StrategyApiTest#addVersion_otherUsersStrategy_returns403 test
```

Expected: PASS。

- [ ] **Step 3: README 四进程**

在 README 运行区补一小节表格/列表：

| 进程 | 命令要点 |
| --- | --- |
| collector | marketdata collector |
| strategy_runner | `python -m tradepulse_runtime.strategy_runner...`（按现有） |
| backtest | `python -m tradepulse_runtime.backtest.main` |
| execution_engine | `python -m tradepulse_runtime.execution_engine.main` |

注明 DSN：sandbox / backtest / executor 角色；缺失时可用 app DSN 冒烟。

- [ ] **Step 4: executor SQL 预检注释**

在 `create_runtime_executor_role.sql` 顶部 COMMENT：信号驱动需要 `SELECT signals, strategies` + `INSERT orders`（具体 GRANT 在 Task 3 补齐并执行 ops 说明）。

---

### Task 1: V10 + Java `PUT .../execution`

**Files:**
- Create: `tradepulse-bootstrap/src/main/resources/db/migration/V11__strategy_execution_json.sql`
- Ensure present: `V10__candles_intraday_intervals_comment.sql`（仓库对齐远程历史）
- Modify: `.../strategy/domain/Strategy.java`（`executionJson` 字段，类型可用 `String` + JSON 或 Hibernate JSON；跟仓库既有 JSONB 风格）
- Create: `UpdateExecutionRequest.java`、`ExecutionConfigResponse.java`
- Modify: `StrategyDetailResponse`（加 `execution`）
- Modify: `StrategyController`、`StrategyService`
- Modify: `StrategyApiTest`；必要时 `PaperApiTest` 无关可不动
- Inject: `AccountRepository`（或 paper 包只读查询）校验账户

**Interfaces:**
- Produces: `StrategyService.updateExecution(principal, publicId, UpdateExecutionRequest) → StrategyDetailResponse`
- HTTP: `PUT /api/v1/strategies/{publicId}/execution` → **200**

- [ ] **Step 1: 失败测试（无路由）**

```java
@Test
void updateExecution_paper_persistsOnDetail() throws Exception {
    // create ACTIVE strategy + PAPER account (same assetClass)
    // PUT execution {mode:PAPER, accountPublicId, qty:"100"}
    // expect 200, $.execution.mode PAPER, qty "100"
}

@Test
void updateExecution_cnStockQtyNotLot_returns400() throws Exception {
    // CN_STOCK strategy + account; qty "50" → 400
}

@Test
void updateExecution_live_returns400() throws Exception {
    // mode LIVE → 400
}
```

- [ ] **Step 2: 跑测确认失败** — 404/无 handler

- [ ] **Step 3: V11**

```sql
ALTER TABLE strategies
  ADD COLUMN IF NOT EXISTS execution_json JSONB NOT NULL DEFAULT '{"mode":"OFF"}';

COMMENT ON COLUMN strategies.execution_json IS
  '{"mode":"OFF|PAPER","accountPublicId":"<uuid>","qty":"<decimal>"}；engine 信号下单；P4 再扩 LIVE';
```

（勿再新增 V10；V10 已用于 candles interval COMMENT。）
- [ ] **Step 4: 实现 Service**

校验要点：
- `mode` OFF → 存 `{"mode":"OFF"}`（清账户/qty）
- `mode` PAPER → 账户存在、`userId` 匹配、`assetClass` 与策略一致、`qty>0`；CN_STOCK：`qty` 为整数且 `% 100 == 0`
- `LIVE` → 400
- 写 JSON 到 `execution_json`；`updatedAt=now`；可选 NOTIFY `strategy_changed`
- `StrategyDetailResponse.from` 解析 JSON → `execution` 对象

- [ ] **Step 5: Controller PUT**

- [ ] **Step 6: 全量 StrategyApiTest（含新用例）PASS**

---

### Task 2: OrderResponse 暴露 `strategyPublicId`

**Files:**
- Modify: `OrderResponse.java`、`PaperService.toOrderResponse`
- Modify: paper 前端 types + 订单表列
- Test: `PaperApiTest` 手动单 `strategyPublicId` null；若有信号单集成测可放 Task 4

- [ ] **Step 1: 扩展 record** 增加 `UUID strategyPublicId`（可 null）
- [ ] **Step 2: toOrderResponse** 若 `order.getStrategyId()!=null` 查 strategy.publicId
- [ ] **Step 3: PaperApiTest** 手动下单响应 `$.strategyPublicId` nullValue()
- [ ] **Step 4: Web paper 订单表** 增加「策略」列（无则显示 —）

---

### Task 3: execution_engine 信号 → 意向单

**Files:**
- Modify: `create_runtime_executor_role.sql`（GRANT）
- Modify: `execution_engine/db.py`、`main.py`
- Create: `execution_engine/signal_flow.py`（推荐独立模块）
- Test: `runtime/python/tests/test_execution_signal_flow.py`（可用 mock conn 或纯函数测 client_order_id / json 解析）

**Interfaces:**
- Produces: `handle_signal(conn, signal_row) -> None`（建单或 skip）
- `main`：每轮先 `drain_signals`（或 NOTIFY 唤醒），再 `claim_one` 订单

- [ ] **Step 1: GRANT**

```sql
GRANT SELECT ON TABLE signals, strategies, accounts TO runtime_executor;
GRANT INSERT ON TABLE orders TO runtime_executor;
-- sequences already partially granted; ensure orders_id_seq USAGE
```

- [ ] **Step 2: 单元测 client_order_id**

```python
def test_client_order_id_stable():
    assert client_order_id(pub, bar_time) == f"sig:{pub}:{iso_z(bar_time)}"
```

- [ ] **Step 3: `handle_signal` 逻辑**

1. Load strategy by `strategy_id`；非 ACTIVE → return  
2. Parse `execution_json`；mode!=PAPER → return  
3. Resolve account by `accountPublicId`；owner==strategy.user_id；assetClass 匹配  
4. Load candle close：`instrument_id, interval, open_time=bar_time`（或策略 interval + signal bar_time）  
5. INSERT order：`NEW`、`PAPER`、`strategy_id`、`price=close`、`qty`、`side`、`client_order_id`；冲突 UNIQUE → ignore  
6. 可选 `NOTIFY order_created`

- [ ] **Step 4: main 循环**

```python
# pseudo
pending = db.list_recent_unprocessed_signals(...)  # 或 LISTEN + 按 id 游标表省略：用「无对应 client_order_id」过滤
for sig in pending:
    handle_signal(conn, sig)
order = db.claim_one(...)
```

MVP 无游标表：周期性 `SELECT signals WHERE created_at > now()-interval '1 hour' ORDER BY id`，对每条尝试 INSERT … ON CONFLICT DO NOTHING。

- [ ] **Step 5: pytest 相关用例 PASS**

---

### Task 4: Web 说明 Tab + smoke

**Files:**
- Modify: `apps/web/src/features/strategies/types.ts`、`api.ts`、`StrategiesPage.tsx`（about 面板）
- Modify: paper types/UI（若 Task 2 未做完）
- Create: `runtime/python/scripts/smoke_p3_paper_signal.py`
- Modify: `README.md` 链接本刀 smoke
- Modify: design §7/§8 验收勾选

- [ ] **Step 1: `updateStrategyExecution` API 客户端**
- [ ] **Step 2: 说明 Tab 表单**

- mode select OFF/PAPER  
- PAPER 时：`fetchPaperAccounts` 过滤同 `assetClass`；qty input；保存按钮  
- 加载 detail.execution 预填  

- [ ] **Step 3: `tsc` / `npm run build`**
- [ ] **Step 4: smoke_p3_paper_signal.py**

流程：login → 建 PAPER 账户 → 建 ACTIVE 策略 → PUT execution → 插入/触发一根可产 BUY 的路径（或直接 INSERT signal + 跑 engine `handle_signal` + `process_order`）→ 断言订单 FILLED 且 `strategy_id` 非空。

- [ ] **Step 5: design 验收项打勾**

---

## Spec 覆盖自检

| Spec | Task |
| --- | --- |
| Task 0 加固 | 0 |
| V10 execution_json | 1 |
| PUT execution + Detail.execution | 1 |
| strategyPublicId on orders | 2 |
| engine 信号下单 | 3 |
| 说明 Tab + smoke | 4 |
| 无 LIVE / 半自动 | 全局 |
