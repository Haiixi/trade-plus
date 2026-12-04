package com.tradepulse.position.service;

import static org.assertj.core.api.Assertions.assertThat;
import static org.mockito.Mockito.mock;
import static org.mockito.Mockito.when;

import java.math.BigDecimal;
import java.time.Instant;
import java.util.Optional;

import org.junit.jupiter.api.Test;

import com.tradepulse.paper.domain.Position;
import com.tradepulse.paper.repo.PositionRepository;
import com.tradepulse.position.domain.RiskState;
import com.tradepulse.position.repo.RiskStateRepository;

/** 熔断 / 冷静期开仓闸门的放行与拦截规则（设计 §6）。 */
class KillSwitchOrderOpeningGateTest {

    private static final Long ACCOUNT_ID = 7L;
    private static final String INSTRUMENT_ID = "CN:SPOT:000001.SZ";

    private final RiskStateRepository riskStateRepository = mock(RiskStateRepository.class);
    private final PositionRepository positionRepository = mock(PositionRepository.class);
    private final KillSwitchOrderOpeningGate gate =
            new KillSwitchOrderOpeningGate(riskStateRepository, positionRepository);

    private RiskState givenState(RiskState state) {
        when(riskStateRepository.findById(ACCOUNT_ID)).thenReturn(Optional.of(state));
        return state;
    }

    private static RiskState killedState(String reason) {
        RiskState state = RiskState.initial(ACCOUNT_ID);
        state.setKillTriggeredAt(Instant.now());
        state.setKillReason(reason);
        return state;
    }

    private static RiskState cooldownState(Instant cooldownUntil) {
        RiskState state = RiskState.initial(ACCOUNT_ID);
        state.setCooldownUntil(cooldownUntil);
        return state;
    }

    private void givenHolding(String quantity) {
        when(positionRepository.findByAccountIdAndInstrumentId(ACCOUNT_ID, INSTRUMENT_ID))
                .thenReturn(Optional.of(
                        new Position(ACCOUNT_ID, INSTRUMENT_ID, new BigDecimal(quantity), new BigDecimal("10.5"), null)));
    }

    @Test
    void healthyAccount_allowsAnyOrder() {
        givenState(RiskState.initial(ACCOUNT_ID));

        assertThat(gate.blockReason(ACCOUNT_ID, INSTRUMENT_ID, "BUY", new BigDecimal("100"))).isNull();
        assertThat(gate.blockReason(ACCOUNT_ID, INSTRUMENT_ID, "SELL", new BigDecimal("9999"))).isNull();
    }

    @Test
    void missingState_allowsAnyOrder() {
        when(riskStateRepository.findById(ACCOUNT_ID)).thenReturn(Optional.empty());

        assertThat(gate.blockReason(ACCOUNT_ID, INSTRUMENT_ID, "BUY", new BigDecimal("100"))).isNull();
    }

    @Test
    void killed_blocksBuy() {
        givenState(killedState("日内回撤超限"));

        String reason = gate.blockReason(ACCOUNT_ID, INSTRUMENT_ID, "BUY", new BigDecimal("100"));

        assertThat(reason).contains("账户已熔断").contains("日内回撤超限").contains("只允许减仓");
    }

    @Test
    void killed_allowsSellWithinHolding() {
        givenState(killedState("日内回撤超限"));
        givenHolding("100");

        assertThat(gate.blockReason(ACCOUNT_ID, INSTRUMENT_ID, "SELL", new BigDecimal("100"))).isNull();
        assertThat(gate.blockReason(ACCOUNT_ID, INSTRUMENT_ID, "SELL", new BigDecimal("50"))).isNull();
    }

    @Test
    void killed_blocksSellExceedingHolding() {
        givenState(killedState("日内回撤超限"));
        givenHolding("100");

        String reason = gate.blockReason(ACCOUNT_ID, INSTRUMENT_ID, "SELL", new BigDecimal("150"));

        assertThat(reason).contains("账户已熔断").contains("只允许减仓");
    }

    @Test
    void killed_blocksSellWithoutPosition() {
        givenState(killedState("日内回撤超限"));

        String reason = gate.blockReason(ACCOUNT_ID, INSTRUMENT_ID, "SELL", new BigDecimal("10"));

        assertThat(reason).contains("账户已熔断").contains("只允许减仓");
    }

    @Test
    void cooldown_blocksBuy_butAllowsReducingSell() {
        givenState(cooldownState(Instant.now().plusSeconds(3600)));
        givenHolding("100");

        String reason = gate.blockReason(ACCOUNT_ID, INSTRUMENT_ID, "BUY", new BigDecimal("100"));
        assertThat(reason).contains("账户处于冷静期至").contains("禁止开新仓");

        assertThat(gate.blockReason(ACCOUNT_ID, INSTRUMENT_ID, "SELL", new BigDecimal("100"))).isNull();
        assertThat(gate.blockReason(ACCOUNT_ID, INSTRUMENT_ID, "SELL", new BigDecimal("40"))).isNull();
    }

    @Test
    void cooldown_blocksSellExceedingHolding() {
        givenState(cooldownState(Instant.now().plusSeconds(3600)));
        givenHolding("100");

        String reason = gate.blockReason(ACCOUNT_ID, INSTRUMENT_ID, "SELL", new BigDecimal("120"));

        assertThat(reason).contains("账户处于冷静期至").contains("禁止开新仓");
    }

    @Test
    void expiredCooldown_allowsAnyOrder() {
        givenState(cooldownState(Instant.now().minusSeconds(1)));

        assertThat(gate.blockReason(ACCOUNT_ID, INSTRUMENT_ID, "BUY", new BigDecimal("100"))).isNull();
        assertThat(gate.blockReason(ACCOUNT_ID, INSTRUMENT_ID, "SELL", new BigDecimal("9999"))).isNull();
    }

    @Test
    void killed_withBlankReason_usesFallbackText() {
        givenState(killedState("  "));

        String reason = gate.blockReason(ACCOUNT_ID, INSTRUMENT_ID, "BUY", new BigDecimal("1"));

        assertThat(reason).contains("账户已熔断：未记录，只允许减仓");
    }
}
