# Half-closed loops — API

**Slug:** `p4-live-risk-listen-streams`  
**Related:** [design](../specs/2026-08-30-p4-live-risk-listen-streams-design.md)

## PUT `/api/v1/paper/accounts/{publicId}/risk`

Body (all optional):

```json
{
  "maxOrderValue": "10000",
  "maxPositionValuePerInstrument": "50000",
  "maxTotalPositionValue": null,
  "maxOrdersPerMinute": 10
}
```

Empty string / null clears the corresponding numeric limit (except `maxOrdersPerMinute`, min 1).

## GET account detail

`AccountDetailResponse.risk` always present (defaults if row missing).
