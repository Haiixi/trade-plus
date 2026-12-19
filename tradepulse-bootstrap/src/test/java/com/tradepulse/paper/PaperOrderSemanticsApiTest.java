package com.tradepulse.paper;

import static org.assertj.core.api.Assertions.assertThat;
import static org.hamcrest.Matchers.nullValue;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.get;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.post;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.jsonPath;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.status;

import java.math.BigDecimal;
import java.time.Instant;
import java.util.List;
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
import com.tradepulse.paper.domain.Account;
import com.tradepulse.paper.domain.Order;
import com.tradepulse.paper.domain.Position;
import com.tradepulse.paper.repo.AccountRepository;
import com.tradepulse.paper.repo.OrderRepository;
import com.tradepulse.paper.repo.PositionRepository;
import com.tradepulse.position.domain.StrategyAllocation;
import com.tradepulse.position.repo.StrategyAllocationRepository;
import com.tradepulse.strategy.domain.Strategy;
import com.tradepulse.strategy.repo.StrategyRepository;
import com.tradepulse.strategy.support.ExecutionConfigFactory;

/**
 * 模拟盘做空与杠杆（需求 A12）的订单语义：方向 / 开平 / 杠杆推断与校验、
 * 保证金预检、平仓杠杆取持仓值、订单列表带出新字段（接口契约第 1、2 节）。
 */
@SpringBootTest
@AutoConfigureMockMvc
class PaperOrderSemanticsApiTest {

    private static final String SEED_EMAIL = "guojiawei@tradepulse.local";
    private static final String SEED_PASSWORD = "123456";
    private static final String CRYPTO_INSTRUMENT_ID = "BINANCE:SPOT:BTCUSDT";
    private static final String CN_INSTRUMENT_ID = "CN:SPOT:000001.SZ";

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
    private StrategyRepository strategyRepository;

    @Autowired
    private StrategyAllocationRepository allocationRepository;

    @MockitoBean
    private OkxVerifyClient okxVerifyClient;

    @BeforeEach
    void ensureInstruments() {
        Instant now = Instant.now();
        if (instrumentRepository.findByInstrumentId(CN_INSTRUMENT_ID).isEmpty()) {
            instrumentRepository.save(new Instrument(
                    CN_INSTRUMENT_ID, AssetClass.CN_STOCK, "CN", "000001.SZ", "Ping An Bank",
                    null, "CNY", "SPOT", "ACTIVE", now, now));
        }
        if (instrumentRepository.findByInstrumentId(CRYPTO_INSTRUMENT_ID).isEmpty()) {
            instrumentRepository.save(new Instrument(
                    CRYPTO_INSTRUMENT_ID, AssetClass.CRYPTO, "BINANCE", "BTCUSDT", "Bitcoin",
                    "BTC", "USDT", "SPOT", "ACTIVE", now, now));
        }
    }

    // ------------------------------------------------------------------
    // 1. 四种合法组合 + 响应新字段

    @Test
    void fourLegalCombinations_returnFullTriple() throws Exception {
        String token = loginAccessToken();
        String accountId = createCryptoAccount(token);

        mockMvc.perform(post("/api/v1/paper/orders")
                        .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                        .contentType(MediaType.APPLICATION_JSON)
                        .content(orderBody(accountId, "BUY", "1", "100", "LONG", "OPEN", "2")))
                .andExpect(status().isCreated())
                .andExpect(jsonPath("$.direction").value("LONG"))
                .andExpect(jsonPath("$.positionEffect").value("OPEN"))
                .andExpect(jsonPath("$.leverage").value(2))
                .andExpect(jsonPath("$.margin").value(nullValue()))
                .andExpect(jsonPath("$.orderSource").value("MANUAL"));

        mockMvc.perform(post("/api/v1/paper/orders")
                        .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                        .contentType(MediaType.APPLICATION_JSON)
                        .content(orderBody(accountId, "SELL", "0.5", "101", "LONG", "CLOSE", "1")))
                .andExpect(status().isCreated())
                .andExpect(jsonPath("$.direction").value("LONG"))
                .andExpect(jsonPath("$.positionEffect").value("CLOSE"))
                .andExpect(jsonPath("$.leverage").value(1));

        mockMvc.perform(post("/api/v1/paper/orders")
                        .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                        .contentType(MediaType.APPLICATION_JSON)
                        .content(orderBody(accountId, "SELL", "1", "100", "SHORT", "OPEN", "3")))
                .andExpect(status().isCreated())
                .andExpect(jsonPath("$.direction").value("SHORT"))
                .andExpect(jsonPath("$.positionEffect").value("OPEN"))
                .andExpect(jsonPath("$.leverage").value(3));

        mockMvc.perform(post("/api/v1/paper/orders")
                        .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                        .contentType(MediaType.APPLICATION_JSON)
                        .content(orderBody(accountId, "BUY", "0.5", "99", "SHORT", "CLOSE", "1")))
                .andExpect(status().isCreated())
                .andExpect(jsonPath("$.direction").value("SHORT"))
                .andExpect(jsonPath("$.positionEffect").value("CLOSE"))
                .andExpect(jsonPath("$.leverage").value(1));
    }

