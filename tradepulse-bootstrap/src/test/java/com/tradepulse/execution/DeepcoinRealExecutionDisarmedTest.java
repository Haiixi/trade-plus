package com.tradepulse.execution;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatThrownBy;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.get;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.post;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.jsonPath;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.status;

import java.math.BigDecimal;
import java.time.Instant;
import java.time.temporal.ChronoUnit;
import java.util.List;
import java.util.Map;
import java.util.UUID;

import org.junit.jupiter.api.AfterAll;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.boot.webmvc.test.autoconfigure.AutoConfigureMockMvc;
import org.springframework.context.annotation.Import;
import org.springframework.http.HttpHeaders;
import org.springframework.http.MediaType;
import org.springframework.test.context.DynamicPropertyRegistry;
import org.springframework.test.context.DynamicPropertySource;
import org.springframework.test.web.servlet.MockMvc;

import com.tradepulse.execution.domain.OrderSubmitIntent;
import com.tradepulse.execution.repo.OrderSubmitIntentRepository;
import com.tradepulse.execution.support.DeepcoinTestServer;
import com.tradepulse.execution.support.RealExecutionFixtureService;
import com.tradepulse.execution.support.RealExecutionFixtureService.Fixture;
import com.tradepulse.paper.dto.request.CreateOrderRequest;
import com.tradepulse.paper.repo.OrderRepository;
import com.tradepulse.paper.service.PaperService;
import com.tradepulse.position.domain.ExecutionTaskCursor;
import com.tradepulse.position.domain.ShadowOrder;
import com.tradepulse.position.repo.ExecutionTaskCursorRepository;
import com.tradepulse.position.repo.PositionPlanRepository;
import com.tradepulse.position.repo.ShadowOrderRepository;
import com.tradepulse.position.service.SignalPlanPoller;
import com.tradepulse.strategy.domain.Signal;
import com.tradepulse.strategy.repo.SignalRepository;
import com.tradepulse.trade.domain.TradeTaskLog;
import com.tradepulse.trade.dto.request.EnableTradeTaskRequest;
import com.tradepulse.trade.dto.response.EnableTradeTaskResponse;
import com.tradepulse.trade.repo.TradeTaskLogRepository;
import com.tradepulse.trade.repo.TradeTaskRepository;
import com.tradepulse.trade.service.TradeTaskService;
import com.tradepulse.web.ApiException;

/**
 * 部署级真实提交开关默认关闭（armed=false）的场景：资格/开启/建单/轮询均被
 * REAL_SUBMIT_DISARMED 短路且零外写（连只读请求也不发）；内部准入未配置令牌 404。
 */
@SpringBootTest
@AutoConfigureMockMvc
@Import(RealExecutionFixtureService.class)
class DeepcoinRealExecutionDisarmedTest {

    private static final DeepcoinTestServer DEEPCOIN = new DeepcoinTestServer().start();

    @DynamicPropertySource
    static void disarmedProperties(DynamicPropertyRegistry registry) {
        registry.add("tradepulse.deepcoin.base-url", () -> DEEPCOIN.baseUrl());
        registry.add("tradepulse.deepcoin.real-submit-armed", () -> "false");
        // 未配置内部令牌 → 404
        registry.add("tradepulse.internal-token", () -> "");
    }

    @AfterAll
    static void shutdown() {
        DEEPCOIN.shutdown();
    }

    @Autowired
    private RealExecutionAdmissionService admissionService;
    @Autowired
    private PaperService paperService;
    @Autowired
    private TradeTaskService tradeTaskService;
    @Autowired
    private SignalPlanPoller poller;
    @Autowired
    private RealExecutionFixtureService fixtures;
    @Autowired
    private OrderRepository orderRepository;
    @Autowired
    private OrderSubmitIntentRepository intentRepository;
    @Autowired
    private TradeTaskRepository taskRepository;
    @Autowired
    private TradeTaskLogRepository logRepository;
    @Autowired
    private PositionPlanRepository planRepository;
    @Autowired
    private ShadowOrderRepository shadowOrderRepository;
    @Autowired
    private SignalRepository signalRepository;
    @Autowired
    private ExecutionTaskCursorRepository cursorRepository;
    @Autowired
    private MockMvc mockMvc;

