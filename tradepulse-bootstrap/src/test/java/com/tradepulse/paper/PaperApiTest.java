package com.tradepulse.paper;

import static org.assertj.core.api.Assertions.assertThat;
import static org.hamcrest.Matchers.containsString;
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
import java.time.LocalTime;
import java.time.ZoneOffset;
import java.time.format.DateTimeFormatter;
import java.time.temporal.ChronoUnit;
import java.util.UUID;

import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.boot.webmvc.test.autoconfigure.AutoConfigureMockMvc;
import org.springframework.data.domain.PageRequest;
import org.springframework.http.HttpHeaders;
import org.springframework.http.MediaType;
import org.springframework.test.context.bean.override.mockito.MockitoBean;
import org.springframework.test.web.servlet.MockMvc;
import org.springframework.test.web.servlet.MvcResult;

import com.tradepulse.exchange.okx.OkxVerifyClient;
import com.tradepulse.marketdata.domain.AssetClass;
import com.tradepulse.marketdata.domain.Instrument;
import com.tradepulse.marketdata.repo.InstrumentRepository;
import com.tradepulse.paper.domain.Account;
import com.tradepulse.paper.domain.Position;
import com.tradepulse.paper.repo.AccountRepository;
import com.tradepulse.paper.repo.OrderRepository;
import com.tradepulse.paper.repo.PositionRepository;
import com.tradepulse.position.repo.RiskSnapshotRepository;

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

    @Autowired
    private OrderRepository orderRepository;

    @Autowired
    private com.tradepulse.position.repo.RiskStateRepository riskStateRepository;

    @Autowired
    private RiskSnapshotRepository riskSnapshotRepository;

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

    /** 熔断后开仓被拦（422、不产生订单）、减仓放行，RESET 后恢复下单（设计 §6）。 */
    @Test
    void killSwitch_blocksBuy_allowsReducingSell_resetRestores() throws Exception {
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
                        post("/api/v1/risk/kill-switch")
                                .param("accountPublicId", accountId)
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                                .contentType(MediaType.APPLICATION_JSON)
                                .content(
                                        """
                                        {"action":"TRIGGER","reason":"风控演练"}
                                        """))
                .andExpect(status().isOk());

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
                .andExpect(status().isUnprocessableEntity())
                .andExpect(jsonPath("$.message").value("账户已熔断：风控演练，只允许减仓"));
        assertThat(orderRepository.findByAccountIdOrderByCreatedAtDesc(internalId)).isEmpty();

        mockMvc.perform(
                        post("/api/v1/paper/orders")
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                                .contentType(MediaType.APPLICATION_JSON)
                                .content(
                                        """
                                        {"accountPublicId":"%s",
                                         "instrumentId":"%s",
                                         "side":"SELL",
                                         "quantity":"60",
                                         "price":"10.5"}
                                        """
                                                .formatted(accountId, INSTRUMENT_ID)))
                .andExpect(status().isCreated())
                .andExpect(jsonPath("$.side").value("SELL"));

        mockMvc.perform(
                        post("/api/v1/risk/kill-switch")
                                .param("accountPublicId", accountId)
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                                .contentType(MediaType.APPLICATION_JSON)
                                .content(
                                        """
                                        {"action":"RESET"}
                                        """))
                .andExpect(status().isOk());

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
                .andExpect(jsonPath("$.status").value("NEW"));
    }

    /** 冷静期内禁止开新仓，减仓仍放行（设计 §6）。 */
    @Test
    void cooldown_blocksBuy_allowsReducingSell() throws Exception {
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
        // 直接落库构造「未熔断、冷静期中」的状态（也可经 kill-switch 的 COOLDOWN 动作设置，见
        // killSwitchCooldownAction 用例；这里直接落库以覆盖「无 kill 记录、只有冷静期」的形态）
        com.tradepulse.position.domain.RiskState cooldown =
                com.tradepulse.position.domain.RiskState.initial(internalId);
        cooldown.setCooldownUntil(Instant.now().plusSeconds(3600));
        cooldown.setUpdatedAt(Instant.now());
        riskStateRepository.save(cooldown);
        // Postgres TIMESTAMPTZ 会把纳秒截断为微秒，期望值以落库后的读回值为准
        java.time.Instant persistedCooldownUntil =
                riskStateRepository.findById(internalId).orElseThrow().getCooldownUntil();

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
                .andExpect(status().isUnprocessableEntity())
                .andExpect(jsonPath("$.message").value(
                        "账户处于冷静期至 " + persistedCooldownUntil + "，禁止开新仓"));

        mockMvc.perform(
                        post("/api/v1/paper/orders")
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                                .contentType(MediaType.APPLICATION_JSON)
                                .content(
                                        """
                                        {"accountPublicId":"%s",
                                         "instrumentId":"%s",
                                         "side":"SELL",
                                         "quantity":"60",
                                         "price":"10.5"}
                                        """
                                                .formatted(accountId, INSTRUMENT_ID)))
                .andExpect(status().isCreated())
                .andExpect(jsonPath("$.side").value("SELL"));
    }

    /** 连亏限额自动触发：两笔亏损的往返成交后，BUY 被 CONSECUTIVE_LOSSES 拦截并自动写入冷静期；RESET 后放行。 */
    @Test
    void consecutiveLosses_autoCooldown_blocksBuy_resetRestores() throws Exception {
        String token = loginAccessToken();
        String accountId = createAccount(token);
        Long internalId = internalAccountId(accountId);
        // createdAt 放在昨天（不影响「今日已下单」计数），updatedAt 为成交时刻（Python 落库成交时更新）
        Instant createdAt = Instant.now().minusSeconds(24 * 3600);
        Instant filledAt = Instant.now().minusSeconds(60);
        orderRepository.save(filledOrder(internalId, "BUY", "1", "10", "cl-1-" + UUID.randomUUID(), createdAt, filledAt.minusSeconds(30)));
        orderRepository.save(filledOrder(internalId, "SELL", "1", "9", "cl-2-" + UUID.randomUUID(), createdAt, filledAt));
        orderRepository.save(filledOrder(internalId, "BUY", "1", "10", "cl-3-" + UUID.randomUUID(), createdAt, filledAt.minusSeconds(20)));
        orderRepository.save(filledOrder(internalId, "SELL", "1", "9", "cl-4-" + UUID.randomUUID(), createdAt, filledAt.minusSeconds(10)));

        // 第一次 BUY：连亏 2 笔达到 LOW 上限 → 自动冷静期 + CONSECUTIVE_LOSSES 拦截
        mockMvc.perform(
                        post("/api/v1/paper/orders")
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                                .contentType(MediaType.APPLICATION_JSON)
                                .content(orderBody(accountId)))
                .andExpect(status().isUnprocessableEntity())
                .andExpect(jsonPath("$.message", containsString("CONSECUTIVE_LOSSES")))
                .andExpect(jsonPath("$.message", containsString("已触发冷静期至")));
        assertThat(riskStateRepository.findById(internalId).orElseThrow().getCooldownUntil())
                .isNotNull();

        // 清空状态列后再 BUY：检测器重新触发冷静期并再次拦截（不是只靠状态列）
        com.tradepulse.position.domain.RiskState state =
                riskStateRepository.findById(internalId).orElseThrow();
        state.setCooldownUntil(null);
        riskStateRepository.save(state);
        mockMvc.perform(
                        post("/api/v1/paper/orders")
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                                .contentType(MediaType.APPLICATION_JSON)
                                .content(orderBody(accountId)))
                .andExpect(status().isUnprocessableEntity())
                .andExpect(jsonPath("$.message", containsString("CONSECUTIVE_LOSSES")));
        assertThat(riskStateRepository.findById(internalId).orElseThrow().getCooldownUntil())
                .isNotNull();

        // RESET（确认恢复）：清状态并对齐跟踪水位 → 放行
        mockMvc.perform(
                        post("/api/v1/risk/kill-switch")
                                .param("accountPublicId", accountId)
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                                .contentType(MediaType.APPLICATION_JSON)
                                .content("""
                                        {"action":"RESET"}
                                        """))
                .andExpect(status().isOk());
        mockMvc.perform(
                        post("/api/v1/paper/orders")
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                                .contentType(MediaType.APPLICATION_JSON)
                                .content(orderBody(accountId)))
                .andExpect(status().isCreated())
                .andExpect(jsonPath("$.status").value("NEW"));
    }

    /** kill-switch 新增 COOLDOWN：人工冷静期内 BUY 被拦、减仓放行；minutes 非法 → 400；RESET 恢复。 */
    @Test
    void killSwitchCooldownAction_blocksBuy_allowsReducingSell_andValidatesMinutes() throws Exception {
        String token = loginAccessToken();
        String accountId = createAccount(token);
        Long internalId = internalAccountId(accountId);
        // 持仓与 BUY 规模控制在分仓卫星额度内，保证 RESET 后的开仓不会被 POSITION_CAP 拦截
        positionRepository.save(
                new Position(internalId, INSTRUMENT_ID, new BigDecimal("50"), new BigDecimal("10.5"), null));
        String buyBody = """
                {"accountPublicId":"%s",
                 "instrumentId":"%s",
                 "side":"BUY",
                 "quantity":"50",
                 "price":"10.5"}
                """
                .formatted(accountId, INSTRUMENT_ID);

        mockMvc.perform(
                        post("/api/v1/risk/kill-switch")
                                .param("accountPublicId", accountId)
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                                .contentType(MediaType.APPLICATION_JSON)
                                .content("""
                                        {"action":"COOLDOWN","minutes":60,"reason":"人工冷静期演练"}
                                        """))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.killed").value(false))
                .andExpect(jsonPath("$.cooldownUntil").isNotEmpty());
        // Postgres TIMESTAMPTZ 微秒截断：期望值以落库后的读回值为准
        java.time.Instant persistedUntil =
                riskStateRepository.findById(internalId).orElseThrow().getCooldownUntil();

        mockMvc.perform(
                        post("/api/v1/paper/orders")
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                                .contentType(MediaType.APPLICATION_JSON)
                                .content(buyBody))
                .andExpect(status().isUnprocessableEntity())
                .andExpect(jsonPath("$.message").value(
                        "账户处于冷静期至 " + persistedUntil + "，禁止开新仓"));

        // 减仓放行
        mockMvc.perform(
                        post("/api/v1/paper/orders")
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                                .contentType(MediaType.APPLICATION_JSON)
                                .content(
                                        """
                                        {"accountPublicId":"%s",
                                         "instrumentId":"%s",
                                         "side":"SELL",
                                         "quantity":"30",
                                         "price":"10.5"}
                                        """
                                                .formatted(accountId, INSTRUMENT_ID)))
                .andExpect(status().isCreated())
                .andExpect(jsonPath("$.side").value("SELL"));

        // minutes 非法 → 400
        mockMvc.perform(
                        post("/api/v1/risk/kill-switch")
                                .param("accountPublicId", accountId)
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                                .contentType(MediaType.APPLICATION_JSON)
                                .content("""
                                        {"action":"COOLDOWN","minutes":0}
                                        """))
                .andExpect(status().isBadRequest())
                .andExpect(jsonPath("$.code").value("VALIDATION_ERROR"))
                .andExpect(jsonPath("$.message", containsString("minutes")));
        mockMvc.perform(
                        post("/api/v1/risk/kill-switch")
                                .param("accountPublicId", accountId)
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                                .contentType(MediaType.APPLICATION_JSON)
                                .content("""
                                        {"action":"COOLDOWN","minutes":10081}
                                        """))
                .andExpect(status().isBadRequest())
                .andExpect(jsonPath("$.code").value("VALIDATION_ERROR"));

        // RESET 恢复
        mockMvc.perform(
                        post("/api/v1/risk/kill-switch")
                                .param("accountPublicId", accountId)
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                                .contentType(MediaType.APPLICATION_JSON)
                                .content("""
                                        {"action":"RESET"}
                                        """))
                .andExpect(status().isOk());
        mockMvc.perform(
                        post("/api/v1/paper/orders")
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                                .contentType(MediaType.APPLICATION_JSON)
                                .content(buyBody))
                .andExpect(status().isCreated())
                .andExpect(jsonPath("$.status").value("NEW"));
    }

    /** 直接开仓超过单笔名义上限 → 422、不产生订单，且拒绝快照仍落库（独立事务留痕）。 */
    @Test
    void createOrder_openingExceedingExposureLimit_rejectedWithFailureSnapshot() throws Exception {
        String token = loginAccessToken();
        String accountId = createAccount(token);
        Long internalId = internalAccountId(accountId);
        long snapshotsBefore = riskSnapshotRepository.countByAccountId(internalId);
        // 账户级覆盖：单笔名义上限 LOW 0.05 → BUY 100×10.5 = 0.105x 被拒
        updateAccountLimit(token, accountId, "maxOrderNotionalMultiple", "0.05", "0.1", "0.2");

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
                .andExpect(status().isUnprocessableEntity())
                .andExpect(jsonPath("$.code").value("RISK_LIMIT_BREACH"))
                .andExpect(jsonPath("$.message").value(containsString("EXPOSURE_LIMIT")));

        assertThat(orderRepository.findByAccountIdOrderByCreatedAtDesc(internalId)).isEmpty();
        assertThat(riskSnapshotRepository.countByAccountId(internalId)).isEqualTo(snapshotsBefore + 1);
        var latest = riskSnapshotRepository
                .findByAccountIdOrderByCreatedAtDesc(internalId, PageRequest.of(0, 1))
                .get(0);
        assertThat(latest.getPayload())
                // jsonb 落库后会把 payload 规范化为「"key": value」并重排键序，按规范化形式断言
                .contains("\"allowed\": false")
                .contains("\"source\": \"DIRECT\"");
    }

    /** 限额内的直接开仓单放行（与 precheck 共用同一检查实现，通过即下单）。 */
    @Test
    void createOrder_openingWithinLimits_returns201() throws Exception {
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
                .andExpect(jsonPath("$.status").value("NEW"));
    }

    /** 减仓 SELL 放行：同等规模的 BUY 会被 EXPOSURE_LIMIT 拒绝。 */
    @Test
    void createOrder_reducingSellAllowed_whileEqualBuyRejected() throws Exception {
        String token = loginAccessToken();
        String accountId = createAccount(token);
        Long internalId = internalAccountId(accountId);
        positionRepository.save(
                new Position(internalId, INSTRUMENT_ID, new BigDecimal("100"), new BigDecimal("10.5"), null));
        updateAccountLimit(token, accountId, "maxOrderNotionalMultiple", "0.05", "0.1", "0.2");

        // 同规模 BUY（630 名义，0.057x > 0.05x）被拒
        mockMvc.perform(
                        post("/api/v1/paper/orders")
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                                .contentType(MediaType.APPLICATION_JSON)
                                .content(
                                        """
                                        {"accountPublicId":"%s",
                                         "instrumentId":"%s",
                                         "side":"BUY",
                                         "quantity":"60",
                                         "price":"10.5"}
                                        """
                                                .formatted(accountId, INSTRUMENT_ID)))
                .andExpect(status().isUnprocessableEntity())
                .andExpect(jsonPath("$.message").value(containsString("EXPOSURE_LIMIT")));

        // 减仓 SELL：不跑限额检查，直接放行
        mockMvc.perform(
                        post("/api/v1/paper/orders")
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                                .contentType(MediaType.APPLICATION_JSON)
                                .content(
                                        """
                                        {"accountPublicId":"%s",
                                         "instrumentId":"%s",
                                         "side":"SELL",
                                         "quantity":"60",
                                         "price":"10.5"}
                                        """
                                                .formatted(accountId, INSTRUMENT_ID)))
                .andExpect(status().isCreated())
                .andExpect(jsonPath("$.side").value("SELL"));
    }

    /** 权益不为正（现金置 0）：直接开仓 422 明确拒绝、不产生订单（防止除零 500 与负占比失真）。 */
    @Test
    void createOrder_zeroEquityAccount_rejectedWithoutOrder() throws Exception {
        String token = loginAccessToken();
        String accountId = createAccount(token);
        Long internalId = internalAccountId(accountId);
        Account account = accountRepository.findByPublicId(UUID.fromString(accountId)).orElseThrow();
        account.setCash(BigDecimal.ZERO);
        accountRepository.save(account);

        mockMvc.perform(
                        post("/api/v1/paper/orders")
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                                .contentType(MediaType.APPLICATION_JSON)
                                .content(
                                        """
                                        {"accountPublicId":"%s",
                                         "instrumentId":"%s",
                                         "side":"BUY",
                                         "quantity":"1",
                                         "price":"10.5"}
                                        """
                                                .formatted(accountId, INSTRUMENT_ID)))
                .andExpect(status().isUnprocessableEntity())
                .andExpect(jsonPath("$.message").value("账户权益不为正，禁止开仓"));

        assertThat(orderRepository.findByAccountIdOrderByCreatedAtDesc(internalId)).isEmpty();
    }

    /** 当日笔数上限：第一单放行、第二单被 ORDERS_PER_DAY 拒绝且不产生订单。 */
    @Test
    void createOrder_ordersPerDayLimit_blocksSecondOrder() throws Exception {
        String token = loginAccessToken();
        String accountId = createAccount(token);
        Long internalId = internalAccountId(accountId);
        updateAccountLimit(token, accountId, "maxOrdersPerDay", "1", "1", "1");

        mockMvc.perform(
                        post("/api/v1/paper/orders")
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                                .contentType(MediaType.APPLICATION_JSON)
                                .content(
                                        """
                                        {"accountPublicId":"%s",
                                         "instrumentId":"%s",
                                         "side":"BUY",
                                         "quantity":"1",
                                         "price":"10.5",
                                         "clientOrderId":"%s"}
                                        """
                                                .formatted(accountId, INSTRUMENT_ID, UUID.randomUUID())))
                .andExpect(status().isCreated());

        mockMvc.perform(
                        post("/api/v1/paper/orders")
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                                .contentType(MediaType.APPLICATION_JSON)
                                .content(
                                        """
                                        {"accountPublicId":"%s",
                                         "instrumentId":"%s",
                                         "side":"BUY",
                                         "quantity":"2",
                                         "price":"10.5",
                                         "clientOrderId":"%s"}
                                        """
                                                .formatted(accountId, INSTRUMENT_ID, UUID.randomUUID())))
                .andExpect(status().isUnprocessableEntity())
                .andExpect(jsonPath("$.message").value(containsString("ORDERS_PER_DAY")));

        assertThat(orderRepository.findByAccountIdOrderByCreatedAtDesc(internalId)).hasSize(1);
    }

    /** 流动性闸门：当前 UTC 时刻不在交易时段 → 422 且 message 含 LIQUIDITY_GATE；用完恢复配置。 */
    @Test
    void createOrder_liquidityGateClosed_blocksOpeningAndRestores() throws Exception {
        String token = loginAccessToken();
        String accountId = createAccount(token);
        Long internalId = internalAccountId(accountId);
        String window = tradingWindowOutsideNow();
        try {
            mockMvc.perform(
                            put("/api/v1/risk/gates/" + INSTRUMENT_ID)
                                    .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                                    .contentType(MediaType.APPLICATION_JSON)
                                    .content(
                                            "{\"tradingWindows\":\"%s\",\"liquidityEnforced\":false}"
                                                    .formatted(window)))
                    .andExpect(status().isOk());

            mockMvc.perform(
                            post("/api/v1/paper/orders")
                                    .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                                    .contentType(MediaType.APPLICATION_JSON)
                                    .content(
                                            """
                                            {"accountPublicId":"%s",
                                             "instrumentId":"%s",
                                             "side":"BUY",
                                             "quantity":"1",
                                             "price":"10.5"}
                                            """
                                                    .formatted(accountId, INSTRUMENT_ID)))
                    .andExpect(status().isUnprocessableEntity())
                    .andExpect(jsonPath("$.message").value(containsString("LIQUIDITY_GATE")));

            assertThat(orderRepository.findByAccountIdOrderByCreatedAtDesc(internalId)).isEmpty();
        } finally {
            // 恢复配置，避免影响同库其他用例（清空时段窗口即全天放行）
            mockMvc.perform(
                            put("/api/v1/risk/gates/" + INSTRUMENT_ID)
                                    .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                                    .contentType(MediaType.APPLICATION_JSON)
                                    .content("{\"tradingWindows\":null,\"liquidityEnforced\":false}"))
                    .andExpect(status().isOk());
        }
    }

    /** 当前 UTC 时刻 +2h 至 +3h 的窗口（保证不含现在）。 */
    private static String tradingWindowOutsideNow() {
        DateTimeFormatter format = DateTimeFormatter.ofPattern("HH:mm");
        LocalTime start = LocalTime.now(ZoneOffset.UTC).plusHours(2).truncatedTo(ChronoUnit.MINUTES);
        return start.format(format) + "-" + start.plusHours(1).format(format);
    }

    private Long internalAccountId(String accountPublicId) {
        return accountRepository
                .findByPublicId(UUID.fromString(accountPublicId))
                .orElseThrow()
                .getId();
    }

    private static String orderBody(String accountId) {
        return """
                {"accountPublicId":"%s",
                 "instrumentId":"%s",
                 "side":"BUY",
                 "quantity":"100",
                 "price":"10.5"}
                """
                .formatted(accountId, INSTRUMENT_ID);
    }

    /** 直接落库的 FILLED 订单：updatedAt 为成交时刻（与 Python 执行引擎落库行为一致）。 */
    private static com.tradepulse.paper.domain.Order filledOrder(
            Long accountId, String side, String qty, String price, String clientOrderId,
            Instant createdAt, Instant filledAt) {
        return new com.tradepulse.paper.domain.Order(
                UUID.randomUUID(),
                accountId,
                INSTRUMENT_ID,
                side,
                new BigDecimal(qty),
                new BigDecimal(price),
                "FILLED",
                "PAPER",
                clientOrderId,
                createdAt,
                filledAt);
    }

    /** 通过 PUT /api/v1/risk/limits 给账户（ACCOUNT scope）写一个限额覆盖。 */
    private void updateAccountLimit(
            String token, String accountId, String key, String low, String medium, String high)
            throws Exception {
        mockMvc.perform(
                        put("/api/v1/risk/limits")
                                .param("accountPublicId", accountId)
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                                .contentType(MediaType.APPLICATION_JSON)
                                .content(
                                        """
                                        {"scope":"ACCOUNT","limits":{"%s":{"low":"%s","medium":"%s","high":"%s","action":"REJECT"}}}
                                        """
                                                .formatted(key, low, medium, high)))
                .andExpect(status().isOk());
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
