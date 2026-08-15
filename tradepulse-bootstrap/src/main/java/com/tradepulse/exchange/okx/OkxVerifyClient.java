package com.tradepulse.exchange.okx;

import java.time.Duration;
import java.time.Instant;

import org.springframework.beans.factory.annotation.Value;
import org.springframework.http.client.SimpleClientHttpRequestFactory;
import org.springframework.stereotype.Component;
import org.springframework.web.client.RestClient;

import tools.jackson.databind.JsonNode;
import tools.jackson.databind.json.JsonMapper;

@Component
public class OkxVerifyClient {

    static final String BALANCE_PATH = "/api/v5/account/balance";

    private static final JsonMapper MAPPER = JsonMapper.builder().build();

    private final String prodBaseUrl;
    private final String demoBaseUrl;

    public OkxVerifyClient(
            @Value("${tradepulse.exchange.okx.base-url:https://www.okx.com}") String prodBaseUrl,
            @Value("${tradepulse.exchange.okx.demo-base-url:https://www.okx.com}") String demoBaseUrl) {
        this.prodBaseUrl = trimSlash(prodBaseUrl);
        this.demoBaseUrl = trimSlash(demoBaseUrl);
    }

    public void verify(String apiKey, String apiSecret, String passphrase, boolean demo) {
        verify(apiKey, apiSecret, passphrase, demo, Instant.now());
    }

    public void verify(
            String apiKey, String apiSecret, String passphrase, boolean demo, Instant now) {
        String base = demo ? demoBaseUrl : prodBaseUrl;
        String timestamp = OkxSigner.isoTimestamp(now);
        String sign = OkxSigner.sign(timestamp, "GET", BALANCE_PATH, "", apiSecret);

        SimpleClientHttpRequestFactory factory = new SimpleClientHttpRequestFactory();
        factory.setConnectTimeout(Duration.ofSeconds(5));
        factory.setReadTimeout(Duration.ofSeconds(5));
        try {
            String body =
                    RestClient.builder()
                            .baseUrl(base)
                            .requestFactory(factory)
                            .build()
                            .get()
                            .uri(BALANCE_PATH)
                            .header("OK-ACCESS-KEY", apiKey)
                            .header("OK-ACCESS-SIGN", sign)
                            .header("OK-ACCESS-TIMESTAMP", timestamp)
                            .header("OK-ACCESS-PASSPHRASE", passphrase)
                            .headers(
                                    headers -> {
                                        if (demo) {
                                            headers.add("x-simulated-trading", "1");
                                        }
                                    })
                            .retrieve()
                            .body(String.class);
            requireSuccess(body);
        } catch (OkxVerifyException ex) {
            throw ex;
        } catch (RuntimeException ex) {
            throw new OkxVerifyException("exchange ping failed", ex);
        }
    }

    private static void requireSuccess(String body) {
        if (body == null || body.isBlank()) {
            throw new OkxVerifyException("empty OKX response");
        }
        try {
            JsonNode node = MAPPER.readTree(body);
            String code = node.path("code").asText();
            if (!"0".equals(code)) {
                String msg = node.path("msg").asText();
                throw new OkxVerifyException((code.isBlank() ? "unknown" : code) + " " + msg);
            }
        } catch (OkxVerifyException ex) {
            throw ex;
        } catch (Exception ex) {
            throw new OkxVerifyException("OKX response not JSON", ex);
        }
    }

    private static String trimSlash(String raw) {
        if (raw == null || raw.isBlank()) {
            return "https://www.okx.com";
        }
        return raw.endsWith("/") ? raw.substring(0, raw.length() - 1) : raw;
    }

    public static class OkxVerifyException extends RuntimeException {
        public OkxVerifyException(String message) {
            super(message);
        }

        public OkxVerifyException(String message, Throwable cause) {
            super(message, cause);
        }
    }
}
