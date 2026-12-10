package com.tradepulse.trade.service;

import static org.assertj.core.api.Assertions.assertThat;
import static org.mockito.Mockito.mock;
import static org.mockito.Mockito.when;

import java.math.BigDecimal;
import java.time.Instant;
import java.util.List;
import java.util.Optional;
import java.util.UUID;

import org.junit.jupiter.api.Test;

import com.tradepulse.marketdata.repo.CandleRepository;
import com.tradepulse.paper.domain.Account;
import com.tradepulse.paper.repo.AccountRepository;
import com.tradepulse.paper.repo.OrderRepository;
import com.tradepulse.position.domain.RiskState;
import com.tradepulse.position.domain.ShadowOrder;
import com.tradepulse.position.domain.StrategyAllocation;
import com.tradepulse.position.repo.RiskStateRepository;
import com.tradepulse.position.repo.ShadowOrderRepository;
import com.tradepulse.position.repo.StrategyAllocationRepository;
import com.tradepulse.position.repo.PositionPlanRepository;
import com.tradepulse.strategy.domain.Signal;
import com.tradepulse.strategy.domain.Strategy;
import com.tradepulse.strategy.repo.SignalRepository;
import com.tradepulse.strategy.repo.StrategyRepository;
import com.tradepulse.trade.domain.TradeTask;
import com.tradepulse.trade.dto.response.TradeTaskDiagnosisResponse;
import com.tradepulse.trade.repo.TradeTaskRepository;

/** T9：运行诊断的状态聚合与关键原因（不依赖数据库）。 */
class TradeTaskDiagnosisServiceTest {

    private final TradeTaskQueryService queryService = mock(TradeTaskQueryService.class);
    private final TradeTaskRepository taskRepository = mock(TradeTaskRepository.class);
    private final AccountRepository accountRepository = mock(AccountRepository.class);
    private final StrategyRepository strategyRepository = mock(StrategyRepository.class);
    private final RiskStateRepository riskStateRepository = mock(RiskStateRepository.class);
    private final CandleRepository candleRepository = mock(CandleRepository.class);
    private final SignalRepository signalRepository = mock(SignalRepository.class);
    private final ShadowOrderRepository shadowOrderRepository = mock(ShadowOrderRepository.class);
    private final PositionPlanRepository planRepository = mock(PositionPlanRepository.class);
    private final StrategyAllocationRepository allocationRepository =
            mock(StrategyAllocationRepository.class);
    private final OrderRepository orderRepository = mock(OrderRepository.class);

    private final TradeTaskDiagnosisService service = new TradeTaskDiagnosisService(
            queryService, taskRepository, accountRepository, strategyRepository,
            riskStateRepository, candleRepository, signalRepository, shadowOrderRepository,
            planRepository, allocationRepository, orderRepository);

    @Test
    void disabledTradeIsBlockedAndExplainsMissingSignal() {
        TradeTask task = task(false);
        stubCommon(task);
        when(allocationRepository.findById(1L)).thenReturn(Optional.empty());

        TradeTaskDiagnosisResponse response = service.diagnose(7L, "tid");

        assertThat(response.status()).isEqualTo(TradeTaskDiagnosisResponse.STATUS_BLOCKED);
        assertThat(check(response, "ENABLED").level())
                .isEqualTo(TradeTaskDiagnosisResponse.LEVEL_BLOCK);
        assertThat(check(response, "SIGNAL").level())
                .isEqualTo(TradeTaskDiagnosisResponse.LEVEL_WARN);
        assertThat(check(response, "BUCKET").level())
                .isEqualTo(TradeTaskDiagnosisResponse.LEVEL_WARN);
    }

