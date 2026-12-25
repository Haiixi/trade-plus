package com.tradepulse.trade.service;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatThrownBy;
import static org.mockito.Mockito.mock;
import static org.mockito.Mockito.verify;
import static org.mockito.Mockito.when;

import java.util.List;

import org.junit.jupiter.api.Test;
import org.springframework.http.HttpStatus;

import com.tradepulse.auth.security.AuthUserPrincipal;
import com.tradepulse.trade.dto.request.BatchDisableTradeTasksRequest;
import com.tradepulse.trade.dto.request.BatchEnableTradeTasksRequest;
import com.tradepulse.trade.dto.request.EnableTradeTaskRequest;
import com.tradepulse.trade.dto.response.BatchDisableTradeTasksResponse;
import com.tradepulse.trade.dto.response.EnableTradeTaskResponse;
import com.tradepulse.web.ApiException;
import com.tradepulse.web.ErrorCode;

/** T10：批量关闭的去重、部分成功与上限校验。 */
class TradeTaskBatchServiceTest {

    private final TradeTaskService tradeTaskService = mock(TradeTaskService.class);
    private final TradeTaskBatchService service = new TradeTaskBatchService(tradeTaskService);
    private final AuthUserPrincipal principal = mock(AuthUserPrincipal.class);

    @Test
    void disablesEachTaskAndKeepsPartialSuccess() {
        when(tradeTaskService.disable(principal, "a", true)).thenReturn(null);
        when(tradeTaskService.disable(principal, "b", true)).thenThrow(
                new ApiException(ErrorCode.CONFLICT, HttpStatus.CONFLICT, "frozen")
                        .withMessageZh("账户已冻结"));

        BatchDisableTradeTasksResponse response = service.disableBatch(
                principal,
                new BatchDisableTradeTasksRequest(List.of(" a ", "a", "", "b"), true));

        assertThat(response.requested()).isEqualTo(2);
        assertThat(response.disabled()).isEqualTo(1);
        assertThat(response.failed()).hasSize(1);
        assertThat(response.failed().get(0).publicId()).isEqualTo("b");
        assertThat(response.failed().get(0).messageZh()).isEqualTo("账户已冻结");
        verify(tradeTaskService).disable(principal, "a", true);
        verify(tradeTaskService).disable(principal, "b", true);
    }

    @Test
    void enablesEachTaskAndReturnsPerTaskValidationFailures() {
        EnableTradeTaskRequest ack = new EnableTradeTaskRequest(true);
        when(tradeTaskService.enable(principal, "a", ack))
                .thenReturn(EnableTradeTaskResponse.success(null, null));
        when(tradeTaskService.enable(principal, "b", ack))
                .thenReturn(EnableTradeTaskResponse.failure(
                        null,
                        java.util.List.of(new EnableTradeTaskResponse.Failure(
                                "NO_CANDLE_DATA", "该标的没有 K 线数据", "换周期或换标的"))));

        var response = service.enableBatch(
                principal,
                new BatchEnableTradeTasksRequest(List.of("a", "b"), true));

        assertThat(response.requested()).isEqualTo(2);
        assertThat(response.enabled()).isEqualTo(1);
        assertThat(response.failed()).hasSize(1);
        assertThat(response.failed().get(0).publicId()).isEqualTo("b");
        assertThat(response.failed().get(0).failures().get(0).code()).isEqualTo("NO_CANDLE_DATA");
        assertThat(response.failed().get(0).failures().get(0).messageZh())
                .isEqualTo("该标的没有 K 线数据");
    }

    @Test
    void rejectsEmptySelection() {        assertThatThrownBy(() -> service.disableBatch(
                principal, new BatchDisableTradeTasksRequest(List.of(" "), false)))
                .isInstanceOf(ApiException.class)
                .hasMessageContaining("publicIds");
    }

    @Test
    void rejectsOversizedBatch() {
        List<String> ids = java.util.stream.IntStream.rangeClosed(1, TradeTaskBatchService.MAX_BATCH + 1)
                .mapToObj(i -> "t" + i)
                .toList();
        assertThatThrownBy(() -> service.disableBatch(
                principal, new BatchDisableTradeTasksRequest(ids, false)))
                .isInstanceOf(ApiException.class);
    }
}
