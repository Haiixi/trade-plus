package com.tradepulse.agent;

import static org.hamcrest.Matchers.containsString;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.delete;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.get;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.post;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.put;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.jsonPath;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.status;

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
import tools.jackson.databind.JsonNode;
import tools.jackson.databind.json.JsonMapper;

@SpringBootTest
@AutoConfigureMockMvc
class AgentChatSessionsApiTest {

    private static final String SEED_EMAIL = "guojiawei@tradepulse.local";
    private static final String SEED_PASSWORD = "123456";
    private static final String LLM_API_KEY = "sk-session-test-key";
    private static final JsonMapper MAPPER = JsonMapper.builder().build();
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
    void sessions_crud_and_chat_persists() throws Exception {
        String token = loginAccessToken();
        enableAgentLlm(token);

        llmServer.enqueue(
                new MockResponse()
                        .setResponseCode(200)
                        .setHeader("Content-Type", "application/json")
                        .setBody(
                                """
                                {"id":"chatcmpl-s","choices":[{"index":0,
                                 "message":{"role":"assistant","content":"会话测试回复"}}]}
                                """));

        MvcResult created = mockMvc.perform(
                        post("/api/v1/agent/sessions")
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                                .contentType(MediaType.APPLICATION_JSON)
                                .content("{}"))
                .andExpect(status().isCreated())
                .andExpect(jsonPath("$.publicId").exists())
                .andExpect(jsonPath("$.title").value("新对话"))
                .andReturn();
        String sessionId = MAPPER.readTree(created.getResponse().getContentAsString())
                .path("publicId")
                .asString();

        mockMvc.perform(
                        post("/api/v1/agent/chat/completions")
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                                .contentType(MediaType.APPLICATION_JSON)
                                .content(
                                        """
                                        {"model":"tradepulse-tools",
                                         "sessionPublicId":"%s",
                                         "messages":[{"role":"user","content":"列出我的策略"}]}
                                        """
                                                .formatted(sessionId)))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.sessionPublicId").value(sessionId))
                .andExpect(jsonPath("$.choices[0].message.content").value("会话测试回复"));

        mockMvc.perform(
                        get("/api/v1/agent/sessions/" + sessionId + "/messages")
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + token))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.items.length()").value(2))
                .andExpect(jsonPath("$.items[0].role").value("user"))
                .andExpect(jsonPath("$.items[1].role").value("assistant"));

        mockMvc.perform(
                        get("/api/v1/agent/sessions")
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + token))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.items[?(@.publicId=='%s')].title".formatted(sessionId))
                        .value(org.hamcrest.Matchers.hasItem(containsString("列出我的策略"))));

        mockMvc.perform(
                        delete("/api/v1/agent/sessions/" + sessionId)
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + token))
                .andExpect(status().isNoContent());

        mockMvc.perform(
                        get("/api/v1/agent/sessions/" + sessionId + "/messages")
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + token))
                .andExpect(status().isNotFound());
    }

    @Test
    void chat_secondTurn_includesPriorSessionMessagesInLlmRequest() throws Exception {
        String token = loginAccessToken();
        enableAgentLlm(token);

        llmServer.enqueue(
                new MockResponse()
                        .setResponseCode(200)
                        .setHeader("Content-Type", "application/json")
                        .setBody(
                                """
                                {"id":"chatcmpl-1","choices":[{"index":0,
                                 "message":{"role":"assistant","content":"第一轮答复：建议策略A"}}]}
                                """));
        llmServer.enqueue(
                new MockResponse()
                        .setResponseCode(200)
                        .setHeader("Content-Type", "application/json")
                        .setBody(
                                """
                                {"id":"chatcmpl-2","choices":[{"index":0,
                                 "message":{"role":"assistant","content":"第二轮答复：基于上文继续"}}]}
                                """));

        MvcResult created = mockMvc.perform(
                        post("/api/v1/agent/sessions")
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                                .contentType(MediaType.APPLICATION_JSON)
                                .content("{}"))
                .andExpect(status().isCreated())
                .andReturn();
        String sessionId = MAPPER.readTree(created.getResponse().getContentAsString())
                .path("publicId")
                .asText();

        mockMvc.perform(
                        post("/api/v1/agent/chat/completions")
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                                .contentType(MediaType.APPLICATION_JSON)
                                .content(
                                        """
                                        {"model":"tradepulse-tools",
                                         "sessionPublicId":"%s",
                                         "messages":[{"role":"user","content":"我的本金是一万"}]}
                                        """
                                                .formatted(sessionId)))
                .andExpect(status().isOk());

        // Drain first LLM call.
        llmServer.takeRequest(2, java.util.concurrent.TimeUnit.SECONDS);

        mockMvc.perform(
                        post("/api/v1/agent/chat/completions")
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                                .contentType(MediaType.APPLICATION_JSON)
                                .content(
                                        """
                                        {"model":"tradepulse-tools",
                                         "sessionPublicId":"%s",
                                         "messages":[{"role":"user","content":"那目标股票呢"}]}
                                        """
                                                .formatted(sessionId)))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.choices[0].message.content").value("第二轮答复：基于上文继续"));

        var second = llmServer.takeRequest(2, java.util.concurrent.TimeUnit.SECONDS);
        org.assertj.core.api.Assertions.assertThat(second).isNotNull();
        String body = second.getBody().readUtf8();
        org.assertj.core.api.Assertions.assertThat(body).contains("我的本金是一万");
        org.assertj.core.api.Assertions.assertThat(body).contains("第一轮答复：建议策略A");
        org.assertj.core.api.Assertions.assertThat(body).contains("那目标股票呢");
    }

    @Test
    void chat_without_llm_rejects() throws Exception {
        String token = loginAccessToken();
        disableAgentLlm(token);

        mockMvc.perform(
                        post("/api/v1/agent/chat/completions")
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                                .contentType(MediaType.APPLICATION_JSON)
                                .content(
                                        """
                                        {"model":"tradepulse-tools",
                                         "messages":[{"role":"user","content":"帮助"}]}
                                        """))
                .andExpect(status().isBadRequest())
                .andExpect(jsonPath("$.code").value("VALIDATION_ERROR"));
    }

    private String loginAccessToken() throws Exception {
        MvcResult result = mockMvc.perform(
                        post("/api/v1/auth/login")
                                .contentType(MediaType.APPLICATION_JSON)
                                .content(
                                        """
                                        {"email":"%s","password":"%s"}
                                        """
                                                .formatted(SEED_EMAIL, SEED_PASSWORD)))
                .andExpect(status().isOk())
                .andReturn();
        JsonNode body = MAPPER.readTree(result.getResponse().getContentAsString());
        return body.path("accessToken").asString();
    }

    private void disableAgentLlm(String token) throws Exception {
        mockMvc.perform(
                        put("/api/v1/agent/settings")
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                                .contentType(MediaType.APPLICATION_JSON)
                                .content(
                                        """
                                        {"enabled":false,"baseUrl":"","model":"","path":"/v1/chat/completions"}
                                        """))
                .andExpect(status().isOk());
    }

    private void enableAgentLlm(String token) throws Exception {
        String baseUrl = llmServer.url("/").url().toString().replaceAll("/$", "");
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
                                                .formatted(baseUrl, LLM_API_KEY)))
                .andExpect(status().isOk());
    }
}
