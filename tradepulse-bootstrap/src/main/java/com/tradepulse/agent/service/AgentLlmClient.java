package com.tradepulse.agent.service;

import java.io.BufferedReader;
import java.io.InputStream;
import java.io.InputStreamReader;
import java.net.URI;
import java.net.http.HttpClient;
import java.net.http.HttpRequest;
import java.net.http.HttpResponse;
import java.nio.charset.StandardCharsets;
import java.time.Duration;
import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.function.Consumer;

import org.springframework.http.HttpHeaders;
import org.springframework.http.HttpStatus;
import org.springframework.http.MediaType;
import org.springframework.http.client.JdkClientHttpRequestFactory;
import org.springframework.stereotype.Component;
import org.springframework.web.client.RestClient;
import org.springframework.web.client.RestClientException;
import org.springframework.web.client.RestClientResponseException;

import com.tradepulse.web.ApiException;
import com.tradepulse.web.ErrorCode;

import tools.jackson.databind.JsonNode;
import tools.jackson.databind.json.JsonMapper;

@Component
public class AgentLlmClient {

    static final String SYSTEM_PROMPT =
            "You are the TradePulse assistant / TradePulse 助手。"
                    + " Use only the provided tools API (tool_calls); you may call tools across multiple turns until you can conclude."
                    + " Never print DSML, XML tool tags, <|…|> markup, function-call scaffolding, or raw tool JSON in the user-visible reply."
                    + " For advice questions (capital, trading style, pick strategy/stocks): "
                    + "(1) call summarize_trading_context first; "
                    + "(2) deepen with get_strategy / get_backtest_result only if needed; "
                    + "(3) call get_market_snapshots (or get_indicators with MA,RSI / list_candles) on candidate symbols; "
                    + "(4) end with a clear Chinese conclusion (策略建议 + 标的清单 + 本金适配)."
                    + " Indicators: use MA,BOLL,MACD,KDJ,RSI only (SMA/EMA map to MA)."
                    + " You may read strategies, subscriptions, backtests, paper accounts, books, market data, and watchlists."
                    + " You may write within tools that exist (strategies, subscriptions, backtests, PAPER orders, books, watchlists)."
                    + " For online facts / news / docs: use web_search then web_fetch on promising URLs; cite sources briefly."
                    + " Never create LIVE orders, exchange API keys, withdraw funds, or change passwords."
                    + " Never request or reveal secrets / 不得索取或泄露密钥。"
                    + " create_paper_order is PAPER-only; do not attempt LIVE.";

    private static final JsonMapper MAPPER = JsonMapper.builder().build();

    public String complete(LlmEndpoint endpoint, String userText) {
        LlmCompletion result =
                completeWithTools(
                        endpoint,
                        List.of(LlmMessage.system(SYSTEM_PROMPT), LlmMessage.user(userText == null ? "" : userText)),
                        null);
        if (result.content() == null || result.content().isBlank()) {
            throw upstream(HttpStatus.BAD_GATEWAY, "LLM response invalid", "LLM 响应不合法");
        }
        return result.content();
    }

    public LlmCompletion completeWithTools(
            LlmEndpoint endpoint, List<LlmMessage> messages, List<Map<String, Object>> tools) {
        String payload = writeRequest(endpoint.model(), messages, tools, false);
        String body;
        try {
            body = restClient(endpoint)
                    .post()
                    .uri(normalizePath(endpoint.path()))
                    .header(HttpHeaders.AUTHORIZATION, "Bearer " + endpoint.apiKey())
                    .contentType(MediaType.APPLICATION_JSON)
                    .body(payload)
                    .retrieve()
                    .body(String.class);
        } catch (RestClientResponseException ex) {
            throw upstream(
                    HttpStatus.BAD_GATEWAY,
                    summarizeUpstream(ex),
                    summarizeUpstreamZh(ex));
        } catch (RestClientException ex) {
            throw upstream(HttpStatus.SERVICE_UNAVAILABLE, "LLM request timed out", "LLM 请求超时");
        } catch (ApiException ex) {
            throw ex;
        } catch (RuntimeException ex) {
            throw upstream(HttpStatus.BAD_GATEWAY, "LLM request failed", "LLM 请求失败");
        }
        return parseCompletion(body);
    }

