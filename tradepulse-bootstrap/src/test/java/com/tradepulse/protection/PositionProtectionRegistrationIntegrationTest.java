package com.tradepulse.protection;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatThrownBy;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.get;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.status;

import java.math.BigDecimal;
import java.time.Instant;
import java.util.LinkedHashMap;
import java.util.List;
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
import org.springframework.test.context.DynamicPropertyRegistry;
import org.springframework.test.context.DynamicPropertySource;
import org.springframework.test.context.bean.override.mockito.MockitoSpyBean;
import org.springframework.test.web.servlet.MockMvc;
import org.springframework.test.web.servlet.MvcResult;

import com.tradepulse.execution.domain.OrderSubmitIntent;
import com.tradepulse.execution.repo.OrderSubmitIntentRepository;
import com.tradepulse.execution.support.DeepcoinTestServer;
import com.tradepulse.execution.support.RealExecutionFixtureService;
import com.tradepulse.execution.support.RealExecutionFixtureService.Fixture;
import com.tradepulse.paper.domain.Order;
import com.tradepulse.paper.domain.Position;
import com.tradepulse.paper.repo.OrderRepository;
import com.tradepulse.paper.repo.PositionRepository;
import com.tradepulse.position.domain.PositionPlan;
import com.tradepulse.position.dto.response.PlanViews;
import com.tradepulse.position.repo.PositionPlanRepository;
import com.tradepulse.position.service.OrderTokenStore;
import com.tradepulse.position.service.PositionPlanService;
import com.tradepulse.protection.domain.PositionProtection;
import com.tradepulse.protection.domain.ProtectionEvent;
import com.tradepulse.protection.domain.ProtectionLeg;
import com.tradepulse.protection.repo.PositionProtectionRepository;
import com.tradepulse.protection.repo.ProtectionEventRepository;
import com.tradepulse.protection.repo.ProtectionLegRepository;
import com.tradepulse.web.ApiException;
import com.tradepulse.web.ErrorCode;

import tools.jackson.databind.JsonNode;
import tools.jackson.databind.json.JsonMapper;

/**
 * R28-1 保护登记集成测试（真实 PostgreSQL / Testcontainers + 回环假 Deepcoin）：
 * a) 带 stop+target 同事务登记与字段/事件；b) 仅 stop/仅 target；c) 两者皆空不登记；
 * d) 方向非法拒绝零残留 + admission 失败同事务原子性；e) 重复执行幂等；f) 只读 API 鉴权/字段/零外写。
 */
@SpringBootTest
@AutoConfigureMockMvc
@Import(RealExecutionFixtureService.class)
class PositionProtectionRegistrationIntegrationTest {

    private static final String INTERNAL_TOKEN = "r28-reg-internal-token";
    private static final DeepcoinTestServer DEEPCOIN = new DeepcoinTestServer().start();
    private static final String BTC = RealExecutionFixtureService.BTC;

