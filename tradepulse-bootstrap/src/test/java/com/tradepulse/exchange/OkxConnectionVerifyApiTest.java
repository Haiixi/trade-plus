package com.tradepulse.exchange;

import static org.hamcrest.Matchers.nullValue;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.delete;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.post;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.jsonPath;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.status;

import org.junit.jupiter.api.AfterAll;
import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.boot.webmvc.test.autoconfigure.AutoConfigureMockMvc;
import org.springframework.http.HttpHeaders;
import org.springframework.http.MediaType;
import org.springframework.test.context.DynamicPropertyRegistry;
import org.springframework.test.context.DynamicPropertySource;
import org.springframework.test.web.servlet.MockMvc;
import org.springframework.test.web.servlet.MvcResult;

import okhttp3.mockwebserver.MockResponse;
import okhttp3.mockwebserver.MockWebServer;
import okhttp3.mockwebserver.RecordedRequest;

@SpringBootTest
@AutoConfigureMockMvc
class OkxConnectionVerifyApiTest {

    private static final String SEED_EMAIL = "guojiawei@tradepulse.local";
    private static final String SEED_PASSWORD = "123456";

    private static final MockWebServer okxServer = startOkx();

    @Autowired
    private MockMvc mockMvc;

    private static MockWebServer startOkx() {
        MockWebServer server = new MockWebServer();
        try {
            server.start();
        } catch (Exception ex) {
            throw new ExceptionInInitializerError(ex);
        }
        return server;
    }

    @AfterAll
    static void stopOkx() throws Exception {
        okxServer.shutdown();
    }

    @DynamicPropertySource
    static void okxBaseUrl(DynamicPropertyRegistry registry) {
        registry.add("tradepulse.exchange.okx.base-url", () -> okxServer.url("/").url().toString().replaceAll("/$", ""));
        registry.add(
                "tradepulse.exchange.okx.demo-base-url", () -> okxServer.url("/").url().toString().replaceAll("/$", ""));
    }

    @Test
    void verify_okxDemo_signedBalanceBecomesActive() throws Exception {
        okxServer.enqueue(
                new MockResponse()
                        .setResponseCode(200)
                        .setHeader("Content-Type", "application/json")
                        .setBody("{\"code\":\"0\",\"data\":[],\"msg\":\"\"}"));

        String token = loginAccessToken();
        MvcResult created =
                mockMvc.perform(
                                post("/api/v1/exchange/connections")
                                        .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                                        .contentType(MediaType.APPLICATION_JSON)
                                        .content(
                                                """
                                                {"venue":"OKX","network":"TESTNET","label":"okx-verify",
                                                 "permissions":"SPOT_READ",
                                                 "apiKey":"api-key","apiSecret":"secretKey","passphrase":"pass-phrase"}
                                                """))
                        .andExpect(status().isCreated())
                        .andExpect(jsonPath("$.status").value("PENDING"))
                        .andReturn();
        String publicId = jsonField(created, "publicId");

        mockMvc.perform(
                        post("/api/v1/exchange/connections/" + publicId + "/verify")
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + token))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.status").value("ACTIVE"))
                .andExpect(jsonPath("$.lastVerifiedAt").isNotEmpty())
                .andExpect(jsonPath("$.lastError").value(nullValue()));

        RecordedRequest request = okxServer.takeRequest();
        if (!"/api/v5/account/balance".equals(request.getPath())) {
            throw new AssertionError("expected OKX balance path, got " + request.getPath());
        }
        if (request.getHeader("OK-ACCESS-KEY") == null || request.getHeader("OK-ACCESS-SIGN") == null) {
            throw new AssertionError("missing OKX signed headers: " + request.getHeaders());
        }
        if (!"1".equals(request.getHeader("x-simulated-trading"))) {
            throw new AssertionError("demo verify must send x-simulated-trading");
        }

        mockMvc.perform(
                        delete("/api/v1/exchange/connections/" + publicId)
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + token))
                .andExpect(status().isNoContent());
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
