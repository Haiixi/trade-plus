package com.tradepulse.paper;

import static org.assertj.core.api.Assertions.assertThat;
import static org.hamcrest.Matchers.containsString;
import static org.hamcrest.Matchers.hasSize;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.delete;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.get;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.post;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.put;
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
 * 平仓与强制删除按方向 / 资金桶定位（需求 A12 接口契约第 3、4 节）：
 * 平空头、按桶平仓、多行未指定桶 409、无该方向 404、A 股请求空头 400、
 * 待成交的买入开多单不挡空头平仓、强删带方向参数。
 */
@SpringBootTest
@AutoConfigureMockMvc
class PaperPositionDirectionApiTest {

    private static final String SEED_EMAIL = "guojiawei@tradepulse.local";
    private static final String SEED_PASSWORD = "123456";
    private static final String CRYPTO_INSTRUMENT_ID = "BINANCE:SPOT:ETHUSDT";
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

    @Autowired
    private com.tradepulse.position.repo.PositionPlanRepository positionPlanRepository;

    @Autowired
    private tools.jackson.databind.json.JsonMapper jsonMapper;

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
                    CRYPTO_INSTRUMENT_ID, AssetClass.CRYPTO, "BINANCE", "ETHUSDT", "Ethereum",
                    "ETH", "USDT", "SPOT", "ACTIVE", now, now));
        }
    }

    // ------------------------------------------------------------------
    // 平仓

    /** 平空头：side = BUY、positionEffect = CLOSE、direction = SHORT、杠杆取持仓。 */
    @Test
    void closeShort_createsBuyCloseOrder() throws Exception {
        String token = loginAccessToken();
        String accountId = createCryptoAccount(token);
        Position shortPosition = savePosition(accountId, CRYPTO_INSTRUMENT_ID, "2", "100", "SHORT", 3);

        mockMvc.perform(post(closeUrl(accountId, CRYPTO_INSTRUMENT_ID))
                        .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("{\"price\":\"90\",\"quantity\":\"1\",\"direction\":\"SHORT\"}"))
                .andExpect(status().isCreated())
                .andExpect(jsonPath("$.side").value("BUY"))
                .andExpect(jsonPath("$.direction").value("SHORT"))
                .andExpect(jsonPath("$.positionEffect").value("CLOSE"))
                .andExpect(jsonPath("$.leverage").value(3))
                .andExpect(jsonPath("$.orderSource").value("MANUAL"))
                .andExpect(jsonPath("$.quantity").value("1"));

        assertThat(shortPosition.getId()).isNotNull();
    }

    /** 按资金桶平仓：指定 bucket 后定位到桶内持仓，落库的平仓单留在该桶。 */
    @Test
    void closeByAllocation_locatedByBucket() throws Exception {
        String token = loginAccessToken();
        String accountId = createCryptoAccount(token);
        Long internalId = internalAccountId(accountId);
        Long userId = internalAccountId(accountId) == null ? null
                : accountRepository.findByPublicId(UUID.fromString(accountId)).orElseThrow().getUserId();
        StrategyAllocation allocation = saveAllocation(userId, internalId);

        Position bucketPosition = new Position(internalId, CRYPTO_INSTRUMENT_ID,
                new BigDecimal("5"), new BigDecimal("100"), null);
        bucketPosition.setAllocationId(allocation.getId());
        positionRepository.save(bucketPosition);

        mockMvc.perform(post(closeUrl(accountId, CRYPTO_INSTRUMENT_ID))
                        .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("""
                                {"price":"100","quantity":"2","direction":"LONG",
                                 "allocationPublicId":"%s"}
                                """.formatted(allocation.getPublicId())))
                .andExpect(status().isCreated())
                .andExpect(jsonPath("$.quantity").value("2"))
                .andExpect(jsonPath("$.side").value("SELL"));

        // 回归：撮合引擎按订单的 allocation_id 定位持仓行，平仓单必须留在被平持仓的桶
        List<Order> orders = orderRepository.findByAccountIdAndInstrumentIdAndDirectionAndStatus(
                internalId, CRYPTO_INSTRUMENT_ID, "LONG", "NEW");
        assertThat(orders).hasSize(1);
        Order closing = orders.get(0);
        assertThat(closing.getAllocationId()).isEqualTo(allocation.getId());
        assertThat(closing.getPositionEffect()).isEqualTo("CLOSE");
        assertThat(closing.getDirection()).isEqualTo("LONG");
        assertThat(closing.getTradeTaskId()).isNull();
    }

    /** 默认桶持仓平仓：落库的平仓单 allocationId 仍为 null（不能误挂到别的桶）。 */
    @Test
    void closeDefaultBucketOrderKeepsNullAllocation() throws Exception {
        String token = loginAccessToken();
        String accountId = createCryptoAccount(token);
        Long internalId = internalAccountId(accountId);
        savePosition(accountId, CRYPTO_INSTRUMENT_ID, "3", "100", "LONG", 1);

        mockMvc.perform(post(closeUrl(accountId, CRYPTO_INSTRUMENT_ID))
                        .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("{\"price\":\"100\"}"))
                .andExpect(status().isCreated())
                .andExpect(jsonPath("$.side").value("SELL"))
                .andExpect(jsonPath("$.positionEffect").value("CLOSE"));

        List<Order> orders = orderRepository.findByAccountIdAndInstrumentIdAndDirectionAndStatus(
                internalId, CRYPTO_INSTRUMENT_ID, "LONG", "NEW");
        assertThat(orders).hasSize(1);
        assertThat(orders.get(0).getAllocationId()).isNull();
    }

    /** 同方向多行（不同桶）且未指定桶：409「该标的该方向存在多条持仓，请指定资金桶」。 */
    @Test
    void closeMultipleRowsWithoutBucket_returns409() throws Exception {
        String token = loginAccessToken();
        String accountId = createCryptoAccount(token);
        Long internalId = internalAccountId(accountId);
        Long userId = accountRepository.findByPublicId(UUID.fromString(accountId)).orElseThrow().getUserId();
        StrategyAllocation allocation = saveAllocation(userId, internalId);
        Position bucketPosition = new Position(internalId, CRYPTO_INSTRUMENT_ID,
                new BigDecimal("5"), new BigDecimal("100"), null);
        bucketPosition.setAllocationId(allocation.getId());
        positionRepository.save(bucketPosition);
        savePosition(accountId, CRYPTO_INSTRUMENT_ID, "3", "100", "LONG", 1);

        mockMvc.perform(post(closeUrl(accountId, CRYPTO_INSTRUMENT_ID))
                        .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("{\"price\":\"100\"}"))
                .andExpect(status().isConflict())
                .andExpect(jsonPath("$.messageZh").value("该标的该方向存在多条持仓，请指定资金桶"));
    }

    /** 只有多头持仓、请求平空：404「该账户没有这个标的的持仓」。 */
    @Test
    void closeMissingDirection_returns404() throws Exception {
        String token = loginAccessToken();
        String accountId = createCryptoAccount(token);
        savePosition(accountId, CRYPTO_INSTRUMENT_ID, "1", "100", "LONG", 1);

        mockMvc.perform(post(closeUrl(accountId, CRYPTO_INSTRUMENT_ID))
                        .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("{\"price\":\"100\",\"direction\":\"SHORT\"}"))
                .andExpect(status().isNotFound())
                .andExpect(jsonPath("$.messageZh").value("该账户没有这个标的的持仓"));
    }

    /** A 股账户请求 direction = SHORT：400「A 股账户不支持做空」。 */
    @Test
    void closeCnStockShort_returns400() throws Exception {
        String token = loginAccessToken();
        String accountId = createAccount(token, "CN_STOCK");
        savePosition(accountId, CN_INSTRUMENT_ID, "100", "10.5", "LONG", 1);

        mockMvc.perform(post(closeUrl(accountId, CN_INSTRUMENT_ID))
                        .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("{\"price\":\"10.5\",\"direction\":\"SHORT\"}"))
                .andExpect(status().isBadRequest())
                .andExpect(jsonPath("$.messageZh").value("A 股账户不支持做空"));
    }

    /** 待成交的买入开多单不会挡住空头平仓（旧实现按 side = BUY 会把买入单误判成平仓单）。 */
    @Test
    void pendingBuyOpenOrderDoesNotBlockShortClose() throws Exception {
        String token = loginAccessToken();
        String accountId = createCryptoAccount(token);
        savePosition(accountId, CRYPTO_INSTRUMENT_ID, "2", "100", "SHORT", 1);
        // 一笔待成交的买入开多单
        mockMvc.perform(post("/api/v1/paper/orders")
                        .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("""
                                {"accountPublicId":"%s","instrumentId":"%s","side":"BUY",
                                 "quantity":"1","price":"100","direction":"LONG","positionEffect":"OPEN"}
                                """.formatted(accountId, CRYPTO_INSTRUMENT_ID)))
                .andExpect(status().isCreated());

        mockMvc.perform(post(closeUrl(accountId, CRYPTO_INSTRUMENT_ID))
                        .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("{\"price\":\"90\",\"direction\":\"SHORT\"}"))
                .andExpect(status().isCreated())
                .andExpect(jsonPath("$.side").value("BUY"))
                .andExpect(jsonPath("$.positionEffect").value("CLOSE"));
    }

    /** 已有同方向同桶的 NEW 平仓单：再平 409。 */
    @Test
    void pendingCloseOrderBlocksSecondClose() throws Exception {
        String token = loginAccessToken();
        String accountId = createCryptoAccount(token);
        savePosition(accountId, CRYPTO_INSTRUMENT_ID, "2", "100", "SHORT", 1);

        mockMvc.perform(post(closeUrl(accountId, CRYPTO_INSTRUMENT_ID))
                        .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("{\"price\":\"90\",\"quantity\":\"1\",\"direction\":\"SHORT\"}"))
                .andExpect(status().isCreated());
        mockMvc.perform(post(closeUrl(accountId, CRYPTO_INSTRUMENT_ID))
                        .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("{\"price\":\"90\",\"quantity\":\"1\",\"direction\":\"SHORT\"}"))
                .andExpect(status().isConflict())
                .andExpect(jsonPath("$.messageZh").value("已有一笔平仓单在等待成交，请稍候"));
    }

    /** 桶不属于该账户：404。 */
    @Test
    void closeWithForeignAllocation_returns404() throws Exception {
        String token = loginAccessToken();
        String accountId = createCryptoAccount(token);
        String otherAccountId = createCryptoAccount(token);
        Long otherInternalId = internalAccountId(otherAccountId);
        Long userId = accountRepository.findByPublicId(UUID.fromString(accountId)).orElseThrow().getUserId();
        StrategyAllocation foreign = saveAllocation(userId, otherInternalId);
        savePosition(accountId, CRYPTO_INSTRUMENT_ID, "1", "100", "LONG", 1);

        mockMvc.perform(post(closeUrl(accountId, CRYPTO_INSTRUMENT_ID))
                        .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("""
                                {"price":"100","allocationPublicId":"%s"}
                                """.formatted(foreign.getPublicId())))
                .andExpect(status().isNotFound())
                .andExpect(jsonPath("$.messageZh").value("资金桶不存在"));
    }

    /** 同标的两桶各一行多头、各有已执行计划：两行的止损止盈各取自己那一桶的计划。 */
    @Test
    void positionsInDifferentBucketsUseOwnPlanStopTarget() throws Exception {
        String token = loginAccessToken();
        String accountId = createCryptoAccount(token);
        Long internalId = internalAccountId(accountId);
        Long userId = accountRepository.findByPublicId(UUID.fromString(accountId)).orElseThrow().getUserId();
        StrategyAllocation firstBucket = saveAllocation(userId, internalId);
        StrategyAllocation secondBucket = saveAllocation(userId, internalId);

        Position firstRow = new Position(internalId, CRYPTO_INSTRUMENT_ID,
                new BigDecimal("1"), new BigDecimal("100"), null);
        firstRow.setAllocationId(firstBucket.getId());
        positionRepository.save(firstRow);
        Position secondRow = new Position(internalId, CRYPTO_INSTRUMENT_ID,
                new BigDecimal("1"), new BigDecimal("100"), null);
        secondRow.setAllocationId(secondBucket.getId());
        positionRepository.save(secondRow);

        saveExecutedPlan(userId, internalId, "{\"side\":\"LONG\",\"stop\":\"90\",\"target\":\"120\"}",
                Instant.now().minusSeconds(3600), firstBucket.getId());
        saveExecutedPlan(userId, internalId, "{\"side\":\"LONG\",\"stop\":\"95\",\"target\":\"130\"}",
                Instant.now().minusSeconds(1800), secondBucket.getId());

        String body = mockMvc.perform(get("/api/v1/paper/accounts/" + accountId)
                        .header(HttpHeaders.AUTHORIZATION, "Bearer " + token))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.positions", hasSize(2)))
                .andReturn().getResponse().getContentAsString();

        // 两行都按桶匹配：第一桶 90/120，第二桶 95/130
        var byBucket = jsonMapper.readTree(body).get("positions");
        java.util.Map<String, String> stopByBucket = new java.util.HashMap<>();
        java.util.Map<String, String> targetByBucket = new java.util.HashMap<>();
        for (tools.jackson.databind.JsonNode node : byBucket) {
            stopByBucket.put(node.get("allocationPublicId").asString(), node.get("stopPrice").asString());
            targetByBucket.put(node.get("allocationPublicId").asString(), node.get("targetPrice").asString());
        }
        assertThat(stopByBucket)
                .containsEntry(firstBucket.getPublicId().toString(), "90")
                .containsEntry(secondBucket.getPublicId().toString(), "95");
        assertThat(targetByBucket)
                .containsEntry(firstBucket.getPublicId().toString(), "120")
                .containsEntry(secondBucket.getPublicId().toString(), "130");
    }

    // ------------------------------------------------------------------
    // 强制删除
    /** 强删带方向参数：只删指定方向的行。 */
    @Test
    void forceDeleteWithDirection_deletesOnlyThatRow() throws Exception {
        String token = loginAccessToken();
        String accountId = createCryptoAccount(token);
        markTestAccount(token, accountId);
        Long internalId = internalAccountId(accountId);
        Position longRow = savePosition(accountId, CRYPTO_INSTRUMENT_ID, "1", "100", "LONG", 1);
        Position shortRow = savePosition(accountId, CRYPTO_INSTRUMENT_ID, "2", "100", "SHORT", 1);

        mockMvc.perform(delete("/api/v1/paper/accounts/" + accountId
                        + "/positions/" + CRYPTO_INSTRUMENT_ID)
                        .param("direction", "SHORT")
                        .header(HttpHeaders.AUTHORIZATION, "Bearer " + token))
                .andExpect(status().isNoContent());

        assertThat(positionRepository.findById(shortRow.getId())).isEmpty();
        assertThat(positionRepository.findById(longRow.getId())).isPresent();
        assertThat(internalId).isEqualTo(longRow.getAccountId());
    }

    /** 强删默认方向 LONG：空头行保留。 */
    @Test
    void forceDeleteDefaultsToLong() throws Exception {
        String token = loginAccessToken();
        String accountId = createCryptoAccount(token);
        markTestAccount(token, accountId);
        Position longRow = savePosition(accountId, CRYPTO_INSTRUMENT_ID, "1", "100", "LONG", 1);
        Position shortRow = savePosition(accountId, CRYPTO_INSTRUMENT_ID, "2", "100", "SHORT", 1);

        mockMvc.perform(delete("/api/v1/paper/accounts/" + accountId
                        + "/positions/" + CRYPTO_INSTRUMENT_ID)
                        .header(HttpHeaders.AUTHORIZATION, "Bearer " + token))
                .andExpect(status().isNoContent());

        assertThat(positionRepository.findById(longRow.getId())).isEmpty();
        assertThat(positionRepository.findById(shortRow.getId())).isPresent();
    }

    // ------------------------------------------------------------------
    // helpers

    private static String closeUrl(String accountId, String instrumentId) {
        return "/api/v1/paper/accounts/" + accountId + "/positions/" + instrumentId + "/close";
    }

    private Position savePosition(
            String accountId, String instrumentId, String qty, String avg, String direction, int leverage) {
        Position position = new Position(
                internalAccountId(accountId), instrumentId, new BigDecimal(qty), new BigDecimal(avg), null);
        position.setDirection(direction);
        position.setLeverage(leverage);
        return positionRepository.save(position);
    }

    private StrategyAllocation saveAllocation(Long userId, Long accountId) {
        Strategy strategy = new Strategy(
                UUID.randomUUID(), userId, "dir-alloc-" + UUID.randomUUID(), "CRYPTO",
                CRYPTO_INSTRUMENT_ID, "1d", "ACTIVE", 0, null, Instant.now(), Instant.now());
        strategy.setExecutionJson(ExecutionConfigFactory.defaultOff());
        strategy = strategyRepository.save(strategy);
        return allocationRepository.save(StrategyAllocation.of(
                userId, accountId, strategy.getId(), new BigDecimal("5000"), null));
    }

    /** 已执行计划夹具：input 带 side / stop / target，资金桶按参数落库。 */
    private void saveExecutedPlan(
            Long userId, Long accountId, String input, Instant createdAt, Long allocationId) {
        com.tradepulse.position.domain.PositionPlan plan = com.tradepulse.position.domain.PositionPlan.draft(
                userId, accountId, CRYPTO_INSTRUMENT_ID, "PRICE", input, "{}", "{\"pass\":true}");
        plan.moveTo(com.tradepulse.position.domain.PositionPlan.Status.EXECUTED);
        plan.setAllocationId(allocationId);
        plan.setCreatedAt(createdAt);
        plan.setUpdatedAt(createdAt);
        positionPlanRepository.save(plan);
    }

    private void markTestAccount(String token, String accountId) throws Exception {
        mockMvc.perform(put("/api/v1/paper/accounts/" + accountId + "/test-account")
                        .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("{\"testAccount\":true}"))
                .andExpect(status().isOk());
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
