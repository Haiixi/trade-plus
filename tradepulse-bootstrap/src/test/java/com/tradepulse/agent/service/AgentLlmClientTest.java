package com.tradepulse.agent.service;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatThrownBy;

import java.time.Duration;
import java.util.concurrent.TimeUnit;

import org.junit.jupiter.api.AfterEach;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import org.springframework.http.HttpStatus;

import com.tradepulse.agent.service.AgentLlmClient.LlmEndpoint;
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
    void complete_timeout_returnsServiceUnavailableWithoutLeakingKey() {
        server.enqueue(
                new MockResponse()
                        .setHeadersDelay(2, TimeUnit.SECONDS)
                        .setResponseCode(200)
                        .setHeader("Content-Type", "application/json")
                        .setBody("{\"choices\":[{\"message\":{\"content\":\"late\"}}]}"));

        AgentLlmClient client = new AgentLlmClient();
        LlmEndpoint endpoint =
                new LlmEndpoint(baseUrl(), "sk-secret-key", "gpt-4o-mini", "/v1/chat/completions", Duration.ofMillis(200));

        assertThatThrownBy(() -> client.complete(endpoint, "hello"))
                .isInstanceOf(ApiException.class)
                .satisfies(
                        ex -> {
                            ApiException api = (ApiException) ex;
                            assertThat(api.getCode()).isEqualTo(ErrorCode.UPSTREAM_ERROR);
                            assertThat(api.getHttpStatus()).isEqualTo(HttpStatus.SERVICE_UNAVAILABLE);
                            assertThat(api.getMessage()).doesNotContain("sk-secret-key");
                        });
    }

    @Test
    void complete_upstream400_surfacesErrorMessageWithoutLeakingKey() {
        server.enqueue(
                new MockResponse()
                        .setResponseCode(400)
                        .setHeader("Content-Type", "application/json")
                        .setBody(
                                """
                                {"error":{"message":"The supported API model names are deepseek-v4-flash, but you passed gpt-4o-mini.","type":"invalid_request_error"}}
                                """));

        AgentLlmClient client = new AgentLlmClient();
        LlmEndpoint endpoint =
                new LlmEndpoint(baseUrl(), "sk-secret-key", "gpt-4o-mini", "/v1/chat/completions", Duration.ofSeconds(5));

        assertThatThrownBy(() -> client.complete(endpoint, "hello"))
                .isInstanceOf(ApiException.class)
                .satisfies(
                        ex -> {
                            ApiException api = (ApiException) ex;
                            assertThat(api.getCode()).isEqualTo(ErrorCode.UPSTREAM_ERROR);
                            assertThat(api.getHttpStatus()).isEqualTo(HttpStatus.BAD_GATEWAY);
                            assertThat(api.getMessage()).contains("LLM request failed:");
                            assertThat(api.getMessage()).contains("deepseek-v4-flash");
                            assertThat(api.getMessage()).doesNotContain("sk-secret-key");
                        });
    }

    @Test
    void resolveModel_keepsUserSavedDeepSeekModel() {
        assertThat(AgentLlmClient.resolveModel("https://api.deepseek.com", "deepseek-v4-flash"))
                .isEqualTo("deepseek-v4-flash");
        assertThat(AgentLlmClient.resolveModel("https://api.deepseek.com", "DeepSeek-V4-Flash"))
                .isEqualTo("DeepSeek-V4-Flash");
        assertThat(AgentLlmClient.resolveModel("https://api.deepseek.com", "gpt-4o-mini"))
                .isEqualTo("gpt-4o-mini");
    }

    @Test
    void resolveModel_blankUsesProviderDefault() {
        assertThat(AgentLlmClient.resolveModel("https://api.deepseek.com", null))
                .isEqualTo("deepseek-v4-flash");
        assertThat(AgentLlmClient.resolveModel("https://api.deepseek.com", "  "))
                .isEqualTo("deepseek-v4-flash");
        assertThat(AgentLlmClient.resolveModel("https://api.openai.com", null)).isEqualTo("gpt-4o-mini");
    }

    @Test
    void llmEndpoint_preservesExplicitModel() {
        LlmEndpoint endpoint =
                new LlmEndpoint(
                        "https://api.deepseek.com",
                        "sk-x",
                        "deepseek-v4-flash",
                        "/v1/chat/completions",
                        Duration.ofSeconds(5));
        assertThat(endpoint.model()).isEqualTo("deepseek-v4-flash");
    }

    private String baseUrl() {
        return server.url("/").url().toString().replaceAll("/$", "");
    }
}
