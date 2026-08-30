package com.tradepulse.paper;

import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.delete;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.get;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.patch;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.post;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.put;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.jsonPath;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.status;
import static org.hamcrest.Matchers.nullValue;

import java.math.BigDecimal;
import java.time.Instant;
import java.util.UUID;

import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.boot.webmvc.test.autoconfigure.AutoConfigureMockMvc;
import org.springframework.http.HttpHeaders;
import org.springframework.http.MediaType;
import org.springframework.test.context.bean.override.mockito.MockitoBean;
import org.springframework.test.web.servlet.MockMvc;
import org.springframework.test.web.servlet.MvcResult;

import com.tradepulse.exchange.okx.OkxVerifyClient;
import com.tradepulse.marketdata.domain.AssetClass;
import com.tradepulse.marketdata.domain.Instrument;
import com.tradepulse.marketdata.repo.InstrumentRepository;
import com.tradepulse.paper.domain.Position;
import com.tradepulse.paper.repo.AccountRepository;
import com.tradepulse.paper.repo.PositionRepository;

@SpringBootTest
@AutoConfigureMockMvc
class PaperApiTest {

    private static final String SEED_EMAIL = "guojiawei@tradepulse.local";
    private static final String SEED_PASSWORD = "123456";
    private static final String INSTRUMENT_ID = "CN:SPOT:000001.SZ";
    private static final String CRYPTO_INSTRUMENT_ID = "BINANCE:SPOT:BTCUSDT";

    @Autowired
    private MockMvc mockMvc;

    @Autowired
    private InstrumentRepository instrumentRepository;

    @Autowired
    private AccountRepository accountRepository;

    @Autowired
    private PositionRepository positionRepository;

    @MockitoBean
    private OkxVerifyClient okxVerifyClient;

