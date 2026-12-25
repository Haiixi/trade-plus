package com.tradepulse.position.service;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatThrownBy;
import static org.mockito.ArgumentMatchers.any;
import static org.mockito.Mockito.mock;
import static org.mockito.Mockito.when;

import java.util.Optional;

import org.junit.jupiter.api.Test;

import com.tradepulse.execution.ExecutionModeLock;
import com.tradepulse.paper.repo.AccountRepository;
import com.tradepulse.position.domain.ExecutionMode;
import com.tradepulse.position.domain.Layer;
import com.tradepulse.position.domain.PositionPlan;
import com.tradepulse.position.repo.ExecutionAuditRepository;
import com.tradepulse.position.repo.ExecutionModeRepository;
import com.tradepulse.web.ApiException;

class ExecutionModeAndTagTest {

    private static PositionPlan plan(String period, String riskBudget) {
        return PositionPlan.draft(
                1L,
                2L,
                "BINANCE:SPOT:ETHUSDT",
                "ZONE",
                "{\"instrumentId\":\"BINANCE:SPOT:ETHUSDT\",\"period\":\"" + period + "\"}",
                "{\"qty\":\"1\",\"riskBudget\":\"" + riskBudget + "\"}",
                "{\"allowed\":true}");
    }

    @Test
    void resolvePrefersMostSpecificScope() {
        ExecutionModeRepository modes = mock(ExecutionModeRepository.class);
        AccountRepository accounts = mock(AccountRepository.class);
        ExecutionAuditRepository audits = mock(ExecutionAuditRepository.class);
        ExecutionModeService service = new ExecutionModeService(
                accounts, modes, audits, mock(ExecutionModeLock.class));

        ExecutionMode byInstrument = ExecutionMode.of(1L, null, "ETH-USDT");
        byInstrument.setMode("AUTO_LIMITED");
        when(modes.findByAccountIdAndStrategyIdIsNullAndInstrumentId(1L, "ETH-USDT"))
                .thenReturn(Optional.of(byInstrument));

        ExecutionMode resolved = service.resolve(1L, null, "ETH-USDT");

        assertThat(resolved.modeEnum()).isEqualTo(ExecutionMode.Mode.AUTO_LIMITED);
    }

    @Test
    void resolveFallsBackToManual() {
        ExecutionModeRepository modes = mock(ExecutionModeRepository.class);
        ExecutionModeService service = new ExecutionModeService(
                mock(AccountRepository.class), modes, mock(ExecutionAuditRepository.class),
                mock(ExecutionModeLock.class));
        when(modes.findByAccountIdAndStrategyIdIsNullAndInstrumentIdIsNull(1L))
                .thenReturn(Optional.empty());

        assertThat(service.resolve(1L, null, "NOPE").modeEnum())
                .isEqualTo(ExecutionMode.Mode.MANUAL);
    }

    @Test
    void upsertRequiresAcknowledgedRiskForAuto() {
        ExecutionModeRepository modes = mock(ExecutionModeRepository.class);
        ExecutionModeService service = new ExecutionModeService(
                mock(AccountRepository.class), modes, mock(ExecutionAuditRepository.class),
                mock(ExecutionModeLock.class));
        var account = mock(com.tradepulse.paper.domain.Account.class);
        when(account.getId()).thenReturn(1L);

        assertThatThrownBy(() -> service.upsert(
                        account, null, "ETH-USDT", "AUTO", null, null, Boolean.FALSE))
                .isInstanceOf(ApiException.class)
                .hasMessageContaining("风险声明");
    }

    @Test
    void tagHelpersParsePlanJson() {
        PositionPlan positionPlan = plan("POSITION", "200.0");

        assertThat(PositionTagReconciler.periodOf(positionPlan)).isEqualTo("POSITION");
        assertThat(PositionTagReconciler.layerFor(positionPlan)).isEqualTo(Layer.CORE);
        assertThat(PositionTagReconciler.riskAmountOf(positionPlan))
                .isEqualByComparingTo("200.0");

        PositionPlan intraday = plan("INTRADAY", "100.0");
        assertThat(PositionTagReconciler.layerFor(intraday)).isEqualTo(Layer.SATELLITE);
    }

    @Test
    void tagHelpersTolerateMissingFields() {
        PositionPlan broken = PositionPlan.draft(1L, 2L, "X", "ZONE", "{}", "{}", "{}");
        assertThat(PositionTagReconciler.periodOf(broken)).isNull();
        assertThat(PositionTagReconciler.riskAmountOf(broken)).isNull();
        assertThat(PositionTagReconciler.layerFor(broken)).isEqualTo(Layer.SATELLITE);
    }
}
