# P4 Exchange LIVE + Fusion + Agent Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Bind user Binance/OKX API keys (encrypted), place LIVE orders with those keys, support configurable StrategyBook fusion in Python, and expose read-only Agent surfaces (MCP tools + OpenAI/Anthropic-compatible HTTP) in the Java process.

**Architecture:** `exchange` package stores connections + AES-GCM secrets; adapters sign REST requests in Java only. Fusion: Java stores book config; Python `POST /v1/fusion/apply` computes fused signal; Java may persist fused signal with `book_id`. Agent/MCP controllers are same Boot process; never return secrets.

**Tech Stack:** Java AES-GCM (`javax.crypto`), Binance/OKX signed REST (minimal place-order), FastAPI fusion, Spring MVC endpoints mimicking OpenAI chat.completions tools list + Anthropic messages tool list (thin adapters over the same service).

**Depends on:** P0–P3.

---

## File structure

| Path | Responsibility |
| --- | --- |
| `V5__exchange_books.sql` | exchange_* + strategy_books |
| `exchange/SecretCrypto.java` | AES-GCM seal/open |
| `exchange/ExchangeConnection*` | Entities/repos/service |
| `exchange/BinanceSignedClient.java` | LIVE spot order (testnet switchable) |
| `exchange/OkxSignedClient.java` | LIVE spot/swap minimal |
| `strategy/StrategyBook*` | Book + members |
| `runtime/python/.../fusion.py` | Policies |
| `agent/AgentQueryService.java` | Read models for tools |
| `mcp/McpController.java` | MCP-ish JSON tool list/call |
| `agent/OpenAiCompatibleController.java` | `/v1/chat/completions` tools bridge |
| `agent/AnthropicCompatibleController.java` | `/v1/messages` tools bridge |
| tests for crypto + fusion policies |

---

### Task 1: Schema + secret crypto

- [ ] **Step 1: `V5__exchange_books.sql`**

```sql
CREATE TABLE exchange_connections (
    id BIGSERIAL PRIMARY KEY,
    public_id UUID NOT NULL UNIQUE,
    user_id VARCHAR(64) NOT NULL,
    venue VARCHAR(32) NOT NULL,
    network VARCHAR(16) NOT NULL,
    label VARCHAR(128),
    permissions VARCHAR(128) NOT NULL,
    status VARCHAR(32) NOT NULL,
    last_verified_at TIMESTAMPTZ,
    last_error TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE exchange_secrets (
    id BIGSERIAL PRIMARY KEY,
    connection_id BIGINT NOT NULL UNIQUE REFERENCES exchange_connections(id),
    api_key_enc TEXT NOT NULL,
    api_secret_enc TEXT NOT NULL,
    passphrase_enc TEXT
);

CREATE TABLE strategy_books (
    id BIGSERIAL PRIMARY KEY,
    public_id UUID NOT NULL UNIQUE,
    user_id VARCHAR(64) NOT NULL,
    name VARCHAR(128) NOT NULL,
    asset_class VARCHAR(32) NOT NULL,
    fusion_policy VARCHAR(32) NOT NULL,
    config_json TEXT NOT NULL DEFAULT '{}',
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE strategy_book_members (
    id BIGSERIAL PRIMARY KEY,
    book_id BIGINT NOT NULL REFERENCES strategy_books(id),
    strategy_id BIGINT NOT NULL REFERENCES strategies(id),
    weight NUMERIC(18,8) NOT NULL DEFAULT 1,
    priority INT NOT NULL DEFAULT 0,
    UNIQUE (book_id, strategy_id)
);
```

- [ ] **Step 2: Failing test for AES-GCM roundtrip**

```java
@Test
void sealOpen_roundTrip() {
    SecretCrypto crypto = new SecretCrypto("tradepulse-dev-secret-key-32bytes!!");
    String sealed = crypto.seal("hello");
    assertNotEquals("hello", sealed);
    assertEquals("hello", crypto.open(sealed));
}
```

- [ ] **Step 3: Implement `SecretCrypto`** — random IV per seal, store `base64(iv||ciphertext||tag)`; key from `tradepulse.secrets.aes-key`.

- [ ] **Step 4: Commit** `feat: exchange schema and AES-GCM secret box`

---

### Task 2: Exchange connection lifecycle

- [ ] **Step 1: REST**

```
POST /api/v1/exchange/connections
  {userId, venue, network, label, apiKey, apiSecret, passphrase?, permissions}
GET  /api/v1/exchange/connections?userId=
POST /api/v1/exchange/connections/{publicId}/verify
DELETE /api/v1/exchange/connections/{publicId}
```

