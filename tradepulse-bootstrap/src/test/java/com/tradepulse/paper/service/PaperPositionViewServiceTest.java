package com.tradepulse.paper.service;

import static org.assertj.core.api.Assertions.assertThat;
import static org.mockito.ArgumentMatchers.any;
import static org.mockito.ArgumentMatchers.eq;
import static org.mockito.Mockito.mock;
import static org.mockito.Mockito.never;
import static org.mockito.Mockito.verify;
import static org.mockito.Mockito.when;

import java.math.BigDecimal;
import java.time.Instant;
import java.util.List;
import java.util.Optional;
import java.util.UUID;

import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import org.springframework.data.domain.PageRequest;

import com.tradepulse.marketdata.repo.InstrumentRepository;
import com.tradepulse.paper.domain.Account;
import com.tradepulse.paper.domain.Position;
import com.tradepulse.paper.dto.response.PositionResponse;
import com.tradepulse.paper.repo.FillRepository;
import com.tradepulse.paper.repo.PositionRepository;
import com.tradepulse.position.domain.PositionPlan;
import com.tradepulse.position.repo.PositionPlanRepository;
import com.tradepulse.position.repo.StrategyAllocationRepository;
import com.tradepulse.position.service.AccountValuationService;
import com.tradepulse.trade.domain.TradeTask;
import com.tradepulse.trade.repo.TradeTaskRepository;

import tools.jackson.databind.json.JsonMapper;

/**
 * 持仓实时视图的止损止盈来源（V66 D3 / R18-2）：有归属持仓只查本交易归属的计划，
 * 无归属持仓只查 NULL 归属计划；调用的是仓库层先过滤后 LIMIT 的归属查询，不取全局列表再内存过滤。
 */
class PaperPositionViewServiceTest {

    private static final long USER_ID = 9L;
    private static final long ACCOUNT_ID = 7L;
    private static final long TRADE_A = 501L;
    private static final long TRADE_B = 502L;
    private static final String INSTRUMENT = "BINANCE:SPOT:ETHUSDT";

    private final PositionRepository positionRepository = mock(PositionRepository.class);
    private final InstrumentRepository instrumentRepository = mock(InstrumentRepository.class);
    private final FillRepository fillRepository = mock(FillRepository.class);
    private final PositionPlanRepository planRepository = mock(PositionPlanRepository.class);
    private final StrategyAllocationRepository allocationRepository = mock(StrategyAllocationRepository.class);
    private final AccountValuationService valuationService = mock(AccountValuationService.class);
    private final TradeTaskRepository tradeTaskRepository = mock(TradeTaskRepository.class);
    private final PaperPositionViewService viewService = new PaperPositionViewService(
            positionRepository,
            instrumentRepository,
            fillRepository,
            planRepository,
            allocationRepository,
            valuationService,
            tradeTaskRepository,
            JsonMapper.builder().build());

    private final Account account = mock(Account.class);
    private final FillRepository.FillSummary emptyFills = mock(FillRepository.FillSummary.class);

    @BeforeEach
    void setUp() {
        when(account.getId()).thenReturn(ACCOUNT_ID);
        when(account.getCurrency()).thenReturn("USDT");
        when(valuationService.latestClose(INSTRUMENT)).thenReturn(Optional.of(new BigDecimal("100")));
        when(valuationService.markPrice(INSTRUMENT)).thenReturn(Optional.empty());
        when(instrumentRepository.findByInstrumentId(INSTRUMENT)).thenReturn(Optional.empty());
        when(allocationRepository.findById(any())).thenReturn(Optional.empty());
        when(emptyFills.getFillCount()).thenReturn(0L);
    }

