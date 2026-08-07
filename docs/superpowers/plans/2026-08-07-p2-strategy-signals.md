# P2 策略发布 + 事件驱动信号 实现计划

> **Status:** Implementation complete on branch `p2-strategy-signals` (Tasks 1–7).

> **给执行代理：** 必须使用 `superpowers:subagent-driven-development`（推荐）或 `superpowers:executing-plans`，按任务逐步实现。步骤用复选框 `- [ ]` 跟踪。

**目标：** 按 [Approved P2 设计](../specs/2026-08-05-p2-strategy-signals-design.md) 与 [P2 API](../api/2026-08-01-p2-strategy-signals-api.md) 交付：用户保存 PYTHON 策略 → ACTIVE → 新 K 线经 PG NOTIFY/sweep 触发 strategy runner → 直写 `signals` → Java 只读查询。

**架构：** Java 薄门面（CRUD / pause·resume / 信号只读 / candles 落库后 `pg_notify`）；Python 长驻 `strategy_runner`（LISTEN + 30s sweep + 线程池跑 `on_bar`）；隔离靠 `runtime_sandbox` 账号（无密钥 / 最小权限），不靠每 bar spawn。

**技术栈：** JDK 25、Spring Boot 4.1、JPA、Flyway、PG；Python 3.12、psycopg3、asyncio、pytest；MockMvc / JUnit。

**已确认设计：** [2026-08-05-p2-strategy-signals-design](../specs/2026-08-05-p2-strategy-signals-design.md)（Approved 2026-08-07）  
**API：** [2026-08-01-p2-strategy-signals-api](../api/2026-08-01-p2-strategy-signals-api.md)  
**取代：** [旧 P2 计划](2026-08-01-p2-strategy-signals.md)（Java 每 bar HTTP + 写 signals，已 SUPERSEDED）

## 全局约束

- 迁移：**`V7__strategy.sql`**（V6 已是 candles 索引）
- `user_id` = JWT `AuthUserPrincipal.userId`（BIGINT FK）；禁止客户端传 `userId`
- 单策略绑定单一 `instrumentId` + `interval`；仅 `PYTHON` 可 ACTIVE；`PINE_LIKE` → ERROR + FAILED
- Java **禁止** 任何 `signals` INSERT/UPDATE/DELETE（grep 验收）
- runner：`EXEC_TIMEOUT=2s`；连续异常 ≥5 → `status=ERROR`；信号幂等 `(strategy_id, instrument_id, interval, bar_time)`
- `on_bar` 金额字段用十进制**字符串**；`FLAT`/非法返回不落库
- 建表 SQL 必须带 `COMMENT ON`（以 design §4 为准）
- 不做前端策略页、不做 HTTP transpile/on-bar、不做 Book/回测/下单

---

## 文件结构

| 路径 | 职责 |
| --- | --- |
| `tradepulse-bootstrap/.../db/migration/V7__strategy.sql` | strategies / versions / signals（表结构 only） |
| `tradepulse-bootstrap/scripts/create_runtime_sandbox_role.sql` | `runtime_sandbox` 角色与 GRANT（**运维脚本**，非 Flyway） |
| `.../strategy/domain/*` | Strategy、StrategyVersion、Signal 实体 |
| `.../strategy/repo/*` | Spring Data |
| `.../strategy/dto/request|response/*` | API DTO（record 优先） |
| `.../strategy/service/StrategyService.java` | CRUD、pause/resume、只读 signals |
| `.../strategy/service/PythonSyntaxValidator.java` | 调 `python3 -c` 或 ProcessBuilder 做 `ast.parse` |
| `.../strategy/api/StrategyController.java` | REST，返回 `ResponseEntity` |
| `.../marketdata/support/CandleNotifyPublisher.java` | 事务提交后 `pg_notify('candle_updated', …)` |
| `.../strategy/support/StrategyNotifyPublisher.java` | 状态变更后 `pg_notify('strategy_changed', …)` |
| `runtime/python/tradepulse_runtime/strategy_runner/` | runner 包（见 Task 5） |
| `runtime/python/tests/test_strategy_runner_*.py` | runner 单测 |
| `tradepulse-bootstrap/src/test/.../strategy/StrategyApiTest.java` | API 集成测 |

