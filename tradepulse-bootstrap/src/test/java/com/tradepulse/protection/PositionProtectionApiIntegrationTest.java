package com.tradepulse.protection;

import static org.assertj.core.api.Assertions.assertThat;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.delete;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.get;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.post;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.status;

import java.math.BigDecimal;
import java.time.Instant;
import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.UUID;

import org.junit.jupiter.api.AfterAll;
import org.junit.jupiter.api.AfterEach;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import org.mockito.ArgumentMatchers;
import org.mockito.Mockito;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.boot.webmvc.test.autoconfigure.AutoConfigureMockMvc;
import org.springframework.context.annotation.Import;
import org.springframework.http.HttpHeaders;
import org.springframework.http.HttpStatus;
import org.springframework.http.MediaType;
import org.springframework.test.context.DynamicPropertyRegistry;
import org.springframework.test.context.DynamicPropertySource;
import org.springframework.test.context.bean.override.mockito.MockitoSpyBean;
import org.springframework.test.util.ReflectionTestUtils;
import org.springframework.test.web.servlet.MockMvc;
import org.springframework.test.web.servlet.MvcResult;

import com.tradepulse.exchange.domain.Connection;
import com.tradepulse.exchange.repo.ConnectionRepository;
import com.tradepulse.exchange.service.ExchangeConnectionService;
import com.tradepulse.execution.domain.OrderSubmitIntent;
import com.tradepulse.execution.repo.OrderSubmitIntentRepository;
import com.tradepulse.execution.support.DeepcoinTestServer;
import com.tradepulse.execution.support.RealExecutionFixtureService;
import com.tradepulse.execution.support.RealExecutionFixtureService.Fixture;
import com.tradepulse.paper.domain.Order;
import com.tradepulse.paper.domain.Position;
import com.tradepulse.paper.repo.AccountRepository;
import com.tradepulse.paper.repo.OrderRepository;
import com.tradepulse.paper.repo.PositionRepository;
import com.tradepulse.paper.service.PaperPositionService;
import com.tradepulse.paper.service.PaperService;
import com.tradepulse.position.domain.PositionPlan;
import com.tradepulse.position.dto.response.PlanViews;
import com.tradepulse.position.repo.PositionPlanRepository;
import com.tradepulse.position.service.OrderTokenStore;
import com.tradepulse.position.service.PositionPlanService;
import com.tradepulse.protection.api.InternalProtectionController;
import com.tradepulse.protection.domain.PositionProtection;
import com.tradepulse.protection.domain.ProtectionAction;
import com.tradepulse.protection.domain.ProtectionEvent;
import com.tradepulse.protection.domain.ProtectionLeg;
import com.tradepulse.protection.repo.PositionProtectionRepository;
import com.tradepulse.protection.repo.ProtectionActionRepository;
import com.tradepulse.protection.repo.ProtectionEventRepository;
import com.tradepulse.protection.repo.ProtectionLegRepository;
import com.tradepulse.protection.service.PositionProtectionCloseSupport;
import com.tradepulse.strategy.repo.StrategyRepository;
import com.tradepulse.subscription.repo.StrategySubscriptionRepository;
import com.tradepulse.trade.domain.TradeTask;
import com.tradepulse.trade.repo.TradeTaskRepository;
import com.tradepulse.trade.service.TradeTaskService;
import com.tradepulse.web.ApiException;
import com.tradepulse.web.ErrorCode;

import tools.jackson.databind.JsonNode;
import tools.jackson.databind.json.JsonMapper;

/**
 * R28 保护 API / 兼容 / 动作 / 内部接口集成测试（真实 PostgreSQL / Testcontainers + 回环假 Deepcoin）。
 *
 * <p>覆盖 g) 保护腿 orders 行与 disable/disable+close/账户人工平仓/详情列表兼容；
 * h) 四个动作的鉴权、非法迁移、幂等、审计；i) 内部接口 token/幂等/NO_POSITION/已关闭；
 * j) D3 隔离反例（只平当前任务持仓，其他交易/无归属持仓与订单不变）。
 */
@SpringBootTest
@AutoConfigureMockMvc
@Import(RealExecutionFixtureService.class)
class PositionProtectionApiIntegrationTest {

    private static final String INTERNAL_TOKEN = "r28-api-internal-token";
    private static final DeepcoinTestServer DEEPCOIN = new DeepcoinTestServer().start();
    private static final String BTC = RealExecutionFixtureService.BTC;
    private static final String DEEPCOIN_BTC = "BTC-USDT-SWAP";
    private static final String POS_10_LONG =
            "[{\"instId\":\"BTC-USDT-SWAP\",\"pos\":\"10\",\"posSide\":\"long\"}]";
    private static final String POS_1000_LONG =
            "[{\"instId\":\"BTC-USDT-SWAP\",\"pos\":\"1000\",\"posSide\":\"long\"}]";

    @DynamicPropertySource
    static void properties(DynamicPropertyRegistry registry) {
        registry.add("tradepulse.deepcoin.base-url", () -> DEEPCOIN.baseUrl());
        registry.add("tradepulse.deepcoin.real-submit-armed", () -> "true");
        registry.add("tradepulse.internal-token", () -> INTERNAL_TOKEN);
    }

    @AfterAll
    static void shutdownServer() {
        DEEPCOIN.shutdown();
    }

    @Autowired
    private RealExecutionFixtureService fixtures;
    @Autowired
    private MockMvc mockMvc;
    @Autowired
    private JsonMapper jsonMapper;
    @Autowired
    private TradeTaskService tradeTaskService;
    @Autowired
    private TradeTaskRepository tradeTaskRepository;
    @Autowired
    private PaperService paperService;
    @Autowired
    private ExchangeConnectionService exchangeConnectionService;
    @Autowired
    private AccountRepository accountRepository;
    @Autowired
    private ConnectionRepository connectionRepository;
    @Autowired
    private PositionPlanService positionPlanService;
    @Autowired
    private OrderTokenStore tokenStore;
    @Autowired
    private PositionPlanRepository planRepository;
    @Autowired
    private PositionProtectionRepository protectionRepository;
    @Autowired
    private ProtectionLegRepository legRepository;
    @Autowired
    private ProtectionActionRepository actionRepository;
    @Autowired
    private ProtectionEventRepository eventRepository;
    @Autowired
    private OrderRepository orderRepository;
    @Autowired
    private OrderSubmitIntentRepository intentRepository;
    @Autowired
    private PositionRepository positionRepository;
    @Autowired
    private InternalProtectionController internalController;
    @Autowired
    private PositionProtectionCloseSupport closeSupport;
    @Autowired
    private StrategyRepository strategyRepository;
    @Autowired
    private StrategySubscriptionRepository subscriptionRepository;

    @MockitoSpyBean
    private PaperPositionService paperPositionService;

    @BeforeEach
    void resetServer() {
        DEEPCOIN.reset();
    }

    @AfterEach
    void cleanupSpy() {
        DEEPCOIN.reset();
        Mockito.reset(paperPositionService);
    }

    // ------------------------------------------------------------------
    // seeding helpers

    private Fixture newFixture() {
        DEEPCOIN.reset();
        Fixture f = fixtures.newRealFixture(BTC, "100000", "60000", true, true);
        fixtures.prepareFreshCandle(BTC, "1h", new BigDecimal("100000"));
        return f;
    }

    private Order seedEntryOrder(Fixture f, TradeTask task, Long allocationId, String direction) {
        Instant now = Instant.now();
        Order order = new Order(
                UUID.randomUUID(),
                f.account().getId(),
                task.getInstrumentId(),
                "LONG".equals(direction) ? "BUY" : "SELL",
                new BigDecimal("0.01"),
                new BigDecimal("100000"),
                "FILLED",
                "LIVE",
                "entry-" + UUID.randomUUID(),
                now,
                now);
        order.setOrderType("MARKET");
        order.setAutoExecuted(false);
        order.setDirection(direction);
        order.setPositionEffect("OPEN");
        order.setLeverage(5);
        order.setOrderSource("PLAN");
        order.setAllocationId(allocationId);
        order.setTradeTaskId(task.getId());
        order.setConnectionId(f.connection().getId());
        order.setVenue("DEEPCOIN");
        order.setStrategyId(task.getStrategyId());
        return orderRepository.saveAndFlush(order);
    }

    private PositionProtection seedProtection(
            Fixture f,
            TradeTask task,
            Long allocationId,
            String direction,
            String stop,
            String target,
            String status,
            String fallbackMode) {
        Order entry = seedEntryOrder(f, task, allocationId, direction);
        Instant now = Instant.now();
        PositionProtection protection = new PositionProtection();
        protection.setPublicId(UUID.randomUUID());
        protection.setAccountId(f.account().getId());
        protection.setTradeTaskId(task.getId());
        protection.setAllocationId(allocationId);
        protection.setEntryOrderId(entry.getId());
        protection.setConnectionId(f.connection().getId());
        protection.setInstrumentId(task.getInstrumentId());
        protection.setInstId(DEEPCOIN_BTC);
        protection.setVenue("DEEPCOIN");
        protection.setDirection(direction);
        protection.setEntryPrice(new BigDecimal("100000"));
        protection.setStopPrice(stop == null ? null : new BigDecimal(stop));
        protection.setTakeProfitPrice(target == null ? null : new BigDecimal(target));
        protection.setPlannedQuantity(new BigDecimal("0.01"));
        protection.setContracts(new BigDecimal("10"));
        protection.setContractValue(new BigDecimal("0.001"));
        protection.setLeverage(5);
        protection.setStatus(status);
        protection.setFallbackMode(fallbackMode == null ? "FULL_CLOSE" : fallbackMode);
        protection.setRetryCount(0);
        protection.setMaxRetries(3);
        protection.setCreatedAt(now);
        protection.setUpdatedAt(now);
        return protectionRepository.saveAndFlush(protection);
    }

    private PositionProtection seedProtection(Fixture f, String status) {
        return seedProtection(f, f.task(), f.allocation().getId(), "LONG", "90000", "120000",
                status, "FULL_CLOSE");
    }

    private Position seedPosition(Fixture f, Long allocationId, String direction, String quantity) {
        return fixtures.seedPositionForTask(
                f, f.task(), allocationId, direction, quantity, "100000", 5, "200");
    }

    private ProtectionLeg seedLeg(
            Fixture f, PositionProtection protection, String legType, String clientOrderId) {
        return seedLeg(f, protection, legType, 1, "OPEN", clientOrderId);
    }

    private ProtectionLeg seedLeg(
            Fixture f,
            PositionProtection protection,
            String legType,
            int attemptNo,
            String status,
            String clientOrderId) {
        Instant now = Instant.now();
        ProtectionLeg leg = new ProtectionLeg();
        leg.setProtectionId(protection.getId());
        leg.setLegType(legType);
        leg.setAttemptNo(attemptNo);
        leg.setClientOrderId(clientOrderId);
        leg.setTriggerPrice(new BigDecimal("STOP_LOSS".equals(legType) ? "90000" : "120000"));
        leg.setContracts(new BigDecimal("10"));
        leg.setBaseQuantity(new BigDecimal("0.01"));
        leg.setSide("SELL");
        leg.setPosSide("long");
        leg.setStatus(status);
        leg.setFilledContracts(BigDecimal.ZERO);
        leg.setFeeTotal(BigDecimal.ZERO);
        leg.setRealizedPnl(BigDecimal.ZERO);
        leg.setCreatedAt(now);
        leg.setUpdatedAt(now);
        return legRepository.saveAndFlush(leg);
    }

    private Order seedLegOrder(Fixture f, PositionProtection protection, ProtectionLeg leg) {
        Instant now = Instant.now();
        Order order = new Order(
                UUID.randomUUID(),
                f.account().getId(),
                protection.getInstrumentId(),
                "LONG".equals(protection.getDirection()) ? "SELL" : "BUY",
                leg.getBaseQuantity(),
                leg.getTriggerPrice(),
                "SUBMITTED",
                "LIVE",
                leg.getClientOrderId(),
                now,
                now);
        order.setOrderType("MARKET");
        order.setAutoExecuted(false);
        order.setDirection(protection.getDirection());
        order.setPositionEffect("CLOSE");
        order.setLeverage(protection.getLeverage());
        order.setOrderSource("PROTECTION");
        order.setAllocationId(protection.getAllocationId());
        order.setTradeTaskId(protection.getTradeTaskId());
        order.setConnectionId(protection.getConnectionId());
        order.setVenue("DEEPCOIN");
        order.setStrategyId(f.strategy().getId());
        order.setVenueOrderId("venue-" + leg.getClientOrderId());
        order = orderRepository.saveAndFlush(order);
        leg.setOrderId(order.getId());
        leg.setVenueOrderId(order.getVenueOrderId());
        legRepository.saveAndFlush(leg);
        return order;
    }

    private static String legClientOrderId() {
        return "TPP" + UUID.randomUUID().toString()
                .replace("-", "").substring(0, 12).toUpperCase(Locale.ROOT);
    }

    private MvcResult performAction(
            Fixture f, String taskPublicId, String protectionPublicId, String action, String reason)
            throws Exception {
        return performAction(f, taskPublicId, protectionPublicId, action, reason, null);
    }

    private MvcResult performAction(
            Fixture f,
            String taskPublicId,
            String protectionPublicId,
            String action,
            String reason,
            Boolean acknowledgeUnknownLegs)
            throws Exception {
        Map<String, Object> body = new LinkedHashMap<>();
        body.put("action", action);
        if (reason != null) {
            body.put("reason", reason);
        }
        if (acknowledgeUnknownLegs != null) {
            body.put("acknowledgeUnknownLegs", acknowledgeUnknownLegs);
        }
        return mockMvc.perform(post(
                        "/api/v1/trade-tasks/{taskId}/protections/{protectionId}/actions",
                        taskPublicId, protectionPublicId)
                        .header(HttpHeaders.AUTHORIZATION, "Bearer " + f.token())
                        .contentType(MediaType.APPLICATION_JSON)
                        .content(jsonMapper.writeValueAsString(body)))
                .andReturn();
    }

