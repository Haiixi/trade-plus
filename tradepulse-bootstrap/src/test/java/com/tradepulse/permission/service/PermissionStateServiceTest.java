package com.tradepulse.permission.service;

import static org.assertj.core.api.Assertions.assertThat;
import static org.mockito.ArgumentMatchers.any;
import static org.mockito.ArgumentMatchers.anyString;
import static org.mockito.ArgumentMatchers.eq;
import static org.mockito.Mockito.mock;
import static org.mockito.Mockito.never;
import static org.mockito.Mockito.times;
import static org.mockito.Mockito.verify;
import static org.mockito.Mockito.when;

import java.math.BigDecimal;
import java.time.Instant;
import java.util.List;
import java.util.Map;
import java.util.Optional;

import org.junit.jupiter.api.Test;

import com.tradepulse.alert.service.AlertEventService;
import com.tradepulse.permission.domain.PermissionPayload;
import com.tradepulse.permission.domain.PermissionState;
import com.tradepulse.permission.repo.PermissionStateRepository;
import com.tradepulse.strategy.domain.Signal;
import com.tradepulse.strategy.repo.StrategyRepository;

import tools.jackson.databind.json.JsonMapper;

/** B30：权限状态迁移、旧状态保留与 B33 提醒触发。 */
class PermissionStateServiceTest {

    private final PermissionStateRepository repository = mock(PermissionStateRepository.class);
    private final StrategyRepository strategyRepository = mock(StrategyRepository.class);
    private final AlertEventService alertEventService = mock(AlertEventService.class);
    private final JsonMapper jsonMapper = JsonMapper.builder().build();
    private final PermissionStateService service = new PermissionStateService(
            repository, strategyRepository, alertEventService, jsonMapper);

    private static Signal signal() {
        return new Signal(
                774L, null, null, "BINANCE:SWAP:ETH-USDT", "15m", "BUY",
                BigDecimal.ONE, Instant.parse("2026-12-11T16:00:00Z"),
                Map.of("permission", Map.of("state", "LONG_ONLY")),
                "test", Instant.now());
    }

    private static PermissionPayload payload(
            String state, boolean allowLong, boolean allowShort, String size) {
        return new PermissionPayload(
                state, allowLong, allowShort, new BigDecimal(size), "test", List.of());
    }

    @Test
    void firstObservationCreatesRowWithoutChangeAlert() {
        when(repository.findByOwnerKeyAndInstrumentIdAndBarInterval(anyString(), anyString(), anyString()))
                .thenReturn(Optional.empty());
        when(repository.save(any(PermissionState.class))).thenAnswer(invocation -> invocation.getArgument(0));

        PermissionState state = service.observe(1L, signal(), payload("LONG_ONLY", true, false, "1"));

        assertThat(state.getOwnerKey()).isEqualTo("strategy:774");
        assertThat(state.getState()).isEqualTo("LONG_ONLY");
        assertThat(state.getTransitionCount()).isZero();
        verify(alertEventService, never()).publish(any(), anyString(), any(), anyString(), anyString(), anyString(), anyString());
    }

    @Test
    void directionFlipRaisesPermissionChangedAndReversalWatch() {
        PermissionState existing = PermissionState.create(
                "strategy:774", 774L, null, "BINANCE:SWAP:ETH-USDT", "15m",
                payload("LONG_ONLY", true, false, "1"), 1L, Instant.now());
        when(repository.findByOwnerKeyAndInstrumentIdAndBarInterval(anyString(), anyString(), anyString()))
                .thenReturn(Optional.of(existing));
        when(repository.save(any(PermissionState.class))).thenAnswer(invocation -> invocation.getArgument(0));

        PermissionState state = service.observe(1L, signal(), payload("SHORT_ONLY", false, true, "1"));

        assertThat(state.getPreviousState()).isEqualTo("LONG_ONLY");
        assertThat(state.getState()).isEqualTo("SHORT_ONLY");
        assertThat(state.getTransitionCount()).isEqualTo(1);
        verify(alertEventService, times(1)).publish(
                eq(1L), eq("PERMISSION_CHANGED"), any(), anyString(), anyString(), anyString(), anyString());
        verify(alertEventService, times(1)).publish(
                eq(1L), eq("REVERSAL_WATCH"), any(), anyString(), anyString(), anyString(), anyString());
    }

    @Test
    void sameStateDoesNotPublishOrAdvanceTransition() {
        PermissionState existing = PermissionState.create(
                "strategy:774", 774L, null, "BINANCE:SWAP:ETH-USDT", "15m",
                payload("LONG_ONLY", true, false, "1"), 1L, Instant.now());
        when(repository.findByOwnerKeyAndInstrumentIdAndBarInterval(anyString(), anyString(), anyString()))
                .thenReturn(Optional.of(existing));
        when(repository.save(any(PermissionState.class))).thenAnswer(invocation -> invocation.getArgument(0));

        PermissionState state = service.observe(1L, signal(), payload("LONG_ONLY", true, false, "1"));

        assertThat(state.getTransitionCount()).isZero();
        verify(alertEventService, never()).publish(any(), anyString(), any(), anyString(), anyString(), anyString(), anyString());
    }

    @Test
    void latestReturnsPersistedPayload() {
        PermissionState existing = PermissionState.create(
                "strategy:774", 774L, null, "BINANCE:SWAP:ETH-USDT", "15m",
                payload("BOTH_REDUCED", true, true, "0.5"), 1L, Instant.now());
        when(repository.findByOwnerKeyAndInstrumentIdAndBarInterval(anyString(), anyString(), anyString()))
                .thenReturn(Optional.of(existing));

        PermissionPayload latest = service.latest(signal());

        assertThat(latest.state()).isEqualTo("BOTH_REDUCED");
        assertThat(latest.sizeMultiplier()).isEqualByComparingTo("0.5");
    }
}
