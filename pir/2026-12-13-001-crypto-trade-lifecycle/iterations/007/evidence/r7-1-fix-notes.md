# PIR round 7 fix notes (F-07 / F-08 / F-09)

Date: 2026-12-15 UTC. Branch `features/261213-trend-smc-full-chain`, HEAD `be19862` (unchanged, nothing staged/committed).

## F-07 — opening guard at order-creation boundary

- New `tradepulse-bootstrap/src/main/java/com/tradepulse/position/service/TradePlanOpeningGuard.java` (66 lines):
  - `openingBlockReason(PositionPlan)` at lines 33–64; only applies when `plan.getTradeTaskId() != null` (line 36).
  - Trade missing → line 39 `关联交易不存在，未执行计划`.
  - `!task.isEnabled()` → line 42 `交易已关闭，未执行计划：关闭前的信号计划不再开仓`.
  - `task.getSuspendedReason() != null` → lines 44–50: `ACCOUNT_FROZEN` gives `交易已暂停（原因 ACCOUNT_FROZEN），未执行计划：请先解冻账户并恢复交易，恢复前的信号计划不再开仓`; other reasons give `交易已暂停（原因 <reason>），未执行计划：请先恢复交易，恢复前的信号计划不再开仓` (per coordinator refinement 1).
  - Signal freshness: when `plan.getSignalId() != null` and signal exists, uses `SignalPlanPoller.barClosedAt(signal)` (same helper as poller lines 1243–1256, fallback to `createdAt`) at line 55, and `TradeTaskLogRepository.findLatestEnabledAt(taskId)` falling back to `task.getCreatedAt()` at lines 56–57; if bar close is before effective time → lines 58–60 `信号早于交易本次生效时间（<effectiveAt>），未执行计划：请等待新的信号计划`.
- `PositionPlanService.java`:
  - New dependency `openingGuard` line 97.
  - In `doExecute` immediately before building the opening order (after the reverse-close-only branch return and after `ensurePermissionAllows`), lines 280–287: call guard, persist note via `planReconciler.noteImmediately(plan.getId(), openingBlock)` (REQUIRES_NEW), throw `conflict(...)` (HTTP 409, code `CONFLICT`). Existing pre-token checks/order untouched; close-only branch untouched; manual plans without trade task pass guard.
  - In `autoExecute` (lines 653–659) added the same guard before escalating DRAFT → APPROVED and calling `doExecute` to avoid the DRAFT → APPROVED save colliding with the REQUIRES_NEW note transaction and to guarantee 409 (CONFLICT, not RISK_LIMIT_BREACH so the consecutive rejection counter is unaffected). This is a deviation from the brief's literal "in doExecute only" wording; the guard also remains in `doExecute` as the authoritative boundary.
  - `approve` unchanged (per coordinator refinement 2).
- `PositionPlanReconciler.java`: added `noteImmediately(Long planId, String note)` lines 211–220, `@Transactional(propagation = REQUIRES_NEW)`, writes `executionNote` + `touch()` without changing status.

## F-08 — cancelled-order consistency

- `PositionPlanReconciler.java`:
  - `reconcileOrders()` lines 68–79 now runs two key-set paged passes: `reconcileExecutedOrders` (lines 80–116) and `sweepLegacyApprovedCancelled` (lines 117–143).
  - REJECTED orders keep old behavior (`revert`, lines 161–171): EXECUTED → APPROVED with note `订单被拒：<reason>；已回退为待执行，需重新预检` (expired → EXPIRED).
  - CANCELLED orders now call `terminateCancelled` (lines 176–188): note `订单已撤销：<reason or 订单已取消>；计划不再执行，不会补单`, status REJECTED (or EXPIRED if past `expiresAt`). `sweepLegacyApprovedCancelled` applies the same terminal state/note to APPROVED plans still pointing at a CANCELLED order; repeated runs are idempotent because REJECTED/EXPIRED plans leave the queried status sets.
  - `rejectImmediately(Long planId, String note)` lines 224–235 (`REQUIRES_NEW`): sets note and moves plan to REJECTED for re-execution of a cancelled/rejected-order plan.
- `PositionPlanService.java` lines 320–332: after `paperService.createOrder`, load the persisted order; if status CANCELLED or REJECTED, call `planReconciler.rejectImmediately(plan.getId(), "原订单已<撤销|被拒>，未重复下单；计划不再执行")` and throw `conflict("原订单已<撤销|被拒>，未重复下单：请等待新的信号计划或重新计算")` (HTTP 409 `CONFLICT`). Live orders (NEW/FILLED/PARTIALLY_FILLED) follow existing EXECUTED marking.