    @DynamicPropertySource
    static void deepcoinProperties(DynamicPropertyRegistry registry) {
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
    private PositionPlanService positionPlanService;
    @Autowired
    private OrderTokenStore tokenStore;
    @Autowired
    private PositionPlanRepository planRepository;
    @Autowired
    private OrderRepository orderRepository;
    @MockitoSpyBean
    private OrderSubmitIntentRepository intentRepository;
    @Autowired
    private PositionProtectionRepository protectionRepository;
    @MockitoSpyBean
    private ProtectionEventRepository eventRepository;
    @Autowired
    private ProtectionLegRepository legRepository;
    @Autowired
    private PositionRepository positionRepository;
    @Autowired
    private MockMvc mockMvc;
    @Autowired
    private JsonMapper jsonMapper;

    private volatile boolean forgingContracts;
    private volatile BigDecimal forgedContracts;

    @BeforeEach
    void resetServer() {
        DEEPCOIN.reset();
        forgingContracts = false;
    }

    @AfterEach
    void resetSpies() {
        forgingContracts = false;
        DEEPCOIN.reset();
        Mockito.reset(intentRepository, eventRepository);
    }

    // ------------------------------------------------------------------
    // helpers

    private Fixture newFixture() {
        DEEPCOIN.reset();
        Fixture f = fixtures.newRealFixture(BTC, "100000", "60000", true, true);
        fixtures.prepareFreshCandle(BTC, "1h", new BigDecimal("100000"));
        return f;
    }

    private PositionPlan approveRealPlan(
            Fixture f, String side, String qty, String stop, String target) {
        Map<String, Object> input = new LinkedHashMap<>();
        input.put("side", side);
        input.put("entry", "100000");
        input.put("leverage", 5);
        input.put("period", "INTRADAY");
        input.put("stop", stop);
        input.put("target", target);
        String inputJson = jsonMapper.writeValueAsString(input);
        String computed = "{\"qty\":\"" + qty + "\",\"notional\":\"1000\"}";
        PositionPlan plan = PositionPlan.draft(
                f.user().getId(), f.account().getId(), BTC, "PRICE", inputJson, computed,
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
        return planRepository.saveAndFlush(plan);
    }

    private String tokenFor(Fixture f, String side, String qty) {
        return tokenStore.issue(
                f.user().getId(), f.account().getId(), BTC, side,
                new BigDecimal(qty), new BigDecimal("100000"));
    }

    private PlanViews.Plan execute(Fixture f, PositionPlan plan, String side, String qty) {
        return positionPlanService.execute(
                f.principal(), plan.getPublicId().toString(), tokenFor(f, side, qty));
    }

    private Order orderOf(Fixture f, PlanViews.Plan executed) {
        return orderRepository.findByPublicId(UUID.fromString(executed.orderPublicId()))
                .orElseThrow();
    }

    private ProtectionLeg seedLeg(
            PositionProtection protection, String legType, int attemptNo, String status,
            String triggerPrice, String contracts, String baseQuantity, String clientOrderId) {
        Instant now = Instant.now();
        ProtectionLeg leg = new ProtectionLeg();
        leg.setProtectionId(protection.getId());
        leg.setLegType(legType);
        leg.setAttemptNo(attemptNo);
        leg.setClientOrderId(clientOrderId);
        leg.setTriggerPrice(new BigDecimal(triggerPrice));
        leg.setContracts(new BigDecimal(contracts));
        leg.setBaseQuantity(new BigDecimal(baseQuantity));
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

    // ------------------------------------------------------------------
    // a) stop + target

    @Test
    void a_registersProtectionInSameTransaction_withAllFieldsAndRegisteredEvent() {
        Fixture f = newFixture();
        PositionPlan plan = approveRealPlan(f, "LONG", "0.01", "90000", "120000");

        PlanViews.Plan executed = execute(f, plan, "LONG", "0.01");

        assertThat(executed.status()).isEqualTo("EXECUTED");
        Order order = orderOf(f, executed);
        OrderSubmitIntent intent = intentRepository.findByOrderId(order.getId()).orElseThrow();
        PositionProtection p = protectionRepository.findByEntryOrderId(order.getId()).orElseThrow();

        assertThat(p.getPublicId()).isNotNull();
        assertThat(p.getAccountId()).isEqualTo(f.account().getId());
        assertThat(p.getTradeTaskId()).isEqualTo(f.task().getId());
        assertThat(p.getAllocationId()).isEqualTo(f.allocation().getId());
        assertThat(p.getEntryOrderId()).isEqualTo(order.getId());
        assertThat(p.getConnectionId()).isEqualTo(f.connection().getId());
        assertThat(p.getInstrumentId()).isEqualTo(BTC);
        assertThat(p.getInstId()).isEqualTo("BTC-USDT-SWAP");
        assertThat(p.getInstId()).isEqualTo(intent.getInstId());
        assertThat(p.getVenue()).isEqualTo("DEEPCOIN");
        assertThat(p.getDirection()).isEqualTo("LONG");
        assertThat(p.getEntryPrice()).isEqualByComparingTo("100000");
        assertThat(p.getStopPrice()).isEqualByComparingTo("90000");
        assertThat(p.getTakeProfitPrice()).isEqualByComparingTo("120000");
        assertThat(p.getPlannedQuantity()).isEqualByComparingTo(order.getQuantity());
        assertThat(p.getPlannedQuantity()).isEqualByComparingTo("0.01");
        assertThat(p.getContracts()).isEqualByComparingTo(intent.getContracts());
        assertThat(p.getContracts()).isEqualByComparingTo("10");
        assertThat(p.getContractValue()).isEqualByComparingTo(intent.getContractValue());
        assertThat(p.getContractValue()).isEqualByComparingTo("0.001");
        assertThat(p.getLeverage()).isEqualTo(5);
        assertThat(p.getStatus()).isEqualTo(PositionProtection.STATUS_PENDING);
        assertThat(p.getFallbackMode()).isEqualTo(PositionProtection.FALLBACK_MODE_FULL_CLOSE);
        assertThat(p.getRetryCount()).isZero();
        assertThat(p.getMaxRetries()).isEqualTo(3);
        assertThat(p.getCreatedAt()).isNotNull();
        assertThat(p.getUpdatedAt()).isNotNull();

        List<ProtectionEvent> events = eventRepository.findByProtectionIdOrderByIdAsc(p.getId());
        assertThat(events).hasSize(1);
        ProtectionEvent registered = events.get(0);
        assertThat(registered.getEventType()).isEqualTo("registered");
        assertThat(registered.getActor()).isEqualTo("SYSTEM");
        assertThat(registered.getLegId()).isNull();
        JsonNode detail = jsonMapper.readTree(registered.getDetail());
        assertThat(detail.get("planPublicId").asString()).isEqualTo(plan.getPublicId().toString());
        assertThat(detail.get("entryOrderId").asLong()).isEqualTo(order.getId());
        assertThat(detail.get("stop").asString()).isEqualTo("90000");
        assertThat(detail.get("target").asString()).isEqualTo("120000");
        assertThat(detail.get("fallbackMode").asString()).isEqualTo("FULL_CLOSE");
    }

    // ------------------------------------------------------------------
    // b) only stop / only target

    @Test
    void b_registersWithOnlyStopOrOnlyTarget() {
        Fixture stopOnly = newFixture();
        PositionPlan stopPlan = approveRealPlan(stopOnly, "LONG", "0.01", "90000", null);
        PlanViews.Plan stopExecuted = execute(stopOnly, stopPlan, "LONG", "0.01");
        Order stopOrder = orderOf(stopOnly, stopExecuted);
        PositionProtection stopProtection =
                protectionRepository.findByEntryOrderId(stopOrder.getId()).orElseThrow();
        assertThat(stopProtection.getStopPrice()).isEqualByComparingTo("90000");
        assertThat(stopProtection.getTakeProfitPrice()).isNull();

        Fixture targetOnly = newFixture();
        PositionPlan targetPlan = approveRealPlan(targetOnly, "LONG", "0.01", null, "120000");
        PlanViews.Plan targetExecuted = execute(targetOnly, targetPlan, "LONG", "0.01");
        Order targetOrder = orderOf(targetOnly, targetExecuted);
        PositionProtection targetProtection =
                protectionRepository.findByEntryOrderId(targetOrder.getId()).orElseThrow();
        assertThat(targetProtection.getStopPrice()).isNull();
        assertThat(targetProtection.getTakeProfitPrice()).isEqualByComparingTo("120000");
    }

    // ------------------------------------------------------------------
    // c) neither stop nor target -> no registration, legacy behavior intact

    @Test
    void c_noStopAndNoTarget_registersNothingAndLegacyOrderIntentUnchanged() {
        Fixture f = newFixture();
        PositionPlan plan = approveRealPlan(f, "LONG", "0.01", null, null);

        PlanViews.Plan executed = execute(f, plan, "LONG", "0.01");

        assertThat(executed.status()).isEqualTo("EXECUTED");
        Order order = orderOf(f, executed);
        assertThat(order.getOrderSource()).isEqualTo("PLAN");
        assertThat(order.getPositionEffect()).isEqualTo("OPEN");
        OrderSubmitIntent intent = intentRepository.findByOrderId(order.getId()).orElseThrow();
        assertThat(intent.getState()).isEqualTo(OrderSubmitIntent.STATE_PENDING);
        assertThat(intent.getPositionEffect()).isEqualTo("OPEN");
        assertThat(protectionRepository.findByTradeTaskIdOrderByIdDesc(f.task().getId())).isEmpty();
        assertThat(DEEPCOIN.tradeWriteRequests()).isZero();
    }

    // ------------------------------------------------------------------
    // d) invalid direction + admission failure atomicity

    @Test
    void d_invalidDirection_rejectedWith422_andZeroResidue() {
        Fixture f = newFixture();
        String[][] invalidCases = {
                {"LONG", "100000", null},
                {"LONG", "110000", null},
                {"LONG", null, "90000"},
                {"LONG", null, "100000"},
                {"SHORT", "90000", null},
                {"SHORT", "100000", null},
                {"SHORT", null, "110000"},
                {"SHORT", null, "100000"}
        };
        for (String[] invalid : invalidCases) {
            PositionPlan plan = approveRealPlan(
                    f, invalid[0], "0.01", invalid[1], invalid[2]);
            assertThatThrownBy(() -> execute(f, plan, invalid[0], "0.01"))
                    .as("case %s stop=%s target=%s", invalid[0], invalid[1], invalid[2])
                    .isInstanceOfSatisfying(ApiException.class, ex -> {
                        assertThat(ex.getHttpStatus().value()).isEqualTo(422);
                        assertThat(ex.getCode()).isEqualTo(ErrorCode.VALIDATION_ERROR);
                        assertThat(ex.getMessage()).startsWith("PROTECTION_PRICE_INVALID");
                    });
        }
        assertThat(orderRepository.findByTradeTaskId(f.task().getId())).isEmpty();
        assertThat(intentRepository.findByTradeTaskId(f.task().getId())).isEmpty();
        assertThat(protectionRepository.findByTradeTaskIdOrderByIdDesc(f.task().getId())).isEmpty();
        assertThat(DEEPCOIN.tradeWriteRequests()).isZero();
    }

    @Test
    void d_admissionFailure_leavesNoProtectionResidue() {
        Fixture f = newFixture();
        DEEPCOIN.setLever("3");
        PositionPlan plan = approveRealPlan(f, "LONG", "0.01", "90000", "120000");

        assertThatThrownBy(() -> execute(f, plan, "LONG", "0.01"))
                .isInstanceOfSatisfying(ApiException.class, ex -> {
                    assertThat(ex.getHttpStatus().value()).isEqualTo(422);
                    assertThat(ex.getMessage()).startsWith("REAL_ADMISSION_FAILED");
                });

        assertThat(orderRepository.findByTradeTaskId(f.task().getId())).isEmpty();
        assertThat(intentRepository.findByTradeTaskId(f.task().getId())).isEmpty();
        assertThat(protectionRepository.findByTradeTaskIdOrderByIdDesc(f.task().getId())).isEmpty();
        assertThat(DEEPCOIN.tradeWriteRequests()).isZero();
    }

    // ------------------------------------------------------------------
    // e) idempotent repeated plan execution

    @Test
    void e_repeatedPlanExecutionWithIdempotentOrder_keepsSingleProtection() {
        Fixture f = newFixture();
        PositionPlan plan = approveRealPlan(f, "LONG", "0.01", "90000", "120000");
        execute(f, plan, "LONG", "0.01");
        Order firstOrder = orderRepository.findByTradeTaskId(f.task().getId()).stream()
                .filter(o -> "OPEN".equals(o.getPositionEffect()))
                .findFirst()
                .orElseThrow();
        PositionProtection firstProtection =
                protectionRepository.findByEntryOrderId(firstOrder.getId()).orElseThrow();

        PositionPlan reloaded = planRepository.findById(plan.getId()).orElseThrow();
        reloaded.moveTo(PositionPlan.Status.APPROVED);
        Instant now = Instant.now();
        reloaded.setApprovedAt(now);
        reloaded.setExpiresAt(now.plusSeconds(3600));
        planRepository.saveAndFlush(reloaded);

        PlanViews.Plan second = execute(f, plan, "LONG", "0.01");

        assertThat(second.status()).isEqualTo("EXECUTED");
        assertThat(second.orderPublicId()).isEqualTo(firstOrder.getPublicId().toString());
        assertThat(orderRepository.findByTradeTaskId(f.task().getId())).hasSize(1);
        assertThat(intentRepository.findByTradeTaskId(f.task().getId())).hasSize(1);
        List<PositionProtection> protections =
                protectionRepository.findByTradeTaskIdOrderByIdDesc(f.task().getId());
        assertThat(protections).hasSize(1);
        assertThat(protections.get(0).getPublicId()).isEqualTo(firstProtection.getPublicId());
        assertThat(eventRepository.findByProtectionIdOrderByIdAsc(firstProtection.getId())).hasSize(1);
    }

    // ------------------------------------------------------------------
    // f) read-only API

    @Test
    void f_getProtections_authOwnershipFieldsLegsEventsAllowedActions_andZeroWrites() throws Exception {
        Fixture f = newFixture();
        PositionPlan plan = approveRealPlan(f, "LONG", "0.01", "90000", "120000");
        PlanViews.Plan executed = execute(f, plan, "LONG", "0.01");
        Order entryOrder = orderOf(f, executed);
        PositionProtection protection =
                protectionRepository.findByEntryOrderId(entryOrder.getId()).orElseThrow();
        fixtures.seedPositionForTask(
                f, f.task(), f.allocation().getId(), "LONG", "0.01", "100000", 5, "200");
        ProtectionLeg stopLeg = seedLeg(
                protection, "STOP_LOSS", 1, "OPEN", "90000", "10", "0.01", "TPPTESTSTOP001");
        ProtectionLeg targetLeg = seedLeg(
                protection, "TAKE_PROFIT", 1, "OPEN", "120000", "10", "0.01", "TPPTESTTAKE001");

        // 未认证 401
        mockMvc.perform(get("/api/v1/trade-tasks/{publicId}/protections", f.task().getPublicId()))
                .andExpect(status().isUnauthorized());
        // 非本人 404
        var other = fixtures.newUser();
        mockMvc.perform(get("/api/v1/trade-tasks/{publicId}/protections", f.task().getPublicId())
                        .header(HttpHeaders.AUTHORIZATION, "Bearer " + fixtures.tokenOf(other)))
                .andExpect(status().isNotFound());
        // 本人 200
        MvcResult result = mockMvc.perform(
                        get("/api/v1/trade-tasks/{publicId}/protections", f.task().getPublicId())
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + f.token()))
                .andExpect(status().isOk())
                .andReturn();
        JsonNode body = jsonMapper.readTree(result.getResponse().getContentAsString());
        JsonNode items = body.get("items");
        assertThat(items.size()).isEqualTo(1);
        JsonNode item = items.get(0);
        assertThat(item.get("publicId").asString()).isEqualTo(protection.getPublicId().toString());
        assertThat(item.get("status").asString()).isEqualTo("PENDING");
        assertThat(item.get("fallbackMode").asString()).isEqualTo("FULL_CLOSE");
        assertThat(item.get("entryOrderPublicId").asString())
                .isEqualTo(entryOrder.getPublicId().toString());
        assertThat(item.get("instrumentId").asString()).isEqualTo(BTC);
        assertThat(item.get("instId").asString()).isEqualTo("BTC-USDT-SWAP");
        assertThat(item.get("direction").asString()).isEqualTo("LONG");
        assertThat(item.get("entryPrice").asString()).isEqualTo("100000");
        assertThat(item.get("stopPrice").asString()).isEqualTo("90000");
        assertThat(item.get("takeProfitPrice").asString()).isEqualTo("120000");
        assertThat(item.get("plannedQuantity").asString()).isEqualTo("0.01");
        assertThat(item.get("positionQuantity").asString()).isEqualTo("0.01");
        assertThat(item.get("contracts").asString()).isEqualTo("10");
        assertThat(item.get("leverage").asInt()).isEqualTo(5);
        assertThat(item.get("retryCount").asInt()).isZero();
        assertThat(item.get("maxRetries").asInt()).isEqualTo(3);
        assertThat(item.get("cancelRequestedAt").isNull()).isTrue();
        assertThat(item.get("fallbackOrderPublicId").isNull()).isTrue();
        assertThat(item.get("fallbackRequestedAt").isNull()).isTrue();
        assertThat(item.get("createdAt").asString()).isNotBlank();
        assertThat(item.get("updatedAt").asString()).isNotBlank();
        assertThat(item.get("closedAt").isNull()).isTrue();
        JsonNode allowed = item.get("allowedActions");
        assertThat(allowed.size()).isEqualTo(2);
        assertThat(allowed.get(0).asString()).isEqualTo("FALLBACK_CLOSE");
        assertThat(allowed.get(1).asString()).isEqualTo("ACCEPT_ALERT_ONLY");
        JsonNode legs = item.get("legs");
        assertThat(legs.size()).isEqualTo(2);
        assertThat(legs.get(0).get("legType").asString()).isEqualTo("STOP_LOSS");
        assertThat(legs.get(0).get("attemptNo").asInt()).isEqualTo(1);
        assertThat(legs.get(0).get("clientOrderId").asString()).isEqualTo(stopLeg.getClientOrderId());
        assertThat(legs.get(0).get("status").asString()).isEqualTo("OPEN");
        assertThat(legs.get(0).get("triggerPrice").asString()).isEqualTo("90000");
        assertThat(legs.get(0).get("contracts").asString()).isEqualTo("10");
        assertThat(legs.get(0).get("baseQuantity").asString()).isEqualTo("0.01");
        assertThat(legs.get(0).get("filledContracts").asString()).isEqualTo("0");
        assertThat(legs.get(0).get("orderPublicId").isNull()).isTrue();
        assertThat(legs.get(1).get("legType").asString()).isEqualTo("TAKE_PROFIT");
        assertThat(legs.get(1).get("clientOrderId").asString()).isEqualTo(targetLeg.getClientOrderId());
        JsonNode events = item.get("events");
        assertThat(events.size()).isEqualTo(1);
        assertThat(events.get(0).get("eventType").asString()).isEqualTo("registered");
        assertThat(events.get(0).get("actor").asString()).isEqualTo("SYSTEM");
        assertThat(events.get(0).get("detail").get("planPublicId").asString())
                .isEqualTo(plan.getPublicId().toString());

        // 无保护的任务返回空数组
        Fixture empty = fixtures.newRealFixture(BTC, "100000", "60000", true, true);
        MvcResult emptyResult = mockMvc.perform(
                        get("/api/v1/trade-tasks/{publicId}/protections", empty.task().getPublicId())
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + empty.token()))
                .andExpect(status().isOk())
                .andReturn();
        JsonNode emptyBody = jsonMapper.readTree(emptyResult.getResponse().getContentAsString());
        assertThat(emptyBody.get("items").size()).isZero();
        assertThat(DEEPCOIN.tradeWriteRequests()).isZero();
        assertThat(DEEPCOIN.nonGetRequests()).isZero();
        assertThat(DEEPCOIN.seenMethods()).allMatch("GET"::equals);
    }

    // ------------------------------------------------------------------
    // R29 F-60：方向严格白名单与 intent contracts fail-closed

    @Test
    void d2_invalidSide_rejectedWith422ProtectionSideInvalid_andZeroResidue() {
        String[] invalidSides = {null, "foo", "SELL", "BUY"};
        for (String side : invalidSides) {
            Fixture f = newFixture();
            PositionPlan plan = approveRealPlan(f, side, "0.01", "90000", "120000");
            String token = tokenStore.issue(
                    f.user().getId(), f.account().getId(), BTC, String.valueOf(side),
                    new BigDecimal("0.01"), new BigDecimal("100000"));
            assertThatThrownBy(() -> positionPlanService.execute(
                            f.principal(), plan.getPublicId().toString(), token))
                    .as("side=%s 应拒绝", side)
                    .isInstanceOfSatisfying(ApiException.class, ex -> {
                        assertThat(ex.getHttpStatus().value()).isEqualTo(422);
                        assertThat(ex.getCode()).isEqualTo(ErrorCode.VALIDATION_ERROR);
                        assertThat(ex.getMessage()).startsWith("PROTECTION_SIDE_INVALID");
                    });
            assertThat(orderRepository.findByTradeTaskId(f.task().getId())).isEmpty();
            assertThat(intentRepository.findByTradeTaskId(f.task().getId())).isEmpty();
            assertThat(protectionRepository.findByTradeTaskIdOrderByIdDesc(f.task().getId())).isEmpty();
            PositionPlan reloaded = planRepository.findById(plan.getId()).orElseThrow();
            assertThat(reloaded.getStatus()).isNotEqualTo(PositionPlan.Status.EXECUTED.name());
            assertThat(DEEPCOIN.tradeWriteRequests()).isZero();
        }
    }

    private void stubForgedContracts(Fixture f, BigDecimal invalidContracts) {
        forgingContracts = true;
        java.util.concurrent.atomic.AtomicInteger lookups =
                new java.util.concurrent.atomic.AtomicInteger();
        Mockito.doAnswer(inv -> {
            long orderId = ((Number) inv.getArgument(0)).longValue();
            if (lookups.getAndIncrement() == 0) {
                // PaperService.createRealSubmitIntent 的落库前幂等检查：真实意图尚未保存。
                return java.util.Optional.empty();
            }
            if (!forgingContracts) {
                return java.util.Optional.empty();
            }
            OrderSubmitIntent forged = new OrderSubmitIntent(
                    orderId,
                    "TP" + "0".repeat(18),
                    f.account().getId(),
                    f.task().getId(),
                    f.allocation().getId(),
                    f.connection().getId(),
                    "DEEPCOIN",
                    "BTC-USDT-SWAP",
                    BTC,
                    "LONG",
                    "OPEN",
                    "MARKET",
                    5,
                    forgedContracts,
                    new BigDecimal("0.001"),
                    new BigDecimal("0.01"),
                    null,
                    "{}");
            forged.setState("PENDING");
            return java.util.Optional.of(forged);
        }).when(intentRepository).findByOrderId(ArgumentMatchers.anyLong());
    }

    @Test
    void d3_invalidIntentContracts_rollsBackRealEntryWithZeroResidue() {
        List<BigDecimal> invalidContracts = List.of(
                BigDecimal.ZERO, new BigDecimal("-3"), new BigDecimal("1.5"));
        for (BigDecimal invalid : invalidContracts) {
            Fixture f = newFixture();
            PositionPlan plan = approveRealPlan(f, "LONG", "0.01", "90000", "120000");
            stubForgedContracts(f, invalid);
            try {
                BigDecimal finalInvalid = invalid;
                assertThatThrownBy(() -> execute(f, plan, "LONG", "0.01"))
                        .as("contracts=%s 应 fail-closed", finalInvalid)
                        .isInstanceOf(IllegalStateException.class)
                        .hasMessageContaining("contracts");
            } finally {
                forgingContracts = false;
            }
            assertThat(orderRepository.findByTradeTaskId(f.task().getId())).isEmpty();
            assertThat(intentRepository.findByTradeTaskId(f.task().getId())).isEmpty();
            assertThat(protectionRepository.findByTradeTaskIdOrderByIdDesc(f.task().getId())).isEmpty();
            PositionPlan reloaded = planRepository.findById(plan.getId()).orElseThrow();
            assertThat(reloaded.getStatus()).isNotEqualTo(PositionPlan.Status.EXECUTED.name());
            assertThat(DEEPCOIN.tradeWriteRequests()).isZero();
        }
    }

    // ------------------------------------------------------------------
    // R29 F-63：真实数据库失败回滚（订单、意图、保护行同事务原子回滚）

    @Test
    void d4_eventSaveFailureInTransaction_rollsBackOrderIntentAndProtectionAtomically() {
        Fixture f = newFixture();
        PositionPlan plan = approveRealPlan(f, "LONG", "0.01", "90000", "120000");
        Mockito.doThrow(new RuntimeException("injected protection event failure"))
                .when(eventRepository).save(ArgumentMatchers.any(ProtectionEvent.class));
        try {
            assertThatThrownBy(() -> execute(f, plan, "LONG", "0.01"))
                    .isInstanceOf(RuntimeException.class)
                    .hasMessageContaining("injected protection event failure");
        } finally {
            Mockito.reset(eventRepository);
        }
        assertThat(orderRepository.findByTradeTaskId(f.task().getId())).isEmpty();
        assertThat(intentRepository.findByTradeTaskId(f.task().getId())).isEmpty();
        assertThat(protectionRepository.findByTradeTaskIdOrderByIdDesc(f.task().getId())).isEmpty();
        PositionPlan reloaded = planRepository.findById(plan.getId()).orElseThrow();
        assertThat(reloaded.getStatus()).isNotEqualTo(PositionPlan.Status.EXECUTED.name());
        assertThat(DEEPCOIN.tradeWriteRequests()).isZero();
    }
}
