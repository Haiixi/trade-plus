package com.tradepulse.trade.service;

import static org.assertj.core.api.Assertions.assertThat;
import static org.mockito.ArgumentMatchers.any;
import static org.mockito.ArgumentMatchers.anyList;
import static org.mockito.Mockito.never;
import static org.mockito.Mockito.times;
import static org.mockito.Mockito.verify;
import static org.mockito.Mockito.when;

import java.math.BigDecimal;
import java.time.Instant;
import java.util.List;
import java.util.Map;
import java.util.Optional;
import java.util.UUID;

import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.extension.ExtendWith;
import org.mockito.InjectMocks;
import org.mockito.Mock;
import org.mockito.junit.jupiter.MockitoExtension;

import com.tradepulse.exchange.repo.ConnectionRepository;
import com.tradepulse.marketdata.repo.CandleRepository;
import com.tradepulse.paper.domain.Account;
import com.tradepulse.paper.repo.AccountRepository;
import com.tradepulse.paper.repo.FillRepository;
import com.tradepulse.paper.repo.OrderRepository;
import com.tradepulse.paper.repo.PositionRepository;
import com.tradepulse.paper.service.PaperPositionViewService;
import com.tradepulse.paper.service.PaperService;
import com.tradepulse.position.domain.ExecutionMode;
import com.tradepulse.position.repo.PositionPlanRepository;
import com.tradepulse.position.repo.ShadowOrderRepository;
import com.tradepulse.position.repo.StrategyAllocationRepository;
import com.tradepulse.position.service.AccountValuationService;
import com.tradepulse.position.service.ExecutionModeService;
import com.tradepulse.strategy.domain.Strategy;
import com.tradepulse.strategy.repo.SignalRepository;
import com.tradepulse.strategy.repo.StrategyRepository;
import com.tradepulse.subscription.domain.StrategySubscription;
import com.tradepulse.subscription.repo.StrategySubscriptionRepository;
import com.tradepulse.trade.domain.TradeTask;
import com.tradepulse.trade.dto.response.TradeTaskListResponse;
import com.tradepulse.trade.repo.TradeTaskLogRepository;
import com.tradepulse.trade.repo.TradeTaskRepository;

import tools.jackson.databind.json.JsonMapper;

/** 列表 N+1 优化：同一批交易的账户 / 策略 / 订阅 / 桶 / 信号只查一次，订单 / 影子 / 成交批量取。 */
@ExtendWith(MockitoExtension.class)
class TradeTaskQueryServiceListCacheTest {

    @Mock private TradeTaskRepository taskRepository;
    @Mock private TradeTaskLogRepository logRepository;
    @Mock private AccountRepository accountRepository;
    @Mock private StrategyRepository strategyRepository;
    @Mock private StrategySubscriptionRepository subscriptionRepository;
    @Mock private StrategyAllocationRepository allocationRepository;
    @Mock private ConnectionRepository connectionRepository;
    @Mock private SignalRepository signalRepository;
    @Mock private OrderRepository orderRepository;
    @Mock private PositionPlanRepository planRepository;
    @Mock private ShadowOrderRepository shadowOrderRepository;
    @Mock private FillRepository fillRepository;
    @Mock private PositionRepository positionRepository;
    @Mock private ExecutionModeService executionModeService;
    @Mock private AccountValuationService valuationService;
    @Mock private TradeTaskStatusResolver statusResolver;
    @Mock private PaperService paperService;
    @Mock private PaperPositionViewService positionViewService;
    @Mock private JsonMapper jsonMapper;
    @Mock private CandleRepository candleRepository;

    @InjectMocks private TradeTaskQueryService service;