## F-09 — diagnosis for MANUAL shadow with context detail

- `TradeTaskDiagnosisService.java`:
  - `diagnose` passes `task`/`account` into `lastRejection` (line 183, signature lines 277–280).
  - MANUAL branch calls `manualShadowCheck(detail, at, task, account)` (line 297, implementation lines 320–347):
    - detail contains `账户已冻结` → level WARN, message `账户冻结，信号计划未自动执行：<detail>`, hint: if account still FROZEN → `解冻账户后点「恢复」；冻结期间的信号不会补单`; else if `task.suspendedReason == ACCOUNT_FROZEN` → `账户已解冻，点「恢复」后交易继续运行；冻结期间的信号不会补单`; else `查看「运行日志」页签了解详情`.
    - detail contains `交易未开启或已暂停` → level WARN, message `交易未开启或已暂停，信号计划未自动执行：<detail>`, hint `开启或恢复交易后只处理之后的信号；之前的计划不会补单`.
    - blank detail (true MANUAL mode) → old INFO wording unchanged (`执行方式为人工确认，信号生成计划后等待人工执行`).
  - Other shadow reasons untouched. No Web change needed (detail renders `message` / `hint` verbatim).

## Tests added / changed

- New `tradepulse-bootstrap/src/test/java/com/tradepulse/trade/TradePlanOpeningGuardApiTest.java` (12 tests, real Spring MockMvc + Testcontainers + real poller):
  - F-07: `f07_manualPlanAfterDisableAndReenableIsRejected` (a+b), `f07_pausedTradeBlocksExecuteAfterUnfreeze` (c), `f07_pausedTradeBlocksAutoExecute` (d), `f07_resumedTradeBlocksOldPlan` (e), `f07_freshManualSignalAfterResumeExecutes` and `f07_freshAutoSignalAfterResumeExecutes` (f positive controls), `f07_manualPlanWithoutTradeTaskStillExecutes` (g), `f07_closeOnlyStillExecutesWhileTradeDisabled` (h), `f07_tokenIssuedBeforeDisableIsRejected` (i).
  - F-08: `f08_cancelledOrderReconcileTerminatesPlanAndRepeatIsIdempotent`, `f08_reExecutingApprovedPlanWithCancelledOrderReturnsConflict`, `f08_legacyApprovedPlanPointingAtCancelledOrderIsSwept`.
- `PositionPlanReconcilerTest.java`: replaced the old assertion that a CANCELLED order on an expired plan yields note `订单被拒：订单已取消` with `cancelledOrderOnExpiredPlanGoesStraightToExpired` asserting the new cancelled-termination note (justification: CANCELLED is now terminal with `订单已撤销：…` wording; EXPIRED on expired plans is preserved). Added `cancelledOrderTerminatesExecutedPlanAsRejectedWithNote`, `legacyApprovedPlanPointingAtCancelledOrderIsSweptToRejected`, `noteImmediatelyWritesExecutionNoteWithoutChangingStatus`, `rejectImmediatelyWritesTerminalRejectedStateWithNote`. Existing REJECTED→APPROVED tests kept and passing.
- `TradeTaskDiagnosisServiceTest.java`: added 4 tests `frozenAccountManualShadowExplainsFreezeAndResume`, `unfrozenButPausedManualShadowAdvisesExplicitResume`, `trueManualShadowKeepsOldInfoWording`, `disabledTradeManualShadowWarnsNoBackfill`.
- `PositionPlanServiceTest.java`: only constructor wiring updated to pass mocked `TradePlanOpeningGuard` (no behavior expectations changed).

## Docs

Updated `docs/superpowers/specs/2026-11-29-strategy-alert-position-risk-design.md` §6.4 lines 265–272 and `docs/superpowers/api/2026-11-29-strategy-alert-position-risk-api.md` lines 95, 98, 114–116, 455 with the new 409 rejections, terminal REJECTED for cancelled orders, and the new execution guard wording.
Note: no stage document under `docs/superpowers/` describes the trade-task diagnosis endpoint (`LAST_REJECTION` / `运行诊断`); only the requirements reference `docs/references/requirements/2026-12-09-account-trade-management-requirements.md` mentions it generically. Per the brief, no new stage doc was created; the diagnosis wording change is documented only in these fix notes.
