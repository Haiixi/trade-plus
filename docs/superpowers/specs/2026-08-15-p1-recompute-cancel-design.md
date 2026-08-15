# TradePulse：指标重算可取消

**Status:** Approved（连续交付 2026-08-15）  
**Date:** 2026-08-15  
**Related:** [task center](2026-08-14-task-center-mvp-design.md)  
**API：** [2026-08-15-p1-recompute-cancel-api](../api/2026-08-15-p1-recompute-cancel-api.md)

## Goals

- `POST /api/v1/marketdata/indicators/recompute/{jobId}/cancel`：属主可将 `PENDING`/`RUNNING` 标为 `CANCELLED`。
- Worker 在每个 instrument×interval 循环间隙重读状态；若已 `CANCELLED` 则停止后续重算（不回滚已写指标）。
- 任务中心：重算任务在非终态显示「取消」，与回测对称。

## Non-goals

- 打断正在执行的单次 `indicatorService.recompute` 内部计算
- 删除已写入的 indicator 点

## Acceptance

- [x] API + 属主/他人 403/404；终态 409
- [x] Worker 协作停止单测或集成测
- [x] TasksPage 可取消重算；文案更新
