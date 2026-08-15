package com.tradepulse.agent.service;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatThrownBy;

import java.time.Duration;
import java.util.List;
import java.util.concurrent.TimeUnit;

import org.junit.jupiter.api.AfterEach;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import org.springframework.http.HttpStatus;

import com.tradepulse.config.TradePulseProperties;
import com.tradepulse.web.ApiException;
import com.tradepulse.web.ErrorCode;

import okhttp3.mockwebserver.MockResponse;
import okhttp3.mockwebserver.MockWebServer;

class AgentLlmClientTest {

    private MockWebServer server;

    @BeforeEach
    void startServer() throws Exception {
        server = new MockWebServer();
        server.start();
    }

    @AfterEach
    void stopServer() throws Exception {
        server.shutdown();
    }

    @Test
    void enabled_whenBaseUrlAndApiKeyBlank_isFalse() {
        AgentLlmClient client = new AgentLlmClient(properties("", "", Duration.ofSeconds(1)));
        assertThat(client.enabled()).isFalse();
    }

    @Test
    void complete_timeout_returnsServiceUnavailableWithoutLeakingKey() {
        server.enqueue(
                new MockResponse()
                        .setHeadersDelay(2, TimeUnit.SECONDS)
                        .setResponseCode(200)
                        .setHeader("Content-Type", "application/json")
                        .setBody("{\"choices\":[{\"message\":{\"content\":\"late\"}}]}"));

        AgentLlmClient client =
                new AgentLlmClient(properties(baseUrl(), "sk-secret-key", Duration.ofMillis(200)));

        assertThatThrownBy(() -> client.complete("hello"))
                .isInstanceOf(ApiException.class)
                .satisfies(
                        ex -> {
                            ApiException api = (ApiException) ex;
                            assertThat(api.getCode()).isEqualTo(ErrorCode.UPSTREAM_ERROR);
                            assertThat(api.getHttpStatus()).isEqualTo(HttpStatus.SERVICE_UNAVAILABLE);
                            assertThat(api.getMessage()).doesNotContain("sk-secret-key");
                        });
    }

    private String baseUrl() {
        return server.url("/").url().toString().replaceAll("/$", "");
    }

    private static TradePulseProperties properties(String baseUrl, String apiKey, Duration timeout) {
        return new TradePulseProperties(
                "v1",
                new TradePulseProperties.PythonRuntime("http://localhost:8000"),
                new TradePulseProperties.Jwt(
                        "test-secret-at-least-32-chars-long!!",
                        Duration.ofMinutes(15),
                        Duration.ofDays(30)),
                new TradePulseProperties.Cors(List.of("http://localhost:5173")),
                new TradePulseProperties.Marketdata(null, null),
                new TradePulseProperties.CnPostMarket(false, null),
                new TradePulseProperties.Agent(
                        new TradePulseProperties.Llm(
                                baseUrl, apiKey, "gpt-4o-mini", "/v1/chat/completions", timeout)));
    }
}