    @BeforeEach
    void reset() {
        DEEPCOIN.reset();
    }

    private Fixture fixture() {
        DEEPCOIN.reset();
        Fixture f = fixtures.newRealFixture(
                RealExecutionFixtureService.BTC, "100000", "60000", true, true);
        fixtures.prepareFreshCandle(
                RealExecutionFixtureService.BTC, "1h", new BigDecimal("100000"));
        return f;
    }

    private AdmissionRequest openRequest(Fixture f) {
        return new AdmissionRequest(
                f.task().getId(), f.account().getId(), f.strategy().getId(), f.user().getId(),
                f.connection().getId(), f.task().getInstrumentId(), f.task().getAllocationId(),
                "LONG", "OPEN", "MARKET", 5, new BigDecimal("0.01"), null, null,
                false, false, false, false);
    }

    private void assertZeroVenueTraffic() {
        assertThat(DEEPCOIN.tradeWriteRequests()).isZero();
        assertThat(DEEPCOIN.nonGetRequests()).isZero();
    }

    @Test
    void admission_shortCircuitsOnDisarmedBeforeAnyVenueRead() {
        Fixture f = fixture();
        AdmissionResult result = admissionService.evaluate(openRequest(f));
        assertThat(result.allowed()).isFalse();
        assertThat(result.firstFailedCode()).isEqualTo("REAL_SUBMIT_DISARMED");
        assertThat(result.checks()).hasSize(1);
        assertThat(result.checks().get(0).passed()).isFalse();
        assertThat(result.checks().get(0).messageZh()).contains("未开启真实下单");
        assertThat(DEEPCOIN.seenPaths()).isEmpty();
        assertZeroVenueTraffic();
    }

    @Test
    void eligibility_disarmedReturnsBlockedCodeWithoutVenueRead() throws Exception {
        Fixture f = fixture();
        mockMvc.perform(get("/api/v1/execution/eligibility")
                        .param("tradeTaskPublicId", f.task().getPublicId().toString())
                        .header(HttpHeaders.AUTHORIZATION, "Bearer " + f.token()))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.executionChannel").value("REAL"))
                .andExpect(jsonPath("$.realSubmitArmed").value(false))
                .andExpect(jsonPath("$.allowed").value(false))
                .andExpect(jsonPath("$.blockedCodes[0]").value("REAL_SUBMIT_DISARMED"))
                .andExpect(jsonPath("$.checks[0].code").value("REAL_SUBMIT_DISARMED"))
                .andExpect(jsonPath("$.checks[0].passed").value(false));
        assertThat(DEEPCOIN.seenPaths()).isEmpty();
        assertZeroVenueTraffic();
    }

    @Test
    void enable_realTaskFailsWithRealSubmitDisarmed() {
        DEEPCOIN.reset();
        Fixture f = fixtures.newRealFixture(
                RealExecutionFixtureService.BTC, "100000", "60000", false, true);
        fixtures.prepareFreshCandle(RealExecutionFixtureService.BTC, "1h", new BigDecimal("100000"));
        EnableTradeTaskResponse response = tradeTaskService.enable(
                f.principal(), f.task().getPublicId().toString(), new EnableTradeTaskRequest(true));
        assertThat(response.ok()).isFalse();
        assertThat(response.noticeZh()).isNull();
        assertThat(response.realNoticeZh()).isNull();
        assertThat(response.failures()).extracting(EnableTradeTaskResponse.Failure::code)
                .contains("REAL_SUBMIT_DISARMED");
        assertThat(taskRepository.findById(f.task().getId()).orElseThrow().isEnabled()).isFalse();
        assertThat(DEEPCOIN.seenPaths()).isEmpty();
        assertZeroVenueTraffic();
    }

