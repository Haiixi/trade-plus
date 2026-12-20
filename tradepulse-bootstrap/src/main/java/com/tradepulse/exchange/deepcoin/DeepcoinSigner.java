package com.tradepulse.exchange.deepcoin;

import java.nio.charset.StandardCharsets;
import java.security.GeneralSecurityException;
import java.time.Instant;
import java.time.ZoneOffset;
import java.time.format.DateTimeFormatter;
import java.util.ArrayList;
import java.util.Arrays;
import java.util.Base64;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.regex.Pattern;

import javax.crypto.Mac;
import javax.crypto.spec.SecretKeySpec;

/**
 * Deepcoin 签名（官方 SDK 与文档一致口径）：
 * {@code Base64(HMAC-SHA256(secret, timestamp + METHOD + requestPath + rawBody))}。
 *
 * <p>时间戳为 ISO8601 毫秒 UTC（{@code 2026-12-20T12:00:00.123Z}）；GET 的 rawBody 为空串，
 * POST 的 rawBody 与实际发送的字节串一致。查询串固定为参数名按字节序升序、{@code k=v} 用
 * {@code &} 连接、值不转义，且值只允许 {@code ^[A-Za-z0-9._~-]*$}，否则拒绝而不做转义猜测。
 */
public final class DeepcoinSigner {

    private static final DateTimeFormatter TIMESTAMP_FORMAT =
            DateTimeFormatter.ofPattern("yyyy-MM-dd'T'HH:mm:ss.SSS'Z'").withZone(ZoneOffset.UTC);
    private static final Pattern QUERY_VALUE = Pattern.compile("^[A-Za-z0-9._~-]*$");
    private static final String HMAC_ALGORITHM = "HmacSHA256";

    private DeepcoinSigner() {}

    /** ISO8601 毫秒 UTC，形如 {@code 2026-12-20T12:00:00.123Z}。 */
    public static String timestamp(Instant instant) {
        if (instant == null) {
            throw new IllegalArgumentException("timestamp instant is required");
        }
        return TIMESTAMP_FORMAT.format(instant);
    }

    /** 计算 DC-ACCESS-SIGN；method 大写参与签名。 */
    public static String sign(
            String secret,
            String timestamp,
            String method,
            String requestPathWithQuery,
            String rawBody) {
        if (secret == null || secret.isEmpty()) {
            throw new IllegalArgumentException("secret is required");
        }
        if (timestamp == null || timestamp.isEmpty()) {
            throw new IllegalArgumentException("timestamp is required");
        }
        if (method == null || method.isBlank()) {
            throw new IllegalArgumentException("method is required");
        }
        if (requestPathWithQuery == null || requestPathWithQuery.isEmpty()) {
            throw new IllegalArgumentException("requestPath is required");
        }
        String prehash = timestamp
                + method.toUpperCase(Locale.ROOT)
                + requestPathWithQuery
                + (rawBody == null ? "" : rawBody);
        try {
            Mac mac = Mac.getInstance(HMAC_ALGORITHM);
            mac.init(new SecretKeySpec(secret.getBytes(StandardCharsets.UTF_8), HMAC_ALGORITHM));
            return Base64.getEncoder()
                    .encodeToString(mac.doFinal(prehash.getBytes(StandardCharsets.UTF_8)));
        } catch (GeneralSecurityException ex) {
            throw new IllegalStateException("Deepcoin HMAC-SHA256 unavailable", ex);
        }
    }

    /**
     * 固定口径的查询串：参数名按 UTF-8 字节序升序，{@code k=v} 用 {@code &} 连接，值不转义。
     * 值为 null 或含白名单外字符时抛 {@link IllegalArgumentException}（UNSUPPORTED_QUERY_VALUE）。
     */
    public static String canonicalQuery(Map<String, String> params) {
        if (params == null || params.isEmpty()) {
            return "";
        }
        List<String> keys = new ArrayList<>(params.keySet());
        for (String key : keys) {
            if (key == null || key.isEmpty()) {
                throw new IllegalArgumentException("UNSUPPORTED_QUERY_KEY");
            }
        }
        keys.sort((a, b) ->
                Arrays.compareUnsigned(a.getBytes(StandardCharsets.UTF_8), b.getBytes(StandardCharsets.UTF_8)));
        StringBuilder query = new StringBuilder();
        for (String key : keys) {
            String value = params.get(key);
            if (value == null || !QUERY_VALUE.matcher(value).matches()) {
                throw new IllegalArgumentException("UNSUPPORTED_QUERY_VALUE: " + key);
            }
            if (query.length() > 0) {
                query.append('&');
            }
            query.append(key).append('=').append(value);
        }
        return query.toString();
    }
}
