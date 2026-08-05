# P3 Backtest Refresh + Paper Broker Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Run strategy backtests whose results refresh as new candles arrive (Python writes PG), and support PAPER trading via an in-process PaperBroker in Java.

**Architecture:** Java creates `backtest_jobs` and notifies Python `POST /v1/backtest/start` with DB URL + strategy source. Python keeps in-memory job state, on each `POST /v1/backtest/on-bar` updates equity and **upserts** `backtest_results` / appends `backtest_equity_points`. Java only exposes read APIs. PaperBroker mutates `accounts` / `positions` / `orders` / `fills` for `mode=PAPER`.

**Tech Stack:** psycopg (Python), SQLAlchemy or raw SQL writes from Python, JPA read models in Java, Spring events for candle fan-out to running jobs.

**Depends on:** P0–P2.

---

## File structure

| Path | Responsibility |
| --- | --- |
| `V4__backtest_paper.sql` | backtest_* + accounts/positions/orders/fills |
| `backtest/*` | Java job create + read APIs + event fan-out |
| `execution/PaperBroker.java` | Simulated fills |
| `execution/ExecutionService.java` | Place paper orders |
| `api/BacktestController.java` | Start + get result |
| `api/PaperTradeController.java` | Paper account + order |
| `runtime/python/.../backtest_engine.py` | Job state + bar apply |
| `runtime/python/.../backtest_writer.py` | PG writes |
| `runtime/python/tests/test_backtest_engine.py` | Equity updates without DB |

---

### Task 1: Schema

- [ ] **Step 1: `V4__backtest_paper.sql`**

```sql
CREATE TABLE backtest_jobs (
    id BIGSERIAL PRIMARY KEY,
    public_id UUID NOT NULL UNIQUE,
    target_type VARCHAR(16) NOT NULL,
    target_id BIGINT NOT NULL,
    status VARCHAR(32) NOT NULL DEFAULT 'PENDING',
    instrument_id VARCHAR(64) NOT NULL,
    interval VARCHAR(16) NOT NULL DEFAULT '1m',
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE backtest_results (
    id BIGSERIAL PRIMARY KEY,
    job_id BIGINT NOT NULL UNIQUE REFERENCES backtest_jobs(id),
    equity NUMERIC(36,18) NOT NULL DEFAULT 0,
    pnl NUMERIC(36,18) NOT NULL DEFAULT 0,
    max_drawdown NUMERIC(36,18) NOT NULL DEFAULT 0,
    trade_count INT NOT NULL DEFAULT 0,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE backtest_equity_points (
    id BIGSERIAL PRIMARY KEY,
    job_id BIGINT NOT NULL REFERENCES backtest_jobs(id),
    ts TIMESTAMPTZ NOT NULL,
    equity NUMERIC(36,18) NOT NULL,
    UNIQUE (job_id, ts)
);

CREATE TABLE accounts (
    id BIGSERIAL PRIMARY KEY,
    public_id UUID NOT NULL UNIQUE,
    user_id VARCHAR(64) NOT NULL,
    mode VARCHAR(16) NOT NULL,
    asset_class VARCHAR(32) NOT NULL,
    currency VARCHAR(16) NOT NULL DEFAULT 'USDT',
    cash NUMERIC(36,18) NOT NULL DEFAULT 0,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE positions (
    id BIGSERIAL PRIMARY KEY,
    account_id BIGINT NOT NULL REFERENCES accounts(id),
    instrument_id VARCHAR(64) NOT NULL,
    quantity NUMERIC(36,18) NOT NULL DEFAULT 0,
    avg_price NUMERIC(36,18) NOT NULL DEFAULT 0,
    strategy_id BIGINT,
    UNIQUE (account_id, instrument_id, strategy_id)
);

CREATE TABLE orders (
    id BIGSERIAL PRIMARY KEY,
    public_id UUID NOT NULL UNIQUE,
    account_id BIGINT NOT NULL REFERENCES accounts(id),
    instrument_id VARCHAR(64) NOT NULL,
    side VARCHAR(16) NOT NULL,
    quantity NUMERIC(36,18) NOT NULL,
    price NUMERIC(36,18),
    status VARCHAR(32) NOT NULL,
    mode VARCHAR(16) NOT NULL,
    strategy_id BIGINT,
    book_id BIGINT,
    client_order_id VARCHAR(64),
    venue VARCHAR(32),
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE fills (
    id BIGSERIAL PRIMARY KEY,
    order_id BIGINT NOT NULL REFERENCES orders(id),
    quantity NUMERIC(36,18) NOT NULL,
    price NUMERIC(36,18) NOT NULL,
    fee NUMERIC(36,18) NOT NULL DEFAULT 0,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
```