---

### Task 1: Flyway V7 + sandbox 角色

**涉及文件：**
- 创建：`tradepulse-bootstrap/src/main/resources/db/migration/V7__strategy.sql`
- 创建：`tradepulse-bootstrap/scripts/create_runtime_sandbox_role.sql`（**运维**，需 CREATEROLE；**不**写入 Flyway）

- [x] **步骤 1：写入 V7 表结构**

将 design §4.1 全文复制为 `V7__strategy.sql`（含全部 `COMMENT ON` 与唯一索引）。表名列名与 design 一致：`strategies`、`strategy_versions`、`signals`。**V7 不含 CREATE ROLE**（Flyway 应用账号通常无 CREATEROLE）。

- [x] **步骤 2：独立运维脚本建 sandbox 角色**

`create_runtime_sandbox_role.sql` 按 design §4.2 授予 `runtime_sandbox`（`SELECT` candles/instruments/strategies/versions；`INSERT` signals；`UPDATE` strategies 异常字段）。V7 迁移后、启动 runner 前由 DBA 执行：`psql … -v sandbox_password='…' -f tradepulse-bootstrap/scripts/create_runtime_sandbox_role.sql`。本地冒烟在角色未建时可用 app DSN（见 README）。

- [x] **步骤 3：启动迁移验证**

```bash
mvn -pl tradepulse-bootstrap -am -DskipTests spring-boot:run
# 确认 flyway_schema_history 含 V7；\dt strategies strategy_versions signals
```

- [x] **步骤 4：提交**

```bash
git add tradepulse-bootstrap/src/main/resources/db/migration/V7__strategy.sql \
  tradepulse-bootstrap/scripts/create_runtime_sandbox_role.sql
git commit -m "feat(strategy): add V7 strategies/signals schema and sandbox role script"
```

---

### Task 2: JPA 实体与 Repository

**涉及文件：**
- 创建：`.../strategy/domain/Strategy.java`、`StrategyVersion.java`、`Signal.java`
- 创建：`.../strategy/repo/StrategyRepository.java`、`StrategyVersionRepository.java`、`SignalRepository.java`

**约定（对齐本仓 Lombok 规则）：** 实体用 `@Getter` `@Setter` + `@NoArgsConstructor(access = PROTECTED)`；禁止 `@Data`。

- [x] **步骤 1：写实体**

`Strategy` 字段映射 design：`publicId` UUID、`userId` Long、`assetClass`、`instrumentId`、`barInterval`（Java 属性避免 `interval` 关键字，列名仍为 `interval`）、`status`、`errorCount`、`lastError`、时间戳。

`StrategyVersion`：`strategy` ManyToOne、`versionNo`、`dialect`、`sourceText`、`transpileStatus`、`transpileError`。

`Signal`：**只读用途**；映射全部列；无业务写方法被 Service 调用即可。

- [x] **步骤 2：Repository 方法**

```java
Optional<Strategy> findByPublicIdAndUserId(UUID publicId, Long userId);
List<Strategy> findByUserIdOrderByUpdatedAtDesc(Long userId);
List<Signal> findByStrategyIdOrderByBarTimeDesc(Long strategyId, Pageable pageable);
Optional<StrategyVersion> findTopByStrategyIdOrderByVersionNoDesc(Long strategyId);
```

- [x] **步骤 3：提交**

```bash
git add tradepulse-bootstrap/src/main/java/com/tradepulse/strategy/
git commit -m "feat(strategy): add JPA entities and repositories"
```

---

### Task 3: Strategy API（CRUD / pause / resume / 只读 signals）

**涉及文件：**
- 创建：`dto/request/CreateStrategyRequest.java`（record）
- 创建：`dto/response/StrategySummaryResponse.java`、`StrategyDetailResponse.java`、`StrategyListResponse.java`、`SignalResponse.java`、`SignalListResponse.java`
- 创建：`service/PythonSyntaxValidator.java`、`StrategyService.java`
- 创建：`api/StrategyController.java`
- 创建：`support/StrategyNotifyPublisher.java`
- 测试：`src/test/java/com/tradepulse/strategy/StrategyApiTest.java`

