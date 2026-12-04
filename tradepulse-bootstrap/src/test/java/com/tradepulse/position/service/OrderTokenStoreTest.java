package com.tradepulse.position.service;

import static org.assertj.core.api.Assertions.assertThat;

import java.math.BigDecimal;
import java.time.Clock;
import java.time.Duration;
import java.time.Instant;
import java.time.ZoneOffset;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.atomic.AtomicInteger;

import org.junit.jupiter.api.Test;

class OrderTokenStoreTest {

    private static final Duration TTL = OrderTokenStore.TTL;

    private static String issue(OrderTokenStore store) {
        return store.issue(1L, 10L, "ETH-USDT", "LONG", new BigDecimal("2"), new BigDecimal("100"));
    }

    @Test
    void tokenIsSingleUse() {
        OrderTokenStore store = new OrderTokenStore();
        String token = issue(store);

        assertThat(store.consume(token, 1L)).isNotNull();
        assertThat(store.consume(token, 1L)).isNull();
    }

    @Test
    void tokenBelongsToUser() {
        OrderTokenStore store = new OrderTokenStore();
        String token = issue(store);

        assertThat(store.consume(token, 2L)).isNull();
        // 他人消费不销毁令牌，属主仍可正常消费
        assertThat(store.consume(token, 1L)).isNotNull();
        assertThat(store.consume("ot_missing", 1L)).isNull();
        assertThat(store.consume(null, 1L)).isNull();
    }

    @Test
    void tokenCarriesAccount() {
        OrderTokenStore store = new OrderTokenStore();
        String token = store.issue(
                7L, 42L, "ETH-USDT", "SHORT", new BigDecimal("1.5"), new BigDecimal("99.5"));

        var consumed = store.consume(token, 7L);

        assertThat(consumed).isNotNull();
        assertThat(consumed.accountId()).isEqualTo(42L);
        assertThat(consumed.instrumentId()).isEqualTo("ETH-USDT");
        assertThat(consumed.side()).isEqualTo("SHORT");
        assertThat(consumed.expiresAt()).isAfter(Instant.now());
    }

    @Test
    void matchesComparesNumbersByValue() {
        var token = new OrderTokenStore.Token(
                "ot_x", 1L, 10L, "ETH-USDT", "LONG",
                new BigDecimal("2.0"), new BigDecimal("100.00"), Instant.now().plus(TTL), false);

        assertThat(OrderTokenStore.matches(
                token, "ETH-USDT", "LONG", new BigDecimal("2"), new BigDecimal("100"))).isTrue();
        assertThat(OrderTokenStore.matches(
                token, "ETH-USDT", "LONG", new BigDecimal("0.0001"), new BigDecimal("100"))).isFalse();
        assertThat(OrderTokenStore.matches(
                token, "BTC-USDT", "LONG", new BigDecimal("2"), new BigDecimal("100"))).isFalse();
        assertThat(OrderTokenStore.matches(
                token, "ETH-USDT", "SHORT", new BigDecimal("2"), new BigDecimal("100"))).isFalse();
        assertThat(OrderTokenStore.matches(
                token, "ETH-USDT", "LONG", new BigDecimal("2"), new BigDecimal("101"))).isFalse();
        assertThat(OrderTokenStore.matches(null, "ETH-USDT", "LONG", new BigDecimal("2"), null)).isFalse();
    }

    @Test
    void concurrentConsumersGetSingleSuccess() throws Exception {
        OrderTokenStore store = new OrderTokenStore();
        String token = issue(store);

        int threads = 8;
        ExecutorService pool = Executors.newFixedThreadPool(threads);
        CountDownLatch ready = new CountDownLatch(threads);
        CountDownLatch go = new CountDownLatch(1);
        AtomicInteger successes = new AtomicInteger();
        try {
            for (int i = 0; i < threads; i++) {
                pool.submit(() -> {
                    ready.countDown();
                    try {
                        go.await();
                    } catch (InterruptedException ex) {
                        Thread.currentThread().interrupt();
                        return;
                    }
                    if (store.consume(token, 1L) != null) {
                        successes.incrementAndGet();
                    }
                });
            }
            assertThat(ready.await(5, TimeUnit.SECONDS)).isTrue();
            go.countDown();
            pool.shutdown();
            assertThat(pool.awaitTermination(5, TimeUnit.SECONDS)).isTrue();
        } finally {
            pool.shutdownNow();
        }
        assertThat(successes.get()).isEqualTo(1);
    }

    @Test
    void issuePurgesExpiredTokens() {
        OrderTokenStore store = new OrderTokenStore();
        Instant t0 = Instant.parse("2026-01-01T00:00:00Z");
        store.useClock(Clock.fixed(t0, ZoneOffset.UTC));
        issue(store);
        issue(store);

        // 快进到 TTL 之后：下一次签发顺带清理过期令牌
        store.useClock(Clock.fixed(t0.plus(TTL).plusSeconds(1), ZoneOffset.UTC));
        issue(store);

        assertThat(store.size()).isEqualTo(1);
    }

    @Test
    void expiredTokenIsNotConsumable() {
        OrderTokenStore store = new OrderTokenStore();
        Instant t0 = Instant.parse("2026-01-01T00:00:00Z");
        store.useClock(Clock.fixed(t0, ZoneOffset.UTC));
        String token = issue(store);

        store.useClock(Clock.fixed(t0.plus(TTL).plusSeconds(1), ZoneOffset.UTC));
        assertThat(store.consume(token, 1L)).isNull();
    }
}
