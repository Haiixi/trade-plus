package com.tradepulse.alert.service;

import static org.assertj.core.api.Assertions.assertThat;

import org.junit.jupiter.api.Test;

class RateAndFeishuTest {

    @Test
    void limiterAllowsFivePerSecond() {
        OutboundRateLimiter limiter = new OutboundRateLimiter();
        long now = 1_000_000L;

        for (int i = 0; i < 5; i++) {
            assertThat(limiter.acquire(now)).isZero();
        }
        // 第 6 条被限流，需要等待到下一秒
        assertThat(limiter.acquire(now)).isGreaterThan(0);
        // 一秒后恢复
        assertThat(limiter.acquire(now + 1_001)).isZero();
    }

    @Test
    void extractUrlSupportsPlainAndJsonConfig() {
        assertThat(FeishuWebhookClient.extractUrl("https://open.feishu.cn/open-apis/bot/v2/hook/abc"))
                .isEqualTo("https://open.feishu.cn/open-apis/bot/v2/hook/abc");
        assertThat(FeishuWebhookClient.extractUrl(
                        "{\"webhookUrl\":\"https://open.feishu.cn/open-apis/bot/v2/hook/xyz\",\"secret\":\"s\"}"))
                .isEqualTo("https://open.feishu.cn/open-apis/bot/v2/hook/xyz");
    }

    @Test
    void escapeProducesValidJsonString() {
        assertThat(FeishuWebhookClient.escape("a\"b\nc\\d")).isEqualTo("a\\\"b\\nc\\\\d");
    }

    @Test
    void backoffIsExponentialAndCapped() {
        assertThat(FeishuWebhookClient.backoff(1).toMillis()).isEqualTo(1_000);
        assertThat(FeishuWebhookClient.backoff(2).toMillis()).isEqualTo(3_000);
        assertThat(FeishuWebhookClient.backoff(3).toMillis()).isEqualTo(9_000);
        assertThat(FeishuWebhookClient.backoff(5).toMillis()).isEqualTo(9_000);
    }
}
