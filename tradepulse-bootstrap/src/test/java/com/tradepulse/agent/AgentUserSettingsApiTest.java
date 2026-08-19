package com.tradepulse.agent;

import static org.assertj.core.api.Assertions.assertThat;
import static org.hamcrest.Matchers.containsString;
import static org.hamcrest.Matchers.not;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.get;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.post;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.put;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.jsonPath;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.status;

import java.util.UUID;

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
class AgentUserSettingsApiTest {

    private static final String API_KEY = "sk-user-settings-do-not-leak";

    @Autowired
    private MockMvc mockMvc;

    @Test
    void get_whenNoRow_returnsDefaultsWithoutCreatingKey() throws Exception {
        String token = registerAccessToken();

        MvcResult result =
                mockMvc.perform(get("/api/v1/agent/settings").header(HttpHeaders.AUTHORIZATION, "Bearer " + token))
                        .andExpect(status().isOk())
                        .andExpect(jsonPath("$.enabled").value(false))
                        .andExpect(jsonPath("$.baseUrl").value(""))
                        .andExpect(jsonPath("$.model").value("gpt-4o-mini"))
                        .andExpect(jsonPath("$.path").value("/v1/chat/completions"))
                        .andExpect(jsonPath("$.apiKeySet").value(false))
                        .andReturn();

        assertNoKeyLeak(result.getResponse().getContentAsString(), API_KEY);
    }

    @Test
    void putThenGet_setsApiKeyFlagAndNeverReturnsPlaintext() throws Exception {
        String token = registerAccessToken();

        MvcResult putResult =
                mockMvc.perform(
                                put("/api/v1/agent/settings")
                                        .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                                        .contentType(MediaType.APPLICATION_JSON)
                                        .content(
                                                """
                                                {"enabled":true,
                                                 "baseUrl":"https://api.openai.com",
                                                 "apiKey":"%s",
                                                 "model":"gpt-4o-mini",
                                                 "path":"/v1/chat/completions"}
                                                """
                                                        .formatted(API_KEY)))
                        .andExpect(status().isOk())
                        .andExpect(jsonPath("$.enabled").value(true))
                        .andExpect(jsonPath("$.baseUrl").value("https://api.openai.com"))
                        .andExpect(jsonPath("$.model").value("gpt-4o-mini"))
                        .andExpect(jsonPath("$.path").value("/v1/chat/completions"))
                        .andExpect(jsonPath("$.apiKeySet").value(true))
                        .andReturn();
        assertNoKeyLeak(putResult.getResponse().getContentAsString(), API_KEY);

        MvcResult getResult =
                mockMvc.perform(get("/api/v1/agent/settings").header(HttpHeaders.AUTHORIZATION, "Bearer " + token))
                        .andExpect(status().isOk())
                        .andExpect(jsonPath("$.enabled").value(true))
                        .andExpect(jsonPath("$.baseUrl").value("https://api.openai.com"))
                        .andExpect(jsonPath("$.apiKeySet").value(true))
                        .andReturn();
        assertNoKeyLeak(getResult.getResponse().getContentAsString(), API_KEY);
    }

    @Test
    void put_emptyApiKey_keepsExistingCiphertext() throws Exception {
        String token = registerAccessToken();
        putSettings(token, true, "https://api.openai.com", API_KEY);

        mockMvc.perform(
                        put("/api/v1/agent/settings")
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                                .contentType(MediaType.APPLICATION_JSON)
                                .content(
                                        """
                                        {"enabled":true,
                                         "baseUrl":"https://api.openai.com",
                                         "apiKey":"",
                                         "model":"gpt-4o-mini",
                                         "path":"/v1/chat/completions"}
                                        """))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.apiKeySet").value(true))
                .andExpect(jsonPath("$.enabled").value(true));
    }

    @Test
    void put_enabledWithoutKey_returns400() throws Exception {
        String token = registerAccessToken();

        mockMvc.perform(
                        put("/api/v1/agent/settings")
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                                .contentType(MediaType.APPLICATION_JSON)
                                .content(
                                        """
                                        {"enabled":true,
                                         "baseUrl":"https://api.openai.com",
                                         "model":"gpt-4o-mini"}
                                        """))
                .andExpect(status().isBadRequest())
                .andExpect(jsonPath("$.code").value("VALIDATION_ERROR"))
                .andExpect(jsonPath("$.message").value(containsString("apiKey")));
    }