    @BeforeEach
    void ensureInstrument() {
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
        if (instrumentRepository.findByInstrumentId(CRYPTO_INSTRUMENT_ID).isEmpty()) {
            instrumentRepository.save(
                    new Instrument(
                            CRYPTO_INSTRUMENT_ID,
                            AssetClass.CRYPTO,
                            "BINANCE",
                            "BTCUSDT",
                            "Bitcoin",
                            "BTC",
                            "USDT",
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
                .andExpect(jsonPath("$.name").value(""))
                .andExpect(jsonPath("$.positions").isArray())
                .andExpect(jsonPath("$.risk.maxOrdersPerMinute").value(10))
                .andExpect(jsonPath("$.risk.maxOrderValue").value("10000"));
    }

    @Test
    void updateRisk_persistsAndReturns() throws Exception {
        String token = loginAccessToken();
        String accountId = createAccount(token);

        mockMvc.perform(
                        put("/api/v1/paper/accounts/" + accountId + "/risk")
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                                .contentType(MediaType.APPLICATION_JSON)
                                .content(
                                        """
                                        {"maxOrderValue":"2500","maxOrdersPerMinute":3}
                                        """))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.maxOrderValue").value("2500"))
                .andExpect(jsonPath("$.maxOrdersPerMinute").value(3));

        mockMvc.perform(
                        get("/api/v1/paper/accounts/" + accountId)
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + token))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.risk.maxOrderValue").value("2500"))
                .andExpect(jsonPath("$.risk.maxOrdersPerMinute").value(3));
    }

    @Test
    void createAccount_withName_persistsName() throws Exception {
        String token = loginAccessToken();

        mockMvc.perform(
                        post("/api/v1/paper/accounts")
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                                .contentType(MediaType.APPLICATION_JSON)
                                .content(
                                        """
                                        {"assetClass":"CN_STOCK","cash":"10000","name":"测试户-平安"}
                                        """))
                .andExpect(status().isCreated())
                .andExpect(jsonPath("$.name").value("测试户-平安"));
    }

    @Test
    void updateAccount_renames() throws Exception {
        String token = loginAccessToken();
        String accountId = createAccount(token);

        mockMvc.perform(
                        patch("/api/v1/paper/accounts/" + accountId)
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                                .contentType(MediaType.APPLICATION_JSON)
                                .content("""
                                        {"name":"主账户"}
                                        """))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.name").value("主账户"))
                .andExpect(jsonPath("$.publicId").value(accountId));
    }

    @Test
    void deleteAccount_withCancelledHistory_succeeds() throws Exception {
        String token = loginAccessToken();
        String accountId = createAccount(token);
        String orderId = createOrder(token, accountId);

        mockMvc.perform(
                        post("/api/v1/paper/orders/" + orderId + "/cancel")
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + token))
                .andExpect(status().isOk());

        mockMvc.perform(
                        delete("/api/v1/paper/accounts/" + accountId)
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + token))
                .andExpect(status().isNoContent());

        mockMvc.perform(
                        get("/api/v1/paper/accounts/" + accountId)
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + token))
                .andExpect(status().isNotFound());
    }

    @Test
    void deleteAccount_withNewOrder_returns409() throws Exception {
        String token = loginAccessToken();
        String accountId = createAccount(token);
        createOrder(token, accountId);

        mockMvc.perform(
                        delete("/api/v1/paper/accounts/" + accountId)
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + token))
                .andExpect(status().isConflict());
    }

    @Test
    void deleteAccount_withOpenPosition_returns409() throws Exception {
        String token = loginAccessToken();
        String accountId = createAccount(token);
        Long internalId =
                accountRepository
                        .findByPublicId(UUID.fromString(accountId))
                        .orElseThrow()
                        .getId();
        positionRepository.save(
                new Position(
                        internalId,
                        INSTRUMENT_ID,
                        new BigDecimal("100"),
                        new BigDecimal("10.5"),
                        null));

        mockMvc.perform(
                        delete("/api/v1/paper/accounts/" + accountId)
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + token))
                .andExpect(status().isConflict());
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
                .andExpect(jsonPath("$.orderType").value("MARKET"))
                .andExpect(jsonPath("$.limitPrice").value(nullValue()))
                .andExpect(jsonPath("$.strategyPublicId").value(nullValue()))
                .andExpect(jsonPath("$.venueOrderId").value(nullValue()))
                .andExpect(jsonPath("$.connectionPublicId").value(nullValue()));
    }

    @Test
    void createOrder_limit_returnsNewWithLimitPrice() throws Exception {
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
                                         "orderType":"LIMIT",
                                         "limitPrice":"10.5"}
                                        """
                                                .formatted(accountId, INSTRUMENT_ID)))
                .andExpect(status().isCreated())
                .andExpect(jsonPath("$.status").value("NEW"))
                .andExpect(jsonPath("$.mode").value("PAPER"))
                .andExpect(jsonPath("$.orderType").value("LIMIT"))
                .andExpect(jsonPath("$.limitPrice").value("10.5"))
                .andExpect(jsonPath("$.price").value("10.5"));
    }

    @Test
    void createOrder_limitWithoutPrice_returns400() throws Exception {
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
                                         "orderType":"LIMIT"}
                                        """
                                                .formatted(accountId, INSTRUMENT_ID)))
                .andExpect(status().isBadRequest());
    }

    @Test
    void createOrder_liveLimit_returns400() throws Exception {
        String token = loginAccessToken();
        String accountId = createCryptoAccount(token);
        String connectionId = createActiveBinanceConnection(token);

        mockMvc.perform(
                        post("/api/v1/paper/orders")
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                                .contentType(MediaType.APPLICATION_JSON)
                                .content(
                                        """
                                        {"accountPublicId":"%s",
                                         "instrumentId":"%s",
                                         "side":"BUY",
                                         "quantity":"0.001",
                                         "price":"1",
                                         "orderType":"LIMIT",
                                         "limitPrice":"65000",
                                         "mode":"LIVE",
                                         "connectionPublicId":"%s"}
                                        """
                                                .formatted(
                                                        accountId,
                                                        CRYPTO_INSTRUMENT_ID,
                                                        connectionId)))
                .andExpect(status().isBadRequest())
                .andExpect(jsonPath("$.message").value("LIMIT_LIVE_NOT_ENABLED"));
    }

    @Test
    void createOrder_liveWithoutConnection_returns400() throws Exception {
        String token = loginAccessToken();
        String accountId = createCryptoAccount(token);

        mockMvc.perform(
                        post("/api/v1/paper/orders")
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                                .contentType(MediaType.APPLICATION_JSON)
                                .content(
                                        """
                                        {"accountPublicId":"%s",
                                         "instrumentId":"%s",
                                         "side":"BUY",
                                         "quantity":"0.001",
                                         "price":"1",
                                         "mode":"LIVE"}
                                        """
                                                .formatted(accountId, CRYPTO_INSTRUMENT_ID)))
                .andExpect(status().isBadRequest());
    }

    @Test
    void createOrder_liveWithActiveConnection_returns201() throws Exception {
        String token = loginAccessToken();
        String accountId = createCryptoAccount(token);
        String connectionId = createActiveBinanceConnection(token);

        mockMvc.perform(
                        post("/api/v1/paper/orders")
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                                .contentType(MediaType.APPLICATION_JSON)
                                .content(
                                        """
                                        {"accountPublicId":"%s",
                                         "instrumentId":"%s",
                                         "side":"BUY",
                                         "quantity":"0.001",
                                         "price":"1",
                                         "mode":"LIVE",
                                         "connectionPublicId":"%s"}
                                        """
                                                .formatted(
                                                        accountId,
                                                        CRYPTO_INSTRUMENT_ID,
                                                        connectionId)))
                .andExpect(status().isCreated())
                .andExpect(jsonPath("$.status").value("NEW"))
                .andExpect(jsonPath("$.mode").value("LIVE"))
                .andExpect(jsonPath("$.connectionPublicId").value(connectionId))
                .andExpect(jsonPath("$.venueOrderId").value(nullValue()));
    }

    @Test
    void createOrder_liveWithActiveOkxConnection_returns201() throws Exception {
        String token = loginAccessToken();
        String accountId = createCryptoAccount(token);
        String connectionId = createActiveOkxConnection(token);

        mockMvc.perform(
                        post("/api/v1/paper/orders")
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                                .contentType(MediaType.APPLICATION_JSON)
                                .content(
                                        """
                                        {"accountPublicId":"%s",
                                         "instrumentId":"%s",
                                         "side":"BUY",
                                         "quantity":"0.001",
                                         "price":"1",
                                         "mode":"LIVE",
                                         "connectionPublicId":"%s"}
                                        """
                                                .formatted(
                                                        accountId,
                                                        CRYPTO_INSTRUMENT_ID,
                                                        connectionId)))
                .andExpect(status().isCreated())
                .andExpect(jsonPath("$.status").value("NEW"))
                .andExpect(jsonPath("$.mode").value("LIVE"))
                .andExpect(jsonPath("$.connectionPublicId").value(connectionId));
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

    private String createCryptoAccount(String token) throws Exception {
        MvcResult result =
                mockMvc.perform(
                                post("/api/v1/paper/accounts")
                                        .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                                        .contentType(MediaType.APPLICATION_JSON)
                                        .content(
                                                """
                                                {"assetClass":"CRYPTO","cash":"10000"}
                                                """))
                        .andExpect(status().isCreated())
                        .andReturn();
        return jsonField(result, "publicId");
    }

    private String createActiveBinanceConnection(String token) throws Exception {
        MvcResult created =
                mockMvc.perform(
                                post("/api/v1/exchange/connections")
                                        .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                                        .contentType(MediaType.APPLICATION_JSON)
                                        .content(
                                                """
                                                {"venue":"BINANCE","network":"TESTNET","label":"paper-live",
                                                 "permissions":"SPOT_TRADE",
                                                 "apiKey":"tp-test-key-%s","apiSecret":"tp-test-secret"}
                                                """
                                                        .formatted(System.nanoTime())))
                        .andExpect(status().isCreated())
                        .andReturn();
        String publicId = jsonField(created, "publicId");
        mockMvc.perform(
                        post("/api/v1/exchange/connections/" + publicId + "/verify")
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + token))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.status").value("ACTIVE"));
        return publicId;
    }

    private String createActiveOkxConnection(String token) throws Exception {
        MvcResult created =
                mockMvc.perform(
                                post("/api/v1/exchange/connections")
                                        .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                                        .contentType(MediaType.APPLICATION_JSON)
                                        .content(
                                                """
                                                {"venue":"OKX_DEMO","network":"TESTNET","label":"paper-okx",
                                                 "permissions":"SPOT_TRADE",
                                                 "apiKey":"tp-test-key-%s","apiSecret":"tp-test-secret",
                                                 "passphrase":"tp-test-pass"}
                                                """
                                                        .formatted(System.nanoTime())))
                        .andExpect(status().isCreated())
                        .andReturn();
        String publicId = jsonField(created, "publicId");
        mockMvc.perform(
                        post("/api/v1/exchange/connections/" + publicId + "/verify")
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + token))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.status").value("ACTIVE"));
        return publicId;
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
