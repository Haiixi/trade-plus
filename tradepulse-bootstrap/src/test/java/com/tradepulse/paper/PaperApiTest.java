package com.tradepulse.paper;

import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.get;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.post;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.jsonPath;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.status;
import static org.hamcrest.Matchers.nullValue;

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
class PaperApiTest {

    private static final String SEED_EMAIL = "guojiawei@tradepulse.local";
    private static final String SEED_PASSWORD = "123456";
    private static final String INSTRUMENT_ID = "CN:SPOT:000001.SZ";

    @Autowired
    private MockMvc mockMvc;

    @Autowired
    private InstrumentRepository instrumentRepository;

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
    void unauthenticated_returns401() throws Exception {
        mockMvc.perform(get("/api/v1/paper/accounts")).andExpect(status().isUnauthorized());
    }

    @Test
    void createAccount_returns201() throws Exception {
        String token = loginAccessToken();

        mockMvc.perform(
                        post("/api/v1/paper/accounts")
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                                .contentType(MediaType.APPLICATION_JSON)
                                .content(
                                        """
                                        {"assetClass":"CN_STOCK","cash":"10000"}
                                        """))
                .andExpect(status().isCreated())
                .andExpect(jsonPath("$.mode").value("PAPER"))
                .andExpect(jsonPath("$.assetClass").value("CN_STOCK"))
                .andExpect(jsonPath("$.currency").value("CNY"))
                .andExpect(jsonPath("$.cash").value("10000"))
                .andExpect(jsonPath("$.positions").isArray());
    }

    @Test
    void createOrder_returnsNew() throws Exception {
        String token = loginAccessToken();
        String accountId = createAccount(token);

        mockMvc.perform(
                        post("/api/v1/paper/orders")
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                                .contentType(MediaType.APPLICATION_JSON)
                                .content(
                                        """
                                        {"accountPublicId":"%s",
                                         "instrumentId":"%s",
                                         "side":"BUY",
                                         "quantity":"100",
                                         "price":"10.5"}
                                        """
                                                .formatted(accountId, INSTRUMENT_ID)))
                .andExpect(status().isCreated())
                .andExpect(jsonPath("$.status").value("NEW"))
                .andExpect(jsonPath("$.mode").value("PAPER"))
                .andExpect(jsonPath("$.instrumentId").value(INSTRUMENT_ID))
                .andExpect(jsonPath("$.side").value("BUY"))
                .andExpect(jsonPath("$.quantity").value("100"))
                .andExpect(jsonPath("$.price").value("10.5"))
                .andExpect(jsonPath("$.strategyPublicId").value(nullValue()));
    }

    @Test
    void cancelNew_succeeds() throws Exception {
        String token = loginAccessToken();
        String accountId = createAccount(token);
        String orderId = createOrder(token, accountId);

        mockMvc.perform(
                        post("/api/v1/paper/orders/" + orderId + "/cancel")
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + token))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.status").value("CANCELLED"));
    }

    @Test
    void cancelAgain_returns409() throws Exception {
        String token = loginAccessToken();
        String accountId = createAccount(token);
        String orderId = createOrder(token, accountId);

        mockMvc.perform(
                        post("/api/v1/paper/orders/" + orderId + "/cancel")
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + token))
                .andExpect(status().isOk());

        mockMvc.perform(
                        post("/api/v1/paper/orders/" + orderId + "/cancel")
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + token))
                .andExpect(status().isConflict());
    }

    private String createAccount(String token) throws Exception {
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

    private String createOrder(String token, String accountId) throws Exception {
        MvcResult result =
                mockMvc.perform(
                                post("/api/v1/paper/orders")
                                        .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                                        .contentType(MediaType.APPLICATION_JSON)
                                        .content(
                                                """
                                                {"accountPublicId":"%s",
                                                 "instrumentId":"%s",
                                                 "side":"BUY",
                                                 "quantity":"100",
                                                 "price":"10.5",
                                                 "clientOrderId":"%s"}
                                                """
                                                        .formatted(
                                                                accountId,
                                                                INSTRUMENT_ID,
                                                                UUID.randomUUID())))
                        .andExpect(status().isCreated())
                        .andReturn();
        return jsonField(result, "publicId");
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
