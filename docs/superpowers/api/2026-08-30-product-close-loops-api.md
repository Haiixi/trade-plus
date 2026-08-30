# Product close-the-loop — API

**Date:** 2026-08-30  
**Slug:** `product-close-loops`  
**Related:** [design](../specs/2026-08-30-product-close-loops-design.md)

## GET `/api/v1/strategy-books/{publicId}/signals`

Auth: Bearer. Owner-only.

Query: `limit` optional (default 50, max 200).

Response:

```json
{
  "items": [
    {
      "instrumentId": "BINANCE:SPOT:BTCUSDT",
      "interval": "1m",
      "side": "BUY",
      "strength": "1",
      "barTime": "2026-08-30T04:00:00Z",
      "payload": {},
      "runnerId": "fusion-1",
      "createdAt": "2026-08-30T04:00:01Z"
    }
  ]
}
```

Only rows with `signals.book_id` = book.

## Config

`tradepulse.exchange.live-verify` default **true** (Binance verify pings exchange like OKX).
