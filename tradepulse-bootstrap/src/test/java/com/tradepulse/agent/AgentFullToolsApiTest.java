package com.tradepulse.agent;

import static org.hamcrest.Matchers.greaterThanOrEqualTo;
import static org.hamcrest.Matchers.hasItem;
import static org.hamcrest.Matchers.not;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.get;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.post;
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
class AgentFullToolsApiTest {

    private static final String INSTRUMENT_ID = "CN:SPOT:000001.SZ";

    @Autowired
    private MockMvc mockMvc;

    @Autowired
    private InstrumentRepository instrumentRepository;

    @BeforeEach
    void seedInstrument() {
        Instant now = Instant.now();
        if (instrumentRepository.findByInstrumentId(INSTRUMENT_ID).isEmpty()) {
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
    void listTools_includesProductSurfaceWithoutSecretsOrLive() throws Exception {
        String token = registerAccessToken();

        mockMvc.perform(get("/api/v1/agent/tools").header(HttpHeaders.AUTHORIZATION, "Bearer " + token))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.items.length()").value(greaterThanOrEqualTo(40)))
                .andExpect(jsonPath("$.items[*].name", hasItem("create_strategy")))
                .andExpect(jsonPath("$.items[*].name", hasItem("create_paper_order")))
                .andExpect(jsonPath("$.items[*].name", hasItem("list_subscriptions")))
                .andExpect(jsonPath("$.items[*].name", hasItem("list_candles")))
                .andExpect(jsonPath("$.items[*].name", hasItem("web_search")))
                .andExpect(jsonPath("$.items[*].name", hasItem("web_fetch")))
                .andExpect(jsonPath("$.items[*].name", not(hasItem("create_connection"))));
    }

    @Test
    void createPaperOrder_forcesPaperMode() throws Exception {
        String token = registerAccessToken();

        mockMvc.perform(
                        post("/api/v1/paper/accounts")
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                                .contentType(MediaType.APPLICATION_JSON)
                                .content(
                                        """
                                        {"assetClass":"CN_STOCK","cash":"100000","name":"agent-paper"}
                                        """))
                .andExpect(status().isCreated());

        MvcResult accounts =
                mockMvc.perform(
                                get("/api/v1/paper/accounts")
                                        .header(HttpHeaders.AUTHORIZATION, "Bearer " + token))
                        .andExpect(status().isOk())
                        .andReturn();
        String accountPublicId =
                tools.jackson.databind.json.JsonMapper.builder()
                        .build()
                        .readTree(accounts.getResponse().getContentAsString())
                        .path("items")
                        .get(0)
                        .path("publicId")
                        .asString();

        mockMvc.perform(
                        post("/api/v1/agent/tools/create_paper_order")
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                                .contentType(MediaType.APPLICATION_JSON)
                                .content(
                                        """
                                        {"accountPublicId":"%s","instrumentId":"%s",
                                         "side":"BUY","quantity":"100","price":"10.5","mode":"LIVE"}
                                        """
                                                .formatted(accountPublicId, INSTRUMENT_ID)))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.mode").value("PAPER"));
    }

    @Test
    void unknownTool_returnsNotFound() throws Exception {
        String token = registerAccessToken();
        mockMvc.perform(
                        post("/api/v1/agent/tools/create_connection")
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                                .contentType(MediaType.APPLICATION_JSON)
                                .content("{}"))
                .andExpect(status().isNotFound());
    }

    private String registerAccessToken() throws Exception {
        String email = "agent-full-" + UUID.randomUUID() + "@example.com";
        MvcResult result =
                mockMvc.perform(
                                post("/api/v1/auth/register")
                                        .contentType(MediaType.APPLICATION_JSON)
                                        .content(
                                                """
                                                {"email":"%s","password":"Password123!"}
                                                """
                                                        .formatted(email)))
                        .andExpect(status().isCreated())
                        .andReturn();
        return tools.jackson.databind.json.JsonMapper.builder()
                .build()
                .readTree(result.getResponse().getContentAsString())
                .path("accessToken")
                .asString();
    }
}
