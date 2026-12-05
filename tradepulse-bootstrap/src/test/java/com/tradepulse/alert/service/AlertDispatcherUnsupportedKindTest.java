package com.tradepulse.alert.service;

import static org.assertj.core.api.Assertions.assertThat;
import static org.mockito.ArgumentMatchers.anyString;
import static org.mockito.Mockito.mock;
import static org.mockito.Mockito.when;

import java.util.List;

import org.junit.jupiter.api.Test;

import com.tradepulse.alert.domain.AlertChannel;
import com.tradepulse.alert.domain.AlertEvent;
import com.tradepulse.alert.domain.AlertLevel;
import com.tradepulse.exchange.crypto.SecretCrypto;

/** 投递兜底：EMAIL / SMS 等存量渠道被选中时明确失败、不消耗 attempts（设计 §8）。 */
class AlertDispatcherUnsupportedKindTest {

    private static final String TEST_KEY = "tradepulse-dev-aes-key-32bytes!!";

    private final AlertChannelCrypto channelCrypto =
            new AlertChannelCrypto(new SecretCrypto(TEST_KEY));

    @Test
    void unsupportedKind_failsWithNote_andConsumesNoAttempts() {
        AlertDispatcher dispatcher = newDispatcher(mock(FeishuWebhookClient.class));
        AlertChannel legacy = AlertChannel.of(1L, "EMAIL", "旧邮件渠道", "legacy-config");
        AlertEvent event = AlertEvent.of(
                1L, "", "SIGNAL_CREATED", AlertLevel.WARN, "标题", "正文", null);

        AlertDispatcher.Result result = dispatcher.dispatch(event, List.of(legacy));

        assertThat(result.status()).isEqualTo("FAILED");
        assertThat(result.attempts()).isZero();
        assertThat(result.note())
                .contains("旧邮件渠道")
                .contains("EMAIL")
                .contains("暂无投递实现")
                .contains("请改用飞书或企业微信渠道");
    }

    /** 混合渠道：存量类型只记失败、零 attempts，支持类型照常尝试互不影响。 */
    @Test
    void mixedChannels_unsupportedOnlyAddsFailure() {
        FeishuWebhookClient feishuClient = mock(FeishuWebhookClient.class);
        when(feishuClient.sendText(anyString(), anyString())).thenReturn("boom");
        AlertDispatcher dispatcher = newDispatcher(feishuClient);
        AlertChannel legacy = AlertChannel.of(1L, "SMS", "旧短信渠道", "legacy-config");
        AlertChannel supported = AlertChannel.of(1L, "FEISHU_WEBHOOK", "飞书渠道", "not-a-url");
        AlertEvent event = AlertEvent.of(
                1L, "", "SIGNAL_CREATED", AlertLevel.WARN, "标题", "正文", null);

        AlertDispatcher.Result result = dispatcher.dispatch(event, List.of(legacy, supported));

        // 支持渠道耗尽 MAX_ATTEMPTS=5 次重试（需求 §3.4 A7），存量渠道不消耗任何 attempts
        assertThat(result.attempts()).isEqualTo(5);
        assertThat(result.status()).isEqualTo("FAILED");
        assertThat(result.note()).contains("旧短信渠道").contains("暂无投递实现");
    }

    private AlertDispatcher newDispatcher(FeishuWebhookClient feishuClient) {
        return new AlertDispatcher(
                feishuClient,
                mock(WecomWebhookClient.class),
                mock(FeishuAppClient.class),
                mock(ChartSnapshotService.class),
                new OutboundRateLimiter(),
                channelCrypto);
    }
}
