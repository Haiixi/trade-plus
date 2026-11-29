package com.tradepulse.alert.service;

import org.springframework.http.MediaType;
import org.springframework.stereotype.Component;
import org.springframework.web.client.RestClient;

import lombok.extern.slf4j.Slf4j;

/**
 * 企业微信群机器人 webhook 客户端：发送纯文本消息。
 *
 * <p>消息体：{@code {"msgtype":"text","text":{"content":"..."}}}；
 * 企业微信同样限制 20 条/分钟，限流由 {@link OutboundRateLimiter} 统一控制。
 */
@Component
@Slf4j
public class WecomWebhookClient {

    private final RestClient restClient = RestClient.builder()
            .requestFactory(new org.springframework.http.client.SimpleClientHttpRequestFactory() {
                {
                    setConnectTimeout(3_000);
                    setReadTimeout(5_000);
                }
            })
            .build();

    /** 发送文本；成功返回 null，失败返回原因。 */
    public String sendText(String config, String text) {
        String url;
        try {
            url = FeishuWebhookClient.extractUrl(config);
        } catch (IllegalArgumentException ex) {
            return ex.getMessage();
        }
        String payload = "{\"msgtype\":\"text\",\"text\":{\"content\":"
                + "\"" + FeishuWebhookClient.escape(text) + "\"}}";
        try {
            restClient.post()
                    .uri(url)
                    .contentType(MediaType.APPLICATION_JSON)
                    .body(payload)
                    .retrieve()
                    .toBodilessEntity();
            return null;
        } catch (RuntimeException ex) {
            log.warn("企业微信发送失败：{}", ex.getMessage());
            return ex.getMessage();
        }
    }
}