**接口契约：** 见 API 文档；`POST` → 201；越权 → 403 `FORBIDDEN`；pause/resume 非法状态 → 409 `CONFLICT`。

- [x] **步骤 1：先写失败测试（PINE_LIKE / PYTHON 语法错 / 越权骨架）**

```java
@Test
void create_pineLike_returnsErrorAndFailedTranspile() throws Exception {
    String token = loginAccessToken();
    mockMvc.perform(post("/api/v1/strategies")
            .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
            .contentType(MediaType.APPLICATION_JSON)
            .content("""
                {"name":"x","assetClass":"CN_STOCK","instrumentId":"CN:SPOT:000001.SZ",
                 "interval":"1d","dialect":"PINE_LIKE","sourceText":"//@version=5"}
                """))
        .andExpect(status().isCreated())
        .andExpect(jsonPath("$.status").value("ERROR"))
        .andExpect(jsonPath("$.latestVersion.transpileStatus").value("FAILED"));
}
```

（`instrumentId` 取库中已存在标的；测试连远程库时与 P1 一样用种子用户。）

- [x] **步骤 2：跑测确认失败**

```bash
mvn -pl tradepulse-bootstrap -Dtest=StrategyApiTest#create_pineLike_returnsErrorAndFailedTranspile test
```

期望：404 或 Bean 缺失导致失败。

- [x] **步骤 3：实现 Validator + Service + Controller**

`PythonSyntaxValidator.validate(sourceText)`：

```java
// ProcessBuilder: python3 -c "import ast,sys; ast.parse(sys.stdin.read())"
// stdin 写入 sourceText；exit 0 → OK，否则返回 stderr 摘要（截断 500 字）
```

`StrategyService.create` 伪码：

1. 校验 instrument 存在且 `assetClass` 一致，否则 404/400  
2. 新建 `Strategy`（userId=principal.getUserId()）+ `StrategyVersion` versionNo=1  
3. `dialect=PYTHON` → validate；OK → status ACTIVE + transpile OK；失败 → ERROR + FAILED + lastError  
4. `dialect!=PYTHON` → ERROR + FAILED + `PINE_LIKE not implemented`（文案含 not implemented）  
5. save；`StrategyNotifyPublisher.publish(publicId, status)`  
6. 返回 Detail（含 `sourceText`）

`pause`：仅 ACTIVE→PAUSED；`resume`：PAUSED/ERROR→ACTIVE 且 `errorCount=0`、`lastError=null`；均 NOTIFY。

`listSignals`：校验归属后 `signalRepository.find…` 映射为字符串 `strength`。

Controller 仅 `ResponseEntity`，包路径 `com.tradepulse.strategy.api`。

- [x] **步骤 4：补全测试并跑绿**

覆盖：PYTHON 合法 → ACTIVE；语法错 → ERROR；列表/详情；pause/resume；他人 publicId → 403；signals 空列表 200。

```bash
mvn -pl tradepulse-bootstrap -Dtest=StrategyApiTest test
```

- [x] **步骤 5：提交**

```bash
git add tradepulse-bootstrap/src/main/java/com/tradepulse/strategy/ \
  tradepulse-bootstrap/src/test/java/com/tradepulse/strategy/
git commit -m "feat(strategy): add strategy CRUD API with PYTHON validation"
```

---

### Task 4: candles 落库后 NOTIFY

**涉及文件：**
- 创建：`.../marketdata/support/CandleNotifyPublisher.java`
- 修改：所有写入 candles 的服务路径（`CandleService` 若无 upsert 则改 `CsvImportService`、`CryptoSyncService` 及任何 `candleRepository.save*` 聚合点）

- [x] **步骤 1：实现 Publisher**