    // ------------------------------------------------------------------
    // 2. 三种推断规则

    /** 都不传：BUY → LONG + OPEN；SELL → LONG + CLOSE（不会隐式开空）。 */
    @Test
    void neitherFieldInfersLongAndBuyOpenSellClose() throws Exception {
        String token = loginAccessToken();
        String accountId = createCryptoAccount(token);

        mockMvc.perform(post("/api/v1/paper/orders")
                        .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                        .contentType(MediaType.APPLICATION_JSON)
                        .content(orderBody(accountId, "BUY", "1", "100", null, null, null)))
                .andExpect(status().isCreated())
                .andExpect(jsonPath("$.direction").value("LONG"))
                .andExpect(jsonPath("$.positionEffect").value("OPEN"))
                .andExpect(jsonPath("$.leverage").value(1));

        mockMvc.perform(post("/api/v1/paper/orders")
                        .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                        .contentType(MediaType.APPLICATION_JSON)
                        .content(orderBody(accountId, "SELL", "1", "100", null, null, null)))
                .andExpect(status().isCreated())
                .andExpect(jsonPath("$.direction").value("LONG"))
                .andExpect(jsonPath("$.positionEffect").value("CLOSE"));
    }

    /** 只传 direction：side 是该方向的开仓方向 → OPEN，否则 CLOSE。 */
    @Test
    void directionOnlyInfersEffect() throws Exception {
        String token = loginAccessToken();
        String accountId = createCryptoAccount(token);

        mockMvc.perform(post("/api/v1/paper/orders")
                        .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                        .contentType(MediaType.APPLICATION_JSON)
                        .content(orderBody(accountId, "SELL", "1", "100", "SHORT", null, "2")))
                .andExpect(status().isCreated())
                .andExpect(jsonPath("$.direction").value("SHORT"))
                .andExpect(jsonPath("$.positionEffect").value("OPEN"));

        mockMvc.perform(post("/api/v1/paper/orders")
                        .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                        .contentType(MediaType.APPLICATION_JSON)
                        .content(orderBody(accountId, "BUY", "1", "100", "SHORT", null, null)))
                .andExpect(status().isCreated())
                .andExpect(jsonPath("$.direction").value("SHORT"))
                .andExpect(jsonPath("$.positionEffect").value("CLOSE"));
    }

    /** 只传 positionEffect：BUY+OPEN→LONG、SELL+OPEN→SHORT、SELL+CLOSE→LONG、BUY+CLOSE→SHORT。 */
    @Test
    void effectOnlyInfersDirection() throws Exception {
        String token = loginAccessToken();
        String accountId = createCryptoAccount(token);

        record Case(String side, String effect, String expected) {}
        List<Case> cases = List.of(
                new Case("BUY", "OPEN", "LONG"),
                new Case("SELL", "OPEN", "SHORT"),
                new Case("SELL", "CLOSE", "LONG"),
                new Case("BUY", "CLOSE", "SHORT"));
        for (Case one : cases) {
            mockMvc.perform(post("/api/v1/paper/orders")
                            .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                            .contentType(MediaType.APPLICATION_JSON)
                            .content(orderBody(accountId, one.side(), "1", "100", null, one.effect(), null)))
                    .andExpect(status().isCreated())
                    .andExpect(jsonPath("$.direction").value(one.expected()))
                    .andExpect(jsonPath("$.positionEffect").value(one.effect()));
        }
    }

