package com.tradepulse.agent;

import static org.hamcrest.Matchers.containsString;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.delete;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.get;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.post;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.put;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.jsonPath;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.status;

import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.boot.webmvc.test.autoconfigure.AutoConfigureMockMvc;
import org.springframework.http.HttpHeaders;
import org.springframework.http.MediaType;
import org.springframework.test.web.servlet.MockMvc;
import org.springframework.test.web.servlet.MvcResult;

import tools.jackson.databind.JsonNode;
import tools.jackson.databind.json.JsonMapper;

@SpringBootTest
@AutoConfigureMockMvc
class AgentChatSessionsApiTest {

    private static final String SEED_EMAIL = "guojiawei@tradepulse.local";
    private static final String SEED_PASSWORD = "123456";
    private static final JsonMapper MAPPER = JsonMapper.builder().build();

    @Autowired
    private MockMvc mockMvc;

    @Test
    void sessions_crud_and_chat_persists() throws Exception {
        String token = loginAccessToken();
        disableAgentLlm(token);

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
                .andExpect(jsonPath("$.choices[0].message.content").value(containsString("策略")));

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
    void chat_without_session_creates_one() throws Exception {
        String token = loginAccessToken();
        disableAgentLlm(token);

        MvcResult result = mockMvc.perform(
                        post("/api/v1/agent/chat/completions")
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                                .contentType(MediaType.APPLICATION_JSON)
                                .content(
                                        """
                                        {"model":"tradepulse-tools",
                                         "messages":[{"role":"user","content":"帮助"}]}
                                        """))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.sessionPublicId").exists())
                .andReturn();
        String sessionId = MAPPER.readTree(result.getResponse().getContentAsString())
                .path("sessionPublicId")
                .asString();

        mockMvc.perform(
                        get("/api/v1/agent/sessions/" + sessionId + "/messages")
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + token))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.items.length()").value(2));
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
}
