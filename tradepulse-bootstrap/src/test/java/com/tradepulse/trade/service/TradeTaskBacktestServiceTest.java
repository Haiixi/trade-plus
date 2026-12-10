package com.tradepulse.trade.service;

import static org.assertj.core.api.Assertions.assertThat;
import static org.mockito.ArgumentMatchers.any;
import static org.mockito.ArgumentMatchers.eq;
import static org.mockito.Mockito.mock;
import static org.mockito.Mockito.verify;
import static org.mockito.Mockito.when;

import java.math.BigDecimal;
import java.time.Duration;
import java.time.Instant;
import java.util.Optional;
import java.util.UUID;

import org.junit.jupiter.api.Test;
import org.mockito.ArgumentCaptor;

import com.tradepulse.auth.security.AuthUserPrincipal;
import com.tradepulse.backtest.dto.request.CreateBacktestRequest;
import com.tradepulse.backtest.service.BacktestService;
import com.tradepulse.strategy.domain.Strategy;
import com.tradepulse.strategy.repo.StrategyRepository;
import com.tradepulse.trade.domain.TradeTask;

/** T12：交易参数回测的请求映射（策略 / 标的 / 周期 / 金额 / 默认区间）。 */
class TradeTaskBacktestServiceTest {

    @Test
    void mapsTradeParametersIntoBacktestRequest() {
        TradeTaskQueryService queryService = mock(TradeTaskQueryService.class);
        StrategyRepository strategyRepository = mock(StrategyRepository.class);
        BacktestService backtestService = mock(BacktestService.class);
        TradeTaskBacktestService service =
                new TradeTaskBacktestService(queryService, strategyRepository, backtestService);

        AuthUserPrincipal principal = mock(AuthUserPrincipal.class);
        when(principal.getUserId()).thenReturn(7L);

        Strategy strategy = new Strategy(
                UUID.randomUUID(), 7L, "s", "CRYPTO", "BINANCE:SPOT:BTCUSDT", "4h",
                "ACTIVE", 0, null, Instant.now(), Instant.now());
        TradeTask task = TradeTask.of(
                UUID.randomUUID(), 7L, "交易", 1L, 42L, 2L,
                "BINANCE:SPOT:BTCUSDT", "4h", new BigDecimal("2500.00000000"),
                TradeTask.MODE_AUTO, TradeTask.ORIGIN_MANUAL);

        when(queryService.requireOwned(7L, "tid")).thenReturn(task);
        when(strategyRepository.findById(42L)).thenReturn(Optional.of(strategy));
        when(backtestService.create(eq(principal), any())).thenReturn(null);

        service.createForTrade(principal, "tid");

        ArgumentCaptor<CreateBacktestRequest> captor =
                ArgumentCaptor.forClass(CreateBacktestRequest.class);
        verify(backtestService).create(eq(principal), captor.capture());
        CreateBacktestRequest request = captor.getValue();

        assertThat(request.strategyPublicId()).isEqualTo(strategy.getPublicId().toString());
        assertThat(request.instrumentId()).isEqualTo("BINANCE:SPOT:BTCUSDT");
        assertThat(request.interval()).isEqualTo("4h");
        assertThat(request.initialCash()).isEqualTo("2500");
        assertThat(request.allowGaps()).isFalse();
        assertThat(request.followLive()).isFalse();
        assertThat(request.subscriptionPublicId()).isNull();
        assertThat(Duration.between(request.startTime(), request.endTime()).toDays())
                .isEqualTo(180);
    }
}