    @Test
    void enabledTradeWithSignalIsHealthy() {
        TradeTask task = task(true);
        stubCommon(task);
        StrategyAllocation allocation = mock(StrategyAllocation.class);
        when(allocation.getStatus()).thenReturn(StrategyAllocation.STATUS_ACTIVE);
        when(allocation.getAllocatedAmount()).thenReturn(new BigDecimal("1000"));
        when(allocationRepository.findById(1L)).thenReturn(Optional.of(allocation));
        Signal signal = mock(Signal.class);
        when(signal.getCreatedAt()).thenReturn(Instant.now().minusSeconds(60));
        when(signalRepository.findFirstBySubscriptionIdOrderByCreatedAtDesc(2L))
                .thenReturn(Optional.of(signal));

        TradeTaskDiagnosisResponse response = service.diagnose(7L, "tid");

        assertThat(response.status()).isEqualTo(TradeTaskDiagnosisResponse.STATUS_HEALTHY);
        assertThat(check(response, "ENABLED").level())
                .isEqualTo(TradeTaskDiagnosisResponse.LEVEL_OK);
        assertThat(check(response, "SIGNAL").level())
                .isEqualTo(TradeTaskDiagnosisResponse.LEVEL_INFO);
        assertThat(response.recentFlow()).isNotNull();
        assertThat(response.recentFlow().signal()).isNotNull();
    }

    @Test
    void recentAutoRejectionTurnsWarningWithReason() {
        TradeTask task = task(true);
        stubCommon(task);
        StrategyAllocation allocation = mock(StrategyAllocation.class);
        when(allocation.getStatus()).thenReturn(StrategyAllocation.STATUS_ACTIVE);
        when(allocation.getAllocatedAmount()).thenReturn(new BigDecimal("1000"));
        when(allocationRepository.findById(1L)).thenReturn(Optional.of(allocation));

        ShadowOrder shadow = mock(ShadowOrder.class);
        when(shadow.getReason()).thenReturn(ShadowOrder.Reason.AUTO_REJECTED.name());
        when(shadow.getReasonDetail()).thenReturn("单笔名义超过上限");
        when(shadow.getOpenedAt()).thenReturn(Instant.now());
        when(shadowOrderRepository.findByTradeTaskId(9L)).thenReturn(List.of(shadow));

        TradeTaskDiagnosisResponse response = service.diagnose(7L, "tid");

        assertThat(response.status()).isEqualTo(TradeTaskDiagnosisResponse.STATUS_WARNING);
        assertThat(check(response, "LAST_REJECTION").level())
                .isEqualTo(TradeTaskDiagnosisResponse.LEVEL_WARN);
        assertThat(check(response, "LAST_REJECTION").message()).contains("单笔名义超过上限");
    }

    private TradeTask task(boolean enabled) {
        TradeTask task = TradeTask.of(
                UUID.randomUUID(), 7L, "诊断交易", 1L, 42L, 2L,
                "BINANCE:SPOT:BTCUSDT", "1d", new BigDecimal("500"),
                TradeTask.MODE_AUTO, TradeTask.ORIGIN_MANUAL);
        task.setId(9L);
        task.setEnabled(enabled);
        task.setAllocationId(1L);
        task.setSharedBucket(true);
        return task;
    }

    /** 通用正常态：账户/策略 ACTIVE、K 线存在、无风控、无影子记录、无订单。 */
    private void stubCommon(TradeTask task) {
        when(queryService.requireOwned(7L, "tid")).thenReturn(task);

        Account account = mock(Account.class);
        when(account.getStatus()).thenReturn(Account.STATUS_ACTIVE);
        when(account.getMode()).thenReturn("PAPER");
        when(accountRepository.findById(1L)).thenReturn(Optional.of(account));

        Strategy strategy = mock(Strategy.class);
        when(strategy.getStatus()).thenReturn("ACTIVE");
        when(strategyRepository.findById(42L)).thenReturn(Optional.of(strategy));

        when(riskStateRepository.findById(1L)).thenReturn(Optional.empty());
        when(candleRepository.existsByInstrumentIdAndBarInterval(
                "BINANCE:SPOT:BTCUSDT", "1d")).thenReturn(true);
        when(signalRepository.findFirstBySubscriptionIdOrderByCreatedAtDesc(2L))
                .thenReturn(Optional.empty());
        when(shadowOrderRepository.findByTradeTaskId(9L)).thenReturn(List.of());
        when(planRepository.findFirstByTradeTaskIdOrderByCreatedAtDescIdDesc(9L))
                .thenReturn(Optional.empty());
        when(orderRepository.findByTradeTaskId(9L)).thenReturn(List.of());
    }

    private static TradeTaskDiagnosisResponse.Check check(
            TradeTaskDiagnosisResponse response, String code) {
        return response.checks().stream()
                .filter(item -> code.equals(item.code()))
                .findFirst()
                .orElseThrow(() -> new AssertionError("check not found: " + code));
    }
}
