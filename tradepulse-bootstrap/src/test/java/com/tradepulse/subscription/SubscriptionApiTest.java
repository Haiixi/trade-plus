package com.tradepulse.subscription;

import static org.assertj.core.api.Assertions.assertThat;
import static org.hamcrest.Matchers.containsString;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.delete;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.get;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.patch;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.post;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.put;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.jsonPath;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.status;

import java.time.Instant;
import java.util.UUID;

import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.boot.webmvc.test.autoconfigure.AutoConfigureMockMvc;
import org.springframework.http.HttpHeaders;
import org.springframework.http.MediaType;
import org.springframework.test.web.servlet.MockMvc;
import org.springframework.test.web.servlet.MvcResult;

import com.tradepulse.marketdata.domain.AssetClass;
import com.tradepulse.marketdata.domain.Instrument;
import com.tradepulse.marketdata.repo.InstrumentRepository;

@SpringBootTest
@AutoConfigureMockMvc
class SubscriptionApiTest {

    private static final String SEED_EMAIL = "guojiawei@tradepulse.local";
    private static final String SEED_PASSWORD = "123456";
    private static final String INSTRUMENT_ID = "CN:SPOT:000001.SZ";

    @Autowired
    private MockMvc mockMvc;

    @Autowired
    private InstrumentRepository instrumentRepository;

    @Autowired
    private com.tradepulse.subscription.repo.StrategySubscriptionRepository subscriptionRepository;

    @BeforeEach
    void ensureInstrument() {
        if (instrumentRepository.findByInstrumentId(INSTRUMENT_ID).isEmpty()) {
            Instant now = Instant.now();
            instrumentRepository.save(
                    new Instrument(
                            INSTRUMENT_ID,
                            AssetClass.CN_STOCK,
                            "CN",
                            "000001.SZ",
                            "Ping An Bank",
                            null,
                            "CNY",
                            "SPOT",
                            "ACTIVE",
                            now,
                            now));
        }
    }

    @Test
    void createListPatchDelete_succeed() throws Exception {
        String token = loginAccessToken();
        String strategyId = createPythonActive(token, "sub-crud");

        MvcResult created =
                mockMvc.perform(
                                post("/api/v1/strategy-subscriptions")
                                        .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                                        .contentType(MediaType.APPLICATION_JSON)
                                        .content(
                                                """
                                                {"strategyPublicId":"%s","instrumentId":"%s","interval":"1d"}
                                                """
                                                        .formatted(strategyId, INSTRUMENT_ID)))
                        .andExpect(status().isCreated())
                        .andExpect(jsonPath("$.strategyPublicId").value(strategyId))
                        .andExpect(jsonPath("$.instrumentId").value(INSTRUMENT_ID))
                        .andExpect(jsonPath("$.interval").value("1d"))
                        .andExpect(jsonPath("$.status").value("ACTIVE"))
                        .andExpect(jsonPath("$.execution.mode").value("OFF"))
                        .andReturn();
        String publicId = jsonField(created, "publicId");

        mockMvc.perform(
                        get("/api/v1/strategy-subscriptions")
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + token))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.items[?(@.publicId=='" + publicId + "')]").exists());

        mockMvc.perform(
                        get("/api/v1/strategy-subscriptions")
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                                .param("strategyPublicId", strategyId))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.items[0].publicId").value(publicId));

