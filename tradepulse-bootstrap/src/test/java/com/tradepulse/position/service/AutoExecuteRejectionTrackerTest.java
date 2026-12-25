package com.tradepulse.position.service;

import static org.assertj.core.api.Assertions.assertThat;

import java.time.Instant;
import java.time.ZoneOffset;

import org.junit.jupiter.api.Test;

/** 自动单连续被拒计数（需求 §6.1 第 6 条）：连续计数、成功清零、键互不影响、24 小时失效。 */
class AutoExecuteRejectionTrackerTest {

    /** 可拨动的时钟：验证 24 小时失效用。 */
    private static final class MutableClock extends java.time.Clock {

        private Instant now = Instant.parse("2026-12-05T00:00:00Z");

        void advance(java.time.Duration duration) {
            now = now.plus(duration);
        }

        @Override
        public java.time.ZoneId getZone() {
            return ZoneOffset.UTC;
        }

        @Override
        public java.time.Clock withZone(java.time.ZoneId zone) {
            return this;
        }

        @Override
        public Instant instant() {
            return now;
        }
    }

    @Test
    void recordRejectionCountsConsecutively() {
        AutoExecuteRejectionTracker tracker = new AutoExecuteRejectionTracker();

        assertThat(tracker.recordRejection(1L, "ETH-USDT", "第一次被拒")).isEqualTo(1);
        assertThat(tracker.recordRejection(1L, "ETH-USDT", "第二次被拒")).isEqualTo(2);
        assertThat(tracker.recordRejection(1L, "ETH-USDT", "第三次被拒")).isEqualTo(3);
        assertThat(tracker.consecutiveRejections(1L, "ETH-USDT")).isEqualTo(3);
    }

    @Test
    void recordSuccessClearsCounter() {
        AutoExecuteRejectionTracker tracker = new AutoExecuteRejectionTracker();
        tracker.recordRejection(1L, "ETH-USDT", "被拒");
        tracker.recordRejection(1L, "ETH-USDT", "被拒");

        tracker.recordSuccess(1L, "ETH-USDT");

        assertThat(tracker.consecutiveRejections(1L, "ETH-USDT")).isZero();
        assertThat(tracker.recordRejection(1L, "ETH-USDT", "成功后再被拒")).isEqualTo(1);
    }

    @Test
    void keysAreIndependent() {
        AutoExecuteRejectionTracker tracker = new AutoExecuteRejectionTracker();
        tracker.recordRejection(1L, "ETH-USDT", "被拒");
        tracker.recordRejection(1L, "ETH-USDT", "被拒");
        tracker.recordRejection(2L, "ETH-USDT", "另一账户被拒");
        tracker.recordRejection(1L, "BTC-USDT", "另一标的被拒");

        assertThat(tracker.consecutiveRejections(1L, "ETH-USDT")).isEqualTo(2);
        assertThat(tracker.consecutiveRejections(2L, "ETH-USDT")).isEqualTo(1);
        assertThat(tracker.consecutiveRejections(1L, "BTC-USDT")).isEqualTo(1);
        assertThat(tracker.consecutiveRejections(2L, "BTC-USDT")).isZero();
    }

    @Test
    void entriesOlderThanTwentyFourHoursExpire() {
        MutableClock clock = new MutableClock();
        AutoExecuteRejectionTracker tracker = new AutoExecuteRejectionTracker(clock);
        tracker.recordRejection(1L, "ETH-USDT", "被拒");
        tracker.recordRejection(1L, "ETH-USDT", "被拒");

        // 23 小时后仍在有效期内：连续计数保留
        clock.advance(java.time.Duration.ofHours(23));
        assertThat(tracker.consecutiveRejections(1L, "ETH-USDT")).isEqualTo(2);

        // 距最近一次被拒超过 24 小时：旧条目失效，从 1 重新计
        clock.advance(java.time.Duration.ofHours(2));
        assertThat(tracker.consecutiveRejections(1L, "ETH-USDT")).isZero();
        assertThat(tracker.recordRejection(1L, "ETH-USDT", "过期后被拒重新计")).isEqualTo(1);
    }

    @Test
    void nullOrBlankInstrumentIsIgnored() {
        AutoExecuteRejectionTracker tracker = new AutoExecuteRejectionTracker();

        assertThat(tracker.recordRejection(1L, null, "被拒")).isZero();
        assertThat(tracker.recordRejection(1L, "  ", "被拒")).isZero();
        assertThat(tracker.recordRejection(null, "ETH-USDT", "被拒")).isZero();
        assertThat(tracker.consecutiveRejections(1L, "ETH-USDT")).isZero();
    }
}