- [ ] **Step 2: Commit** `feat: add backtest and paper trading schema`

---

### Task 2: Python backtest engine (TDD, no DB in unit test)

- [ ] **Step 1: Failing test**

```python
from tradepulse_runtime.backtest_engine import BacktestState

def test_buy_then_mark_to_market_increases_equity():
    state = BacktestState(cash=10_000, qty=0, avg_price=0)
    state.apply_signal("BUY", qty=1, price=100)
    state.mark(price=110)
    assert state.equity == 10_000 - 100 + 110
```

- [ ] **Step 2: Implement `BacktestState`** with `apply_signal`, `mark`, `max_drawdown` tracking.

- [ ] **Step 3: `backtest_writer.py`**

Functions:
- `upsert_result(conn, job_id, equity, pnl, max_dd, trade_count)`
- `insert_equity_point(conn, job_id, ts, equity)`

Use `psycopg` connection from URL passed at start. Add dependency to `pyproject.toml`: `psycopg[binary]>=3.2`.

- [ ] **Step 4: FastAPI**

```
POST /v1/backtest/start
POST /v1/backtest/on-bar
```

`start` stores job in module-level dict keyed by `jobId`, opens DB connection, seeds `backtest_results` row at equity=initialCash (default 10000).  
`on-bar` runs sandboxed strategy `on_bar`, applies signal, writes result + equity point.

- [ ] **Step 5: pytest + commit** `feat: python backtest engine and PG writer`

---

### Task 3: Java backtest orchestration (write path Python-only)

- [ ] **Step 1: Entities/repos for `BacktestJob` + read-only `BacktestResult`.**

- [ ] **Step 2: `BacktestService.start(strategyPublicId, instrumentId, interval)`**

- Insert job RUNNING  
- Call Python `/v1/backtest/start` with sqlalchemy/psycopg URL derived from JDBC  
- Replay last N candles from DB via `/v1/backtest/on-bar` oldest→newest  

- [ ] **Step 3: Listen `CandleUpdatedEvent`** — for each RUNNING job matching instrument+interval, call `/v1/backtest/on-bar`.

- [ ] **Step 4: Read API**

```
POST /api/v1/backtests
GET  /api/v1/backtests/{publicId}
GET  /api/v1/backtests/{publicId}/result
```

Java must **not** update `backtest_results` itself.

- [ ] **Step 5: Acceptance**

Start backtest → sync new binance candles → GET result `updatedAt` / equity changes.

- [ ] **Step 6: Commit** `feat: java backtest job fan-out and read APIs`

---

### Task 4: PaperBroker

- [ ] **Step 1: Failing unit test**

```java
@Test
void buyReducesCashAndOpensPosition() {
    PaperBroker broker = new PaperBroker(/* in-memory or @DataJpaTest */);
    // create account cash=1000
    // place BUY qty=1 price=100
    // assert cash=900, position qty=1
}
```

- [ ] **Step 2: Implement `PaperBroker.placeMarketOrder(accountId, instrumentId, side, qty, price, strategyId)`**

- Status FILLED immediately  
- Insert order + fill  
- Update cash/position  

Crypto rules for P3: no T+1; fee=0.  
A-share account `assetClass=CN_EQUITY`: reject if `qty` not integer share lot of 100 (minimal rule plugin method `supports(assetClass)`).

- [ ] **Step 3: REST**

```
POST /api/v1/paper/accounts  {userId, assetClass, cash}
POST /api/v1/paper/orders    {accountPublicId, instrumentId, side, quantity, price, strategyId?}
GET  /api/v1/paper/accounts/{publicId}
```

- [ ] **Step 4: Acceptance — paper buy then GET account shows position**

- [ ] **Step 5: Commit** `feat: paper broker for simulated fills`

---

## P3 acceptance checklist

- [ ] Backtest result rows written only by Python (verify by code ownership / no Java repository save on results)
- [ ] Running job equity updates after market sync
- [ ] Paper order fills and updates cash/position
- [ ] CN_EQUITY lot-size rule rejects qty=50

## Self-review

1. README: backtest refresh + Java read-only results + paper for both asset classes.
2. DB URL conversion JDBC→psycopg documented in `BacktestService`.
3. Fusion books not in this plan (P4).
