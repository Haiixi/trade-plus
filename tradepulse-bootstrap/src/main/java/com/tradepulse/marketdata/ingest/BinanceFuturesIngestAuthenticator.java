package com.tradepulse.marketdata.ingest;

import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.time.Clock;
import java.time.Instant;
import java.util.HexFormat;
import java.util.Map;
import java.util.concurrent.ConcurrentHashMap;

import javax.crypto.Mac;
import javax.crypto.spec.SecretKeySpec;

import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.http.HttpStatus;
import org.springframework.stereotype.Component;

import com.tradepulse.web.ApiException;
import com.tradepulse.web.ErrorCode;

@Component
public class BinanceFuturesIngestAuthenticator {

    private static final String HMAC_ALGORITHM = "HmacSHA256";
    private static final int MAX_NONCE_LENGTH = 128;

    private final BinanceFuturesIngestProperties properties;
    private final Clock clock;
    private final Map<String, Instant> usedNonces = new ConcurrentHashMap<>();

    @Autowired
    public BinanceFuturesIngestAuthenticator(BinanceFuturesIngestProperties properties) {
        this(properties, Clock.systemUTC());
    }

    BinanceFuturesIngestAuthenticator(BinanceFuturesIngestProperties properties, Clock clock) {
        this.properties = properties;
        this.clock = clock;
    }

    public void verify(
            String timestampHeader,
            String nonce,
            String signature,
            String method,
            String requestTarget,
            byte[] body) {
        if (properties.secret().isBlank()) {
            throw unauthorized();
        }
        if (nonce == null || nonce.isBlank() || nonce.length() > MAX_NONCE_LENGTH) {
            throw unauthorized();
        }

        long timestamp;
        try {
            timestamp = Long.parseLong(timestampHeader);
        } catch (RuntimeException ex) {
            throw unauthorized();
        }

        Instant now = clock.instant();
        Instant requestTime = Instant.ofEpochSecond(timestamp);
        if (requestTime.isBefore(now.minus(properties.maxClockSkew()))
                || requestTime.isAfter(now.plus(properties.maxClockSkew()))) {
            throw unauthorized();
        }

        String bodyHash = sha256Hex(body == null ? new byte[0] : body);
        String canonical = String.join(
                "\n", timestampHeader, nonce, method.toUpperCase(), requestTarget, bodyHash);
        byte[] expected = hmac(properties.secret(), canonical);
        byte[] supplied;
        try {
            supplied = HexFormat.of().parseHex(signature == null ? "" : signature);
        } catch (IllegalArgumentException ex) {
            throw unauthorized();
        }
        if (!MessageDigest.isEqual(expected, supplied)) {
            throw unauthorized();
        }

        usedNonces.entrySet().removeIf(entry -> entry.getValue().isBefore(now));
        Instant expiresAt = now.plus(properties.maxClockSkew());
        if (usedNonces.putIfAbsent(nonce, expiresAt) != null) {
            throw unauthorized();
        }
    }

    private static byte[] hmac(String secret, String canonical) {
        try {
            Mac mac = Mac.getInstance(HMAC_ALGORITHM);
            mac.init(new SecretKeySpec(secret.getBytes(StandardCharsets.UTF_8), HMAC_ALGORITHM));
            return mac.doFinal(canonical.getBytes(StandardCharsets.UTF_8));
        } catch (Exception ex) {
            throw new IllegalStateException("Unable to calculate ingest signature", ex);
        }
    }

    public static String sha256Hex(byte[] body) {
        try {
            return HexFormat.of().formatHex(MessageDigest.getInstance("SHA-256").digest(body));
        } catch (Exception ex) {
            throw new IllegalStateException("Unable to calculate request digest", ex);
        }
    }

    private static ApiException unauthorized() {
        return new ApiException(
                ErrorCode.UNAUTHORIZED, HttpStatus.UNAUTHORIZED, "Invalid ingest credentials")
                .withMessageZh("数据接入凭证无效");
    }
}
