package com.tradepulse.paper;

import static org.assertj.core.api.Assertions.assertThat;
import static org.hamcrest.Matchers.containsString;
import static org.hamcrest.Matchers.hasSize;
import static org.hamcrest.Matchers.nullValue;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.delete;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.get;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.post;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.put;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.jsonPath;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.status;

import java.math.BigDecimal;
import java.time.Instant;
import java.util.ArrayList;
import java.util.List;
import java.util.Map;
import java.util.UUID;

import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.boot.webmvc.test.autoconfigure.AutoConfigureMockMvc;
import org.springframework.data.domain.PageRequest;
import org.springframework.http.HttpHeaders;
import org.springframework.http.MediaType;
import org.springframework.test.web.servlet.MockMvc;
import org.springframework.test.web.servlet.MvcResult;

import com.tradepulse.marketdata.domain.AssetClass;
import com.tradepulse.marketdata.domain.Candle;
import com.tradepulse.marketdata.domain.Instrument;
import com.tradepulse.marketdata.repo.CandleRepository;
import com.tradepulse.marketdata.repo.InstrumentRepository;
import com.tradepulse.paper.domain.Account;
import com.tradepulse.paper.domain.Fill;
import com.tradepulse.paper.domain.Order;
import com.tradepulse.paper.domain.PaperAudit;
import com.tradepulse.paper.domain.Position;
import com.tradepulse.paper.repo.AccountRepository;
import com.tradepulse.paper.repo.FillRepository;
import com.tradepulse.paper.repo.OrderRepository;
import com.tradepulse.paper.repo.PaperAuditRepository;
import com.tradepulse.paper.repo.PositionRepository;
import com.tradepulse.position.domain.PositionPlan;
import com.tradepulse.position.domain.StrategyAllocation;
import com.tradepulse.position.repo.PositionPlanRepository;
import com.tradepulse.position.repo.StrategyAllocationRepository;
import com.tradepulse.strategy.domain.Strategy;
import com.tradepulse.strategy.repo.StrategyRepository;
import com.tradepulse.strategy.support.ExecutionConfigFactory;
import com.tradepulse.subscription.domain.StrategySubscription;
import com.tradepulse.subscription.repo.StrategySubscriptionRepository;
import com.tradepulse.trade.domain.TradeTask;
import com.tradepulse.trade.repo.TradeTaskRepository;

/**
 * 模拟盘持仓实时视图与清理（需求 §16.4 / §16.6，API 文档 §13）：
 * 持仓增强字段（现价 / 市值 / 浮动盈亏 / 止损止盈 / 成交来源）、平仓、
 * 强制删除持仓与连同持仓删除账户（仅测试账户）、清理审计与查询。
 *
 * <p>测试库是持久化的 Testcontainers（TC_DAEMON）：账户 / 用户每次用例新建（publicId 唯一），
 * 仪表与标的插入做幂等守卫，审计断言按本次用例的 accountPublicId 过滤，跨运行不受污染。
 */
@SpringBootTest
@AutoConfigureMockMvc
class PaperPositionCleanupApiTest {

    private static final String SEED_EMAIL = "guojiawei@tradepulse.local";
    private static final String SEED_PASSWORD = "123456";

    /** 带 K 线的标的：现价来自 candles（仅本测试类使用，避免污染其他用例的 AVG_PRICE 断言）。 */
    private static final String INSTRUMENT_CANDLE = "CN:SPOT:000019.SZ";
    private static final String INSTRUMENT_CANDLE_NAME = "深粮控股";
    /** 无 K 线标的：现价回退均价、来源 LEGACY。 */
    private static final String INSTRUMENT_PLAIN = "CN:SPOT:000020.SZ";
    /** 平仓与止损止盈用标的（既有测试共用，无 K 线写入）。 */
    private static final String INSTRUMENT_CLOSE = "CN:SPOT:000001.SZ";

    /** 现价「最新价」口径专用标的：与其它用例的 K 线隔离。 */
    private static final String INSTRUMENT_LATEST = "CN:SPOT:000021.SZ";

    private static final Instant CANDLE_OPEN_TIME = Instant.parse("2026-12-01T00:00:00Z");

    @Autowired
    private MockMvc mockMvc;

    @Autowired
    private InstrumentRepository instrumentRepository;

    @Autowired
    private CandleRepository candleRepository;

    @Autowired
    private AccountRepository accountRepository;

    @Autowired
    private PositionRepository positionRepository;

    @Autowired
    private OrderRepository orderRepository;

    @Autowired
    private FillRepository fillRepository;

    @Autowired
    private PaperAuditRepository paperAuditRepository;

    @Autowired
    private PositionPlanRepository positionPlanRepository;

    @Autowired
    private StrategyRepository strategyRepository;

    @Autowired
    private StrategyAllocationRepository strategyAllocationRepository;

    @Autowired
    private StrategySubscriptionRepository subscriptionRepository;

    @Autowired
    private TradeTaskRepository tradeTaskRepository;

    @Autowired
    private tools.jackson.databind.json.JsonMapper jsonMapper;

    @BeforeEach
    void ensureInstruments() {
        ensureInstrument(INSTRUMENT_CANDLE, INSTRUMENT_CANDLE_NAME);
        ensureInstrument(INSTRUMENT_PLAIN, "Plain Test Instrument");
        ensureInstrument(INSTRUMENT_CLOSE, "Ping An Bank");
    }

    // ------------------------------------------------------------------
    // 1. 持仓增强（需求 §16.4）

