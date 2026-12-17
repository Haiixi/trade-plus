package com.tradepulse.position.service;

import static org.assertj.core.api.Assertions.assertThat;
import static org.mockito.ArgumentMatchers.any;
import static org.mockito.ArgumentMatchers.eq;
import static org.mockito.Mockito.mock;
import static org.mockito.Mockito.never;
import static org.mockito.Mockito.times;
import static org.mockito.Mockito.verify;
import static org.mockito.Mockito.when;

import java.time.Instant;
import java.util.List;
import java.util.Optional;
import java.util.UUID;

import org.junit.jupiter.api.Test;
import org.springframework.data.domain.Pageable;

import com.tradepulse.paper.domain.Order;
import com.tradepulse.paper.repo.OrderRepository;
import com.tradepulse.position.domain.PositionPlan;
import com.tradepulse.position.repo.PositionPlanRepository;

/** 计划生命周期对账：过期扫描置 EXPIRED；订单被拒 / 取消回退为 APPROVED 并写执行备注。 */
class PositionPlanReconcilerTest {

    private static final long USER_ID = 1L;
    private static final long ACCOUNT_ID = 2L;

    private final PositionPlanRepository planRepository = mock(PositionPlanRepository.class);
    private final OrderRepository orderRepository = mock(OrderRepository.class);
    private final PositionPlanReconciler reconciler = new PositionPlanReconciler(planRepository, orderRepository);

    private static PositionPlan plan(PositionPlan.Status status, Instant expiresAt) {
        PositionPlan plan = PositionPlan.draft(
                USER_ID,
                ACCOUNT_ID,
                "ETH-USDT",
                "PRICE",
                "{\"instrumentId\":\"ETH-USDT\",\"side\":\"LONG\",\"entry\":\"100\",\"stop\":\"90\",\"target\":\"120\",\"period\":\"INTRADAY\"}",
                "{\"qty\":\"1\"}",
                "{\"allowed\":true}");
        plan.moveTo(status);
        plan.setExpiresAt(expiresAt);
        return plan;
    }

    private static Order order(UUID publicId, String status, String rejectReason) {
        Order order = new Order(
                publicId,
                ACCOUNT_ID,
                "ETH-USDT",
                "BUY",
                new java.math.BigDecimal("1"),
                new java.math.BigDecimal("100"),
                status,
                "PAPER",
                "test-" + status,
                Instant.now().minusSeconds(600),
                Instant.now().minusSeconds(300));
        order.setRejectReason(rejectReason);
        return order;
    }

    // —— 过期扫描 ——

    @Test
    void expireScanMovesExpiredApprovedPlansToExpired() {
        PositionPlan plan = plan(PositionPlan.Status.APPROVED, Instant.now().minusSeconds(60));
        when(planRepository.findByStatusAndExpiresAtBefore(
                eq("APPROVED"), any(Instant.class), any(Pageable.class))).thenReturn(List.of(plan));
        when(planRepository.saveAll(any())).thenAnswer(inv -> inv.getArgument(0));

        reconciler.expirePlans();

        assertThat(plan.getStatus()).isEqualTo(PositionPlan.Status.EXPIRED.name());
        verify(planRepository).saveAll(List.of(plan));
    }

    @Test
    void expireScanLeavesValidApprovedPlansUntouched() {
        when(planRepository.findByStatusAndExpiresAtBefore(
                eq("APPROVED"), any(Instant.class), any(Pageable.class))).thenReturn(List.of());

        reconciler.expirePlans();

        verify(planRepository, never()).saveAll(any());
    }

    // —— 订单回退核对 ——