    private JsonNode getProtectionItem(Fixture f, String taskPublicId, String protectionPublicId)
            throws Exception {
        MvcResult result = mockMvc.perform(
                        get("/api/v1/trade-tasks/{taskId}/protections", taskPublicId)
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + f.token()))
                .andExpect(status().isOk())
                .andReturn();
        JsonNode items = jsonMapper.readTree(result.getResponse().getContentAsString()).get("items");
        for (JsonNode item : items) {
            if (protectionPublicId.equals(item.get("publicId").asString())) {
                return item;
            }
        }
        throw new AssertionError("protection not found in list: " + protectionPublicId);
    }

    private JsonNode performInternal(
            String token, String protectionPublicId, String action, String idempotencyKey)
            throws Exception {
        Map<String, Object> body = new LinkedHashMap<>();
        body.put("protectionPublicId", protectionPublicId);
        body.put("action", action);
        body.put("reason", "system fallback");
        if (idempotencyKey != null) {
            body.put("idempotencyKey", idempotencyKey);
        }
        var request = post("/internal/v1/execution/protections/actions")
                .contentType(MediaType.APPLICATION_JSON)
                .content(jsonMapper.writeValueAsString(body));
        if (token != null) {
            request = request.header("X-Internal-Token", token);
        }
        return jsonMapper.readTree(mockMvc.perform(request)
                .andExpect(status().isOk())
                .andReturn().getResponse().getContentAsString());
    }

    private void stubCloseChainFailure() {
        Mockito.doThrow(new ApiException(
                        ErrorCode.CONFLICT, HttpStatus.CONFLICT, "SIMULATED_CLOSE_FAILURE"))
                .when(paperPositionService)
                .closePositionShareWithPreflight(
                        ArgumentMatchers.any(),
                        ArgumentMatchers.any(),
                        ArgumentMatchers.any(),
                        ArgumentMatchers.any(),
                        ArgumentMatchers.any());
    }

    private List<Order> closeOrdersOf(TradeTask task) {
        return orderRepository.findByTradeTaskId(task.getId()).stream()
                .filter(o -> "CLOSE".equals(o.getPositionEffect()))
                .filter(o -> !"PROTECTION".equalsIgnoreCase(o.getOrderSource()))
                .toList();
    }

    // ------------------------------------------------------------------
    // g) compatibility with disable / close / lists

    @Test
    void g_disableWithoutClose_succeeds_protectionAndLegsAndOrdersUnchanged() {
        Fixture f = newFixture();
        Position position = seedPosition(f, f.allocation().getId(), "LONG", "0.01");
        PositionProtection protection = seedProtection(f, "ATTACHED");
        ProtectionLeg leg = seedLeg(f, protection, "STOP_LOSS", legClientOrderId());
        Order legOrder = seedLegOrder(f, protection, leg);

        var view = tradeTaskService.disable(f.principal(), f.task().getPublicId().toString(), false);

        assertThat(view.enabled()).isFalse();
        PositionProtection after = protectionRepository.findById(protection.getId()).orElseThrow();
        assertThat(after.getStatus()).isEqualTo("ATTACHED");
        assertThat(after.getCancelRequestedAt()).isNull();
        assertThat(after.getFallbackOrderId()).isNull();
        ProtectionLeg legAfter = legRepository.findById(leg.getId()).orElseThrow();
        assertThat(legAfter.getStatus()).isEqualTo("OPEN");
        assertThat(legAfter.getOrderId()).isEqualTo(legOrder.getId());
        Order legOrderAfter = orderRepository.findById(legOrder.getId()).orElseThrow();
        assertThat(legOrderAfter.getStatus()).isEqualTo("SUBMITTED");
        assertThat(legOrderAfter.getOrderSource()).isEqualTo("PROTECTION");
        assertThat(positionRepository.findById(position.getId()).orElseThrow().getQuantity())
                .isEqualByComparingTo("0.01");
        assertThat(DEEPCOIN.tradeWriteRequests()).isZero();
    }

    @Test
    void g_disableWithClose_succeeds_singleCloseOrder_protectionCancelRequested() {
        Fixture f = newFixture();
        seedPosition(f, f.allocation().getId(), "LONG", "0.01");
        PositionProtection protection = seedProtection(f, "ATTACHED");
        ProtectionLeg leg = seedLeg(f, protection, "STOP_LOSS", legClientOrderId());
        Order legOrder = seedLegOrder(f, protection, leg);
        DEEPCOIN.setPositionsJson(POS_10_LONG);

        var view = tradeTaskService.disable(f.principal(), f.task().getPublicId().toString(), true);

        assertThat(view.enabled()).isFalse();
        List<Order> closeOrders = closeOrdersOf(f.task());
        assertThat(closeOrders).hasSize(1);
        Order close = closeOrders.get(0);
        assertThat(close.getOrderType()).isEqualTo("MARKET");
        assertThat(close.getPositionEffect()).isEqualTo("CLOSE");
        assertThat(close.getQuantity()).isEqualByComparingTo("0.01");
        assertThat(close.getTradeTaskId()).isEqualTo(f.task().getId());
        assertThat(close.getOrderSource()).isNotEqualTo("PROTECTION");
        List<OrderSubmitIntent> intents = intentRepository.findByTradeTaskId(f.task().getId());
        assertThat(intents).hasSize(1);
        assertThat(intents.get(0).getOrderId()).isEqualTo(close.getId());
        assertThat(intents.get(0).getState()).isEqualTo("PENDING");
        PositionProtection after = protectionRepository.findById(protection.getId()).orElseThrow();
        assertThat(after.getCancelRequestedAt()).isNotNull();
        assertThat(orderRepository.findById(legOrder.getId()).orElseThrow().getStatus())
                .isEqualTo("SUBMITTED");
        assertThat(DEEPCOIN.tradeWriteRequests()).isZero();
    }

    @Test
    void g_accountManualClose_succeeds_singleCloseOrder_protectionCancelRequested() throws Exception {
        Fixture f = newFixture();
        Position position = seedPosition(f, f.allocation().getId(), "LONG", "0.01");
        PositionProtection protection = seedProtection(f, "ATTACHED");
        ProtectionLeg leg = seedLeg(f, protection, "TAKE_PROFIT", legClientOrderId());
        Order legOrder = seedLegOrder(f, protection, leg);
        DEEPCOIN.setPositionsJson(POS_10_LONG);

        mockMvc.perform(post("/api/v1/paper/accounts/{accountId}/positions/{instrumentId}/close",
                        f.account().getPublicId(), BTC)
                        .header(HttpHeaders.AUTHORIZATION, "Bearer " + f.token())
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("{\"positionId\":" + position.getId() + ",\"direction\":\"LONG\"}"))
                .andExpect(status().isCreated());

        List<Order> closeOrders = closeOrdersOf(f.task());
        assertThat(closeOrders).hasSize(1);
        assertThat(closeOrders.get(0).getOrderType()).isEqualTo("MARKET");
        assertThat(closeOrders.get(0).getPositionEffect()).isEqualTo("CLOSE");
        PositionProtection after = protectionRepository.findById(protection.getId()).orElseThrow();
        assertThat(after.getCancelRequestedAt()).isNotNull();
        assertThat(after.getStatus()).isEqualTo("ATTACHED");
        assertThat(orderRepository.findById(legOrder.getId()).orElseThrow().getStatus())
                .isEqualTo("SUBMITTED");
        assertThat(DEEPCOIN.tradeWriteRequests()).isZero();
    }

    @Test
    void g_reverseSignalClose_succeeds_withProtectionLegOrder_andMarksCancelRequested() throws Exception {
        Fixture f = newFixture();
        seedPosition(f, f.allocation().getId(), "LONG", "0.01");
        PositionProtection protection = seedProtection(f, "ATTACHED");
        ProtectionLeg leg = seedLeg(f, protection, "STOP_LOSS", legClientOrderId());
        Order legOrder = seedLegOrder(f, protection, leg);
        DEEPCOIN.setPositionsJson(POS_10_LONG);

        String input = "{\"side\":\"SHORT\",\"entry\":\"100000\",\"stop\":\"105000\","
                + "\"target\":\"90000\",\"leverage\":5,\"period\":\"INTRADAY\"}";
        String computed = "{\"qty\":\"0.01\",\"notional\":\"1000\"}";
        PositionPlan plan = PositionPlan.draft(
                f.user().getId(), f.account().getId(), BTC, "PRICE", input, computed,
                "{\"allowed\":true,\"checks\":[],\"suggestions\":[]}");
        plan.setStrategyId(f.strategy().getId());
        plan.setSubscriptionId(f.subscription().getId());
        plan.setTradeTaskId(f.task().getId());
        plan.setAllocationId(f.allocation().getId());
        plan.setOrigin(PositionPlan.Origin.SIGNAL.name());
        plan.setExecutionMode("LIVE");
        plan.moveTo(PositionPlan.Status.APPROVED);
        Instant now = Instant.now();
        plan.setApprovedBy(f.user().getId());
        plan.setApprovedAt(now);
        plan.setExpiresAt(now.plusSeconds(3600));
        plan = planRepository.saveAndFlush(plan);
        String token = tokenStore.issue(
                f.user().getId(), f.account().getId(), BTC, "SHORT",
                new BigDecimal("0.01"), new BigDecimal("100000"));

        PlanViews.Plan executed =
                positionPlanService.execute(f.principal(), plan.getPublicId().toString(), token);

        assertThat(executed.status()).isEqualTo("EXECUTED");
        assertThat(executed.executionNote()).contains("反向信号：仅平仓");
        List<Order> closeOrders = closeOrdersOf(f.task());
        assertThat(closeOrders).hasSize(1);
        assertThat(closeOrders.get(0).getPositionEffect()).isEqualTo("CLOSE");
        assertThat(closeOrders.get(0).getDirection()).isEqualTo("LONG");
        assertThat(closeOrders.get(0).getSide()).isEqualTo("SELL");
        assertThat(closeOrders.get(0).getQuantity()).isEqualByComparingTo("0.01");
        assertThat(closeOrders.get(0).getPublicId().toString()).isEqualTo(executed.orderPublicId());
        PositionProtection after = protectionRepository.findById(protection.getId()).orElseThrow();
        assertThat(after.getCancelRequestedAt()).isNotNull();
        assertThat(orderRepository.findById(legOrder.getId()).orElseThrow().getStatus())
                .isEqualTo("SUBMITTED");
        assertThat(DEEPCOIN.tradeWriteRequests()).isZero();
    }

    @Test
    void g_tradeDetailOrdersAndOrderList_includeProtectionLegOrder_without500() throws Exception {
        Fixture f = newFixture();
        PositionProtection protection = seedProtection(f, "ATTACHED");
        ProtectionLeg leg = seedLeg(f, protection, "STOP_LOSS", legClientOrderId());
        Order legOrder = seedLegOrder(f, protection, leg);

        MvcResult detailOrders = mockMvc.perform(
                        get("/api/v1/trade-tasks/{id}/orders", f.task().getPublicId())
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + f.token())
                                .param("page", "0").param("size", "50"))
                .andExpect(status().isOk())
                .andReturn();
        JsonNode orderItems = jsonMapper.readTree(detailOrders.getResponse().getContentAsString())
                .get("items");
        JsonNode legItem = null;
        for (JsonNode item : orderItems) {
            if (legOrder.getPublicId().toString().equals(item.get("publicId").asString())) {
                legItem = item;
            }
        }
        assertThat(legItem).as("交易详情订单接口应包含保护腿 orders 行").isNotNull();
        assertThat(legItem.get("orderSource").asString()).isEqualTo("PROTECTION");
        assertThat(legItem.get("orderType").asString()).isEqualTo("MARKET");
        assertThat(legItem.get("status").asString()).isEqualTo("SUBMITTED");
        assertThat(legItem.get("positionEffect").asString()).isEqualTo("CLOSE");

        MvcResult paperOrders = mockMvc.perform(get("/api/v1/paper/orders")
                        .header(HttpHeaders.AUTHORIZATION, "Bearer " + f.token())
                        .param("accountPublicId", f.account().getPublicId().toString()))
                .andExpect(status().isOk())
                .andReturn();
        JsonNode paperItems = jsonMapper.readTree(paperOrders.getResponse().getContentAsString())
                .get("items");
        boolean found = false;
        for (JsonNode item : paperItems) {
            if (legOrder.getPublicId().toString().equals(item.get("publicId").asString())) {
                found = true;
                assertThat(item.get("orderSource").asString()).isEqualTo("PROTECTION");
                assertThat(item.get("orderType").asString()).isEqualTo("MARKET");
            }
        }
        assertThat(found).as("订单列表应包含保护腿 orders 行且不 500").isTrue();

        mockMvc.perform(get("/api/v1/trade-tasks")
                        .header(HttpHeaders.AUTHORIZATION, "Bearer " + f.token()))
                .andExpect(status().isOk());
        assertThat(DEEPCOIN.tradeWriteRequests()).isZero();
    }

    // ------------------------------------------------------------------
    // h) REST actions

    @Test
    void h_actionsAuthOwnershipAndValidation() throws Exception {
        Fixture f = newFixture();
        PositionProtection protection = seedProtection(f, "ATTACHED");
        String url = "/api/v1/trade-tasks/" + f.task().getPublicId()
                + "/protections/" + protection.getPublicId() + "/actions";

        mockMvc.perform(post(url).contentType(MediaType.APPLICATION_JSON)
                        .content("{\"action\":\"REARM\"}"))
                .andExpect(status().isUnauthorized());

        var other = fixtures.newUser();
        mockMvc.perform(post(url)
                        .header(HttpHeaders.AUTHORIZATION, "Bearer " + fixtures.tokenOf(other))
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("{\"action\":\"REARM\"}"))
                .andExpect(status().isNotFound());

        MvcResult unknown = mockMvc.perform(post(url)
                        .header(HttpHeaders.AUTHORIZATION, "Bearer " + f.token())
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("{\"action\":\"BOGUS\"}"))
                .andExpect(status().isBadRequest())
                .andReturn();
        assertThat(jsonMapper.readTree(unknown.getResponse().getContentAsString())
                .get("code").asString()).isEqualTo("VALIDATION_ERROR");

        MvcResult longReason = mockMvc.perform(post(url)
                        .header(HttpHeaders.AUTHORIZATION, "Bearer " + f.token())
                        .contentType(MediaType.APPLICATION_JSON)
                        .content(jsonMapper.writeValueAsString(
                                Map.of("action", "REARM", "reason", "x".repeat(501)))))
                .andExpect(status().isBadRequest())
                .andReturn();
        assertThat(jsonMapper.readTree(longReason.getResponse().getContentAsString())
                .get("code").asString()).isEqualTo("VALIDATION_ERROR");

        // 保护不属于该任务 → 404
        TradeTask secondTask = fixtures.newSecondaryRealTask(f);
        PositionProtection otherProtection = seedProtection(
                f, secondTask, null, "LONG", "90000", "120000", "ATTACHED", "FULL_CLOSE");
        MvcResult wrongTask = performAction(
                f, f.task().getPublicId().toString(),
                otherProtection.getPublicId().toString(), "REARM", null);
        assertThat(wrongTask.getResponse().getStatus()).isEqualTo(404);
        assertThat(DEEPCOIN.tradeWriteRequests()).isZero();
    }

    @Test
    void h_actionTransitionsAndAuditRows() throws Exception {
        Fixture f = newFixture();
        seedPosition(f, f.allocation().getId(), "LONG", "0.01");
        PositionProtection protection = seedProtection(f, "ATTACHED");
        long protectionId = protection.getId();

        // REARM 在 ATTACHED 非法 → 409 PROTECTION_STATE_INVALID
        MvcResult rearmInvalid = performAction(f, f.task().getPublicId().toString(),
                protection.getPublicId().toString(), "REARM", "bad state");
        assertThat(rearmInvalid.getResponse().getStatus()).isEqualTo(409);
        JsonNode rearmError = jsonMapper.readTree(rearmInvalid.getResponse().getContentAsString());
        assertThat(rearmError.get("message").asString()).isEqualTo("PROTECTION_STATE_INVALID");
        assertThat(rearmError.get("code").asString()).isEqualTo("CONFLICT");
        assertThat(actionRepository.findByProtectionIdOrderByIdDesc(protectionId))
                .anySatisfy(a -> {
                    assertThat(a.getAction()).isEqualTo("REARM");
                    assertThat(a.getStatus()).isEqualTo("REJECTED");
                    assertThat(a.getErrorCode()).isEqualTo("PROTECTION_STATE_INVALID");
                });
        assertThat(eventRepository.findByProtectionIdOrderByIdAsc(protectionId))
                .anySatisfy(e -> assertThat(e.getEventType()).isEqualTo("manual_action_rejected"));

        // MARK_RESOLVED 持仓 > 0 → 409 POSITION_OPEN
        MvcResult resolvedOpen = performAction(f, f.task().getPublicId().toString(),
                protection.getPublicId().toString(), "MARK_RESOLVED", "still open");
        assertThat(resolvedOpen.getResponse().getStatus()).isEqualTo(409);
        assertThat(jsonMapper.readTree(resolvedOpen.getResponse().getContentAsString())
                .get("message").asString()).isEqualTo("POSITION_OPEN");

        // ACCEPT_ALERT_ONLY：ATTACHED 保持原状态、fallback_mode 改 ALERT_ONLY
        MvcResult accept = performAction(f, f.task().getPublicId().toString(),
                protection.getPublicId().toString(), "ACCEPT_ALERT_ONLY", "watch only");
        assertThat(accept.getResponse().getStatus()).isEqualTo(200);
        JsonNode acceptBody = jsonMapper.readTree(accept.getResponse().getContentAsString());
        assertThat(acceptBody.get("action").asString()).isEqualTo("ACCEPT_ALERT_ONLY");
        assertThat(acceptBody.get("outcome").asString()).isEqualTo("ALERT_ONLY_ACCEPTED");
        assertThat(acceptBody.get("statusBefore").asString()).isEqualTo("ATTACHED");
        assertThat(acceptBody.get("statusAfter").asString()).isEqualTo("ATTACHED");
        assertThat(acceptBody.get("protection").get("fallbackMode").asString())
                .isEqualTo("ALERT_ONLY");
        assertThat(acceptBody.get("protection").get("status").asString()).isEqualTo("ATTACHED");
        PositionProtection afterAccept = protectionRepository.findById(protectionId).orElseThrow();
        assertThat(afterAccept.getFallbackMode()).isEqualTo("ALERT_ONLY");
        assertThat(afterAccept.getStatus()).isEqualTo("ATTACHED");

        // 构造 MANUAL_REVIEW + 历史错误/重试字段，REARM 成功并复位字段
        afterAccept.setStatus("MANUAL_REVIEW");
        afterAccept.setRetryCount(2);
        afterAccept.setNextRetryAt(null);
        afterAccept.setLastError("OLD_ERROR");
        afterAccept.setLastDetail("old detail");
        protectionRepository.saveAndFlush(afterAccept);
        MvcResult rearm = performAction(f, f.task().getPublicId().toString(),
                protection.getPublicId().toString(), "REARM", "retry now");
        assertThat(rearm.getResponse().getStatus()).isEqualTo(200);
        JsonNode rearmBody = jsonMapper.readTree(rearm.getResponse().getContentAsString());
        assertThat(rearmBody.get("outcome").asString()).isEqualTo("REARMED");
        assertThat(rearmBody.get("statusBefore").asString()).isEqualTo("MANUAL_REVIEW");
        assertThat(rearmBody.get("statusAfter").asString()).isEqualTo("ATTACHING");
        assertThat(rearmBody.get("protection").get("status").asString()).isEqualTo("ATTACHING");
        assertThat(rearmBody.get("protection").get("retryCount").asInt()).isZero();
        assertThat(rearmBody.get("protection").get("nextRetryAt").isNull()).isFalse();
        assertThat(rearmBody.get("protection").get("lastError").isNull()).isTrue();
        assertThat(rearmBody.get("protection").get("lastDetail").isNull()).isTrue();
        PositionProtection afterRearm = protectionRepository.findById(protectionId).orElseThrow();
        assertThat(afterRearm.getRetryCount()).isZero();
        assertThat(afterRearm.getNextRetryAt()).isNotNull();
        assertThat(afterRearm.getLastError()).isNull();
        assertThat(afterRearm.getLastDetail()).isNull();

        List<ProtectionAction> actions =
                actionRepository.findByProtectionIdOrderByIdDesc(protectionId);
        assertThat(actions).hasSize(4);
        assertThat(actions.stream().filter(a -> "APPLIED".equals(a.getStatus())).count())
                .isEqualTo(2);
        assertThat(actions.stream().filter(a -> "REJECTED".equals(a.getStatus())).count())
                .isEqualTo(2);
        assertThat(actions.stream().map(ProtectionAction::getActor))
                .allMatch(a -> a.equals("user:" + f.user().getPublicId()));
        List<ProtectionEvent> events = eventRepository.findByProtectionIdOrderByIdAsc(protectionId);
        assertThat(events.stream().map(ProtectionEvent::getEventType))
                .contains("manual_action_rejected", "alert_only_accepted", "manual_action_applied");
        assertThat(events.stream().filter(e -> "manual_action_applied".equals(e.getEventType()))
                .count()).isEqualTo(1);
        assertThat(DEEPCOIN.tradeWriteRequests()).isZero();
    }

    @Test
    void h_acceptAlertOnlyFromPending_movesToAlertOnly() throws Exception {
        Fixture f = newFixture();
        PositionProtection protection = seedProtection(
                f, f.task(), f.allocation().getId(), "LONG", "90000", "120000", "PENDING", "FULL_CLOSE");

        MvcResult result = performAction(f, f.task().getPublicId().toString(),
                protection.getPublicId().toString(), "ACCEPT_ALERT_ONLY", null);

        assertThat(result.getResponse().getStatus()).isEqualTo(200);
        JsonNode body = jsonMapper.readTree(result.getResponse().getContentAsString());
        assertThat(body.get("outcome").asString()).isEqualTo("ALERT_ONLY_ACCEPTED");
        assertThat(body.get("statusBefore").asString()).isEqualTo("PENDING");
        assertThat(body.get("statusAfter").asString()).isEqualTo("ALERT_ONLY");
        PositionProtection after = protectionRepository.findById(protection.getId()).orElseThrow();
        assertThat(after.getStatus()).isEqualTo("ALERT_ONLY");
        assertThat(after.getFallbackMode()).isEqualTo("ALERT_ONLY");
    }

    @Test
    void h_rearmEmptyPosition_markResolvedAndAlreadyClosed_andFallbackInFlight() throws Exception {
        Fixture f = newFixture();
        PositionProtection protection = seedProtection(
                f, f.task(), f.allocation().getId(), "LONG", "90000", "120000", "ALERT_ONLY", "FULL_CLOSE");
        long protectionId = protection.getId();
        // 无持仓：REARM → 409 POSITION_EMPTY
        MvcResult rearmEmpty = performAction(f, f.task().getPublicId().toString(),
                protection.getPublicId().toString(), "REARM", null);
        assertThat(rearmEmpty.getResponse().getStatus()).isEqualTo(409);
        assertThat(jsonMapper.readTree(rearmEmpty.getResponse().getContentAsString())
                .get("message").asString()).isEqualTo("POSITION_EMPTY");

        // 无持仓：MARK_RESOLVED → CLOSED
        MvcResult resolved = performAction(f, f.task().getPublicId().toString(),
                protection.getPublicId().toString(), "MARK_RESOLVED", "done");
        assertThat(resolved.getResponse().getStatus()).isEqualTo(200);
        JsonNode resolvedBody = jsonMapper.readTree(resolved.getResponse().getContentAsString());
        assertThat(resolvedBody.get("outcome").asString()).isEqualTo("RESOLVED");
        assertThat(resolvedBody.get("statusAfter").asString()).isEqualTo("CLOSED");
        PositionProtection afterResolve = protectionRepository.findById(protectionId).orElseThrow();
        assertThat(afterResolve.getStatus()).isEqualTo("CLOSED");
        assertThat(afterResolve.getClosedAt()).isNotNull();
        assertThat(afterResolve.getCancelRequestedAt()).isNotNull();
        assertThat(eventRepository.findByProtectionIdOrderByIdAsc(protectionId))
                .anySatisfy(e -> {
                    assertThat(e.getEventType()).isEqualTo("closed");
                    assertThat(jsonMapper.readTree(e.getDetail()).get("manual").asBoolean()).isTrue();
                });

        // 已终态：MARK_RESOLVED → ALREADY_CLOSED；ACCEPT_ALERT_ONLY → 409
        MvcResult resolvedAgain = performAction(f, f.task().getPublicId().toString(),
                protection.getPublicId().toString(), "MARK_RESOLVED", null);
        assertThat(resolvedAgain.getResponse().getStatus()).isEqualTo(200);
        assertThat(jsonMapper.readTree(resolvedAgain.getResponse().getContentAsString())
                .get("outcome").asString()).isEqualTo("ALREADY_CLOSED");
        MvcResult acceptClosed = performAction(f, f.task().getPublicId().toString(),
                protection.getPublicId().toString(), "ACCEPT_ALERT_ONLY", null);
        assertThat(acceptClosed.getResponse().getStatus()).isEqualTo(409);
        assertThat(jsonMapper.readTree(acceptClosed.getResponse().getContentAsString())
                .get("message").asString()).isEqualTo("PROTECTION_STATE_INVALID");

        // REARM 在途兜底平仓 → 409 FALLBACK_IN_FLIGHT
        Fixture f2 = newFixture();
        seedPosition(f2, f2.allocation().getId(), "LONG", "0.01");
        PositionProtection inFlight = seedProtection(f2, "MANUAL_REVIEW");
        OrderSubmitIntent fallbackIntent = fixtures.seedOrderAndIntentForTask(
                f2, f2.task(), f2.allocation().getId(), "PENDING", "LONG", "CLOSE",
                new BigDecimal("0.01"), new BigDecimal("100000"), new BigDecimal("200"));
        inFlight.setFallbackOrderId(fallbackIntent.getOrderId());
        protectionRepository.saveAndFlush(inFlight);
        MvcResult inFlightResult = performAction(f2, f2.task().getPublicId().toString(),
                inFlight.getPublicId().toString(), "REARM", null);
        assertThat(inFlightResult.getResponse().getStatus()).isEqualTo(409);
        assertThat(jsonMapper.readTree(inFlightResult.getResponse().getContentAsString())
                .get("message").asString()).isEqualTo("FALLBACK_IN_FLIGHT");
    }

    @Test
    void h_fallbackCloseTwice_singleCloseOrderAndIntent_andAudit() throws Exception {
        Fixture f = newFixture();
        Position position = seedPosition(f, f.allocation().getId(), "LONG", "0.01");
        PositionProtection protection = seedProtection(f, "ATTACHED");
        long protectionId = protection.getId();
        DEEPCOIN.setPositionsJson(POS_10_LONG);

        MvcResult first = performAction(f, f.task().getPublicId().toString(),
                protection.getPublicId().toString(), "FALLBACK_CLOSE", "manual test");
        assertThat(first.getResponse().getStatus()).isEqualTo(200);
        JsonNode firstBody = jsonMapper.readTree(first.getResponse().getContentAsString());
        assertThat(firstBody.get("action").asString()).isEqualTo("FALLBACK_CLOSE");
        assertThat(firstBody.get("outcome").asString()).isEqualTo("CLOSE_SUBMITTED");
        assertThat(firstBody.get("statusBefore").asString()).isEqualTo("ATTACHED");
        assertThat(firstBody.get("statusAfter").asString()).isEqualTo("FALLBACK_CLOSE");
        String firstOrderPublicId = firstBody.get("orderPublicId").asString();
        assertThat(firstOrderPublicId).isNotBlank();
        assertThat(firstBody.get("protection").get("status").asString()).isEqualTo("FALLBACK_CLOSE");
        assertThat(firstBody.get("protection").get("fallbackOrderPublicId").asString())
                .isEqualTo(firstOrderPublicId);
        assertThat(firstBody.get("protection").get("fallbackRequestedAt").isNull()).isFalse();
        assertThat(firstBody.get("protection").get("cancelRequestedAt").isNull()).isFalse();

        List<Order> closeOrders = closeOrdersOf(f.task());
        assertThat(closeOrders).hasSize(1);
        Order close = closeOrders.get(0);
        assertThat(close.getPublicId().toString()).isEqualTo(firstOrderPublicId);
        assertThat(close.getOrderType()).isEqualTo("MARKET");
        assertThat(close.getPositionEffect()).isEqualTo("CLOSE");
        assertThat(close.getDirection()).isEqualTo("LONG");
        assertThat(close.getSide()).isEqualTo("SELL");
        assertThat(close.getQuantity()).isEqualByComparingTo("0.01");
        assertThat(close.getTradeTaskId()).isEqualTo(f.task().getId());
        assertThat(close.getAllocationId()).isEqualTo(position.getAllocationId());
        List<OrderSubmitIntent> intents = intentRepository.findByTradeTaskId(f.task().getId());
        assertThat(intents).hasSize(1);
        assertThat(intents.get(0).getOrderId()).isEqualTo(close.getId());
        assertThat(intents.get(0).getPositionEffect()).isEqualTo("CLOSE");
        assertThat(intents.get(0).getState()).isEqualTo("PENDING");
        assertThat(intents.get(0).getContracts()).isEqualByComparingTo("10");
        assertThat(intents.get(0).getClientOrderId()).matches("^TP[A-Z0-9]{18}$");

        // 第二次调用：幂等 EXISTING_CLOSE，不再出第二张平仓单
        MvcResult second = performAction(f, f.task().getPublicId().toString(),
                protection.getPublicId().toString(), "FALLBACK_CLOSE", "manual test again");
        assertThat(second.getResponse().getStatus()).isEqualTo(200);
        JsonNode secondBody = jsonMapper.readTree(second.getResponse().getContentAsString());
        assertThat(secondBody.get("outcome").asString()).isEqualTo("EXISTING_CLOSE");
        assertThat(secondBody.get("statusBefore").asString()).isEqualTo("FALLBACK_CLOSE");
        assertThat(secondBody.get("statusAfter").asString()).isEqualTo("FALLBACK_CLOSE");
        assertThat(secondBody.get("orderPublicId").asString()).isEqualTo(firstOrderPublicId);
        assertThat(closeOrdersOf(f.task())).hasSize(1);
        assertThat(intentRepository.findByTradeTaskId(f.task().getId())).hasSize(1);
        PositionProtection after = protectionRepository.findById(protectionId).orElseThrow();
        assertThat(after.getStatus()).isEqualTo("FALLBACK_CLOSE");
        assertThat(after.getFallbackOrderId()).isEqualTo(close.getId());

        // ACCEPT_ALERT_ONLY 在 FALLBACK_CLOSE → 409 FALLBACK_IN_FLIGHT
        MvcResult accept = performAction(f, f.task().getPublicId().toString(),
                protection.getPublicId().toString(), "ACCEPT_ALERT_ONLY", null);
        assertThat(accept.getResponse().getStatus()).isEqualTo(409);
        assertThat(jsonMapper.readTree(accept.getResponse().getContentAsString())
                .get("message").asString()).isEqualTo("FALLBACK_IN_FLIGHT");

        List<ProtectionAction> actions = actionRepository.findByProtectionIdOrderByIdDesc(protectionId);
        assertThat(actions.stream().filter(a -> "FALLBACK_CLOSE".equals(a.getAction())).count())
                .isEqualTo(2);
        assertThat(actions.stream().filter(a -> "FALLBACK_CLOSE".equals(a.getAction()))
                .allMatch(a -> "APPLIED".equals(a.getStatus()))).isTrue();
        assertThat(actions.stream().filter(a -> "ACCEPT_ALERT_ONLY".equals(a.getAction())))
                .anySatisfy(a -> assertThat(a.getStatus()).isEqualTo("REJECTED"));
        assertThat(actions.stream().map(ProtectionAction::getActor))
                .allMatch(a -> a.equals("user:" + f.user().getPublicId()));
        List<ProtectionEvent> events = eventRepository.findByProtectionIdOrderByIdAsc(protectionId);
        assertThat(events.stream().filter(e -> "fallback_submitted".equals(e.getEventType()))
                .count()).isEqualTo(1);
        // R29 C5/F-55：EXISTING_CLOSE 写 fallback_existing_close，不再用 manual_action_applied。
        assertThat(events.stream().filter(e -> "fallback_existing_close".equals(e.getEventType()))
                .count()).isEqualTo(1);
        assertThat(events.stream().anyMatch(e -> "manual_action_applied".equals(e.getEventType())))
                .isFalse();
        assertThat(events.stream().filter(e -> "manual_action_rejected".equals(e.getEventType()))
                .count()).isEqualTo(1);
        assertThat(DEEPCOIN.tradeWriteRequests()).isZero();
    }

    @Test
    void h_fallbackCloseNoPosition_andAlreadyClosed() throws Exception {
        Fixture f = newFixture();
        PositionProtection protection = seedProtection(f, "ATTACHED");

        MvcResult noPos = performAction(f, f.task().getPublicId().toString(),
                protection.getPublicId().toString(), "FALLBACK_CLOSE", null);
        assertThat(noPos.getResponse().getStatus()).isEqualTo(200);
        JsonNode noPosBody = jsonMapper.readTree(noPos.getResponse().getContentAsString());
        assertThat(noPosBody.get("outcome").asString()).isEqualTo("NO_POSITION");
        assertThat(noPosBody.get("statusBefore").asString()).isEqualTo("ATTACHED");
        assertThat(noPosBody.get("statusAfter").asString()).isEqualTo("ATTACHED");
        assertThat(noPosBody.get("orderPublicId").isNull()).isTrue();
        assertThat(closeOrdersOf(f.task())).isEmpty();

        // R29 C2：NO_POSITION 动作行 REJECTED、保护状态不变、事件 fallback_no_position
        List<ProtectionAction> noPosActions =
                actionRepository.findByProtectionIdOrderByIdDesc(protection.getId());
        assertThat(noPosActions).hasSize(1);
        assertThat(noPosActions.get(0).getStatus()).isEqualTo("REJECTED");
        assertThat(noPosActions.get(0).getErrorCode()).isEqualTo("NO_POSITION");
        PositionProtection unchanged = protectionRepository.findById(protection.getId()).orElseThrow();
        assertThat(unchanged.getStatus()).isEqualTo("ATTACHED");
        List<ProtectionEvent> noPosEvents =
                eventRepository.findByProtectionIdOrderByIdAsc(protection.getId());
        assertThat(noPosEvents).extracting(ProtectionEvent::getEventType)
                .containsExactly("fallback_no_position");

        PositionProtection closed = protectionRepository.findById(protection.getId()).orElseThrow();
        closed.setStatus("CLOSED");
        protectionRepository.saveAndFlush(closed);
        MvcResult already = performAction(f, f.task().getPublicId().toString(),
                protection.getPublicId().toString(), "FALLBACK_CLOSE", null);
        assertThat(already.getResponse().getStatus()).isEqualTo(200);
        JsonNode alreadyBody = jsonMapper.readTree(already.getResponse().getContentAsString());
        assertThat(alreadyBody.get("outcome").asString()).isEqualTo("ALREADY_CLOSED");
        assertThat(alreadyBody.get("orderPublicId").isNull()).isTrue();
        assertThat(closeOrdersOf(f.task())).isEmpty();
        List<ProtectionAction> closedActions =
                actionRepository.findByProtectionIdOrderByIdDesc(protection.getId());
        assertThat(closedActions).hasSize(2);
        assertThat(closedActions.get(0).getStatus()).isEqualTo("REJECTED");
        assertThat(closedActions.get(0).getErrorCode()).isEqualTo("ALREADY_CLOSED");
        assertThat(eventRepository.findByProtectionIdOrderByIdAsc(protection.getId())
                .stream().map(ProtectionEvent::getEventType))
                .containsExactly("fallback_no_position", "fallback_already_closed");
    }

    @Test
    void h_fallbackCloseVenueMismatch_retryableRecordsRejectionAndKeepsState() throws Exception {
        Fixture f = newFixture();
        seedPosition(f, f.allocation().getId(), "LONG", "0.01");
        PositionProtection protection = seedProtection(f, "ATTACHED");
        // 交易所持仓与本地不一致 → verifyClosePositions 失败（R29 C2：retryable；REST 留审计）
        DEEPCOIN.setPositionsJson(
                "[{\"instId\":\"BTC-USDT-SWAP\",\"pos\":\"5\",\"posSide\":\"long\"}]");

        MvcResult result = performAction(f, f.task().getPublicId().toString(),
                protection.getPublicId().toString(), "FALLBACK_CLOSE", "force");

        assertThat(result.getResponse().getStatus()).isEqualTo(409);
        JsonNode body = jsonMapper.readTree(result.getResponse().getContentAsString());
        assertThat(body.get("message").asString()).isEqualTo("VENUE_POSITION_MISMATCH");
        PositionProtection after = protectionRepository.findById(protection.getId()).orElseThrow();
        assertThat(after.getStatus()).isEqualTo("ATTACHED");
        assertThat(after.getLastError()).isNull();
        assertThat(after.getLastDetail()).isNull();
        assertThat(after.getCancelRequestedAt()).isNull();
        List<ProtectionAction> actions =
                actionRepository.findByProtectionIdOrderByIdDesc(protection.getId());
        assertThat(actions).hasSize(1);
        assertThat(actions.get(0).getAction()).isEqualTo("FALLBACK_CLOSE");
        assertThat(actions.get(0).getStatus()).isEqualTo("REJECTED");
        assertThat(actions.get(0).getErrorCode()).isEqualTo("VENUE_POSITION_MISMATCH");
        JsonNode resultNode = jsonMapper.readTree(actions.get(0).getResult());
        assertThat(resultNode.get("applied").asBoolean()).isFalse();
        assertThat(resultNode.get("retryable").asBoolean()).isTrue();
        List<ProtectionEvent> events =
                eventRepository.findByProtectionIdOrderByIdAsc(protection.getId());
        assertThat(events).hasSize(1);
        assertThat(events.get(0).getEventType()).isEqualTo("manual_action_rejected");
        assertThat(jsonMapper.readTree(events.get(0).getDetail()).get("errorCode").asString())
                .isEqualTo("VENUE_POSITION_MISMATCH");
        assertThat(events.stream().anyMatch(e -> "fallback_failed".equals(e.getEventType()))).isFalse();
        assertThat(closeOrdersOf(f.task())).isEmpty();
        assertThat(intentRepository.findByTradeTaskId(f.task().getId())).isEmpty();
        assertThat(DEEPCOIN.tradeWriteRequests()).isZero();
    }

    @Test
    void h_fallbackClose_innerChainFailure_persistsFailedAndManualReview() throws Exception {
        Fixture f = newFixture();
        seedPosition(f, f.allocation().getId(), "LONG", "0.01");
        PositionProtection protection = seedProtection(f, "ATTACHED");
        DEEPCOIN.setPositionsJson(POS_10_LONG);
        stubCloseChainFailure();

        MvcResult result = performAction(f, f.task().getPublicId().toString(),
                protection.getPublicId().toString(), "FALLBACK_CLOSE", "force");

        assertThat(result.getResponse().getStatus()).isEqualTo(409);
        JsonNode body = jsonMapper.readTree(result.getResponse().getContentAsString());
        assertThat(body.get("message").asString()).isEqualTo("SIMULATED_CLOSE_FAILURE");
        assertThat(body.get("code").asString()).isEqualTo("CONFLICT");
        PositionProtection after = protectionRepository.findById(protection.getId()).orElseThrow();
        assertThat(after.getStatus()).isEqualTo("MANUAL_REVIEW");
        assertThat(after.getLastError()).isEqualTo("FALLBACK_REJECTED");
        assertThat(after.getLastDetail()).contains("SIMULATED_CLOSE_FAILURE");
        List<ProtectionAction> actions =
                actionRepository.findByProtectionIdOrderByIdDesc(protection.getId());
        assertThat(actions).hasSize(1);
        assertThat(actions.get(0).getStatus()).isEqualTo("FAILED");
        assertThat(actions.get(0).getErrorCode()).isEqualTo("SIMULATED_CLOSE_FAILURE");
        assertThat(actions.get(0).getStatusBefore()).isEqualTo("ATTACHED");
        assertThat(actions.get(0).getStatusAfter()).isEqualTo("MANUAL_REVIEW");
        assertThat(actions.get(0).getActor()).isEqualTo("user:" + f.user().getPublicId());
        List<ProtectionEvent> events =
                eventRepository.findByProtectionIdOrderByIdAsc(protection.getId());
        assertThat(events.stream().filter(e -> "fallback_failed".equals(e.getEventType()))
                .count()).isEqualTo(1);
        assertThat(events.stream().anyMatch(e -> "fallback_submitted".equals(e.getEventType())))
                .isFalse();
        assertThat(closeOrdersOf(f.task())).isEmpty();
        assertThat(intentRepository.findByTradeTaskId(f.task().getId())).isEmpty();
        Mockito.verify(paperPositionService).closePositionShareWithPreflight(
                ArgumentMatchers.any(),
                ArgumentMatchers.any(),
                ArgumentMatchers.any(),
                ArgumentMatchers.any(),
                ArgumentMatchers.any());
        assertThat(DEEPCOIN.tradeWriteRequests()).isZero();
    }

    // ------------------------------------------------------------------
    // i) internal endpoint

    @Test
    void i_internalEndpoint_tokenAuthIdempotencyAndSharedProcessor() throws Exception {
        Fixture f = newFixture();
        seedPosition(f, f.allocation().getId(), "LONG", "0.01");
        PositionProtection protection = seedProtection(f, "FALLBACK_CLOSE");
        DEEPCOIN.setPositionsJson(POS_10_LONG);
        // 模拟 Python 自动兜底先插入 PENDING 动作行
        Instant now = Instant.now();
        ProtectionAction pending = new ProtectionAction();
        pending.setPublicId(UUID.randomUUID());
        pending.setProtectionId(protection.getId());
        pending.setAction("FALLBACK_CLOSE");
        pending.setActor("SYSTEM");
        pending.setReason("auto fallback pending");
        pending.setIdempotencyKey("auto-fallback");
        pending.setStatus("PENDING");
        pending.setCreatedAt(now);
        actionRepository.saveAndFlush(pending);

        // 缺失 token → 401
        Map<String, Object> payload = new LinkedHashMap<>();
        payload.put("protectionPublicId", protection.getPublicId().toString());
        payload.put("action", "FALLBACK_CLOSE");
        payload.put("reason", "auto");
        payload.put("idempotencyKey", "auto-fallback");
        mockMvc.perform(post("/internal/v1/execution/protections/actions")
                        .contentType(MediaType.APPLICATION_JSON)
                        .content(jsonMapper.writeValueAsString(payload)))
                .andExpect(status().isUnauthorized());
        // 错误 token → 401
        mockMvc.perform(post("/internal/v1/execution/protections/actions")
                        .header("X-Internal-Token", "wrong-token")
                        .contentType(MediaType.APPLICATION_JSON)
                        .content(jsonMapper.writeValueAsString(payload)))
                .andExpect(status().isUnauthorized());
        // 未配置 token → 404
        ReflectionTestUtils.setField(internalController, "internalToken", "");
        try {
            mockMvc.perform(post("/internal/v1/execution/protections/actions")
                            .header("X-Internal-Token", "any-token")
                            .contentType(MediaType.APPLICATION_JSON)
                            .content(jsonMapper.writeValueAsString(payload)))
                    .andExpect(status().isNotFound());
        } finally {
            ReflectionTestUtils.setField(internalController, "internalToken", INTERNAL_TOKEN);
        }

        JsonNode first = performInternal(
                INTERNAL_TOKEN, protection.getPublicId().toString(), "FALLBACK_CLOSE", "auto-fallback");
        assertThat(first.get("applied").asBoolean()).isTrue();
        assertThat(first.get("code").asString()).isEqualTo("CLOSE_SUBMITTED");
        assertThat(first.get("retryable").asBoolean()).isFalse();
        assertThat(first.get("statusBefore").asString()).isEqualTo("FALLBACK_CLOSE");
        assertThat(first.get("statusAfter").asString()).isEqualTo("FALLBACK_CLOSE");
        String orderPublicId = first.get("orderPublicId").asString();
        assertThat(orderPublicId).isNotBlank();

        List<Order> closeOrders = closeOrdersOf(f.task());
        assertThat(closeOrders).hasSize(1);
        assertThat(closeOrders.get(0).getPublicId().toString()).isEqualTo(orderPublicId);
        assertThat(closeOrders.get(0).getOrderType()).isEqualTo("MARKET");
        assertThat(closeOrders.get(0).getPositionEffect()).isEqualTo("CLOSE");
        List<OrderSubmitIntent> intents = intentRepository.findByTradeTaskId(f.task().getId());
        assertThat(intents).hasSize(1);
        assertThat(intents.get(0).getOrderId()).isEqualTo(closeOrders.get(0).getId());
        assertThat(intents.get(0).getState()).isEqualTo("PENDING");

        ProtectActionRow row = loadKeyed(protection.getId(), "FALLBACK_CLOSE", "auto-fallback");
        assertThat(row.count).isEqualTo(1);
        assertThat(row.action.getStatus()).isEqualTo("APPLIED");
        assertThat(row.action.getActor()).isEqualTo("SYSTEM");
        assertThat(row.action.getAppliedAt()).isNotNull();
        assertThat(row.action.getStatusBefore()).isEqualTo("FALLBACK_CLOSE");
        assertThat(row.action.getStatusAfter()).isEqualTo("FALLBACK_CLOSE");
        assertThat(eventRepository.findByProtectionIdOrderByIdAsc(protection.getId()))
                .anySatisfy(e -> {
                    assertThat(e.getEventType()).isEqualTo("fallback_submitted");
                    assertThat(e.getActor()).isEqualTo("SYSTEM");
                });

        // 同 idempotencyKey 重复调用：不建第二张单，返回同一 result（回放时 retryable=false）
        JsonNode second = performInternal(
                INTERNAL_TOKEN, protection.getPublicId().toString(), "FALLBACK_CLOSE", "auto-fallback");
        assertThat(second.get("applied").asBoolean()).isTrue();
        assertThat(second.get("code").asString()).isEqualTo("CLOSE_SUBMITTED");
        assertThat(second.get("retryable").asBoolean()).isFalse();
        assertThat(second.get("orderPublicId").asString()).isEqualTo(orderPublicId);
        assertThat(second.get("statusBefore").asString()).isEqualTo("FALLBACK_CLOSE");
        assertThat(closeOrdersOf(f.task())).hasSize(1);
        assertThat(intentRepository.findByTradeTaskId(f.task().getId())).hasSize(1);
        assertThat(loadKeyed(protection.getId(), "FALLBACK_CLOSE", "auto-fallback").count)
                .isEqualTo(1);
        assertThat(eventRepository.findByProtectionIdOrderByIdAsc(protection.getId()).stream()
                .filter(e -> "fallback_submitted".equals(e.getEventType())).count())
                .isEqualTo(1);
        assertThat(DEEPCOIN.tradeWriteRequests()).isZero();
    }

    @Test
    void i_internalEndpoint_noPositionAndAlreadyClosedBranches() throws Exception {
        Fixture noPosFixture = newFixture();
        PositionProtection noPos = seedProtection(noPosFixture, "ATTACHED");
        // 模拟 Python 预插入 PENDING 行：NO_POSITION 应更新为 REJECTED 并写 fallback_no_position。
        seedPendingAction(noPos, "FALLBACK_CLOSE", "key-no-pos");
        JsonNode noPosResponse = performInternal(
                INTERNAL_TOKEN, noPos.getPublicId().toString(), "FALLBACK_CLOSE", "key-no-pos");
        assertThat(noPosResponse.get("applied").asBoolean()).isFalse();
        assertThat(noPosResponse.get("code").asString()).isEqualTo("NO_POSITION");
        assertThat(noPosResponse.get("retryable").asBoolean()).isFalse();
        assertThat(noPosResponse.get("statusBefore").asString()).isEqualTo("ATTACHED");
        assertThat(noPosResponse.get("statusAfter").asString()).isEqualTo("ATTACHED");
        assertThat(noPosResponse.get("orderPublicId").isNull()).isTrue();
        assertThat(closeOrdersOf(noPosFixture.task())).isEmpty();
        assertThat(protectionRepository.findById(noPos.getId()).orElseThrow().getStatus())
                .isEqualTo("ATTACHED");
        ProtectActionRow noPosRow = loadKeyed(noPos.getId(), "FALLBACK_CLOSE", "key-no-pos");
        assertThat(noPosRow.count).isEqualTo(1);
        assertThat(noPosRow.action.getStatus()).isEqualTo("REJECTED");
        assertThat(noPosRow.action.getErrorCode()).isEqualTo("NO_POSITION");
        assertThat(eventRepository.findByProtectionIdOrderByIdAsc(noPos.getId())
                .stream().map(ProtectionEvent::getEventType))
                .containsExactly("fallback_no_position");

        Fixture closedFixture = newFixture();
        PositionProtection closed = seedProtection(closedFixture, "CLOSED");
        JsonNode closedResponse = performInternal(
                INTERNAL_TOKEN, closed.getPublicId().toString(), "FALLBACK_CLOSE", "key-closed");
        assertThat(closedResponse.get("applied").asBoolean()).isFalse();
        assertThat(closedResponse.get("code").asString()).isEqualTo("ALREADY_CLOSED");
        assertThat(closedResponse.get("retryable").asBoolean()).isFalse();
        assertThat(closedResponse.get("statusBefore").asString()).isEqualTo("CLOSED");
        assertThat(closedResponse.get("statusAfter").asString()).isEqualTo("CLOSED");
        assertThat(closedResponse.get("orderPublicId").isNull()).isTrue();
        assertThat(closeOrdersOf(closedFixture.task())).isEmpty();
        ProtectActionRow closedRow = loadKeyed(closed.getId(), "FALLBACK_CLOSE", "key-closed");
        assertThat(closedRow.count).isEqualTo(1);
        assertThat(closedRow.action.getStatus()).isEqualTo("REJECTED");
        assertThat(closedRow.action.getErrorCode()).isEqualTo("ALREADY_CLOSED");
        assertThat(eventRepository.findByProtectionIdOrderByIdAsc(closed.getId())
                .stream().map(ProtectionEvent::getEventType))
                .containsExactly("fallback_already_closed");

        // 缺 idempotencyKey → 400 VALIDATION_ERROR
        mockMvc.perform(post("/internal/v1/execution/protections/actions")
                        .header("X-Internal-Token", INTERNAL_TOKEN)
                        .contentType(MediaType.APPLICATION_JSON)
                        .content(jsonMapper.writeValueAsString(Map.of(
                                "protectionPublicId", closed.getPublicId().toString(),
                                "action", "FALLBACK_CLOSE"))))
                .andExpect(status().isBadRequest());
    }

    @Test
    void i_internalEndpoint_innerChainFailure_persistsFailedAndUpdatesPendingRow() throws Exception {
        Fixture f = newFixture();
        seedPosition(f, f.allocation().getId(), "LONG", "0.01");
        PositionProtection protection = seedProtection(f, "FALLBACK_CLOSE");
        DEEPCOIN.setPositionsJson(POS_10_LONG);
        Instant now = Instant.now();
        ProtectionAction pending = new ProtectionAction();
        pending.setPublicId(UUID.randomUUID());
        pending.setProtectionId(protection.getId());
        pending.setAction("FALLBACK_CLOSE");
        pending.setActor("SYSTEM");
        pending.setReason("auto fallback pending");
        pending.setIdempotencyKey("auto-fallback");
        pending.setStatus("PENDING");
        pending.setCreatedAt(now);
        actionRepository.saveAndFlush(pending);
        stubCloseChainFailure();

        JsonNode response = performInternal(
                INTERNAL_TOKEN, protection.getPublicId().toString(),
                "FALLBACK_CLOSE", "auto-fallback");

        assertThat(response.get("applied").asBoolean()).isFalse();
        assertThat(response.get("code").asString()).isEqualTo("SIMULATED_CLOSE_FAILURE");
        assertThat(response.get("retryable").asBoolean()).isFalse();
        assertThat(response.get("statusBefore").asString()).isEqualTo("FALLBACK_CLOSE");
        assertThat(response.get("statusAfter").asString()).isEqualTo("MANUAL_REVIEW");
        assertThat(response.get("orderPublicId").isNull()).isTrue();
        PositionProtection after = protectionRepository.findById(protection.getId()).orElseThrow();
        assertThat(after.getStatus()).isEqualTo("MANUAL_REVIEW");
        assertThat(after.getLastError()).isEqualTo("FALLBACK_REJECTED");
        assertThat(after.getLastDetail()).contains("SIMULATED_CLOSE_FAILURE");
        ProtectActionRow row = loadKeyed(protection.getId(), "FALLBACK_CLOSE", "auto-fallback");
        assertThat(row.count).isEqualTo(1);
        assertThat(row.action.getStatus()).isEqualTo("FAILED");
        assertThat(row.action.getErrorCode()).isEqualTo("SIMULATED_CLOSE_FAILURE");
        assertThat(row.action.getStatusBefore()).isEqualTo("FALLBACK_CLOSE");
        assertThat(row.action.getStatusAfter()).isEqualTo("MANUAL_REVIEW");
        assertThat(row.action.getActor()).isEqualTo("SYSTEM");
        assertThat(eventRepository.findByProtectionIdOrderByIdAsc(protection.getId()).stream()
                .filter(e -> "fallback_failed".equals(e.getEventType())).count()).isEqualTo(1);
        assertThat(closeOrdersOf(f.task())).isEmpty();
        assertThat(intentRepository.findByTradeTaskId(f.task().getId())).isEmpty();
        Mockito.verify(paperPositionService).closePositionShareWithPreflight(
                ArgumentMatchers.any(),
                ArgumentMatchers.any(),
                ArgumentMatchers.any(),
                ArgumentMatchers.any(),
                ArgumentMatchers.any());
        assertThat(DEEPCOIN.tradeWriteRequests()).isZero();
    }

    private ProtectionAction seedPendingAction(
            PositionProtection protection, String actionName, String idempotencyKey) {
        Instant now = Instant.now();
        ProtectionAction pending = new ProtectionAction();
        pending.setPublicId(UUID.randomUUID());
        pending.setProtectionId(protection.getId());
        pending.setAction(actionName);
        pending.setActor("SYSTEM");
        pending.setReason("auto fallback pending");
        pending.setIdempotencyKey(idempotencyKey);
        pending.setStatus("PENDING");
        pending.setCreatedAt(now);
        return actionRepository.saveAndFlush(pending);
    }

    private record ProtectActionRow(int count, ProtectionAction action) {
    }

    private ProtectActionRow loadKeyed(Long protectionId, String action, String key) {
        List<ProtectionAction> rows = new ArrayList<>();
        for (ProtectionAction row : actionRepository.findByProtectionIdOrderByIdDesc(protectionId)) {
            if (action.equals(row.getAction()) && key.equals(row.getIdempotencyKey())) {
                rows.add(row);
            }
        }
        return new ProtectActionRow(rows.size(), rows.isEmpty() ? null : rows.get(0));
    }

    // ------------------------------------------------------------------
    // j) D3 isolation

    @Test
    void j_fallbackClose_onlyClosesCurrentTaskPosition_otherPositionAndOrdersUntouched()
            throws Exception {
        Fixture f = newFixture();
        Position currentPosition = seedPosition(f, f.allocation().getId(), "LONG", "0.01");
        TradeTask otherTask = fixtures.newSecondaryRealTask(f);
        Position otherPosition = fixtures.seedPositionForTask(
                f, otherTask, null, "LONG", "0.02", "100000", 5, "300");
        Position unattributed = new Position(
                f.account().getId(), BTC, new BigDecimal("0.03"), new BigDecimal("100000"), null);
        unattributed.setDirection("LONG");
        unattributed.setLeverage(5);
        unattributed.setMargin(new BigDecimal("400"));
        unattributed.setAllocationId(null);
        unattributed.setTradeTaskId(null);
        unattributed = positionRepository.saveAndFlush(unattributed);
        OrderSubmitIntent otherIntent = fixtures.seedOrderAndIntentForTask(
                f, otherTask, null, "FILLED", "LONG", "OPEN",
                new BigDecimal("0.02"), new BigDecimal("100000"), new BigDecimal("300"));
        Order otherOrder = orderRepository.findById(otherIntent.getOrderId()).orElseThrow();
        otherOrder.setStatus("FILLED");
        orderRepository.saveAndFlush(otherOrder);

        PositionProtection protection = seedProtection(f, "ATTACHED");
        DEEPCOIN.setPositionsJson(POS_10_LONG);

        MvcResult result = performAction(f, f.task().getPublicId().toString(),
                protection.getPublicId().toString(), "FALLBACK_CLOSE", "only this task");
        assertThat(result.getResponse().getStatus()).isEqualTo(200);
        JsonNode body = jsonMapper.readTree(result.getResponse().getContentAsString());
        assertThat(body.get("outcome").asString()).isEqualTo("CLOSE_SUBMITTED");

        List<Order> currentCloseOrders = closeOrdersOf(f.task());
        assertThat(currentCloseOrders).hasSize(1);
        assertThat(currentCloseOrders.get(0).getQuantity()).isEqualByComparingTo("0.01");
        assertThat(currentCloseOrders.get(0).getTradeTaskId()).isEqualTo(f.task().getId());
        assertThat(currentCloseOrders.get(0).getAllocationId())
                .isEqualTo(currentPosition.getAllocationId());
        List<OrderSubmitIntent> currentIntents = intentRepository.findByTradeTaskId(f.task().getId());
        assertThat(currentIntents).hasSize(1);
        assertThat(currentIntents.get(0).getOrderId()).isEqualTo(currentCloseOrders.get(0).getId());

        // 其他交易的持仓、订单、意图完全不变，且没有为它建平仓单
        assertThat(positionRepository.findById(otherPosition.getId()).orElseThrow().getQuantity())
                .isEqualByComparingTo("0.02");
        List<Order> otherOrders = orderRepository.findByTradeTaskId(otherTask.getId());
        assertThat(otherOrders).hasSize(1);
        assertThat(otherOrders.get(0).getId()).isEqualTo(otherOrder.getId());
        assertThat(otherOrders.get(0).getStatus()).isEqualTo("FILLED");
        assertThat(otherOrders).noneMatch(o -> "CLOSE".equals(o.getPositionEffect()));
        List<OrderSubmitIntent> otherIntents = intentRepository.findByTradeTaskId(otherTask.getId());
        assertThat(otherIntents).hasSize(1);
        assertThat(otherIntents.get(0).getId()).isEqualTo(otherIntent.getId());
        assertThat(otherIntents.get(0).getState()).isEqualTo("FILLED");
        // 无归属持仓亦不变
        Position unattributedAfter =
                positionRepository.findById(unattributed.getId()).orElseThrow();
        assertThat(unattributedAfter.getQuantity()).isEqualByComparingTo("0.03");
        assertThat(unattributedAfter.getTradeTaskId()).isNull();

        // 只读 API 的 positionQuantity 仅统计本任务
        MvcResult listResult = mockMvc.perform(
                        get("/api/v1/trade-tasks/{id}/protections", f.task().getPublicId())
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + f.token()))
                .andExpect(status().isOk())
                .andReturn();
        JsonNode items = jsonMapper.readTree(listResult.getResponse().getContentAsString())
                .get("items");
        assertThat(items.size()).isEqualTo(1);
        assertThat(items.get(0).get("positionQuantity").asString()).isEqualTo("0.01");
        assertThat(DEEPCOIN.tradeWriteRequests()).isZero();
    }

    // ------------------------------------------------------------------
    // R29 F-44 / F-45 / F-50 / F-53 / F-54 / F-55 / F-58 / F-61 返修用例

    private List<String> allowedActionsOf(JsonNode item) {
        List<String> result = new ArrayList<>();
        item.get("allowedActions").forEach(node -> result.add(node.asString()));
        return result;
    }

    @Test
    void f44_partialCloseDoesNotSetCancelRequested_fullCloseSets_andMultiRowOnlyWhenAllClosed()
            throws Exception {
        // 部分平仓 0.2 / 1.0：不置闩锁，保护与腿不变
        Fixture partial = newFixture();
        Position partialPos = seedPosition(partial, partial.allocation().getId(), "LONG", "1");
        PositionProtection partialProtection = seedProtection(partial, "ATTACHED");
        ProtectionLeg partialLeg = seedLeg(partial, partialProtection, "STOP_LOSS", legClientOrderId());
        Order partialLegOrder = seedLegOrder(partial, partialProtection, partialLeg);
        DEEPCOIN.setPositionsJson(POS_1000_LONG);
        mockMvc.perform(post("/api/v1/paper/accounts/{accountId}/positions/{instrumentId}/close",
                        partial.account().getPublicId(), BTC)
                        .header(HttpHeaders.AUTHORIZATION, "Bearer " + partial.token())
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("{\"positionId\":" + partialPos.getId()
                                + ",\"direction\":\"LONG\",\"quantity\":\"0.2\"}"))
                .andExpect(status().isCreated());
        List<Order> partialCloseOrders = closeOrdersOf(partial.task());
        assertThat(partialCloseOrders).hasSize(1);
        assertThat(partialCloseOrders.get(0).getQuantity()).isEqualByComparingTo("0.2");
        PositionProtection partialAfter =
                protectionRepository.findById(partialProtection.getId()).orElseThrow();
        assertThat(partialAfter.getStatus()).isEqualTo("ATTACHED");
        assertThat(partialAfter.getCancelRequestedAt()).isNull();
        assertThat(legRepository.findById(partialLeg.getId()).orElseThrow().getStatus()).isEqualTo("OPEN");
        assertThat(orderRepository.findById(partialLegOrder.getId()).orElseThrow().getStatus())
                .isEqualTo("SUBMITTED");

        // 全平 1.0 / 1.0：置闩锁
        Fixture full = newFixture();
        Position fullPos = seedPosition(full, full.allocation().getId(), "LONG", "1");
        PositionProtection fullProtection = seedProtection(full, "ATTACHED");
        DEEPCOIN.setPositionsJson(POS_1000_LONG);
        mockMvc.perform(post("/api/v1/paper/accounts/{accountId}/positions/{instrumentId}/close",
                        full.account().getPublicId(), BTC)
                        .header(HttpHeaders.AUTHORIZATION, "Bearer " + full.token())
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("{\"positionId\":" + fullPos.getId()
                                + ",\"direction\":\"LONG\",\"quantity\":\"1\"}"))
                .andExpect(status().isCreated());
        assertThat(protectionRepository.findById(fullProtection.getId()).orElseThrow()
                .getCancelRequestedAt()).isNotNull();

        // 两行持仓：只平一行不置位；两行全平（第一行已归零）后置位
        Fixture multi = newFixture();
        Position row1 = seedPosition(multi, multi.allocation().getId(), "LONG", "0.5");
        Position row2 = seedPosition(multi, multi.allocation().getId(), "LONG", "0.5");
        PositionProtection multiProtection = seedProtection(multi, "ATTACHED");
        DEEPCOIN.setPositionsJson(POS_1000_LONG);
        mockMvc.perform(post("/api/v1/paper/accounts/{accountId}/positions/{instrumentId}/close",
                        multi.account().getPublicId(), BTC)
                        .header(HttpHeaders.AUTHORIZATION, "Bearer " + multi.token())
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("{\"positionId\":" + row1.getId()
                                + ",\"direction\":\"LONG\",\"quantity\":\"0.5\"}"))
                .andExpect(status().isCreated());
        assertThat(protectionRepository.findById(multiProtection.getId()).orElseThrow()
                .getCancelRequestedAt()).isNull();

        Order firstClose = closeOrdersOf(multi.task()).get(0);
        Order firstCloseFresh = orderRepository.findById(firstClose.getId()).orElseThrow();
        firstCloseFresh.setStatus("FILLED");
        orderRepository.saveAndFlush(firstCloseFresh);
        intentRepository.findByOrderId(firstClose.getId()).ifPresent(intent -> {
            intent.setState("FILLED");
            intentRepository.saveAndFlush(intent);
        });
        Position row1Fresh = positionRepository.findById(row1.getId()).orElseThrow();
        row1Fresh.setQuantity(BigDecimal.ZERO);
        positionRepository.saveAndFlush(row1Fresh);

        mockMvc.perform(post("/api/v1/paper/accounts/{accountId}/positions/{instrumentId}/close",
                        multi.account().getPublicId(), BTC)
                        .header(HttpHeaders.AUTHORIZATION, "Bearer " + multi.token())
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("{\"positionId\":" + row2.getId()
                                + ",\"direction\":\"LONG\",\"quantity\":\"0.5\"}"))
                .andExpect(status().isCreated());
        assertThat(protectionRepository.findById(multiProtection.getId()).orElseThrow()
                .getCancelRequestedAt()).isNotNull();
    }

    @Test
    void f45_rearmClearsLatchAndFallbackRefs_andRejectsCloseInFlight() throws Exception {
        Fixture f = newFixture();
        seedPosition(f, f.allocation().getId(), "LONG", "0.01");
        PositionProtection protection = seedProtection(f, "MANUAL_REVIEW");
        Instant past = Instant.now().minusSeconds(120);
        OrderSubmitIntent historicalClose = fixtures.seedOrderAndIntentForTask(
                f, f.task(), f.allocation().getId(), "FILLED", "LONG", "CLOSE",
                new BigDecimal("0.01"), new BigDecimal("100000"), new BigDecimal("200"));
        Order historicalOrder = orderRepository.findById(historicalClose.getOrderId()).orElseThrow();
        historicalOrder.setStatus("FILLED");
        orderRepository.saveAndFlush(historicalOrder);
        protection.setCancelRequestedAt(past);
        protection.setFallbackOrderId(historicalOrder.getId());
        protection.setFallbackRequestedAt(past);
        protection.setRetryCount(2);
        protection.setLastError("OLD_ERROR");
        protection.setLastDetail("old detail");
        protectionRepository.saveAndFlush(protection);

        MvcResult rearm = performAction(f, f.task().getPublicId().toString(),
                protection.getPublicId().toString(), "REARM", "resume protection");
        assertThat(rearm.getResponse().getStatus()).isEqualTo(200);
        JsonNode body = jsonMapper.readTree(rearm.getResponse().getContentAsString());
        assertThat(body.get("outcome").asString()).isEqualTo("REARMED");
        assertThat(body.get("statusAfter").asString()).isEqualTo("ATTACHING");
        PositionProtection after = protectionRepository.findById(protection.getId()).orElseThrow();
        assertThat(after.getStatus()).isEqualTo("ATTACHING");
        assertThat(after.getCancelRequestedAt()).isNull();
        assertThat(after.getFallbackOrderId()).isNull();
        assertThat(after.getFallbackRequestedAt()).isNull();
        assertThat(after.getRetryCount()).isZero();
        assertThat(after.getNextRetryAt()).isNotNull();
        assertThat(after.getLastError()).isNull();
        assertThat(after.getLastDetail()).isNull();

        // 存在在途平仓单（非兜底引用）→ REARM 409 CLOSE_IN_FLIGHT
        Fixture inFlightFixture = newFixture();
        seedPosition(inFlightFixture, inFlightFixture.allocation().getId(), "LONG", "0.01");
        PositionProtection inFlightProtection = seedProtection(inFlightFixture, "MANUAL_REVIEW");
        fixtures.seedOrderAndIntentForTask(
                inFlightFixture, inFlightFixture.task(), inFlightFixture.allocation().getId(),
                "PENDING", "LONG", "CLOSE", new BigDecimal("0.01"), new BigDecimal("100000"),
                new BigDecimal("200"));
        MvcResult rejected = performAction(inFlightFixture,
                inFlightFixture.task().getPublicId().toString(),
                inFlightProtection.getPublicId().toString(), "REARM", null);
        assertThat(rejected.getResponse().getStatus()).isEqualTo(409);
        assertThat(jsonMapper.readTree(rejected.getResponse().getContentAsString())
                .get("message").asString()).isEqualTo("CLOSE_IN_FLIGHT");
        PositionProtection unchanged = protectionRepository.findById(inFlightProtection.getId())
                .orElseThrow();
        assertThat(unchanged.getStatus()).isEqualTo("MANUAL_REVIEW");
        assertThat(actionRepository.findByProtectionIdOrderByIdDesc(inFlightProtection.getId()))
                .anySatisfy(action -> {
                    assertThat(action.getAction()).isEqualTo("REARM");
                    assertThat(action.getStatus()).isEqualTo("REJECTED");
                    assertThat(action.getErrorCode()).isEqualTo("CLOSE_IN_FLIGHT");
                });
        assertThat(eventRepository.findByProtectionIdOrderByIdAsc(inFlightProtection.getId()))
                .anySatisfy(event -> assertThat(event.getEventType()).isEqualTo("manual_action_rejected"));
    }

    @Test
    void f45_rearmUnknownLegs_acknowledgeFlow_andTriggeredUntouched() throws Exception {
        Fixture f = newFixture();
        seedPosition(f, f.allocation().getId(), "LONG", "0.01");
        PositionProtection protection = seedProtection(f, "MANUAL_REVIEW");
        ProtectionLeg unknown = seedLeg(f, protection, "STOP_LOSS", 1, "UNKNOWN", legClientOrderId());
        ProtectionLeg cancelUnknown = seedLeg(
                f, protection, "STOP_LOSS", 2, "CANCEL_UNKNOWN", legClientOrderId());
        ProtectionLeg triggered = seedLeg(
                f, protection, "TAKE_PROFIT", 1, "TRIGGERED", legClientOrderId());

        MvcResult noAck = performAction(f, f.task().getPublicId().toString(),
                protection.getPublicId().toString(), "REARM", "please rearm");
        assertThat(noAck.getResponse().getStatus()).isEqualTo(409);
        assertThat(jsonMapper.readTree(noAck.getResponse().getContentAsString())
                .get("message").asString()).isEqualTo("LEG_UNKNOWN_PENDING");
        assertThat(legRepository.findById(unknown.getId()).orElseThrow().getStatus()).isEqualTo("UNKNOWN");
        assertThat(legRepository.findById(cancelUnknown.getId()).orElseThrow().getStatus())
                .isEqualTo("CANCEL_UNKNOWN");
        assertThat(protectionRepository.findById(protection.getId()).orElseThrow().getStatus())
                .isEqualTo("MANUAL_REVIEW");

        MvcResult blankReason = performAction(f, f.task().getPublicId().toString(),
                protection.getPublicId().toString(), "REARM", null, true);
        assertThat(blankReason.getResponse().getStatus()).isEqualTo(400);
        JsonNode blankBody = jsonMapper.readTree(blankReason.getResponse().getContentAsString());
        assertThat(blankBody.get("code").asString()).isEqualTo("VALIDATION_ERROR");
        assertThat(protectionRepository.findById(protection.getId()).orElseThrow().getStatus())
                .isEqualTo("MANUAL_REVIEW");

        MvcResult ack = performAction(f, f.task().getPublicId().toString(),
                protection.getPublicId().toString(), "REARM", "手动核对确认", true);
        assertThat(ack.getResponse().getStatus()).isEqualTo(200);
        JsonNode ackBody = jsonMapper.readTree(ack.getResponse().getContentAsString());
        assertThat(ackBody.get("outcome").asString()).isEqualTo("REARMED");
        assertThat(ackBody.get("statusAfter").asString()).isEqualTo("ATTACHING");

        ProtectionLeg unknownAfter = legRepository.findById(unknown.getId()).orElseThrow();
        assertThat(unknownAfter.getStatus()).isEqualTo("REJECTED");
        assertThat(unknownAfter.getErrorCode()).isEqualTo("MANUAL_CONFIRMED_NOT_CREATED");
        ProtectionLeg cancelAfter = legRepository.findById(cancelUnknown.getId()).orElseThrow();
        assertThat(cancelAfter.getStatus()).isEqualTo("CANCELLED");
        assertThat(cancelAfter.getErrorCode()).isEqualTo("MANUAL_CONFIRMED_CANCELLED");
        ProtectionLeg triggeredAfter = legRepository.findById(triggered.getId()).orElseThrow();
        assertThat(triggeredAfter.getStatus()).isEqualTo("TRIGGERED");

        List<ProtectionEvent> legEvents = eventRepository
                .findByProtectionIdOrderByIdAsc(protection.getId()).stream()
                .filter(event -> "leg_manual_resolved".equals(event.getEventType()))
                .toList();
        assertThat(legEvents).hasSize(2);
        assertThat(legEvents).extracting(ProtectionEvent::getLegId)
                .containsExactlyInAnyOrder(unknown.getId(), cancelUnknown.getId());
        for (ProtectionEvent event : legEvents) {
            JsonNode detail = jsonMapper.readTree(event.getDetail());
            assertThat(detail.get("legId").asLong()).isEqualTo(event.getLegId());
            assertThat(detail.get("legType").asString()).isEqualTo("STOP_LOSS");
            assertThat(detail.get("before").asString()).isIn("UNKNOWN", "CANCEL_UNKNOWN");
            assertThat(detail.get("after").asString()).isIn("REJECTED", "CANCELLED");
            assertThat(detail.get("actor").asString()).isEqualTo("user:" + f.user().getPublicId());
            assertThat(event.getActor()).isEqualTo("user:" + f.user().getPublicId());
        }
        ProtectionAction appliedRearm = actionRepository
                .findByProtectionIdOrderByIdDesc(protection.getId()).stream()
                .filter(action -> "REARM".equals(action.getAction())
                        && "APPLIED".equals(action.getStatus()))
                .findFirst().orElseThrow();
        JsonNode result = jsonMapper.readTree(appliedRearm.getResult());
        assertThat(result.get("acknowledgeUnknownLegs").asBoolean()).isTrue();
        List<Long> resolvedIds = new ArrayList<>();
        result.get("resolvedLegIds").forEach(node -> resolvedIds.add(node.asLong()));
        assertThat(resolvedIds).containsExactlyInAnyOrder(unknown.getId(), cancelUnknown.getId());
        assertThat(resolvedIds).doesNotContain(triggered.getId());
    }

    @Test
    void f53_markResolvedRejectsBlockingLegs_confirmsUnknown_andClosesWhenTerminal() throws Exception {
        // OPEN/TRIGGERED → 409 LEG_IN_FLIGHT 且不 CLOSED
        Fixture blocking = newFixture();
        PositionProtection blockingProtection = seedProtection(blocking, "ALERT_ONLY");
        seedLeg(blocking, blockingProtection, "STOP_LOSS", 1, "OPEN", legClientOrderId());
        seedLeg(blocking, blockingProtection, "TAKE_PROFIT", 1, "TRIGGERED", legClientOrderId());
        MvcResult blocked = performAction(blocking,
                blocking.task().getPublicId().toString(),
                blockingProtection.getPublicId().toString(), "MARK_RESOLVED", "try close");
        assertThat(blocked.getResponse().getStatus()).isEqualTo(409);
        assertThat(jsonMapper.readTree(blocked.getResponse().getContentAsString())
                .get("message").asString()).isEqualTo("LEG_IN_FLIGHT");
        assertThat(protectionRepository.findById(blockingProtection.getId()).orElseThrow().getStatus())
                .isEqualTo("ALERT_ONLY");
        assertThat(eventRepository.findByProtectionIdOrderByIdAsc(blockingProtection.getId()))
                .noneMatch(event -> "closed".equals(event.getEventType()));

        // UNKNOWN 类腿：无确认 409；带确认 → CLOSED
        Fixture unknownFixture = newFixture();
        PositionProtection unknownProtection = seedProtection(unknownFixture, "ALERT_ONLY");
        ProtectionLeg unknown = seedLeg(
                unknownFixture, unknownProtection, "STOP_LOSS", 1, "UNKNOWN", legClientOrderId());
        ProtectionLeg cancelUnknown = seedLeg(
                unknownFixture, unknownProtection, "TAKE_PROFIT", 1, "CANCEL_UNKNOWN", legClientOrderId());
        MvcResult unknownRejected = performAction(unknownFixture,
                unknownFixture.task().getPublicId().toString(),
                unknownProtection.getPublicId().toString(), "MARK_RESOLVED", null);
        assertThat(unknownRejected.getResponse().getStatus()).isEqualTo(409);
        assertThat(jsonMapper.readTree(unknownRejected.getResponse().getContentAsString())
                .get("message").asString()).isEqualTo("LEG_UNKNOWN_PENDING");
        assertThat(protectionRepository.findById(unknownProtection.getId()).orElseThrow().getStatus())
                .isEqualTo("ALERT_ONLY");

        MvcResult unknownResolved = performAction(unknownFixture,
                unknownFixture.task().getPublicId().toString(),
                unknownProtection.getPublicId().toString(), "MARK_RESOLVED", "已人工核对", true);
        assertThat(unknownResolved.getResponse().getStatus()).isEqualTo(200);
        JsonNode resolvedBody = jsonMapper.readTree(unknownResolved.getResponse().getContentAsString());
        assertThat(resolvedBody.get("outcome").asString()).isEqualTo("RESOLVED");
        assertThat(resolvedBody.get("statusAfter").asString()).isEqualTo("CLOSED");
        PositionProtection resolvedAfter = protectionRepository.findById(unknownProtection.getId())
                .orElseThrow();
        assertThat(resolvedAfter.getStatus()).isEqualTo("CLOSED");
        assertThat(legRepository.findById(unknown.getId()).orElseThrow().getStatus()).isEqualTo("REJECTED");
        assertThat(legRepository.findById(unknown.getId()).orElseThrow().getErrorCode())
                .isEqualTo("MANUAL_CONFIRMED_NOT_CREATED");
        assertThat(legRepository.findById(cancelUnknown.getId()).orElseThrow().getStatus())
                .isEqualTo("CANCELLED");
        assertThat(legRepository.findById(cancelUnknown.getId()).orElseThrow().getErrorCode())
                .isEqualTo("MANUAL_CONFIRMED_CANCELLED");
        List<String> eventTypes = eventRepository
                .findByProtectionIdOrderByIdAsc(unknownProtection.getId()).stream()
                .map(ProtectionEvent::getEventType).toList();
        assertThat(eventTypes.stream().filter("leg_manual_resolved"::equals).count()).isEqualTo(2);
        assertThat(eventTypes).contains("closed");
        ProtectionAction applied = actionRepository
                .findByProtectionIdOrderByIdDesc(unknownProtection.getId()).stream()
                .filter(action -> "MARK_RESOLVED".equals(action.getAction())
                        && "APPLIED".equals(action.getStatus()))
                .findFirst().orElseThrow();
        JsonNode result = jsonMapper.readTree(applied.getResult());
        assertThat(result.get("acknowledgeUnknownLegs").asBoolean()).isTrue();
        assertThat(result.get("resolvedLegIds").size()).isEqualTo(2);

        // 全部腿终态 → CLOSED
        Fixture terminal = newFixture();
        PositionProtection terminalProtection = seedProtection(terminal, "ALERT_ONLY");
        seedLeg(terminal, terminalProtection, "STOP_LOSS", 1, "FILLED", legClientOrderId());
        seedLeg(terminal, terminalProtection, "TAKE_PROFIT", 1, "CANCELLED", legClientOrderId());
        MvcResult terminalResolved = performAction(terminal,
                terminal.task().getPublicId().toString(),
                terminalProtection.getPublicId().toString(), "MARK_RESOLVED", "legs done");
        assertThat(terminalResolved.getResponse().getStatus()).isEqualTo(200);
        assertThat(jsonMapper.readTree(terminalResolved.getResponse().getContentAsString())
                .get("outcome").asString()).isEqualTo("RESOLVED");
        assertThat(protectionRepository.findById(terminalProtection.getId()).orElseThrow().getStatus())
                .isEqualTo("CLOSED");
    }

    @Test
    void f50_partialInFlightClose_isRetryableZeroPersistence_thenNewFullCloseAfterTerminal()
            throws Exception {
        Fixture f = newFixture();
        seedPosition(f, f.allocation().getId(), "LONG", "1");
        PositionProtection protection = seedProtection(f, "ATTACHED");
        OrderSubmitIntent partial = fixtures.seedOrderAndIntentForTask(
                f, f.task(), f.allocation().getId(), "PENDING", "LONG", "CLOSE",
                new BigDecimal("0.2"), new BigDecimal("100000"), new BigDecimal("200"));
        Order partialOrder = orderRepository.findById(partial.getOrderId()).orElseThrow();

        // REST：覆盖不足 → 409 PARTIAL_CLOSE_IN_FLIGHT；留 REJECTED 行 + manual_action_rejected 审计
        MvcResult rest = performAction(f, f.task().getPublicId().toString(),
                protection.getPublicId().toString(), "FALLBACK_CLOSE", "force");
        assertThat(rest.getResponse().getStatus()).isEqualTo(409);
        assertThat(jsonMapper.readTree(rest.getResponse().getContentAsString())
                .get("message").asString()).isEqualTo("PARTIAL_CLOSE_IN_FLIGHT");
        assertThat(closeOrdersOf(f.task())).hasSize(1);
        assertThat(intentRepository.findByTradeTaskId(f.task().getId())).hasSize(1);
        List<ProtectionAction> rejectedActions =
                actionRepository.findByProtectionIdOrderByIdDesc(protection.getId());
        assertThat(rejectedActions).hasSize(1);
        assertThat(rejectedActions.get(0).getAction()).isEqualTo("FALLBACK_CLOSE");
        assertThat(rejectedActions.get(0).getStatus()).isEqualTo("REJECTED");
        assertThat(rejectedActions.get(0).getErrorCode()).isEqualTo("PARTIAL_CLOSE_IN_FLIGHT");
        JsonNode rejectedResult = jsonMapper.readTree(rejectedActions.get(0).getResult());
        assertThat(rejectedResult.get("applied").asBoolean()).isFalse();
        assertThat(rejectedResult.get("retryable").asBoolean()).isTrue();
        assertThat(rejectedResult.get("code").asString()).isEqualTo("PARTIAL_CLOSE_IN_FLIGHT");
        List<ProtectionEvent> rejectedEvents =
                eventRepository.findByProtectionIdOrderByIdAsc(protection.getId());
        assertThat(rejectedEvents).hasSize(1);
        assertThat(rejectedEvents.get(0).getEventType()).isEqualTo("manual_action_rejected");
        assertThat(jsonMapper.readTree(rejectedEvents.get(0).getDetail()).get("errorCode").asString())
                .isEqualTo("PARTIAL_CLOSE_IN_FLIGHT");
        assertThat(rejectedEvents.stream().anyMatch(e -> "fallback_failed".equals(e.getEventType())))
                .isFalse();
        PositionProtection afterRest = protectionRepository.findById(protection.getId()).orElseThrow();
        assertThat(afterRest.getStatus()).isEqualTo("ATTACHED");
        assertThat(afterRest.getCancelRequestedAt()).isNull();
        assertThat(DEEPCOIN.tradeWriteRequests()).isZero();

        // 内部接口：applied=false, retryable=true；Python 预插入 PENDING 行保持 PENDING，且不新增审计
        ProtectionAction pending = seedPendingAction(protection, "FALLBACK_CLOSE", "auto-fallback-1");
        assertThat(actionRepository.findByProtectionIdOrderByIdDesc(protection.getId())).hasSize(2);
        JsonNode internal = performInternal(
                INTERNAL_TOKEN, protection.getPublicId().toString(),
                "FALLBACK_CLOSE", "auto-fallback-1");
        assertThat(internal.get("applied").asBoolean()).isFalse();
        assertThat(internal.get("retryable").asBoolean()).isTrue();
        assertThat(internal.get("code").asString()).isEqualTo("PARTIAL_CLOSE_IN_FLIGHT");
        assertThat(internal.get("statusBefore").asString()).isEqualTo("ATTACHED");
        assertThat(internal.get("statusAfter").asString()).isEqualTo("ATTACHED");
        assertThat(internal.get("orderPublicId").isNull()).isTrue();
        ProtectActionRow pendingRow = loadKeyed(protection.getId(), "FALLBACK_CLOSE", "auto-fallback-1");
        assertThat(pendingRow.count).isEqualTo(1);
        assertThat(pendingRow.action.getId()).isEqualTo(pending.getId());
        assertThat(pendingRow.action.getStatus()).isEqualTo("PENDING");
        assertThat(actionRepository.findByProtectionIdOrderByIdDesc(protection.getId())).hasSize(2);
        assertThat(protectionRepository.findById(protection.getId()).orElseThrow().getStatus())
                .isEqualTo("ATTACHED");
        assertThat(eventRepository.findByProtectionIdOrderByIdAsc(protection.getId())).hasSize(1);
        assertThat(eventRepository.findByProtectionIdOrderByIdAsc(protection.getId()).stream()
                .anyMatch(e -> "fallback_failed".equals(e.getEventType()))).isFalse();
        assertThat(closeOrdersOf(f.task())).hasSize(1);
        assertThat(intentRepository.findByTradeTaskId(f.task().getId())).hasSize(1);
        assertThat(DEEPCOIN.tradeWriteRequests()).isZero();

        // 部分平仓单到达终态后再次调用 → 为剩余持仓新建全平单
        Order partialFresh = orderRepository.findById(partialOrder.getId()).orElseThrow();
        partialFresh.setStatus("CANCELLED");
        orderRepository.saveAndFlush(partialFresh);
        OrderSubmitIntent partialIntentFresh =
                intentRepository.findByOrderId(partialOrder.getId()).orElseThrow();
        partialIntentFresh.setState("CANCELED");
        intentRepository.saveAndFlush(partialIntentFresh);
        DEEPCOIN.setPositionsJson(POS_1000_LONG);

        MvcResult submitted = performAction(f, f.task().getPublicId().toString(),
                protection.getPublicId().toString(), "FALLBACK_CLOSE", "retry full close");
        assertThat(submitted.getResponse().getStatus()).isEqualTo(200);
        JsonNode submittedBody = jsonMapper.readTree(submitted.getResponse().getContentAsString());
        assertThat(submittedBody.get("outcome").asString()).isEqualTo("CLOSE_SUBMITTED");
        String newOrderPublicId = submittedBody.get("orderPublicId").asString();
        assertThat(newOrderPublicId).isNotBlank();
        assertThat(newOrderPublicId).isNotEqualTo(partialOrder.getPublicId().toString());
        List<Order> closeOrdersAfterSubmit = closeOrdersOf(f.task());
        assertThat(closeOrdersAfterSubmit).hasSize(2);
        Order newClose = closeOrdersAfterSubmit.stream()
                .filter(order -> order.getPublicId().toString().equals(newOrderPublicId))
                .findFirst().orElseThrow();
        assertThat(newClose.getQuantity()).isEqualByComparingTo("1");
        assertThat(newClose.getStatus()).isEqualTo("NEW");
        PositionProtection afterSubmit = protectionRepository.findById(protection.getId()).orElseThrow();
        assertThat(afterSubmit.getStatus()).isEqualTo("FALLBACK_CLOSE");
        assertThat(afterSubmit.getFallbackOrderId()).isEqualTo(newClose.getId());
        assertThat(eventRepository.findByProtectionIdOrderByIdAsc(protection.getId()).stream()
                .filter(event -> "fallback_submitted".equals(event.getEventType())).count())
                .isEqualTo(1);

        // 重复调用返回 EXISTING_CLOSE，不建第二张全平单
        MvcResult repeated = performAction(f, f.task().getPublicId().toString(),
                protection.getPublicId().toString(), "FALLBACK_CLOSE", "repeat");
        assertThat(repeated.getResponse().getStatus()).isEqualTo(200);
        JsonNode repeatedBody = jsonMapper.readTree(repeated.getResponse().getContentAsString());
        assertThat(repeatedBody.get("outcome").asString()).isEqualTo("EXISTING_CLOSE");
        assertThat(repeatedBody.get("orderPublicId").asString()).isEqualTo(newOrderPublicId);
        assertThat(closeOrdersOf(f.task())).hasSize(2);
        assertThat(protectionRepository.findById(protection.getId()).orElseThrow().getFallbackOrderId())
                .isEqualTo(newClose.getId());
        assertThat(eventRepository.findByProtectionIdOrderByIdAsc(protection.getId()).stream()
                .filter(event -> "fallback_failed".equals(event.getEventType())).count())
                .isZero();
        assertThat(DEEPCOIN.tradeWriteRequests()).isZero();
    }

    @Test
    void f50_fullCoverInFlightClose_reusesExistingClose_andInternalReportsExisting() throws Exception {
        Fixture f = newFixture();
        seedPosition(f, f.allocation().getId(), "LONG", "1");
        PositionProtection protection = seedProtection(f, "ATTACHED");
        OrderSubmitIntent full = fixtures.seedOrderAndIntentForTask(
                f, f.task(), f.allocation().getId(), "PENDING", "LONG", "CLOSE",
                new BigDecimal("1"), new BigDecimal("100000"), new BigDecimal("200"));
        Order fullOrder = orderRepository.findById(full.getOrderId()).orElseThrow();

        MvcResult rest = performAction(f, f.task().getPublicId().toString(),
                protection.getPublicId().toString(), "FALLBACK_CLOSE", "existing");
        assertThat(rest.getResponse().getStatus()).isEqualTo(200);
        JsonNode restBody = jsonMapper.readTree(rest.getResponse().getContentAsString());
        assertThat(restBody.get("outcome").asString()).isEqualTo("EXISTING_CLOSE");
        assertThat(restBody.get("orderPublicId").asString())
                .isEqualTo(fullOrder.getPublicId().toString());
        PositionProtection after = protectionRepository.findById(protection.getId()).orElseThrow();
        assertThat(after.getStatus()).isEqualTo("FALLBACK_CLOSE");
        assertThat(after.getFallbackOrderId()).isEqualTo(fullOrder.getId());
        assertThat(closeOrdersOf(f.task())).hasSize(1);
        assertThat(intentRepository.findByTradeTaskId(f.task().getId())).hasSize(1);
        List<String> existingEvents = eventRepository
                .findByProtectionIdOrderByIdAsc(protection.getId()).stream()
                .map(ProtectionEvent::getEventType).toList();
        assertThat(existingEvents.stream().filter("fallback_existing_close"::equals).count())
                .isEqualTo(1);
        assertThat(existingEvents).doesNotContain("manual_action_applied", "fallback_submitted");
        ProtectionAction restAction = actionRepository
                .findByProtectionIdOrderByIdDesc(protection.getId()).get(0);
        assertThat(restAction.getStatus()).isEqualTo("APPLIED");
        assertThat(jsonMapper.readTree(restAction.getResult()).get("code").asString())
                .isEqualTo("EXISTING_CLOSE");

        // 内部接口同样复用全仓在途平仓单：applied=true, retryable=false, code=EXISTING_CLOSE
        seedPendingAction(protection, "FALLBACK_CLOSE", "auto-fallback-2");
        JsonNode internal = performInternal(
                INTERNAL_TOKEN, protection.getPublicId().toString(),
                "FALLBACK_CLOSE", "auto-fallback-2");
        assertThat(internal.get("applied").asBoolean()).isTrue();
        assertThat(internal.get("retryable").asBoolean()).isFalse();
        assertThat(internal.get("code").asString()).isEqualTo("EXISTING_CLOSE");
        assertThat(internal.get("orderPublicId").asString())
                .isEqualTo(fullOrder.getPublicId().toString());
        assertThat(loadKeyed(protection.getId(), "FALLBACK_CLOSE", "auto-fallback-2")
                .action.getStatus()).isEqualTo("APPLIED");
        assertThat(closeOrdersOf(f.task())).hasSize(1);
        assertThat(DEEPCOIN.tradeWriteRequests()).isZero();
    }

    @Test
    void f54_internalDefiniteFailureAndRetryableContractSemantics() throws Exception {
        // 明确失败（无现价）：FAILED + MANUAL_REVIEW + fallback_failed，applied=false retryable=false
        Fixture failure = newFixture();
        seedPosition(failure, failure.allocation().getId(), "LONG", "0.01");
        PositionProtection failureProtection = seedProtection(failure, "ATTACHED");
        DEEPCOIN.setPositionsJson(POS_10_LONG);
        fixtures.clearCandles(BTC);
        ProtectionAction pendingFailure = seedPendingAction(
                failureProtection, "FALLBACK_CLOSE", "auto-fallback-1");
        JsonNode failedResponse = performInternal(
                INTERNAL_TOKEN, failureProtection.getPublicId().toString(),
                "FALLBACK_CLOSE", "auto-fallback-1");
        assertThat(failedResponse.get("applied").asBoolean()).isFalse();
        assertThat(failedResponse.get("retryable").asBoolean()).isFalse();
        assertThat(failedResponse.get("code").asString()).isEqualTo("MARK_PRICE_UNAVAILABLE");
        assertThat(failedResponse.get("statusBefore").asString()).isEqualTo("ATTACHED");
        assertThat(failedResponse.get("statusAfter").asString()).isEqualTo("MANUAL_REVIEW");
        PositionProtection failedAfter =
                protectionRepository.findById(failureProtection.getId()).orElseThrow();
        assertThat(failedAfter.getStatus()).isEqualTo("MANUAL_REVIEW");
        assertThat(failedAfter.getLastError()).isEqualTo("FALLBACK_REJECTED");
        assertThat(failedAfter.getLastDetail()).contains("MARK_PRICE_UNAVAILABLE");
        ProtectActionRow failedRow =
                loadKeyed(failureProtection.getId(), "FALLBACK_CLOSE", "auto-fallback-1");
        assertThat(failedRow.count).isEqualTo(1);
        assertThat(failedRow.action.getId()).isEqualTo(pendingFailure.getId());
        assertThat(failedRow.action.getStatus()).isEqualTo("FAILED");
        assertThat(failedRow.action.getErrorCode()).isEqualTo("MARK_PRICE_UNAVAILABLE");
        assertThat(eventRepository.findByProtectionIdOrderByIdAsc(failureProtection.getId())
                .stream().filter(event -> "fallback_failed".equals(event.getEventType())).count())
                .isEqualTo(1);
        assertThat(closeOrdersOf(failure.task())).isEmpty();
        assertThat(intentRepository.findByTradeTaskId(failure.task().getId())).isEmpty();

        // 可重试（交易所持仓不一致）：applied=false retryable=true，零持久化
        Fixture retryable = newFixture();
        seedPosition(retryable, retryable.allocation().getId(), "LONG", "0.01");
        PositionProtection retryProtection = seedProtection(retryable, "ATTACHED");
        DEEPCOIN.setPositionsJson(
                "[{\"instId\":\"BTC-USDT-SWAP\",\"pos\":\"5\",\"posSide\":\"long\"}]");
        ProtectionAction pendingRetry = seedPendingAction(
                retryProtection, "FALLBACK_CLOSE", "auto-fallback-1");
        JsonNode retryResponse = performInternal(
                INTERNAL_TOKEN, retryProtection.getPublicId().toString(),
                "FALLBACK_CLOSE", "auto-fallback-1");
        assertThat(retryResponse.get("applied").asBoolean()).isFalse();
        assertThat(retryResponse.get("retryable").asBoolean()).isTrue();
        assertThat(retryResponse.get("code").asString()).isEqualTo("VENUE_POSITION_MISMATCH");
        assertThat(retryResponse.get("statusBefore").asString()).isEqualTo("ATTACHED");
        assertThat(retryResponse.get("statusAfter").asString()).isEqualTo("ATTACHED");
        ProtectActionRow retryRow =
                loadKeyed(retryProtection.getId(), "FALLBACK_CLOSE", "auto-fallback-1");
        assertThat(retryRow.count).isEqualTo(1);
        assertThat(retryRow.action.getId()).isEqualTo(pendingRetry.getId());
        assertThat(retryRow.action.getStatus()).isEqualTo("PENDING");
        assertThat(protectionRepository.findById(retryProtection.getId()).orElseThrow().getStatus())
                .isEqualTo("ATTACHED");
        assertThat(eventRepository.findByProtectionIdOrderByIdAsc(retryProtection.getId())).isEmpty();
        assertThat(closeOrdersOf(retryable.task())).isEmpty();
        assertThat(DEEPCOIN.tradeWriteRequests()).isZero();
    }

    @Test
    void f50_restRetryableRESTINGOrderPending_recordsRejectedActionAndEvent() throws Exception {
        Fixture f = newFixture();
        seedPosition(f, f.allocation().getId(), "LONG", "0.01");
        PositionProtection protection = seedProtection(f, "ATTACHED");
        fixtures.seedOrderAndIntentForTask(
                f, f.task(), f.allocation().getId(), "OPEN", "LONG", "OPEN",
                new BigDecimal("0.01"), new BigDecimal("100000"), new BigDecimal("200"));

        MvcResult result = performAction(f, f.task().getPublicId().toString(),
                protection.getPublicId().toString(), "FALLBACK_CLOSE", "force");
        assertThat(result.getResponse().getStatus()).isEqualTo(409);
        assertThat(jsonMapper.readTree(result.getResponse().getContentAsString())
                .get("message").asString()).isEqualTo("RESTING_ORDER_PENDING");
        List<ProtectionAction> actions =
                actionRepository.findByProtectionIdOrderByIdDesc(protection.getId());
        assertThat(actions).hasSize(1);
        assertThat(actions.get(0).getAction()).isEqualTo("FALLBACK_CLOSE");
        assertThat(actions.get(0).getStatus()).isEqualTo("REJECTED");
        assertThat(actions.get(0).getErrorCode()).isEqualTo("RESTING_ORDER_PENDING");
        JsonNode resultNode = jsonMapper.readTree(actions.get(0).getResult());
        assertThat(resultNode.get("applied").asBoolean()).isFalse();
        assertThat(resultNode.get("retryable").asBoolean()).isTrue();
        assertThat(resultNode.get("code").asString()).isEqualTo("RESTING_ORDER_PENDING");
        List<ProtectionEvent> events =
                eventRepository.findByProtectionIdOrderByIdAsc(protection.getId());
        assertThat(events).hasSize(1);
        assertThat(events.get(0).getEventType()).isEqualTo("manual_action_rejected");
        assertThat(jsonMapper.readTree(events.get(0).getDetail()).get("errorCode").asString())
                .isEqualTo("RESTING_ORDER_PENDING");
        assertThat(events.stream().anyMatch(e -> "fallback_failed".equals(e.getEventType()))).isFalse();
        PositionProtection after = protectionRepository.findById(protection.getId()).orElseThrow();
        assertThat(after.getStatus()).isEqualTo("ATTACHED");
        assertThat(after.getCancelRequestedAt()).isNull();
        assertThat(closeOrdersOf(f.task())).isEmpty();
        assertThat(DEEPCOIN.tradeWriteRequests()).isZero();
    }

    @Test
    void f55_javaFallbackEventsAreSingleOwnedAndNeverUsePythonExclusiveNames() throws Exception {
        java.util.Set<String> pythonOnly = java.util.Set.of(
                "fallback_requested", "fallback_dispatch_outcome", "fallback_retry_scheduled",
                "fallback_dispatch_failed", "fallback_filled", "fallback_disabled",
                "cancel_latch_cleared");

        Fixture success = newFixture();
        seedPosition(success, success.allocation().getId(), "LONG", "0.01");
        PositionProtection successProtection = seedProtection(success, "ATTACHED");
        DEEPCOIN.setPositionsJson(POS_10_LONG);
        JsonNode successResponse = performInternal(
                INTERNAL_TOKEN, successProtection.getPublicId().toString(),
                "FALLBACK_CLOSE", "auto-fallback-1");
        assertThat(successResponse.get("applied").asBoolean()).isTrue();
        List<String> successEvents = eventRepository
                .findByProtectionIdOrderByIdAsc(successProtection.getId()).stream()
                .map(ProtectionEvent::getEventType).toList();
        assertThat(successEvents.stream().filter("fallback_submitted"::equals).count())
                .isLessThanOrEqualTo(1);
        assertThat(successEvents.stream().filter("fallback_failed"::equals).count()).isZero();
        assertThat(successEvents).noneMatch(pythonOnly::contains);
        assertThat(successEvents.stream().filter("fallback_submitted"::equals).count()).isEqualTo(1);

        Fixture failure = newFixture();
        seedPosition(failure, failure.allocation().getId(), "LONG", "0.01");
        PositionProtection failureProtection = seedProtection(failure, "ATTACHED");
        DEEPCOIN.setPositionsJson(POS_10_LONG);
        fixtures.clearCandles(BTC);
        JsonNode failureResponse = performInternal(
                INTERNAL_TOKEN, failureProtection.getPublicId().toString(),
                "FALLBACK_CLOSE", "auto-fallback-1");
        assertThat(failureResponse.get("applied").asBoolean()).isFalse();
        List<String> failureEvents = eventRepository
                .findByProtectionIdOrderByIdAsc(failureProtection.getId()).stream()
                .map(ProtectionEvent::getEventType).toList();
        assertThat(failureEvents.stream().filter("fallback_failed"::equals).count())
                .isLessThanOrEqualTo(1);
        assertThat(failureEvents.stream().filter("fallback_submitted"::equals).count()).isZero();
        assertThat(failureEvents).noneMatch(pythonOnly::contains);
        assertThat(failureEvents.stream().filter("fallback_failed"::equals).count()).isEqualTo(1);
    }

    @Test
    void f58_allowedActionsMatchesPostPreconditions() throws Exception {
        // 在途兜底 → GET 不含 REARM，POST REARM 409 FALLBACK_IN_FLIGHT
        Fixture fallbackFixture = newFixture();
        seedPosition(fallbackFixture, fallbackFixture.allocation().getId(), "LONG", "0.01");
        PositionProtection fallbackProtection = seedProtection(fallbackFixture, "MANUAL_REVIEW");
        OrderSubmitIntent fallbackIntent = fixtures.seedOrderAndIntentForTask(
                fallbackFixture, fallbackFixture.task(), fallbackFixture.allocation().getId(),
                "PENDING", "LONG", "CLOSE", new BigDecimal("0.01"), new BigDecimal("100000"),
                new BigDecimal("200"));
        fallbackProtection.setFallbackOrderId(fallbackIntent.getOrderId());
        protectionRepository.saveAndFlush(fallbackProtection);
        JsonNode fallbackItem = getProtectionItem(
                fallbackFixture, fallbackFixture.task().getPublicId().toString(),
                fallbackProtection.getPublicId().toString());
        assertThat(allowedActionsOf(fallbackItem)).doesNotContain("REARM");
        MvcResult fallbackRearm = performAction(fallbackFixture,
                fallbackFixture.task().getPublicId().toString(),
                fallbackProtection.getPublicId().toString(), "REARM", null);
        assertThat(fallbackRearm.getResponse().getStatus()).isEqualTo(409);
        assertThat(jsonMapper.readTree(fallbackRearm.getResponse().getContentAsString())
                .get("message").asString()).isEqualTo("FALLBACK_IN_FLIGHT");

        // 0.2/1.0 在途部分平仓单 → GET 不含 FALLBACK_CLOSE；POST 409 PARTIAL_CLOSE_IN_FLIGHT
        Fixture partialFixture = newFixture();
        seedPosition(partialFixture, partialFixture.allocation().getId(), "LONG", "1");
        PositionProtection partialProtection = seedProtection(partialFixture, "ATTACHED");
        fixtures.seedOrderAndIntentForTask(
                partialFixture, partialFixture.task(), partialFixture.allocation().getId(),
                "PENDING", "LONG", "CLOSE", new BigDecimal("0.2"), new BigDecimal("100000"),
                new BigDecimal("200"));
        JsonNode partialItem = getProtectionItem(
                partialFixture, partialFixture.task().getPublicId().toString(),
                partialProtection.getPublicId().toString());
        assertThat(allowedActionsOf(partialItem)).doesNotContain("FALLBACK_CLOSE");
        MvcResult partialPost = performAction(partialFixture,
                partialFixture.task().getPublicId().toString(),
                partialProtection.getPublicId().toString(), "FALLBACK_CLOSE", "post");
        assertThat(partialPost.getResponse().getStatus()).isEqualTo(409);
        assertThat(jsonMapper.readTree(partialPost.getResponse().getContentAsString())
                .get("message").asString()).isEqualTo("PARTIAL_CLOSE_IN_FLIGHT");

        // 覆盖全部持仓的在途全平单 → GET 含 FALLBACK_CLOSE；POST 200 EXISTING_CLOSE
        Fixture coveringFixture = newFixture();
        seedPosition(coveringFixture, coveringFixture.allocation().getId(), "LONG", "1");
        PositionProtection coveringProtection = seedProtection(coveringFixture, "ATTACHED");
        fixtures.seedOrderAndIntentForTask(
                coveringFixture, coveringFixture.task(), coveringFixture.allocation().getId(),
                "PENDING", "LONG", "CLOSE", new BigDecimal("1"), new BigDecimal("100000"),
                new BigDecimal("200"));
        JsonNode coveringItem = getProtectionItem(
                coveringFixture, coveringFixture.task().getPublicId().toString(),
                coveringProtection.getPublicId().toString());
        assertThat(allowedActionsOf(coveringItem)).contains("FALLBACK_CLOSE");
        MvcResult coveringPost = performAction(coveringFixture,
                coveringFixture.task().getPublicId().toString(),
                coveringProtection.getPublicId().toString(), "FALLBACK_CLOSE", "post");
        assertThat(coveringPost.getResponse().getStatus()).isEqualTo(200);
        assertThat(jsonMapper.readTree(coveringPost.getResponse().getContentAsString())
                .get("outcome").asString()).isEqualTo("EXISTING_CLOSE");

        // RESTING 意图（OPEN）→ GET 不含 FALLBACK_CLOSE；POST 409 RESTING_ORDER_PENDING
        Fixture restingFixture = newFixture();
        seedPosition(restingFixture, restingFixture.allocation().getId(), "LONG", "0.01");
        PositionProtection restingProtection = seedProtection(restingFixture, "ATTACHED");
        fixtures.seedOrderAndIntentForTask(
                restingFixture, restingFixture.task(), restingFixture.allocation().getId(),
                "OPEN", "LONG", "OPEN", new BigDecimal("0.01"), new BigDecimal("100000"),
                new BigDecimal("200"));
        JsonNode restingItem = getProtectionItem(
                restingFixture, restingFixture.task().getPublicId().toString(),
                restingProtection.getPublicId().toString());
        assertThat(allowedActionsOf(restingItem)).doesNotContain("FALLBACK_CLOSE");
        MvcResult restingPost = performAction(restingFixture,
                restingFixture.task().getPublicId().toString(),
                restingProtection.getPublicId().toString(), "FALLBACK_CLOSE", "post");
        assertThat(restingPost.getResponse().getStatus()).isEqualTo(409);
        assertThat(jsonMapper.readTree(restingPost.getResponse().getContentAsString())
                .get("message").asString()).isEqualTo("RESTING_ORDER_PENDING");

        // UNKNOWN 类意图 → GET 不含 FALLBACK_CLOSE；POST 409 UNKNOWN_ORDER_PENDING
        Fixture unknownIntentFixture = newFixture();
        seedPosition(unknownIntentFixture, unknownIntentFixture.allocation().getId(), "LONG", "0.01");
        PositionProtection unknownIntentProtection = seedProtection(unknownIntentFixture, "ATTACHED");
        fixtures.seedOrderAndIntentForTask(
                unknownIntentFixture, unknownIntentFixture.task(),
                unknownIntentFixture.allocation().getId(), "UNKNOWN", "LONG", "OPEN",
                new BigDecimal("0.01"), new BigDecimal("100000"), new BigDecimal("200"));
        JsonNode unknownIntentItem = getProtectionItem(
                unknownIntentFixture, unknownIntentFixture.task().getPublicId().toString(),
                unknownIntentProtection.getPublicId().toString());
        assertThat(allowedActionsOf(unknownIntentItem)).doesNotContain("FALLBACK_CLOSE");
        MvcResult unknownIntentPost = performAction(unknownIntentFixture,
                unknownIntentFixture.task().getPublicId().toString(),
                unknownIntentProtection.getPublicId().toString(), "FALLBACK_CLOSE", "post");
        assertThat(unknownIntentPost.getResponse().getStatus()).isEqualTo(409);
        assertThat(jsonMapper.readTree(unknownIntentPost.getResponse().getContentAsString())
                .get("message").asString()).isEqualTo("UNKNOWN_ORDER_PENDING");

        // R30 F-74：UNKNOWN 腿 + 有持仓 + MANUAL_REVIEW → GET 不下发 REARM/MARK_RESOLVED，
        // 但显式标志 requiresUnknownLegAcknowledgement=true；POST 无确认 409，带确认+reason 成功。
        Fixture unknownWithPosition = newFixture();
        seedPosition(unknownWithPosition, unknownWithPosition.allocation().getId(), "LONG", "0.01");
        PositionProtection unknownProtection = seedProtection(unknownWithPosition, "MANUAL_REVIEW");
        ProtectionLeg unknownLeg = seedLeg(
                unknownWithPosition, unknownProtection, "STOP_LOSS", 1, "UNKNOWN", legClientOrderId());
        JsonNode unknownItem = getProtectionItem(
                unknownWithPosition, unknownWithPosition.task().getPublicId().toString(),
                unknownProtection.getPublicId().toString());
        assertThat(allowedActionsOf(unknownItem)).doesNotContain("REARM");
        assertThat(allowedActionsOf(unknownItem)).doesNotContain("MARK_RESOLVED");
        assertThat(unknownItem.get("requiresUnknownLegAcknowledgement").asBoolean()).isTrue();
        MvcResult unknownRearmNoAck = performAction(unknownWithPosition,
                unknownWithPosition.task().getPublicId().toString(),
                unknownProtection.getPublicId().toString(), "REARM", "no ack");
        assertThat(unknownRearmNoAck.getResponse().getStatus()).isEqualTo(409);
        assertThat(jsonMapper.readTree(unknownRearmNoAck.getResponse().getContentAsString())
                .get("message").asString()).isEqualTo("LEG_UNKNOWN_PENDING");
        assertThat(protectionRepository.findById(unknownProtection.getId()).orElseThrow().getStatus())
                .isEqualTo("MANUAL_REVIEW");
        MvcResult unknownRearmAck = performAction(unknownWithPosition,
                unknownWithPosition.task().getPublicId().toString(),
                unknownProtection.getPublicId().toString(), "REARM", "已人工核对", true);
        assertThat(unknownRearmAck.getResponse().getStatus()).isEqualTo(200);
        JsonNode unknownRearmBody = jsonMapper.readTree(unknownRearmAck.getResponse().getContentAsString());
        assertThat(unknownRearmBody.get("outcome").asString()).isEqualTo("REARMED");
        assertThat(unknownRearmBody.get("statusAfter").asString()).isEqualTo("ATTACHING");
        assertThat(protectionRepository.findById(unknownProtection.getId()).orElseThrow().getStatus())
                .isEqualTo("ATTACHING");
        assertThat(legRepository.findById(unknownLeg.getId()).orElseThrow().getStatus())
                .isEqualTo("REJECTED");

        // 无持仓 + ALERT_ONLY + 仅 UNKNOWN 腿 → GET 不下发 MARK_RESOLVED、标志 true；
        // POST 无确认 409，带确认+reason → RESOLVED/CLOSED。
        Fixture unknownOnly = newFixture();
        PositionProtection unknownOnlyProtection = seedProtection(unknownOnly, "ALERT_ONLY");
        ProtectionLeg unknownOnlyLeg = seedLeg(
                unknownOnly, unknownOnlyProtection, "STOP_LOSS", 1, "UNKNOWN", legClientOrderId());
        JsonNode unknownOnlyItem = getProtectionItem(
                unknownOnly, unknownOnly.task().getPublicId().toString(),
                unknownOnlyProtection.getPublicId().toString());
        assertThat(allowedActionsOf(unknownOnlyItem)).doesNotContain("MARK_RESOLVED");
        assertThat(allowedActionsOf(unknownOnlyItem)).doesNotContain("REARM");
        assertThat(unknownOnlyItem.get("requiresUnknownLegAcknowledgement").asBoolean()).isTrue();
        MvcResult unknownResolveNoAck = performAction(unknownOnly,
                unknownOnly.task().getPublicId().toString(),
                unknownOnlyProtection.getPublicId().toString(), "MARK_RESOLVED", "no ack");
        assertThat(unknownResolveNoAck.getResponse().getStatus()).isEqualTo(409);
        assertThat(jsonMapper.readTree(unknownResolveNoAck.getResponse().getContentAsString())
                .get("message").asString()).isEqualTo("LEG_UNKNOWN_PENDING");
        assertThat(protectionRepository.findById(unknownOnlyProtection.getId()).orElseThrow().getStatus())
                .isEqualTo("ALERT_ONLY");
        MvcResult unknownResolveAck = performAction(unknownOnly,
                unknownOnly.task().getPublicId().toString(),
                unknownOnlyProtection.getPublicId().toString(), "MARK_RESOLVED", "已人工核对", true);
        assertThat(unknownResolveAck.getResponse().getStatus()).isEqualTo(200);
        JsonNode unknownResolveBody = jsonMapper.readTree(unknownResolveAck.getResponse().getContentAsString());
        assertThat(unknownResolveBody.get("outcome").asString()).isEqualTo("RESOLVED");
        assertThat(unknownResolveBody.get("statusAfter").asString()).isEqualTo("CLOSED");
        assertThat(protectionRepository.findById(unknownOnlyProtection.getId()).orElseThrow().getStatus())
                .isEqualTo("CLOSED");
        assertThat(legRepository.findById(unknownOnlyLeg.getId()).orElseThrow().getStatus())
                .isEqualTo("REJECTED");

        // 无持仓 + ALERT_ONLY + OPEN 腿（另有 UNKNOWN）→ GET 不含 MARK_RESOLVED
        Fixture openLeg = newFixture();
        PositionProtection openProtection = seedProtection(openLeg, "ALERT_ONLY");
        seedLeg(openLeg, openProtection, "STOP_LOSS", 1, "OPEN", legClientOrderId());
        seedLeg(openLeg, openProtection, "TAKE_PROFIT", 1, "UNKNOWN", legClientOrderId());
        JsonNode openItem = getProtectionItem(
                openLeg, openLeg.task().getPublicId().toString(),
                openProtection.getPublicId().toString());
        assertThat(allowedActionsOf(openItem)).doesNotContain("MARK_RESOLVED");

        // 无腿且持仓=0 → GET 含 MARK_RESOLVED，requiresUnknownLegAcknowledgement=false
        Fixture noLegs = newFixture();
        PositionProtection noLegsProtection = seedProtection(noLegs, "ALERT_ONLY");
        JsonNode noLegsItem = getProtectionItem(
                noLegs, noLegs.task().getPublicId().toString(),
                noLegsProtection.getPublicId().toString());
        assertThat(allowedActionsOf(noLegsItem)).contains("MARK_RESOLVED");
        assertThat(noLegsItem.get("requiresUnknownLegAcknowledgement").asBoolean()).isFalse();
    }

    // ------------------------------------------------------------------
    // R30 F-66 / F-67 / F-73 / F-76 / F-78

    private Map<String, Object> closeOrderBody(
            Fixture f, String side, String quantity, String direction, String positionEffect) {
        Map<String, Object> body = new LinkedHashMap<>();
        body.put("accountPublicId", f.account().getPublicId().toString());
        body.put("instrumentId", BTC);
        body.put("side", side);
        body.put("quantity", quantity);
        body.put("price", "100000");
        body.put("mode", "LIVE");
        body.put("direction", direction);
        body.put("positionEffect", positionEffect);
        return body;
    }

    @Test
    void f66_postOrdersClose_fullSetsCancelRequested_partialDoesNot() throws Exception {
        // CreateOrderRequest 无 targetPositionId/tradeTaskId 字段；/api/v1/paper/orders 目前可直达
        // createRealOrder 的形式是自动定位目标持仓且目标杠杆=1（DEEPCOIN 规格同步 lever=1），
        // 旧 LIVE 非真实杠杆校验不拦。使用 LONG + leverage=1 走该既有入口。

        // 部分平仓 0.2 / 1.0：不置位
        Fixture partial = newFixture();
        fixtures.seedPositionForTask(
                partial, partial.task(), partial.allocation().getId(),
                "LONG", "1", "100000", 1, "200");
        PositionProtection partialProtection = seedProtection(partial, "ATTACHED");
        DEEPCOIN.setPositionsJson(POS_1000_LONG);
        DEEPCOIN.setLever("1");
        mockMvc.perform(post("/api/v1/paper/orders")
                        .header(HttpHeaders.AUTHORIZATION, "Bearer " + partial.token())
                        .contentType(MediaType.APPLICATION_JSON)
                        .content(jsonMapper.writeValueAsString(
                                closeOrderBody(partial, "SELL", "0.2", "LONG", "CLOSE"))))
                .andExpect(status().isCreated());
        assertThat(closeOrdersOf(partial.task())).hasSize(1);
        assertThat(closeOrdersOf(partial.task()).get(0).getQuantity())
                .isEqualByComparingTo("0.2");
        assertThat(protectionRepository.findById(partialProtection.getId()).orElseThrow()
                .getCancelRequestedAt()).isNull();

        // 全平 1.0 / 1.0（显式 direction/positionEffect）：置位
        Fixture full = newFixture();
        fixtures.seedPositionForTask(
                full, full.task(), full.allocation().getId(),
                "LONG", "1", "100000", 1, "200");
        PositionProtection fullProtection = seedProtection(full, "ATTACHED");
        DEEPCOIN.setPositionsJson(POS_1000_LONG);
        DEEPCOIN.setLever("1");
        mockMvc.perform(post("/api/v1/paper/orders")
                        .header(HttpHeaders.AUTHORIZATION, "Bearer " + full.token())
                        .contentType(MediaType.APPLICATION_JSON)
                        .content(jsonMapper.writeValueAsString(
                                closeOrderBody(full, "SELL", "1", "LONG", "CLOSE"))))
                .andExpect(status().isCreated());
        assertThat(closeOrdersOf(full.task())).hasSize(1);
        assertThat(closeOrdersOf(full.task()).get(0).getQuantity())
                .isEqualByComparingTo("1");
        assertThat(protectionRepository.findById(fullProtection.getId()).orElseThrow()
                .getCancelRequestedAt()).isNotNull();

        // 第二形式：省略 direction/positionEffect，由 SELL 推断 LONG + CLOSE 的全平同样置位
        Fixture inferred = newFixture();
        fixtures.seedPositionForTask(
                inferred, inferred.task(), inferred.allocation().getId(),
                "LONG", "1", "100000", 1, "200");
        PositionProtection inferredProtection = seedProtection(inferred, "ATTACHED");
        DEEPCOIN.setPositionsJson(POS_1000_LONG);
        DEEPCOIN.setLever("1");
        Map<String, Object> inferredBody = new LinkedHashMap<>();
        inferredBody.put("accountPublicId", inferred.account().getPublicId().toString());
        inferredBody.put("instrumentId", BTC);
        inferredBody.put("side", "SELL");
        inferredBody.put("quantity", "1");
        inferredBody.put("price", "100000");
        inferredBody.put("mode", "LIVE");
        mockMvc.perform(post("/api/v1/paper/orders")
                        .header(HttpHeaders.AUTHORIZATION, "Bearer " + inferred.token())
                        .contentType(MediaType.APPLICATION_JSON)
                        .content(jsonMapper.writeValueAsString(inferredBody)))
                .andExpect(status().isCreated());
        assertThat(closeOrdersOf(inferred.task())).hasSize(1);
        assertThat(closeOrdersOf(inferred.task()).get(0).getDirection()).isEqualTo("LONG");
        assertThat(closeOrdersOf(inferred.task()).get(0).getPositionEffect()).isEqualTo("CLOSE");
        assertThat(closeOrdersOf(inferred.task()).get(0).getQuantity())
                .isEqualByComparingTo("1");
        assertThat(protectionRepository.findById(inferredProtection.getId()).orElseThrow()
                .getCancelRequestedAt()).isNotNull();
    }

    @Test
    void f67_multiRowDisableWithClose_twoRowsAndThreeRows_setsCancelRequested() {
        // 两行 0.5 + 0.5（不同 allocation）：同一事务内全平 → 置位
        Fixture two = newFixture();
        seedPosition(two, two.allocation().getId(), "LONG", "0.5");
        fixtures.seedPositionForTask(
                two, two.task(), null, "LONG", "0.5", "100000", 5, "200");
        PositionProtection twoProtection = seedProtection(two, "ATTACHED");
        DEEPCOIN.setPositionsJson(POS_1000_LONG);
        tradeTaskService.disable(two.principal(), two.task().getPublicId().toString(), true);
        List<Order> twoCloses = closeOrdersOf(two.task());
        assertThat(twoCloses).hasSize(2);
        assertThat(twoCloses).allSatisfy(order -> assertThat(order.getQuantity())
                .isEqualByComparingTo("0.5"));
        assertThat(protectionRepository.findById(twoProtection.getId()).orElseThrow()
                .getCancelRequestedAt()).isNotNull();

        // 三行 0.3 + 0.3 + 0.4（不同 allocation）：同一事务内全平 → 置位
        Fixture three = newFixture();
        var thirdAllocation = fixtures.newAllocationWithNewStrategy(three, "20000");
        seedPosition(three, three.allocation().getId(), "LONG", "0.3");
        fixtures.seedPositionForTask(
                three, three.task(), null, "LONG", "0.3", "100000", 5, "200");
        fixtures.seedPositionForTask(
                three, three.task(), thirdAllocation.getId(), "LONG", "0.4", "100000", 5, "200");
        PositionProtection threeProtection = seedProtection(three, "ATTACHED");
        DEEPCOIN.setPositionsJson(POS_1000_LONG);
        tradeTaskService.disable(three.principal(), three.task().getPublicId().toString(), true);
        List<Order> threeCloses = closeOrdersOf(three.task());
        assertThat(threeCloses).hasSize(3);
        assertThat(threeCloses.stream().map(Order::getQuantity)
                .reduce(BigDecimal.ZERO, BigDecimal::add)).isEqualByComparingTo("1");
        assertThat(protectionRepository.findById(threeProtection.getId()).orElseThrow()
                .getCancelRequestedAt()).isNotNull();
    }

    @Test
    void f67_sequentialPerPositionClose_twoRowsSetsOnSecond_onlyOneLeavesNull()
            throws Exception {
        Fixture f = newFixture();
        Position row1 = seedPosition(f, f.allocation().getId(), "LONG", "0.5");
        Position row2 = fixtures.seedPositionForTask(
                f, f.task(), null, "LONG", "0.5", "100000", 5, "200");
        PositionProtection protection = seedProtection(f, "ATTACHED");
        DEEPCOIN.setPositionsJson(POS_1000_LONG);

        // 首单未成交前只平第一行（0.5 / 1.0）：不置位
        mockMvc.perform(post("/api/v1/paper/accounts/{accountId}/positions/{instrumentId}/close",
                        f.account().getPublicId(), BTC)
                        .header(HttpHeaders.AUTHORIZATION, "Bearer " + f.token())
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("{\"positionId\":" + row1.getId()
                                + ",\"direction\":\"LONG\",\"quantity\":\"0.5\"}"))
                .andExpect(status().isCreated());
        assertThat(closeOrdersOf(f.task())).hasSize(1);
        assertThat(protectionRepository.findById(protection.getId()).orElseThrow()
                .getCancelRequestedAt()).isNull();

        // 首单未成交前再平第二行（合计 1.0 / 1.0）：第二单后置位
        mockMvc.perform(post("/api/v1/paper/accounts/{accountId}/positions/{instrumentId}/close",
                        f.account().getPublicId(), BTC)
                        .header(HttpHeaders.AUTHORIZATION, "Bearer " + f.token())
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("{\"positionId\":" + row2.getId()
                                + ",\"direction\":\"LONG\",\"quantity\":\"0.5\"}"))
                .andExpect(status().isCreated());
        assertThat(closeOrdersOf(f.task())).hasSize(2);
        assertThat(protectionRepository.findById(protection.getId()).orElseThrow()
                .getCancelRequestedAt()).isNotNull();
    }

    @Test
    void f73_coveringCloseOrderInCancelFlow_returnsRetryable_thenSubmitsAfterTerminal()
            throws Exception {
        Fixture f = newFixture();
        seedPosition(f, f.allocation().getId(), "LONG", "1");
        PositionProtection protection = seedProtection(f, "ATTACHED");
        DEEPCOIN.setPositionsJson(POS_1000_LONG);
        OrderSubmitIntent cancelling = fixtures.seedOrderAndIntentForTask(
                f, f.task(), f.allocation().getId(), "CANCEL_PENDING", "LONG", "CLOSE",
                new BigDecimal("1"), new BigDecimal("100000"), new BigDecimal("200"));
        Order oldOrder = orderRepository.findById(cancelling.getOrderId()).orElseThrow();
        ProtectionAction pending = seedPendingAction(protection, "FALLBACK_CLOSE", "auto-cancel-1");

        JsonNode first = performInternal(
                INTERNAL_TOKEN, protection.getPublicId().toString(),
                "FALLBACK_CLOSE", "auto-cancel-1");
        assertThat(first.get("applied").asBoolean()).isFalse();
        assertThat(first.get("retryable").asBoolean()).isTrue();
        assertThat(first.get("code").asString()).isEqualTo("CLOSE_CANCEL_IN_FLIGHT");
        assertThat(first.get("statusBefore").asString()).isEqualTo("ATTACHED");
        assertThat(first.get("statusAfter").asString()).isEqualTo("ATTACHED");
        assertThat(first.get("orderPublicId").isNull()).isTrue();
        ProtectActionRow pendingRow = loadKeyed(protection.getId(), "FALLBACK_CLOSE", "auto-cancel-1");
        assertThat(pendingRow.count).isEqualTo(1);
        assertThat(pendingRow.action.getId()).isEqualTo(pending.getId());
        assertThat(pendingRow.action.getStatus()).isEqualTo("PENDING");
        assertThat(eventRepository.findByProtectionIdOrderByIdAsc(protection.getId())).isEmpty();
        PositionProtection afterRetry = protectionRepository.findById(protection.getId()).orElseThrow();
        assertThat(afterRetry.getStatus()).isEqualTo("ATTACHED");
        assertThat(afterRetry.getCancelRequestedAt()).isNull();
        assertThat(closeOrdersOf(f.task())).hasSize(1);
        assertThat(intentRepository.findByTradeTaskId(f.task().getId())).hasSize(1);
        assertThat(DEEPCOIN.tradeWriteRequests()).isZero();
        Mockito.verify(paperPositionService, Mockito.never()).closePositionShareWithPreflight(
                ArgumentMatchers.any(),
                ArgumentMatchers.any(),
                ArgumentMatchers.any(),
                ArgumentMatchers.any(),
                ArgumentMatchers.any());

        // 旧单终态 CANCELED 后再次调用 → 新建全平单（仅一张在途全平单）
        oldOrder.setStatus("CANCELLED");
        orderRepository.saveAndFlush(oldOrder);
        cancelling.setState("CANCELED");
        intentRepository.saveAndFlush(cancelling);
        seedPendingAction(protection, "FALLBACK_CLOSE", "auto-cancel-2");
        JsonNode second = performInternal(
                INTERNAL_TOKEN, protection.getPublicId().toString(),
                "FALLBACK_CLOSE", "auto-cancel-2");
        assertThat(second.get("applied").asBoolean()).isTrue();
        assertThat(second.get("retryable").asBoolean()).isFalse();
        assertThat(second.get("code").asString()).isEqualTo("CLOSE_SUBMITTED");
        String newOrderPublicId = second.get("orderPublicId").asString();
        assertThat(newOrderPublicId).isNotBlank();
        assertThat(newOrderPublicId).isNotEqualTo(oldOrder.getPublicId().toString());
        List<Order> closes = closeOrdersOf(f.task());
        assertThat(closes).hasSize(2);
        Order newClose = closes.stream()
                .filter(order -> order.getPublicId().toString().equals(newOrderPublicId))
                .findFirst().orElseThrow();
        assertThat(newClose.getQuantity()).isEqualByComparingTo("1");
        assertThat(newClose.getStatus()).isEqualTo("NEW");
        assertThat(closes.stream().filter(order -> "NEW".equalsIgnoreCase(order.getStatus())).count())
                .isEqualTo(1);
        PositionProtection afterSubmit = protectionRepository.findById(protection.getId())
                .orElseThrow();
        assertThat(afterSubmit.getStatus()).isEqualTo("FALLBACK_CLOSE");
        assertThat(afterSubmit.getFallbackOrderId()).isEqualTo(newClose.getId());
        assertThat(afterSubmit.getCancelRequestedAt()).isNotNull();
        Mockito.verify(paperPositionService, Mockito.times(1)).closePositionShareWithPreflight(
                ArgumentMatchers.any(),
                ArgumentMatchers.any(),
                ArgumentMatchers.any(),
                ArgumentMatchers.any(),
                ArgumentMatchers.any());
        assertThat(DEEPCOIN.tradeWriteRequests()).isZero();

        // 平台订单已 CANCELLED 而意图仍 OPEN（未终态）→ 同样不可作为覆盖，返回可重试
        Fixture platform = newFixture();
        seedPosition(platform, platform.allocation().getId(), "LONG", "1");
        PositionProtection platformProtection = seedProtection(platform, "ATTACHED");
        DEEPCOIN.setPositionsJson(POS_1000_LONG);
        OrderSubmitIntent openIntent = fixtures.seedOrderAndIntentForTask(
                platform, platform.task(), platform.allocation().getId(), "OPEN", "LONG", "CLOSE",
                new BigDecimal("1"), new BigDecimal("100000"), new BigDecimal("200"));
        Order platformOrder = orderRepository.findById(openIntent.getOrderId()).orElseThrow();
        platformOrder.setStatus("CANCELLED");
        orderRepository.saveAndFlush(platformOrder);
        JsonNode platformResp = performInternal(
                INTERNAL_TOKEN, platformProtection.getPublicId().toString(),
                "FALLBACK_CLOSE", "auto-platform-1");
        assertThat(platformResp.get("applied").asBoolean()).isFalse();
        assertThat(platformResp.get("retryable").asBoolean()).isTrue();
        assertThat(platformResp.get("code").asString()).isEqualTo("CLOSE_CANCEL_IN_FLIGHT");
        assertThat(closeOrdersOf(platform.task())).hasSize(1);
        assertThat(protectionRepository.findById(platformProtection.getId()).orElseThrow()
                .getCancelRequestedAt()).isNull();
        assertThat(DEEPCOIN.tradeWriteRequests()).isZero();

        // REST 人工调用沿用 retryable 语义：409 + REJECTED 动作行 + manual_action_rejected 事件
        MvcResult rest = performAction(platform,
                platform.task().getPublicId().toString(),
                platformProtection.getPublicId().toString(), "FALLBACK_CLOSE", "manual retry");
        assertThat(rest.getResponse().getStatus()).isEqualTo(409);
        assertThat(jsonMapper.readTree(rest.getResponse().getContentAsString())
                .get("message").asString()).isEqualTo("CLOSE_CANCEL_IN_FLIGHT");
        List<ProtectionAction> rejectedActions =
                actionRepository.findByProtectionIdOrderByIdDesc(platformProtection.getId());
        assertThat(rejectedActions).hasSize(1);
        assertThat(rejectedActions.get(0).getAction()).isEqualTo("FALLBACK_CLOSE");
        assertThat(rejectedActions.get(0).getStatus()).isEqualTo("REJECTED");
        assertThat(rejectedActions.get(0).getErrorCode()).isEqualTo("CLOSE_CANCEL_IN_FLIGHT");
        JsonNode rejectedResult = jsonMapper.readTree(rejectedActions.get(0).getResult());
        assertThat(rejectedResult.get("applied").asBoolean()).isFalse();
        assertThat(rejectedResult.get("retryable").asBoolean()).isTrue();
        assertThat(rejectedResult.get("code").asString()).isEqualTo("CLOSE_CANCEL_IN_FLIGHT");
        List<ProtectionEvent> rejectedEvents =
                eventRepository.findByProtectionIdOrderByIdAsc(platformProtection.getId());
        assertThat(rejectedEvents).hasSize(1);
        assertThat(rejectedEvents.get(0).getEventType()).isEqualTo("manual_action_rejected");
        assertThat(jsonMapper.readTree(rejectedEvents.get(0).getDetail()).get("errorCode").asString())
                .isEqualTo("CLOSE_CANCEL_IN_FLIGHT");
        assertThat(protectionRepository.findById(platformProtection.getId()).orElseThrow()
                .getStatus()).isEqualTo("ATTACHED");
        assertThat(protectionRepository.findById(platformProtection.getId()).orElseThrow()
                .getCancelRequestedAt()).isNull();
        assertThat(closeOrdersOf(platform.task())).hasSize(1);
        assertThat(DEEPCOIN.tradeWriteRequests()).isZero();
    }

    @Test
    void f78_multiRowFallback_repeatedCallWithNewKeyReturnsExistingClose_notPartial()
            throws Exception {
        Fixture f = newFixture();
        Position row1 = seedPosition(f, f.allocation().getId(), "LONG", "0.5");
        Position row2 = fixtures.seedPositionForTask(
                f, f.task(), null, "LONG", "0.5", "100000", 5, "200");
        PositionProtection protection = seedProtection(f, "ATTACHED");
        DEEPCOIN.setPositionsJson(POS_1000_LONG);

        JsonNode first = performInternal(
                INTERNAL_TOKEN, protection.getPublicId().toString(),
                "FALLBACK_CLOSE", "multi-1");
        assertThat(first.get("applied").asBoolean()).isTrue();
        assertThat(first.get("code").asString()).isEqualTo("CLOSE_SUBMITTED");
        List<Order> closes = closeOrdersOf(f.task()).stream()
                .sorted(java.util.Comparator.comparing(Order::getId))
                .toList();
        assertThat(closes).hasSize(2);
        assertThat(closes).allSatisfy(order -> assertThat(order.getQuantity())
                .isEqualByComparingTo("0.5"));
        assertThat(intentRepository.findByTradeTaskId(f.task().getId())).hasSize(2);
        Order firstOrder = closes.get(0);
        assertThat(first.get("orderPublicId").asString())
                .isEqualTo(firstOrder.getPublicId().toString());
        PositionProtection afterFirst = protectionRepository.findById(protection.getId())
                .orElseThrow();
        assertThat(afterFirst.getStatus()).isEqualTo("FALLBACK_CLOSE");
        assertThat(afterFirst.getFallbackOrderId()).isEqualTo(firstOrder.getId());

        // 新幂等键重复调用：集合覆盖成立 → EXISTING_CLOSE，绑定 id 最小的第一张单，不建第三张
        JsonNode repeated = performInternal(
                INTERNAL_TOKEN, protection.getPublicId().toString(),
                "FALLBACK_CLOSE", "multi-2");
        assertThat(repeated.get("applied").asBoolean()).isTrue();
        assertThat(repeated.get("retryable").asBoolean()).isFalse();
        assertThat(repeated.get("code").asString()).isEqualTo("EXISTING_CLOSE");
        assertThat(repeated.get("orderPublicId").asString())
                .isEqualTo(firstOrder.getPublicId().toString());
        assertThat(closeOrdersOf(f.task())).hasSize(2);
        assertThat(intentRepository.findByTradeTaskId(f.task().getId())).hasSize(2);
        PositionProtection afterRepeat = protectionRepository.findById(protection.getId())
                .orElseThrow();
        assertThat(afterRepeat.getFallbackOrderId()).isEqualTo(firstOrder.getId());
        assertThat(row1.getId()).isLessThan(row2.getId());
        assertThat(DEEPCOIN.tradeWriteRequests()).isZero();
    }

    @Test
    void f78_partialFillOrCancelledPair_existingCloseOrPartialRetryable() throws Exception {
        // 一张成交 0.5（持仓剩 0.5、另一张在途 0.5）→ 覆盖 → EXISTING_CLOSE
        Fixture filled = newFixture();
        seedPosition(filled, filled.allocation().getId(), "LONG", "0.5");
        PositionProtection filledProtection = seedProtection(filled, "ATTACHED");
        DEEPCOIN.setPositionsJson(POS_1000_LONG);
        OrderSubmitIntent filledIntent = fixtures.seedOrderAndIntentForTaskWithFilledContracts(
                filled, filled.task(), filled.allocation().getId(), "FILLED", "LONG", "CLOSE",
                new BigDecimal("0.5"), new BigDecimal("100000"), new BigDecimal("200"),
                new BigDecimal("500"));
        Order filledOrder = orderRepository.findById(filledIntent.getOrderId()).orElseThrow();
        filledOrder.setStatus("FILLED");
        orderRepository.saveAndFlush(filledOrder);
        OrderSubmitIntent remainingIntent = fixtures.seedOrderAndIntentForTask(
                filled, filled.task(), filled.allocation().getId(), "PENDING", "LONG", "CLOSE",
                new BigDecimal("0.5"), new BigDecimal("100000"), new BigDecimal("200"));
        Order remainingOrder = orderRepository.findById(remainingIntent.getOrderId()).orElseThrow();

        JsonNode existing = performInternal(
                INTERNAL_TOKEN, filledProtection.getPublicId().toString(),
                "FALLBACK_CLOSE", "fill-1");
        assertThat(existing.get("applied").asBoolean()).isTrue();
        assertThat(existing.get("retryable").asBoolean()).isFalse();
        assertThat(existing.get("code").asString()).isEqualTo("EXISTING_CLOSE");
        assertThat(existing.get("orderPublicId").asString())
                .isEqualTo(remainingOrder.getPublicId().toString());
        assertThat(closeOrdersOf(filled.task())).hasSize(2);
        assertThat(protectionRepository.findById(filledProtection.getId()).orElseThrow()
                .getFallbackOrderId()).isEqualTo(remainingOrder.getId());
        assertThat(DEEPCOIN.tradeWriteRequests()).isZero();

        // 两张中一张被撤（合计在途 0.5 < 1.0）→ PARTIAL_CLOSE_IN_FLIGHT 可重试
        Fixture cancelled = newFixture();
        seedPosition(cancelled, cancelled.allocation().getId(), "LONG", "1");
        PositionProtection cancelledProtection = seedProtection(cancelled, "ATTACHED");
        DEEPCOIN.setPositionsJson(POS_1000_LONG);
        OrderSubmitIntent cancelledIntent = fixtures.seedOrderAndIntentForTask(
                cancelled, cancelled.task(), cancelled.allocation().getId(), "OPEN", "LONG", "CLOSE",
                new BigDecimal("0.5"), new BigDecimal("100000"), new BigDecimal("200"));
        Order cancelledOrder = orderRepository.findById(cancelledIntent.getOrderId()).orElseThrow();
        cancelledOrder.setStatus("CANCELLED");
        orderRepository.saveAndFlush(cancelledOrder);
        cancelledIntent.setState("CANCELED");
        intentRepository.saveAndFlush(cancelledIntent);
        fixtures.seedOrderAndIntentForTask(
                cancelled, cancelled.task(), cancelled.allocation().getId(), "PENDING", "LONG", "CLOSE",
                new BigDecimal("0.5"), new BigDecimal("100000"), new BigDecimal("200"));
        JsonNode partial = performInternal(
                INTERNAL_TOKEN, cancelledProtection.getPublicId().toString(),
                "FALLBACK_CLOSE", "partial-1");
        assertThat(partial.get("applied").asBoolean()).isFalse();
        assertThat(partial.get("retryable").asBoolean()).isTrue();
        assertThat(partial.get("code").asString()).isEqualTo("PARTIAL_CLOSE_IN_FLIGHT");
        assertThat(closeOrdersOf(cancelled.task())).hasSize(2);
        assertThat(protectionRepository.findById(cancelledProtection.getId()).orElseThrow()
                .getCancelRequestedAt()).isNull();
        assertThat(DEEPCOIN.tradeWriteRequests()).isZero();
    }

    @Test
    void f78_remainingCloseQuantityDeductsFilledContracts_andCoverageFollows() throws Exception {
        Fixture f = newFixture();
        seedPosition(f, f.allocation().getId(), "LONG", "0.7");
        PositionProtection protection = seedProtection(f, "ATTACHED");
        DEEPCOIN.setPositionsJson(POS_1000_LONG);
        OrderSubmitIntent partial = fixtures.seedOrderAndIntentForTaskWithFilledContracts(
                f, f.task(), f.allocation().getId(), "PENDING", "LONG", "CLOSE",
                new BigDecimal("1"), new BigDecimal("100000"), new BigDecimal("200"),
                new BigDecimal("300"));
        Order order = orderRepository.findById(partial.getOrderId()).orElseThrow();
        // 1.0 的单成交 0.3（300 张 × ctVal 0.001）→ 剩余 0.7
        assertThat(closeSupport.remainingCloseQuantity(order)).isEqualByComparingTo("0.7");

        // 持仓 0.7 → 剩余 0.7 覆盖 → EXISTING_CLOSE
        JsonNode covered = performInternal(
                INTERNAL_TOKEN, protection.getPublicId().toString(),
                "FALLBACK_CLOSE", "deduct-1");
        assertThat(covered.get("applied").asBoolean()).isTrue();
        assertThat(covered.get("code").asString()).isEqualTo("EXISTING_CLOSE");
        assertThat(covered.get("orderPublicId").asString())
                .isEqualTo(order.getPublicId().toString());
        assertThat(closeOrdersOf(f.task())).hasSize(1);

        // 持仓变为 0.8 → 剩余 0.7 不再覆盖 → PARTIAL_CLOSE_IN_FLIGHT 可重试
        Position position = positionRepository.findAllByAccountIdAndInstrumentId(
                        f.account().getId(), BTC).stream()
                .filter(p -> f.task().getId().equals(p.getTradeTaskId()))
                .findFirst().orElseThrow();
        position.setQuantity(new BigDecimal("0.8"));
        positionRepository.saveAndFlush(position);
        JsonNode notCovered = performInternal(
                INTERNAL_TOKEN, protection.getPublicId().toString(),
                "FALLBACK_CLOSE", "deduct-2");
        assertThat(notCovered.get("applied").asBoolean()).isFalse();
        assertThat(notCovered.get("retryable").asBoolean()).isTrue();
        assertThat(notCovered.get("code").asString()).isEqualTo("PARTIAL_CLOSE_IN_FLIGHT");
        assertThat(closeOrdersOf(f.task())).hasSize(1);
        assertThat(DEEPCOIN.tradeWriteRequests()).isZero();
    }

    // ------------------------------------------------------------------
    // k) 删除路径在存在保护记录时被 409 PROTECTION_HISTORY_PRESENT 拒绝且零删除（V72 RESTRICT）

    @Test
    void k_deleteAccountWithProtection_rejectedWithProtectionHistoryPresent_rowsRetained() {
        DEEPCOIN.reset();
        Fixture f = fixtures.newRealFixture(BTC, "100000", "60000", false, false);
        PositionProtection protection = seedProtection(
                f, f.task(), null, "LONG", "90000", "120000", "CLOSED", "FULL_CLOSE");
        ProtectionLeg leg = seedLeg(f, protection, "STOP_LOSS", legClientOrderId());
        Order legOrder = seedLegOrder(f, protection, leg);
        Order entryOrder = orderRepository.findById(protection.getEntryOrderId()).orElseThrow();
        Instant now = Instant.now();
        ProtectionEvent event = new ProtectionEvent();
        event.setProtectionId(protection.getId());
        event.setEventType("closed");
        event.setDetail("{\"manual\":true}");
        event.setActor("SYSTEM");
        event.setCreatedAt(now);
        event = eventRepository.saveAndFlush(event);
        ProtectionAction action = new ProtectionAction();
        action.setPublicId(UUID.randomUUID());
        action.setProtectionId(protection.getId());
        action.setAction("MARK_RESOLVED");
        action.setActor("user:" + f.user().getPublicId());
        action.setStatus("APPLIED");
        action.setCreatedAt(now);
        action.setAppliedAt(now);
        action = actionRepository.saveAndFlush(action);

        UUID accountPublicId = f.account().getPublicId();
        long protectionId = protection.getId();
        long legId = leg.getId();
        long entryOrderId = entryOrder.getId();
        long legOrderId = legOrder.getId();
        long eventId = event.getId();
        long actionId = action.getId();

        org.assertj.core.api.Assertions.assertThatThrownBy(
                        () -> paperService.deleteAccount(f.principal(), accountPublicId.toString()))
                .isInstanceOfSatisfying(ApiException.class, ex -> {
                    assertThat(ex.getHttpStatus().value()).isEqualTo(409);
                    assertThat(ex.getCode()).isEqualTo(ErrorCode.CONFLICT);
                    assertThat(ex.getMessage()).isEqualTo("PROTECTION_HISTORY_PRESENT");
                    assertThat(ex.getMessageZh())
                            .isEqualTo("存在真实交易的保护与审计记录，只能归档不能删除");
                });

        assertThat(accountRepository.findByPublicId(accountPublicId)).isPresent();
        assertThat(orderRepository.findById(entryOrderId)).isPresent();
        assertThat(orderRepository.findById(legOrderId)).isPresent();
        assertThat(protectionRepository.findById(protectionId)).isPresent();
        assertThat(legRepository.findById(legId)).isPresent();
        assertThat(legRepository.findByProtectionIdOrderByIdAsc(protectionId)).hasSize(1);
        assertThat(eventRepository.findById(eventId)).isPresent();
        assertThat(eventRepository.findByProtectionIdOrderByIdAsc(protectionId)).hasSize(1);
        assertThat(actionRepository.findById(actionId)).isPresent();
        assertThat(actionRepository.findByProtectionIdOrderByIdDesc(protectionId)).hasSize(1);
    }

    @Test
    void k_deleteConnectionAndTaskWithProtection_rejectedWithProtectionHistoryPresent_rowsRetained() {
        DEEPCOIN.reset();
        Fixture f = fixtures.newRealFixture(BTC, "100000", "60000", false, false);
        PositionProtection protection = seedProtection(
                f, f.task(), null, "LONG", "90000", "120000", "CLOSED", "FULL_CLOSE");
        ProtectionLeg leg = seedLeg(f, protection, "STOP_LOSS", legClientOrderId());
        seedLegOrder(f, protection, leg);
        long connectionId = f.connection().getId();
        long taskId = f.task().getId();

        org.assertj.core.api.Assertions.assertThatThrownBy(
                        () -> exchangeConnectionService.deleteConnection(f.connection()))
                .isInstanceOfSatisfying(ApiException.class, ex -> {
                    assertThat(ex.getHttpStatus().value()).isEqualTo(409);
                    assertThat(ex.getCode()).isEqualTo(ErrorCode.CONFLICT);
                    assertThat(ex.getMessage()).isEqualTo("PROTECTION_HISTORY_PRESENT");
                    assertThat(ex.getMessageZh())
                            .isEqualTo("存在真实交易的保护与审计记录，只能归档不能删除");
                });
        assertThat(connectionRepository.findById(connectionId)).isPresent();
        assertThat(protectionRepository.findById(protection.getId())).isPresent();

        org.assertj.core.api.Assertions.assertThatThrownBy(
                        () -> tradeTaskService.delete(
                                f.principal(), f.task().getPublicId().toString(), false))
                .isInstanceOfSatisfying(ApiException.class, ex -> {
                    assertThat(ex.getHttpStatus().value()).isEqualTo(409);
                    assertThat(ex.getCode()).isEqualTo(ErrorCode.CONFLICT);
                    assertThat(ex.getMessage()).isEqualTo("PROTECTION_HISTORY_PRESENT");
                    assertThat(ex.getMessageZh())
                            .isEqualTo("存在真实交易的保护与审计记录，只能归档不能删除");
                });
        assertThat(tradeTaskRepository.findById(taskId)).isPresent();
        assertThat(protectionRepository.findById(protection.getId())).isPresent();
        assertThat(legRepository.findByProtectionIdOrderByIdAsc(protection.getId())).hasSize(1);
    }

    @Test
    void k_deleteStrategyWithProtection_rejectedWithProtectionHistoryPresent_allRowsRetained()
            throws Exception {
        DEEPCOIN.reset();
        Fixture f = fixtures.newRealFixture(BTC, "100000", "60000", false, true);
        PositionProtection protection = seedProtection(f, "CLOSED");
        ProtectionLeg leg = seedLeg(f, protection, "STOP_LOSS", legClientOrderId());
        Order legOrder = seedLegOrder(f, protection, leg);
        Order entryOrder = orderRepository.findById(protection.getEntryOrderId()).orElseThrow();
        OrderSubmitIntent pendingIntent = fixtures.seedOrderAndIntentForTask(
                f, f.task(), f.allocation().getId(), "PENDING", "LONG", "OPEN",
                new BigDecimal("0.01"), new BigDecimal("100000"), new BigDecimal("200"));
        Order pendingOrder = orderRepository.findById(pendingIntent.getOrderId()).orElseThrow();

        Instant now = Instant.now();
        ProtectionEvent event = new ProtectionEvent();
        event.setProtectionId(protection.getId());
        event.setEventType("closed");
        event.setDetail("{\"manual\":true}");
        event.setActor("SYSTEM");
        event.setCreatedAt(now);
        event = eventRepository.saveAndFlush(event);
        ProtectionAction action = new ProtectionAction();
        action.setPublicId(UUID.randomUUID());
        action.setProtectionId(protection.getId());
        action.setAction("MARK_RESOLVED");
        action.setActor("user:" + f.user().getPublicId());
        action.setStatus("APPLIED");
        action.setCreatedAt(now);
        action.setAppliedAt(now);
        action = actionRepository.saveAndFlush(action);

        UUID strategyPublicId = f.strategy().getPublicId();
        long strategyId = f.strategy().getId();
        long subscriptionId = f.subscription().getId();
        long taskId = f.task().getId();
        long entryOrderId = entryOrder.getId();
        long pendingOrderId = pendingOrder.getId();
        long pendingIntentId = pendingIntent.getId();
        long protectionId = protection.getId();
        long legId = leg.getId();
        long legOrderId = legOrder.getId();
        long eventId = event.getId();
        long actionId = action.getId();

        MvcResult result = mockMvc.perform(
                        delete("/api/v1/strategies/{strategyId}", strategyPublicId)
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + f.token()))
                .andReturn();
        assertThat(result.getResponse().getStatus()).isEqualTo(409);
        JsonNode error = jsonMapper.readTree(result.getResponse().getContentAsString());
        assertThat(error.get("message").asString()).isEqualTo("PROTECTION_HISTORY_PRESENT");

        // 全部行保留（事务回滚，不删任何行）
        assertThat(strategyRepository.findByPublicId(strategyPublicId)).isPresent();
        assertThat(subscriptionRepository.findById(subscriptionId)).isPresent();
        assertThat(tradeTaskRepository.findById(taskId)).isPresent();
        assertThat(orderRepository.findById(entryOrderId)).isPresent();
        assertThat(orderRepository.findById(legOrderId)).isPresent();
        assertThat(orderRepository.findById(pendingOrderId)).isPresent();
        assertThat(intentRepository.findById(pendingIntentId)).isPresent();
        assertThat(protectionRepository.findById(protectionId)).isPresent();
        assertThat(legRepository.findById(legId)).isPresent();
        assertThat(eventRepository.findById(eventId)).isPresent();
        assertThat(actionRepository.findById(actionId)).isPresent();
        assertThat(protectionRepository.findByTradeTaskIdOrderByIdDesc(taskId)).hasSize(1);
        assertThat(orderRepository.findByTradeTaskId(taskId)).hasSize(3);
        assertThat(intentRepository.findByTradeTaskId(taskId)).hasSize(1);
    }
}
