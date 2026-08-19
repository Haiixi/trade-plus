package com.tradepulse.agent;

import static org.assertj.core.api.Assertions.assertThat;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.post;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.put;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.jsonPath;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.status;

import java.util.UUID;

import org.junit.jupiter.api.AfterAll;
import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.boot.webmvc.test.autoconfigure.AutoConfigureMockMvc;
import org.springframework.http.HttpHeaders;
import org.springframework.http.MediaType;
import org.springframework.test.web.servlet.MockMvc;
import org.springframework.test.web.servlet.MvcResult;

import okhttp3.mockwebserver.MockResponse;
import okhttp3.mockwebserver.MockWebServer;
import okhttp3.mockwebserver.RecordedRequest;

@SpringBootTest
@AutoConfigureMockMvc
class AgentToolCallingApiTest {

    private static final String LLM_API_KEY = "sk-test-tool-calling-key-do-not-leak";

    private static final MockWebServer llmServer = startLlm();

    @Autowired
    private MockMvc mockMvc;

    private static MockWebServer startLlm() {
        MockWebServer server = new MockWebServer();
        try {
            server.start();
        } catch (Exception ex) {
            throw new ExceptionInInitializerError(ex);
        }
        return server;
    }

    @AfterAll
    static void stopLlm() throws Exception {
        llmServer.shutdown();
    }

    @Test
    void chat_whenLlmReturnsToolCalls_invokesReadOnlyToolThenReturnsFinalContent() throws Exception {
        llmServer.enqueue(
                new MockResponse()
                        .setResponseCode(200)
                        .setHeader("Content-Type", "application/json")
                        .setBody(
                                """
                                {"id":"chatcmpl-tools","choices":[{"index":0,
                                 "message":{"role":"assistant","content":null,
                                  "tool_calls":[{"id":"call_list_strategies_1","type":"function",
                                   "function":{"name":"list_strategies","arguments":"{}"}}]}}]}
                                """));
        llmServer.enqueue(
                new MockResponse()
                        .setResponseCode(200)
                        .setHeader("Content-Type", "application/json")
                        .setBody(
                                """
                                {"id":"chatcmpl-final","choices":[{"index":0,
                                 "message":{"role":"assistant","content":"TOOL_CALL_FINAL_OK"}}]}
                                """));

        String token = registerWithLlmSettings();
        mockMvc.perform(
                        post("/api/v1/agent/chat/completions")
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                                .contentType(MediaType.APPLICATION_JSON)
                                .content(
                                        """
                                        {"model":"tradepulse-tools",
                                         "messages":[{"role":"user","content":"列出我的策略"}]}
                                        """))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.object").value("chat.completion"))
                .andExpect(jsonPath("$.choices[0].message.role").value("assistant"))
                .andExpect(jsonPath("$.choices[0].message.content").value("TOOL_CALL_FINAL_OK"));

        RecordedRequest first = llmServer.takeRequest();
        RecordedRequest second = llmServer.takeRequest();
        assertThat(llmServer.getRequestCount()).isEqualTo(2);

        String firstBody = first.getBody().readUtf8();
        assertThat(firstBody).contains("\"tools\"");
        assertThat(firstBody).contains("list_strategies");
        assertThat(firstBody).contains("list_backtests");
        assertThat(firstBody).contains("list_connections");
        assertThat(firstBody).contains("list_paper_accounts");
        assertThat(firstBody).contains("list_orders");
        assertThat(firstBody).contains("list_strategy_books");
        assertThat(firstBody).contains("accountPublicId");
        assertThat(firstBody).contains("create_paper_order");
        assertThat(firstBody).contains("list_strategies");
        assertThat(firstBody).contains("PAPER-only");
        assertThat(firstBody).doesNotContain(LLM_API_KEY);

        String secondBody = second.getBody().readUtf8();
        assertThat(secondBody).contains("\"role\":\"tool\"");
        assertThat(secondBody).contains("call_list_strategies_1");
        assertThat(secondHasNoToolDefinitions(secondBody)).isTrue();
        assertThat(secondBody).doesNotContain(LLM_API_KEY);
    }

    @Test
    void chat_whenUnknownToolCall_sendsToolErrorAndStillCompletes() throws Exception {
        llmServer.enqueue(
                new MockResponse()
                        .setResponseCode(200)
                        .setHeader("Content-Type", "application/json")
                        .setBody(
                                """
                                {"choices":[{"message":{"role":"assistant","content":null,
                                  "tool_calls":[{"id":"call_unknown_1","type":"function",
                                   "function":{"name":"place_order","arguments":"{}"}}]}}]}
                                """));
        llmServer.enqueue(
                new MockResponse()
                        .setResponseCode(200)
                        .setHeader("Content-Type", "application/json")
                        .setBody(
                                """
                                {"choices":[{"message":{"role":"assistant","content":"UNKNOWN_TOOL_HANDLED"}}]}
                                """));

        String token = registerWithLlmSettings();
        mockMvc.perform(
                        post("/api/v1/agent/chat/completions")
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                                .contentType(MediaType.APPLICATION_JSON)
                                .content(
                                        """
                                        {"model":"tradepulse-tools",
                                         "messages":[{"role":"user","content":"下单"}]}
                                        """))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.choices[0].message.content").value("UNKNOWN_TOOL_HANDLED"));

        llmServer.takeRequest();
        String secondBody = llmServer.takeRequest().getBody().readUtf8();
        assertThat(secondBody).contains("\"role\":\"tool\"");
        assertThat(secondBody).contains("call_unknown_1");
        assertThat(secondBody.toLowerCase()).contains("unknown");
        assertThat(secondBody).doesNotContain(LLM_API_KEY);
    }

    private static boolean secondHasNoToolDefinitions(String body) {
        if (!body.contains("\"tools\"")) {
            return true;
        }
        return body.contains("\"tools\":[]") || body.contains("\"tools\": []");
    }

    private String registerWithLlmSettings() throws Exception {
        String email = "agent-tools-" + UUID.randomUUID() + "@tradepulse.test";
        MvcResult result =
                mockMvc.perform(
                                post("/api/v1/auth/register")
                                        .contentType(MediaType.APPLICATION_JSON)
                                        .content("{\"email\":\"" + email + "\",\"password\":\"secret1\"}"))
                        .andExpect(status().isCreated())
                        .andReturn();
        String token = jsonField(result, "accessToken");
        mockMvc.perform(
                        put("/api/v1/agent/settings")
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                                .contentType(MediaType.APPLICATION_JSON)
                                .content(
                                        """
                                        {"enabled":true,
                                         "baseUrl":"%s",
                                         "apiKey":"%s",
                                         "model":"gpt-4o-mini",
                                         "path":"/v1/chat/completions"}
                                        """
                                                .formatted(llmBaseUrl(), LLM_API_KEY)))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.apiKeySet").value(true));
        return token;
    }

    private static String llmBaseUrl() {
        return llmServer.url("/").url().toString().replaceAll("/$", "");
    }

    private static String jsonField(MvcResult result, String field) throws Exception {
        String json = result.getResponse().getContentAsString();
        String needle = "\"" + field + "\":\"";
        int start = json.indexOf(needle);
        if (start < 0) {
            throw new IllegalStateException("Field not found: " + field + " in " + json);
        }
        start += needle.length();
        int end = json.indexOf('"', start);
        return json.substring(start, end);
    }
}