    @Test
    void rejectedOrderRevertsExecutedPlanToApprovedWithNote() {
        PositionPlan plan = plan(PositionPlan.Status.EXECUTED, Instant.now().plusSeconds(3600));
        plan.setId(101L);
        UUID orderPublicId = UUID.randomUUID();
        plan.setOrderPublicId(orderPublicId);
        when(planRepository.findByStatusAndCreatedAtAfterAndIdGreaterThanOrderByIdAsc(
                eq("EXECUTED"), any(Instant.class), eq(0L), any(Pageable.class))).thenReturn(List.of(plan));
        when(orderRepository.findByPublicIdIn(any()))
                .thenReturn(List.of(order(orderPublicId, "REJECTED", "余额不足")));

        reconciler.reconcileOrders();

        assertThat(plan.getStatus()).isEqualTo(PositionPlan.Status.APPROVED.name());
        assertThat(plan.getExecutionNote())
                .contains("订单被拒：余额不足")
                .contains("已回退为待执行，需重新预检");
    }

    /** 撤单为终态：计划置为 REJECTED 并写「订单已撤销：…；计划不再执行，不会补单」。 */
    @Test
    void cancelledOrderTerminatesExecutedPlanAsRejectedWithNote() {
        PositionPlan plan = plan(PositionPlan.Status.EXECUTED, Instant.now().plusSeconds(3600));
        plan.setId(102L);
        UUID orderPublicId = UUID.randomUUID();
        plan.setOrderPublicId(orderPublicId);
        when(planRepository.findByStatusAndCreatedAtAfterAndIdGreaterThanOrderByIdAsc(
                eq("EXECUTED"), any(Instant.class), eq(0L), any(Pageable.class))).thenReturn(List.of(plan));
        when(planRepository.findByStatusAndCreatedAtAfterAndIdGreaterThanOrderByIdAsc(
                eq("APPROVED"), any(Instant.class), eq(0L), any(Pageable.class))).thenReturn(List.of());
        when(orderRepository.findByPublicIdIn(any()))
                .thenReturn(List.of(order(orderPublicId, "CANCELLED", null)));

        reconciler.reconcileOrders();

        assertThat(plan.getStatus()).isEqualTo(PositionPlan.Status.REJECTED.name());
        assertThat(plan.getExecutionNote()).isEqualTo("订单已撤销：订单已取消；计划不再执行，不会补单");
    }

    /** 撤单且已过期：直接 EXPIRED，仍写撤单说明（替代旧「订单被拒」文案）。 */
    @Test
    void cancelledOrderOnExpiredPlanGoesStraightToExpired() {
        PositionPlan plan = plan(PositionPlan.Status.EXECUTED, Instant.now().minusSeconds(60));
        plan.setId(102L);
        UUID orderPublicId = UUID.randomUUID();
        plan.setOrderPublicId(orderPublicId);
        when(planRepository.findByStatusAndCreatedAtAfterAndIdGreaterThanOrderByIdAsc(
                eq("EXECUTED"), any(Instant.class), eq(0L), any(Pageable.class))).thenReturn(List.of(plan));
        when(planRepository.findByStatusAndCreatedAtAfterAndIdGreaterThanOrderByIdAsc(
                eq("APPROVED"), any(Instant.class), eq(0L), any(Pageable.class))).thenReturn(List.of());
        when(orderRepository.findByPublicIdIn(any()))
                .thenReturn(List.of(order(orderPublicId, "CANCELLED", null)));

        reconciler.reconcileOrders();

        assertThat(plan.getStatus()).isEqualTo(PositionPlan.Status.EXPIRED.name());
        assertThat(plan.getExecutionNote()).isEqualTo("订单已撤销：订单已取消；计划不再执行，不会补单");
    }

