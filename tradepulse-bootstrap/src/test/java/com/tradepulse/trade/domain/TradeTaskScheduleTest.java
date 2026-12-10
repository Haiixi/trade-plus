package com.tradepulse.trade.domain;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatThrownBy;

import java.time.Instant;

import org.junit.jupiter.api.Test;

import com.tradepulse.web.ApiException;

/** T13：定时开启 / 有效期的校验与到期判定。 */
class TradeTaskScheduleTest {

    private static final Instant NOW = Instant.parse("2026-12-11T00:00:00Z");

    @Test
    void rejectsInvalidOrderAndPastExpiry() {
        assertThatThrownBy(() -> TradeTaskSchedule.validate(
                NOW.plusSeconds(3600), NOW.plusSeconds(60), NOW))
                .isInstanceOf(ApiException.class);
        assertThatThrownBy(() -> TradeTaskSchedule.validate(
                null, NOW.minusSeconds(1), NOW))
                .isInstanceOf(ApiException.class);
        TradeTaskSchedule.validate(NOW.plusSeconds(60), NOW.plusSeconds(3600), NOW);
    }

    @Test
    void detectsDueStartAndExpiry() {
        TradeTask task = TradeTask.of(
                java.util.UUID.randomUUID(), 7L, "t", 1L, 42L, 2L,
                "BINANCE:SWAP:BTC-USDT", "1d", new java.math.BigDecimal("50"),
                TradeTask.MODE_AUTO, TradeTask.ORIGIN_MANUAL);
        task.setEnabled(false);
        task.setScheduledStartAt(NOW.minusSeconds(5));
        assertThat(TradeTaskSchedule.startDue(task, NOW)).isTrue();
        task.setAutoStartAttemptedAt(NOW);
        assertThat(TradeTaskSchedule.startDue(task, NOW)).isFalse();

        task.setEnabled(true);
        task.setExpiresAt(NOW.minusSeconds(1));
        assertThat(TradeTaskSchedule.expireDue(task, NOW)).isTrue();
        task.setEnabled(false);
        assertThat(TradeTaskSchedule.expireDue(task, NOW)).isFalse();
    }
}