    @Test
    void ownedPositionReadsStopTargetFromOwnTradePlanViaScopedQuery() {
        Position rowA = new Position(
                ACCOUNT_ID, INSTRUMENT, new BigDecimal("1"), new BigDecimal("100"), null);
        rowA.setId(101L);
        rowA.setDirection("LONG");
        rowA.setAllocationId(1L);
        rowA.setTradeTaskId(TRADE_A);
        when(positionRepository.findByAccountIdOrderByInstrumentIdAsc(ACCOUNT_ID))
                .thenReturn(List.of(rowA));

        TradeTask taskA = TradeTask.of(
                UUID.randomUUID(), USER_ID, "交易A", ACCOUNT_ID, 1L, 1L, INSTRUMENT, "1h",
                new BigDecimal("5000"), TradeTask.MODE_AUTO, TradeTask.ORIGIN_MANUAL);
        taskA.setId(TRADE_A);
        when(tradeTaskRepository.findAllById(List.of(TRADE_A))).thenReturn(List.of(taskA));
        when(fillRepository.summarizeByAccountAndInstrumentAndDirectionAndTradeTask(
                ACCOUNT_ID, INSTRUMENT, "LONG", TRADE_A)).thenReturn(emptyFills);

        PositionPlan planA = executedPlan(TRADE_A, 1L, "90", "110", Instant.now().minusSeconds(7200));
        PositionPlan planB = executedPlan(TRADE_B, 1L, "50", "200", Instant.now().minusSeconds(60));
        when(planRepository.findByAccountIdAndInstrumentIdAndStatusAndTradeTaskIdOrderByCreatedAtDesc(
                ACCOUNT_ID, INSTRUMENT, "EXECUTED", TRADE_A, PageRequest.of(0, 50)))
                .thenReturn(List.of(planA));
        when(planRepository.findByAccountIdAndInstrumentIdAndStatusAndTradeTaskIdOrderByCreatedAtDesc(
                ACCOUNT_ID, INSTRUMENT, "EXECUTED", TRADE_B, PageRequest.of(0, 50)))
                .thenReturn(List.of(planB));

        List<PositionResponse> responses = viewService.enhancedPositions(account);

        assertThat(responses).hasSize(1);
        PositionResponse response = responses.get(0);
        assertThat(response.positionId()).isEqualTo(101L);
        assertThat(response.stopPrice()).isEqualTo("90");
        assertThat(response.targetPrice()).isEqualTo("110");
        assertThat(response.tradeTaskPublicId()).isEqualTo(taskA.getPublicId().toString());
        verify(planRepository).findByAccountIdAndInstrumentIdAndStatusAndTradeTaskIdOrderByCreatedAtDesc(
                ACCOUNT_ID, INSTRUMENT, "EXECUTED", TRADE_A, PageRequest.of(0, 50));
        verify(planRepository, never())
                .findByAccountIdAndInstrumentIdAndStatusAndTradeTaskIdOrderByCreatedAtDesc(
                        any(), any(), any(), eq(TRADE_B), any());
        verify(planRepository, never())
                .findByAccountIdAndInstrumentIdAndStatusAndTradeTaskIdIsNullOrderByCreatedAtDesc(
                        any(), any(), any(), any());
    }