Rules:
- Encrypt secrets before save  
- Never echo apiSecret/passphrase in responses  
- `verify`: call venue account endpoint; if withdraw permission detected → status INVALID and reject ACTIVE  
- Support `network=MAINNET|TESTNET` (base URL switch)

- [ ] **Step 2: Manual verify against TESTNET keys if available; otherwise mock `SignedClient` in unit test returning balances.**

- [ ] **Step 3: Commit** `feat: user exchange API key integration`

---

### Task 3: LIVE order path

- [ ] **Step 1: Extend `ExecutionService.placeOrder(... mode)`**

- `PAPER` → existing PaperBroker  
- `LIVE` → require ACTIVE `ExchangeConnection` for user+venue+network; sign and place order; persist order/fill from venue response  

Minimal LIVE scope for P4 acceptance: **Binance SPOT MARKET** on TESTNET path. OKX stub can throw `UnsupportedOperationException` with clear message until implemented in same plan Task 3b.

- [ ] **Step 3b: OKX SPOT MARKET LIVE** (same interface) — implement or mark test `@Disabled` only if network blocked; prefer implement.

- [ ] **Step 2: REST** `POST /api/v1/orders` with `mode=LIVE|PAPER`.

- [ ] **Step 3: Acceptance** — PAPER still works; LIVE with invalid connection returns 400; LIVE with mocked client returns FILLED.

- [ ] **Step 4: Commit** `feat: LIVE execution via user exchange keys`

---

### Task 4: StrategyBook fusion

- [ ] **Step 1: Python failing tests**

```python
def test_priority_picks_higher():
    out = apply_fusion("PRIORITY", "{}", [
        {"strategyId": 1, "side": "BUY", "strength": 1, "priority": 1},
        {"strategyId": 2, "side": "SELL", "strength": 1, "priority": 10},
    ])
    assert out["side"] == "SELL"

def test_weight_votes_buy():
    out = apply_fusion("WEIGHT", "{}", [
        {"strategyId": 1, "side": "BUY", "strength": 1, "weight": 2},
        {"strategyId": 2, "side": "SELL", "strength": 1, "weight": 1},
    ])
    assert out["side"] == "BUY"
```

Implement policies: `WEIGHT`, `PRIORITY`, `VOTE`, `SAME_DIRECTION_SUM`, `CONFLICT_DROP` in `fusion.py`.

- [ ] **Step 2: FastAPI `POST /v1/fusion/apply`**

- [ ] **Step 3: Java book CRUD + optional run endpoint that gathers latest member signals and calls fusion; persist fused signal with `bookId`.**

- [ ] **Step 4: Commit** `feat: strategy book fusion policies`

---

### Task 5: Agent / MCP / dual protocol (read-only)

- [ ] **Step 1: `AgentQueryService` methods**

- list strategies / get backtest result / list candles summary / list exchange connections (**redacted**) / list signals  

- [ ] **Step 2: MCP controller**

```
GET  /mcp/v1/tools
POST /mcp/v1/tools/call   {name, arguments}
```

Tool names: `list_strategies`, `get_backtest_result`, `list_candles`, `list_exchange_connections`, `list_signals`.

- [ ] **Step 3: OpenAI-compatible thin endpoint**

`POST /openai/v1/chat/completions` — if `tools` present and message asks to call a tool, return `tool_calls` pointing at same AgentQueryService (no LLM required for P4: deterministic router that maps keyword → tool). Document that full LLM proxy is future work; P4 delivers **protocol shape + tool execution**.

- [ ] **Step 4: Anthropic-compatible thin endpoint**

`POST /anthropic/v1/messages` — same router, Anthropic tool_use shape.

- [ ] **Step 5: Security tests**

```java
@Test
void listExchangeConnections_neverReturnsSecretMaterial() {
    // create connection with secret
    // call agent tool
    // assert JSON string contains no raw apiSecret
}
```

- [ ] **Step 6: Commit** `feat: MCP and OpenAI/Anthropic read tool gateways`

---

## P4 acceptance checklist

- [ ] User can create/verify/revoke exchange connection; secrets encrypted at rest
- [ ] LIVE path refuses missing/invalid connection
- [ ] Fusion policies unit-tested; book can produce fused signal
- [ ] MCP tools list/call works; OpenAI + Anthropic endpoints return tool payloads
- [ ] No secret leakage in agent responses

## Self-review

1. README P4 items covered; DSL high-compat still out of scope.
2. Java holds keys; Python fusion has no secret parameters.
3. Protocol endpoints are compatibility shims — noted explicitly to avoid scope creep into full LLM proxy.