    /** F-08：存量 APPROVED 计划仍指向 CANCELLED 订单 → 同规则收口为终态 REJECTED；重复对账不变。 */
    @Test
    void legacyApprovedPlanPointingAtCancelledOrderIsSweptToRejected() {
        PositionPlan plan = plan(PositionPlan.Status.APPROVED, Instant.now().plusSeconds(3600));
        plan.setId(104L);
        UUID orderPublicId = UUID.randomUUID();
        plan.setOrderPublicId(orderPublicId);
        when(planRepository.findByStatusAndCreatedAtAfterAndIdGreaterThanOrderByIdAsc(
                eq("EXECUTED"), any(Instant.class), eq(0L), any(Pageable.class))).thenReturn(List.of());
        when(planRepository.findByStatusAndCreatedAtAfterAndIdGreaterThanOrderByIdAsc(
                eq("APPROVED"), any(Instant.class), eq(0L), any(Pageable.class))).thenReturn(List.of(plan));
        when(orderRepository.findByPublicIdIn(any()))
                .thenReturn(List.of(order(orderPublicId, "CANCELLED", "关闭交易撤销")));

        reconciler.reconcileOrders();

        assertThat(plan.getStatus()).isEqualTo(PositionPlan.Status.REJECTED.name());
        assertThat(plan.getExecutionNote())
                .isEqualTo("订单已撤销：关闭交易撤销；计划不再执行，不会补单");
        verify(planRepository).saveAll(List.of(plan));

        // 再次对账：REJECTED 不再命中，状态与说明保持不变
        when(planRepository.findByStatusAndCreatedAtAfterAndIdGreaterThanOrderByIdAsc(
                eq("APPROVED"), any(Instant.class), eq(0L), any(Pageable.class))).thenReturn(List.of());
        reconciler.reconcileOrders();
        assertThat(plan.getStatus()).isEqualTo(PositionPlan.Status.REJECTED.name());
        assertThat(plan.getExecutionNote())
                .isEqualTo("订单已撤销：关闭交易撤销；计划不再执行，不会补单");
    }

    @Test
    void noteImmediatelyWritesExecutionNoteWithoutChangingStatus() {
        PositionPlan plan = plan(PositionPlan.Status.APPROVED, Instant.now().plusSeconds(3600));
        plan.setId(105L);
        when(planRepository.findById(105L)).thenReturn(Optional.of(plan));

        reconciler.noteImmediately(105L, "交易已关闭，未执行计划");

        assertThat(plan.getStatus()).isEqualTo(PositionPlan.Status.APPROVED.name());
        assertThat(plan.getExecutionNote()).isEqualTo("交易已关闭，未执行计划");
        verify(planRepository).save(plan);
    }

    @Test
    void rejectImmediatelyWritesTerminalRejectedStateWithNote() {
        PositionPlan plan = plan(PositionPlan.Status.APPROVED, Instant.now().plusSeconds(3600));
        plan.setId(106L);
        when(planRepository.findById(106L)).thenReturn(Optional.of(plan));

        reconciler.rejectImmediately(106L, "原订单已撤销，未重复下单；计划不再执行");

        assertThat(plan.getStatus()).isEqualTo(PositionPlan.Status.REJECTED.name());
        assertThat(plan.getExecutionNote()).isEqualTo("原订单已撤销，未重复下单；计划不再执行");
        verify(planRepository).save(plan);
    }

    @Test
    void filledOrderKeepsPlanExecuted() {
        PositionPlan plan = plan(PositionPlan.Status.EXECUTED, Instant.now().plusSeconds(3600));
        plan.setId(103L);
        UUID orderPublicId = UUID.randomUUID();
        plan.setOrderPublicId(orderPublicId);
        when(planRepository.findByStatusAndCreatedAtAfterAndIdGreaterThanOrderByIdAsc(
                eq("EXECUTED"), any(Instant.class), eq(0L), any(Pageable.class))).thenReturn(List.of(plan));
        when(orderRepository.findByPublicIdIn(any()))
                .thenReturn(List.of(order(orderPublicId, "FILLED", null)));

        reconciler.reconcileOrders();

        assertThat(plan.getStatus()).isEqualTo(PositionPlan.Status.EXECUTED.name());
        assertThat(plan.getExecutionNote()).isNull();
        verify(planRepository, never()).saveAll(any());
    }

