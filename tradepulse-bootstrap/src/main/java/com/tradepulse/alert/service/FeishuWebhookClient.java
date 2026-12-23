package com.tradepulse.alert.service;

import java.time.Duration;
import java.util.regex.Matcher;
import java.util.regex.Pattern;

import org.springframework.beans.factory.annotation.Value;
import org.springframework.http.MediaType;
import org.springframework.stereotype.Component;
import org.springframework.web.client.RestClient;

import lombok.extern.slf4j.Slf4j;

/**
 * 飞书自定义机器人 webhook 客户端：发送纯文本消息。
 *
 * <p>消息体：{@code {"msg_type":"text","content":{"text":"..."}}}；限流由
 * {@link OutboundRateLimiter} 负责，失败重试由调用方控制。
 */
@Component
@Slf4j
public class FeishuWebhookClient {

    /** 外发总开关关闭时的明确错误（R30 F-72：入口防御性校验，不构造/不发送请求）。 */
    public static final String OUTBOUND_DISABLED_ERROR =
            "告警外发已禁用（tradepulse.alerts.outbound-enabled=false）";

    private static final Pattern URL_IN_JSON = Pattern.compile("\"webhookUrl\"\\s*:\\s*\"([^\"]+)\"");

    private final RestClient restClient = RestClient.builder()
            .requestFactory(new org.springframework.http.client.SimpleClientHttpRequestFactory() {
                {
                    setConnectTimeout(3_000);
                    setReadTimeout(5_000);
                }
            })
            .build();

    private final boolean outboundEnabled;

    public FeishuWebhookClient(
            @Value("${tradepulse.alerts.outbound-enabled:true}") boolean outboundEnabled) {
        this.outboundEnabled = outboundEnabled;
    }

    /** 从渠道配置里取出 webhook 地址：配置可以是纯 URL 或 JSON 文本。 */
    public static String extractUrl(String config) {
        if (config == null || config.isBlank()) {
            throw new IllegalArgumentException("渠道配置为空");
        }
        String trimmed = config.trim();
        if (trimmed.startsWith("http://") || trimmed.startsWith("https://")) {
            return trimmed;
        }
        Matcher matcher = URL_IN_JSON.matcher(trimmed);
        if (matcher.find()) {
            return matcher.group(1);
        }
        throw new IllegalArgumentException("渠道配置缺少 webhookUrl");
    }

    /** 发送文本；成功返回 null，失败返回原因。 */
    public String sendText(String config, String text) {
        if (!outboundEnabled) {
            return OUTBOUND_DISABLED_ERROR;
        }
        String url;
        try {
            url = extractUrl(config);
        } catch (IllegalArgumentException ex) {
            return ex.getMessage();
        }
        String payload = "{\"msg_type\":\"text\",\"content\":{\"text\":" + escape(text) + "}}";
        try {
            restClient.post()
                    .uri(url)
                    .contentType(MediaType.APPLICATION_JSON)
                    .body(payload)
                    .retrieve()
                    .toBodilessEntity();
            return null;
        } catch (RuntimeException ex) {
            log.warn("飞书发送失败：{}", ex.getMessage());
            return ex.getMessage();
        }
    }

    static String escape(String text) {
        StringBuilder sb = new StringBuilder(text.length() + 8);
        for (int i = 0; i < text.length(); i++) {
            char c = text.charAt(i);
            switch (c) {
                case '"' -> sb.append("\\\"");
                case '\\' -> sb.append("\\\\");
                case '\n' -> sb.append("\\n");
                case '\r' -> sb.append("\\r");
                case '\t' -> sb.append("\\t");
                default -> {
                    if (c < 0x20) {
                        sb.append(String.format("\\u%04x", (int) c));
                    } else {
                        sb.append(c);
                    }
                }
            }
        }
        return sb.toString();
    }

    /** 指数退避序列：1s / 3s / 9s，之后维持 9s 上限（配合 MAX_ATTEMPTS=5）。 */
    public static Duration backoff(int attempt) {
        long millis = (long) (1000 * Math.pow(3, Math.max(0, attempt - 1)));
        return Duration.ofMillis(Math.min(millis, 9_000));
    }
}