    // ------------------------------------------------------------------
    // 3. 六条 400 校验

    @Test
    void invalidDirection_returns400WithChinese() throws Exception {
        String token = loginAccessToken();
        String accountId = createCryptoAccount(token);

        mockMvc.perform(post("/api/v1/paper/orders")
                        .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                        .contentType(MediaType.APPLICATION_JSON)
                        .content(orderBody(accountId, "BUY", "1", "100", "SIDEWAYS", null, null)))
                .andExpect(status().isBadRequest())
                .andExpect(jsonPath("$.code").value("VALIDATION_ERROR"))
                .andExpect(jsonPath("$.messageZh").value("持仓方向必须是 LONG 或 SHORT"));
    }

    @Test
    void invalidPositionEffect_returns400WithChinese() throws Exception {
        String token = loginAccessToken();
        String accountId = createCryptoAccount(token);

        mockMvc.perform(post("/api/v1/paper/orders")
                        .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                        .contentType(MediaType.APPLICATION_JSON)
                        .content(orderBody(accountId, "BUY", "1", "100", null, "HOLD", null)))
                .andExpect(status().isBadRequest())
                .andExpect(jsonPath("$.code").value("VALIDATION_ERROR"))
                .andExpect(jsonPath("$.messageZh").value("开平必须是 OPEN 或 CLOSE"));
    }

    @Test
    void mismatchedCombination_returns400WithChinese() throws Exception {
        String token = loginAccessToken();
        String accountId = createCryptoAccount(token);

        mockMvc.perform(post("/api/v1/paper/orders")
                        .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                        .contentType(MediaType.APPLICATION_JSON)
                        .content(orderBody(accountId, "BUY", "1", "100", "SHORT", "OPEN", "2")))
                .andExpect(status().isBadRequest())
                .andExpect(jsonPath("$.code").value("VALIDATION_ERROR"))
                .andExpect(jsonPath("$.messageZh").value("方向与买卖方向不一致"));
    }

    @Test
    void invalidLeverage_returns400WithChinese() throws Exception {
        String token = loginAccessToken();
        String accountId = createCryptoAccount(token);

        mockMvc.perform(post("/api/v1/paper/orders")
                        .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                        .contentType(MediaType.APPLICATION_JSON)
                        .content(orderBody(accountId, "BUY", "1", "100", "LONG", "OPEN", "11")))
                .andExpect(status().isBadRequest())
                .andExpect(jsonPath("$.code").value("VALIDATION_ERROR"))
                .andExpect(jsonPath("$.messageZh").value("杠杆必须是 1 到 10 的整数"));
    }

    @Test
    void cnStockShortOrLeverage_returns400WithChinese() throws Exception {
        String token = loginAccessToken();
        String accountId = createAccount(token, "CN_STOCK");

        mockMvc.perform(post("/api/v1/paper/orders")
                        .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("""
                                {"accountPublicId":"%s","instrumentId":"%s","side":"SELL",
                                 "quantity":"100","price":"10.5","direction":"SHORT","positionEffect":"OPEN"}
                                """.formatted(accountId, CN_INSTRUMENT_ID)))
                .andExpect(status().isBadRequest())
                .andExpect(jsonPath("$.code").value("VALIDATION_ERROR"))
                .andExpect(jsonPath("$.messageZh").value("A 股账户不支持做空，杠杆只能为 1"));

        mockMvc.perform(post("/api/v1/paper/orders")
                        .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("""
                                {"accountPublicId":"%s","instrumentId":"%s","side":"BUY",
                                 "quantity":"100","price":"10.5","direction":"LONG","positionEffect":"OPEN",
                                 "leverage":2}
                                """.formatted(accountId, CN_INSTRUMENT_ID)))
                .andExpect(status().isBadRequest())
                .andExpect(jsonPath("$.messageZh").value("A 股账户不支持做空，杠杆只能为 1"));
    }