```java
@Component
@RequiredArgsConstructor
public class CandleNotifyPublisher {
  private final EntityManager em;

  public void publishAfterCommit(String instrumentId, String interval, Instant openTime) {
    TransactionSynchronizationManager.registerSynchronization(new TransactionSynchronization() {
      @Override public void afterCommit() {
        String payload = /* JSON: instrumentId, interval, openTime ISO-8601 */;
        em.createNativeQuery("SELECT pg_notify('candle_updated', :p)")
          .setParameter("p", payload)
          .getSingleResult();
      }
    });
  }
}
```

注意：`afterCommit` 里若 `EntityManager` 已关，改用 `JdbcTemplate`/`DataSource` 新连接发 NOTIFY。

- [x] **步骤 2：在每笔 candle upsert 成功路径调用**

同一事务内多根 bar：可对**最新一根**发一次，或每根都发（runner 幂等）。P2 推荐：**每个被写入的 (instrumentId, interval, openTime) 发一次**。

- [x] **步骤 3：手工验证**

```sql
LISTEN candle_updated;
-- 触发一次 crypto sync 或 CSV 导入后应收到通知
```

- [x] **步骤 4：提交**

```bash
git add tradepulse-bootstrap/src/main/java/com/tradepulse/marketdata/
git commit -m "feat(marketdata): pg_notify candle_updated after candle writes"
```

---

### Task 5: Python strategy_runner 核心

**涉及文件：**
- 创建：
  - `runtime/python/tradepulse_runtime/strategy_runner/__init__.py`
  - `.../strategy_runner/sdk.py` — 解析 `on_bar` 返回值
  - `.../strategy_runner/executor.py` — 加载源码、超时执行
  - `.../strategy_runner/db.py` — psycopg 连接、读 bars/策略、写 signals、更新 error
  - `.../strategy_runner/registry.py` — ACTIVE 缓存
  - `.../strategy_runner/engine.py` — 处理单次 candle 事件
  - `.../strategy_runner/main.py` — asyncio LISTEN + sweep + 入口
- 修改：`runtime/python/pyproject.toml` — 增加 console script（可选）
- 测试：`runtime/python/tests/test_strategy_runner_sdk.py`、`test_strategy_runner_executor.py`

**环境变量：** `PG_DSN`（runtime_sandbox）、`RUNNER_ID`、`BARS_WINDOW=300`、`EXEC_TIMEOUT=2`、`SWEEP_INTERVAL_SEC=30`

- [x] **步骤 1：先写 SDK/Executor 单测（无 DB）**

```python
def test_up_bar_returns_buy():
    src = '''
def on_bar(ctx):
    b = ctx["bar"]
    if float(b["close"]) > float(b["open"]):
        return {"side": "BUY", "strength": "1.0", "reason": "up-bar"}
    return {"side": "FLAT"}
'''
    out = run_on_bar(src, ctx_up_bar())
    assert out["side"] == "BUY"

def test_invalid_return_is_flat():
    src = "def on_bar(ctx):\n    return 123\n"
    assert run_on_bar(src, ctx_up_bar()) is None  # FLAT → None

def test_timeout_raises():
    src = "import time\ndef on_bar(ctx):\n    time.sleep(5)\n    return None\n"
    with pytest.raises(TimeoutError):
        run_on_bar(src, ctx_up_bar(), timeout=0.2)
```

- [x] **步骤 2：跑测确认失败 → 实现 sdk/executor → 跑绿**

```bash
cd runtime/python && python -m pytest tests/test_strategy_runner_sdk.py tests/test_strategy_runner_executor.py -v
```

`run_on_bar`：`exec` 源码到独立 dict 模块命名空间；`ThreadPoolExecutor.submit(...).result(timeout=…)`；用 `normalize_signal(raw)` 把非法/FLAT 变成 `None`，合法则 `{"side","strength","payload"}`。

- [x] **步骤 3：实现 db + engine**

- `fetch_bars(instrument_id, interval, limit)` → 旧→新 list[dict]（数值转 str）  
- `fetch_active_strategies(instrument_id, interval)` → `[(strategy_id, source_text), …]` 取各策略最新 version  
- `insert_signals(rows)` → `INSERT … ON CONFLICT DO NOTHING`  
- `bump_error(strategy_id, message)` → `error_count+1`；若 ≥5 则 `status='ERROR'`  
- `clear` 不在 runner；resume 由 Java 做  