    /** 第一页满页（200 条）时用末条 id 继续取第二页；第二页里被拒订单的计划被正确回退。 */
    @Test
    void keysetPaginationContinuesToSecondPageWhenFirstPageFull() {
        // 第一页：满页 200 条、均无订单（id 1..200），占住第一页但不触发订单查询
        List<PositionPlan> firstPage = new java.util.ArrayList<>();
        for (long id = 1; id <= 200; id++) {
            PositionPlan plan = plan(PositionPlan.Status.EXECUTED, Instant.now().plusSeconds(3600));
            plan.setId(id);
            firstPage.add(plan);
        }
        // 第二页：1 条 EXECUTED 计划，订单被拒
        PositionPlan pending = plan(PositionPlan.Status.EXECUTED, Instant.now().plusSeconds(3600));
        pending.setId(201L);
        UUID orderPublicId = UUID.randomUUID();
        pending.setOrderPublicId(orderPublicId);
        Order rejected = order(orderPublicId, "REJECTED", "预检余额不足");

        when(planRepository.findByStatusAndCreatedAtAfterAndIdGreaterThanOrderByIdAsc(
                eq("EXECUTED"), any(Instant.class), eq(0L), any(Pageable.class))).thenReturn(firstPage);
        when(planRepository.findByStatusAndCreatedAtAfterAndIdGreaterThanOrderByIdAsc(
                eq("EXECUTED"), any(Instant.class), eq(200L), any(Pageable.class)))
                .thenReturn(List.of(pending));
        when(orderRepository.findByPublicIdIn(any())).thenReturn(List.of(rejected));

        reconciler.reconcileOrders();

        // 第二次查询的游标 = 第一页最后一条的 id
        verify(planRepository).findByStatusAndCreatedAtAfterAndIdGreaterThanOrderByIdAsc(
                eq("EXECUTED"), any(Instant.class), eq(200L), any(Pageable.class));
        verify(planRepository, times(2)).findByStatusAndCreatedAtAfterAndIdGreaterThanOrderByIdAsc(
                eq("EXECUTED"), any(Instant.class), any(Long.class), any(Pageable.class));
        assertThat(pending.getStatus()).isEqualTo(PositionPlan.Status.APPROVED.name());
        assertThat(pending.getExecutionNote()).contains("订单被拒：预检余额不足");
        verify(planRepository).saveAll(List.of(pending));
    }

    /** 一页不满：只查询一次，不发第二次。 */
    @Test
    void keysetPaginationStopsWhenPageNotFull() {
        PositionPlan plan = plan(PositionPlan.Status.EXECUTED, Instant.now().plusSeconds(3600));
        plan.setId(1L);
        when(planRepository.findByStatusAndCreatedAtAfterAndIdGreaterThanOrderByIdAsc(
                eq("EXECUTED"), any(Instant.class), eq(0L), any(Pageable.class))).thenReturn(List.of(plan));

        reconciler.reconcileOrders();

        verify(planRepository, times(1)).findByStatusAndCreatedAtAfterAndIdGreaterThanOrderByIdAsc(
                eq("EXECUTED"), any(Instant.class), any(Long.class), any(Pageable.class));
    }

    // —— execute 用的立即过期（独立事务，单元测试直接调用） ——

    @Test
    void expireImmediatelyMovesApprovedPlanToExpired() {
        PositionPlan plan = plan(PositionPlan.Status.APPROVED, Instant.now().minusSeconds(60));
        when(planRepository.findById(plan.getId())).thenReturn(Optional.of(plan));

        reconciler.expireImmediately(plan.getId());

        assertThat(plan.getStatus()).isEqualTo(PositionPlan.Status.EXPIRED.name());
        verify(planRepository).save(plan);
    }

    @Test
    void expireImmediatelyLeavesNonApprovedPlanUntouched() {
        PositionPlan plan = plan(PositionPlan.Status.EXECUTED, Instant.now().minusSeconds(60));
        when(planRepository.findById(plan.getId())).thenReturn(Optional.of(plan));

        reconciler.expireImmediately(plan.getId());

        assertThat(plan.getStatus()).isEqualTo(PositionPlan.Status.EXECUTED.name());
        verify(planRepository, never()).save(any());
    }
}
