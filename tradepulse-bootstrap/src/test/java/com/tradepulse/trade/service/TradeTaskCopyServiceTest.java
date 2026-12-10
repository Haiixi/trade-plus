package com.tradepulse.trade.service;

import static org.assertj.core.api.Assertions.assertThat;
import static org.mockito.ArgumentMatchers.any;
import static org.mockito.ArgumentMatchers.eq;
import static org.mockito.Mockito.mock;
import static org.mockito.Mockito.when;

import java.util.List;
import java.util.UUID;

import org.junit.jupiter.api.Test;
import org.springframework.http.HttpStatus;

import com.tradepulse.auth.security.AuthUserPrincipal;
import com.tradepulse.trade.dto.request.CopyTradeTaskRequest;
import com.tradepulse.trade.dto.request.CreateTradeTaskRequest;
import com.tradepulse.trade.dto.response.CopyTradeTaskResponse;
import com.tradepulse.trade.dto.response.TradeTaskView;
import com.tradepulse.web.ApiException;
import com.tradepulse.web.ErrorCode;

/** T11：复制到多个标的、同标的同周期拒绝、单条失败不影响其它。 */
class TradeTaskCopyServiceTest {

    private final TradeTaskQueryService queryService = mock(TradeTaskQueryService.class);
    private final TradeTaskService tradeTaskService = mock(TradeTaskService.class);
    private final TradeTaskCopyService service = new TradeTaskCopyService(queryService, tradeTaskService);
    private final AuthUserPrincipal principal = mock(AuthUserPrincipal.class);

    @Test
    void copiesToOtherInstrumentsAndReportsFailures() {
        when(principal.getUserId()).thenReturn(7L);
        TradeTaskView source = mock(TradeTaskView.class);
        when(source.accountPublicId()).thenReturn(UUID.randomUUID());
        when(source.strategyPublicId()).thenReturn(UUID.randomUUID());
        when(source.instrumentId()).thenReturn("BINANCE:SWAP:BTC-USDT");
        when(source.interval()).thenReturn("1d");
        when(source.amount()).thenReturn("50");
        when(source.executionMode()).thenReturn("AUTO");
        when(source.name()).thenReturn("源交易");
        when(queryService.get(7L, "sid")).thenReturn(source);

        TradeTaskView created = mock(TradeTaskView.class);
        when(tradeTaskService.create(eq(principal), any(CreateTradeTaskRequest.class)))
                .thenReturn(created)
                .thenThrow(new ApiException(ErrorCode.CONFLICT, HttpStatus.CONFLICT, "dup")
                        .withMessageZh("该策略在该标的周期已有交易"));

        CopyTradeTaskResponse response = service.copy(
                principal, "sid",
                new CopyTradeTaskRequest(
                        List.of("BINANCE:SWAP:ETH-USDT", "BINANCE:SWAP:SOL-USDT"), "1d", null, null));

        assertThat(response.items()).hasSize(2);
        assertThat(response.items().get(0).task()).isSameAs(created);
        assertThat(response.items().get(1).errorZh()).contains("已有交易");
    }

    @Test
    void rejectsSameInstrumentAndInterval() {
        when(principal.getUserId()).thenReturn(7L);
        TradeTaskView source = mock(TradeTaskView.class);
        when(source.instrumentId()).thenReturn("BINANCE:SWAP:BTC-USDT");
        when(source.interval()).thenReturn("1d");
        when(queryService.get(7L, "sid")).thenReturn(source);

        CopyTradeTaskResponse response = service.copy(
                principal, "sid",
                new CopyTradeTaskRequest(List.of("BINANCE:SWAP:BTC-USDT"), "1d", null, null));

        assertThat(response.items().get(0).errorZh()).contains("相同");
    }
}
