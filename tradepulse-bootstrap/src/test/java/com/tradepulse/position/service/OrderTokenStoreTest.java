package com.tradepulse.position.service;

import static org.assertj.core.api.Assertions.assertThat;

import org.junit.jupiter.api.Test;

class OrderTokenStoreTest {

    @Test
    void tokenIsSingleUse() {
        OrderTokenStore store = new OrderTokenStore();
        String token = store.issue(1L, 10L);

        assertThat(store.consume(token, 1L)).isNotNull();
        assertThat(store.consume(token, 1L)).isNull();
    }

    @Test
    void tokenBelongsToUser() {
        OrderTokenStore store = new OrderTokenStore();
        String token = store.issue(1L, 10L);

        assertThat(store.consume(token, 2L)).isNull();
        assertThat(store.consume("ot_missing", 1L)).isNull();
        assertThat(store.consume(null, 1L)).isNull();
    }

    @Test
    void tokenCarriesAccount() {
        OrderTokenStore store = new OrderTokenStore();
        String token = store.issue(7L, 42L);

        var consumed = store.consume(token, 7L);

        assertThat(consumed).isNotNull();
        assertThat(consumed.accountId()).isEqualTo(42L);
        assertThat(consumed.expiresAt()).isAfter(java.time.Instant.now());
    }
}