    /**
     * OpenAI-compatible streaming completion. Prefer when {@code tools} is empty so the final
     * answer can be forwarded token-by-token. Falls back to non-stream if tools are present.
     */
    public LlmCompletion completeWithToolsStreaming(
            LlmEndpoint endpoint,
            List<LlmMessage> messages,
            List<Map<String, Object>> tools,
            Consumer<String> onContentDelta) {
        if (tools != null && !tools.isEmpty()) {
            return completeWithTools(endpoint, messages, tools);
        }
        String payload = writeRequest(endpoint.model(), messages, tools, true);
        Duration timeout = endpoint.timeout() != null ? endpoint.timeout() : Duration.ofSeconds(180);
        HttpClient client =
                HttpClient.newBuilder().connectTimeout(Duration.ofSeconds(20)).build();
        HttpRequest request =
                HttpRequest.newBuilder()
                        .uri(URI.create(trimSlash(endpoint.baseUrl()) + normalizePath(endpoint.path())))
                        .timeout(timeout)
                        .header(HttpHeaders.AUTHORIZATION, "Bearer " + endpoint.apiKey())
                        .header(HttpHeaders.CONTENT_TYPE, MediaType.APPLICATION_JSON_VALUE)
                        .header(HttpHeaders.ACCEPT, "text/event-stream")
                        .POST(HttpRequest.BodyPublishers.ofString(payload))
                        .build();
        try {
            HttpResponse<InputStream> response =
                    client.send(request, HttpResponse.BodyHandlers.ofInputStream());
            if (response.statusCode() < 200 || response.statusCode() >= 300) {
                String errBody = new String(response.body().readAllBytes(), StandardCharsets.UTF_8);
                throw upstream(
                        HttpStatus.BAD_GATEWAY,
                        "LLM request failed (HTTP "
                                + response.statusCode()
                                + ")"
                                + (errBody.isBlank()
                                        ? ""
                                        : ": " + truncate(redactSecrets(errBody.trim()), 280)),
                        "LLM 请求失败（HTTP "
                                + response.statusCode()
                                + "）"
                                + (errBody.isBlank()
                                        ? ""
                                        : "：" + truncate(redactSecrets(errBody.trim()), 280)));
            }
            return parseStreamingCompletion(response.body(), onContentDelta);
        } catch (ApiException ex) {
            throw ex;
        } catch (InterruptedException ex) {
            Thread.currentThread().interrupt();
            throw upstream(HttpStatus.SERVICE_UNAVAILABLE, "LLM request timed out", "LLM 请求超时");
        } catch (java.net.http.HttpTimeoutException ex) {
            throw upstream(HttpStatus.SERVICE_UNAVAILABLE, "LLM request timed out", "LLM 请求超时");
        } catch (Exception ex) {
            throw upstream(HttpStatus.BAD_GATEWAY, "LLM request failed", "LLM 请求失败");
        }
    }

    private static LlmCompletion parseStreamingCompletion(
            InputStream stream, Consumer<String> onContentDelta) {
        StringBuilder content = new StringBuilder();
        try (BufferedReader reader =
                new BufferedReader(new InputStreamReader(stream, StandardCharsets.UTF_8))) {
            String line;
            while ((line = reader.readLine()) != null) {
                if (line.isBlank()) {
                    continue;
                }
                if (!line.startsWith("data:")) {
                    continue;
                }
                String data = line.substring(5).trim();
                if (data.isEmpty() || "[DONE]".equals(data)) {
                    continue;
                }
                JsonNode root = MAPPER.readTree(data);
                JsonNode delta = root.path("choices").path(0).path("delta");
                String piece = textOrNull(delta.path("content"));
                if (piece != null && !piece.isEmpty()) {
                    content.append(piece);
                    if (onContentDelta != null) {
                        onContentDelta.accept(piece);
                    }
                }
                // Some providers put the full message on the last chunk.
                if (piece == null) {
                    String msgContent = textOrNull(root.path("choices").path(0).path("message").path("content"));
                    if (msgContent != null && content.isEmpty()) {
                        content.append(msgContent);
                        if (onContentDelta != null) {
                            onContentDelta.accept(msgContent);
                        }
                    }
                }
            }
        } catch (ApiException ex) {
            throw ex;
        } catch (Exception ex) {
            throw upstream(HttpStatus.BAD_GATEWAY, "LLM stream invalid", "LLM 流式响应不合法");
        }
        String text = content.toString();
        if (text.isBlank()) {
            throw upstream(HttpStatus.BAD_GATEWAY, "LLM response invalid", "LLM 响应不合法");
        }
        return new LlmCompletion(text, List.of());
    }

