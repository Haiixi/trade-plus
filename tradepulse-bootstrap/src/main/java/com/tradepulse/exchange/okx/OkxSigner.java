package com.tradepulse.exchange.okx;

import java.nio.charset.StandardCharsets;
import java.security.GeneralSecurityException;
import java.time.Instant;
import java.util.Base64;
import java.util.Locale;

import javax.crypto.Mac;
import javax.crypto.spec.SecretKeySpec;

public final class OkxSigner {

    private OkxSigner() {}

    public static String isoTimestamp(Instant instant) {
        return instant.toString();
    }

    public static String sign(
            String timestamp, String method, String requestPath, String body, String secret) {
        String prehash =
                timestamp
                        + method.toUpperCase(Locale.ROOT)
                        + requestPath
                        + (body == null ? "" : body);
        try {
            Mac mac = Mac.getInstance("HmacSHA256");
            mac.init(new SecretKeySpec(secret.getBytes(StandardCharsets.UTF_8), "HmacSHA256"));
            return Base64.getEncoder()
                    .encodeToString(mac.doFinal(prehash.getBytes(StandardCharsets.UTF_8)));
        } catch (GeneralSecurityException ex) {
            throw new IllegalStateException("OKX HMAC-SHA256 unavailable", ex);
        }
    }
}