    @Test
    void listReusesSharedRelationsAndBatchesPerTaskQueries() {
        TradeTask taskA = task(10L);
        TradeTask taskB = task(11L);
        when(taskRepository.findByUserIdOrderByCreatedAtDesc(7L)).thenReturn(List.of(taskA, taskB));

        Account account = org.mockito.Mockito.mock(Account.class);
        when(account.getId()).thenReturn(1L);
        when(account.getPublicId()).thenReturn(UUID.randomUUID());
        when(account.getName()).thenReturn("账户");
        when(account.getCategory()).thenReturn("OWN");
        when(account.getMode()).thenReturn("PAPER");
        when(account.getStatus()).thenReturn(Account.STATUS_ACTIVE);
        when(accountRepository.findById(1L)).thenReturn(Optional.of(account));

        Strategy strategy = org.mockito.Mockito.mock(Strategy.class);
        when(strategy.getPublicId()).thenReturn(UUID.randomUUID());
        when(strategy.getName()).thenReturn("策略");
        when(strategy.getStatus()).thenReturn("ACTIVE");
        when(strategyRepository.findById(42L)).thenReturn(Optional.of(strategy));

        StrategySubscription subscription = org.mockito.Mockito.mock(StrategySubscription.class);
        when(subscription.getExecutionJson()).thenReturn(Map.of("mode", "OFF"));
        when(subscriptionRepository.findById(2L)).thenReturn(Optional.of(subscription));

        var allocation = org.mockito.Mockito.mock(
                com.tradepulse.position.domain.StrategyAllocation.class);
        when(allocation.getPublicId()).thenReturn(UUID.randomUUID());
        when(allocation.getAllocatedAmount()).thenReturn(new BigDecimal("1000"));
        when(allocationRepository.findById(3L)).thenReturn(Optional.of(allocation));

        ExecutionMode mode = org.mockito.Mockito.mock(ExecutionMode.class);
        when(mode.getMode()).thenReturn("MANUAL");
        when(executionModeService.resolve(1L, 42L, "BINANCE:SPOT:BTCUSDT")).thenReturn(mode);

        when(positionRepository.findByAccountIdAndInstrumentIdAndTradeTaskIdOrderByIdAsc(
                1L, "BINANCE:SPOT:BTCUSDT", 10L)).thenReturn(List.of());
        when(positionRepository.findByAccountIdAndInstrumentIdAndTradeTaskIdOrderByIdAsc(
                1L, "BINANCE:SPOT:BTCUSDT", 11L)).thenReturn(List.of());
        when(signalRepository.findFirstBySubscriptionIdOrderByCreatedAtDesc(2L))
                .thenReturn(Optional.empty());
        when(shadowOrderRepository.findByTradeTaskIdIn(List.of(10L, 11L))).thenReturn(List.of());
        when(orderRepository.findByTradeTaskIdIn(List.of(10L, 11L))).thenReturn(List.of());
        when(orderRepository.countByTradeTaskIdInAndCreatedAtGreaterThanEqual(
                anyList(), any(Instant.class))).thenReturn(0L);
        when(statusResolver.resolve(any())).thenReturn(
                new TradeTaskStatusResolver.Resolved(TradeTaskStatusResolver.STATUS_OFF, null));

        TradeTaskListResponse response = service.list(
                7L, null, null, null, null, null, null, null, null, null,
                null, null, null, null, 0, 20);

        assertThat(response.total()).isEqualTo(2);
        // 共享关系按 id 复用一次
        verify(accountRepository, times(1)).findById(1L);
        verify(strategyRepository, times(1)).findById(42L);
        verify(subscriptionRepository, times(1)).findById(2L);
        verify(allocationRepository, times(1)).findById(3L);
        verify(executionModeService, times(1)).resolve(1L, 42L, "BINANCE:SPOT:BTCUSDT");
        verify(signalRepository, times(1))
                .findFirstBySubscriptionIdOrderByCreatedAtDesc(2L);
        verify(positionRepository, times(1))
                .findByAccountIdAndInstrumentIdAndTradeTaskIdOrderByIdAsc(
                        1L, "BINANCE:SPOT:BTCUSDT", 10L);
        verify(positionRepository, times(1))
                .findByAccountIdAndInstrumentIdAndTradeTaskIdOrderByIdAsc(
                        1L, "BINANCE:SPOT:BTCUSDT", 11L);
        verify(positionRepository, never()).usedNotionalByAllocationAndInstrument(any(), any());
        verify(positionRepository, never()).findByAllocationId(any());
        // 逐条交易查询改为批量
        verify(shadowOrderRepository, times(1)).findByTradeTaskIdIn(List.of(10L, 11L));
        verify(orderRepository, times(1)).findByTradeTaskIdIn(List.of(10L, 11L));
        verify(shadowOrderRepository, never()).findByTradeTaskId(any());
        verify(orderRepository, never()).findByTradeTaskId(any());
    }

    private static TradeTask task(Long id) {
        TradeTask task = TradeTask.of(
                UUID.randomUUID(), 7L, "t" + id, 1L, 42L, 2L,
                "BINANCE:SPOT:BTCUSDT", "1d", new BigDecimal("500"),
                TradeTask.MODE_AUTO, TradeTask.ORIGIN_MANUAL);
        task.setId(id);
        task.setAllocationId(3L);
        task.setCreatedAt(Instant.now());
        task.setUpdatedAt(Instant.now());
        return task;
    }
}
