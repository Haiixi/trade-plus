package com.tradepulse.marketdata;

import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.delete;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.get;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.patch;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.post;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.jsonPath;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.status;

import java.time.Instant;
import java.util.UUID;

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

@SpringBootTest
@AutoConfigureMockMvc
class CategoryApiTest {

    private static final String SEED_EMAIL = "guojiawei@tradepulse.local";
    private static final String SEED_PASSWORD = "123456";

    @Autowired
    private MockMvc mockMvc;

    @Autowired
    private com.tradepulse.marketdata.repo.InstrumentRepository instrumentRepository;

    @Test
    void categories_withoutToken_returns401() throws Exception {
        mockMvc.perform(get("/api/v1/marketdata/categories").param("assetClass", "CN_STOCK"))
                .andExpect(status().isUnauthorized())
                .andExpect(jsonPath("$.code").value("UNAUTHORIZED"));
    }

    @Test
    void createSystemCategory_addMatchingInstrument_succeeds() throws Exception {
        String token = loginAccessToken();
        String slug = "test-" + UUID.randomUUID().toString().substring(0, 8);
        String cnInstrumentId = "CN:SPOT:CAT" + UUID.randomUUID().toString().substring(0, 8);
        Instant now = Instant.now();
        instrumentRepository.save(
                new Instrument(
                        cnInstrumentId,
                        AssetClass.CN_STOCK,
                        "CN",
                        "CAT",
                        "Category Test Stock",
                        null,
                        "CNY",
                        "SPOT",
                        "ACTIVE",
                        now,
                        now));

        MvcResult createResult =
                mockMvc.perform(
                                post("/api/v1/marketdata/categories")
                                        .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                                        .contentType(MediaType.APPLICATION_JSON)
                                        .content(
                                                "{\"scope\":\"SYSTEM\",\"assetClass\":\"CN_STOCK\",\"name\":\"Test Sector\",\"slug\":\""
                                                        + slug
                                                        + "\"}"))
                        .andExpect(status().isCreated())
                        .andExpect(jsonPath("$.categoryId").value("SYS:CN_STOCK:" + slug))
                        .andExpect(jsonPath("$.instrumentCount").value(0))
                        .andReturn();

        String categoryId = jsonField(createResult, "categoryId");

        mockMvc.perform(
                        post("/api/v1/marketdata/categories/" + categoryId + "/instruments")
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                                .contentType(MediaType.APPLICATION_JSON)
                                .content("{\"instrumentIds\":[\"" + cnInstrumentId + "\"]}"))
                .andExpect(status().isNoContent());

        mockMvc.perform(
                        get("/api/v1/marketdata/categories/" + categoryId + "/instruments")
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + token))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.items[0].instrumentId").value(cnInstrumentId))
                .andExpect(jsonPath("$.total").value(1));

