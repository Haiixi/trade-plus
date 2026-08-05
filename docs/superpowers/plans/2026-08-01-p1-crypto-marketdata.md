# P1 Crypto Market Data Implementation Plan

> **Superseded（2026-08-03）：** 请改用 [2026-08-03-p1-marketdata-watchlist](2026-08-03-p1-marketdata-watchlist.md) 与 [设计](../specs/2026-08-02-p1-marketdata-watchlist-design.md)。本文档勿再执行。

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Persist normalized crypto candles from Binance and OKX public REST APIs, expose query API, and push the latest candle over WebSocket.

**Architecture:** Java `marketdata` package owns adapters, JPA entities, sync service, REST + WS. Application events (`CandleUpdatedEvent`) notify later phases. No Redis. REST-first (WS to exchange deferred).

**Tech Stack:** Spring Web, Spring Data JPA, Flyway `V2__marketdata.sql`, Spring WebSocket, JDK `RestClient`, Binance `/api/v3/klines`, OKX `/api/v5/market/candles`.

**Depends on:** P0 complete (app boots, PG up, Flyway works).

---

## File structure

| Path | Responsibility |
| --- | --- |
| `.../db/migration/V2__marketdata.sql` | `instruments`, `candles`, `audit_logs` |
| `.../marketdata/InstrumentEntity.java` | Instrument row |
| `.../marketdata/CandleEntity.java` | Candle row |
| `.../marketdata/InstrumentRepository.java` | JPA repo |
| `.../marketdata/CandleRepository.java` | JPA repo |
| `.../marketdata/CandleUpdatedEvent.java` | App event |
| `.../marketdata/MarketDataService.java` | Sync + query |
| `.../api/MarketDataController.java` | REST |
| `.../api/MarketDataWebSocketHandler.java` | WS push |
| `.../config/WebSocketConfig.java` | Register `/ws/marketdata` |
| `.../marketdata/MarketDataServiceTest.java` | Unit test with MockRestServiceServer or WireMock-free stub via subclass |

---

### Task 1: Flyway market data schema

**Files:**
- Create: `tradepulse-bootstrap/src/main/resources/db/migration/V2__marketdata.sql`

- [ ] **Step 1: Write migration**

```sql
CREATE TABLE instruments (
    id              BIGSERIAL PRIMARY KEY,
    instrument_id   VARCHAR(64)  NOT NULL UNIQUE,
    asset_class     VARCHAR(32)  NOT NULL,
    venue           VARCHAR(32)  NOT NULL,
    symbol          VARCHAR(64)  NOT NULL,
    base_currency   VARCHAR(32),
    quote_currency  VARCHAR(32),
    product_type    VARCHAR(32)  NOT NULL DEFAULT 'SPOT',
    created_at      TIMESTAMPTZ  NOT NULL DEFAULT NOW()
);

CREATE TABLE candles (
    id              BIGSERIAL PRIMARY KEY,
    instrument_id   VARCHAR(64)  NOT NULL,
    venue           VARCHAR(32)  NOT NULL,
    interval        VARCHAR(16)  NOT NULL,
    open_time       TIMESTAMPTZ  NOT NULL,
    open            NUMERIC(36, 18) NOT NULL,
    high            NUMERIC(36, 18) NOT NULL,
    low             NUMERIC(36, 18) NOT NULL,
    close           NUMERIC(36, 18) NOT NULL,
    volume          NUMERIC(36, 18) NOT NULL,
    UNIQUE (instrument_id, venue, interval, open_time)
);

CREATE INDEX idx_candles_lookup
    ON candles (instrument_id, venue, interval, open_time DESC);

CREATE TABLE audit_logs (
    id              BIGSERIAL PRIMARY KEY,
    actor           VARCHAR(128),
    action          VARCHAR(64)  NOT NULL,
    detail          TEXT,
    created_at      TIMESTAMPTZ  NOT NULL DEFAULT NOW()
);
```

- [ ] **Step 2: Migrate**

```bash
mvn -pl tradepulse-bootstrap spring-boot:run
```

Expected log: migrating to version `2`. Stop app.

- [ ] **Step 3: Commit**

```bash
git add tradepulse-bootstrap/src/main/resources/db/migration/V2__marketdata.sql
git commit -m "feat: add instruments and candles schema"
```

---

### Task 2: JPA entities and repositories

**Files:**
- Create entities + repos listed above

- [ ] **Step 1: Implement `InstrumentEntity` / `CandleEntity` with getters/setters matching column names (`instrument_id`, `open_time`, numeric OHLCV).**

- [ ] **Step 2: Implement repositories**

```java
public interface InstrumentRepository extends JpaRepository<InstrumentEntity, Long> {
    Optional<InstrumentEntity> findByInstrumentId(String instrumentId);
}

public interface CandleRepository extends JpaRepository<CandleEntity, Long> {
    List<CandleEntity> findTop100ByInstrumentIdAndVenueAndIntervalOrderByOpenTimeDesc(
            String instrumentId, String venue, String interval);

    Optional<CandleEntity> findByInstrumentIdAndVenueAndIntervalAndOpenTime(
            String instrumentId, String venue, String interval, Instant openTime);
}
```

- [ ] **Step 3: Commit**

```bash
git add tradepulse-bootstrap/src/main/java/com/tradepulse/marketdata
git commit -m "feat: add marketdata JPA model"
```

