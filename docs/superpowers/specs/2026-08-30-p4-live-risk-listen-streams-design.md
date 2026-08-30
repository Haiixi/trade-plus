# Half-closed loops (ops / LIVE) — Design

**Date:** 2026-08-30  
**Slug:** `p4-live-risk-listen-streams`  
**Status:** shipping

## Closes

1. **`risk_rules`** Flyway V26 + Java PUT account risk + engine/Java LIVE gates  
2. **`LISTEN signal_created`** in execution_engine (poll fallback remains)  
3. **User streams** follow `TRADEPULSE_LIVE_TRADING` by default (explicit `=0` to disable)

Workers compose/systemd + Book signals + LIVE SPOT were already closed in prior commits.
