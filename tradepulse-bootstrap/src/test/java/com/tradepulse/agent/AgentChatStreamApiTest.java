package com.tradepulse.agent;

import static org.assertj.core.api.Assertions.assertThat;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.asyncDispatch;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.post;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.put;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.request;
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

@SpringBootTest
@AutoConfigureMockMvc
class AgentChatStreamApiTest {

    private static final String LLM_API_KEY = "sk-stream-test-key";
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
    void stream_emitsProcessAndDone_whenToolsUsed() throws Exception {
        llmServer.enqueue(
                new MockResponse()
                        .setResponseCode(200)
                        .setHeader("Content-Type", "application/json")
                        .setBody(
                                """
                                {"id":"c1","choices":[{"index":0,"message":{"role":"assistant","content":"先查策略",
                                 "tool_calls":[{"id":"call_1","type":"function",
                                  "function":{"name":"list_strategies","arguments":"{}"}}]}}]}
                                """));
        llmServer.enqueue(
                new MockResponse()
                        .setResponseCode(200)
                        .setHeader("Content-Type", "application/json")
                        .setBody(
                                """
                                {"id":"c2","choices":[{"index":0,
                                 "message":{"role":"assistant",
                                  "content":"推荐策略短线突破并给出标的 600519 贵州茅台。"}}]}
                                """));

        String token = registerWithLlmSettings();
        MvcResult mvcResult =
                mockMvc.perform(
                                post("/api/v1/agent/chat/completions/stream")
                                        .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                                        .contentType(MediaType.APPLICATION_JSON)
                                        .accept(MediaType.TEXT_EVENT_STREAM)
                                        .content(
                                                """
                                                {"model":"tradepulse-tools",
                                                 "messages":[{"role":"user","content":"给我短线建议"}]}
                                                """))
                        .andExpect(request().asyncStarted())
                        .andReturn();

        MvcResult finished =
                mockMvc.perform(asyncDispatch(mvcResult)).andExpect(status().isOk()).andReturn();
        String body = finished.getResponse().getContentAsString();
        assertThat(body).contains("event:session");
        assertThat(body).contains("event:process");
        assertThat(body).contains("list_strategies");
        assertThat(body).contains("event:answer_delta");
        assertThat(body).contains("event:done");
        assertThat(body).contains("600519");
    }

    private String registerWithLlmSettings() throws Exception {
        String email = "stream-" + UUID.randomUUID() + "@tradepulse.test";
        mockMvc.perform(
                        post("/api/v1/auth/register")
                                .contentType(MediaType.APPLICATION_JSON)
                                .content(
                                        """
                                        {"email":"%s","password":"Password1!","displayName":"Stream"}
                                        """
                                                .formatted(email)))
                .andExpect(status().isCreated());
        MvcResult login =
                mockMvc.perform(
                                post("/api/v1/auth/login")
                                        .contentType(MediaType.APPLICATION_JSON)
                                        .content(
                                                """
                                                {"email":"%s","password":"Password1!"}
                                                """
                                                        .formatted(email)))
                        .andExpect(status().isOk())
                        .andReturn();
        String token =
                tools.jackson.databind.json.JsonMapper.builder()
                        .build()
                        .readTree(login.getResponse().getContentAsString())
                        .path("accessToken")
                        .asString();
        mockMvc.perform(
                        put("/api/v1/agent/settings")
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                                .contentType(MediaType.APPLICATION_JSON)
                                .content(
                                        """
                                        {"enabled":true,"baseUrl":"%s","apiKey":"%s",
                                         "model":"mock-model","path":"/v1/chat/completions"}
                                        """
                                                .formatted(llmServer.url("/").toString().replaceAll("/$", ""), LLM_API_KEY)))
                .andExpect(status().isOk());
        return token;
    }
}