`engine.handle_candle(instrument_id, interval, open_time)`：

1. 拉 bars（窗口含当前 bar；若当前 open_time 不在结果中则 skip）  
2. 对每个 ACTIVE 策略 `run_on_bar`；异常 → bump_error  
3. 成功且非 None → 收集；批量 insert；可选 `NOTIFY signal_created`

- [x] **步骤 4：main 循环**

- 协程 A：`LISTEN candle_updated` + `LISTEN strategy_changed`（刷新 registry）  
- 协程 B：每 `SWEEP_INTERVAL_SEC`：对每个 ACTIVE `(instrument_id,interval)` 取 `max(open_time)`，若与内存 cursor 不同则 `handle_candle`  
- SIGTERM 优雅退出  

启动：

```bash
cd runtime/python
PG_DSN=postgresql://runtime_sandbox:...@host/tradepulse RUNNER_ID=local-1 \
  python -m tradepulse_runtime.strategy_runner.main
```

- [x] **步骤 5：提交**

```bash
git add runtime/python/
git commit -m "feat(runtime): add strategy_runner with LISTEN/sweep and on_bar sandbox"
```

---

### Task 6: 端到端验收脚本 / 集成测

**涉及文件：**
- 创建：`runtime/python/tests/test_strategy_runner_integration.py`（可用 pytest mark `integration`，默认跳过若无 `PG_DSN`）
- 或：`docs/superpowers/plans` 不放脚本；在 `runtime/python/scripts/smoke_p2_signal.py`

- [x] **步骤 1：冒烟步骤（手工或脚本）**

1. 启动 Java + runner  
2. `POST /api/v1/strategies` 阳线策略，标的选有数据的加密或 A 股  
3. 插入/ sync 一根收涨新 bar（或 NOTIFY 已有最新 bar）  
4. `GET .../signals` 在 2s 内见到 BUY  
5. 重复同一 NOTIFY → signals 行数不增加  
6. 策略 `while True: pass` → 多次触发后 status ERROR；resume 恢复  

- [x] **步骤 2：权限断言**

```sql
SET ROLE runtime_sandbox;
SELECT * FROM users;        -- 应失败
INSERT INTO signals (...);  -- 应成功（测完回滚或用测试行）
```

- [x] **步骤 3：grep 验收**

```bash
rg -n "signals" tradepulse-bootstrap/src/main/java/com/tradepulse/strategy -g '*.java'
# 仅允许 Entity/Repo/只读 Service；不得出现 save(signal)/persist.*Signal 写路径
```

- [x] **步骤 4：提交冒烟脚本与文档片段**

在 README「行情」后增加「策略（P2）」：如何起 runner、环境变量、验收勾选链到 design §8.2。

```bash
git add README.md runtime/python/
git commit -m "docs: P2 runner smoke notes and integration checks"
```

---

### Task 7: 收尾

- [x] **步骤 1：更新旧 plan 头部** 指向本文为唯一执行计划  
- [x] **步骤 2：路线图** 链接改为 `2026-08-07-p2-strategy-signals.md`  
- [x] **步骤 3：全量相关测试**

```bash
mvn -pl tradepulse-bootstrap -Dtest=StrategyApiTest test
cd runtime/python && python3 -m pytest tests/test_strategy_runner_sdk.py tests/test_strategy_runner_executor.py -v
```

- [x] **步骤 4：对照 design §8.2 打勾验收清单**

---

## Spec 覆盖自检

| Design 要求 | Task |
| --- | --- |
| V7 schema + COMMENT | T1 |
| runtime_sandbox 权限（含 UPDATE strategies） | T1 / T6 |
| Strategy CRUD / pause / resume / JWT | T3 |
| PYTHON 校验 / PINE_LIKE FAILED | T3 |
| Java 只读 signals | T3 / T6 grep |
| candle_updated NOTIFY | T4 |
| runner LISTEN + sweep + on_bar + 幂等 | T5 |
| 超时 / 连续 5 次 ERROR | T5 / T6 |
| 验收清单 | T6–T7 |

**无前端 Task**（design non-goal）。