---

### Task 3: Sync service (Binance + OKX REST)

**Files:**
- Create: `MarketDataService.java`, `CandleUpdatedEvent.java`
- Modify: `application.yml` — add `tradepulse.marketdata.binance-rest` / `okx-rest`
- Modify: `TradePulseProperties` — nest `Marketdata` record

- [ ] **Step 1: Extend properties**

```java
public record TradePulseProperties(
        String contractVersion,
        PythonRuntime pythonRuntime,
        Marketdata marketdata
) {
    public record PythonRuntime(String baseUrl) {}
    public record Marketdata(String binanceRest, String okxRest) {}
}
```

```yaml
tradepulse:
  marketdata:
    binance-rest: https://api.binance.com
    okx-rest: https://www.okx.com
```

- [ ] **Step 2: Write failing test for instrument id formatting**

`MarketDataServiceTest.java`:

```java
@Test
void ensureInstrument_buildsStableId() {
    // use @DataJpaTest or pure unit: extract static helper
    assertEquals(
        "BINANCE:SPOT:BTCUSDT",
        MarketDataService.instrumentId("BINANCE", "SPOT", "BTCUSDT")
    );
}
```

Add package-visible helper:

```java
static String instrumentId(String venue, String productType, String symbol) {
    return venue + ":" + productType + ":" + symbol;
}
```

- [ ] **Step 3: Run test — fail then pass after helper exists**

```bash
mvn -pl tradepulse-bootstrap -Dtest=MarketDataServiceTest test
```

- [ ] **Step 4: Implement `syncBinanceKlines(symbol, interval, limit)` and `syncOkxCandles(instId, bar, limit)`**

Rules:
- Upsert by unique `(instrument_id, venue, interval, open_time)`
- Amounts as `BigDecimal` from string
- After save, `events.publishEvent(new CandleUpdatedEvent(latest))`
- Use `RestClient` (not deprecated RestTemplate)

Binance row: `[openTime, open, high, low, close, volume, ...]`  
OKX body: `{ "data": [ [ts, o, h, l, c, vol, ...], ... ] }`

- [ ] **Step 5: Manual sync against real public APIs (network required)**

Start app, then (via temporary controller from Task 4 or `curl` after Task 4):

```bash
curl -X POST 'http://localhost:8080/api/v1/marketdata/sync/binance?symbol=BTCUSDT&interval=1m&limit=5'
```

Expected: 200 + JSON list length > 0.

- [ ] **Step 6: Commit**

```bash
git add tradepulse-bootstrap/src/main/java/com/tradepulse/marketdata \
  tradepulse-bootstrap/src/main/java/com/tradepulse/config \
  tradepulse-bootstrap/src/main/resources/application.yml \
  tradepulse-bootstrap/src/test/java/com/tradepulse/marketdata
git commit -m "feat: sync Binance and OKX public klines"
```

---

### Task 4: REST + WebSocket

**Files:**
- Create: `api/MarketDataController.java`
- Create: `api/MarketDataWebSocketHandler.java`
- Create: `config/WebSocketConfig.java`
- Add dependency `spring-boot-starter-websocket` in module POM if missing

- [ ] **Step 1: Add websocket starter to `tradepulse-bootstrap/pom.xml`**

```xml
<dependency>
    <groupId>org.springframework.boot</groupId>
    <artifactId>spring-boot-starter-websocket</artifactId>
</dependency>
```

- [ ] **Step 2: Controller**

```java
@RestController
@RequestMapping("/api/v1/marketdata")
public class MarketDataController {
    // POST /sync/binance?symbol=&interval=&limit=
    // POST /sync/okx?symbol=&bar=&limit=
    // GET /candles?instrumentId=&venue=&interval=
}
```

Return DTOs with plain strings for decimals to avoid float JSON.

- [ ] **Step 3: WebSocket handler**

- Path: `/ws/marketdata`
- On `CandleUpdatedEvent`, broadcast JSON:
  `{"instrumentId":"...","venue":"...","interval":"...","openTime":"...","close":"..."}`

- [ ] **Step 4: Acceptance**

```bash
# terminal A
websocat ws://localhost:8080/ws/marketdata
# terminal B
curl -X POST 'http://localhost:8080/api/v1/marketdata/sync/binance?symbol=BTCUSDT&interval=1m&limit=3'
curl 'http://localhost:8080/api/v1/marketdata/candles?instrumentId=BINANCE:SPOT:BTCUSDT&venue=BINANCE&interval=1m'
```

Expected: GET returns candles; WS receives at least one message after sync.

- [ ] **Step 5: Commit**

```bash
git add tradepulse-bootstrap/pom.xml \
  tradepulse-bootstrap/src/main/java/com/tradepulse/api \
  tradepulse-bootstrap/src/main/java/com/tradepulse/config/WebSocketConfig.java
git commit -m "feat: expose marketdata REST and WebSocket"
```

---

## P1 acceptance checklist

- [ ] Flyway V2 applied
- [ ] Binance + OKX sync persist rows in `candles`
- [ ] GET candles returns data for `BINANCE:SPOT:BTCUSDT`
- [ ] WebSocket clients receive candle update events

## Self-review

1. Covers README P1 acceptance.
2. No Redis/MQ.
3. Event name `CandleUpdatedEvent` is the hook P2/P3 will listen to — do not rename later without updating those plans.
