package com.tradepulse.exchange;

import static org.assertj.core.api.Assertions.assertThat;
import static org.hamcrest.Matchers.nullValue;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.delete;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.get;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.post;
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
class ExchangeConnectionApiTest {

    private static final String SEED_EMAIL = "guojiawei@tradepulse.local";
    private static final String SEED_PASSWORD = "123456";

    @Autowired
    private MockMvc mockMvc;

    @Test
    void create_list_verify_delete() throws Exception {
        String token = loginAccessToken();
        String apiKey = "tp-test-key-" + System.nanoTime();
        String apiSecret = "tp-test-secret-" + System.nanoTime();
        String passphrase = "tp-test-pass";

        MvcResult created =
                mockMvc.perform(
                                post("/api/v1/exchange/connections")
                                        .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                                        .contentType(MediaType.APPLICATION_JSON)
                                        .content(
                                                """
                                                {"venue":"BINANCE","network":"TESTNET","label":"主测试网",
                                                 "permissions":"SPOT_READ,SPOT_TRADE",
                                                 "apiKey":"%s","apiSecret":"%s","passphrase":"%s"}
                                                """
                                                        .formatted(apiKey, apiSecret, passphrase)))
                        .andExpect(status().isCreated())
                        .andExpect(jsonPath("$.venue").value("BINANCE"))
                        .andExpect(jsonPath("$.network").value("TESTNET"))
                        .andExpect(jsonPath("$.label").value("主测试网"))
                        .andExpect(jsonPath("$.permissions").value("SPOT_READ,SPOT_TRADE"))
                        .andExpect(jsonPath("$.status").value("PENDING"))
                        .andReturn();

        String createBody = created.getResponse().getContentAsString();
        assertNoSecretFields(createBody);
        assertThat(createBody).doesNotContain(apiKey, apiSecret, passphrase);
        String publicId = jsonField(created, "publicId");

        MvcResult listed =
                mockMvc.perform(
                                get("/api/v1/exchange/connections")
                                        .header(HttpHeaders.AUTHORIZATION, "Bearer " + token))
                        .andExpect(status().isOk())
                        .andExpect(jsonPath("$.items").isArray())
                        .andReturn();
        String listBody = listed.getResponse().getContentAsString();
        assertNoSecretFields(listBody);
        assertThat(listBody).doesNotContain(apiKey, apiSecret, passphrase);
        assertThat(listBody).contains(publicId);

        mockMvc.perform(
                        post("/api/v1/exchange/connections/" + publicId + "/verify")
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + token))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.status").value("ACTIVE"))
                .andExpect(jsonPath("$.lastVerifiedAt").isNotEmpty())
                .andExpect(jsonPath("$.lastError").value(nullValue()));

        mockMvc.perform(
                        delete("/api/v1/exchange/connections/" + publicId)
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + token))
                .andExpect(status().isNoContent());
    }

    @Test
    void create_okxDemo_requiresPassphrase() throws Exception {
        String token = loginAccessToken();

        mockMvc.perform(
                        post("/api/v1/exchange/connections")
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                                .contentType(MediaType.APPLICATION_JSON)
                                .content(
                                        """
                                        {"venue":"OKX_DEMO","network":"TESTNET","label":"okx-demo",
                                         "permissions":"SPOT_READ",
                                         "apiKey":"k","apiSecret":"s"}
                                        """))
                .andExpect(status().isBadRequest());

        MvcResult created =
                mockMvc.perform(
                                post("/api/v1/exchange/connections")
                                        .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                                        .contentType(MediaType.APPLICATION_JSON)
                                        .content(
                                                """
                                                {"venue":"OKX_DEMO","network":"TESTNET","label":"okx-demo",
                                                 "permissions":"SPOT_READ",
                                                 "apiKey":"k","apiSecret":"s","passphrase":"p"}
                                                """))
                        .andExpect(status().isCreated())
                        .andExpect(jsonPath("$.venue").value("OKX_DEMO"))
                        .andExpect(jsonPath("$.network").value("TESTNET"))
                        .andExpect(jsonPath("$.status").value("PENDING"))
                        .andReturn();
        assertNoSecretFields(created.getResponse().getContentAsString());

        mockMvc.perform(
                        delete("/api/v1/exchange/connections/" + jsonField(created, "publicId"))
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + token))
                .andExpect(status().isNoContent());
    }

    @Test
    void create_rejectsWithdrawPermissions() throws Exception {
        String token = loginAccessToken();

        mockMvc.perform(
                        post("/api/v1/exchange/connections")
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                                .contentType(MediaType.APPLICATION_JSON)
                                .content(
                                        """
                                        {"venue":"OKX","network":"TESTNET","label":"bad",
                                         "permissions":"spot_read,Withdraw",
                                         "apiKey":"k","apiSecret":"s"}
                                        """))
                .andExpect(status().isBadRequest());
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

    private static void assertNoSecretFields(String body) {
        assertThat(body).doesNotContain("apiKey", "apiSecret", "passphrase");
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