    private static RestClient restClient(LlmEndpoint endpoint) {
        Duration timeout = endpoint.timeout() != null ? endpoint.timeout() : Duration.ofSeconds(180);
        JdkClientHttpRequestFactory factory = new JdkClientHttpRequestFactory();
        factory.setReadTimeout(timeout);
        return RestClient.builder().baseUrl(trimSlash(endpoint.baseUrl())).requestFactory(factory).build();
    }

    private static String writeRequest(
            String model, List<LlmMessage> messages, List<Map<String, Object>> tools, boolean stream) {
        Map<String, Object> payload = new LinkedHashMap<>();
        payload.put("model", model);
        payload.put("messages", messages.stream().map(AgentLlmClient::toMessageMap).toList());
        if (tools != null && !tools.isEmpty()) {
            payload.put("tools", tools);
        }
        if (stream) {
            payload.put("stream", true);
        }
        return MAPPER.writeValueAsString(payload);
    }

    private static Map<String, Object> toMessageMap(LlmMessage message) {
        Map<String, Object> map = new LinkedHashMap<>();
        map.put("role", message.role());
        if (message.toolCallId() != null) {
            map.put("tool_call_id", message.toolCallId());
        }
        if (message.toolCalls() != null && !message.toolCalls().isEmpty()) {
            map.put("tool_calls", message.toolCalls().stream().map(AgentLlmClient::toToolCallMap).toList());
            if (message.content() != null) {
                map.put("content", message.content());
            }
        } else {
            map.put("content", message.content() == null ? "" : message.content());
        }
        return map;
    }

    private static Map<String, Object> toToolCallMap(LlmToolCall call) {
        Map<String, Object> function = new LinkedHashMap<>();
        function.put("name", call.name());
        function.put("arguments", call.arguments() == null ? "{}" : call.arguments());
        Map<String, Object> map = new LinkedHashMap<>();
        map.put("id", call.id());
        map.put("type", "function");
        map.put("function", function);
        return map;
    }

    private static LlmCompletion parseCompletion(String body) {
        if (body == null || body.isBlank()) {
            throw upstream(HttpStatus.BAD_GATEWAY, "LLM response invalid", "LLM 响应不合法");
        }
        try {
            JsonNode message = MAPPER.readTree(body).path("choices").path(0).path("message");
            if (message.isMissingNode() || message.isNull()) {
                throw upstream(HttpStatus.BAD_GATEWAY, "LLM response invalid", "LLM 响应不合法");
            }
            String content = textOrNull(message.path("content"));
            List<LlmToolCall> toolCalls = parseToolCalls(message.path("tool_calls"));
            if (toolCalls.isEmpty() && content != null) {
                DeepseekDsmlSupport.ParsedContent dsml = DeepseekDsmlSupport.parse(content);
                if (dsml.hasToolCalls()) {
                    toolCalls = dsml.toolCalls();
                    content = dsml.visibleText();
                } else if (content.contains("DSML") || content.contains("<think>")) {
                    content = blankToNull(DeepseekDsmlSupport.stripMarkup(content));
                }
            }
            if ((content == null || content.isBlank()) && toolCalls.isEmpty()) {
                throw upstream(HttpStatus.BAD_GATEWAY, "LLM response invalid", "LLM 响应不合法");
            }
            return new LlmCompletion(content, toolCalls);
        } catch (ApiException ex) {
            throw ex;
        } catch (RuntimeException ex) {
            throw upstream(HttpStatus.BAD_GATEWAY, "LLM response invalid", "LLM 响应不合法");
        }
    }

    private static String blankToNull(String value) {
        return value == null || value.isBlank() ? null : value;
    }

    private static List<LlmToolCall> parseToolCalls(JsonNode node) {
        if (!node.isArray() || node.isEmpty()) {
            return List.of();
        }
        List<LlmToolCall> calls = new ArrayList<>();
        for (JsonNode call : node) {
            String id = textOrEmpty(call.path("id"));
            JsonNode function = call.path("function");
            String name = textOrEmpty(function.path("name"));
            String arguments = argumentsJson(function.path("arguments"));
            if (id.isBlank() || name.isBlank()) {
                continue;
            }
            calls.add(new LlmToolCall(id, name, arguments));
        }
        return List.copyOf(calls);
    }

    private static String argumentsJson(JsonNode node) {
        if (node.isMissingNode() || node.isNull()) {
            return "{}";
        }
        if (node.isString()) {
            String raw = node.asString();
            return raw == null || raw.isBlank() ? "{}" : raw;
        }
        return node.toString();
    }

