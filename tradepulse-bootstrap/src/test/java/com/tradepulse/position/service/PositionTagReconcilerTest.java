package com.tradepulse.position.service;

import static org.assertj.core.api.Assertions.assertThat;
import static org.mockito.ArgumentMatchers.any;
import static org.mockito.ArgumentMatchers.eq;
import static org.mockito.Mockito.mock;
import static org.mockito.Mockito.never;
import static org.mockito.Mockito.times;
import static org.mockito.Mockito.verify;
import static org.mockito.Mockito.when;

import java.math.BigDecimal;
import java.time.Instant;
import java.util.ArrayList;
import java.util.List;
import java.util.Optional;

import org.junit.jupiter.api.Test;
import org.mockito.ArgumentCaptor;
import org.springframework.data.domain.Pageable;

import com.tradepulse.paper.domain.Position;
import com.tradepulse.paper.repo.PositionRepository;
import com.tradepulse.position.domain.Layer;
import com.tradepulse.position.domain.PositionPlan;
import com.tradepulse.position.domain.PositionTag;
import com.tradepulse.position.repo.PositionPlanRepository;
import com.tradepulse.position.repo.PositionTagRepository;

/** 持仓标签对账：同交易归属内按方向 / 桶匹配计划；多空两行层级 / 周期互不串。 */
class PositionTagReconcilerTest {

    private static final long USER_ID = 11L;
    private static final long ACCOUNT_ID = 21L;
    private static final long TRADE_A = 101L;
    private static final long TRADE_B = 202L;
    private static final String INSTRUMENT = "BINANCE:SPOT:ETHUSDT";

    private final PositionRepository positionRepository = mock(PositionRepository.class);
    private final PositionTagRepository positionTagRepository = mock(PositionTagRepository.class);
    private final PositionPlanRepository planRepository = mock(PositionPlanRepository.class);
    private final PositionTagReconciler reconciler =
            new PositionTagReconciler(positionRepository, positionTagRepository, planRepository);

    @Test
    void multiDirectionRowsUsePlanOfOwnDirection() {
        Position longRow = savedPosition(1L, "LONG", null);
        Position shortRow = savedPosition(2L, "SHORT", null);
        when(positionRepository.findAll(any(Pageable.class))).thenReturn(pageOf(longRow, shortRow));
        when(positionTagRepository.findByPositionId(any())).thenReturn(Optional.empty());
        PositionPlan longPlan = executedPlan(INSTRUMENT, "LONG", "POSITION", "10");
        PositionPlan shortPlan = executedPlan(INSTRUMENT, "SHORT", "SWING", "10");
        when(planRepository
                .findByAccountIdAndInstrumentIdAndStatusAndTradeTaskIdIsNullOrderByCreatedAtDesc(
                        eq(ACCOUNT_ID), eq(INSTRUMENT), eq("EXECUTED"), any(Pageable.class)))
                .thenReturn(List.of(longPlan, shortPlan));

        reconciler.reconcile();

        ArgumentCaptor<PositionTag> saved = ArgumentCaptor.forClass(PositionTag.class);
        verify(positionTagRepository, times(2)).save(saved.capture());
        PositionTag longTag = saved.getAllValues().get(0);
        PositionTag shortTag = saved.getAllValues().get(1);
        assertThat(longTag.getPositionId()).isEqualTo(1L);
        assertThat(longTag.getLayer()).isEqualTo(Layer.CORE.name());
        assertThat(longTag.getPeriod()).isEqualTo("POSITION");
        assertThat(shortTag.getPositionId()).isEqualTo(2L);
        assertThat(shortTag.getLayer()).isEqualTo(Layer.SATELLITE.name());
        assertThat(shortTag.getPeriod()).isEqualTo("SWING");
    }

    @Test
    void noMatchingDirectionSkipsTag() {
        Position shortRow = savedPosition(3L, "SHORT", null);
        when(positionRepository.findAll(any(Pageable.class))).thenReturn(pageOf(shortRow));
        when(positionTagRepository.findByPositionId(any())).thenReturn(Optional.empty());
        when(planRepository
                .findByAccountIdAndInstrumentIdAndStatusAndTradeTaskIdIsNullOrderByCreatedAtDesc(
                        eq(ACCOUNT_ID), eq(INSTRUMENT), eq("EXECUTED"), any(Pageable.class)))
                .thenReturn(List.of(executedPlan(INSTRUMENT, "LONG", "POSITION", "10")));

        reconciler.reconcile();

        verify(positionTagRepository, never()).save(any(PositionTag.class));
    }

