package com.tradepulse.paper.support;

import static org.assertj.core.api.Assertions.assertThat;
import static org.mockito.Mockito.mock;
import static org.mockito.Mockito.when;

import java.math.BigDecimal;
import java.time.Instant;
import java.util.Optional;
import java.util.UUID;

import org.junit.jupiter.api.Test;

import com.tradepulse.paper.domain.Account;
import com.tradepulse.paper.domain.Position;
import com.tradepulse.paper.repo.AccountRepository;
import com.tradepulse.paper.repo.PositionRepository;

/** 冻结账户开仓闸门（需求 §4.3）：开仓拦截、减仓放行、正常账户不受影响。 */
class FrozenAccountOrderOpeningGateTest {

    private static final Long ACCOUNT_ID = 42L;
    private static final String INSTRUMENT_ID = "CN:SPOT:000001.SZ";

    private final AccountRepository accountRepository = mock(AccountRepository.class);
    private final PositionRepository positionRepository = mock(PositionRepository.class);
    private final FrozenAccountOrderOpeningGate gate =
            new FrozenAccountOrderOpeningGate(accountRepository, positionRepository);

    private void givenAccount(Account account) {
        when(accountRepository.findById(ACCOUNT_ID)).thenReturn(Optional.of(account));
    }

    private static Account activeAccount() {
        return new Account(
                UUID.randomUUID(), 1L, "PAPER", "CN_STOCK", "CNY",
                new BigDecimal("10000"), "正常账户", Instant.now());
    }

    private static Account frozenAccount(String reason) {
        Account account = activeAccount();
        account.setStatus(Account.STATUS_FROZEN);
        account.setFrozenAt(Instant.now());
        account.setFrozenReason(reason);
        return account;
    }

    private void givenHolding(String quantity) {
        when(positionRepository.findByAccountIdAndInstrumentId(ACCOUNT_ID, INSTRUMENT_ID))
                .thenReturn(Optional.of(
                        new Position(ACCOUNT_ID, INSTRUMENT_ID, new BigDecimal(quantity), new BigDecimal("10.5"), null)));
    }

    @Test
    void activeAccount_allowsAnyOrder() {
        givenAccount(activeAccount());

        assertThat(gate.blockReason(ACCOUNT_ID, INSTRUMENT_ID, "BUY", new BigDecimal("100"))).isNull();
        assertThat(gate.blockReason(ACCOUNT_ID, INSTRUMENT_ID, "SELL", new BigDecimal("9999"))).isNull();
    }

    @Test
    void missingAccount_allowsAnyOrder() {
        when(accountRepository.findById(ACCOUNT_ID)).thenReturn(Optional.empty());

        assertThat(gate.blockReason(ACCOUNT_ID, INSTRUMENT_ID, "BUY", new BigDecimal("100"))).isNull();
    }

    @Test
    void frozen_blocksBuy_withReason() {
        givenAccount(frozenAccount("暂停观察"));

        String reason = gate.blockReason(ACCOUNT_ID, INSTRUMENT_ID, "BUY", new BigDecimal("100"));

        assertThat(reason).contains("账户已冻结").contains("暂停观察").contains("只允许减仓").contains("请先解冻");
    }

    @Test
    void frozen_blankReason_usesPlaceholder() {
        givenAccount(frozenAccount("  "));

        String reason = gate.blockReason(ACCOUNT_ID, INSTRUMENT_ID, "BUY", new BigDecimal("100"));

        assertThat(reason).contains("账户已冻结").contains("未记录");
    }

    @Test
    void frozen_allowsSellWithinHolding() {
        givenAccount(frozenAccount("暂停观察"));
        givenHolding("100");

        assertThat(gate.blockReason(ACCOUNT_ID, INSTRUMENT_ID, "SELL", new BigDecimal("100"))).isNull();
        assertThat(gate.blockReason(ACCOUNT_ID, INSTRUMENT_ID, "SELL", new BigDecimal("50"))).isNull();
    }

    @Test
    void frozen_blocksSellExceedingHolding() {
        givenAccount(frozenAccount("暂停观察"));
        givenHolding("100");

        String reason = gate.blockReason(ACCOUNT_ID, INSTRUMENT_ID, "SELL", new BigDecimal("150"));

        assertThat(reason).contains("账户已冻结").contains("只允许减仓");
    }

    @Test
    void frozen_blocksSellWithoutPosition() {
        givenAccount(frozenAccount("暂停观察"));
        when(positionRepository.findByAccountIdAndInstrumentId(ACCOUNT_ID, INSTRUMENT_ID))
                .thenReturn(Optional.empty());

        String reason = gate.blockReason(ACCOUNT_ID, INSTRUMENT_ID, "SELL", new BigDecimal("1"));

        assertThat(reason).contains("账户已冻结").contains("只允许减仓");
    }
}