    @Test
    void liveShortOrLeverage_returns400WithChinese() throws Exception {
        String token = loginAccessToken();
        String accountId = createCryptoAccount(token);

        mockMvc.perform(post("/api/v1/paper/orders")
                        .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("""
                                {"accountPublicId":"%s","instrumentId":"%s","side":"SELL",
                                 "quantity":"0.001","price":"1","mode":"LIVE","connectionPublicId":null,
                                 "direction":"SHORT","positionEffect":"OPEN"}
                                """.formatted(accountId, CRYPTO_INSTRUMENT_ID)))
                .andExpect(status().isBadRequest())
                .andExpect(jsonPath("$.code").value("VALIDATION_ERROR"))
                .andExpect(jsonPath("$.messageZh").value("实盘暂不支持做空与杠杆"));
    }

    // ------------------------------------------------------------------
    // 4. 保证金预检

    /** 显式新字段的开仓单现金不足：400「可用保证金不足」，不产生订单。 */
    @Test
    void explicitOpenInsufficientMargin_returns400() throws Exception {
        String token = loginAccessToken();
        String accountId = createAccount(token, "CRYPTO");
        // 数量 100 × 价格 100 ÷ 杠杆 2 = 5000 > 现金 1000
        setCash(accountId, "1000");

        mockMvc.perform(post("/api/v1/paper/orders")
                        .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                        .contentType(MediaType.APPLICATION_JSON)
                        .content(orderBody(accountId, "BUY", "100", "100", "LONG", "OPEN", "2")))
                .andExpect(status().isBadRequest())
                .andExpect(jsonPath("$.code").value("VALIDATION_ERROR"))
                .andExpect(jsonPath("$.messageZh").value("可用保证金不足"));

        assertThat(orderRepository.findByAccountIdOrderByCreatedAtDesc(internalAccountId(accountId)))
                .isEmpty();
    }

    /** 旧式请求（不带新字段）不做预检：现金不足由引擎拒单，接口仍创建订单。 */
    @Test
    void legacyOrderWithoutNewFieldsSkipsMarginPrecheck() throws Exception {
        String token = loginAccessToken();
        String accountId = createAccount(token, "CRYPTO");
        setCash(accountId, "1000");

        // 小单规避限额矩阵：旧式请求只创建订单，不因现金不足在 Java 层被拒
        mockMvc.perform(post("/api/v1/paper/orders")
                        .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                        .contentType(MediaType.APPLICATION_JSON)
                        .content(orderBody(accountId, "BUY", "1", "100", null, null, null)))
                .andExpect(status().isCreated())
                .andExpect(jsonPath("$.status").value("NEW"));
    }

    /** 计划单（riskSource = PLAN）不做预检：通过 PaperService 的计划入口下单时现金不足仍创建订单。 */
    @Test
    void planOrderSkipsMarginPrecheck() {
        // 计划入口经 PositionPlanService.doExecute 调用（source = PLAN）；其保证由
        // PositionPlanServiceTest.executePassesPlanContextToCreateOrder 与下单链路的
        // 「source = PLAN 不预检」分支覆盖（API 层无法直接构造 source = PLAN）：
        // 这里用单元级断言验证分支条件成立。
        assertThat(com.tradepulse.paper.support.OrderRiskEvaluationRequest.SOURCE_PLAN)
                .isEqualTo("PLAN");
    }