    /**
     * V66 D3：同账户、同标的、同桶、同方向两笔交易各自按自己的计划打标签。
     * T1 计划更早（POSITION / 100），T2 计划更晚（SWING / 500），不得互相串用。
     */
    @Test
    void twoTradesInSameBucketGetOwnPlanTag() {
        Position rowA = savedPosition(11L, "LONG", TRADE_A);
        Position rowB = savedPosition(12L, "LONG", TRADE_B);
        rowA.setAllocationId(7L);
        rowB.setAllocationId(7L);
        when(positionRepository.findAll(any(Pageable.class))).thenReturn(pageOf(rowA, rowB));
        when(positionTagRepository.findByPositionId(any())).thenReturn(Optional.empty());

        PositionPlan planA = executedPlan(INSTRUMENT, "LONG", "POSITION", "100");
        planA.setTradeTaskId(TRADE_A);
        planA.setAllocationId(7L);
        PositionPlan planB = executedPlan(INSTRUMENT, "LONG", "SWING", "500");
        planB.setTradeTaskId(TRADE_B);
        planB.setAllocationId(7L);
        planB.setCreatedAt(Instant.now().plusSeconds(60));
        // T2 的计划比 T1 晚：查询按各自交易归属分别返回，不能共用全局最新一条
        when(planRepository.findByAccountIdAndInstrumentIdAndStatusAndTradeTaskIdOrderByCreatedAtDesc(
                eq(ACCOUNT_ID), eq(INSTRUMENT), eq("EXECUTED"), eq(TRADE_A), any(Pageable.class)))
                .thenReturn(List.of(planA));
        when(planRepository.findByAccountIdAndInstrumentIdAndStatusAndTradeTaskIdOrderByCreatedAtDesc(
                eq(ACCOUNT_ID), eq(INSTRUMENT), eq("EXECUTED"), eq(TRADE_B), any(Pageable.class)))
                .thenReturn(List.of(planB));

        reconciler.reconcile();

        ArgumentCaptor<PositionTag> saved = ArgumentCaptor.forClass(PositionTag.class);
        verify(positionTagRepository, times(2)).save(saved.capture());
        PositionTag tagA = saved.getAllValues().get(0);
        PositionTag tagB = saved.getAllValues().get(1);
        assertThat(tagA.getPositionId()).isEqualTo(11L);
        assertThat(tagA.getLayer()).isEqualTo(Layer.CORE.name());
        assertThat(tagA.getPeriod()).isEqualTo("POSITION");
        assertThat(tagA.getRiskAmount()).isEqualByComparingTo("100");
        assertThat(tagB.getPositionId()).isEqualTo(12L);
        assertThat(tagB.getLayer()).isEqualTo(Layer.SATELLITE.name());
        assertThat(tagB.getPeriod()).isEqualTo("SWING");
        assertThat(tagB.getRiskAmount()).isEqualByComparingTo("500");
        verify(planRepository, never())
                .findByAccountIdAndInstrumentIdAndStatusAndTradeTaskIdIsNullOrderByCreatedAtDesc(
                        any(), any(), any(), any());
    }

    /** 重复对账幂等：已有标签的持仓直接跳过，不重复写，也不重新选计划。 */
    @Test
    void repeatedReconcileIsIdempotentForTaggedPosition() {
        Position row = savedPosition(21L, "LONG", TRADE_A);
        row.setAllocationId(7L);
        when(positionRepository.findAll(any(Pageable.class))).thenReturn(pageOf(row));
        PositionTag existing = PositionTag.of(21L, Layer.CORE);
        existing.setPeriod("POSITION");
        existing.setRiskAmount(new BigDecimal("100"));
        when(positionTagRepository.findByPositionId(21L)).thenReturn(Optional.of(existing));

        reconciler.reconcile();
        reconciler.reconcile();

        verify(positionTagRepository, never()).save(any(PositionTag.class));
        verify(planRepository, never())
                .findByAccountIdAndInstrumentIdAndStatusAndTradeTaskIdOrderByCreatedAtDesc(
                        any(), any(), any(), any(), any());
    }

    /** 无归属旧持仓不得借用交易计划：只查 NULL 归属计划，查不到就不写标签。 */
    @Test
    void unownedPositionDoesNotUseTradePlan() {
        Position unowned = savedPosition(31L, "LONG", null);
        unowned.setAllocationId(7L);
        when(positionRepository.findAll(any(Pageable.class))).thenReturn(pageOf(unowned));
        when(positionTagRepository.findByPositionId(any())).thenReturn(Optional.empty());
        PositionPlan tradePlan = executedPlan(INSTRUMENT, "LONG", "POSITION", "100");
        tradePlan.setTradeTaskId(TRADE_A);
        tradePlan.setAllocationId(7L);
        when(planRepository
                .findByAccountIdAndInstrumentIdAndStatusAndTradeTaskIdIsNullOrderByCreatedAtDesc(
                        eq(ACCOUNT_ID), eq(INSTRUMENT), eq("EXECUTED"), any(Pageable.class)))
                .thenReturn(List.of());
        when(planRepository.findByAccountIdAndInstrumentIdAndStatusAndTradeTaskIdOrderByCreatedAtDesc(
                any(), any(), any(), any(), any())).thenReturn(List.of(tradePlan));

        reconciler.reconcile();

        verify(positionTagRepository, never()).save(any(PositionTag.class));
        verify(planRepository, never())
                .findByAccountIdAndInstrumentIdAndStatusAndTradeTaskIdOrderByCreatedAtDesc(
                        any(), any(), any(), any(), any());
    }

    private static Position savedPosition(Long id, String direction, Long tradeTaskId) {
        Position position = new Position(
                ACCOUNT_ID, INSTRUMENT, new BigDecimal("1"), new BigDecimal("100"), null);
        position.setId(id);
        position.setDirection(direction);
        position.setTradeTaskId(tradeTaskId);
        return position;
    }

    private static PositionPlan executedPlan(
            String instrument, String side, String period, String riskBudget) {
        String input = "{\"side\":\"" + side + "\",\"period\":\"" + period + "\",\"stop\":\"90\"}";
        PositionPlan plan = PositionPlan.draft(
                USER_ID, ACCOUNT_ID, instrument, "PRICE", input,
                "{\"riskBudget\":\"" + riskBudget + "\"}", "{\"allowed\":true}");
        plan.moveTo(PositionPlan.Status.EXECUTED);
        plan.setCreatedAt(Instant.now());
        return plan;
    }

    private static org.springframework.data.domain.Page<Position> pageOf(Position... positions) {
        return new org.springframework.data.domain.PageImpl<>(new ArrayList<>(List.of(positions)));
    }
}
