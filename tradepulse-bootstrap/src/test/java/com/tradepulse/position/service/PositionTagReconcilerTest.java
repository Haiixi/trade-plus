package com.tradepulse.position.service;

import static org.assertj.core.api.Assertions.assertThat;
import static org.mockito.ArgumentMatchers.any;
import static org.mockito.ArgumentMatchers.eq;
import static org.mockito.Mockito.mock;
import static org.mockito.Mockito.never;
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

/** 持仓标签对账：多空两行各按自己方向的计划打标签（层级 / 周期互不串）。 */
class PositionTagReconcilerTest {

    private static final long USER_ID = 11L;
    private static final long ACCOUNT_ID = 21L;
    private static final String INSTRUMENT = "BINANCE:SPOT:ETHUSDT";

    private final PositionRepository positionRepository = mock(PositionRepository.class);
    private final PositionTagRepository positionTagRepository = mock(PositionTagRepository.class);
    private final PositionPlanRepository planRepository = mock(PositionPlanRepository.class);
    private final PositionTagReconciler reconciler =
            new PositionTagReconciler(positionRepository, positionTagRepository, planRepository);

    @Test
    void multiDirectionRowsUsePlanOfOwnDirection() {
        Position longRow = savedPosition(1L, "LONG");
        Position shortRow = savedPosition(2L, "SHORT");
        when(positionRepository.findAll(any(Pageable.class))).thenReturn(pageOf(longRow, shortRow));
        when(positionTagRepository.findByPositionId(any())).thenReturn(Optional.empty());
        PositionPlan longPlan = executedPlan(INSTRUMENT, "LONG", "POSITION");
        PositionPlan shortPlan = executedPlan(INSTRUMENT, "SHORT", "SWING");
        when(planRepository.findByAccountIdAndInstrumentIdAndStatusOrderByCreatedAtDesc(
                eq(ACCOUNT_ID), eq(INSTRUMENT), eq("EXECUTED"), any(Pageable.class)))
                .thenReturn(List.of(longPlan, shortPlan));

        reconciler.reconcile();

        ArgumentCaptor<PositionTag> saved = ArgumentCaptor.forClass(PositionTag.class);
        verify(positionTagRepository, org.mockito.Mockito.times(2)).save(saved.capture());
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
        Position shortRow = savedPosition(3L, "SHORT");
        when(positionRepository.findAll(any(Pageable.class))).thenReturn(pageOf(shortRow));
        when(positionTagRepository.findByPositionId(any())).thenReturn(Optional.empty());
        when(planRepository.findByAccountIdAndInstrumentIdAndStatusOrderByCreatedAtDesc(
                eq(ACCOUNT_ID), eq(INSTRUMENT), eq("EXECUTED"), any(Pageable.class)))
                .thenReturn(List.of(executedPlan(INSTRUMENT, "LONG", "POSITION")));

        reconciler.reconcile();

        verify(positionTagRepository, never()).save(any(PositionTag.class));
    }

    private static Position savedPosition(Long id, String direction) {
        Position position = new Position(
                ACCOUNT_ID, INSTRUMENT, new BigDecimal("1"), new BigDecimal("100"), null);
        position.setId(id);
        position.setDirection(direction);
        return position;
    }

    private static PositionPlan executedPlan(String instrument, String side, String period) {
        String input = "{\"side\":\"" + side + "\",\"period\":\"" + period + "\",\"stop\":\"90\"}";
        PositionPlan plan = PositionPlan.draft(
                USER_ID, ACCOUNT_ID, instrument, "PRICE", input, "{\"riskBudget\":\"10\"}", "{\"allowed\":true}");
        plan.moveTo(PositionPlan.Status.EXECUTED);
        plan.setCreatedAt(Instant.now());
        return plan;
    }

    private static org.springframework.data.domain.Page<Position> pageOf(Position... positions) {
        return new org.springframework.data.domain.PageImpl<>(new ArrayList<>(List.of(positions)));
    }
}
