package com.tradepulse.agent.service;

import java.time.Duration;
import java.util.List;
import java.util.Map;

import org.springframework.http.HttpHeaders;
import org.springframework.http.HttpStatus;
import org.springframework.http.MediaType;
import org.springframework.http.client.JdkClientHttpRequestFactory;
import org.springframework.stereotype.Component;
import org.springframework.web.client.RestClient;
import org.springframework.web.client.RestClientException;
import org.springframework.web.client.RestClientResponseException;

import com.tradepulse.config.TradePulseProperties;
import com.tradepulse.web.ApiException;
import com.tradepulse.web.ErrorCode;

import tools.jackson.databind.JsonNode;
import tools.jackson.databind.json.JsonMapper;

@Component
public class AgentLlmClient {

    static final String SYSTEM_PROMPT =
            "You are a read-only TradePulse assistant / 只读助手。"
                    + " Do not execute trades, withdraw funds, or change passwords / 不得声称可下单、撤资或改密。"
                    + " Never request or reveal secrets / 不得索取或泄露密钥。";

    private static final JsonMapper MAPPER = JsonMapper.builder().build();

    private final TradePulseProperties properties;

    public AgentLlmClient(TradePulseProperties properties) {
        this.properties = properties;
    }

    public boolean enabled() {
        return properties.agent().llm().enabled();
    }

    public String complete(String userText) {
        TradePulseProperties.Llm llm = properties.agent().llm();
        String payload = writeRequest(llm.model(), userText == null ? "" : userText);
        String body;
        try {
            body = restClient(llm)
                    .post()
                    .uri(normalizePath(llm.path()))
                    .header(HttpHeaders.AUTHORIZATION, "Bearer " + llm.apiKey())
                    .contentType(MediaType.APPLICATION_JSON)
                    .body(payload)
                    .retrieve()
                    .body(String.class);
        } catch (RestClientResponseException ex) {
            throw upstream(HttpStatus.BAD_GATEWAY, "LLM request failed");
        } catch (RestClientException ex) {
            throw upstream(HttpStatus.SERVICE_UNAVAILABLE, "LLM request timed out");
        } catch (ApiException ex) {
            throw ex;
        } catch (RuntimeException ex) {
            throw upstream(HttpStatus.BAD_GATEWAY, "LLM request failed");
        }
        return parseContent(body);
    }

    private static RestClient restClient(TradePulseProperties.Llm llm) {
        Duration timeout = llm.timeout();
        JdkClientHttpRequestFactory factory = new JdkClientHttpRequestFactory();
        factory.setReadTimeout(timeout);
        return RestClient.builder().baseUrl(trimSlash(llm.baseUrl())).requestFactory(factory).build();
    }

    private static String writeRequest(String model, String userText) {
        return MAPPER.writeValueAsString(
                Map.of(
                        "model",
                        model,
                        "messages",
                        List.of(
                                Map.of("role", "system", "content", SYSTEM_PROMPT),
                                Map.of("role", "user", "content", userText))));
    }

    private static String parseContent(String body) {
        if (body == null || body.isBlank()) {
            throw upstream(HttpStatus.BAD_GATEWAY, "LLM response invalid");
        }
        try {
            JsonNode content = MAPPER.readTree(body).path("choices").path(0).path("message").path("content");
            if (content.isMissingNode() || content.isNull() || content.asString().isBlank()) {
                throw upstream(HttpStatus.BAD_GATEWAY, "LLM response invalid");
            }
            return content.asString();
        } catch (ApiException ex) {
            throw ex;
        } catch (RuntimeException ex) {
            throw upstream(HttpStatus.BAD_GATEWAY, "LLM response invalid");
        }
    }

    private static ApiException upstream(HttpStatus status, String message) {
        return new ApiException(ErrorCode.UPSTREAM_ERROR, status, message);
    }

    private static String trimSlash(String raw) {
        if (raw == null || raw.isBlank()) {
            return "";
        }
        return raw.endsWith("/") ? raw.substring(0, raw.length() - 1) : raw;
    }

    private static String normalizePath(String path) {
        if (path == null || path.isBlank()) {
            return "/v1/chat/completions";
        }
        return path.startsWith("/") ? path : "/" + path;
    }
}
