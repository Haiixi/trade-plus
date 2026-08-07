package com.tradepulse.watchlist;

import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.delete;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.get;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.patch;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.post;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.jsonPath;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.status;

import java.math.BigDecimal;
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
import com.tradepulse.marketdata.domain.Candle;
import com.tradepulse.marketdata.domain.Instrument;
import com.tradepulse.marketdata.repo.CandleRepository;
import com.tradepulse.marketdata.repo.InstrumentRepository;
import com.tradepulse.watchlist.service.WatchlistService;

@SpringBootTest
@AutoConfigureMockMvc
class WatchlistApiTest {

    private static final String SEED_EMAIL = "guojiawei@tradepulse.local";
    private static final String SEED_PASSWORD = "123456";

    @Autowired
    private MockMvc mockMvc;

    @Autowired
    private InstrumentRepository instrumentRepository;

    @Autowired
    private CandleRepository candleRepository;

    @Test
    void groups_withoutToken_returns401() throws Exception {
        mockMvc.perform(get("/api/v1/watchlists/groups"))
                .andExpect(status().isUnauthorized())
                .andExpect(jsonPath("$.code").value("UNAUTHORIZED"));
    }

    @Test
    void listGroups_createsDefaultGroupOnFirstAccess() throws Exception {
        String token = registerAccessToken();

        mockMvc.perform(
                        get("/api/v1/watchlists/groups")
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + token))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.items[0].name").value(WatchlistService.DEFAULT_GROUP_NAME))
                .andExpect(jsonPath("$.items[0].groupId").isNotEmpty())
                .andExpect(jsonPath("$.items[0].sortOrder").value(0));
    }

    @Test
    void deleteDefaultGroup_returns400DefaultGroupImmutable() throws Exception {
        String token = registerAccessToken();

        MvcResult listResult =
                mockMvc.perform(
                                get("/api/v1/watchlists/groups")
                                        .header(HttpHeaders.AUTHORIZATION, "Bearer " + token))
                        .andExpect(status().isOk())
                        .andReturn();

        String defaultGroupId = jsonField(listResult, "groupId");

        mockMvc.perform(
                        delete("/api/v1/watchlists/groups/" + defaultGroupId)
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + token))
                .andExpect(status().isBadRequest())
                .andExpect(jsonPath("$.code").value("DEFAULT_GROUP_IMMUTABLE"));
    }

    @Test
    void renameDefaultGroup_returns400DefaultGroupImmutable() throws Exception {
        String token = registerAccessToken();

        MvcResult listResult =
                mockMvc.perform(
                                get("/api/v1/watchlists/groups")
                                        .header(HttpHeaders.AUTHORIZATION, "Bearer " + token))
                        .andExpect(status().isOk())
                        .andReturn();

        String defaultGroupId = jsonField(listResult, "groupId");

        mockMvc.perform(
                        patch("/api/v1/watchlists/groups/" + defaultGroupId)
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                                .contentType(MediaType.APPLICATION_JSON)
                                .content("{\"name\":\"Renamed\"}"))
                .andExpect(status().isBadRequest())
                .andExpect(jsonPath("$.code").value("DEFAULT_GROUP_IMMUTABLE"));
    }

    @Test
    void updateDefaultGroup_sortOrder_succeeds() throws Exception {
        String token = registerAccessToken();

        MvcResult listResult =
                mockMvc.perform(
                                get("/api/v1/watchlists/groups")
                                        .header(HttpHeaders.AUTHORIZATION, "Bearer " + token))
                        .andExpect(status().isOk())
                        .andReturn();

        String defaultGroupId = jsonField(listResult, "groupId");

        mockMvc.perform(
                        patch("/api/v1/watchlists/groups/" + defaultGroupId)
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                                .contentType(MediaType.APPLICATION_JSON)
                                .content("{\"sortOrder\":5}"))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.name").value(WatchlistService.DEFAULT_GROUP_NAME))
                .andExpect(jsonPath("$.sortOrder").value(5));
    }

    @Test
    void createGroup_duplicateName_returns409() throws Exception {
        String token = registerAccessToken();
        String name = "My Group " + UUID.randomUUID().toString().substring(0, 8);
        String body = "{\"name\":\"" + name + "\"}";

        mockMvc.perform(
                        post("/api/v1/watchlists/groups")
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                                .contentType(MediaType.APPLICATION_JSON)
                                .content(body))
                .andExpect(status().isCreated());

        mockMvc.perform(
                        post("/api/v1/watchlists/groups")
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                                .contentType(MediaType.APPLICATION_JSON)
                                .content(body))
                .andExpect(status().isConflict())
                .andExpect(jsonPath("$.code").value("CONFLICT"));
    }

    @Test
    void userGroup_onlyVisibleToOwner() throws Exception {
        String ownerToken = registerAccessToken();
        String otherToken = registerAccessToken();
        String name = "Private " + UUID.randomUUID().toString().substring(0, 8);

        MvcResult createResult =
                mockMvc.perform(
                                post("/api/v1/watchlists/groups")
                                        .header(HttpHeaders.AUTHORIZATION, "Bearer " + ownerToken)
                                        .contentType(MediaType.APPLICATION_JSON)
                                        .content("{\"name\":\"" + name + "\"}"))
                        .andExpect(status().isCreated())
                        .andReturn();

        String groupId = jsonField(createResult, "groupId");

        mockMvc.perform(
                        get("/api/v1/watchlists/groups")
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + ownerToken))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.items[?(@.groupId=='" + groupId + "')]").exists());

        mockMvc.perform(
                        get("/api/v1/watchlists/groups/" + groupId + "/items")
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + otherToken))
                .andExpect(status().isNotFound())
                .andExpect(jsonPath("$.code").value("NOT_FOUND"));
    }

    @Test
    void addItem_listItems_andRemoveItem_succeed() throws Exception {
        String token = registerAccessToken();
        String instrumentId = "CN:SPOT:WL" + UUID.randomUUID().toString().substring(0, 8);
        Instant now = Instant.now();
        instrumentRepository.save(
                new Instrument(
                        instrumentId,
                        AssetClass.CN_STOCK,
                        "CN",
                        "WL",
                        "Watchlist Test Stock",
                        null,
                        "CNY",
                        "SPOT",
                        "ACTIVE",
                        now,
                        now));
        candleRepository.save(
                new Candle(
                        instrumentId,
                        "CN",
                        "1d",
                        now,
                        new BigDecimal("100.00"),
                        new BigDecimal("110.00"),
                        new BigDecimal("95.00"),
                        new BigDecimal("105.50"),
                        new BigDecimal("1000000"),
                        "TEST",
                        now,
                        now));

        MvcResult listResult =
                mockMvc.perform(
                                get("/api/v1/watchlists/groups")
                                        .header(HttpHeaders.AUTHORIZATION, "Bearer " + token))
                        .andExpect(status().isOk())
                        .andReturn();
        String defaultGroupId = jsonField(listResult, "groupId");

        mockMvc.perform(
                        post("/api/v1/watchlists/groups/" + defaultGroupId + "/items")
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                                .contentType(MediaType.APPLICATION_JSON)
                                .content("{\"instrumentId\":\"" + instrumentId + "\"}"))
                .andExpect(status().isCreated())
                .andExpect(jsonPath("$.instrumentId").value(instrumentId))
                .andExpect(jsonPath("$.symbol").value("WL"))
                .andExpect(jsonPath("$.name").value("Watchlist Test Stock"))
                .andExpect(jsonPath("$.assetClass").value("CN_STOCK"))
                .andExpect(jsonPath("$.lastPrice").value("105.5"));

        mockMvc.perform(
                        post("/api/v1/watchlists/groups/" + defaultGroupId + "/items")
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                                .contentType(MediaType.APPLICATION_JSON)
                                .content("{\"instrumentId\":\"" + instrumentId + "\"}"))
                .andExpect(status().isNoContent());

        mockMvc.perform(
                        get("/api/v1/watchlists/groups/" + defaultGroupId + "/items")
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + token))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.items[0].instrumentId").value(instrumentId))
                .andExpect(jsonPath("$.items[0].symbol").value("WL"))
                .andExpect(jsonPath("$.items[0].name").value("Watchlist Test Stock"))
                .andExpect(jsonPath("$.items[0].assetClass").value("CN_STOCK"))
                .andExpect(jsonPath("$.items[0].lastPrice").value("105.5"));

        mockMvc.perform(
                        delete(
                                        "/api/v1/watchlists/groups/"
                                                + defaultGroupId
                                                + "/items/"
                                                + instrumentId)
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + token))
                .andExpect(status().isNoContent());

        mockMvc.perform(
                        get("/api/v1/watchlists/groups/" + defaultGroupId + "/items")
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + token))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.items").isEmpty());
    }

    @Test
    void createUpdateDeleteCustomGroup_succeeds() throws Exception {
        String token = registerAccessToken();
        String name = "Custom " + UUID.randomUUID().toString().substring(0, 8);

        MvcResult createResult =
                mockMvc.perform(
                                post("/api/v1/watchlists/groups")
                                        .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                                        .contentType(MediaType.APPLICATION_JSON)
                                        .content("{\"name\":\"" + name + "\",\"sortOrder\":3}"))
                        .andExpect(status().isCreated())
                        .andExpect(jsonPath("$.name").value(name))
                        .andExpect(jsonPath("$.sortOrder").value(3))
                        .andReturn();

        String groupId = jsonField(createResult, "groupId");

        mockMvc.perform(
                        patch("/api/v1/watchlists/groups/" + groupId)
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                                .contentType(MediaType.APPLICATION_JSON)
                                .content("{\"name\":\"Renamed Group\",\"sortOrder\":7}"))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.name").value("Renamed Group"))
                .andExpect(jsonPath("$.sortOrder").value(7));

        mockMvc.perform(
                        delete("/api/v1/watchlists/groups/" + groupId)
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + token))
                .andExpect(status().isNoContent());

        mockMvc.perform(
                        get("/api/v1/watchlists/groups")
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + token))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.items[?(@.groupId=='" + groupId + "')]").doesNotExist());
    }

    private String registerAccessToken() throws Exception {
        String email = "wl-it-" + UUID.randomUUID() + "@tradepulse.test";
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
