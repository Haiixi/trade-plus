package com.tradepulse.agent;

import static org.assertj.core.api.Assertions.assertThat;
import static org.hamcrest.Matchers.containsString;
import static org.hamcrest.Matchers.not;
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

@SpringBootTest
@AutoConfigureMockMvc
class AgentApiTest {

    private static final String SEED_EMAIL = "guojiawei@tradepulse.local";
    private static final String SEED_PASSWORD = "123456";

    @Autowired
    private MockMvc mockMvc;

    @Test
    void listTools_returnsItems() throws Exception {
        String token = loginAccessToken();

        mockMvc.perform(
                        get("/api/v1/agent/tools")
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + token))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.items").isArray())
                .andExpect(jsonPath("$.items.length()").value(45))
                .andExpect(jsonPath("$.items[0].name").exists())
                .andExpect(jsonPath("$.items[0].description").exists())
                .andExpect(jsonPath("$.items[?(@.name=='list_strategy_books')]").exists());
    }

    @Test
    void chat_listsStrategies() throws Exception {
        String token = loginAccessToken();
        disableAgentLlm(token);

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
                .andExpect(jsonPath("$.choices[0].message.content").value(containsString("策略")))
                .andExpect(jsonPath("$.choices[0].message.content").value(not(containsString("apiSecret"))));
    }

    @Test
    void chat_listsStrategyBooks() throws Exception {
        String token = loginAccessToken();
        disableAgentLlm(token);
        String bookName = "agent-list-books-" + System.nanoTime();

        mockMvc.perform(
                        post("/api/v1/strategy-books")
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                                .contentType(MediaType.APPLICATION_JSON)
                                .content(
                                        """
                                        {"name":"%s","assetClass":"CN_STOCK","fusionPolicy":"PRIORITY"}
                                        """
                                                .formatted(bookName)))
                .andExpect(status().isCreated());

        mockMvc.perform(
                        post("/api/v1/agent/chat/completions")
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                                .contentType(MediaType.APPLICATION_JSON)
                                .content(
                                        """
                                        {"model":"tradepulse-tools",
                                         "messages":[{"role":"user","content":"列出我的策略组合"}]}
                                        """))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.object").value("chat.completion"))
                .andExpect(jsonPath("$.choices[0].message.role").value("assistant"))
                .andExpect(jsonPath("$.choices[0].message.content").value(containsString(bookName)))
                .andExpect(jsonPath("$.choices[0].message.content").value(containsString("策略组合")));
    }

    @Test
    void listConnections_omitsSecretKeys() throws Exception {
        String token = loginAccessToken();
        String apiKey = "tp-agent-key-" + System.nanoTime();
        String apiSecret = "tp-agent-secret-" + System.nanoTime();

        mockMvc.perform(
                        post("/api/v1/exchange/connections")
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                                .contentType(MediaType.APPLICATION_JSON)
                                .content(
                                        """
                                        {"venue":"BINANCE","network":"TESTNET","label":"agent-readonly",
                                         "permissions":"SPOT_READ",
                                         "apiKey":"%s","apiSecret":"%s"}
                                        """
                                                .formatted(apiKey, apiSecret)))
                .andExpect(status().isCreated());

        MvcResult result =
                mockMvc.perform(
                                post("/api/v1/agent/tools/list_connections")
                                        .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                                        .contentType(MediaType.APPLICATION_JSON)
                                        .content("{}"))
                        .andExpect(status().isOk())
                        .andExpect(jsonPath("$.items").isArray())
                        .andReturn();

        String body = result.getResponse().getContentAsString();
        assertThat(body).doesNotContain("\"apiSecret\"");
        assertThat(body).doesNotContain("\"apiKey\"");
        assertThat(body).doesNotContain(apiKey, apiSecret);
    }

    private void disableAgentLlm(String token) throws Exception {
        mockMvc.perform(
                        put("/api/v1/agent/settings")
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                                .contentType(MediaType.APPLICATION_JSON)
                                .content("{\"enabled\":false}"))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.enabled").value(false));
    }

    private String loginAccessToken() throws Exception {
        MvcResult result =
                mockMvc.perform(
                                post("/api/v1/auth/login")
                                        .contentType(MediaType.APPLICATION_JSON)
                                        .content(
                                                "{\"email\":\""
                                                        + SEED_EMAIL
                                                        + "\",\"password\":\""
                                                        + SEED_PASSWORD
                                                        + "\"}"))
                        .andExpect(status().isOk())
                        .andReturn();
        return jsonField(result, "accessToken");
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
