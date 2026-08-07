# P2 Strategy Publish + Event-Driven Signals Implementation Plan

> **⚠ SUPERSEDED（架构）**  
> 本文描述的「Java 每 bar HTTP + subprocess + Java 写 signals」已被  
> [2026-08-05-p2-strategy-signals-design](../specs/2026-08-05-p2-strategy-signals-design.md)（**Approved 2026-08-07**）整体替换。  
> **唯一执行计划：** [2026-08-07-p2-strategy-signals](2026-08-07-p2-strategy-signals.md)。**禁止按本文实现。**

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Let a user save a Python strategy (transpile via FastAPI), run it on each new candle in a process sandbox, and persist resulting signals in PostgreSQL from Java.

**Architecture:** Java owns strategy metadata + signal rows. On save, Java `POST {python}/v1/transpile`. On `CandleUpdatedEvent`, Java loads ACTIVE strategies, calls `POST /v1/strategy/on-bar`, writes `signals`. Python spawns a subprocess per on-bar with a minimal SDK (`on_bar(ctx) -> Signal`). `PINE_LIKE` transpile returns stub error or passthrough placeholder — full Pine is out of scope for P2.

**Tech Stack:** FastAPI, subprocess sandbox, JPA (`strategies`, `strategy_versions`, `signals`), Spring `@TransactionalEventListener(AFTER_COMMIT)`.

**Depends on:** P0, P1 (`CandleUpdatedEvent` exists).

---

## File structure

| Path | Responsibility |
| --- | --- |
| `V3__strategy.sql` | strategies / versions / signals |
| `strategy/*Entity.java` + repos | Persistence |
| `strategy/StrategyService.java` | Create + on-bar orchestration |
| `runtime/PythonRuntimeClient.java` | HTTP client |
| `api/StrategyController.java` | REST |
| `runtime/python/.../transpile.py` | Dialect → python |
| `runtime/python/.../strategy_sdk.py` | Context + Signal types |
| `runtime/python/.../sandbox.py` | Process isolation runner |
| `runtime/python/.../main.py` | Add `/v1/transpile`, `/v1/strategy/on-bar` |
| `runtime/python/tests/test_transpile.py` | PYTHON dialect |
| `runtime/python/tests/test_on_bar.py` | Sandbox signal |

---

### Task 1: Schema

- [ ] **Step 1: Add `V3__strategy.sql`**

```sql
CREATE TABLE strategies (
    id              BIGSERIAL PRIMARY KEY,
    public_id       UUID         NOT NULL UNIQUE,
    user_id         VARCHAR(64)  NOT NULL,
    name            VARCHAR(128) NOT NULL,
    asset_class     VARCHAR(32)  NOT NULL,
    status          VARCHAR(32)  NOT NULL DEFAULT 'DRAFT',
    created_at      TIMESTAMPTZ  NOT NULL DEFAULT NOW(),
    updated_at      TIMESTAMPTZ  NOT NULL DEFAULT NOW()
);

CREATE TABLE strategy_versions (
    id                   BIGSERIAL PRIMARY KEY,
    strategy_id          BIGINT NOT NULL REFERENCES strategies(id),
    version_no           INT NOT NULL,
    dialect              VARCHAR(32) NOT NULL,
    source_text          TEXT NOT NULL,
    transpiled_python    TEXT,
    transpile_status     VARCHAR(32) NOT NULL DEFAULT 'PENDING',
    transpile_error      TEXT,
    created_at           TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE (strategy_id, version_no)
);

CREATE TABLE signals (
    id              BIGSERIAL PRIMARY KEY,
    strategy_id     BIGINT,
    book_id         BIGINT,
    instrument_id   VARCHAR(64) NOT NULL,
    side            VARCHAR(16) NOT NULL,
    strength        NUMERIC(18, 8),
    bar_time        TIMESTAMPTZ,
    payload         TEXT,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
```

- [ ] **Step 2: Migrate + commit**

```bash
git add tradepulse-bootstrap/src/main/resources/db/migration/V3__strategy.sql
git commit -m "feat: add strategy and signals schema"
```

---

### Task 2: Python transpile + sandbox (TDD)

- [ ] **Step 1: Failing test — PYTHON dialect copies source**

```python
from tradepulse_runtime.transpile import transpile

def test_python_dialect_ok():
    result = transpile("PYTHON", "def on_bar(ctx):\n    return None\n")
    assert result["status"] == "OK"
    assert "def on_bar" in result["transpiledPython"]
```

