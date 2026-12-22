package com.tradepulse.protection;

import static org.assertj.core.api.Assertions.assertThat;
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
import com.tradepulse.trade.domain.TradeTask;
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
    private PaperService paperService;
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
        Instant now = Instant.now();
        ProtectionLeg leg = new ProtectionLeg();
        leg.setProtectionId(protection.getId());
        leg.setLegType(legType);
        leg.setAttemptNo(1);
        leg.setClientOrderId(clientOrderId);
        leg.setTriggerPrice(new BigDecimal("STOP_LOSS".equals(legType) ? "90000" : "120000"));
        leg.setContracts(new BigDecimal("10"));
        leg.setBaseQuantity(new BigDecimal("0.01"));
        leg.setSide("SELL");
        leg.setPosSide("long");
        leg.setStatus("OPEN");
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
        Map<String, Object> body = new LinkedHashMap<>();
        body.put("action", action);
        if (reason != null) {
            body.put("reason", reason);
        }
        return mockMvc.perform(post(
                        "/api/v1/trade-tasks/{taskId}/protections/{protectionId}/actions",
                        taskPublicId, protectionPublicId)
                        .header(HttpHeaders.AUTHORIZATION, "Bearer " + f.token())
                        .contentType(MediaType.APPLICATION_JSON)
                        .content(jsonMapper.writeValueAsString(body)))
                .andReturn();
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
        assertThat(events.stream().filter(e -> "manual_action_applied".equals(e.getEventType()))
                .count()).isEqualTo(1);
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
    }

    @Test
    void h_fallbackCloseFailure_recordsFailedAndManualReview() throws Exception {
        Fixture f = newFixture();
        seedPosition(f, f.allocation().getId(), "LONG", "0.01");
        PositionProtection protection = seedProtection(f, "ATTACHED");
        // 交易所持仓与本地不一致 → verifyClosePositions 失败
        DEEPCOIN.setPositionsJson(
                "[{\"instId\":\"BTC-USDT-SWAP\",\"pos\":\"5\",\"posSide\":\"long\"}]");

        MvcResult result = performAction(f, f.task().getPublicId().toString(),
                protection.getPublicId().toString(), "FALLBACK_CLOSE", "force");

        assertThat(result.getResponse().getStatus()).isEqualTo(409);
        JsonNode body = jsonMapper.readTree(result.getResponse().getContentAsString());
        assertThat(body.get("message").asString()).isEqualTo("VENUE_POSITION_MISMATCH");
        PositionProtection after = protectionRepository.findById(protection.getId()).orElseThrow();
        assertThat(after.getStatus()).isEqualTo("MANUAL_REVIEW");
        assertThat(after.getLastError()).isEqualTo("FALLBACK_REJECTED");
        assertThat(after.getLastDetail()).contains("VENUE_POSITION_MISMATCH");
        List<ProtectionAction> actions =
                actionRepository.findByProtectionIdOrderByIdDesc(protection.getId());
        assertThat(actions).hasSize(1);
        assertThat(actions.get(0).getStatus()).isEqualTo("FAILED");
        assertThat(actions.get(0).getErrorCode()).isEqualTo("VENUE_POSITION_MISMATCH");
        assertThat(actions.get(0).getStatusAfter()).isEqualTo("MANUAL_REVIEW");
        assertThat(eventRepository.findByProtectionIdOrderByIdAsc(protection.getId()))
                .anySatisfy(e -> assertThat(e.getEventType()).isEqualTo("fallback_failed"));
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
        assertThat(first.get("code").isNull()).isTrue();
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

        // 同 idempotencyKey 重复调用：不建第二张单，返回同一 result
        JsonNode second = performInternal(
                INTERNAL_TOKEN, protection.getPublicId().toString(), "FALLBACK_CLOSE", "auto-fallback");
        assertThat(second.get("applied").asBoolean()).isTrue();
        assertThat(second.get("code").isNull()).isTrue();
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
        JsonNode noPosResponse = performInternal(
                INTERNAL_TOKEN, noPos.getPublicId().toString(), "FALLBACK_CLOSE", "key-no-pos");
        assertThat(noPosResponse.get("applied").asBoolean()).isTrue();
        assertThat(noPosResponse.get("code").asString()).isEqualTo("NO_POSITION");
        assertThat(noPosResponse.get("statusBefore").asString()).isEqualTo("ATTACHED");
        assertThat(noPosResponse.get("statusAfter").asString()).isEqualTo("ATTACHED");
        assertThat(noPosResponse.get("orderPublicId").isNull()).isTrue();
        assertThat(closeOrdersOf(noPosFixture.task())).isEmpty();

        Fixture closedFixture = newFixture();
        PositionProtection closed = seedProtection(closedFixture, "CLOSED");
        JsonNode closedResponse = performInternal(
                INTERNAL_TOKEN, closed.getPublicId().toString(), "FALLBACK_CLOSE", "key-closed");
        assertThat(closedResponse.get("applied").asBoolean()).isTrue();
        assertThat(closedResponse.get("code").isNull()).isTrue();
        assertThat(closedResponse.get("statusBefore").asString()).isEqualTo("CLOSED");
        assertThat(closedResponse.get("statusAfter").asString()).isEqualTo("CLOSED");
        assertThat(closedResponse.get("orderPublicId").isNull()).isTrue();
        assertThat(closeOrdersOf(closedFixture.task())).isEmpty();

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
    // k) account deletion cascades protection rows (V71 entry_order_id ON DELETE CASCADE)

    @Test
    void k_deleteAccountWithProtection_cascadesProtectionRows() {
        DEEPCOIN.reset();
        Fixture f = fixtures.newRealFixture(BTC, "100000", "60000", false, false);
        // 既有 V67 的 trade_tasks.execution_connection_id 外键无 ON DELETE，账户删除先删连接会
        // 与仍存活的 REAL 任务冲突（与本轮无关的既有问题）；这里把连接从账户解绑以隔离验证
        // V71 的 entry_order_id ON DELETE CASCADE。
        Connection connection = f.connection();
        connection.setAccountId(null);
        connectionRepository.saveAndFlush(connection);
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

        paperService.deleteAccount(f.principal(), accountPublicId.toString());

        assertThat(accountRepository.findByPublicId(accountPublicId)).isEmpty();
        assertThat(orderRepository.findById(entryOrderId)).isEmpty();
        assertThat(orderRepository.findById(legOrderId)).isEmpty();
        assertThat(protectionRepository.findById(protectionId)).isEmpty();
        assertThat(legRepository.findById(legId)).isEmpty();
        assertThat(legRepository.findByProtectionIdOrderByIdAsc(protectionId)).isEmpty();
        assertThat(eventRepository.findById(eventId)).isEmpty();
        assertThat(eventRepository.findByProtectionIdOrderByIdAsc(protectionId)).isEmpty();
        assertThat(actionRepository.findById(actionId)).isEmpty();
        assertThat(actionRepository.findByProtectionIdOrderByIdDesc(protectionId)).isEmpty();
    }
}