    /** 有 K 线 + 有成交：现价 / 市值 / 浮动盈亏与百分比正确、side、来源 FILLS 与成交统计。 */
    @Test
    void getAccount_positionWithCandleAndFills_returnsEnhancedFields() throws Exception {
        String token = loginAccessToken();
        String accountPid = createAccount(token);
        Long internalId = internalId(accountPid);

        BigDecimal avgPrice = new BigDecimal("6.357142857142857143");
        savePosition(internalId, INSTRUMENT_CANDLE, "1400", avgPrice);
        Instant fillAt = Instant.parse("2026-09-23T08:11:06Z");
        saveFilledOrderWithFill(internalId, INSTRUMENT_CANDLE, "1400", avgPrice, fillAt);
        ensureCandle(INSTRUMENT_CANDLE, new BigDecimal("6.35"));

        mockMvc.perform(
                        get("/api/v1/paper/accounts/" + accountPid)
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + token))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.testAccount").value(false))
                .andExpect(jsonPath("$.positions[0].instrumentId").value(INSTRUMENT_CANDLE))
                .andExpect(jsonPath("$.positions[0].quantity").value("1400"))
                .andExpect(jsonPath("$.positions[0].avgPrice").value("6.357142857142857143"))
                .andExpect(jsonPath("$.positions[0].instrumentName").value(INSTRUMENT_CANDLE_NAME))
                .andExpect(jsonPath("$.positions[0].side").value("LONG"))
                .andExpect(jsonPath("$.positions[0].markPrice").value("6.35"))
                .andExpect(jsonPath("$.positions[0].markPriceSource").value("CANDLE"))
                .andExpect(jsonPath("$.positions[0].marketValue").value("8890"))
                .andExpect(jsonPath("$.positions[0].unrealizedPnl").value("-10.0000000000000002"))
                .andExpect(jsonPath("$.positions[0].unrealizedPnlPct").value("-0.1124"))
                .andExpect(jsonPath("$.positions[0].currency").value("CNY"))
                .andExpect(jsonPath("$.positions[0].stopPrice").value(nullValue()))
                .andExpect(jsonPath("$.positions[0].targetPrice").value(nullValue()))
                .andExpect(jsonPath("$.positions[0].sourceFillCount").value(1))
                .andExpect(jsonPath("$.positions[0].firstFillAt").value("2026-09-23T08:11:06Z"))
                .andExpect(jsonPath("$.positions[0].lastFillAt").value("2026-09-23T08:11:06Z"))
                .andExpect(jsonPath("$.positions[0].source").value("FILLS"));
    }

    /** 无 K 线：现价回退均价（markPriceSource=AVG_PRICE）；无成交：source=LEGACY、计数 0、时间 null。 */
    @Test
    void getAccount_positionWithoutCandleAndFills_fallsBackAndLegacy() throws Exception {
        String token = loginAccessToken();
        String accountPid = createAccount(token);
        Long internalId = internalId(accountPid);
        savePosition(internalId, INSTRUMENT_PLAIN, "100", new BigDecimal("10.5"));

        mockMvc.perform(
                        get("/api/v1/paper/accounts/" + accountPid)
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + token))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.positions[0].markPrice").value("10.5"))
                .andExpect(jsonPath("$.positions[0].markPriceSource").value("AVG_PRICE"))
                .andExpect(jsonPath("$.positions[0].marketValue").value("1050"))
                .andExpect(jsonPath("$.positions[0].unrealizedPnl").value("0"))
                .andExpect(jsonPath("$.positions[0].unrealizedPnlPct").value("0"))
                .andExpect(jsonPath("$.positions[0].stopPrice").value(nullValue()))
                .andExpect(jsonPath("$.positions[0].targetPrice").value(nullValue()))
                .andExpect(jsonPath("$.positions[0].sourceFillCount").value(0))
                .andExpect(jsonPath("$.positions[0].firstFillAt").value(nullValue()))
                .andExpect(jsonPath("$.positions[0].lastFillAt").value(nullValue()))
                .andExpect(jsonPath("$.positions[0].source").value("LEGACY"));
    }

    // ------------------------------------------------------------------
    // 1b. V66 D3：持仓响应新字段与按交易范围统计

    /**
     * 持仓响应新增 positionId / tradeTaskPublicId / tradeTaskName；有归属行的止损止盈与成交
     * 来源统计只取同一交易（同标同桶另一交易的计划与成交不串）；无归属行 owner 为 null。
     */
    @Test
    void getAccount_positionOwnershipFieldsAndTradeScopedStats() throws Exception {
        String token = loginAccessToken();
        String accountPid = createAccount(token);
        Long internalId = internalId(accountPid);
        Long userId = accountRepository.findByPublicId(UUID.fromString(accountPid)).orElseThrow().getUserId();
        StrategyAllocation bucket = strategyAllocationRepository.save(StrategyAllocation.of(
                userId, internalId, seedStrategy(userId).getId(), new BigDecimal("5000"), null));

        TradeTask taskA = saveTradeTask(userId, internalId, bucket.getId(), "持仓归属A");
        TradeTask taskB = saveTradeTask(userId, internalId, bucket.getId(), "持仓归属B");
        Position rowA = saveOwnedPosition(internalId, INSTRUMENT_CLOSE, "10", new BigDecimal("10.5"),
                bucket.getId(), taskA.getId());
        saveOwnedPosition(internalId, INSTRUMENT_CLOSE, "20", new BigDecimal("10.5"),
                bucket.getId(), taskB.getId());
        Position unowned = saveOwnedPosition(internalId, INSTRUMENT_PLAIN, "30", new BigDecimal("10.5"),
                null, null);
        ensureCandle(INSTRUMENT_CLOSE, new BigDecimal("10.5"));

        // 两个交易各有 EXECUTED 计划（桶相同）：A 的 9.5/12.5，B 的 9.0/14.0；A 更旧、B 更新
        saveExecutedPlan(userId, internalId, INSTRUMENT_CLOSE,
                "{\"side\":\"LONG\",\"stop\":\"9.5\",\"target\":\"12.5\"}",
                Instant.now().minusSeconds(7200), bucket.getId(), taskA.getId());
        saveExecutedPlan(userId, internalId, INSTRUMENT_CLOSE,
                "{\"side\":\"LONG\",\"stop\":\"9.0\",\"target\":\"14.0\"}",
                Instant.now().minusSeconds(3600), bucket.getId(), taskB.getId());

        // 成交：A 一笔 2026-09-01，B 两笔 2026-09-02 / 09-03
        saveTradeFill(internalId, INSTRUMENT_CLOSE, "10", taskA.getId(), "2026-09-01T00:00:00Z");
        saveTradeFill(internalId, INSTRUMENT_CLOSE, "20", taskB.getId(), "2026-09-02T00:00:00Z");
        saveTradeFill(internalId, INSTRUMENT_CLOSE, "30", taskB.getId(), "2026-09-03T00:00:00Z");

        String body = mockMvc.perform(
                        get("/api/v1/paper/accounts/" + accountPid)
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + token))
                .andExpect(status().isOk())
                .andReturn().getResponse().getContentAsString();
        var positions = jsonMapper.readTree(body).get("positions");
        assertThat(positions).hasSize(3);
        java.util.Map<Long, tools.jackson.databind.JsonNode> byId = new java.util.HashMap<>();
        for (tools.jackson.databind.JsonNode node : positions) {
            byId.put(node.get("positionId").asLong(), node);
        }
        var nodeA = byId.get(rowA.getId());
        assertThat(nodeA.get("tradeTaskPublicId").asString()).isEqualTo(taskA.getPublicId().toString());
        assertThat(nodeA.get("tradeTaskName").asString()).isEqualTo("持仓归属A");
        assertThat(nodeA.get("stopPrice").asString()).isEqualTo("9.5");
        assertThat(nodeA.get("targetPrice").asString()).isEqualTo("12.5");
        assertThat(nodeA.get("sourceFillCount").asLong()).isEqualTo(1);
        assertThat(nodeA.get("firstFillAt").asString()).isEqualTo("2026-09-01T00:00:00Z");

        var nodeUnowned = byId.get(unowned.getId());
        assertThat(nodeUnowned.get("tradeTaskPublicId").isNull()).isTrue();
        assertThat(nodeUnowned.get("tradeTaskName").isNull()).isTrue();
        assertThat(nodeUnowned.get("stopPrice").isNull()).isTrue();
        assertThat(nodeUnowned.get("sourceFillCount").asLong()).isEqualTo(0);
    }

    // ------------------------------------------------------------------
    // 2. 止损止盈来自最近一次 EXECUTED 计划

    /** 两条 EXECUTED 计划：取 createdAt 最近一条的 input.stop / input.target。 */
    @Test
    void getAccount_stopTarget_fromLatestExecutedPlan() throws Exception {
        String token = loginAccessToken();
        String accountPid = createAccount(token);
        Long internalId = internalId(accountPid);
        Long userId = accountRepository.findByPublicId(UUID.fromString(accountPid)).orElseThrow().getUserId();
        savePosition(internalId, INSTRUMENT_CLOSE, "100", new BigDecimal("10.5"));

        saveExecutedPlan(userId, internalId, INSTRUMENT_CLOSE,
                "{\"stop\":\"9.0\",\"target\":\"13.0\"}", Instant.now().minusSeconds(7200));
        saveExecutedPlan(userId, internalId, INSTRUMENT_CLOSE,
                "{\"stop\":\"9.5\",\"target\":\"12.5\"}", Instant.now().minusSeconds(3600));

        mockMvc.perform(
                        get("/api/v1/paper/accounts/" + accountPid)
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + token))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.positions[0].stopPrice").value("9.5"))
                .andExpect(jsonPath("$.positions[0].targetPrice").value("12.5"));
    }

    // ------------------------------------------------------------------
    // 3. 平仓

    /** 平仓创建减仓 SELL 订单：数量 / 价格来自请求，PAPER + MARKET + NEW + autoExecuted=false。 */
    @Test
    void closePosition_createsReducingSellOrder() throws Exception {
        String token = loginAccessToken();
        String accountPid = createAccount(token);
        savePosition(internalId(accountPid), INSTRUMENT_CLOSE, "1400", new BigDecimal("6.3"));

        mockMvc.perform(
                        post("/api/v1/paper/accounts/" + accountPid
                                + "/positions/" + INSTRUMENT_CLOSE + "/close")
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                                .contentType(MediaType.APPLICATION_JSON)
                                .content("{\"price\":\"6.35\",\"quantity\":\"700\"}"))
                .andExpect(status().isCreated())
                .andExpect(jsonPath("$.side").value("SELL"))
                .andExpect(jsonPath("$.status").value("NEW"))
                .andExpect(jsonPath("$.mode").value("PAPER"))
                .andExpect(jsonPath("$.orderType").value("MARKET"))
                .andExpect(jsonPath("$.quantity").value("700"))
                .andExpect(jsonPath("$.price").value("6.35"))
                .andExpect(jsonPath("$.autoExecuted").value(false));

        List<Order> orders =
                orderRepository.findByAccountIdOrderByCreatedAtDesc(internalId(accountPid));
        assertThat(orders).hasSize(1);
        assertThat(orders.get(0).getStatus()).isEqualTo("NEW");
        assertThat(orders.get(0).getSide()).isEqualTo("SELL");
    }

    /** 请求体为空：数量默认全部持仓、价格默认现价（K 线收盘）。 */
    @Test
    void closePosition_emptyBody_defaultsToFullQuantityAndMarkPrice() throws Exception {
        String token = loginAccessToken();
        String accountPid = createAccount(token);
        savePosition(internalId(accountPid), INSTRUMENT_CANDLE, "1400", new BigDecimal("6.3"));
        ensureCandle(INSTRUMENT_CANDLE, new BigDecimal("6.35"));

        mockMvc.perform(
                        post("/api/v1/paper/accounts/" + accountPid
                                + "/positions/" + INSTRUMENT_CANDLE + "/close")
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                                .contentType(MediaType.APPLICATION_JSON)
                                .content("{}"))
                .andExpect(status().isCreated())
                .andExpect(jsonPath("$.quantity").value("1400"))
                .andExpect(jsonPath("$.price").value("6.35"));
    }

    /**
     * 现价口径（需求 §16.4，2026-12-08）：持仓现价与平仓缺省价取「最新价」——
     * 5m / 15m / 1h / 4h / 1d 里 open_time 最新的一根收盘价；盘中 5m 新 K 线不再被旧日线忽略。
     * 独立标的，避免污染共享的 INSTRUMENT_CANDLE K 线（其它用例按 1d 收盘认价）。
     */
    @Test
    void positionMarkPriceAndCloseDefaultUseLatestClose() throws Exception {
        String token = loginAccessToken();
        ensureInstrument(INSTRUMENT_LATEST, "Latest Price Test");
        String accountPid = createAccount(token);
        Long internalId = internalId(accountPid);
        savePosition(internalId, INSTRUMENT_LATEST, "1400", new BigDecimal("6.3"));
        // 旧日线（2026-12-01，与其它用例共用常量口径）+ 盘中新的 5m K 线
        candleRepository.save(new Candle(
                INSTRUMENT_LATEST, "CN", "1d", CANDLE_OPEN_TIME,
                new BigDecimal("6.35"), new BigDecimal("6.35"),
                new BigDecimal("6.35"), new BigDecimal("6.35"),
                new BigDecimal("100"), "TEST", Instant.now(), Instant.now()));
        candleRepository.save(new Candle(
                INSTRUMENT_LATEST, "CN", "5m", Instant.now().minusSeconds(300),
                new BigDecimal("7.5"), new BigDecimal("7.6"),
                new BigDecimal("7.4"), new BigDecimal("7.5"),
                new BigDecimal("100"), "TEST", Instant.now(), Instant.now()));

        mockMvc.perform(
                        get("/api/v1/paper/accounts/" + accountPid)
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + token))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.positions[0].markPrice").value("7.5"))
                .andExpect(jsonPath("$.positions[0].markPriceSource").value("CANDLE"));

        mockMvc.perform(
                        post("/api/v1/paper/accounts/" + accountPid
                                + "/positions/" + INSTRUMENT_LATEST + "/close")
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                                .contentType(MediaType.APPLICATION_JSON)
                                .content("{}"))
                .andExpect(status().isCreated())
                .andExpect(jsonPath("$.quantity").value("1400"))
                .andExpect(jsonPath("$.price").value("7.5"));
    }

    /** 无 K 线且未指定价格：400，中文提示指定价格。 */
    @Test
    void closePosition_noPriceAndNoCandle_returns400() throws Exception {
        String token = loginAccessToken();
        String accountPid = createAccount(token);
        savePosition(internalId(accountPid), INSTRUMENT_PLAIN, "100", new BigDecimal("10.5"));

        mockMvc.perform(
                        post("/api/v1/paper/accounts/" + accountPid
                                + "/positions/" + INSTRUMENT_PLAIN + "/close")
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                                .contentType(MediaType.APPLICATION_JSON)
                                .content("{}"))
                .andExpect(status().isBadRequest())
                .andExpect(jsonPath("$.messageZh").value("无法获取现价，请指定平仓价格"));
    }

    /** 熔断状态：平仓是减仓单，闸门放行（与直接下单的减仓放行同口径）。 */
    @Test
    void closePosition_killSwitchActive_stillAllowed() throws Exception {
        String token = loginAccessToken();
        String accountPid = createAccount(token);
        savePosition(internalId(accountPid), INSTRUMENT_CLOSE, "100", new BigDecimal("10.5"));

        mockMvc.perform(
                        post("/api/v1/risk/kill-switch")
                                .param("accountPublicId", accountPid)
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                                .contentType(MediaType.APPLICATION_JSON)
                                .content("{\"action\":\"TRIGGER\",\"reason\":\"风控演练\"}"))
                .andExpect(status().isOk());

        mockMvc.perform(
                        post("/api/v1/paper/accounts/" + accountPid
                                + "/positions/" + INSTRUMENT_CLOSE + "/close")
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                                .contentType(MediaType.APPLICATION_JSON)
                                .content("{\"price\":\"10.5\"}"))
                .andExpect(status().isCreated())
                .andExpect(jsonPath("$.side").value("SELL"))
                .andExpect(jsonPath("$.status").value("NEW"));

        mockMvc.perform(
                        post("/api/v1/risk/kill-switch")
                                .param("accountPublicId", accountPid)
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                                .contentType(MediaType.APPLICATION_JSON)
                                .content("{\"action\":\"RESET\"}"))
                .andExpect(status().isOk());
    }

    /** 持仓不存在：404。 */
    @Test
    void closePosition_missingPosition_returns404() throws Exception {
        String token = loginAccessToken();
        String accountPid = createAccount(token);

        mockMvc.perform(
                        post("/api/v1/paper/accounts/" + accountPid
                                + "/positions/" + INSTRUMENT_CLOSE + "/close")
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                                .contentType(MediaType.APPLICATION_JSON)
                                .content("{\"price\":\"10.5\"}"))
                .andExpect(status().isNotFound())
                .andExpect(jsonPath("$.messageZh").value("该账户没有这个标的的持仓"));
    }

    /** 数量超过持仓：400；A 股数量非 100 整数倍：400。 */
    @Test
    void closePosition_quantityValidation_returns400() throws Exception {
        String token = loginAccessToken();
        String accountPid = createAccount(token);
        savePosition(internalId(accountPid), INSTRUMENT_CLOSE, "1400", new BigDecimal("6.3"));

        mockMvc.perform(
                        post("/api/v1/paper/accounts/" + accountPid
                                + "/positions/" + INSTRUMENT_CLOSE + "/close")
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                                .contentType(MediaType.APPLICATION_JSON)
                                .content("{\"price\":\"6.35\",\"quantity\":\"1500\"}"))
                .andExpect(status().isBadRequest())
                .andExpect(jsonPath("$.messageZh").value("平仓数量不能超过持仓数量"));

        mockMvc.perform(
                        post("/api/v1/paper/accounts/" + accountPid
                                + "/positions/" + INSTRUMENT_CLOSE + "/close")
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                                .contentType(MediaType.APPLICATION_JSON)
                                .content("{\"price\":\"6.35\",\"quantity\":\"150\"}"))
                .andExpect(status().isBadRequest())
                .andExpect(jsonPath("$.messageZh").value("A 股平仓数量必须是 100 股的整数倍"));
    }

    /** 同标的已有一笔 NEW 平仓单：409；非正数价格：400；非本人账户：403。 */
    @Test
    void closePosition_duplicateNewOrderAndPriceAndAccess() throws Exception {
        String token = loginAccessToken();
        String accountPid = createAccount(token);
        savePosition(internalId(accountPid), INSTRUMENT_CLOSE, "1400", new BigDecimal("6.3"));

        mockMvc.perform(
                        post("/api/v1/paper/accounts/" + accountPid
                                + "/positions/" + INSTRUMENT_CLOSE + "/close")
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                                .contentType(MediaType.APPLICATION_JSON)
                                .content("{\"price\":\"6.35\",\"quantity\":\"700\"}"))
                .andExpect(status().isCreated());

        mockMvc.perform(
                        post("/api/v1/paper/accounts/" + accountPid
                                + "/positions/" + INSTRUMENT_CLOSE + "/close")
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                                .contentType(MediaType.APPLICATION_JSON)
                                .content("{\"price\":\"6.35\",\"quantity\":\"700\"}"))
                .andExpect(status().isConflict())
                .andExpect(jsonPath("$.messageZh").value("已有一笔平仓单在等待成交，请稍候"));

        mockMvc.perform(
                        post("/api/v1/paper/accounts/" + accountPid
                                + "/positions/" + INSTRUMENT_CLOSE + "/close")
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                                .contentType(MediaType.APPLICATION_JSON)
                                .content("{\"price\":\"-1\"}"))
                .andExpect(status().isBadRequest())
                .andExpect(jsonPath("$.messageZh").value("平仓价格必须大于 0"));

        String otherToken = registerAndLogin();
        mockMvc.perform(
                        post("/api/v1/paper/accounts/" + accountPid
                                + "/positions/" + INSTRUMENT_CLOSE + "/close")
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + otherToken)
                                .contentType(MediaType.APPLICATION_JSON)
                                .content("{\"price\":\"6.35\"}"))
                .andExpect(status().isForbidden())
                .andExpect(jsonPath("$.messageZh").value("无权访问该账户"));
    }

    // ------------------------------------------------------------------
    // 4. 标记测试账户

    /** 标记与取消成功，各写一条审计；详情响应 testAccount 正确。 */
    @Test
    void markTestAccount_setAndUnset_writesAudit() throws Exception {
        String token = loginAccessToken();
        String accountPid = createAccount(token);
        Long userId = accountRepository.findByPublicId(UUID.fromString(accountPid)).orElseThrow().getUserId();

        mockMvc.perform(
                        put("/api/v1/paper/accounts/" + accountPid + "/test-account")
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                                .contentType(MediaType.APPLICATION_JSON)
                                .content("{\"testAccount\":true}"))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.testAccount").value(true));

        mockMvc.perform(
                        put("/api/v1/paper/accounts/" + accountPid + "/test-account")
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                                .contentType(MediaType.APPLICATION_JSON)
                                .content("{\"testAccount\":false}"))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.testAccount").value(false));

        List<PaperAudit> audits = auditsOf(userId, accountPid);
        assertThat(audits).hasSize(2);
        assertThat(audits).extracting(PaperAudit::getAction)
                .containsExactlyInAnyOrder(
                        PaperAudit.ACTION_TEST_ACCOUNT_MARK, PaperAudit.ACTION_TEST_ACCOUNT_UNMARK);
    }

    /** 请求体缺 testAccount：400。 */
    @Test
    void markTestAccount_missingBodyField_returns400() throws Exception {
        String token = loginAccessToken();
        String accountPid = createAccount(token);

        mockMvc.perform(
                        put("/api/v1/paper/accounts/" + accountPid + "/test-account")
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                                .contentType(MediaType.APPLICATION_JSON)
                                .content("{}"))
                .andExpect(status().isBadRequest());
    }

    /** 非本人账户：403。 */
    @Test
    void markTestAccount_otherUser_returns403() throws Exception {
        String token = loginAccessToken();
        String accountPid = createAccount(token);
        String otherToken = registerAndLogin();

        mockMvc.perform(
                        put("/api/v1/paper/accounts/" + accountPid + "/test-account")
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + otherToken)
                                .contentType(MediaType.APPLICATION_JSON)
                                .content("{\"testAccount\":true}"))
                .andExpect(status().isForbidden())
                .andExpect(jsonPath("$.messageZh").value("无权访问该账户"));
    }

    // ------------------------------------------------------------------
    // 5. 强制删除持仓

    /** 非测试账户：403（固定中文文案）。 */
    @Test
    void forceDeletePosition_nonTestAccount_returns403() throws Exception {
        String token = loginAccessToken();
        String accountPid = createAccount(token);
        savePosition(internalId(accountPid), INSTRUMENT_CLOSE, "100", new BigDecimal("10.5"));

        mockMvc.perform(
                        delete("/api/v1/paper/accounts/" + accountPid
                                + "/positions/" + INSTRUMENT_CLOSE)
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + token))
                .andExpect(status().isForbidden())
                .andExpect(jsonPath("$.messageZh")
                        .value("只有测试账户可以强制删除持仓。请先把账户标记为测试账户，或改用「平仓」"));
    }

    /** 测试账户：204、持仓行消失、cash 不变、写一条 POSITION_FORCE_DELETE 审计。 */
    @Test
    void forceDeletePosition_testAccount_deletesRowWritesAuditKeepsCash() throws Exception {
        String token = loginAccessToken();
        String accountPid = createAccount(token);
        Long internalId = internalId(accountPid);
        savePosition(internalId, INSTRUMENT_CLOSE, "1400", new BigDecimal("6.3"));
        markTestAccount(token, accountPid, true);
        BigDecimal cashBefore =
                accountRepository.findByPublicId(UUID.fromString(accountPid)).orElseThrow().getCash();

        mockMvc.perform(
                        delete("/api/v1/paper/accounts/" + accountPid
                                + "/positions/" + INSTRUMENT_CLOSE)
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + token))
                .andExpect(status().isNoContent());

        assertThat(positionRepository.findByAccountIdOrderByInstrumentIdAsc(internalId)).isEmpty();
        Account account = accountRepository.findByPublicId(UUID.fromString(accountPid)).orElseThrow();
        assertThat(account.getCash()).as("强制删除持仓不调整现金").isEqualByComparingTo(cashBefore);

        List<PaperAudit> audits = auditsOf(account.getUserId(), accountPid);
        assertThat(audits).hasSize(2); // 1 标记 + 1 强删
        PaperAudit forceDelete = audits.stream()
                .filter(a -> PaperAudit.ACTION_POSITION_FORCE_DELETE.equals(a.getAction()))
                .findFirst().orElseThrow();
        assertThat(forceDelete.getDetail())
                .contains(INSTRUMENT_CLOSE)
                .contains("1400")
                .contains("6.3")
                .contains("10000");
    }

    /** 测试账户但持仓不存在：404。 */
    @Test
    void forceDeletePosition_missingPosition_returns404() throws Exception {
        String token = loginAccessToken();
        String accountPid = createAccount(token);
        markTestAccount(token, accountPid, true);

        mockMvc.perform(
                        delete("/api/v1/paper/accounts/" + accountPid
                                + "/positions/" + INSTRUMENT_CLOSE)
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + token))
                .andExpect(status().isNotFound())
                .andExpect(jsonPath("$.messageZh").value("该账户没有这个标的的持仓"));
    }

    // ------------------------------------------------------------------
    // 6. 连同持仓删除账户

    /** 非测试账户 force 删除：403。 */
    @Test
    void deleteAccountForce_nonTestAccount_returns403() throws Exception {
        String token = loginAccessToken();
        String accountPid = createAccount(token);
        savePosition(internalId(accountPid), INSTRUMENT_CLOSE, "100", new BigDecimal("10.5"));

        mockMvc.perform(
                        delete("/api/v1/paper/accounts/" + accountPid + "?force=true")
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + token))
                .andExpect(status().isForbidden())
                .andExpect(jsonPath("$.messageZh", containsString("测试账户")));
    }

    /** 测试账户 force 删除：账户 / 持仓 / 订单 / 成交全部删除，审计 = 持仓条数 + 1 条账户级。 */
    @Test
    void deleteAccountForce_testAccount_removesEverything_writesAudits() throws Exception {
        String token = loginAccessToken();
        String accountPid = createAccount(token);
        Long internalId = internalId(accountPid);
        Long userId = accountRepository.findByPublicId(UUID.fromString(accountPid)).orElseThrow().getUserId();
        savePosition(internalId, INSTRUMENT_CLOSE, "1400", new BigDecimal("6.3"));
        savePosition(internalId, INSTRUMENT_PLAIN, "100", new BigDecimal("10.5"));
        saveFilledOrderWithFill(internalId, INSTRUMENT_CLOSE, "100", new BigDecimal("10"), Instant.now());
        markTestAccount(token, accountPid, true);

        mockMvc.perform(
                        delete("/api/v1/paper/accounts/" + accountPid + "?force=true")
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + token))
                .andExpect(status().isNoContent());

        assertThat(accountRepository.findByPublicId(UUID.fromString(accountPid))).isEmpty();
        assertThat(positionRepository.findByAccountIdOrderByInstrumentIdAsc(internalId)).isEmpty();
        assertThat(orderRepository.findByAccountIdOrderByCreatedAtDesc(internalId)).isEmpty();
        assertThat(fillRepository.summarizeByAccountAndInstrument(internalId, INSTRUMENT_CLOSE).getFillCount())
                .as("成交行随订单删除").isZero();

        List<PaperAudit> audits = auditsOf(userId, accountPid);
        // 1 标记 + 2 条 POSITION_FORCE_DELETE + 1 条 ACCOUNT_FORCE_DELETE；账户删除后审计仍可回溯
        assertThat(audits).hasSize(4);
        assertThat(audits).extracting(PaperAudit::getAction).contains(
                PaperAudit.ACTION_ACCOUNT_FORCE_DELETE);
        assertThat(audits).extracting(PaperAudit::getAction)
                .filteredOn(a -> PaperAudit.ACTION_POSITION_FORCE_DELETE.equals(a))
                .hasSize(2);
        PaperAudit accountAudit = audits.stream()
                .filter(a -> PaperAudit.ACTION_ACCOUNT_FORCE_DELETE.equals(a.getAction()))
                .findFirst().orElseThrow();
        assertThat(accountAudit.getDetail())
                .contains("持仓 2 条")
                .contains("订单 1 条");
    }

    /** 测试账户但有 NEW 订单：force 删除仍 409（NEW 检查不跳过）。 */
    @Test
    void deleteAccountForce_withNewOrder_returns409() throws Exception {
        String token = loginAccessToken();
        String accountPid = createAccount(token);
        savePosition(internalId(accountPid), INSTRUMENT_CLOSE, "100", new BigDecimal("10.5"));
        mockMvc.perform(
                        post("/api/v1/paper/orders")
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                                .contentType(MediaType.APPLICATION_JSON)
                                .content(
                                        """
                                        {"accountPublicId":"%s","instrumentId":"%s","side":"BUY",
                                         "quantity":"100","price":"10.5","clientOrderId":"%s"}
                                        """
                                                .formatted(accountPid, INSTRUMENT_CLOSE, UUID.randomUUID())))
                .andExpect(status().isCreated());
        markTestAccount(token, accountPid, true);

        mockMvc.perform(
                        delete("/api/v1/paper/accounts/" + accountPid + "?force=true")
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + token))
                .andExpect(status().isConflict());
    }

    // ------------------------------------------------------------------
    // 7. 普通删除仍有持仓：409 文案含数量与指引

    @Test
    void deleteAccount_withOpenPosition_returns409WithGuidance() throws Exception {
        String token = loginAccessToken();
        String accountPid = createAccount(token);
        savePosition(internalId(accountPid), INSTRUMENT_CLOSE, "100", new BigDecimal("10.5"));

        mockMvc.perform(
                        delete("/api/v1/paper/accounts/" + accountPid)
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + token))
                .andExpect(status().isConflict())
                .andExpect(jsonPath("$.messageZh", containsString("账户仍有持仓（1 条）")))
                .andExpect(jsonPath("$.messageZh", containsString("平仓")))
                .andExpect(jsonPath("$.messageZh", containsString("测试账户")));
    }

    // ------------------------------------------------------------------
    // 8. 审计查询：只看自己、分页 total、时间倒序、size 上限

    @Test
    void auditList_scopedToOwnUser_pagedAndDescending() throws Exception {
        String tokenC = registerAndLogin();
        String accountC1 = createAccount(tokenC);
        String accountC2 = createAccount(tokenC);
        String tokenD = registerAndLogin();

        markTestAccount(tokenC, accountC1, true);
        Thread.sleep(20);
        markTestAccount(tokenC, accountC1, false);
        Thread.sleep(20);
        markTestAccount(tokenC, accountC2, true);

        // 只看自己：D 查不到 C 的审计
        mockMvc.perform(
                        get("/api/v1/paper/audits")
                                .param("accountPublicId", accountC1)
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + tokenD))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.total").value(0))
                .andExpect(jsonPath("$.items", hasSize(0)));

        // 全量：时间倒序（最后写入的 accountC2 在最前），total 正确
        mockMvc.perform(
                        get("/api/v1/paper/audits")
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + tokenC))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.page").value(0))
                .andExpect(jsonPath("$.size").value(20))
                .andExpect(jsonPath("$.total").value(3))
                .andExpect(jsonPath("$.items", hasSize(3)))
                .andExpect(jsonPath("$.items[0].accountPublicId").value(accountC2))
                .andExpect(jsonPath("$.items[0].action").value("TEST_ACCOUNT_MARK"))
                .andExpect(jsonPath("$.items[1].action").value("TEST_ACCOUNT_UNMARK"))
                .andExpect(jsonPath("$.items[2].action").value("TEST_ACCOUNT_MARK"));

        // 按账户过滤：total 2，最新在前
        mockMvc.perform(
                        get("/api/v1/paper/audits")
                                .param("accountPublicId", accountC1)
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + tokenC))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.total").value(2))
                .andExpect(jsonPath("$.items[0].action").value("TEST_ACCOUNT_UNMARK"))
                .andExpect(jsonPath("$.items[1].action").value("TEST_ACCOUNT_MARK"));

        // 分页：size=2 → 第一页 2 条 total 3；第二页 1 条
        mockMvc.perform(
                        get("/api/v1/paper/audits")
                                .param("size", "2")
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + tokenC))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.size").value(2))
                .andExpect(jsonPath("$.total").value(3))
                .andExpect(jsonPath("$.items", hasSize(2)));
        mockMvc.perform(
                        get("/api/v1/paper/audits")
                                .param("page", "1")
                                .param("size", "2")
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + tokenC))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.page").value(1))
                .andExpect(jsonPath("$.total").value(3))
                .andExpect(jsonPath("$.items", hasSize(1)));

        // size 上限 100
        mockMvc.perform(
                        get("/api/v1/paper/audits")
                                .param("size", "500")
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + tokenC))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.size").value(100));
    }

    // ------------------------------------------------------------------
    // 9. listAccounts 返回 testAccount

    @Test
    void listAccounts_returnsTestAccountFlag() throws Exception {
        String token = loginAccessToken();
        String accountPid = createAccount(token);

        assertThat((Boolean) listAccountItem(token, accountPid).get("testAccount"))
                .as("新建账户默认不是测试账户")
                .isEqualTo(false);

        markTestAccount(token, accountPid, true);
        assertThat((Boolean) listAccountItem(token, accountPid).get("testAccount"))
                .as("标记后 listAccounts 返回 testAccount=true")
                .isEqualTo(true);
    }

    /**
     * 权益 = 现金 + 持仓 × 标记价；可用 = 现金 − 未关闭资金桶分配额。
     * 需求 §4.5：账户列表返回权益与可用金额，供列表展示与按权益排序。
     */
    @Test
    void listAccounts_returnsEquityAndAvailable() throws Exception {
        String token = loginAccessToken();
        String accountPid = createAccount(token);
        Long accountId = internalId(accountPid);
        Account account = accountRepository.findById(accountId).orElseThrow();

        // 无持仓、无分配：权益 = 可用 = 现金
        var item = listAccountItem(token, accountPid);
        assertThat(item.get("equity")).isEqualTo("10000");
        assertThat(item.get("available")).isEqualTo("10000");

        // 持仓 1000 @ 6.3，标记价（1d 收盘）6.35 → 权益 = 10000 + 6350 = 16350
        savePosition(accountId, INSTRUMENT_CANDLE, "1000", new BigDecimal("6.3"));
        ensureCandle(INSTRUMENT_CANDLE, new BigDecimal("6.35"));

        Strategy strategy = new Strategy(
                UUID.randomUUID(),
                account.getUserId(),
                "账户列表权益测试策略",
                "CN_STOCK",
                INSTRUMENT_CANDLE,
                "1d",
                "ACTIVE",
                0,
                null,
                Instant.now(),
                Instant.now());
        // execution_json 非空（V11）：权益只用到策略名称，执行配置给「关闭」
        strategy.setExecutionJson(Map.of("mode", "OFF"));
        strategy = strategyRepository.save(strategy);
        strategyAllocationRepository.save(StrategyAllocation.of(
                account.getUserId(),
                accountId,
                strategy.getId(),
                new BigDecimal("4000"),
                StrategyAllocation.ORIGIN_MANUAL));

        item = listAccountItem(token, accountPid);
        assertThat(item.get("equity")).isEqualTo("16350");
        assertThat(item.get("available")).isEqualTo("6000");
    }

    @SuppressWarnings("unchecked")
    private java.util.Map<String, Object> listAccountItem(String token, String accountPid)
            throws Exception {
        MvcResult result =
                mockMvc.perform(
                                get("/api/v1/paper/accounts")
                                        .header(HttpHeaders.AUTHORIZATION, "Bearer " + token))
                        .andExpect(status().isOk())
                        .andReturn();
        var root = jsonMapper.readValue(result.getResponse().getContentAsString(), java.util.Map.class);
        List<java.util.Map<String, Object>> items =
                (List<java.util.Map<String, Object>>) root.get("items");
        return items.stream()
                .filter(item -> accountPid.equals(String.valueOf(item.get("publicId"))))
                .findFirst()
                .orElseThrow();
    }

    // ------------------------------------------------------------------
    // helpers

    private void ensureInstrument(String instrumentId, String name) {
        if (instrumentRepository.findByInstrumentId(instrumentId).isEmpty()) {
            Instant now = Instant.now();
            instrumentRepository.save(new Instrument(
                    instrumentId,
                    AssetClass.CN_STOCK,
                    "CN",
                    instrumentId.substring(instrumentId.lastIndexOf(':') + 1),
                    name,
                    null,
                    "CNY",
                    "SPOT",
                    "ACTIVE",
                    now,
                    now));
        }
    }

    /** 幂等插一根 1d K 线（固定 openTime，唯一键 instrument+venue+interval+openTime）。 */
    private void ensureCandle(String instrumentId, BigDecimal close) {
        boolean exists = candleRepository
                .findByInstrumentIdAndBarIntervalOrderByOpenTimeAsc(instrumentId, "1d")
                .stream()
                .anyMatch(c -> CANDLE_OPEN_TIME.equals(c.getOpenTime()));
        if (exists) {
            return;
        }
        candleRepository.save(new Candle(
                instrumentId,
                "CN",
                "1d",
                CANDLE_OPEN_TIME,
                close,
                close,
                close,
                close,
                BigDecimal.ONE,
                "TEST",
                CANDLE_OPEN_TIME.plusSeconds(3600),
                Instant.now()));
    }

    private void savePosition(Long internalId, String instrumentId, String qty, BigDecimal avgPrice) {
        positionRepository.save(
                new Position(internalId, instrumentId, new BigDecimal(qty), avgPrice, null));
    }

    /** 直接落库 FILLED 订单 + 成交行（与 Python 执行引擎落库形态一致，订单不变更持仓）。 */
    private void saveFilledOrderWithFill(
            Long internalId, String instrumentId, String qty, BigDecimal price, Instant filledAt) {
        Order order = new Order(
                UUID.randomUUID(),
                internalId,
                instrumentId,
                "BUY",
                new BigDecimal(qty),
                price,
                "FILLED",
                "PAPER",
                "cleanup-" + UUID.randomUUID(),
                filledAt.minusSeconds(60),
                filledAt);
        Order saved = orderRepository.save(order);
        fillRepository.save(new Fill(saved.getId(), new BigDecimal(qty), price, BigDecimal.ZERO, filledAt));
    }

    private void saveExecutedPlan(
            Long userId, Long accountId, String instrumentId, String input, Instant createdAt) {
        saveExecutedPlan(userId, accountId, instrumentId, input, createdAt, null, null);
    }

    private void saveExecutedPlan(
            Long userId, Long accountId, String instrumentId, String input, Instant createdAt,
            Long allocationId, Long tradeTaskId) {
        PositionPlan plan = PositionPlan.draft(
                userId,
                accountId,
                instrumentId,
                "PRICE",
                input,
                "{}",
                "{\"pass\":true}");
        plan.moveTo(PositionPlan.Status.EXECUTED);
        plan.setCreatedAt(createdAt);
        plan.setUpdatedAt(createdAt);
        plan.setAllocationId(allocationId);
        plan.setTradeTaskId(tradeTaskId);
        positionPlanRepository.save(plan);
    }

    private Strategy seedStrategy(Long userId) {
        Strategy strategy = new Strategy(
                UUID.randomUUID(), userId, "cleanup-alloc-" + UUID.randomUUID(), "CN_STOCK",
                INSTRUMENT_CLOSE, "1d", "ACTIVE", 0, null, Instant.now(), Instant.now());
        strategy.setExecutionJson(ExecutionConfigFactory.defaultOff());
        return strategyRepository.save(strategy);
    }

    private TradeTask saveTradeTask(Long userId, Long accountId, Long allocationId, String name) {
        Strategy strategy = seedStrategy(userId);
        StrategySubscription subscription = subscriptionRepository.save(new StrategySubscription(
                UUID.randomUUID(), strategy.getId(), userId, INSTRUMENT_CLOSE, "1d", "PAUSED",
                Map.of("mode", "OFF"), Instant.now(), Instant.now()));
        TradeTask task = TradeTask.of(
                UUID.randomUUID(), userId, name, accountId, strategy.getId(),
                subscription.getId(), INSTRUMENT_CLOSE, "1d", new BigDecimal("5000"),
                TradeTask.MODE_AUTO, TradeTask.ORIGIN_MANUAL);
        task.setAllocationId(allocationId);
        return tradeTaskRepository.save(task);
    }

    private Position saveOwnedPosition(
            Long accountId, String instrumentId, String qty, BigDecimal avgPrice,
            Long allocationId, Long tradeTaskId) {
        Position position = new Position(accountId, instrumentId, new BigDecimal(qty), avgPrice, null);
        position.setAllocationId(allocationId);
        position.setTradeTaskId(tradeTaskId);
        return positionRepository.save(position);
    }

    private void saveTradeFill(
            Long accountId, String instrumentId, String qty, Long tradeTaskId, String filledAt) {
        Instant at = Instant.parse(filledAt);
        Order order = new Order(
                UUID.randomUUID(), accountId, instrumentId, "BUY",
                new BigDecimal(qty), new BigDecimal("10.5"), "FILLED", "PAPER",
                "cleanup-trade-" + UUID.randomUUID(), at.minusSeconds(60), at);
        order.setTradeTaskId(tradeTaskId);
        Order saved = orderRepository.save(order);
        fillRepository.save(new Fill(saved.getId(), new BigDecimal(qty),
                new BigDecimal("10.5"), BigDecimal.ZERO, at));
    }

    private void markTestAccount(String token, String accountPid, boolean testAccount) throws Exception {
        mockMvc.perform(
                        put("/api/v1/paper/accounts/" + accountPid + "/test-account")
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                                .contentType(MediaType.APPLICATION_JSON)
                                .content("{\"testAccount\":" + testAccount + "}"))
                .andExpect(status().isOk());
    }

    private List<PaperAudit> auditsOf(Long userId, String accountPid) {
        return new ArrayList<>(paperAuditRepository.findByUserIdAndAccountPublicId(
                userId, UUID.fromString(accountPid), PageRequest.of(0, 100)).getContent());
    }

    private Long internalId(String accountPid) {
        return accountRepository
                .findByPublicId(UUID.fromString(accountPid))
                .orElseThrow()
                .getId();
    }

    private String createAccount(String token) throws Exception {
        MvcResult result =
                mockMvc.perform(
                                post("/api/v1/paper/accounts")
                                        .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                                        .contentType(MediaType.APPLICATION_JSON)
                                        .content("{\"assetClass\":\"CN_STOCK\",\"cash\":\"10000\"}"))
                        .andExpect(status().isCreated())
                        .andReturn();
        return jsonField(result, "publicId");
    }

    /** 注册全新用户（邮箱带 UUID，持久化测试库下不冲突）并返回其 accessToken。 */
    private String registerAndLogin() throws Exception {
        String body =
                "{\"email\":\"cleanup-%s@tradepulse.test\",\"password\":\"secret1\"}"
                        .formatted(UUID.randomUUID());
        MvcResult result =
                mockMvc.perform(
                                post("/api/v1/auth/register")
                                        .contentType(MediaType.APPLICATION_JSON)
                                        .content(body))
                        .andExpect(status().isCreated())
                        .andReturn();
        return jsonField(result, "accessToken");
    }

    private String loginAccessToken() throws Exception {
        MvcResult result =
                mockMvc.perform(
                                post("/api/v1/auth/login")
                                        .contentType(MediaType.APPLICATION_JSON)
                                        .content(
                                                "{\"email\":\"" + SEED_EMAIL
                                                        + "\",\"password\":\"" + SEED_PASSWORD + "\"}"))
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
