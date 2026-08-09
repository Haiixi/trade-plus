package com.tradepulse.marketdata.ingest;

import static org.assertj.core.api.Assertions.assertThatThrownBy;

import java.nio.charset.StandardCharsets;
import java.time.Clock;
import java.time.Duration;
import java.time.Instant;
import java.time.ZoneOffset;

import org.junit.jupiter.api.Test;

import com.tradepulse.web.ApiException;

class BinanceFuturesIngestAuthenticatorTest {

    private static final Instant NOW = Instant.parse("2026-08-09T04:00:00Z");
    private static final String SECRET = "test-ingest-secret";
    private static final String PATH = "/internal/v1/marketdata/binance-futures/candles";

    @Test
    void verify_acceptsValidSignatureAndRejectsReplay() {
        BinanceFuturesIngestAuthenticator authenticator = authenticator();
        byte[] body = "{\"candles\":[]}".getBytes(StandardCharsets.UTF_8);
        String timestamp = Long.toString(NOW.getEpochSecond());
        String signature = signature(timestamp, "nonce-1", "POST", PATH, body);

        authenticator.verify(timestamp, "nonce-1", signature, "POST", PATH, body);

        assertThatThrownBy(
                        () -> authenticator.verify(
                                timestamp, "nonce-1", signature, "POST", PATH, body))
                .isInstanceOf(ApiException.class)
                .hasMessage("Invalid ingest credentials");
    }

    @Test
    void verify_rejectsStaleTimestampAndTamperedBody() {
        BinanceFuturesIngestAuthenticator authenticator = authenticator();
        byte[] body = "payload".getBytes(StandardCharsets.UTF_8);
        String staleTimestamp = Long.toString(NOW.minus(Duration.ofMinutes(6)).getEpochSecond());
        String staleSignature = signature(staleTimestamp, "nonce-stale", "POST", PATH, body);

        assertThatThrownBy(
                        () -> authenticator.verify(
                                staleTimestamp,
                                "nonce-stale",
                                staleSignature,
                                "POST",
                                PATH,
                                body))
                .isInstanceOf(ApiException.class);

        String timestamp = Long.toString(NOW.getEpochSecond());
        String signature = signature(timestamp, "nonce-tampered", "POST", PATH, body);
        assertThatThrownBy(
                        () -> authenticator.verify(
                                timestamp,
                                "nonce-tampered",
                                signature,
                                "POST",
                                PATH,
                                "different".getBytes(StandardCharsets.UTF_8)))
                .isInstanceOf(ApiException.class);
    }

    private static BinanceFuturesIngestAuthenticator authenticator() {
        return new BinanceFuturesIngestAuthenticator(
                new BinanceFuturesIngestProperties(SECRET, Duration.ofMinutes(5)),
                Clock.fixed(NOW, ZoneOffset.UTC));
    }

    private static String signature(
            String timestamp, String nonce, String method, String path, byte[] body) {
        String canonical = String.join(
                "\n",
                timestamp,
                nonce,
                method,
                path,
                BinanceFuturesIngestAuthenticator.sha256Hex(body));
        try {
            var mac = javax.crypto.Mac.getInstance("HmacSHA256");
            mac.init(new javax.crypto.spec.SecretKeySpec(
                    SECRET.getBytes(StandardCharsets.UTF_8), "HmacSHA256"));
            return java.util.HexFormat.of().formatHex(
                    mac.doFinal(canonical.getBytes(StandardCharsets.UTF_8)));
        } catch (Exception ex) {
            throw new IllegalStateException(ex);
        }
    }
}
