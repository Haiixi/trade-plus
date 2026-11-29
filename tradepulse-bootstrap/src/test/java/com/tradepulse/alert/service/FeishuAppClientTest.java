package com.tradepulse.alert.service;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatThrownBy;

import org.junit.jupiter.api.Test;

class FeishuAppClientTest {

    @Test
    void parsesAppConfig() {
        FeishuAppClient.Config config = FeishuAppClient.parseConfig(
                "{\"appId\":\"cli_abc\",\"appSecret\":\"secret\",\"chatId\":\"oc_123\"}");

        assertThat(config.appId()).isEqualTo("cli_abc");
        assertThat(config.appSecret()).isEqualTo("secret");
        assertThat(config.chatId()).isEqualTo("oc_123");
    }

    @Test
    void rejectsConfigMissingFields() {
        assertThatThrownBy(() -> FeishuAppClient.parseConfig("{\"appId\":\"cli_abc\"}"))
                .isInstanceOf(IllegalArgumentException.class)
                .hasMessageContaining("appSecret");
        assertThatThrownBy(() -> FeishuAppClient.parseConfig(""))
                .isInstanceOf(IllegalArgumentException.class);
    }

    @Test
    void buildsInteractiveCard() {
        String card = FeishuAppClient.buildCard("【WARN】ETH 信号\n入场 1895");

        assertThat(card).contains("\"wide_screen_mode\":true");
        assertThat(card).contains("lark_md");
        assertThat(card).contains("TradePulse");
        // 换行被转义，卡片内不出现裸换行
        assertThat(card).doesNotContain("\n");
    }

    @Test
    void jsonStringEscapesQuotesAndBackslashes() {
        assertThat(FeishuAppClient.jsonString("{\"a\":1}"))
                .isEqualTo("\"{\\\"a\\\":1}\"");
        assertThat(FeishuAppClient.jsonString("a\\b")).isEqualTo("\"a\\\\b\"");
    }
}