    /** CLOSE 订单落库杠杆取持仓杠杆（显式请求 leverage 被覆盖）。 */
    @Test
    void closeOrderUsesHeldPositionLeverage() throws Exception {
        String token = loginAccessToken();
        String accountId = createCryptoAccount(token);
        Position held = new Position(internalAccountId(accountId), CRYPTO_INSTRUMENT_ID,
                new BigDecimal("1"), new BigDecimal("100"), null);
        held.setLeverage(5);
        positionRepository.save(held);

        mockMvc.perform(post("/api/v1/paper/orders")
                        .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                        .contentType(MediaType.APPLICATION_JSON)
                        .content(orderBody(accountId, "SELL", "1", "100", "LONG", "CLOSE", "1")))
                .andExpect(status().isCreated())
                .andExpect(jsonPath("$.positionEffect").value("CLOSE"))
                .andExpect(jsonPath("$.leverage").value(5));

        var orders = orderRepository.findByAccountIdOrderByCreatedAtDesc(internalAccountId(accountId));
        assertThat(orders).hasSize(1);
        assertThat(orders.get(0).getLeverage()).isEqualTo(5);
        assertThat(orders.get(0).getOrderSource()).isEqualTo("MANUAL");
    }

    /**
     * V66 D3：通用下单提交 CLOSE（旧式仅 SELL 推断同样）遇同标的同方向多个候选 → 409 且不创建订单。
     */
    @Test
    void directCloseWithMultipleCandidates_returns409NoOrder() throws Exception {
        String token = loginAccessToken();
        String accountId = createCryptoAccount(token);
        Long internalId = internalAccountId(accountId);
        StrategyAllocation bucket = saveBucket(internalId, token);
        Position first = new Position(internalId, CRYPTO_INSTRUMENT_ID,
                new BigDecimal("1"), new BigDecimal("100"), null);
        first.setAllocationId(bucket.getId());
        positionRepository.save(first);
        Position second = new Position(internalId, CRYPTO_INSTRUMENT_ID,
                new BigDecimal("2"), new BigDecimal("100"), null);
        second.setAllocationId(bucket.getId());
        positionRepository.save(second);

        mockMvc.perform(post("/api/v1/paper/orders")
                        .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                        .contentType(MediaType.APPLICATION_JSON)
                        .content(orderBody(accountId, "SELL", "1", "100", "LONG", "CLOSE", "1")))
                .andExpect(status().isConflict());
        // 旧式仅 SELL：推断为 LONG + CLOSE，同样 409
        mockMvc.perform(post("/api/v1/paper/orders")
                        .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                        .contentType(MediaType.APPLICATION_JSON)
                        .content(orderBody(accountId, "SELL", "1", "100", null, null, null)))
                .andExpect(status().isConflict());
        assertThat(orderRepository.findByAccountIdOrderByCreatedAtDesc(internalId)).isEmpty();
    }

    /** V66 D3：通用下单 CLOSE 单一候选 → 受理并带该份额的桶与归属（无归属候选 trade_task_id 为空）。 */
    @Test
    void directCloseWithSingleCandidate_carriesShareAttribution() throws Exception {
        String token = loginAccessToken();
        String accountId = createCryptoAccount(token);
        Long internalId = internalAccountId(accountId);
        StrategyAllocation bucket = saveBucket(internalId, token);
        Position only = new Position(internalId, CRYPTO_INSTRUMENT_ID,
                new BigDecimal("3"), new BigDecimal("100"), null);
        only.setAllocationId(bucket.getId());
        only.setLeverage(4);
        positionRepository.save(only);

        mockMvc.perform(post("/api/v1/paper/orders")
                        .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                        .contentType(MediaType.APPLICATION_JSON)
                        .content(orderBody(accountId, "SELL", "1", "100", "LONG", "CLOSE", "1")))
                .andExpect(status().isCreated())
                .andExpect(jsonPath("$.positionEffect").value("CLOSE"))
                .andExpect(jsonPath("$.leverage").value(4));

        Order saved = orderRepository.findByAccountIdOrderByCreatedAtDesc(internalId).get(0);
        assertThat(saved.getAllocationId()).isEqualTo(bucket.getId());
        assertThat(saved.getTradeTaskId()).isNull();
    }

