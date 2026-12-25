package com.tradepulse.alert.service;

import java.time.Instant;
import java.util.Map;
import java.util.concurrent.ConcurrentHashMap;
import java.util.regex.Matcher;
import java.util.regex.Pattern;

import org.springframework.beans.factory.annotation.Value;
import org.springframework.http.MediaType;
import org.springframework.stereotype.Component;
import org.springframework.web.client.RestClient;

import lombok.extern.slf4j.Slf4j;

/**
 * 飞书自建应用客户端（设计 §3.6 正式方案）。
 *
 * <p>配置 JSON：{@code {"appId":"cli_x","appSecret":"...","chatId":"oc_x"}}。
 * tenant_access_token 有效期 2 小时，缓存并提前 5 分钟刷新；消息用 interactive 卡片，
 * 后续可上传图表快照（{@link #uploadImage}）后把 image_key 放进卡片。
 */
@Component
@Slf4j
public class FeishuAppClient {

    /** 外发总开关关闭时的明确错误（R30 F-72：入口防御性校验，不构造/不发送请求）。 */
    public static final String OUTBOUND_DISABLED_ERROR =
            "告警外发已禁用（tradepulse.alerts.outbound-enabled=false）";

    private static final String BASE = "https://open.feishu.cn/open-apis";
    private static final long REFRESH_AHEAD_SECONDS = 300;

    private static final Pattern APP_ID = Pattern.compile("\"appId\"\\s*:\\s*\"([^\"]+)\"");
    private static final Pattern APP_SECRET = Pattern.compile("\"appSecret\"\\s*:\\s*\"([^\"]+)\"");
    private static final Pattern CHAT_ID = Pattern.compile("\"chatId\"\\s*:\\s*\"([^\"]+)\"");

    private final RestClient restClient = RestClient.builder()
            .requestFactory(new org.springframework.http.client.SimpleClientHttpRequestFactory() {
                {
                    setConnectTimeout(5_000);
                    setReadTimeout(10_000);
                }
            })
            .build();

    private final boolean outboundEnabled;

    private final Map<String, CachedToken> tokens = new ConcurrentHashMap<>();

    public FeishuAppClient(
            @Value("${tradepulse.alerts.outbound-enabled:true}") boolean outboundEnabled) {
        this.outboundEnabled = outboundEnabled;
    }

    record CachedToken(String token, Instant expiresAt) {
        boolean valid() {
            return token != null && expiresAt.isAfter(Instant.now());
        }
    }

    public record Config(String appId, String appSecret, String chatId) {
    }

    public static Config parseConfig(String raw) {
        if (raw == null || raw.isBlank()) {
            throw new IllegalArgumentException("渠道配置为空");
        }
        String appId = extract(APP_ID, raw, "appId");
        String appSecret = extract(APP_SECRET, raw, "appSecret");
        String chatId = extract(CHAT_ID, raw, "chatId");
        return new Config(appId, appSecret, chatId);
    }

    /** 发送文本卡片；成功返回 null，失败返回原因。 */
    public String sendText(String config, String text) {
        return sendCard(config, text, null);
    }

    /** 发送卡片，可选附带图表快照（image_key）；成功返回 null，失败返回原因。 */
    public String sendCard(String config, String text, String imageKey) {
        if (!outboundEnabled) {
            return OUTBOUND_DISABLED_ERROR;
        }
        Config cfg;
        try {
            cfg = parseConfig(config);
        } catch (IllegalArgumentException ex) {
            return ex.getMessage();
        }
        String token;
        try {
            token = token(cfg);
        } catch (RuntimeException ex) {
            return "获取 tenant_access_token 失败：" + ex.getMessage();
        }
        String content = buildCard(text, imageKey);
        String payload = "{\"receive_id\":\"" + cfg.chatId()
                + "\",\"msg_type\":\"interactive\",\"content\":" + jsonString(content) + "}";
        try {
            restClient.post()
                    .uri(BASE + "/im/v1/messages?receive_id_type=chat_id")
                    .header("Authorization", "Bearer " + token)
                    .contentType(MediaType.APPLICATION_JSON)
                    .body(payload)
                    .retrieve()
                    .toBodilessEntity();
            return null;
        } catch (RuntimeException ex) {
            log.warn("飞书应用发送失败：{}", ex.getMessage());
            return ex.getMessage();
        }
    }