        mockMvc.perform(
                        get("/api/v1/marketdata/categories")
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                                .param("assetClass", "CN_STOCK")
                                .param("scope", "SYSTEM"))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.items[?(@.categoryId=='" + categoryId + "')].instrumentCount")
                        .value(1));
    }

    @Test
    void addInstrument_assetClassMismatch_returns400() throws Exception {
        String token = loginAccessToken();
        String slug = "mismatch-" + UUID.randomUUID().toString().substring(0, 8);
        String cryptoInstrumentId =
                "BINANCE:SPOT:CAT" + UUID.randomUUID().toString().substring(0, 8);
        Instant now = Instant.now();
        instrumentRepository.save(
                new Instrument(
                        cryptoInstrumentId,
                        AssetClass.CRYPTO,
                        "BINANCE",
                        "CATBTC",
                        "Category Test Crypto",
                        "BTC",
                        "USDT",
                        "SPOT",
                        "ACTIVE",
                        now,
                        now));

        MvcResult createResult =
                mockMvc.perform(
                                post("/api/v1/marketdata/categories")
                                        .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                                        .contentType(MediaType.APPLICATION_JSON)
                                        .content(
                                                "{\"scope\":\"SYSTEM\",\"assetClass\":\"CN_STOCK\",\"name\":\"CN Only\",\"slug\":\""
                                                        + slug
                                                        + "\"}"))
                        .andExpect(status().isCreated())
                        .andReturn();

        String categoryId = jsonField(createResult, "categoryId");

        mockMvc.perform(
                        post("/api/v1/marketdata/categories/" + categoryId + "/instruments")
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                                .contentType(MediaType.APPLICATION_JSON)
                                .content("{\"instrumentIds\":[\"" + cryptoInstrumentId + "\"]}"))
                .andExpect(status().isBadRequest())
                .andExpect(jsonPath("$.code").value("VALIDATION_ERROR"));
    }

    @Test
    void userCategory_onlyVisibleToOwner() throws Exception {
        String ownerToken = loginAccessToken();
        String otherToken = registerAccessToken();
        String slug = "private-" + UUID.randomUUID().toString().substring(0, 8);

        MvcResult createResult =
                mockMvc.perform(
                                post("/api/v1/marketdata/categories")
                                        .header(HttpHeaders.AUTHORIZATION, "Bearer " + ownerToken)
                                        .contentType(MediaType.APPLICATION_JSON)
                                        .content(
                                                "{\"scope\":\"USER\",\"assetClass\":\"CN_STOCK\",\"name\":\"My Theme\",\"slug\":\""
                                                        + slug
                                                        + "\"}"))
                        .andExpect(status().isCreated())
                        .andReturn();

        String categoryId = jsonField(createResult, "categoryId");

        mockMvc.perform(
                        get("/api/v1/marketdata/categories")
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + ownerToken)
                                .param("assetClass", "CN_STOCK")
                                .param("scope", "USER"))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.items[?(@.categoryId=='" + categoryId + "')]").exists());

        mockMvc.perform(
                        get("/api/v1/marketdata/categories")
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + otherToken)
                                .param("assetClass", "CN_STOCK")
                                .param("scope", "USER"))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.items[?(@.categoryId=='" + categoryId + "')]").doesNotExist());

        mockMvc.perform(
                        get("/api/v1/marketdata/categories/" + categoryId + "/instruments")
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + otherToken))
                .andExpect(status().isNotFound())
                .andExpect(jsonPath("$.code").value("NOT_FOUND"));
    }

    @Test
    void createCategory_duplicateSlug_returns409() throws Exception {
        String token = loginAccessToken();
        String slug = "dup-" + UUID.randomUUID().toString().substring(0, 8);
        String body =
                "{\"scope\":\"SYSTEM\",\"assetClass\":\"CN_STOCK\",\"name\":\"First\",\"slug\":\""
                        + slug
                        + "\"}";

        mockMvc.perform(
                        post("/api/v1/marketdata/categories")
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                                .contentType(MediaType.APPLICATION_JSON)
                                .content(body))
                .andExpect(status().isCreated());

        mockMvc.perform(
                        post("/api/v1/marketdata/categories")
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                                .contentType(MediaType.APPLICATION_JSON)
                                .content(body.replace("First", "Second")))
                .andExpect(status().isConflict())
                .andExpect(jsonPath("$.code").value("CONFLICT"));
    }

    @Test
    void updateAndDeleteCategory_succeeds() throws Exception {
        String token = loginAccessToken();
        String slug = "crud-" + UUID.randomUUID().toString().substring(0, 8);

        MvcResult createResult =
                mockMvc.perform(
                                post("/api/v1/marketdata/categories")
                                        .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                                        .contentType(MediaType.APPLICATION_JSON)
                                        .content(
                                                "{\"scope\":\"SYSTEM\",\"assetClass\":\"CN_STOCK\",\"name\":\"Original\",\"slug\":\""
                                                        + slug
                                                        + "\"}"))
                        .andExpect(status().isCreated())
                        .andReturn();

        String categoryId = jsonField(createResult, "categoryId");

        mockMvc.perform(
                        patch("/api/v1/marketdata/categories/" + categoryId)
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                                .contentType(MediaType.APPLICATION_JSON)
                                .content("{\"name\":\"Renamed\",\"sortOrder\":10}"))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.name").value("Renamed"))
                .andExpect(jsonPath("$.sortOrder").value(10));

        mockMvc.perform(
                        delete("/api/v1/marketdata/categories/" + categoryId)
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + token))
                .andExpect(status().isNoContent());

        mockMvc.perform(
                        get("/api/v1/marketdata/categories")
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                                .param("assetClass", "CN_STOCK")
                                .param("scope", "SYSTEM"))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.items[?(@.categoryId=='" + categoryId + "')]").doesNotExist());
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
        String email = "cat-it-" + UUID.randomUUID() + "@tradepulse.test";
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
