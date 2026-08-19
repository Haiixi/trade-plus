# TradePulse：P2 策略方言真转译

**Status:** Approved（连续交付 2026-08-19）  
**Date:** 2026-08-19  
**API：** [2026-08-19-p2-strategy-dialects-api](../api/2026-08-19-p2-strategy-dialects-api.md)

## 1. Goals

- 支持方言：`PYTHON` | `PINE_LIKE` | `PINE_SCRIPT` | `AISCRIPT`
- 非 PYTHON 经 runtime **转译**为 `def on_bar(ctx)`，落库 `executable_source`
- Runner / backtest 执行 `COALESCE(executable_source, source_text)`
- `resume`：任意方言只要 `transpileStatus=OK`

## 2. Non-goals

- 完整 TradingView Pine / `strategy.entry` 全量
- 独立非 Python 运行时、LLM 转译

## 3. Dialects

| 方言 | 源码 | 转译 |
| --- | --- | --- |
| PYTHON | `on_bar` | `executable_source = source_text`（ast 校验） |
| PINE_SCRIPT / PINE_LIKE | Pine 最小子集 | → Python |
| AISCRIPT | JSON IR | → Python |

Pine 子集：`//@version=5`、`ta.sma`/`ta.ema`、`ta.crossover`/`ta.crossunder` → BUY/SELL/FLAT。  
AISCRIPT：`{"kind":"sma_cross","fast":10,"slow":30}`（可 `ema_cross`）。

## 4. Acceptance

- [ ] V23 `executable_source`
- [ ] `POST /v1/transpile` + Java create/version
- [ ] PINE_SCRIPT / AISCRIPT 可 ACTIVE；超集报 unsupported
- [ ] FE 四方言 + 样例