    private static String textOrNull(JsonNode node) {
        if (node.isMissingNode() || node.isNull()) {
            return null;
        }
        String value = node.asString();
        return value == null || value.isBlank() ? null : value;
    }

    private static String textOrEmpty(JsonNode node) {
        if (node.isMissingNode() || node.isNull()) {
            return "";
        }
        String value = node.asString();
        return value == null ? "" : value;
    }

    private static ApiException upstream(HttpStatus status, String message, String messageZh) {
        return new ApiException(ErrorCode.UPSTREAM_ERROR, status, message)
                .withMessageZh(messageZh);
    }

    /** Prefer a short upstream message so misconfigured model/path is actionable. */
    private static String summarizeUpstream(RestClientResponseException ex) {
        String body = ex.getResponseBodyAsString();
        String detail = extractUpstreamMessage(body);
        if (detail != null && !detail.isBlank()) {
            return "LLM request failed: " + redactSecrets(truncate(detail, 280));
        }
        int code = ex.getStatusCode().value();
        return "LLM request failed (HTTP " + code + ")";
    }

    /** {@link #summarizeUpstream} 的中文版本：结构与英文版一致，供 messageZh 使用。 */
    private static String summarizeUpstreamZh(RestClientResponseException ex) {
        String body = ex.getResponseBodyAsString();
        String detail = extractUpstreamMessage(body);
        if (detail != null && !detail.isBlank()) {
            return "LLM 请求失败：" + redactSecrets(truncate(detail, 280));
        }
        int code = ex.getStatusCode().value();
        return "LLM 请求失败（HTTP " + code + "）";
    }

    private static String redactSecrets(String value) {
        if (value == null) {
            return null;
        }
        String redacted =
                value.replaceAll("(?i)(\"(?:api[_-]?key|authorization)\"\\s*:\\s*\")([^\"]+)(\")", "$1***$3");
        return redacted.replaceAll("(?i)\\bsk-[A-Za-z0-9_-]{8,}", "sk-***");
    }

    private static String extractUpstreamMessage(String body) {
        if (body == null || body.isBlank()) {
            return null;
        }
        try {
            JsonNode root = MAPPER.readTree(body);
            JsonNode error = root.path("error");
            if (error.isObject()) {
                String message = textOrNull(error.path("message"));
                if (message != null) {
                    return message;
                }
            }
            String message = textOrNull(root.path("message"));
            if (message != null) {
                return message;
            }
        } catch (RuntimeException ignored) {
            // fall through
        }
        String trimmed = body.trim().replaceAll("\\s+", " ");
        return truncate(trimmed, 280);
    }

    private static String truncate(String value, int max) {
        if (value == null) {
            return null;
        }
        return value.length() <= max ? value : value.substring(0, max) + "…";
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

    /**
     * Use the caller's model when non-blank. Only fill a provider default when model is
     * null/blank — never overwrite a user-saved id (e.g. deepseek-v4-flash).
     */
    public static String resolveModel(String baseUrl, String model) {
        if (model != null && !model.isBlank()) {
            return model.trim();
        }
        if (baseUrl != null && baseUrl.toLowerCase().contains("deepseek.com")) {
            return "deepseek-v4-flash";
        }
        return "gpt-4o-mini";
    }

    public record LlmEndpoint(String baseUrl, String apiKey, String model, String path, Duration timeout) {
        public LlmEndpoint {
            model = resolveModel(baseUrl, model);
            if (path == null || path.isBlank()) {
                path = "/v1/chat/completions";
            }
            if (timeout == null) {
                timeout = Duration.ofSeconds(180);
            }
        }
    }

    public record LlmMessage(String role, String content, String toolCallId, List<LlmToolCall> toolCalls) {
        public static LlmMessage system(String content) {
            return new LlmMessage("system", content, null, null);
        }

        public static LlmMessage user(String content) {
            return new LlmMessage("user", content, null, null);
        }

        public static LlmMessage assistant(String content, List<LlmToolCall> toolCalls) {
            return new LlmMessage("assistant", content, null, toolCalls);
        }

        public static LlmMessage tool(String toolCallId, String content) {
            return new LlmMessage("tool", content, toolCallId, null);
        }
    }

    public record LlmToolCall(String id, String name, String arguments) {}

    public record LlmCompletion(String content, List<LlmToolCall> toolCalls) {
        public LlmCompletion {
            toolCalls = toolCalls == null ? List.of() : List.copyOf(toolCalls);
        }

        public boolean hasToolCalls() {
            return !toolCalls.isEmpty();
        }
    }
}