    @Test
    void hook_disarmedReturns422AndPersistsNothing() {
        Fixture f = fixture();
        String clientId = "hook-disarmed-" + UUID.randomUUID();
        CreateOrderRequest req = new CreateOrderRequest(
                f.account().getPublicId().toString(), RealExecutionFixtureService.BTC,
                "BUY", "0.01", "100000", "MARKET", null,
                clientId, "PAPER", null, "LONG", "OPEN", 5);
        assertThatThrownBy(() -> paperService.createOrder(
                f.principal(), req, null, null, null, f.strategy().getId(), false,
                f.task().getAllocationId(), f.task().getId()))
                .isInstanceOfSatisfying(ApiException.class, ex -> {
                    assertThat(ex.getHttpStatus().value()).isEqualTo(422);
                    assertThat(ex.getCode().name()).isEqualTo("VALIDATION_ERROR");
                    assertThat(ex.getMessage()).isEqualTo("REAL_ADMISSION_FAILED: REAL_SUBMIT_DISARMED");
                    assertThat(ex.getMessageZh()).contains("未开启真实下单");
                });
        assertThat(orderRepository.findByClientOrderId(clientId)).isEmpty();
        assertThat(intentRepository.findByTradeTaskId(f.task().getId())).isEmpty();
        assertThat(DEEPCOIN.seenPaths()).isEmpty();
        assertZeroVenueTraffic();
    }

    @Test
    void poller_realTaskDisarmedWritesRejectedShadowOnly() {
        Fixture f = fixture();
        Instant barTime = Instant.now().truncatedTo(ChronoUnit.HOURS);
        fixtures.prepareCandle(RealExecutionFixtureService.BTC, "1h", barTime, new BigDecimal("100000"));
        long maxId = signalRepository.findFirstByOrderByIdDesc().map(Signal::getId).orElse(0L);
        ExecutionTaskCursor cursor = cursorRepository.findById("signals_plan.last_id")
                .orElseGet(() -> ExecutionTaskCursor.of("signals_plan.last_id", 0L));
        cursor.advance(maxId);
        cursorRepository.saveAndFlush(cursor);
        Signal signal = signalRepository.saveAndFlush(new Signal(
                f.strategy().getId(), null, f.subscription().getId(), RealExecutionFixtureService.BTC,
                "1h", "BUY", BigDecimal.ONE, barTime,
                Map.of("stop", "90000", "target", "120000", "max_stop_pct", "0.5"),
                "r20-disarmed-" + UUID.randomUUID(), Instant.now()));
        poller.pollOnce();

        assertThat(planRepository.findAll().stream()
                .filter(p -> signal.getId().equals(p.getSignalId())).toList()).isEmpty();
        assertThat(orderRepository.findByTradeTaskId(f.task().getId())).isEmpty();
        ShadowOrder shadow = shadowOrderRepository.findBySignalId(signal.getId()).orElseThrow();
        assertThat(shadow.getReason()).isEqualTo(ShadowOrder.Reason.PLAN_REJECTED.name());
        assertThat(shadow.getReasonDetail()).isEqualTo("REAL_ADMISSION:REAL_SUBMIT_DISARMED");
        assertThat(DEEPCOIN.seenPaths()).isEmpty();
        assertZeroVenueTraffic();
    }

    @Test
    void disable_openIntentLeftWhenDisarmed_logsExactPhrase() {
        Fixture f = fixture();
        OrderSubmitIntent open = fixtures.seedOrderAndIntent(
                f, "OPEN", "LONG", "OPEN", "MARKET", new BigDecimal("0.01"),
                new BigDecimal("100000"), new BigDecimal("200"));
        tradeTaskService.disable(f.principal(), f.task().getPublicId().toString(), false);
        OrderSubmitIntent after = intentRepository.findById(open.getId()).orElseThrow();
        assertThat(after.getState()).isEqualTo("OPEN");
        assertThat(after.getCancelRequestedAt()).isNull();
        List<TradeTaskLog> logs = logRepository.findByTradeTaskIdOrderByCreatedAtDesc(f.task().getId());
        assertThat(logs).anySatisfy(log -> {
            assertThat(log.getEvent()).isEqualTo(TradeTaskLog.EVENT_DISABLED);
            assertThat(log.getMessage()).contains("真实撤单未开启，挂单仍在交易所");
        });
        assertZeroVenueTraffic();
    }

    @Test
    void internalAdmission_unconfiguredTokenReturns404() throws Exception {
        mockMvc.perform(post("/internal/v1/execution/admission")
                        .header("X-Internal-Token", "any-token")
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("{\"orderId\":1}"))
                .andExpect(status().isNotFound());
    }
}