    @Test
    void put_enabledWithoutBaseUrl_returns400() throws Exception {
        String token = registerAccessToken();

        mockMvc.perform(
                        put("/api/v1/agent/settings")
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                                .contentType(MediaType.APPLICATION_JSON)
                                .content(
                                        """
                                        {"enabled":true,
                                         "apiKey":"%s"}
                                        """
                                                .formatted(API_KEY)))
                .andExpect(status().isBadRequest())
                .andExpect(jsonPath("$.code").value("VALIDATION_ERROR"))
                .andExpect(jsonPath("$.message").value(containsString("baseUrl")));
    }

    @Test
    void userA_keyDoesNotAffectUserB() throws Exception {
        String tokenA = registerAccessToken();
        String tokenB = registerAccessToken();
        putSettings(tokenA, true, "https://api.openai.com", API_KEY);

        mockMvc.perform(get("/api/v1/agent/settings").header(HttpHeaders.AUTHORIZATION, "Bearer " + tokenB))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.enabled").value(false))
                .andExpect(jsonPath("$.apiKeySet").value(false))
                .andExpect(jsonPath("$.baseUrl").value(""));
    }

    @Test
    void listPresets_returnsChineseItemsMatchingTools() throws Exception {
        String token = registerAccessToken();

        mockMvc.perform(get("/api/v1/agent/prompt-presets").header(HttpHeaders.AUTHORIZATION, "Bearer " + token))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.items").isArray())
                .andExpect(jsonPath("$.items.length()").value(8))
                .andExpect(jsonPath("$.items[0].id").value("list_strategies"))
                .andExpect(jsonPath("$.items[0].label").value("列出策略"))
                .andExpect(jsonPath("$.items[0].prompt").value("列出我的策略"))
                .andExpect(jsonPath("$.items[1].id").value("list_strategy_books"))
                .andExpect(jsonPath("$.items[1].prompt").value("列出我的策略组合"))
                .andExpect(jsonPath("$.items[2].id").value("list_subscriptions"))
                .andExpect(jsonPath("$.items[3].id").value("list_backtests"))
                .andExpect(jsonPath("$.items[3].label").value("回测"))
                .andExpect(jsonPath("$.items[4].id").value("list_connections"))
                .andExpect(jsonPath("$.items[4].label").value("交易所连接"))
                .andExpect(jsonPath("$.items[5].id").value("list_paper_accounts"))
                .andExpect(jsonPath("$.items[5].label").value("模拟盘账户"))
                .andExpect(jsonPath("$.items[6].id").value("list_watchlist_groups"))
                .andExpect(jsonPath("$.items[7].id").value("help"))
                .andExpect(jsonPath("$.items[7].label").value("帮助"));
    }

    @Test
    void chat_withoutSettings_usesKeywordRouter() throws Exception {
        String token = registerAccessToken();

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
                .andExpect(jsonPath("$.choices[0].message.content").value(containsString("策略")))
                .andExpect(jsonPath("$.choices[0].message.content").value(not(containsString(API_KEY))));
    }

    private void putSettings(String token, boolean enabled, String baseUrl, String apiKey) throws Exception {
        mockMvc.perform(
                        put("/api/v1/agent/settings")
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                                .contentType(MediaType.APPLICATION_JSON)
                                .content(
                                        """
                                        {"enabled":%s,
                                         "baseUrl":"%s",
                                         "apiKey":"%s",
                                         "model":"gpt-4o-mini",
                                         "path":"/v1/chat/completions"}
                                        """
                                                .formatted(enabled, baseUrl, apiKey)))
                .andExpect(status().isOk());
    }

    private String registerAccessToken() throws Exception {
        String email = "agent-settings-" + UUID.randomUUID() + "@tradepulse.test";
        MvcResult result =
                mockMvc.perform(
                                post("/api/v1/auth/register")
                                        .contentType(MediaType.APPLICATION_JSON)
                                        .content("{\"email\":\"" + email + "\",\"password\":\"secret1\"}"))
                        .andExpect(status().isCreated())
                        .andReturn();
        return jsonField(result, "accessToken");
    }

    private static void assertNoKeyLeak(String body, String apiKey) {
        assertThat(body).doesNotContain(apiKey);
        assertThat(body).doesNotContain("\"apiKey\"");
        assertThat(body).doesNotContain("api_key_enc");
        assertThat(body).doesNotContain("apiKeyEnc");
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