    @Test
    void unownedPositionReadsStopTargetOnlyFromUnownedPlan() {
        Position unowned = new Position(
                ACCOUNT_ID, INSTRUMENT, new BigDecimal("1"), new BigDecimal("100"), null);
        unowned.setId(102L);
        unowned.setDirection("LONG");
        unowned.setAllocationId(1L);
        unowned.setTradeTaskId(null);
        when(positionRepository.findByAccountIdOrderByInstrumentIdAsc(ACCOUNT_ID))
                .thenReturn(List.of(unowned));
        when(fillRepository.summarizeByAccountAndInstrumentAndDirection(
                ACCOUNT_ID, INSTRUMENT, "LONG")).thenReturn(emptyFills);

        PositionPlan unownedPlan = executedPlan(null, 1L, "92", "108", Instant.now().minusSeconds(7200));
        PositionPlan newerTradePlan = executedPlan(
                TRADE_A, 1L, "90", "110", Instant.now().minusSeconds(60));
        when(planRepository
                .findByAccountIdAndInstrumentIdAndStatusAndTradeTaskIdIsNullOrderByCreatedAtDesc(
                        ACCOUNT_ID, INSTRUMENT, "EXECUTED", PageRequest.of(0, 50)))
                .thenReturn(List.of(unownedPlan));
        when(planRepository.findByAccountIdAndInstrumentIdAndStatusAndTradeTaskIdOrderByCreatedAtDesc(
                        ACCOUNT_ID, INSTRUMENT, "EXECUTED", TRADE_A, PageRequest.of(0, 50)))
                .thenReturn(List.of(newerTradePlan));

        List<PositionResponse> responses = viewService.enhancedPositions(account);

        assertThat(responses).hasSize(1);
        assertThat(responses.get(0).stopPrice()).isEqualTo("92");
        assertThat(responses.get(0).targetPrice()).isEqualTo("108");
        verify(planRepository)
                .findByAccountIdAndInstrumentIdAndStatusAndTradeTaskIdIsNullOrderByCreatedAtDesc(
                        ACCOUNT_ID, INSTRUMENT, "EXECUTED", PageRequest.of(0, 50));
        verify(planRepository, never())
                .findByAccountIdAndInstrumentIdAndStatusAndTradeTaskIdOrderByCreatedAtDesc(
                        any(), any(), any(), any(), any());
    }

    @Test
    void unownedPositionWithoutUnownedPlanHasNoStopTarget() {
        Position unowned = new Position(
                ACCOUNT_ID, INSTRUMENT, new BigDecimal("1"), new BigDecimal("100"), null);
        unowned.setId(103L);
        unowned.setDirection("LONG");
        unowned.setTradeTaskId(null);
        when(positionRepository.findByAccountIdOrderByInstrumentIdAsc(ACCOUNT_ID))
                .thenReturn(List.of(unowned));
        when(fillRepository.summarizeByAccountAndInstrumentAndDirection(
                ACCOUNT_ID, INSTRUMENT, "LONG")).thenReturn(emptyFills);
        when(planRepository
                .findByAccountIdAndInstrumentIdAndStatusAndTradeTaskIdIsNullOrderByCreatedAtDesc(
                        ACCOUNT_ID, INSTRUMENT, "EXECUTED", PageRequest.of(0, 50)))
                .thenReturn(List.of());
        when(planRepository.findByAccountIdAndInstrumentIdAndStatusAndTradeTaskIdOrderByCreatedAtDesc(
                        ACCOUNT_ID, INSTRUMENT, "EXECUTED", TRADE_A, PageRequest.of(0, 50)))
                .thenReturn(List.of(executedPlan(TRADE_A, null, "90", "110", Instant.now())));

        List<PositionResponse> responses = viewService.enhancedPositions(account);

        assertThat(responses).hasSize(1);
        assertThat(responses.get(0).stopPrice()).isNull();
        assertThat(responses.get(0).targetPrice()).isNull();
        verify(planRepository, never())
                .findByAccountIdAndInstrumentIdAndStatusAndTradeTaskIdOrderByCreatedAtDesc(
                        any(), any(), any(), any(), any());
    }

    private static PositionPlan executedPlan(
            Long tradeTaskId, Long allocationId, String stop, String target, Instant createdAt) {
        String input = "{\"side\":\"LONG\",\"stop\":\"" + stop + "\",\"target\":\"" + target
                + "\",\"period\":\"INTRADAY\"}";
        PositionPlan plan = PositionPlan.draft(
                USER_ID, ACCOUNT_ID, INSTRUMENT, "PRICE", input, "{\"qty\":\"1\"}", "{\"allowed\":true}");
        plan.setTradeTaskId(tradeTaskId);
        plan.setAllocationId(allocationId);
        plan.setCreatedAt(createdAt);
        plan.setUpdatedAt(createdAt);
        plan.moveTo(PositionPlan.Status.EXECUTED);
        return plan;
    }
}
