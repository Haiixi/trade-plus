# Product close-the-loop — Design

**Date:** 2026-08-30  
**Slug:** `product-close-loops`  
**Status:** approved (user: 全部闭环)

## Scope (this delivery)

| Loop | Close as |
| --- | --- |
| Watchlist stars | Hydrate + toggle add/remove on overview & analysis |
| Mobile nav | Tabbar: 行情 / 自选 / 策略 / AI / 模拟 / 账户；任务走顶栏/抽屉 |
| Empty CTAs | Markets / watchlists / tasks / signals / agent-no-LLM |
| Tasks → strategy | Link `/strategies?id=` |
| Screening label | 「选标的」 |
| Book fusion signals | `GET …/strategy-books/{id}/signals` + Books UI panel |
| Binance verify | Default `live-verify: true` |
| LIVE product truth | UI + engine reject `:SWAP:` / non-SPOT for LIVE |
| Workers | `docker-compose` profile `workers` + `deploy/systemd` units |
| Risk table | Deferred: banner + LIVE SPOT MARKET gate (no full `risk_rules` schema this PR) |

## Non-goals (still deferred)

A-share LIVE, forgot-password, Capacitor native, full dialects, LISTEN-based execution.