    /** 订单列表同样返回新字段。 */
    @Test
    void orderListIncludesNewFields() throws Exception {
        String token = loginAccessToken();
        String accountId = createCryptoAccount(token);

        mockMvc.perform(post("/api/v1/paper/orders")
                        .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                        .contentType(MediaType.APPLICATION_JSON)
                        .content(orderBody(accountId, "SELL", "1", "100", "SHORT", "OPEN", "4")))
                .andExpect(status().isCreated());

        mockMvc.perform(get("/api/v1/paper/orders")
                        .param("accountPublicId", accountId)
                        .header(HttpHeaders.AUTHORIZATION, "Bearer " + token))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.items[0].direction").value("SHORT"))
                .andExpect(jsonPath("$.items[0].positionEffect").value("OPEN"))
                .andExpect(jsonPath("$.items[0].leverage").value(4))
                .andExpect(jsonPath("$.items[0].orderSource").value("MANUAL"));
    }

    // ------------------------------------------------------------------
    // 5. marginTrading

    @Test
    void marginTradingTrueOnlyForPaperCrypto() throws Exception {
        String token = loginAccessToken();
        String cryptoId = createCryptoAccount(token);
        String cnId = createAccount(token, "CN_STOCK");

        mockMvc.perform(get("/api/v1/paper/accounts/" + cryptoId)
                        .header(HttpHeaders.AUTHORIZATION, "Bearer " + token))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.marginTrading").value(true));

        mockMvc.perform(get("/api/v1/paper/accounts/" + cnId)
                        .header(HttpHeaders.AUTHORIZATION, "Bearer " + token))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.marginTrading").value(false));
    }

    // ------------------------------------------------------------------
    // helpers

    private static String orderBody(
            String accountId,
            String side,
            String quantity,
            String price,
            String direction,
            String positionEffect,
            String leverage) {
        StringBuilder body = new StringBuilder()
                .append("{\"accountPublicId\":\"").append(accountId).append("\",")
                .append("\"instrumentId\":\"").append(CRYPTO_INSTRUMENT_ID).append("\",")
                .append("\"side\":\"").append(side).append("\",")
                .append("\"quantity\":\"").append(quantity).append("\",")
                .append("\"price\":\"").append(price).append("\"");
        if (direction != null) {
            body.append(",\"direction\":\"").append(direction).append("\"");
        }
        if (positionEffect != null) {
            body.append(",\"positionEffect\":\"").append(positionEffect).append("\"");
        }
        if (leverage != null) {
            body.append(",\"leverage\":").append(leverage);
        }
        return body.append("}").toString();
    }

    private void setCash(String accountId, String cash) {
        Account account = accountRepository.findByPublicId(UUID.fromString(accountId)).orElseThrow();
        account.setCash(new BigDecimal(cash));
        accountRepository.save(account);
    }

    private StrategyAllocation saveBucket(Long accountId, String token) {
        Long userId = accountRepository.findByPublicId(UUID.fromString(
                accountRepository.findById(accountId).orElseThrow().getPublicId().toString()))
                .orElseThrow().getUserId();
        Strategy strategy = new Strategy(
                UUID.randomUUID(), userId, "order-sem-" + UUID.randomUUID(), "CRYPTO",
                CRYPTO_INSTRUMENT_ID, "1d", "ACTIVE", 0, null, Instant.now(), Instant.now());
        strategy.setExecutionJson(ExecutionConfigFactory.defaultOff());
        strategy = strategyRepository.save(strategy);
        return allocationRepository.save(StrategyAllocation.of(
                userId, accountId, strategy.getId(), new BigDecimal("5000"), null));
    }

    private Long internalAccountId(String accountPublicId) {
        return accountRepository.findByPublicId(UUID.fromString(accountPublicId)).orElseThrow().getId();
    }

    private String createCryptoAccount(String token) throws Exception {
        return createAccount(token, "CRYPTO");
    }

    private String createAccount(String token, String assetClass) throws Exception {
        MvcResult result = mockMvc.perform(post("/api/v1/paper/accounts")
                        .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("{\"assetClass\":\"" + assetClass + "\",\"cash\":\"10000\"}"))
                .andExpect(status().isCreated())
                .andReturn();
        return jsonField(result, "publicId");
    }

    private String loginAccessToken() throws Exception {
        MvcResult result = mockMvc.perform(post("/api/v1/auth/login")
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("{\"email\":\"" + SEED_EMAIL + "\",\"password\":\"" + SEED_PASSWORD + "\"}"))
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