- [ ] **Step 2: Run fail, then implement**

```python
# transpile.py
def transpile(dialect: str, source_text: str) -> dict:
    if dialect == "PYTHON":
        return {
            "contractVersion": "1",
            "status": "OK",
            "transpiledPython": source_text,
            "error": None,
        }
    if dialect == "PINE_LIKE":
        return {
            "contractVersion": "1",
            "status": "FAILED",
            "transpiledPython": None,
            "error": "PINE_LIKE not implemented in P2",
        }
    return {
        "contractVersion": "1",
        "status": "FAILED",
        "transpiledPython": None,
        "error": f"unsupported dialect {dialect}",
    }
```

- [ ] **Step 3: Failing on-bar test with buy signal strategy**

Strategy source used in test:

```python
def on_bar(ctx):
    if float(ctx["close"]) > float(ctx["open"]):
        return {"side": "BUY", "strength": "1.0", "reason": "up-bar"}
    return {"side": "FLAT", "strength": "0", "reason": "flat"}
```

`sandbox.run_on_bar(transpiled_python, bar_dict)` must return the dict from subprocess JSON on stdout.

- [ ] **Step 4: Implement sandbox**

Requirements:
- Write temp `.py` file wrapping user code + JSON stdin/stdout protocol
- `subprocess.run([...], timeout=2, env={...}, capture_output=True)`
- Do **not** grant network in env documentation; rely on process isolation + timeout
- Parse last JSON line from stdout

- [ ] **Step 5: Wire FastAPI routes**

```python
@app.post("/v1/transpile")
def v1_transpile(body: TranspileIn): ...

@app.post("/v1/strategy/on-bar")
def v1_on_bar(body: OnBarIn): ...
```

Both responses include `contractVersion: "1"`.

- [ ] **Step 6: pytest pass + commit**

```bash
cd runtime/python && PYTHONPATH=. pytest -v
git add runtime/python
git commit -m "feat: python transpile and sandboxed on_bar"
```

---

### Task 3: Java client + strategy API + signal persistence

- [ ] **Step 1: `PythonRuntimeClient` with `transpile` and `runBar` methods using `RestClient`.**

Request/response records must include `contractVersion`.

- [ ] **Step 2: Entities/repos for Strategy, StrategyVersion, Signal.**

- [ ] **Step 3: `StrategyService.create(userId, name, assetClass, dialect, sourceText)`**

Flow: save strategy → call transpile → save version status OK/FAILED → set strategy ACTIVE only if OK.

- [ ] **Step 4: `@TransactionalEventListener(AFTER_COMMIT)` on `CandleUpdatedEvent`**

For each ACTIVE CRYPTO strategy with OK version: call `runBar`; if side not `FLAT`, insert `signals` row (**Java writes signals**).

- [ ] **Step 5: REST**

```
POST /api/v1/strategies
GET  /api/v1/strategies?userId=
GET  /api/v1/strategies/{publicId}
GET  /api/v1/strategies/{publicId}/signals
```

Body example:

```json
{
  "userId": "u1",
  "name": "up-bar",
  "assetClass": "CRYPTO",
  "dialect": "PYTHON",
  "sourceText": "def on_bar(ctx):\n    return {'side':'BUY','strength':'1','reason':'x'} if float(ctx['close'])>float(ctx['open']) else {'side':'FLAT','strength':'0','reason':'f'}\n"
}
```

- [ ] **Step 6: End-to-end acceptance**

1. Start PG + Python + Java  
2. Create strategy via POST  
3. `POST /api/v1/marketdata/sync/binance?symbol=BTCUSDT&interval=1m&limit=5`  
4. `GET .../signals` contains at least one row when any bar closed up  

- [ ] **Step 7: Commit**

```bash
git commit -m "feat: strategy publish and candle-driven signals"
```

---

## P2 acceptance checklist

- [ ] PYTHON strategy saves with `transpile_status=OK`
- [ ] PINE_LIKE save yields FAILED version (explicit)
- [ ] Candle sync produces signals for ACTIVE strategies
- [ ] Signals table written by Java only

## Self-review

1. Matches README: dynamic strategy, event-driven SDK, Java signal persistence.
2. Pine full support deferred — stub only.
3. Listener uses AFTER_COMMIT so sandbox HTTP cannot join the candle TX.