        mockMvc.perform(
                        get("/api/v1/strategies/" + strategyId)
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + token))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.subscriptions[0].publicId").value(publicId))
                .andExpect(jsonPath("$.subscriptions[0].instrumentId").value(INSTRUMENT_ID));

        mockMvc.perform(
                        patch("/api/v1/strategy-subscriptions/" + publicId)
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                                .contentType(MediaType.APPLICATION_JSON)
                                .content("{\"status\":\"PAUSED\"}"))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.status").value("PAUSED"));

        mockMvc.perform(
                        patch("/api/v1/strategy-subscriptions/" + publicId)
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                                .contentType(MediaType.APPLICATION_JSON)
                                .content("{\"status\":\"ACTIVE\"}"))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.status").value("ACTIVE"));

        mockMvc.perform(
                        delete("/api/v1/strategy-subscriptions/" + publicId)
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + token))
                .andExpect(status().isNoContent());

        mockMvc.perform(
                        get("/api/v1/strategy-subscriptions")
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                                .param("strategyPublicId", strategyId))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.items").isEmpty());
    }

    @Test
    void create_duplicateBinding_returns409() throws Exception {
        String token = loginAccessToken();
        String strategyId = createPythonActive(token, "sub-dup");
        String body =
                """
                {"strategyPublicId":"%s","instrumentId":"%s","interval":"1d"}
                """
                        .formatted(strategyId, INSTRUMENT_ID);
        mockMvc.perform(
                        post("/api/v1/strategy-subscriptions")
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                                .contentType(MediaType.APPLICATION_JSON)
                                .content(body))
                .andExpect(status().isCreated());
        mockMvc.perform(
                        post("/api/v1/strategy-subscriptions")
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                                .contentType(MediaType.APPLICATION_JSON)
                                .content(body))
                .andExpect(status().isConflict())
                .andExpect(jsonPath("$.code").value("CONFLICT"));
    }

    @Test
    void create_otherUsersStrategy_returns403() throws Exception {
        String ownerToken = loginAccessToken();
        String otherToken = registerAccessToken();
        String strategyId = createPythonActive(ownerToken, "sub-priv");

        mockMvc.perform(
                        post("/api/v1/strategy-subscriptions")
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + otherToken)
                                .contentType(MediaType.APPLICATION_JSON)
                                .content(
                                        """
                                        {"strategyPublicId":"%s","instrumentId":"%s","interval":"1d"}
                                        """
                                                .formatted(strategyId, INSTRUMENT_ID)))
                .andExpect(status().isForbidden())
                .andExpect(jsonPath("$.code").value("FORBIDDEN"));
    }

    @Test
    void updateExecution_paper_persists() throws Exception {
        String token = loginAccessToken();
        String accountId = createPaperAccount(token);
        String strategyId = createPythonActive(token, "sub-exec");
        String publicId = createSubscription(token, strategyId);

        mockMvc.perform(
                        put("/api/v1/strategy-subscriptions/" + publicId + "/execution")
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                                .contentType(MediaType.APPLICATION_JSON)
                                .content(
                                        """
                                        {"mode":"PAPER","accountPublicId":"%s","qty":"100"}
                                        """
                                                .formatted(accountId)))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.execution.mode").value("PAPER"))
                .andExpect(jsonPath("$.execution.accountPublicId").value(accountId))
                .andExpect(jsonPath("$.execution.qty").value("100"));

        mockMvc.perform(
                        get("/api/v1/strategy-subscriptions")
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                                .param("strategyPublicId", strategyId))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.items[0].execution.mode").value("PAPER"))
                .andExpect(jsonPath("$.items[0].execution.qty").value("100"));
    }

    @Test
    void updateExecution_cnStockQtyNotLot_returns400() throws Exception {
        String token = loginAccessToken();
        String accountId = createPaperAccount(token);
        String publicId = createSubscription(token, createPythonActive(token, "sub-lot"));

        mockMvc.perform(
                        put("/api/v1/strategy-subscriptions/" + publicId + "/execution")
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                                .contentType(MediaType.APPLICATION_JSON)
                                .content(
                                        """
                                        {"mode":"PAPER","accountPublicId":"%s","qty":"50"}
                                        """
                                                .formatted(accountId)))
                .andExpect(status().isBadRequest())
                .andExpect(jsonPath("$.code").value("VALIDATION_ERROR"))
                .andExpect(jsonPath("$.message").value(containsString("100")));
    }

    // —— B2：订阅执行配置 qty 可选（仓位计算接管手数；显式提供时行为不变） ——

    @Test
    void updateExecution_paper_withoutQty_omitsQtyKey() throws Exception {
        String token = loginAccessToken();
        String accountId = createPaperAccount(token);
        String publicId = createSubscription(token, createPythonActive(token, "sub-noqty"));

        mockMvc.perform(
                        put("/api/v1/strategy-subscriptions/" + publicId + "/execution")
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                                .contentType(MediaType.APPLICATION_JSON)
                                .content(
                                        """
                                        {"mode":"PAPER","accountPublicId":"%s"}
                                        """
                                                .formatted(accountId)))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.execution.mode").value("PAPER"))
                .andExpect(jsonPath("$.execution.accountPublicId").value(accountId))
                .andExpect(jsonPath("$.execution.qty").doesNotExist());

        var subscription =
                subscriptionRepository.findByPublicId(UUID.fromString(publicId)).orElseThrow();
        assertThat(subscription.getExecutionJson().get("mode")).isEqualTo("PAPER");
        assertThat(subscription.getExecutionJson())
                .as("不带 qty 时 execution_json 不应包含 qty 键")
                .doesNotContainKey("qty");
    }

    @Test
    void updateExecution_paper_withQty_behavesUnchanged() throws Exception {
        String token = loginAccessToken();
        String accountId = createPaperAccount(token);
        String publicId = createSubscription(token, createPythonActive(token, "sub-qty"));

        mockMvc.perform(
                        put("/api/v1/strategy-subscriptions/" + publicId + "/execution")
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                                .contentType(MediaType.APPLICATION_JSON)
                                .content(
                                        """
                                        {"mode":"PAPER","accountPublicId":"%s","qty":"100"}
                                        """
                                                .formatted(accountId)))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.execution.mode").value("PAPER"))
                .andExpect(jsonPath("$.execution.qty").value("100"));

        mockMvc.perform(
                        put("/api/v1/strategy-subscriptions/" + publicId + "/execution")
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                                .contentType(MediaType.APPLICATION_JSON)
                                .content(
                                        """
                                        {"mode":"PAPER","accountPublicId":"%s","qty":"0"}
                                        """
                                                .formatted(accountId)))
                .andExpect(status().isBadRequest())
                .andExpect(jsonPath("$.code").value("VALIDATION_ERROR"));
    }

    @Test
    void updateExecution_live_withoutConnection_returns400() throws Exception {
        String token = loginAccessToken();
        String publicId = createSubscription(token, createPythonActive(token, "sub-live"));

        mockMvc.perform(
                        put("/api/v1/strategy-subscriptions/" + publicId + "/execution")
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                                .contentType(MediaType.APPLICATION_JSON)
                                .content("{\"mode\":\"LIVE\"}"))
                .andExpect(status().isBadRequest())
                .andExpect(jsonPath("$.code").value("VALIDATION_ERROR"));
    }

    private String createSubscription(String token, String strategyId) throws Exception {
        MvcResult created =
                mockMvc.perform(
                                post("/api/v1/strategy-subscriptions")
                                        .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                                        .contentType(MediaType.APPLICATION_JSON)
                                        .content(
                                                """
                                                {"strategyPublicId":"%s","instrumentId":"%s","interval":"1d"}
                                                """
                                                        .formatted(strategyId, INSTRUMENT_ID)))
                        .andExpect(status().isCreated())
                        .andReturn();
        return jsonField(created, "publicId");
    }

    private String createPaperAccount(String token) throws Exception {
        MvcResult result =
                mockMvc.perform(
                                post("/api/v1/paper/accounts")
                                        .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                                        .contentType(MediaType.APPLICATION_JSON)
                                        .content(
                                                """
                                                {"assetClass":"CN_STOCK","cash":"10000"}
                                                """))
                        .andExpect(status().isCreated())
                        .andReturn();
        return jsonField(result, "publicId");
    }

    private String createPythonActive(String token, String name) throws Exception {
        MvcResult create =
                mockMvc.perform(
                                post("/api/v1/strategies")
                                        .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                                        .contentType(MediaType.APPLICATION_JSON)
                                        .content(
                                                """
                                                {"name":"%s","assetClass":"CN_STOCK","dialect":"PYTHON",
                                                 "sourceText":"def on_bar(ctx):\\n    return {'side': 'FLAT'}\\n"}
                                                """
                                                        .formatted(name)))
                        .andExpect(status().isCreated())
                        .andExpect(jsonPath("$.status").value("ACTIVE"))
                        .andReturn();
        return jsonField(create, "publicId");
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

    private String registerAccessToken() throws Exception {
        String email = "sub-it-" + UUID.randomUUID() + "@tradepulse.test";
        MvcResult result =
                mockMvc.perform(
                                post("/api/v1/auth/register")
                                        .contentType(MediaType.APPLICATION_JSON)
                                        .content(
                                                "{\"email\":\""
                                                        + email
                                                        + "\",\"password\":\"secret1\"}"))
                        .andExpect(status().isCreated())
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