    /** 上传图片（图表快照），返回 image_key。 */
    public String uploadImage(String config, byte[] png, String fileName) {
        if (!outboundEnabled) {
            throw new IllegalStateException(OUTBOUND_DISABLED_ERROR);
        }
        Config cfg = parseConfig(config);
        String token = token(cfg);
        var body = new org.springframework.util.LinkedMultiValueMap<String, Object>();
        body.add("image", new org.springframework.core.io.ByteArrayResource(png) {
            @Override
            public String getFilename() {
                return fileName;
            }
        });
        var response = restClient.post()
                .uri(BASE + "/im/v1/images?image_type=message")
                .header("Authorization", "Bearer " + token)
                .contentType(MediaType.MULTIPART_FORM_DATA)
                .body(body)
                .retrieve()
                .body(Map.class);
        if (response == null || response.get("data") == null) {
            throw new IllegalStateException("上传图片响应缺少 data");
        }
        Object key = ((Map<?, ?>) response.get("data")).get("image_key");
        if (key == null) {
            throw new IllegalStateException("上传图片响应缺少 image_key");
        }
        return String.valueOf(key);
    }

    String token(Config cfg) {
        if (!outboundEnabled) {
            throw new IllegalStateException(OUTBOUND_DISABLED_ERROR);
        }
        CachedToken cached = tokens.get(cfg.appId());
        if (cached != null && cached.valid()) {
            return cached.token();
        }
        String payload = "{\"app_id\":\"" + cfg.appId()
                + "\",\"app_secret\":\"" + cfg.appSecret() + "\"}";
        Map<?, ?> response = restClient.post()
                .uri(BASE + "/auth/v3/tenant_access_token/internal")
                .contentType(MediaType.APPLICATION_JSON)
                .body(payload)
                .retrieve()
                .body(Map.class);
        if (response == null || response.get("tenant_access_token") == null) {
            throw new IllegalStateException("tenant_access_token 响应异常");
        }
        String value = String.valueOf(response.get("tenant_access_token"));
        long expire = response.get("expire") == null
                ? 7200L
                : Long.parseLong(String.valueOf(response.get("expire")));
        tokens.put(cfg.appId(), new CachedToken(
                value, Instant.now().plusSeconds(Math.max(60, expire - REFRESH_AHEAD_SECONDS))));
        return value;
    }

    static String buildCard(String text) {
        return buildCard(text, null);
    }

    static String buildCard(String text, String imageKey) {
        String esc = FeishuWebhookClient.escape(text);
        StringBuilder elements = new StringBuilder();
        elements.append("{\"tag\":\"div\",\"text\":{\"tag\":\"lark_md\",\"content\":\"").append(esc).append("\"}}");
        if (imageKey != null && !imageKey.isBlank()) {
            elements.append(",{\"tag\":\"img\",\"img_key\":\"").append(imageKey).append("\"}");
        }
        return "{\"config\":{\"wide_screen_mode\":true},"
                + "\"header\":{\"template\":\"blue\",\"title\":{\"tag\":\"plain_text\",\"content\":\"TradePulse 提醒\"}},"
                + "\"elements\":[" + elements + "]}";
    }

    static String jsonString(String raw) {
        return "\"" + raw.replace("\\", "\\\\").replace("\"", "\\\"") + "\"";
    }

    private static String extract(Pattern pattern, String raw, String field) {
        Matcher matcher = pattern.matcher(raw);
        if (!matcher.find()) {
            throw new IllegalArgumentException("渠道配置缺少 " + field);
        }
        return matcher.group(1);
    }
}
