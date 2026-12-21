package com.tradepulse.execution;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatThrownBy;
import static org.hamcrest.Matchers.nullValue;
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
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import java.util.concurrent.Future;
import java.util.concurrent.TimeUnit;

import jakarta.persistence.EntityManager;

import org.junit.jupiter.api.AfterAll;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.boot.webmvc.test.autoconfigure.AutoConfigureMockMvc;
import org.springframework.context.annotation.Import;
import org.springframework.http.HttpHeaders;
import org.springframework.http.MediaType;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.test.context.DynamicPropertyRegistry;
import org.springframework.test.context.DynamicPropertySource;
import org.springframework.test.web.servlet.MockMvc;
import org.springframework.test.web.servlet.MvcResult;
import org.springframework.transaction.support.TransactionTemplate;

import com.tradepulse.execution.api.ExecutionEligibilityResponse;
import com.tradepulse.execution.domain.OrderSubmitIntent;
import com.tradepulse.execution.repo.OrderSubmitIntentRepository;
import com.tradepulse.execution.support.DeepcoinTestServer;
import com.tradepulse.execution.support.RealExecutionFixtureService;
import com.tradepulse.execution.support.RealExecutionFixtureService.Fixture;
import com.tradepulse.marketdata.domain.Candle;
import com.tradepulse.marketdata.repo.CandleRepository;
import com.tradepulse.paper.domain.Account;
import com.tradepulse.paper.domain.Order;
import com.tradepulse.paper.domain.Position;
import com.tradepulse.paper.dto.request.CreateOrderRequest;
import com.tradepulse.paper.dto.response.OrderResponse;
import com.tradepulse.paper.repo.OrderRepository;
import com.tradepulse.paper.repo.PositionRepository;
import com.tradepulse.paper.service.PaperService;
import com.tradepulse.position.domain.ExecutionTaskCursor;
import com.tradepulse.position.domain.PositionPlan;
import com.tradepulse.position.domain.ShadowOrder;
import com.tradepulse.position.domain.Side;
import com.tradepulse.position.domain.StrategyAllocation;
import com.tradepulse.position.dto.response.PlanViews;
import com.tradepulse.position.repo.ExecutionTaskCursorRepository;
import com.tradepulse.position.repo.PositionPlanRepository;
import com.tradepulse.position.repo.ShadowOrderRepository;
import com.tradepulse.position.repo.StrategyAllocationRepository;
import com.tradepulse.position.service.PositionPlanService;
import com.tradepulse.position.service.RiskStateService;
import com.tradepulse.position.service.SignalPlanPoller;
import com.tradepulse.strategy.domain.Signal;
import com.tradepulse.strategy.repo.SignalRepository;
import com.tradepulse.trade.domain.TradeTask;
import com.tradepulse.trade.domain.TradeTaskLog;
import com.tradepulse.trade.dto.request.EnableTradeTaskRequest;
import com.tradepulse.trade.dto.response.EnableTradeTaskResponse;
import com.tradepulse.trade.dto.response.TradeTaskView;
import com.tradepulse.trade.repo.TradeTaskLogRepository;
import com.tradepulse.trade.service.TradeTaskLock;
import com.tradepulse.trade.service.TradeTaskService;
import com.tradepulse.web.ApiException;

import tools.jackson.databind.JsonNode;
import tools.jackson.databind.json.JsonMapper;

/**
 * R20 J-B 端到端集成测试（武装开关开启 + 回环假 Deepcoin）：
 * 准入矩阵（规格 §4.3 全部原因码）、订单落库钩子、信号轮询器、enable/disable、REST 契约。
 * 所有外部 HTTP 仅访问 127.0.0.1 回环 MockWebServer；断言每个失败场景零写请求。
 */
@SpringBootTest
@AutoConfigureMockMvc
@Import(RealExecutionFixtureService.class)
class DeepcoinRealExecutionIntegrationTest {

    private static final String INTERNAL_TOKEN = "r20-internal-token-test";
    private static final DeepcoinTestServer DEEPCOIN = new DeepcoinTestServer().start();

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
    private RealExecutionAdmissionService admissionService;
    @Autowired
    private RealExecutionRouteService routeService;
    @Autowired
    private PaperService paperService;
    @Autowired
    private TradeTaskService tradeTaskService;
    @Autowired
    private SignalPlanPoller signalPlanPoller;
    @Autowired
    private PositionPlanService planService;
    @Autowired
    private RealExecutionFixtureService fixtures;
    @Autowired
    private OrderRepository orderRepository;
    @Autowired
    private OrderSubmitIntentRepository intentRepository;
    @Autowired
    private PositionRepository positionRepository;
    @Autowired
    private PositionPlanRepository planRepository;
    @Autowired
    private ShadowOrderRepository shadowOrderRepository;
    @Autowired
    private SignalRepository signalRepository;
    @Autowired
    private ExecutionTaskCursorRepository cursorRepository;
    @Autowired
    private TradeTaskLogRepository tradeTaskLogRepository;
    @Autowired
    private MockMvc mockMvc;
    @Autowired
    private JsonMapper jsonMapper;
    @Autowired
    private StrategyAllocationRepository allocationRepository;
    @Autowired
    private RiskStateService riskStateService;
    @Autowired
    private TransactionTemplate transactionTemplate;
    @Autowired
    private JdbcTemplate jdbcTemplate;
    @Autowired
    private RealExecutionPermitService permitService;
    @Autowired
    private CandleRepository candleRepository;
    @Autowired
    private TradeTaskLock tradeTaskLock;
    @Autowired
    private EntityManager entityManager;

    @BeforeEach
    void resetServer() {
        DEEPCOIN.reset();
    }

    // ------------------------------------------------------------------
    // helpers

    private Fixture fresh() {
        DEEPCOIN.reset();
        Fixture fixture = fixtures.newRealFixture(
                RealExecutionFixtureService.BTC, "100000", "60000", true, true);
        fixtures.prepareFreshCandle(
                RealExecutionFixtureService.BTC, "1h", new BigDecimal("100000"));
        return fixture;
    }

    private AdmissionRequest request(
            Fixture f, String direction, String effect, String type, int leverage, String qty, String limit) {
        return new AdmissionRequest(
                f.task().getId(), f.account().getId(), f.strategy().getId(), f.user().getId(),
                f.connection().getId(), f.task().getInstrumentId(), f.task().getAllocationId(),
                direction, effect, type, leverage, new BigDecimal(qty),
                limit == null ? null : new BigDecimal(limit),
                null, false, false, false, false);
    }

    private AdmissionResult assertBlocked(AdmissionRequest request, String code) {
        AdmissionResult result = admissionService.evaluate(request);
        assertBlocked(result, code);
        return result;
    }

    private void assertBlocked(AdmissionResult result, String code) {
        assertThat(result.allowed()).isFalse();
        assertThat(result.firstFailedCode()).isEqualTo(code);
        assertThat(result.firstFailedCheck()).isNotNull();
        assertThat(result.firstFailedCheck().messageZh()).isNotBlank();
        assertThat(DEEPCOIN.tradeWriteRequests()).isZero();
        assertThat(DEEPCOIN.nonGetRequests()).isZero();
    }

    private TradeTask reloadTask(Fixture f) {
        return taskRepository.findById(f.task().getId()).orElseThrow();
    }

    private OrderSubmitIntent seedPermit(OrderSubmitIntent intent) {
        intent.setAdmissionToken("0123456789ABCDEF0123456789ABCDEF");
        intent.setAdmissionIssuedAt(Instant.now());
        intent.setAdmissionExpiresAt(Instant.now().plusSeconds(30));
        return intentRepository.saveAndFlush(intent);
    }

    private OrderSubmitIntent pendingOpenIntent(Fixture f) {
        return fixtures.seedOrderAndIntent(
                f, "PENDING", "LONG", "OPEN", "MARKET", new BigDecimal("0.01"),
                new BigDecimal("100000"), new BigDecimal("200"));
    }

    private OrderSubmitIntent seedCloseScenario(Fixture f) {
        fixtures.seedPosition(f, "LONG", "0.01", "100000", 5, "200");
        DEEPCOIN.setPositionsJson(
                "[{\"instId\":\"BTC-USDT-SWAP\",\"pos\":\"10\",\"posSide\":\"long\"}]");
        return fixtures.seedOrderAndIntent(
                f, "PENDING", "LONG", "CLOSE", "MARKET", new BigDecimal("0.01"),
                new BigDecimal("100000"), new BigDecimal("200"));
    }

    private void assertConsumeAllowedWithoutExchangeWrite(
            OrderSubmitIntent intent, String token) throws Exception {
        int requestsBefore = DEEPCOIN.seenPaths().size();
        JsonNode result = consumeViaEndpoint(intent.getOrderId(), token);
        assertThat(result.get("allowed").asBoolean()).isTrue();
        assertThat(result.has("code")).isFalse();
        OrderSubmitIntent after = intentRepository.findById(intent.getId()).orElseThrow();
        assertThat(after.getState()).isEqualTo(OrderSubmitIntent.STATE_SENDING);
        assertThat(after.getSendAttempts()).isEqualTo(1);
        assertThat(after.getLastSubmittedAt()).isNotNull();
        assertThat(after.getAdmissionConsumedAt()).isNotNull();
        assertThat(orderRepository.findById(intent.getOrderId()).orElseThrow().getStatus())
                .isEqualTo("NEW");
        assertThat(DEEPCOIN.tradeWriteRequests()).isZero();
        assertThat(DEEPCOIN.seenPaths().size())
                .as("consume 成功路径不发起交易所 HTTP 请求")
                .isEqualTo(requestsBefore);
    }

    private String issuePermit(OrderSubmitIntent intent) throws Exception {
        MvcResult result = mockMvc.perform(post("/internal/v1/execution/admission")
                        .header("X-Internal-Token", INTERNAL_TOKEN)
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("{\"orderId\":" + intent.getOrderId() + "}"))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.allowed").value(true))
                .andExpect(jsonPath("$.authorization.token").isNotEmpty())
                .andReturn();
        String token = jsonMapper.readTree(result.getResponse().getContentAsString())
                .get("authorization").get("token").asString();
        assertThat(token).matches("^[0-9A-F]{32}$");
        return token;
    }

    private JsonNode consumeViaEndpoint(long orderId, String token) throws Exception {
        MvcResult result = mockMvc.perform(post("/internal/v1/execution/admission/consume")
                        .header("X-Internal-Token", INTERNAL_TOKEN)
                        .contentType(MediaType.APPLICATION_JSON)
                        .content(jsonMapper.writeValueAsString(
                                Map.of("orderId", orderId, "token", token))))
                .andExpect(status().isOk())
                .andReturn();
        return jsonMapper.readTree(result.getResponse().getContentAsString());
    }

    private void assertConsumeRejected(
            OrderSubmitIntent intent, String token, String expectedCode) throws Exception {
        int requestsBefore = DEEPCOIN.seenPaths().size();
        JsonNode result = consumeViaEndpoint(intent.getOrderId(), token);
        assertThat(result.get("allowed").asBoolean()).isFalse();
        assertThat(result.get("code").asString()).isEqualTo(expectedCode);
        assertThat(result.get("messageZh").asString()).isNotBlank();
        OrderSubmitIntent after = intentRepository.findById(intent.getId()).orElseThrow();
        assertThat(after.getState()).isEqualTo("PENDING");
        assertThat(after.getAdmissionConsumedAt()).isNull();
        assertThat(after.getSendAttempts()).isZero();
        assertThat(after.getLastSubmittedAt()).isNull();
        assertThat(orderRepository.findById(intent.getOrderId()).orElseThrow().getStatus())
                .isEqualTo("NEW");
        assertThat(DEEPCOIN.tradeWriteRequests()).isZero();
        assertThat(DEEPCOIN.seenPaths().size())
                .as("consume 拒绝路径不发起交易所 HTTP 请求")
                .isEqualTo(requestsBefore);
    }

    private void assertGateMutationRejected(
            String expectedCode, java.util.function.Consumer<Fixture> mutation) throws Exception {
        Fixture f = fresh();
        OrderSubmitIntent intent = pendingOpenIntent(f);
        String token = issuePermit(intent);
        mutation.accept(f);
        assertConsumeRejected(intent, token, expectedCode);
    }

    @Autowired
    private com.tradepulse.trade.repo.TradeTaskRepository taskRepository;

    // ------------------------------------------------------------------
    // 1. 合格组合 + 规格快照

    @Test
    void success_orderScopeProducesSnapshot_specJsonContract_andZeroWrites() {
        Fixture f = fresh();
        AdmissionResult result = admissionService.evaluate(
                request(f, "LONG", "OPEN", "MARKET", 5, "0.01", null));
        assertThat(result.allowed()).isTrue();
        assertThat(result.firstFailedCode()).isNull();
        AdmissionSnapshot snapshot = result.snapshot();
        assertThat(snapshot.instId()).isEqualTo("BTC-USDT-SWAP");
        assertThat(snapshot.ctVal()).isEqualTo("0.001");
        assertThat(snapshot.ctValCcy()).isEqualTo("BTC");
        assertThat(snapshot.lotSz()).isEqualTo("1");
        assertThat(snapshot.minSz()).isEqualTo("1");
        assertThat(snapshot.tickSz()).isEqualTo("0.1");
        assertThat(snapshot.maxMktSz()).isEqualTo("200000");
        assertThat(snapshot.maxLmtSz()).isEqualTo("200000");
        assertThat(snapshot.contracts()).isEqualTo("10");
        assertThat(snapshot.leverage()).isEqualTo(5);
        assertThat(snapshot.refPrice()).isEqualTo("100000");
        assertThat(snapshot.initialMargin()).isEqualTo("200");
        assertThat(snapshot.feeBuffer()).isEqualTo("1");
        assertThat(snapshot.safety()).isEqualTo("10");
        assertThat(snapshot.required()).isEqualTo("211");

        JsonNode spec = jsonMapper.readTree(result.specJson());
        assertThat(spec.propertyNames()).containsExactlyInAnyOrder(
                "ctVal", "ctValCcy", "lotSz", "minSz", "tickSz", "maxMktSz", "maxLmtSz",
                "lever", "state", "quoteCcy", "ctType");
        assertThat(spec.get("ctVal").asString()).isEqualTo("0.001");
        assertThat(spec.get("ctValCcy").asString()).isEqualTo("BTC");
        assertThat(spec.get("lotSz").asString()).isEqualTo("1");
        assertThat(spec.get("minSz").asString()).isEqualTo("1");
        assertThat(spec.get("tickSz").asString()).isEqualTo("0.1");
        assertThat(spec.get("maxMktSz").asString()).isEqualTo("200000");
        assertThat(spec.get("maxLmtSz").asString()).isEqualTo("200000");
        assertThat(spec.get("lever").asString()).isEqualTo("125");
        assertThat(spec.get("state").asString()).isEqualTo("live");
        assertThat(spec.get("quoteCcy").asString()).isEqualTo("USDT");
        assertThat(spec.get("ctType").asString()).isEqualTo("linear");

        assertThat(DEEPCOIN.tradeWriteRequests()).isZero();
        assertThat(DEEPCOIN.nonGetRequests()).isZero();
        assertThat(DEEPCOIN.seenMethods()).allMatch("GET"::equals);
        assertThat(DEEPCOIN.seenPaths())
                .anyMatch(path -> path.startsWith("/deepcoin/market/instruments"))
                .anyMatch(path -> path.startsWith("/deepcoin/account/leverage-info"))
                .anyMatch(path -> path.startsWith("/deepcoin/account/balances"))
                .anyMatch(path -> path.startsWith("/deepcoin/account/positions"))
                .anyMatch(path -> path.startsWith("/deepcoin/trade/v2/orders-pending"));
    }

    @Test
    void eligibilityTaskScopeUsesMinimalQtyAndIgnoresOrderLeverageNumeric() {
        Fixture f = fresh();
        DEEPCOIN.setLever("3"); // 资格口径只要求回显 cross/merge，不比较数值杠杆
        AdmissionResult result = admissionService.evaluateTaskEligibility(reloadTask(f), "LONG", false);
        assertThat(result.allowed()).isTrue();
        assertThat(result.snapshot().contracts()).isEqualTo("1");
        assertThat(result.snapshot().leverage()).isEqualTo(1);
        assertThat(result.snapshot().initialMargin()).isEqualTo("100");
        assertThat(result.snapshot().feeBuffer()).isEqualTo("0.1");
        assertThat(result.snapshot().safety()).isEqualTo("5");
        assertThat(result.snapshot().required()).isEqualTo("105.1");
        assertThat(DEEPCOIN.tradeWriteRequests()).isZero();
    }

    @Test
    void closeScopeExemptions_skipsRiskAndUsesCloseChecks() {
        Fixture f = fresh();
        fixtures.seedPosition(f, "LONG", "0.01", "100000", 5, "200");
        DEEPCOIN.setLever("3"); // 平仓仍按订单杠杆校验，因此用同杠杆场景验证豁免
        AdmissionResult withMismatch = admissionService.evaluate(
                request(f, "LONG", "CLOSE", "MARKET", 5, "0.01", null));
        assertBlocked(withMismatch, "LEVERAGE_MISMATCH");
        DEEPCOIN.reset();
        fixtures.prepareFreshCandle(RealExecutionFixtureService.BTC, "1h", new BigDecimal("100000"));
        fixtures.seedRiskState(f, true, null);
        DEEPCOIN.setPositionsJson("[{\"instId\":\"BTC-USDT-SWAP\",\"pos\":\"10\",\"posSide\":\"long\"}]");
        AdmissionResult close = admissionService.evaluate(
                request(f, "LONG", "CLOSE", "MARKET", 5, "0.01", null));
        assertThat(close.allowed()).isTrue();
        assertThat(close.checks()).noneMatch(c -> c.code().equals("RISK_KILL_SWITCH"));
        assertThat(close.riskSnapshot()).as("平仓成功结果也携带交易所快照供短期授权 gate 使用")
                .isNotNull();
        assertThat(close.riskSnapshot().equity()).isEqualByComparingTo("100000");
        assertThat(DEEPCOIN.tradeWriteRequests()).isZero();
    }

    // ------------------------------------------------------------------
    // 2. 任务状态

    @Test
    void taskNotReal_whenTaskIdNull() {
        Fixture f = fresh();
        AdmissionRequest req = new AdmissionRequest(
                null, f.account().getId(), f.strategy().getId(), f.user().getId(),
                f.connection().getId(), RealExecutionFixtureService.BTC, f.task().getAllocationId(),
                "LONG", "OPEN", "MARKET", 5, new BigDecimal("0.01"), null, null,
                false, false, false, false);
        assertBlocked(req, "TASK_NOT_REAL");
    }

    @Test
    void taskNotReal_whenTaskShadow() {
        Fixture f = fresh();
        TradeTask task = reloadTask(f);
        task.setExecutionChannel(TradeTask.EXECUTION_CHANNEL_SHADOW);
        task.setExecutionConnectionId(null);
        taskRepository.saveAndFlush(task);
        assertBlocked(request(f, "LONG", "OPEN", "MARKET", 5, "0.01", null), "TASK_NOT_REAL");
    }

    @Test
    void taskDisabled_blocked() {
        Fixture f = fresh();
        TradeTask task = reloadTask(f);
        task.setEnabled(false);
        taskRepository.saveAndFlush(task);
        assertBlocked(request(f, "LONG", "OPEN", "MARKET", 5, "0.01", null), "TASK_DISABLED");
    }

    @Test
    void taskArchived_blocked() {
        Fixture f = fresh();
        TradeTask task = reloadTask(f);
        task.setArchived(true);
        taskRepository.saveAndFlush(task);
        assertBlocked(request(f, "LONG", "OPEN", "MARKET", 5, "0.01", null), "TASK_ARCHIVED");
    }

    // ------------------------------------------------------------------
    // 3. 路由 6 个原因码

    @Test
    void routeMissing_blocked() {
        Fixture f = fresh();
        AdmissionRequest req = new AdmissionRequest(
                null, f.account().getId(), f.strategy().getId(), f.user().getId(), null,
                RealExecutionFixtureService.BTC, f.task().getAllocationId(),
                "LONG", "OPEN", "MARKET", 5, new BigDecimal("0.01"), null, null,
                false, true, false, true);
        assertBlocked(req, RealExecutionRouteService.CODE_MISSING);
    }

    @Test
    void routeNotOwned_blocked() {
        Fixture f = fresh();
        var otherUser = fixtures.newUser();
        var connection = f.connection();
        connection.setUserId(otherUser.getId());
        connectionRepository.saveAndFlush(connection);
        assertBlocked(request(f, "LONG", "OPEN", "MARKET", 5, "0.01", null),
                RealExecutionRouteService.CODE_NOT_OWNED);
    }

    @Test
    void routeAccountMismatch_blocked() {
        Fixture f = fresh();
        var otherAccount = fixtures.newLiveAccount(f.user(), "100000");
        var connection = f.connection();
        connection.setAccountId(otherAccount.getId());
        connectionRepository.saveAndFlush(connection);
        assertBlocked(request(f, "LONG", "OPEN", "MARKET", 5, "0.01", null),
                RealExecutionRouteService.CODE_ACCOUNT_MISMATCH);
    }

    @Test
    void routeVenue_blocked() {
        Fixture f = fresh();
        var connection = f.connection();
        connection.setVenue("BINANCE");
        connectionRepository.saveAndFlush(connection);
        assertBlocked(request(f, "LONG", "OPEN", "MARKET", 5, "0.01", null),
                RealExecutionRouteService.CODE_VENUE);
    }

    @Test
    void routeNetwork_blocked() {
        Fixture f = fresh();
        var connection = f.connection();
        connection.setNetwork("TESTNET");
        connectionRepository.saveAndFlush(connection);
        assertBlocked(request(f, "LONG", "OPEN", "MARKET", 5, "0.01", null),
                RealExecutionRouteService.CODE_NETWORK);
    }

    @Test
    void routeNotActive_blocked() {
        Fixture f = fresh();
        var connection = f.connection();
        connection.setStatus("INVALID");
        connectionRepository.saveAndFlush(connection);
        assertBlocked(request(f, "LONG", "OPEN", "MARKET", 5, "0.01", null),
                RealExecutionRouteService.CODE_NOT_ACTIVE);
    }

    // ------------------------------------------------------------------
    // 4. 账户

    @Test
    void accountFrozen_blocked() {
        Fixture f = fresh();
        var account = f.account();
        account.setStatus("FROZEN");
        fixturesAccountSave(account);
        assertBlocked(request(f, "LONG", "OPEN", "MARKET", 5, "0.01", null), "ACCOUNT_FROZEN");
    }

    @Autowired
    private com.tradepulse.paper.repo.AccountRepository accountRepository;

    private void fixturesAccountSave(com.tradepulse.paper.domain.Account account) {
        accountRepository.saveAndFlush(account);
    }

    @Test
    void accountNotLive_blocked() {
        Fixture f = fresh();
        var account = f.account();
        account.setMode("PAPER");
        accountRepository.saveAndFlush(account);
        assertBlocked(request(f, "LONG", "OPEN", "MARKET", 5, "0.01", null), "ACCOUNT_NOT_LIVE");
    }

    // ------------------------------------------------------------------
    // 5. 既有风控

    @Test
    void riskKillSwitch_blocked() {
        Fixture f = fresh();
        fixtures.seedRiskState(f, true, null);
        assertBlocked(request(f, "LONG", "OPEN", "MARKET", 5, "0.01", null), "RISK_KILL_SWITCH");
    }

    @Test
    void riskCooldown_blocked() {
        Fixture f = fresh();
        fixtures.seedRiskState(f, false, Instant.now().plus(1, ChronoUnit.HOURS));
        assertBlocked(request(f, "LONG", "OPEN", "MARKET", 5, "0.01", null), "RISK_COOLDOWN");
    }

    @Test
    void riskLimitBreach_blocked() {
        Fixture f = fresh();
        AdmissionResult result = admissionService.evaluate(
                request(f, "LONG", "OPEN", "MARKET", 5, "1", null));
        assertBlocked(result, "RISK_LIMIT_BREACH");
        assertThat(result.firstFailedCheck().messageZh()).containsAnyOf("敞口", "分仓");
    }

    // ------------------------------------------------------------------
    // 6. 策略 / 订阅

    @Test
    void strategyMismatch_blocked() {
        Fixture f = fresh();
        var strategy = f.strategy();
        strategy.setStatus("PAUSED");
        strategyRepository.saveAndFlush(strategy);
        assertBlocked(request(f, "LONG", "OPEN", "MARKET", 5, "0.01", null), "STRATEGY_MISMATCH");
    }

    @Autowired
    private com.tradepulse.strategy.repo.StrategyRepository strategyRepository;

    @Test
    void subscriptionMismatch_blocked() {
        Fixture f = fresh();
        var subscription = f.subscription();
        subscription.setStatus("PAUSED");
        subscriptionRepository.saveAndFlush(subscription);
        assertBlocked(request(f, "LONG", "OPEN", "MARKET", 5, "0.01", null), "SUBSCRIPTION_MISMATCH");
    }

    @Autowired
    private com.tradepulse.subscription.repo.StrategySubscriptionRepository subscriptionRepository;

    // ------------------------------------------------------------------
    // 7. 映射

    @Test
    void instrumentNotMapped_blocked() {
        Fixture f = fresh();
        AdmissionRequest req = new AdmissionRequest(
                f.task().getId(), f.account().getId(), f.strategy().getId(), f.user().getId(),
                f.connection().getId(), "BINANCE:SWAP:SOL-USDT", f.task().getAllocationId(),
                "LONG", "OPEN", "MARKET", 5, new BigDecimal("0.01"), null, null,
                false, false, false, false);
        assertBlocked(req, "INSTRUMENT_NOT_MAPPED");
    }

    // ------------------------------------------------------------------
    // 8. 交易所只读预检

    @Test
    void venueReadFailed_whenInstrumentsServerErrors() {
        Fixture f = fresh();
        DEEPCOIN.failInstruments("50001");
        assertBlocked(request(f, "LONG", "OPEN", "MARKET", 5, "0.01", null), "VENUE_READ_FAILED");
    }

    @Test
    void venueReadFailed_whenCredentialsRejected() {
        DEEPCOIN.reset();
        Fixture f = fixtures.newRealFixture(
                RealExecutionFixtureService.BTC, "100000", "60000", true, true);
        fixtures.prepareFreshCandle(RealExecutionFixtureService.BTC, "1h", new BigDecimal("100000"));
        // 用错误 key：服务端 401（INVALID KEY）→ 只读预检失败，零写
        fixtures.updateCredentials(
                f.connection(), "wrong-key", DeepcoinTestServer.SECRET, DeepcoinTestServer.PASSPHRASE);
        assertBlocked(request(f, "LONG", "OPEN", "MARKET", 5, "0.01", null), "VENUE_READ_FAILED");
        assertThat(DEEPCOIN.seenPaths()).anyMatch(p -> p.startsWith("/deepcoin/account/balances"));
    }

    @Test
    void instrumentSpecInvalid_blocked() {
        Fixture f = fresh();
        DEEPCOIN.setBtcSpec(DEEPCOIN_SPEC_STATE.replace("live", "suspend"));
        assertBlocked(request(f, "LONG", "OPEN", "MARKET", 5, "0.01", null),
                "INSTRUMENT_SPEC_INVALID");
    }

    private static final String DEEPCOIN_SPEC_STATE =
            "{\"instType\":\"SWAP\",\"instId\":\"BTC-USDT-SWAP\",\"uly\":\"BTC-USDT\","
                    + "\"baseCcy\":\"BTC\",\"quoteCcy\":\"USDT\",\"ctVal\":\"0.001\","
                    + "\"ctValCcy\":\"BTC\",\"listTime\":\"1600000000000\",\"lever\":\"125\","
                    + "\"tickSz\":\"0.1\",\"lotSz\":\"1\",\"minSz\":\"1\",\"ctType\":\"linear\","
                    + "\"alias\":\"BTC\",\"state\":\"live\",\"maxLmtSz\":\"200000\","
                    + "\"maxMktSz\":\"200000\"}";

    @Test
    void leverageOutOfRange_blocked() {
        Fixture f = fresh();
        assertBlocked(request(f, "LONG", "OPEN", "MARKET", 11, "0.01", null),
                "LEVERAGE_OUT_OF_RANGE");
    }

    @Test
    void leverageMismatch_numeric_blocked() {
        Fixture f = fresh();
        DEEPCOIN.setLever("3");
        assertBlocked(request(f, "LONG", "OPEN", "MARKET", 5, "0.01", null), "LEVERAGE_MISMATCH");
        assertThat(DEEPCOIN.tradeWriteRequests()).isZero();
    }

    @Test
    void leverageMismatch_marginModeEcho_blocked() {
        Fixture f = fresh();
        DEEPCOIN.setMarginMode("isolated", "merge");
        assertBlocked(request(f, "LONG", "OPEN", "MARKET", 5, "0.01", null), "LEVERAGE_MISMATCH");
    }

    @Test
    void orderComboUnsupported_blocked() {
        Fixture f = fresh();
        assertBlocked(request(f, "LONG", "OPEN", "STOP_MARKET", 5, "0.01", null),
                "ORDER_COMBO_UNSUPPORTED");
    }

    @Test
    void sizeBelowMin_blocked() {
        Fixture f = fresh();
        assertBlocked(request(f, "LONG", "OPEN", "MARKET", 5, "0.0005", null), "SIZE_BELOW_MIN");
    }

    @Test
    void sizeAboveMax_blocked() {
        Fixture f = fresh();
        DEEPCOIN.setBtcSpec(DEEPCOIN_SPEC_STATE.replace("\"maxMktSz\":\"200000\"", "\"maxMktSz\":\"5\""));
        assertBlocked(request(f, "LONG", "OPEN", "MARKET", 5, "0.01", null), "SIZE_ABOVE_MAX");
    }

    @Test
    void priceMissing_blocked() {
        Fixture f = fresh();
        fixtures.clearCandles(RealExecutionFixtureService.BTC);
        assertBlocked(request(f, "LONG", "OPEN", "MARKET", 5, "0.01", null), "PRICE_MISSING");
    }

    @Test
    void priceStale_blocked() {
        Fixture f = fresh();
        fixtures.prepareCandle(
                RealExecutionFixtureService.BTC, "1h",
                Instant.now().minus(4, ChronoUnit.HOURS), new BigDecimal("100000"));
        assertBlocked(request(f, "LONG", "OPEN", "MARKET", 5, "0.01", null), "PRICE_STALE");
    }

    @Test
    void marginInsufficient_blocked() {
        Fixture f = fresh();
        DEEPCOIN.setAvailBal("1");
        AdmissionResult result = assertBlocked(
                request(f, "LONG", "OPEN", "MARKET", 5, "0.01", null), "MARGIN_INSUFFICIENT");
        assertThat(result.riskSnapshot()).isNotNull();
        assertThat(result.riskSnapshot().equity()).isEqualByComparingTo("100000");
        assertThat(result.riskSnapshot().available()).isEqualByComparingTo("1");
    }

    // ------------------------------------------------------------------
    // 5b. F-23 真实风控基准（只使用交易所只读数据）

    @Test
    void riskBasis_ignoresLocalCashAllocationAndReset_usesExchangeEquity() {
        Fixture f = fresh();
        Account account = accountRepository.findById(f.account().getId()).orElseThrow();
        account.setCash(new BigDecimal("1"));
        accountRepository.saveAndFlush(account);
        StrategyAllocation allocation =
                allocationRepository.findById(f.allocation().getId()).orElseThrow();
        // 10000：桶预算仍覆盖本次初始保证金 2000；若风控误用静态分配额作权益则会被仓位上限拦截
        allocation.setAllocatedAmount(new BigDecimal("10000"));
        allocationRepository.saveAndFlush(allocation);
        riskStateService.reset(account.getId(), new BigDecimal("100000"));

        AdmissionResult localChanged = admissionService.evaluate(
                request(f, "LONG", "OPEN", "MARKET", 5, "0.1", null));
        assertThat(localChanged.allowed()).isTrue();
        assertThat(localChanged.riskSnapshot()).isNotNull();
        assertThat(localChanged.riskSnapshot().equity()).isEqualByComparingTo("100000");

        DEEPCOIN.setEquity("5000");
        AdmissionResult lowerEquity = admissionService.evaluate(
                request(f, "LONG", "OPEN", "MARKET", 5, "0.1", null));
        assertBlocked(lowerEquity, "RISK_LIMIT_BREACH");
        assertThat(lowerEquity.riskSnapshot()).isNotNull();
        assertThat(lowerEquity.riskSnapshot().equity()).isEqualByComparingTo("5000");
    }

    @Test
    void riskBasis_balancesReadFailureReturnsVenueReadFailed() {
        Fixture f = fresh();
        DEEPCOIN.failBalances("50002");
        AdmissionResult result = assertBlocked(
                request(f, "LONG", "OPEN", "MARKET", 5, "0.01", null), "VENUE_READ_FAILED");
        assertThat(result.riskSnapshot()).isNull();
    }

    @Test
    void bucketBudgetExceeded_blocked() {
        Fixture f = fresh();
        // 已占用 OPEN 意图 est_margin=59900，再加本单初始保证金 200 → 60100 > 桶 60000
        fixtures.seedOrderAndIntent(
                f, "OPEN", "LONG", "OPEN", "MARKET", new BigDecimal("0.01"),
                new BigDecimal("100000"), new BigDecimal("59900"));
        AdmissionResult result = admissionService.evaluate(
                request(f, "LONG", "OPEN", "MARKET", 5, "0.01", null));
        assertBlocked(result, "BUCKET_BUDGET_EXCEEDED");
    }

    // ------------------------------------------------------------------
    // 9. D3 与来源不明

    @Test
    void d3TradeOccupied_byOtherTradeIntent_blocked() {
        Fixture f = fresh();
        TradeTask second = fixtures.newSecondaryRealTask(f);
        fixtures.seedIntentForTask(
                f, second, "OPEN", "LONG", "OPEN", new BigDecimal("0.001"), new BigDecimal("100000"));
        assertBlocked(request(f, "LONG", "OPEN", "MARKET", 5, "0.01", null), "D3_TRADE_OCCUPIED");
    }

    @Test
    void unknownOrderPending_blocked() {
        Fixture f = fresh();
        fixtures.seedOrderAndIntent(
                f, "UNKNOWN", "LONG", "OPEN", "MARKET", new BigDecimal("0.01"),
                new BigDecimal("100000"), BigDecimal.ZERO);
        assertBlocked(request(f, "LONG", "OPEN", "MARKET", 5, "0.01", null), "UNKNOWN_ORDER_PENDING");
    }

    @Test
    void unknownOrderPending_bookingHeld_blocked() {
        Fixture f = fresh();
        fixtures.seedOrderAndIntent(
                f, "BOOKING_HELD", "LONG", "OPEN", "MARKET", new BigDecimal("0.01"),
                new BigDecimal("100000"), BigDecimal.ZERO);
        assertBlocked(request(f, "LONG", "OPEN", "MARKET", 5, "0.01", null), "UNKNOWN_ORDER_PENDING");
    }

    @Test
    void unknownOrderPending_manualReview_blocked() {
        Fixture f = fresh();
        fixtures.seedOrderAndIntent(
                f, OrderSubmitIntent.STATE_MANUAL_REVIEW, "LONG", "OPEN", "MARKET",
                new BigDecimal("0.01"), new BigDecimal("100000"), BigDecimal.ZERO);
        assertBlocked(request(f, "LONG", "OPEN", "MARKET", 5, "0.01", null), "UNKNOWN_ORDER_PENDING");
    }

    @Test
    void venuePositionUnattributed_blocked() {
        Fixture f = fresh();
        DEEPCOIN.setPositionsJson(
                "[{\"instId\":\"BTC-USDT-SWAP\",\"pos\":\"10\",\"posSide\":\"long\"}]");
        assertBlocked(request(f, "LONG", "OPEN", "MARKET", 5, "0.01", null),
                "VENUE_POSITION_UNATTRIBUTED");
    }

    @Test
    void venueOrderUnattributed_blocked() {
        Fixture f = fresh();
        DEEPCOIN.setPendingOrdersJson(
                "[{\"instId\":\"BTC-USDT-SWAP\",\"clOrdId\":\"TPUNKNOWN0000000000\","
                        + "\"sz\":\"1\",\"px\":\"100000\"}]");
        assertBlocked(request(f, "LONG", "OPEN", "MARKET", 5, "0.01", null),
                "VENUE_ORDER_UNATTRIBUTED");
    }

    // ------------------------------------------------------------------
    // 10. 平仓专属

    @Test
    void positionNotOwned_blocked() {
        Fixture f = fresh();
        assertBlocked(request(f, "LONG", "CLOSE", "MARKET", 5, "0.01", null), "POSITION_NOT_OWNED");
    }

    @Test
    void venuePositionInsufficient_blocked() {
        Fixture f = fresh();
        fixtures.seedPosition(f, "LONG", "0.01", "100000", 5, "200");
        DEEPCOIN.setPositionsJson("[]");
        assertBlocked(request(f, "LONG", "CLOSE", "MARKET", 5, "0.01", null),
                "VENUE_POSITION_INSUFFICIENT");
    }

    // ------------------------------------------------------------------
    // 11. 订单落库钩子（唯一 REAL 下单入口）

    @Test
    void hook_realLimitShortLeverageOrderCreatesOrderAndIntent() {
        Fixture f = fresh();
        String clientId = "hook-" + UUID.randomUUID();
        CreateOrderRequest req = new CreateOrderRequest(
                f.account().getPublicId().toString(), RealExecutionFixtureService.BTC,
                "SELL", "0.02", "100000", "LIMIT", "99999",
                clientId, "PAPER", null, "SHORT", "OPEN", 5);
        OrderResponse response = paperService.createOrder(
                f.principal(), req, null, null, null, f.strategy().getId(), false,
                f.task().getAllocationId(), f.task().getId());
        Order order = orderRepository.findByPublicId(response.publicId()).orElseThrow();
        assertThat(order.getMode()).isEqualTo("LIVE");
        assertThat(order.getVenue()).isEqualTo("DEEPCOIN");
        assertThat(order.getConnectionId()).isEqualTo(f.connection().getId());
        assertThat(order.getTradeTaskId()).isEqualTo(f.task().getId());
        assertThat(order.getAllocationId()).isEqualTo(f.task().getAllocationId());
        assertThat(order.getOrderType()).isEqualTo("LIMIT");
        assertThat(order.getLimitPrice()).isEqualByComparingTo("99999");
        assertThat(order.getDirection()).isEqualTo("SHORT");
        assertThat(order.getPositionEffect()).isEqualTo("OPEN");
        assertThat(order.getLeverage()).isEqualTo(5);

        List<OrderSubmitIntent> intents = intentRepository.findByTradeTaskId(f.task().getId());
        assertThat(intents).hasSize(1);
        OrderSubmitIntent intent = intents.get(0);
        assertThat(intent.getOrderId()).isEqualTo(order.getId());
        assertThat(intent.getState()).isEqualTo(OrderSubmitIntent.STATE_PENDING);
        assertThat(intent.getClientOrderId()).matches("^TP[A-Z0-9]{18}$");
        assertThat(intent.getClientOrderId()).hasSize(20);
        assertThat(intent.getConnectionId()).isEqualTo(f.connection().getId());
        assertThat(intent.getVenue()).isEqualTo("DEEPCOIN");
        assertThat(intent.getInstId()).isEqualTo("BTC-USDT-SWAP");
        assertThat(intent.getMarketInstrumentId()).isEqualTo(RealExecutionFixtureService.BTC);
        assertThat(intent.getDirection()).isEqualTo("SHORT");
        assertThat(intent.getPositionEffect()).isEqualTo("OPEN");
        assertThat(intent.getOrderType()).isEqualTo("LIMIT");
        assertThat(intent.getLeverage()).isEqualTo(5);
        assertThat(intent.getContracts()).isEqualByComparingTo("20");
        assertThat(intent.getContractValue()).isEqualByComparingTo("0.001");
        assertThat(intent.getPlannedBaseQty()).isEqualByComparingTo("0.02");
        assertThat(intent.getLimitPrice()).isEqualByComparingTo("99999");
        assertThat(intent.getRefPrice()).isEqualByComparingTo("100000");
        assertThat(intent.getEstMargin()).isEqualByComparingTo("400");
        JsonNode specJson = jsonMapper.readTree(intent.getSpecJson());
        assertThat(specJson.get("ctVal").asString()).isEqualTo("0.001");
        assertThat(specJson.get("ctValCcy").asString()).isEqualTo("BTC");
        assertThat(specJson.get("lotSz").asString()).isEqualTo("1");
        assertThat(specJson.get("minSz").asString()).isEqualTo("1");
        assertThat(specJson.get("tickSz").asString()).isEqualTo("0.1");
        assertThat(specJson.get("maxMktSz").asString()).isEqualTo("200000");
        assertThat(specJson.get("maxLmtSz").asString()).isEqualTo("200000");
        assertThat(specJson.get("lever").asString()).isEqualTo("125");
        assertThat(specJson.get("state").asString()).isEqualTo("live");
        assertThat(specJson.get("quoteCcy").asString()).isEqualTo("USDT");
        assertThat(specJson.get("ctType").asString()).isEqualTo("linear");
        assertThat(DEEPCOIN.tradeWriteRequests()).isZero();
        assertThat(DEEPCOIN.nonGetRequests()).isZero();

        // 同一 clientOrderId 重放：返回既有订单，不新增第二笔订单/意图
        OrderResponse replay = paperService.createOrder(
                f.principal(), req, null, null, null, f.strategy().getId(), false,
                f.task().getAllocationId(), f.task().getId());
        assertThat(replay.publicId()).isEqualTo(response.publicId());
        assertThat(intentRepository.findByTradeTaskId(f.task().getId())).hasSize(1);
    }

    @Test
    void hook_admissionFailureReturns422WithStableCodeAndPersistsNothing() {
        Fixture f = fresh();
        DEEPCOIN.setLever("3");
        String clientId = "hook-fail-" + UUID.randomUUID();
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
                    assertThat(ex.getMessage()).isEqualTo("REAL_ADMISSION_FAILED: LEVERAGE_MISMATCH");
                    assertThat(ex.getMessageZh()).contains("杠杆");
                });
        assertThat(orderRepository.findByClientOrderId(clientId)).isEmpty();
        assertThat(intentRepository.findByTradeTaskId(f.task().getId())).isEmpty();
        assertThat(DEEPCOIN.tradeWriteRequests()).isZero();
    }

    // ------------------------------------------------------------------
    // 12. 信号轮询器 REAL 分支

    private Signal seedSignal(Fixture f, Instant barTime) {
        return signalRepository.saveAndFlush(new Signal(
                f.strategy().getId(), null, f.subscription().getId(), RealExecutionFixtureService.BTC,
                "1h", "BUY", BigDecimal.ONE, barTime,
                Map.of("stop", "90000", "target", "120000", "max_stop_pct", "0.5"),
                "r20-poll-" + UUID.randomUUID(), Instant.now()));
    }

    private void advanceCursor() {
        long maxId = signalRepository.findFirstByOrderByIdDesc().map(Signal::getId).orElse(0L);
        ExecutionTaskCursor cursor = cursorRepository.findById("signals_plan.last_id")
                .orElseGet(() -> ExecutionTaskCursor.of("signals_plan.last_id", 0L));
        cursor.advance(maxId);
        cursorRepository.saveAndFlush(cursor);
    }

    @Test
    void poller_realTaskCreatesPlanOrderAndIntentViaAutoExecute() {
        Fixture f = fresh();
        DEEPCOIN.setLever("2");
        Instant barTime = Instant.now().truncatedTo(ChronoUnit.HOURS);
        fixtures.prepareCandle(RealExecutionFixtureService.BTC, "1h", barTime, new BigDecimal("100000"));
        advanceCursor();
        Signal signal = seedSignal(f, barTime);
        signalPlanPoller.pollOnce();

        List<PositionPlan> plans = planRepository.findAll().stream()
                .filter(p -> signal.getId().equals(p.getSignalId())).toList();
        assertThat(plans).hasSize(1);
        PositionPlan plan = plans.get(0);
        assertThat(plan.getTradeTaskId()).isEqualTo(f.task().getId());
        assertThat(plan.getOrderPublicId()).isNotNull();
        assertThat(plan.getExecutionMode()).isEqualTo("LIVE");
        assertThat(shadowOrderRepository.findBySignalId(signal.getId())).isEmpty();

        Order order = orderRepository.findByPublicId(plan.getOrderPublicId()).orElseThrow();
        assertThat(order.getMode()).isEqualTo("LIVE");
        assertThat(order.getVenue()).isEqualTo("DEEPCOIN");
        assertThat(order.getConnectionId()).isEqualTo(f.connection().getId());
        List<OrderSubmitIntent> intents = intentRepository.findByTradeTaskId(f.task().getId());
        assertThat(intents).hasSize(1);
        assertThat(intents.get(0).getOrderId()).isEqualTo(order.getId());
        assertThat(intents.get(0).getState()).isEqualTo(OrderSubmitIntent.STATE_PENDING);
        assertThat(DEEPCOIN.tradeWriteRequests()).isZero();
    }

    @Test
    void poller_realAdmissionFailureWritesOnlyRejectedShadow() {
        Fixture f = fresh();
        DEEPCOIN.failBalances("50002");
        Instant barTime = Instant.now().truncatedTo(ChronoUnit.HOURS);
        fixtures.prepareCandle(RealExecutionFixtureService.BTC, "1h", barTime, new BigDecimal("100000"));
        advanceCursor();
        Signal signal = seedSignal(f, barTime);
        signalPlanPoller.pollOnce();

        assertThat(planRepository.findAll().stream()
                .filter(p -> signal.getId().equals(p.getSignalId())).toList()).isEmpty();
        assertThat(orderRepository.findByTradeTaskId(f.task().getId())).isEmpty();
        ShadowOrder shadow = shadowOrderRepository.findBySignalId(signal.getId()).orElseThrow();
        assertThat(shadow.getReason()).isEqualTo(ShadowOrder.Reason.PLAN_REJECTED.name());
        assertThat(shadow.getReasonDetail()).isEqualTo("REAL_ADMISSION:VENUE_READ_FAILED");
        assertThat(shadow.getTradeTaskId()).isEqualTo(f.task().getId());
        assertThat(DEEPCOIN.tradeWriteRequests()).isZero();
    }

    @Test
    void poller_shadowTaskStillWritesLiveNotSupportedShadow() {
        Fixture f = fresh();
        TradeTask task = reloadTask(f);
        task.setExecutionChannel(TradeTask.EXECUTION_CHANNEL_SHADOW);
        task.setExecutionConnectionId(null);
        taskRepository.saveAndFlush(task);
        Instant barTime = Instant.now().truncatedTo(ChronoUnit.HOURS);
        fixtures.prepareCandle(RealExecutionFixtureService.BTC, "1h", barTime, new BigDecimal("100000"));
        advanceCursor();
        Signal signal = seedSignal(f, barTime);
        signalPlanPoller.pollOnce();

        assertThat(planRepository.findAll().stream()
                .filter(p -> signal.getId().equals(p.getSignalId())).toList()).isEmpty();
        ShadowOrder shadow = shadowOrderRepository.findBySignalId(signal.getId()).orElseThrow();
        assertThat(shadow.getReason()).isEqualTo(ShadowOrder.Reason.LIVE_NOT_SUPPORTED.name());
    }

    /**
     * 反向信号只平仓路径：同交易已有 REAL LONG 持仓时，SHORT 信号计划走 autoExecute 的只平仓分支，
     * 只生成市价平仓单 + 平仓意图（LONG/CLOSE/SELL），不创建开仓单，且只读交易所。
     */
    @Test
    void reverseSignalAutoExecute_withRealLongPosition_createsOnlyMarketCloseOrderAndIntent() {
        Fixture f = fresh();
        Position longPosition = fixtures.seedPosition(f, "LONG", "0.01", "100000", 5, "200");
        DEEPCOIN.setPositionsJson(
                "[{\"instId\":\"BTC-USDT-SWAP\",\"pos\":\"10\",\"posSide\":\"long\"}]");
        Instant barTime = Instant.now().truncatedTo(ChronoUnit.HOURS);
        Signal shortSignal = signalRepository.saveAndFlush(new Signal(
                f.strategy().getId(), null, f.subscription().getId(), RealExecutionFixtureService.BTC,
                "1h", "SELL", BigDecimal.ONE, barTime,
                Map.of("stop", "105000", "target", "90000", "max_stop_pct", "0.5"),
                "r20-reverse-" + UUID.randomUUID(), Instant.now()));
        String input = "{\"instrumentId\":\"BINANCE:SWAP:BTC-USDT\",\"equity\":\"100000\","
                + "\"leverage\":5,\"side\":\"SHORT\",\"stopMode\":\"PRICE\",\"entry\":\"100000\","
                + "\"stop\":\"105000\",\"target\":\"90000\",\"period\":\"INTRADAY\"}";
        String computed = "{\"qty\":\"0.02\",\"notional\":\"2000\",\"riskBudget\":\"100\","
                + "\"riskPct\":\"1.00\"}";
        String verdict = "{\"allowed\":true,\"checks\":[],\"suggestions\":[]}";
        PositionPlan plan = PositionPlan.draft(
                f.user().getId(), f.account().getId(), RealExecutionFixtureService.BTC,
                "PRICE", input, computed, verdict);
        plan.setOrigin(PositionPlan.Origin.SIGNAL.name());
        plan.setSignalId(shortSignal.getId());
        plan.setStrategyId(f.strategy().getId());
        plan.setSubscriptionId(f.subscription().getId());
        plan.setTradeTaskId(f.task().getId());
        plan.setAllocationId(f.task().getAllocationId());
        plan.setExecutionMode("LIVE");
        plan = planRepository.saveAndFlush(plan);

        PlanViews.Plan executed = planService.autoExecute(f.principal(), plan.getPublicId().toString());

        assertThat(executed.status()).isEqualTo("EXECUTED");
        assertThat(executed.executionNote()).contains("反向信号：仅平仓").contains("不开新仓");
        assertThat(executed.orderPublicId()).isNotBlank();

        List<Order> orders = orderRepository.findByTradeTaskId(f.task().getId());
        assertThat(orders).hasSize(1);
        Order close = orders.get(0);
        assertThat(close.getPublicId().toString()).isEqualTo(executed.orderPublicId());
        assertThat(close.getMode()).isEqualTo("LIVE");
        assertThat(close.getVenue()).isEqualTo("DEEPCOIN");
        assertThat(close.getConnectionId()).isEqualTo(f.connection().getId());
        assertThat(close.getTradeTaskId()).isEqualTo(f.task().getId());
        assertThat(close.getAllocationId()).isEqualTo(longPosition.getAllocationId());
        assertThat(close.getPositionEffect()).isEqualTo("CLOSE");
        // 本地订单以 LONG + CLOSE 映射 side=sell / posSide=long；不创建开仓单。
        assertThat(close.getDirection()).isEqualTo("LONG");
        assertThat(close.getSide()).isEqualTo("SELL");
        assertThat(close.getOrderType()).isEqualTo("MARKET");
        assertThat(close.getQuantity()).isEqualByComparingTo("0.01");
        assertThat(orders).noneMatch(order -> "OPEN".equals(order.getPositionEffect()));

        List<OrderSubmitIntent> intents = intentRepository.findByTradeTaskId(f.task().getId());
        assertThat(intents).hasSize(1);
        OrderSubmitIntent intent = intents.get(0);
        assertThat(intent.getOrderId()).isEqualTo(close.getId());
        assertThat(intent.getPositionEffect()).isEqualTo("CLOSE");
        assertThat(intent.getDirection()).isEqualTo("LONG");
        assertThat(intent.getOrderType()).isEqualTo("MARKET");
        assertThat(intent.getContracts()).isEqualByComparingTo("10");
        assertThat(intent.getLeverage()).isEqualTo(5);
        assertThat(intent.getState()).isEqualTo(OrderSubmitIntent.STATE_PENDING);
        assertThat(intent.getClientOrderId()).matches("^TP[A-Z0-9]{18}$");

        assertThat(DEEPCOIN.nonGetRequests()).isZero();
        assertThat(DEEPCOIN.tradeWriteRequests()).isZero();
        assertThat(DEEPCOIN.seenMethods()).allMatch("GET"::equals);
        assertThat(DEEPCOIN.seenPaths())
                .anyMatch(path -> path.startsWith("/deepcoin/market/instruments"))
                .anyMatch(path -> path.startsWith("/deepcoin/account/leverage-info"))
                .anyMatch(path -> path.startsWith("/deepcoin/account/positions"))
                .noneMatch(path -> path.startsWith("/deepcoin/trade/"));
    }

    // ------------------------------------------------------------------
    // 13. enable / disable

    @Test
    void enableRealTask_successReturnsRealNoticeAndArmedView() {
        DEEPCOIN.reset();
        Fixture f = fixtures.newRealFixture(
                RealExecutionFixtureService.BTC, "100000", "60000", false, true);
        fixtures.prepareFreshCandle(RealExecutionFixtureService.BTC, "1h", new BigDecimal("100000"));
        EnableTradeTaskResponse response = tradeTaskService.enable(
                f.principal(), f.task().getPublicId().toString(), new EnableTradeTaskRequest(true));
        assertThat(response.ok()).isTrue();
        assertThat(response.noticeZh()).isNull();
        assertThat(response.realNoticeZh())
                .isEqualTo("真实执行已开启：订单将发送到 Deepcoin USDT 永续（全仓/合并仓位）");
        assertThat(response.failures()).isEmpty();
        assertThat(response.task().enabled()).isTrue();
        assertThat(response.task().status()).isEqualTo("RUNNING");
        assertThat(response.task().pauseReason()).isNull();
        assertThat(response.task().realSubmitArmed()).isTrue();
        assertThat(response.task().executionConnection()).isNotNull();
        assertThat(DEEPCOIN.tradeWriteRequests()).isZero();
    }

    @Test
    void enableRealTask_failureReturnsAdmissionFailureAndChangesNothing() {
        DEEPCOIN.reset();
        Fixture f = fixtures.newRealFixture(
                RealExecutionFixtureService.BTC, "100000", "60000", false, true);
        fixtures.prepareFreshCandle(RealExecutionFixtureService.BTC, "1h", new BigDecimal("100000"));
        DEEPCOIN.setMarginMode("isolated", "merge");
        EnableTradeTaskResponse response = tradeTaskService.enable(
                f.principal(), f.task().getPublicId().toString(), new EnableTradeTaskRequest(true));
        assertThat(response.ok()).isFalse();
        assertThat(response.noticeZh()).isNull();
        assertThat(response.realNoticeZh()).isNull();
        assertThat(response.failures()).extracting(EnableTradeTaskResponse.Failure::code)
                .contains("LEVERAGE_MISMATCH");
        assertThat(taskRepository.findById(f.task().getId()).orElseThrow().isEnabled()).isFalse();
        assertThat(subscriptionRepository.findById(f.subscription().getId()).orElseThrow().getStatus())
                .isEqualTo("PAUSED");
        assertThat(DEEPCOIN.tradeWriteRequests()).isZero();
    }

    @Test
    void disable_pendingIntentCancelledLocally_zeroWrites() {
        Fixture f = fresh();
        OrderSubmitIntent pending = seedPermit(fixtures.seedOrderAndIntent(
                f, "PENDING", "LONG", "OPEN", "MARKET", new BigDecimal("0.01"),
                new BigDecimal("100000"), new BigDecimal("200")));
        tradeTaskService.disable(f.principal(), f.task().getPublicId().toString(), false);
        OrderSubmitIntent after = intentRepository.findById(pending.getId()).orElseThrow();
        assertThat(after.getState()).isEqualTo(OrderSubmitIntent.STATE_CANCELED);
        assertThat(after.getLastReason()).isEqualTo("TASK_DISABLED");
        assertThat(after.getAdmissionRevokedAt()).isNotNull();
        assertThat(after.getAdmissionRevokedReason()).isEqualTo("TASK_DISABLED");
        Order order = orderRepository.findById(pending.getOrderId()).orElseThrow();
        assertThat(order.getStatus()).isEqualTo("CANCELLED");
        assertThat(taskRepository.findById(f.task().getId()).orElseThrow().isEnabled()).isFalse();
        assertThat(DEEPCOIN.tradeWriteRequests()).isZero();
        assertThat(DEEPCOIN.nonGetRequests()).isZero();
    }

    @Test
    void disable_openAndPartialIntentsMarkCancelPendingWhenArmedAndRouteUsable() {
        Fixture f = fresh();
        OrderSubmitIntent open = fixtures.seedOrderAndIntent(
                f, "OPEN", "LONG", "OPEN", "MARKET", new BigDecimal("0.01"),
                new BigDecimal("100000"), new BigDecimal("200"));
        OrderSubmitIntent partial = fixtures.seedOrderAndIntent(
                f, "PARTIAL", "LONG", "OPEN", "MARKET", new BigDecimal("0.01"),
                new BigDecimal("100000"), new BigDecimal("200"));
        tradeTaskService.disable(f.principal(), f.task().getPublicId().toString(), false);
        for (Long id : List.of(open.getId(), partial.getId())) {
            OrderSubmitIntent after = intentRepository.findById(id).orElseThrow();
            assertThat(after.getState()).isEqualTo(OrderSubmitIntent.STATE_CANCEL_PENDING);
            assertThat(after.getCancelRequestedAt()).isNotNull();
        }
        assertThat(DEEPCOIN.tradeWriteRequests()).isZero();
    }

    @Test
    void disable_openIntentLeftWhenRouteNotUsable_logsExactPhrase() {
        Fixture f = fresh();
        OrderSubmitIntent open = fixtures.seedOrderAndIntent(
                f, "OPEN", "LONG", "OPEN", "MARKET", new BigDecimal("0.01"),
                new BigDecimal("100000"), new BigDecimal("200"));
        var connection = f.connection();
        connection.setStatus("INVALID");
        connectionRepository.saveAndFlush(connection);
        tradeTaskService.disable(f.principal(), f.task().getPublicId().toString(), false);
        OrderSubmitIntent after = intentRepository.findById(open.getId()).orElseThrow();
        assertThat(after.getState()).isEqualTo("OPEN");
        assertThat(after.getCancelRequestedAt()).isNull();
        List<TradeTaskLog> logs = tradeTaskLogRepository.findByTradeTaskIdOrderByCreatedAtDesc(
                f.task().getId());
        assertThat(logs).anySatisfy(log -> {
            assertThat(log.getEvent()).isEqualTo(TradeTaskLog.EVENT_DISABLED);
            assertThat(log.getMessage()).contains("真实撤单未开启，挂单仍在交易所");
        });
        assertThat(DEEPCOIN.tradeWriteRequests()).isZero();
    }

    @Autowired
    private com.tradepulse.exchange.repo.ConnectionRepository connectionRepository;

    @Test
    void disable_unknownStatesUntouched_logged() {
        Fixture f = fresh();
        OrderSubmitIntent sending = seedPermit(fixtures.seedOrderAndIntent(
                f, "SENDING", "LONG", "OPEN", "MARKET", new BigDecimal("0.01"),
                new BigDecimal("100000"), new BigDecimal("200")));
        OrderSubmitIntent unknown = seedPermit(fixtures.seedOrderAndIntent(
                f, "UNKNOWN", "LONG", "OPEN", "MARKET", new BigDecimal("0.01"),
                new BigDecimal("100000"), new BigDecimal("200")));
        OrderSubmitIntent held = seedPermit(fixtures.seedOrderAndIntent(
                f, "BOOKING_HELD", "LONG", "OPEN", "MARKET", new BigDecimal("0.01"),
                new BigDecimal("100000"), new BigDecimal("200")));
        OrderSubmitIntent manualReview = seedPermit(fixtures.seedOrderAndIntent(
                f, OrderSubmitIntent.STATE_MANUAL_REVIEW, "LONG", "OPEN", "MARKET",
                new BigDecimal("0.01"), new BigDecimal("100000"), new BigDecimal("200")));
        tradeTaskService.disable(f.principal(), f.task().getPublicId().toString(), false);
        for (Long intentId : List.of(
                sending.getId(), unknown.getId(), held.getId(), manualReview.getId())) {
            OrderSubmitIntent after = intentRepository.findById(intentId).orElseThrow();
            assertThat(after.getState()).isEqualTo(
                    intentId.equals(sending.getId()) ? "SENDING"
                            : intentId.equals(unknown.getId()) ? "UNKNOWN"
                            : intentId.equals(held.getId()) ? "BOOKING_HELD"
                            : OrderSubmitIntent.STATE_MANUAL_REVIEW);
            assertThat(after.getAdmissionRevokedAt()).as("停用时撤销短期授权").isNotNull();
            assertThat(after.getAdmissionRevokedReason()).isEqualTo("TASK_DISABLED");
        }
        List<TradeTaskLog> logs = tradeTaskLogRepository.findByTradeTaskIdOrderByCreatedAtDesc(
                f.task().getId());
        assertThat(logs).anySatisfy(log -> assertThat(log.getMessage())
                .contains("待核对（SENDING/UNKNOWN/BOOKING_HELD/MANUAL_REVIEW）"));
    }

    /**
     * F-22 确定性并发/行锁测试（Python CAS 先提交）：主线程事务持意图行锁并模拟 Python
     * CAS PENDING→SENDING；Java disable 必须先等待行锁，释放后按最新已提交状态复核，
     * 不再本地取消已 SENDING 的意图，但仍撤销其短期授权。
     */
    @Test
    void disable_waitsForConcurrentPythonCas_andRechecksStateUnderRowLock() throws Exception {
        Fixture f = fresh();
        OrderSubmitIntent pending = seedPermit(fixtures.seedOrderAndIntent(
                f, "PENDING", "LONG", "OPEN", "MARKET", new BigDecimal("0.01"),
                new BigDecimal("100000"), new BigDecimal("200")));
        ExecutorService pool = Executors.newSingleThreadExecutor();
        Future<?>[] disableFuture = new Future<?>[1];
        try {
            transactionTemplate.executeWithoutResult(status -> {
                OrderSubmitIntent locked = intentRepository
                        .findByOrderIdForUpdate(pending.getOrderId()).orElseThrow();
                assertThat(locked.getState()).isEqualTo("PENDING");
                disableFuture[0] = pool.submit(() -> tradeTaskService.disable(
                        f.principal(), f.task().getPublicId().toString(), false));
                try {
                    Thread.sleep(400);
                } catch (InterruptedException ex) {
                    Thread.currentThread().interrupt();
                    throw new IllegalStateException(ex);
                }
                assertThat(disableFuture[0].isDone())
                        .as("disable 必须等待意图行锁释放").isFalse();
                locked.setState(OrderSubmitIntent.STATE_SENDING);
                locked.setUpdatedAt(Instant.now());
                intentRepository.saveAndFlush(locked);
            });
            disableFuture[0].get(20, TimeUnit.SECONDS);
        } finally {
            pool.shutdownNow();
        }
        OrderSubmitIntent after = intentRepository.findById(pending.getId()).orElseThrow();
        assertThat(after.getState()).isEqualTo(OrderSubmitIntent.STATE_SENDING);
        assertThat(after.getAdmissionRevokedAt()).isNotNull();
        assertThat(after.getAdmissionRevokedReason()).isEqualTo("TASK_DISABLED");
        assertThat(orderRepository.findById(pending.getOrderId()).orElseThrow().getStatus())
                .isEqualTo("NEW");
        assertThat(taskRepository.findById(f.task().getId()).orElseThrow().isEnabled()).isFalse();
    }

    /**
     * F-22 行锁胜出（Java 先取消）：持有 {@code findByTradeTaskIdForUpdate} 锁并把行置
     * CANCELED 时，并发 Python 侧 CAS {@code state='PENDING'→'SENDING'} 必须等待提交后
     * 影响 0 行（不会发出订单）。
     */
    @Test
    void disable_rowLockSerializesConcurrentPythonCas_toZeroUpdatedRows() throws Exception {
        Fixture f = fresh();
        OrderSubmitIntent pending = seedPermit(fixtures.seedOrderAndIntent(
                f, "PENDING", "LONG", "OPEN", "MARKET", new BigDecimal("0.01"),
                new BigDecimal("100000"), new BigDecimal("200")));
        CountDownLatch locked = new CountDownLatch(1);
        CountDownLatch release = new CountDownLatch(1);
        ExecutorService pool = Executors.newFixedThreadPool(2);
        try {
            Future<?> javaSide = pool.submit(() -> transactionTemplate.executeWithoutResult(status -> {
                List<OrderSubmitIntent> rows = intentRepository
                        .findByTradeTaskIdForUpdate(f.task().getId());
                assertThat(rows).hasSize(1);
                OrderSubmitIntent row = rows.get(0);
                row.setState(OrderSubmitIntent.STATE_CANCELED);
                row.setLastReason("TASK_DISABLED");
                row.setAdmissionRevokedAt(Instant.now());
                row.setAdmissionRevokedReason("TASK_DISABLED");
                row.setUpdatedAt(Instant.now());
                intentRepository.saveAndFlush(row);
                locked.countDown();
                try {
                    if (!release.await(15, TimeUnit.SECONDS)) {
                        throw new IllegalStateException("release timeout");
                    }
                } catch (InterruptedException ex) {
                    Thread.currentThread().interrupt();
                    throw new IllegalStateException(ex);
                }
            }));
            assertThat(locked.await(15, TimeUnit.SECONDS)).isTrue();
            Future<Integer> pythonCas = pool.submit(() -> jdbcTemplate.update(
                    "update order_submit_intents set state = 'SENDING' "
                            + "where id = ? and state = 'PENDING'",
                    pending.getId()));
            Thread.sleep(400);
            assertThat(pythonCas.isDone())
                    .as("Python CAS 必须等待 Java 意图行锁").isFalse();
            release.countDown();
            javaSide.get(15, TimeUnit.SECONDS);
            assertThat(pythonCas.get(15, TimeUnit.SECONDS)).isZero();
        } finally {
            pool.shutdownNow();
        }
        OrderSubmitIntent after = intentRepository.findById(pending.getId()).orElseThrow();
        assertThat(after.getState()).isEqualTo(OrderSubmitIntent.STATE_CANCELED);
        assertThat(after.getAdmissionRevokedAt()).isNotNull();
        assertThat(after.getAdmissionRevokedReason()).isEqualTo("TASK_DISABLED");
    }

    @Test
    void disable_doesNotCancelOtherTaskOrUnattributedOrders() {
        Fixture f = fresh();
        TradeTask second = fixtures.newSecondaryRealTask(f);
        OrderSubmitIntent otherIntent = fixtures.seedIntentForTask(
                f, second, "OPEN", "LONG", "OPEN", new BigDecimal("0.001"), new BigDecimal("100000"));
        Order otherOrder = orderRepository.findById(otherIntent.getOrderId()).orElseThrow();
        Order unattributed = fixtures.seedNonRealOrder(f, "LIVE");
        unattributed.setTradeTaskId(null);
        unattributed.setVenue("DEEPCOIN");
        unattributed.setConnectionId(f.connection().getId());
        orderRepository.saveAndFlush(unattributed);

        tradeTaskService.disable(f.principal(), f.task().getPublicId().toString(), false);
        OrderSubmitIntent otherAfter = intentRepository.findById(otherIntent.getId()).orElseThrow();
        assertThat(otherAfter.getState()).isEqualTo("OPEN");
        assertThat(orderRepository.findById(otherOrder.getId()).orElseThrow().getStatus())
                .isEqualTo("NEW");
        assertThat(orderRepository.findById(unattributed.getId()).orElseThrow().getStatus())
                .isEqualTo("NEW");
    }

    @Test
    void disable_closePositions_withUnknownPendingReturns409AndMutatesNothing() {
        Fixture f = fresh();
        fixtures.seedPosition(f, "LONG", "0.01", "100000", 5, "200");
        OrderSubmitIntent unknown = fixtures.seedOrderAndIntent(
                f, "UNKNOWN", "LONG", "OPEN", "MARKET", new BigDecimal("0.01"),
                new BigDecimal("100000"), new BigDecimal("200"));
        assertThatThrownBy(() -> tradeTaskService.disable(
                f.principal(), f.task().getPublicId().toString(), true))
                .isInstanceOfSatisfying(ApiException.class, ex -> {
                    assertThat(ex.getHttpStatus().value()).isEqualTo(409);
                    assertThat(ex.getMessage()).isEqualTo("UNKNOWN_ORDER_PENDING");
                });
        assertThat(taskRepository.findById(f.task().getId()).orElseThrow().isEnabled()).isTrue();
        assertThat(intentRepository.findById(unknown.getId()).orElseThrow().getState()).isEqualTo("UNKNOWN");
        assertThat(intentRepository.findByTradeTaskId(f.task().getId())).hasSize(1);
        assertThat(DEEPCOIN.tradeWriteRequests()).isZero();
    }

    @Test
    void disable_closePositions_withOpenIntentReturns409RestingOrderPending() {
        Fixture f = fresh();
        fixtures.seedPosition(f, "LONG", "0.01", "100000", 5, "200");
        OrderSubmitIntent open = fixtures.seedOrderAndIntent(
                f, "OPEN", "LONG", "OPEN", "MARKET", new BigDecimal("0.01"),
                new BigDecimal("100000"), new BigDecimal("200"));
        assertRestingIntentBlocksDisableClose(f, open, "OPEN");
    }

    @Test
    void disable_closePositions_withCancelSendingIntentReturns409RestingOrderPending() {
        Fixture f = fresh();
        fixtures.seedPosition(f, "LONG", "0.01", "100000", 5, "200");
        OrderSubmitIntent cancelSending = fixtures.seedOrderAndIntent(
                f, "CANCEL_SENDING", "LONG", "OPEN", "MARKET", new BigDecimal("0.01"),
                new BigDecimal("100000"), new BigDecimal("200"));
        assertRestingIntentBlocksDisableClose(f, cancelSending, "CANCEL_SENDING");
    }

    private void assertRestingIntentBlocksDisableClose(
            Fixture f, OrderSubmitIntent resting, String expectedState) {
        assertThatThrownBy(() -> tradeTaskService.disable(
                f.principal(), f.task().getPublicId().toString(), true))
                .isInstanceOfSatisfying(ApiException.class, ex -> {
                    assertThat(ex.getHttpStatus().value()).isEqualTo(409);
                    assertThat(ex.getCode().name()).isEqualTo("CONFLICT");
                    assertThat(ex.getMessage()).isEqualTo("RESTING_ORDER_PENDING");
                    assertThat(ex.getMessageZh()).isEqualTo(
                            "本交易仍有 1 笔挂单或撤单处理中的真实执行订单，请先停用（不勾平仓）并等待撤单确认后再平仓"
                                    + "（RESTING_ORDER_PENDING）");
                });
        assertThat(taskRepository.findById(f.task().getId()).orElseThrow().isEnabled()).isTrue();
        assertThat(intentRepository.findById(resting.getId()).orElseThrow().getState())
                .isEqualTo(expectedState);
        List<OrderSubmitIntent> intents = intentRepository.findByTradeTaskId(f.task().getId());
        assertThat(intents).hasSize(1);
        assertThat(intents).noneMatch(intent -> "CLOSE".equals(intent.getPositionEffect()));
        List<Order> orders = orderRepository.findByTradeTaskId(f.task().getId());
        assertThat(orders).hasSize(1);
        assertThat(orders.get(0).getId()).isEqualTo(resting.getOrderId());
        assertThat(orders.get(0).getStatus()).isEqualTo("NEW");
        assertThat(orders).noneMatch(order -> "CLOSE".equals(order.getPositionEffect()));
        assertThat(DEEPCOIN.tradeWriteRequests()).isZero();
        assertThat(DEEPCOIN.nonGetRequests()).isZero();
    }

    @Test
    void disable_closePositions_succeedsAfterRestingIntentsTerminal() {
        Fixture f = fresh();
        Position position = fixtures.seedPosition(f, "LONG", "0.01", "100000", 5, "200");
        OrderSubmitIntent terminal = fixtures.seedOrderAndIntent(
                f, "OPEN", "LONG", "OPEN", "MARKET", new BigDecimal("0.01"),
                new BigDecimal("100000"), new BigDecimal("200"));
        terminal.setState(OrderSubmitIntent.STATE_CANCELED);
        terminal.setLastReason("CANCELED");
        intentRepository.saveAndFlush(terminal);
        Order terminalOrder = orderRepository.findById(terminal.getOrderId()).orElseThrow();
        terminalOrder.setStatus("CANCELLED");
        orderRepository.saveAndFlush(terminalOrder);
        DEEPCOIN.setPositionsJson(
                "[{\"instId\":\"BTC-USDT-SWAP\",\"pos\":\"10\",\"posSide\":\"long\"}]");

        TradeTaskView view = tradeTaskService.disable(
                f.principal(), f.task().getPublicId().toString(), true);

        assertThat(view.enabled()).isFalse();
        List<Order> orders = orderRepository.findByTradeTaskId(f.task().getId());
        assertThat(orders).hasSize(2);
        Order close = orders.stream()
                .filter(order -> "CLOSE".equals(order.getPositionEffect()))
                .findFirst()
                .orElseThrow();
        assertThat(close.getId()).isNotEqualTo(terminalOrder.getId());
        assertThat(close.getMode()).isEqualTo("LIVE");
        assertThat(close.getVenue()).isEqualTo("DEEPCOIN");
        assertThat(close.getConnectionId()).isEqualTo(f.connection().getId());
        assertThat(close.getTradeTaskId()).isEqualTo(f.task().getId());
        assertThat(close.getAllocationId()).isEqualTo(position.getAllocationId());
        assertThat(close.getDirection()).isEqualTo("LONG");
        assertThat(close.getSide()).isEqualTo("SELL");
        assertThat(close.getOrderType()).isEqualTo("MARKET");
        assertThat(close.getQuantity()).isEqualByComparingTo("0.01");

        List<OrderSubmitIntent> intents = intentRepository.findByTradeTaskId(f.task().getId());
        assertThat(intents).hasSize(2);
        assertThat(intentRepository.findById(terminal.getId()).orElseThrow().getState())
                .isEqualTo(OrderSubmitIntent.STATE_CANCELED);
        OrderSubmitIntent closeIntent = intents.stream()
                .filter(intent -> "CLOSE".equals(intent.getPositionEffect()))
                .findFirst()
                .orElseThrow();
        assertThat(closeIntent.getOrderId()).isEqualTo(close.getId());
        assertThat(closeIntent.getDirection()).isEqualTo("LONG");
        assertThat(closeIntent.getOrderType()).isEqualTo("MARKET");
        assertThat(closeIntent.getContracts()).isEqualByComparingTo("10");
        assertThat(closeIntent.getState()).isEqualTo(OrderSubmitIntent.STATE_PENDING);
        assertThat(closeIntent.getClientOrderId()).matches("^TP[A-Z0-9]{18}$");
        assertThat(DEEPCOIN.tradeWriteRequests()).isZero();
        assertThat(DEEPCOIN.nonGetRequests()).isZero();
    }

    @Test
    void disable_closePositions_venueMismatchReturns409AndCreatesNoOrder() {
        Fixture f = fresh();
        fixtures.seedPosition(f, "LONG", "0.01", "100000", 5, "200");
        DEEPCOIN.setPositionsJson(
                "[{\"instId\":\"BTC-USDT-SWAP\",\"pos\":\"5\",\"posSide\":\"long\"}]");
        assertThatThrownBy(() -> tradeTaskService.disable(
                f.principal(), f.task().getPublicId().toString(), true))
                .isInstanceOfSatisfying(ApiException.class, ex -> {
                    assertThat(ex.getHttpStatus().value()).isEqualTo(409);
                    assertThat(ex.getMessage()).isEqualTo("VENUE_POSITION_MISMATCH");
                });
        assertThat(taskRepository.findById(f.task().getId()).orElseThrow().isEnabled()).isTrue();
        assertThat(orderRepository.findByTradeTaskId(f.task().getId())).isEmpty();
        assertThat(intentRepository.findByTradeTaskId(f.task().getId())).isEmpty();
        assertThat(DEEPCOIN.tradeWriteRequests()).isZero();
    }

    @Test
    void disable_closePositions_createsMarketCloseOrderAndIntent() {
        Fixture f = fresh();
        Position position = fixtures.seedPosition(f, "LONG", "0.01", "100000", 5, "200");
        DEEPCOIN.setPositionsJson(
                "[{\"instId\":\"BTC-USDT-SWAP\",\"pos\":\"10\",\"posSide\":\"long\"}]");
        TradeTaskView view = tradeTaskService.disable(
                f.principal(), f.task().getPublicId().toString(), true);
        assertThat(view.enabled()).isFalse();
        List<Order> orders = orderRepository.findByTradeTaskId(f.task().getId());
        assertThat(orders).hasSize(1);
        Order close = orders.get(0);
        assertThat(close.getPositionEffect()).isEqualTo("CLOSE");
        assertThat(close.getDirection()).isEqualTo("LONG");
        assertThat(close.getSide()).isEqualTo("SELL");
        assertThat(close.getOrderType()).isEqualTo("MARKET");
        assertThat(close.getQuantity()).isEqualByComparingTo("0.01");
        assertThat(close.getMode()).isEqualTo("LIVE");
        assertThat(close.getVenue()).isEqualTo("DEEPCOIN");
        assertThat(close.getConnectionId()).isEqualTo(f.connection().getId());
        assertThat(close.getTradeTaskId()).isEqualTo(f.task().getId());
        assertThat(close.getAllocationId()).isEqualTo(position.getAllocationId());

        List<OrderSubmitIntent> intents = intentRepository.findByTradeTaskId(f.task().getId());
        assertThat(intents).hasSize(1);
        OrderSubmitIntent intent = intents.get(0);
        assertThat(intent.getOrderId()).isEqualTo(close.getId());
        assertThat(intent.getPositionEffect()).isEqualTo("CLOSE");
        assertThat(intent.getDirection()).isEqualTo("LONG");
        assertThat(intent.getOrderType()).isEqualTo("MARKET");
        assertThat(intent.getContracts()).isEqualByComparingTo("10");
        assertThat(intent.getState()).isEqualTo(OrderSubmitIntent.STATE_PENDING);
        assertThat(intent.getClientOrderId()).matches("^TP[A-Z0-9]{18}$");
        assertThat(DEEPCOIN.tradeWriteRequests()).isZero();
        assertThat(positionRepository.findById(position.getId()).orElseThrow().getQuantity())
                .isEqualByComparingTo("0.01");
    }

    /** 手工平仓份额行（POST /paper/accounts/{id}/positions/{instrument}/close）也经过 REAL 钩子。 */
    @Test
    void manualCloseShareRowViaApiCreatesRealCloseOrderAndIntent() throws Exception {
        Fixture f = fresh();
        Position position = fixtures.seedPosition(f, "LONG", "0.01", "100000", 5, "200");
        DEEPCOIN.setPositionsJson(
                "[{\"instId\":\"BTC-USDT-SWAP\",\"pos\":\"10\",\"posSide\":\"long\"}]");
        MvcResult result = mockMvc.perform(post("/api/v1/paper/accounts/"
                                + f.account().getPublicId() + "/positions/"
                                + RealExecutionFixtureService.BTC + "/close")
                        .header(HttpHeaders.AUTHORIZATION, bearer(f.token()))
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("{\"positionId\":" + position.getId() + ",\"direction\":\"LONG\"}"))
                .andExpect(status().isCreated())
                .andReturn();
        JsonNode body = jsonMapper.readTree(result.getResponse().getContentAsString());
        Order close = orderRepository.findByPublicId(UUID.fromString(body.get("publicId").asString()))
                .orElseThrow();
        assertThat(close.getMode()).isEqualTo("LIVE");
        assertThat(close.getVenue()).isEqualTo("DEEPCOIN");
        assertThat(close.getConnectionId()).isEqualTo(f.connection().getId());
        assertThat(close.getTradeTaskId()).isEqualTo(f.task().getId());
        assertThat(close.getAllocationId()).isEqualTo(position.getAllocationId());
        assertThat(close.getDirection()).isEqualTo("LONG");
        assertThat(close.getPositionEffect()).isEqualTo("CLOSE");
        assertThat(close.getSide()).isEqualTo("SELL");
        assertThat(close.getOrderType()).isEqualTo("MARKET");
        assertThat(close.getQuantity()).isEqualByComparingTo("0.01");

        List<OrderSubmitIntent> intents = intentRepository.findByTradeTaskId(f.task().getId());
        assertThat(intents).hasSize(1);
        OrderSubmitIntent intent = intents.get(0);
        assertThat(intent.getOrderId()).isEqualTo(close.getId());
        assertThat(intent.getPositionEffect()).isEqualTo("CLOSE");
        assertThat(intent.getDirection()).isEqualTo("LONG");
        assertThat(intent.getContracts()).isEqualByComparingTo("10");
        assertThat(intent.getState()).isEqualTo(OrderSubmitIntent.STATE_PENDING);
        assertThat(intent.getClientOrderId()).matches("^TP[A-Z0-9]{18}$");
        assertThat(DEEPCOIN.tradeWriteRequests()).isZero();
    }

    // ------------------------------------------------------------------
    // 14. REST 契约

    @Test
    void rest_eligibility_taskAndAccountForms_andCrossUser404() throws Exception {
        Fixture f = fresh();
        // 1) 按交易
        MvcResult byTask = mockMvc.perform(get("/api/v1/execution/eligibility")
                        .param("tradeTaskPublicId", f.task().getPublicId().toString())
                        .header(HttpHeaders.AUTHORIZATION, bearer(f.token())))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.executionChannel").value("REAL"))
                .andExpect(jsonPath("$.realSubmitArmed").value(true))
                .andExpect(jsonPath("$.allowed").value(true))
                .andExpect(jsonPath("$.connection.publicId").value(f.connection().getPublicId().toString()))
                .andExpect(jsonPath("$.connection.venue").value("DEEPCOIN"))
                .andExpect(jsonPath("$.connection.network").value("MAINNET"))
                .andExpect(jsonPath("$.connection.status").value("ACTIVE"))
                .andExpect(jsonPath("$.blockedCodes").isArray())
                .andExpect(jsonPath("$.blockedCodes").isEmpty())
                .andReturn();
        JsonNode taskBody = jsonMapper.readTree(byTask.getResponse().getContentAsString());
        assertThat(taskBody.get("checks").size()).isPositive();
        assertThat(DEEPCOIN.tradeWriteRequests()).isZero();

        // 2) 按账户 + 标的 + 显式连接
        MvcResult byAccount = mockMvc.perform(get("/api/v1/execution/eligibility")
                        .param("accountPublicId", f.account().getPublicId().toString())
                        .param("instrumentId", RealExecutionFixtureService.BTC)
                        .param("connectionPublicId", f.connection().getPublicId().toString())
                        .header(HttpHeaders.AUTHORIZATION, bearer(f.token())))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.executionChannel").value("REAL"))
                .andExpect(jsonPath("$.allowed").value(true))
                .andExpect(jsonPath("$.connection.publicId").value(f.connection().getPublicId().toString()))
                .andReturn();
        JsonNode accountBody = jsonMapper.readTree(byAccount.getResponse().getContentAsString());
        assertThat(accountBody.get("checks").size()).isPositive();

        // 2b) 不传 connectionPublicId：回退账户已绑定连接
        mockMvc.perform(get("/api/v1/execution/eligibility")
                        .param("accountPublicId", f.account().getPublicId().toString())
                        .param("instrumentId", RealExecutionFixtureService.BTC)
                        .header(HttpHeaders.AUTHORIZATION, bearer(f.token())))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.allowed").value(true))
                .andExpect(jsonPath("$.connection.publicId").value(f.connection().getPublicId().toString()));

        // 3) 影子交易：channel=SHADOW、connection=null、checks=[]、allowed=false
        TradeTask shadowTask = reloadTask(f);
        shadowTask.setExecutionChannel(TradeTask.EXECUTION_CHANNEL_SHADOW);
        shadowTask.setExecutionConnectionId(null);
        taskRepository.saveAndFlush(shadowTask);
        mockMvc.perform(get("/api/v1/execution/eligibility")
                        .param("tradeTaskPublicId", shadowTask.getPublicId().toString())
                        .header(HttpHeaders.AUTHORIZATION, bearer(f.token())))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.executionChannel").value("SHADOW"))
                .andExpect(jsonPath("$.allowed").value(false))
                .andExpect(jsonPath("$.connection").value(org.hamcrest.Matchers.nullValue()))
                .andExpect(jsonPath("$.checks").isEmpty());

        // 4) 跨用户 404（任务与账户）
        var otherUser = fixtures.newUser();
        String otherToken = fixtures.tokenOf(otherUser);
        mockMvc.perform(get("/api/v1/execution/eligibility")
                        .param("tradeTaskPublicId", f.task().getPublicId().toString())
                        .header(HttpHeaders.AUTHORIZATION, bearer(otherToken)))
                .andExpect(status().isNotFound());
        mockMvc.perform(get("/api/v1/execution/eligibility")
                        .param("accountPublicId", f.account().getPublicId().toString())
                        .param("instrumentId", RealExecutionFixtureService.BTC)
                        .header(HttpHeaders.AUTHORIZATION, bearer(otherToken)))
                .andExpect(status().isNotFound());
    }

    @Test
    void rest_internalAdmission_401_404_422_200() throws Exception {
        Fixture f = fresh();

        // 401: 缺令牌 / 错令牌
        mockMvc.perform(post("/internal/v1/execution/admission")
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("{\"orderId\":1}"))
                .andExpect(status().isUnauthorized());
        mockMvc.perform(post("/internal/v1/execution/admission")
                        .header("X-Internal-Token", "wrong-token")
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("{\"orderId\":1}"))
                .andExpect(status().isUnauthorized());

        // 404: 订单不存在
        mockMvc.perform(post("/internal/v1/execution/admission")
                        .header("X-Internal-Token", INTERNAL_TOKEN)
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("{\"orderId\":999999999}"))
                .andExpect(status().isNotFound());

        // 422: 非 REAL 订单
        Order nonReal = fixtures.seedNonRealOrder(f, "PAPER");
        mockMvc.perform(post("/internal/v1/execution/admission")
                        .header("X-Internal-Token", INTERNAL_TOKEN)
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("{\"orderId\":" + nonReal.getId() + "}"))
                .andExpect(status().is(422))
                .andExpect(jsonPath("$.code").value("VALIDATION_ERROR"))
                .andExpect(jsonPath("$.message").value("ORDER_NOT_REAL"));

        // 200: REAL + PENDING 意图通过准入并签发短期授权（F-26）
        OrderSubmitIntent seeded = fixtures.seedOrderAndIntent(
                f, "PENDING", "LONG", "OPEN", "MARKET", new BigDecimal("0.01"),
                new BigDecimal("100000"), BigDecimal.ZERO);
        MvcResult allowedResult = mockMvc.perform(post("/internal/v1/execution/admission")
                        .header("X-Internal-Token", INTERNAL_TOKEN)
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("{\"orderId\":" + seeded.getOrderId() + "}"))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.allowed").value(true))
                .andExpect(jsonPath("$.checks").isArray())
                .andExpect(jsonPath("$.snapshot.instId").value("BTC-USDT-SWAP"))
                .andExpect(jsonPath("$.snapshot.contracts").value("10"))
                .andExpect(jsonPath("$.snapshot.leverage").value(5))
                .andExpect(jsonPath("$.snapshot.refPrice").value("100000"))
                .andExpect(jsonPath("$.snapshot.initialMargin").value("200"))
                .andExpect(jsonPath("$.snapshot.feeBuffer").value("1"))
                .andExpect(jsonPath("$.snapshot.safety").value("10"))
                .andExpect(jsonPath("$.snapshot.required").value("211"))
                .andExpect(jsonPath("$.authorization.token").isNotEmpty())
                .andExpect(jsonPath("$.authorization.expiresAt").isNotEmpty())
                .andExpect(jsonPath("$.authorization.gate.taskId").value(f.task().getId()))
                .andReturn();
        JsonNode allowedBody = jsonMapper.readTree(allowedResult.getResponse().getContentAsString());
        String token = allowedBody.get("authorization").get("token").asString();
        assertThat(token).matches("^[0-9A-F]{32}$");
        JsonNode expiresNode = allowedBody.get("authorization").get("expiresAt");
        assertThat(expiresNode.isString()).isTrue();
        assertThat(Instant.parse(expiresNode.asString())).isAfter(Instant.now());
        JsonNode gate = allowedBody.get("authorization").get("gate");
        assertThat(gate.get("version").asInt()).isEqualTo(3);
        assertThat(gate.get("taskId").asLong()).isEqualTo(f.task().getId());
        assertThat(gate.get("instrumentId").asString()).isEqualTo(RealExecutionFixtureService.BTC);
        assertThat(gate.get("task").toString()).doesNotContain("updatedAtMicros");
        assertThat(gate.get("positionAllocation").get("rowId").isNull()).isTrue();
        assertThat(gate.get("positionAllocation").get("updatedAtMicros").isNull()).isTrue();
        assertThat(gate.get("positionAllocation").get("effective").get("corePct").asString())
                .isEqualTo("60");
        assertThat(gate.get("positionAllocation").get("effective").get("leverage").asInt())
                .isEqualTo(2);
        assertThat(gate.get("positionAllocation").get("effective").get("riskTier").asString())
                .isEqualTo("MEDIUM");
        assertThat(gate.get("allocation").get("strategyBucketId").asLong())
                .isEqualTo(f.task().getAllocationId());
        assertThat(gate.get("price").get("allowedAgeMillis").asLong())
                .isEqualTo(3L * 60L * 60L * 1000L);
        assertThat(gate.get("price").has("freshUntilMicros")).isTrue();
        assertThat(gate.get("unknownPendingIntents").isArray()).isTrue();
        assertThat(gate.get("unknownPendingIntents")).isEmpty();
        assertThat(gate.get("ordersToday").get("count").asLong()).isPositive();
        assertThat(gate.get("ordersToday").has("dayStartMicros")).isTrue();
        assertThat(gate.get("task").get("enabled").asBoolean()).isTrue();
        assertThat(gate.get("task").has("suspendedReason")).isTrue();
        assertThat(gate.get("task").get("suspendedReason").isNull()).isTrue();
        assertThat(gate.get("task").has("sharedBucket")).isTrue();
        assertThat(gate.get("task").has("riskPct")).isTrue();
        assertThat(gate.get("task").has("maxNotionalPerOrder")).isTrue();
        assertThat(gate.get("task").has("maxAutoOrdersPerDay")).isTrue();
        assertThat(gate.get("account").get("status").asString()).isEqualTo("ACTIVE");
        assertThat(gate.get("account").get("mode").asString()).isEqualTo("LIVE");
        assertThat(gate.get("account").has("cash")).isFalse();
        assertThat(gate.get("connection").get("venue").asString()).isEqualTo("DEEPCOIN");
        assertThat(gate.get("subscription").get("status").asString()).isEqualTo("ACTIVE");
        assertThat(gate.get("strategy").get("status").asString()).isEqualTo("ACTIVE");
        assertThat(gate.get("executionMode").get("effective").get("scope").asString())
                .isEqualTo("EXACT");
        assertThat(gate.get("executionMode").get("effective").get("mode").asString())
                .isEqualTo("AUTO");
        assertThat(gate.get("executionMode").get("effective").has("maxNotionalPerOrder")).isTrue();
        assertThat(gate.get("executionMode").get("effective").has("maxAutoOrdersPerDay")).isTrue();
        assertThat(gate.get("executionMode").get("effective").has("acknowledgedRisk")).isTrue();
        assertThat(gate.get("executionMode").get("chain").isArray()).isTrue();
        assertThat(gate.get("executionMode").get("chain").size()).isEqualTo(1);
        assertThat(gate.get("executionMode").get("chain").get(0).get("scope").asString())
                .isEqualTo("EXACT");
        assertThat(gate.get("executionMode").get("chain").get(0).get("present").asBoolean())
                .isTrue();
        assertThat(gate.get("price").get("close").asString()).isEqualTo("100000");
        assertThat(gate.get("exchange").get("equity").asString()).isEqualTo("100000");
        assertThat(gate.get("exchange").get("positions").isArray()).isTrue();
        assertThat(gate.get("riskLimits").isArray()).isTrue();
        assertThat(gate.get("allocation").get("status").asString()).isEqualTo("ACTIVE");
        assertThat(gate.get("allocation").has("riskPct")).isTrue();
        assertThat(gate.get("allocation").has("maxPositionNotional")).isTrue();
        assertThat(gate.get("allocation").has("values")).isTrue();
        assertThat(gate.get("bucket").get("usedMargin").asString()).isEqualTo("0");
        assertThat(gate.get("localPositions").isArray()).isTrue();
        assertThat(gate.get("occupancy").get("otherTradePositions").isArray()).isTrue();
        assertThat(gate.get("occupancy").get("otherActiveIntents").isArray()).isTrue();

        OrderSubmitIntent afterPermit = intentRepository.findById(seeded.getId()).orElseThrow();
        assertThat(afterPermit.getAdmissionToken()).isEqualTo(token);
        assertThat(afterPermit.getAdmissionIssuedAt()).isNotNull();
        assertThat(afterPermit.getAdmissionExpiresAt())
                .isAfter(afterPermit.getAdmissionIssuedAt());
        assertThat(afterPermit.getAdmissionSnapshot()).isNotBlank();

        // 重复调用替换 token（旧 token 失效），仍为同一 PENDING 意图
        MvcResult second = mockMvc.perform(post("/internal/v1/execution/admission")
                        .header("X-Internal-Token", INTERNAL_TOKEN)
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("{\"orderId\":" + seeded.getOrderId() + "}"))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.allowed").value(true))
                .andExpect(jsonPath("$.authorization.token").isNotEmpty())
                .andReturn();
        String secondToken = jsonMapper.readTree(second.getResponse().getContentAsString())
                .get("authorization").get("token").asString();
        assertThat(secondToken).matches("^[0-9A-F]{32}$").isNotEqualTo(token);
        assertThat(intentRepository.findById(seeded.getId()).orElseThrow().getAdmissionToken())
                .isEqualTo(secondToken);

        // 非 PENDING 意图：准入通过但不签发授权，allowed=false + INTENT_NOT_PENDING
        OrderSubmitIntent filled = fixtures.seedOrderAndIntent(
                f, "FILLED", "LONG", "OPEN", "MARKET", new BigDecimal("0.01"),
                new BigDecimal("100000"), BigDecimal.ZERO);
        MvcResult filledResult = mockMvc.perform(post("/internal/v1/execution/admission")
                        .header("X-Internal-Token", INTERNAL_TOKEN)
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("{\"orderId\":" + filled.getOrderId() + "}"))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.allowed").value(false))
                .andExpect(jsonPath("$.authorization").value(nullValue()))
                .andReturn();
        JsonNode filledBody = jsonMapper.readTree(filledResult.getResponse().getContentAsString());
        var checks = filledBody.get("checks");
        assertThat(checks.isArray()).isTrue();
        assertThat(checks.size()).isPositive();
        JsonNode lastCheck = checks.get(checks.size() - 1);
        assertThat(lastCheck.get("code").asString()).isEqualTo("INTENT_NOT_PENDING");
        assertThat(lastCheck.get("passed").asBoolean()).isFalse();
        assertThat(lastCheck.get("messageZh").asString()).isNotBlank();
        assertThat(intentRepository.findById(filled.getId()).orElseThrow().getAdmissionToken())
                .isNull();
        assertThat(DEEPCOIN.tradeWriteRequests()).isZero();
    }

    /** 平仓订单通过内部准入时同样签发短期授权，gate 携带本地持仓与交易所完整快照。 */
    @Test
    void rest_internalAdmission_closeOrderReturnsAuthorizationWithExchangeSnapshot() throws Exception {
        Fixture f = fresh();
        Position local = fixtures.seedPosition(f, "LONG", "0.01", "100000", 5, "200");
        DEEPCOIN.setPositionsJson(
                "[{\"instId\":\"BTC-USDT-SWAP\",\"pos\":\"10\",\"posSide\":\"long\"}]");
        OrderSubmitIntent closeIntent = fixtures.seedOrderAndIntent(
                f, "PENDING", "LONG", "CLOSE", "MARKET", new BigDecimal("0.01"),
                new BigDecimal("100000"), BigDecimal.ZERO);

        MvcResult result = mockMvc.perform(post("/internal/v1/execution/admission")
                        .header("X-Internal-Token", INTERNAL_TOKEN)
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("{\"orderId\":" + closeIntent.getOrderId() + "}"))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.allowed").value(true))
                .andExpect(jsonPath("$.authorization.token").isNotEmpty())
                .andExpect(jsonPath("$.authorization.gate.taskId").value(f.task().getId()))
                .andReturn();
        JsonNode body = jsonMapper.readTree(result.getResponse().getContentAsString());
        JsonNode gate = body.get("authorization").get("gate");
        assertThat(gate.get("exchange").get("equity").asString()).isEqualTo("100000");
        assertThat(gate.get("exchange").get("positions").size()).isEqualTo(1);
        assertThat(gate.get("exchange").get("positions").get(0).get("instId").asString())
                .isEqualTo("BTC-USDT-SWAP");
        assertThat(gate.get("exchange").get("positions").get(0).get("posSide").asString())
                .isEqualTo("long");
        assertThat(gate.get("exchange").get("positions").get(0).get("contracts").asString())
                .isEqualTo("10");
        assertThat(gate.get("localPositions").size()).isEqualTo(1);
        assertThat(gate.get("localPositions").get(0).get("id").asLong()).isEqualTo(local.getId());
        assertThat(gate.get("localPositions").get(0).get("direction").asString()).isEqualTo("LONG");
        assertThat(intentRepository.findById(closeIntent.getId()).orElseThrow().getAdmissionToken())
                .matches("^[0-9A-F]{32}$");
        assertThat(DEEPCOIN.tradeWriteRequests()).isZero();
    }

    @Test
    void rest_submitIntents_fieldsOrderAndAuth() throws Exception {
        Fixture f = fresh();
        OrderSubmitIntent first = fixtures.seedOrderAndIntent(
                f, "OPEN", "LONG", "OPEN", "MARKET", new BigDecimal("0.01"),
                new BigDecimal("100000"), new BigDecimal("200"));
        OrderSubmitIntent second = fixtures.seedOrderAndIntent(
                f, "CANCELED", "LONG", "OPEN", "LIMIT", new BigDecimal("0.02"),
                new BigDecimal("99999"), new BigDecimal("400"));
        second.setLastReason("TASK_DISABLED");
        second.setLastDetail("local cancel");
        intentRepository.saveAndFlush(second);

        MvcResult result = mockMvc.perform(get("/api/v1/trade-tasks/"
                                + f.task().getPublicId() + "/submit-intents")
                        .header(HttpHeaders.AUTHORIZATION, bearer(f.token())))
                .andExpect(status().isOk())
                .andReturn();
        String body = result.getResponse().getContentAsString();
        assertThat(body).doesNotContain("rawLastResponse");
        assertThat(body).doesNotContain("raw_last_response");
        assertThat(body).doesNotContain("secretInternal");
        JsonNode array = jsonMapper.readTree(body);
        assertThat(array.isArray()).isTrue();
        assertThat(array.size()).isEqualTo(2);
        // id 倒序：second 先
        JsonNode firstItem = array.get(0);
        assertThat(firstItem.get("clientOrderId").asString()).isEqualTo(second.getClientOrderId());
        assertThat(firstItem.get("orderPublicId").asString())
                .isEqualTo(orderRepository.findById(second.getOrderId()).orElseThrow()
                        .getPublicId().toString());
        assertThat(firstItem.get("instId").asString()).isEqualTo("BTC-USDT-SWAP");
        assertThat(firstItem.get("marketInstrumentId").asString()).isEqualTo(RealExecutionFixtureService.BTC);
        assertThat(firstItem.get("direction").asString()).isEqualTo("LONG");
        assertThat(firstItem.get("positionEffect").asString()).isEqualTo("OPEN");
        assertThat(firstItem.get("orderType").asString()).isEqualTo("LIMIT");
        assertThat(firstItem.get("contracts").asString()).isEqualTo("20");
        assertThat(firstItem.get("filledContracts").asString()).isEqualTo("0");
        assertThat(firstItem.get("feeTotal").asString()).isEqualTo("0");
        assertThat(firstItem.get("realizedPnl").asString()).isEqualTo("0");
        assertThat(firstItem.get("state").asString()).isEqualTo("CANCELED");
        assertThat(firstItem.get("lastReason").asString()).isEqualTo("TASK_DISABLED");
        assertThat(firstItem.get("lastDetail").asString()).isEqualTo("local cancel");
        assertThat(firstItem.has("avgFillPx")).isTrue();
        assertThat(firstItem.has("venueOrderId")).isTrue();
        assertThat(firstItem.has("feeCcy")).isTrue();
        assertThat(firstItem.has("createdAt")).isTrue();
        assertThat(firstItem.has("updatedAt")).isTrue();
        assertThat(firstItem.has("rawLastResponse")).isFalse();
        assertThat(firstItem.has("raw_last_response")).isFalse();

        JsonNode secondItem = array.get(1);
        assertThat(secondItem.get("clientOrderId").asString()).isEqualTo(first.getClientOrderId());
        assertThat(secondItem.get("state").asString()).isEqualTo("OPEN");
        assertThat(secondItem.get("contracts").asString()).isEqualTo("10");

        // 非本人 / 无 token
        var otherUser = fixtures.newUser();
        mockMvc.perform(get("/api/v1/trade-tasks/" + f.task().getPublicId() + "/submit-intents")
                        .header(HttpHeaders.AUTHORIZATION, bearer(fixtures.tokenOf(otherUser))))
                .andExpect(status().isNotFound());
        mockMvc.perform(get("/api/v1/trade-tasks/" + f.task().getPublicId() + "/submit-intents"))
                .andExpect(status().isUnauthorized());
    }

    // ------------------------------------------------------------------
    // 第 21 轮返工：Java consume（gate v2 逐段语义复核 + 不可逆 CAS）

    @Test
    void rest_consumePermit_normal_allowsCasAndLeavesOrderNew() throws Exception {
        Fixture f = fresh();
        OrderSubmitIntent pending = pendingOpenIntent(f);
        String token = issuePermit(pending);
        int requestsBefore = DEEPCOIN.seenPaths().size();

        JsonNode result = consumeViaEndpoint(pending.getOrderId(), token);
        assertThat(result.get("allowed").asBoolean()).isTrue();
        assertThat(result.has("code")).isFalse();
        assertThat(result.has("messageZh")).isFalse();

        OrderSubmitIntent after = intentRepository.findById(pending.getId()).orElseThrow();
        assertThat(after.getState()).isEqualTo(OrderSubmitIntent.STATE_SENDING);
        assertThat(after.getSendAttempts()).isEqualTo(1);
        assertThat(after.getLastSubmittedAt()).isNotNull();
        assertThat(after.getAdmissionConsumedAt()).isNotNull();
        assertThat(after.getAdmissionToken()).isEqualTo(token);
        assertThat(orderRepository.findById(pending.getOrderId()).orElseThrow().getStatus())
                .isEqualTo("NEW");
        assertThat(DEEPCOIN.tradeWriteRequests()).isZero();
        assertThat(DEEPCOIN.seenPaths().size())
                .as("consume 成功路径也不发起交易所 HTTP 请求")
                .isEqualTo(requestsBefore);

        // 同一 token 再次消费 → ADMISSION_PERMIT_CONSUMED
        JsonNode second = consumeViaEndpoint(pending.getOrderId(), token);
        assertThat(second.get("allowed").asBoolean()).isFalse();
        assertThat(second.get("code").asString())
                .isEqualTo(RealExecutionPermitService.CODE_PERMIT_CONSUMED);
        assertThat(intentRepository.findById(pending.getId()).orElseThrow().getState())
                .isEqualTo(OrderSubmitIntent.STATE_SENDING);
        assertThat(orderRepository.findById(pending.getOrderId()).orElseThrow().getStatus())
                .isEqualTo("NEW");
    }

    @Test
    void rest_consumePermit_authAndValidation() throws Exception {
        Fixture f = fresh();
        OrderSubmitIntent pending = pendingOpenIntent(f);
        String token = issuePermit(pending);

        mockMvc.perform(post("/internal/v1/execution/admission/consume")
                        .contentType(MediaType.APPLICATION_JSON)
                        .content(jsonMapper.writeValueAsString(
                                Map.of("orderId", pending.getOrderId(), "token", token))))
                .andExpect(status().isUnauthorized());
        mockMvc.perform(post("/internal/v1/execution/admission/consume")
                        .header("X-Internal-Token", "wrong-token")
                        .contentType(MediaType.APPLICATION_JSON)
                        .content(jsonMapper.writeValueAsString(
                                Map.of("orderId", pending.getOrderId(), "token", token))))
                .andExpect(status().isUnauthorized());
        mockMvc.perform(post("/internal/v1/execution/admission/consume")
                        .header("X-Internal-Token", INTERNAL_TOKEN)
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("{\"orderId\":0,\"token\":\"" + token + "\"}"))
                .andExpect(status().isBadRequest());
        mockMvc.perform(post("/internal/v1/execution/admission/consume")
                        .header("X-Internal-Token", INTERNAL_TOKEN)
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("{\"orderId\":" + pending.getOrderId() + ",\"token\":\"\"}"))
                .andExpect(status().isBadRequest());
        mockMvc.perform(post("/internal/v1/execution/admission/consume")
                        .header("X-Internal-Token", INTERNAL_TOKEN)
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("{\"orderId\":999999999,\"token\":\"" + token + "\"}"))
                .andExpect(status().isNotFound());
        assertThat(intentRepository.findById(pending.getId()).orElseThrow().getState())
                .isEqualTo("PENDING");
    }

    @Test
    void rest_consumePermit_wrongTokenRejected() throws Exception {
        Fixture f = fresh();
        OrderSubmitIntent pending = pendingOpenIntent(f);
        issuePermit(pending);
        assertConsumeRejected(pending, "FFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFF",
                RealExecutionPermitService.CODE_PERMIT_INVALID);
    }

    @Test
    void rest_consumePermit_expiredTokenRejected() throws Exception {
        Fixture f = fresh();
        OrderSubmitIntent pending = pendingOpenIntent(f);
        String token = issuePermit(pending);
        jdbcTemplate.update(
                "update order_submit_intents set admission_expires_at = NOW() - INTERVAL '1 second' where id = ?",
                pending.getId());
        assertConsumeRejected(pending, token, RealExecutionPermitService.CODE_PERMIT_EXPIRED);
    }

    @Test
    void rest_consumePermit_revokedTokenRejected() throws Exception {
        Fixture f = fresh();
        OrderSubmitIntent pending = pendingOpenIntent(f);
        String token = issuePermit(pending);
        jdbcTemplate.update(
                "update order_submit_intents set admission_revoked_at = NOW(), "
                        + "admission_revoked_reason = 'TASK_DISABLED' where id = ?",
                pending.getId());
        assertConsumeRejected(pending, token, RealExecutionPermitService.CODE_PERMIT_REVOKED);
    }

    @Test
    void rest_consumePermit_rejectsAccountConnectionSubscriptionStrategyMutations() throws Exception {
        assertGateMutationRejected("ACCOUNT_FROZEN", f -> {
            Account account = accountRepository.findById(f.account().getId()).orElseThrow();
            account.setStatus(Account.STATUS_FROZEN);
            accountRepository.saveAndFlush(account);
        });
        assertGateMutationRejected("ROUTE_INVALID", f -> jdbcTemplate.update(
                "update exchange_connections set status = 'INVALID', status_reason = 'INVALID_API_KEY' "
                        + "where id = ?",
                f.connection().getId()));
        assertGateMutationRejected("SUBSCRIPTION_MISMATCH", f -> jdbcTemplate.update(
                "update strategy_subscriptions set execution_json = '{\"mode\":\"OFF\"}'::jsonb "
                        + "where id = ?",
                f.subscription().getId()));
        assertGateMutationRejected("STRATEGY_MISMATCH", f -> jdbcTemplate.update(
                "update strategies set status = 'PAUSED' where id = ?", f.strategy().getId()));
    }

    @Test
    void rest_consumePermit_rejectsRiskStateKillAndCooldownMutations() throws Exception {
        assertGateMutationRejected("RISK_KILL_SWITCH", f -> jdbcTemplate.update(
                "insert into risk_states (account_id, kill_triggered_at, kill_reason, updated_at) "
                        + "values (?, NOW(), 'test kill', NOW()) "
                        + "on conflict (account_id) do update set kill_triggered_at = EXCLUDED.kill_triggered_at, "
                        + "kill_reason = EXCLUDED.kill_reason, cooldown_until = NULL, updated_at = NOW()",
                f.account().getId()));
        assertGateMutationRejected("RISK_COOLDOWN", f -> jdbcTemplate.update(
                "insert into risk_states (account_id, cooldown_until, updated_at) "
                        + "values (?, NOW() + INTERVAL '1 hour', NOW()) "
                        + "on conflict (account_id) do update set kill_triggered_at = NULL, "
                        + "kill_reason = NULL, cooldown_until = EXCLUDED.cooldown_until, updated_at = NOW()",
                f.account().getId()));
    }

    @Test
    void rest_consumePermit_rejectsRiskLimitNumericChangeWithoutHeadUpdatedAt() throws Exception {
        Fixture f = fresh();
        OrderSubmitIntent pending = pendingOpenIntent(f);
        Long limitId = jdbcTemplate.queryForObject(
                "insert into risk_limits (scope, owner_id) values ('USER', ?) returning id",
                Long.class, f.user().getId());
        jdbcTemplate.update(
                "insert into risk_limit_items (limit_id, limit_key, low_value, medium_value, high_value, action) "
                        + "values (?, 'MAX_RISK_PCT', ?, ?, ?, 'REJECT')",
                limitId, new BigDecimal("100"), new BigDecimal("200"), new BigDecimal("300"));
        String token = issuePermit(pending);
        JsonNode gate = jsonMapper.readTree(
                intentRepository.findById(pending.getId()).orElseThrow().getAdmissionSnapshot());
        assertThat(gate.get("riskLimits").toString())
                .contains("MAX_RISK_PCT")
                .contains("lowValue");

        // 只改 risk_limit_items 数值，不更新 risk_limits.updated_at
        jdbcTemplate.update(
                "update risk_limit_items set low_value = ? where limit_id = ? and limit_key = 'MAX_RISK_PCT'",
                new BigDecimal("150"), limitId);
        assertConsumeRejected(pending, token, "RISK_LIMIT_CHANGED");
    }

    @Test
    void rest_consumePermit_rejectsAllocationExecutionModePriceMutations() throws Exception {
        assertGateMutationRejected("ALLOCATION_CHANGED", f -> {
            StrategyAllocation allocation =
                    allocationRepository.findById(f.task().getAllocationId()).orElseThrow();
            allocation.setAllocatedAmount(new BigDecimal("59000"));
            allocationRepository.saveAndFlush(allocation);
        });
        assertGateMutationRejected("EXECUTION_MODE_CHANGED", f -> jdbcTemplate.update(
                "update execution_modes set max_notional_per_order = ?, max_auto_orders_per_day = ? "
                        + "where account_id = ? and strategy_id = ? and instrument_id = ?",
                new BigDecimal("123.45"), 7, f.account().getId(), f.strategy().getId(),
                f.task().getInstrumentId()));
        assertGateMutationRejected("PRICE_CHANGED", f -> candleRepository.saveAndFlush(new Candle(
                RealExecutionFixtureService.BTC, "BINANCE", "1h", Instant.now(),
                new BigDecimal("100001"), new BigDecimal("100002"), new BigDecimal("100000"),
                new BigDecimal("100001"), new BigDecimal("100"), "TEST",
                Instant.now(), Instant.now())));
    }

    @Test
    void rest_consumePermit_rejectsLocalPositionQuantityMutation() throws Exception {
        Fixture f = fresh();
        Position local = fixtures.seedPosition(f, "LONG", "0.01", "100000", 5, "200");
        OrderSubmitIntent pending = pendingOpenIntent(f);
        String token = issuePermit(pending);
        JsonNode gate = jsonMapper.readTree(
                intentRepository.findById(pending.getId()).orElseThrow().getAdmissionSnapshot());
        assertThat(gate.get("localPositions").size()).isEqualTo(1);

        Position row = positionRepository.findById(local.getId()).orElseThrow();
        row.setQuantity(new BigDecimal("0.02"));
        positionRepository.saveAndFlush(row);
        assertConsumeRejected(pending, token, "LOCAL_POSITION_CHANGED");
    }

    @Test
    void rest_consumePermit_rejectsOtherTaskPositionD3() throws Exception {
        assertGateMutationRejected("D3_TRADE_OCCUPIED", f -> {
            TradeTask second = fixtures.newSecondaryRealTask(f);
            Position other = new Position(
                    f.account().getId(), f.task().getInstrumentId(),
                    new BigDecimal("0.01"), new BigDecimal("100000"), null);
            other.setDirection("LONG");
            other.setTradeTaskId(second.getId());
            positionRepository.saveAndFlush(other);
        });
    }

    @Test
    void rest_consumePermit_rejectsOtherTaskIntentD3() throws Exception {
        assertGateMutationRejected("D3_TRADE_OCCUPIED", f -> {
            TradeTask second = fixtures.newSecondaryRealTask(f);
            OrderSubmitIntent other = fixtures.seedIntentForTask(
                    f, second, "OPEN", "LONG", "OPEN",
                    new BigDecimal("0.001"), new BigDecimal("100000"));
            // 当日订单数保持不变，单独验证其它交易意图占用触发 D3
            jdbcTemplate.update(
                    "update orders set created_at = NOW() - INTERVAL '1 day' where id = ?",
                    other.getOrderId());
        });
    }

    @Test
    void rest_consumePermit_bucketUsedMarginWithinBudgetAllowed() throws Exception {
        Fixture f = fresh();
        OrderSubmitIntent pending = pendingOpenIntent(f);
        OrderSubmitIntent other = fixtures.seedOrderAndIntent(
                f, "PENDING", "LONG", "OPEN", "MARKET",
                new BigDecimal("0.01"), new BigDecimal("100000"), new BigDecimal("100"));
        String token = issuePermit(pending);
        // 签发后同桶另一笔非终态 OPEN 意图占用从 100 变为 150（C.1 口径含持仓与意图）：
        // usedMargin 变化但任务意图集合未变，150 + 本意图 200 <= 60000 仍应允许
        // （bucket 比较是不等式，不能按快照 usedMargin 精确相等拒绝）。
        OrderSubmitIntent otherRow = intentRepository.findById(other.getId()).orElseThrow();
        otherRow.setEstMargin(new BigDecimal("150"));
        intentRepository.saveAndFlush(otherRow);

        JsonNode result = consumeViaEndpoint(pending.getOrderId(), token);
        assertThat(result.get("allowed").asBoolean()).isTrue();
        OrderSubmitIntent after = intentRepository.findById(pending.getId()).orElseThrow();
        assertThat(after.getState()).isEqualTo(OrderSubmitIntent.STATE_SENDING);
        assertThat(after.getAdmissionConsumedAt()).isNotNull();
        assertThat(DEEPCOIN.tradeWriteRequests()).isZero();
    }

    @Test
    void rest_consumePermit_bucketBudgetExceededByNewSameTaskIntent() throws Exception {
        assertGateMutationRejected("BUCKET_BUDGET_EXCEEDED", f -> fixtures.seedOrderAndIntent(
                f, "PENDING", "LONG", "OPEN", "MARKET",
                new BigDecimal("0.01"), new BigDecimal("100000"), new BigDecimal("59900")));
    }

    @Test
    void rest_consumePermit_taskDisabledRejectsOpen() throws Exception {
        Fixture f = fresh();
        OrderSubmitIntent pending = pendingOpenIntent(f);
        String token = issuePermit(pending);
        jdbcTemplate.update(
                "update trade_tasks set enabled = false, suspended_reason = 'TASK_DISABLED' where id = ?",
                f.task().getId());
        assertConsumeRejected(pending, token, "TASK_DISABLED");
    }

    @Test
    void rest_consumePermit_rejectsStoredGateVersion2() throws Exception {
        Fixture f = fresh();
        OrderSubmitIntent pending = pendingOpenIntent(f);
        String token = issuePermit(pending);
        jdbcTemplate.update(
                "update order_submit_intents set admission_snapshot = "
                        + "jsonb_set(admission_snapshot, '{version}', '2'::jsonb) where id = ?",
                pending.getId());
        assertConsumeRejected(pending, token, RealExecutionPermitService.CODE_PERMIT_INVALID);
    }

    @Test
    void rest_consumePermit_rejectsPositionAllocationChange() throws Exception {
        Fixture f = fresh();
        jdbcTemplate.update(
                "insert into position_allocations (account_id, core_pct, satellite_pct, reserve_pct, "
                        + "leverage, risk_tier, updated_at) values (?, ?, ?, ?, ?, 'MEDIUM', NOW())",
                f.account().getId(), new BigDecimal("60"), new BigDecimal("30"),
                new BigDecimal("10"), 2);
        OrderSubmitIntent pending = pendingOpenIntent(f);
        String token = issuePermit(pending);
        jdbcTemplate.update(
                "update position_allocations set leverage = 5, updated_at = NOW() where account_id = ?",
                f.account().getId());
        assertConsumeRejected(pending, token, "POSITION_ALLOCATION_CHANGED");
    }

    @Test
    void rest_consumePermit_partialSiblingOrder_allowsConsume() throws Exception {
        Fixture f = fresh();
        OrderSubmitIntent pending = pendingOpenIntent(f);
        OrderSubmitIntent sibling = fixtures.seedOrderAndIntent(
                f, "OPEN", "LONG", "OPEN", "MARKET", new BigDecimal("0.01"),
                new BigDecimal("100000"), new BigDecimal("10"));
        String token = issuePermit(pending);
        // 兄弟挂单 OPEN -> PARTIAL 与评估结论无关：不得误拒
        jdbcTemplate.update(
                "update order_submit_intents set state = 'PARTIAL' where id = ?",
                sibling.getId());
        assertConsumeAllowedWithoutExchangeWrite(pending, token);
    }

    @Test
    void rest_consumePermit_rejectsUnknownSiblingIntent() throws Exception {
        Fixture f = fresh();
        OrderSubmitIntent pending = pendingOpenIntent(f);
        OrderSubmitIntent sibling = fixtures.seedOrderAndIntent(
                f, "PENDING", "LONG", "OPEN", "MARKET", new BigDecimal("0.01"),
                new BigDecimal("100000"), new BigDecimal("10"));
        String token = issuePermit(pending);
        jdbcTemplate.update(
                "update order_submit_intents set state = 'UNKNOWN' where id = ?",
                sibling.getId());
        assertConsumeRejected(pending, token, "UNKNOWN_ORDER_PENDING");
    }

    @Test
    void rest_consumePermit_rejectsOrdersPerDayIncreaseSameDay() throws Exception {
        Fixture f = fresh();
        OrderSubmitIntent pending = pendingOpenIntent(f);
        String token = issuePermit(pending);
        fixtures.seedNonRealOrder(f, "PAPER");
        JsonNode result = consumeViaEndpoint(pending.getOrderId(), token);
        assertThat(result.get("allowed").asBoolean()).isFalse();
        assertThat(result.get("code").asString()).isEqualTo("ORDERS_PER_DAY_CHANGED");
        OrderSubmitIntent after = intentRepository.findById(pending.getId()).orElseThrow();
        assertThat(after.getState()).isEqualTo("PENDING");
        assertThat(after.getAdmissionConsumedAt()).isNull();
        assertThat(DEEPCOIN.tradeWriteRequests()).isZero();
    }

    @Test
    void rest_consumePermit_ordersPerDayCrossDayNotCompared() throws Exception {
        Fixture f = fresh();
        OrderSubmitIntent pending = pendingOpenIntent(f);
        String token = issuePermit(pending);
        fixtures.seedNonRealOrder(f, "PAPER");
        long yesterdayStartMicros = java.time.LocalDate.now(java.time.ZoneOffset.UTC)
                .minusDays(1).atStartOfDay()
                .toInstant(java.time.ZoneOffset.UTC)
                .getEpochSecond() * 1_000_000L;
        jdbcTemplate.update(
                "update order_submit_intents set admission_snapshot = "
                        + "jsonb_set(admission_snapshot, '{ordersToday,dayStartMicros}', to_jsonb(?::bigint)) "
                        + "where id = ?",
                yesterdayStartMicros, pending.getId());
        assertConsumeAllowedWithoutExchangeWrite(pending, token);
    }

    @Test
    void rest_consumePermit_closeExemption_allowsDisabledAndKilledUnchangedSnapshot() throws Exception {
        Fixture f = fresh();
        Position local = fixtures.seedPosition(f, "LONG", "0.01", "100000", 5, "200");
        DEEPCOIN.setPositionsJson(
                "[{\"instId\":\"BTC-USDT-SWAP\",\"pos\":\"10\",\"posSide\":\"long\"}]");
        jdbcTemplate.update(
                "update trade_tasks set enabled = false, suspended_reason = 'TASK_DISABLED' where id = ?",
                f.task().getId());
        jdbcTemplate.update(
                "insert into risk_states (account_id, kill_triggered_at, kill_reason, updated_at) "
                        + "values (?, NOW(), 'test kill', NOW()) "
                        + "on conflict (account_id) do update set kill_triggered_at = EXCLUDED.kill_triggered_at, "
                        + "kill_reason = EXCLUDED.kill_reason, cooldown_until = NULL, updated_at = NOW()",
                f.account().getId());
        OrderSubmitIntent closeIntent = fixtures.seedOrderAndIntent(
                f, "PENDING", "LONG", "CLOSE", "MARKET", new BigDecimal("0.01"),
                new BigDecimal("100000"), BigDecimal.ZERO);

        String token = issuePermit(closeIntent);
        JsonNode gate = jsonMapper.readTree(
                intentRepository.findById(closeIntent.getId()).orElseThrow().getAdmissionSnapshot());
        assertThat(gate.get("task").get("enabled").asBoolean()).isFalse();
        assertThat(gate.get("riskState").get("killTriggeredAtMicros").isNull()).isFalse();
        assertThat(gate.get("localPositions").size()).isEqualTo(1);
        assertThat(gate.get("localPositions").get(0).get("id").asLong()).isEqualTo(local.getId());

        JsonNode result = consumeViaEndpoint(closeIntent.getOrderId(), token);
        assertThat(result.get("allowed").asBoolean()).isTrue();
        OrderSubmitIntent after = intentRepository.findById(closeIntent.getId()).orElseThrow();
        assertThat(after.getState()).isEqualTo(OrderSubmitIntent.STATE_SENDING);
        assertThat(after.getAdmissionConsumedAt()).isNotNull();
        assertThat(orderRepository.findById(closeIntent.getOrderId()).orElseThrow().getStatus())
                .isEqualTo("NEW");
        assertThat(DEEPCOIN.tradeWriteRequests()).isZero();
    }

    @Test
    void rest_consumePermit_close_ignoresRiskStateKillAfterPermit() throws Exception {
        Fixture f = fresh();
        OrderSubmitIntent close = seedCloseScenario(f);
        String token = issuePermit(close);
        jdbcTemplate.update(
                "insert into risk_states (account_id, kill_triggered_at, kill_reason, updated_at) "
                        + "values (?, NOW(), 'test kill', NOW()) "
                        + "on conflict (account_id) do update set kill_triggered_at = EXCLUDED.kill_triggered_at, "
                        + "kill_reason = EXCLUDED.kill_reason, cooldown_until = NULL, updated_at = NOW()",
                f.account().getId());
        assertConsumeAllowedWithoutExchangeWrite(close, token);
    }

    @Test
    void rest_consumePermit_close_ignoresTaskDisabledAfterPermit() throws Exception {
        Fixture f = fresh();
        OrderSubmitIntent close = seedCloseScenario(f);
        String token = issuePermit(close);
        jdbcTemplate.update(
                "update trade_tasks set enabled = false, suspended_reason = 'TASK_DISABLED' where id = ?",
                f.task().getId());
        assertConsumeAllowedWithoutExchangeWrite(close, token);
    }

    @Test
    void rest_consumePermit_close_ignoresBucketOverBudgetAfterPermit() throws Exception {
        Fixture f = fresh();
        OrderSubmitIntent close = seedCloseScenario(f);
        String token = issuePermit(close);
        jdbcTemplate.update(
                "update strategy_allocations set allocated_amount = ? where id = ?",
                new BigDecimal("100"), f.task().getAllocationId());
        assertConsumeAllowedWithoutExchangeWrite(close, token);
    }

    @Test
    void rest_consumePermit_close_ignoresOtherTradeOccupancyAfterPermit() throws Exception {
        Fixture f = fresh();
        OrderSubmitIntent close = seedCloseScenario(f);
        String token = issuePermit(close);
        TradeTask second = fixtures.newSecondaryRealTask(f);
        Position other = new Position(
                f.account().getId(), f.task().getInstrumentId(),
                new BigDecimal("0.01"), new BigDecimal("100000"), null);
        other.setDirection("LONG");
        other.setTradeTaskId(second.getId());
        positionRepository.saveAndFlush(other);
        fixtures.seedIntentForTask(
                f, second, "OPEN", "LONG", "OPEN",
                new BigDecimal("0.001"), new BigDecimal("100000"));
        assertConsumeAllowedWithoutExchangeWrite(close, token);
    }

    @Test
    void rest_consumePermit_close_rejectsAccountFrozen() throws Exception {
        Fixture f = fresh();
        OrderSubmitIntent close = seedCloseScenario(f);
        String token = issuePermit(close);
        Account account = accountRepository.findById(f.account().getId()).orElseThrow();
        account.setStatus(Account.STATUS_FROZEN);
        accountRepository.saveAndFlush(account);
        assertConsumeRejected(close, token, "ACCOUNT_FROZEN");
    }

    @Test
    void rest_consumePermit_close_rejectsTaskArchived() throws Exception {
        Fixture f = fresh();
        OrderSubmitIntent close = seedCloseScenario(f);
        String token = issuePermit(close);
        jdbcTemplate.update("update trade_tasks set archived = true where id = ?", f.task().getId());
        assertConsumeRejected(close, token, "TASK_ARCHIVED");
    }

    @Test
    void rest_consumePermit_close_rejectsConnectionStatusReasonChange() throws Exception {
        Fixture f = fresh();
        OrderSubmitIntent close = seedCloseScenario(f);
        String token = issuePermit(close);
        jdbcTemplate.update(
                "update exchange_connections set status_reason = 'NETWORK_UNREACHABLE' where id = ?",
                f.connection().getId());
        assertConsumeRejected(close, token, "ROUTE_INVALID");
    }

    @Test
    void rest_consumePermit_close_rejectsLocalPositionChange() throws Exception {
        Fixture f = fresh();
        OrderSubmitIntent close = seedCloseScenario(f);
        String token = issuePermit(close);
        Position local = positionRepository
                .findByAccountIdAndInstrumentIdAndTradeTaskIdOrderByIdAsc(
                        f.account().getId(), f.task().getInstrumentId(), f.task().getId())
                .stream()
                .filter(position -> position.getQuantity() != null
                        && position.getQuantity().signum() > 0)
                .findFirst()
                .orElseThrow();
        local.setQuantity(new BigDecimal("0.02"));
        positionRepository.saveAndFlush(local);
        assertConsumeRejected(close, token, "LOCAL_POSITION_CHANGED");
    }

    @Test
    void rest_consumePermit_close_allowsNewFreshCandle() throws Exception {
        Fixture f = fresh();
        OrderSubmitIntent close = seedCloseScenario(f);
        String token = issuePermit(close);
        // F-31 CLOSE 策略：平仓要求行情仍新鲜，但不再要求 K 线与签发时相同（新 K 线不误拒减仓）
        candleRepository.saveAndFlush(new Candle(
                RealExecutionFixtureService.BTC, "BINANCE", "1h", Instant.now(),
                new BigDecimal("100001"), new BigDecimal("100002"), new BigDecimal("100000"),
                new BigDecimal("100001"), new BigDecimal("100"), "TEST",
                Instant.now(), Instant.now()));
        assertConsumeAllowedWithoutExchangeWrite(close, token);
    }

    @Test
    void consume_accountRowLockWait_returnsBusyThenRetriesAllowed() throws Exception {
        Fixture f = fresh();
        OrderSubmitIntent pending = pendingOpenIntent(f);
        String token = issuePermit(pending);
        CountDownLatch locked = new CountDownLatch(1);
        CountDownLatch release = new CountDownLatch(1);
        ExecutorService pool = Executors.newFixedThreadPool(2);
        try {
            Future<?> holder = pool.submit(() -> transactionTemplate.executeWithoutResult(status -> {
                entityManager.createNativeQuery(
                                "select id from accounts where id = :id for update")
                        .setParameter("id", f.account().getId())
                        .getResultList();
                locked.countDown();
                try {
                    if (!release.await(15, TimeUnit.SECONDS)) {
                        throw new IllegalStateException("release timeout");
                    }
                } catch (InterruptedException ex) {
                    Thread.currentThread().interrupt();
                    throw new IllegalStateException(ex);
                }
            }));
            assertThat(locked.await(15, TimeUnit.SECONDS)).isTrue();
            int requestsBefore = DEEPCOIN.seenPaths().size();
            long started = System.nanoTime();
            JsonNode busy = consumeViaEndpoint(pending.getOrderId(), token);
            long elapsedMillis = TimeUnit.NANOSECONDS.toMillis(System.nanoTime() - started);
            assertThat(busy.get("allowed").asBoolean()).isFalse();
            assertThat(busy.get("code").asString())
                    .isEqualTo(PermitConsumeResult.CODE_CONSUME_BUSY);
            assertThat(busy.get("messageZh").asString())
                    .isEqualTo(PermitConsumeResult.MESSAGE_CONSUME_BUSY);
            assertThat(elapsedMillis)
                    .as("lock_timeout=3s 应在 3–5 秒内快速失败（实测 %d ms）", elapsedMillis)
                    .isBetween(2_000L, 6_000L);
            OrderSubmitIntent afterBusy = intentRepository.findById(pending.getId()).orElseThrow();
            assertThat(afterBusy.getState()).isEqualTo(OrderSubmitIntent.STATE_PENDING);
            assertThat(afterBusy.getAdmissionConsumedAt()).isNull();
            assertThat(afterBusy.getSendAttempts()).isZero();
            assertThat(orderRepository.findById(pending.getOrderId()).orElseThrow().getStatus())
                    .isEqualTo("NEW");
            assertThat(DEEPCOIN.tradeWriteRequests()).isZero();
            assertThat(DEEPCOIN.seenPaths().size()).isEqualTo(requestsBefore);

            release.countDown();
            holder.get(15, TimeUnit.SECONDS);
            assertConsumeAllowedWithoutExchangeWrite(pending, token);
        } finally {
            release.countDown();
            pool.shutdownNow();
        }
    }

    @Test
    void consume_positionRowLockWait_returnsBusyThenRetriesAllowed() throws Exception {
        Fixture f = fresh();
        Position local = fixtures.seedPosition(f, "LONG", "0.01", "100000", 5, "200");
        OrderSubmitIntent pending = pendingOpenIntent(f);
        String token = issuePermit(pending);
        CountDownLatch locked = new CountDownLatch(1);
        CountDownLatch release = new CountDownLatch(1);
        ExecutorService pool = Executors.newFixedThreadPool(2);
        try {
            Future<?> holder = pool.submit(() -> transactionTemplate.executeWithoutResult(status -> {
                entityManager.createNativeQuery(
                                "select id from positions where account_id = :accountId "
                                        + "and instrument_id = :instrumentId and trade_task_id = :taskId "
                                        + "for update")
                        .setParameter("accountId", f.account().getId())
                        .setParameter("instrumentId", f.task().getInstrumentId())
                        .setParameter("taskId", f.task().getId())
                        .getResultList();
                locked.countDown();
                try {
                    if (!release.await(15, TimeUnit.SECONDS)) {
                        throw new IllegalStateException("release timeout");
                    }
                } catch (InterruptedException ex) {
                    Thread.currentThread().interrupt();
                    throw new IllegalStateException(ex);
                }
            }));
            assertThat(locked.await(15, TimeUnit.SECONDS)).isTrue();
            int requestsBefore = DEEPCOIN.seenPaths().size();
            long started = System.nanoTime();
            JsonNode busy = consumeViaEndpoint(pending.getOrderId(), token);
            long elapsedMillis = TimeUnit.NANOSECONDS.toMillis(System.nanoTime() - started);
            assertThat(busy.get("allowed").asBoolean()).isFalse();
            assertThat(busy.get("code").asString())
                    .isEqualTo(PermitConsumeResult.CODE_CONSUME_BUSY);
            assertThat(busy.get("messageZh").asString())
                    .isEqualTo(PermitConsumeResult.MESSAGE_CONSUME_BUSY);
            assertThat(elapsedMillis)
                    .as("positions 行锁等待同样受 lock_timeout=3s 约束（实测 %d ms）", elapsedMillis)
                    .isBetween(2_000L, 6_000L);
            OrderSubmitIntent afterBusy = intentRepository.findById(pending.getId()).orElseThrow();
            assertThat(afterBusy.getState()).isEqualTo(OrderSubmitIntent.STATE_PENDING);
            assertThat(afterBusy.getAdmissionConsumedAt()).isNull();
            assertThat(afterBusy.getSendAttempts()).isZero();
            assertThat(orderRepository.findById(pending.getOrderId()).orElseThrow().getStatus())
                    .isEqualTo("NEW");
            assertThat(DEEPCOIN.tradeWriteRequests()).isZero();
            assertThat(DEEPCOIN.seenPaths().size()).isEqualTo(requestsBefore);
            assertThat(positionRepository.findById(local.getId()).orElseThrow().getQuantity())
                    .isEqualByComparingTo("0.01");

            release.countDown();
            holder.get(15, TimeUnit.SECONDS);
            assertConsumeAllowedWithoutExchangeWrite(pending, token);
        } finally {
            release.countDown();
            pool.shutdownNow();
        }
    }

    @Test
    void consume_waitsForConcurrentDisableRevokeCommit_thenReturnsRevoked() throws Exception {
        Fixture f = fresh();
        OrderSubmitIntent pending = pendingOpenIntent(f);
        String token = issuePermit(pending);
        CountDownLatch locked = new CountDownLatch(1);
        CountDownLatch release = new CountDownLatch(1);
        ExecutorService pool = Executors.newFixedThreadPool(2);
        try {
            Future<?> revokeWriter = pool.submit(() -> transactionTemplate.executeWithoutResult(status -> {
                TradeTask task = taskRepository.findById(f.task().getId()).orElseThrow();
                tradeTaskLock.lock(task);
                OrderSubmitIntent row = intentRepository
                        .findByOrderIdForUpdate(pending.getOrderId()).orElseThrow();
                row.setState(OrderSubmitIntent.STATE_CANCELED);
                row.setLastReason("TASK_DISABLED");
                row.setAdmissionRevokedAt(Instant.now());
                row.setAdmissionRevokedReason("TASK_DISABLED");
                row.setUpdatedAt(Instant.now());
                intentRepository.saveAndFlush(row);
                locked.countDown();
                try {
                    if (!release.await(15, TimeUnit.SECONDS)) {
                        throw new IllegalStateException("release timeout");
                    }
                } catch (InterruptedException ex) {
                    Thread.currentThread().interrupt();
                    throw new IllegalStateException(ex);
                }
            }));
            assertThat(locked.await(15, TimeUnit.SECONDS)).isTrue();
            Future<PermitConsumeResult> consumeFuture = pool.submit(
                    () -> permitService.consume(pending.getOrderId(), token));
            Thread.sleep(400);
            assertThat(consumeFuture.isDone())
                    .as("consume 必须等待 trade_tasks/意图行锁释放")
                    .isFalse();
            release.countDown();
            revokeWriter.get(15, TimeUnit.SECONDS);
            PermitConsumeResult result = consumeFuture.get(15, TimeUnit.SECONDS);
            assertThat(result.allowed()).isFalse();
            assertThat(result.code()).isEqualTo(RealExecutionPermitService.CODE_PERMIT_REVOKED);
        } finally {
            pool.shutdownNow();
        }
        OrderSubmitIntent after = intentRepository.findById(pending.getId()).orElseThrow();
        assertThat(after.getState()).isEqualTo(OrderSubmitIntent.STATE_CANCELED);
        assertThat(after.getAdmissionConsumedAt()).isNull();
        assertThat(after.getSendAttempts()).isZero();
        assertThat(orderRepository.findById(pending.getOrderId()).orElseThrow().getStatus())
                .isEqualTo("NEW");
        assertThat(DEEPCOIN.tradeWriteRequests()).isZero();
    }

    @Test
    void consumeCommitsSendingFirst_thenConditionalPendingUpdateAffectsZeroRows() throws Exception {
        Fixture f = fresh();
        OrderSubmitIntent pending = pendingOpenIntent(f);
        String token = issuePermit(pending);
        PermitConsumeResult result = permitService.consume(pending.getOrderId(), token);
        assertThat(result.allowed()).isTrue();

        int updated = jdbcTemplate.update(
                "update order_submit_intents set state = 'CANCELED', last_reason = 'TASK_DISABLED' "
                        + "where id = ? and state = 'PENDING'",
                pending.getId());
        assertThat(updated).isZero();
        OrderSubmitIntent after = intentRepository.findById(pending.getId()).orElseThrow();
        assertThat(after.getState()).isEqualTo(OrderSubmitIntent.STATE_SENDING);
        assertThat(after.getAdmissionConsumedAt()).isNotNull();
        assertThat(after.getSendAttempts()).isEqualTo(1);
        assertThat(orderRepository.findById(pending.getOrderId()).orElseThrow().getStatus())
                .isEqualTo("NEW");
    }

    @Test
    void consume_twoOrdersSameBucketConcurrently_serializedByIntentLocks_noDeadlock() throws Exception {
        Fixture f = fresh();
        OrderSubmitIntent first = fixtures.seedOrderAndIntent(
                f, "PENDING", "LONG", "OPEN", "MARKET", new BigDecimal("0.01"),
                new BigDecimal("100000"), new BigDecimal("200"));
        OrderSubmitIntent second = fixtures.seedOrderAndIntent(
                f, "PENDING", "LONG", "OPEN", "MARKET", new BigDecimal("0.01"),
                new BigDecimal("100000"), new BigDecimal("300"));
        String firstToken = issuePermit(first);
        String secondToken = issuePermit(second);

        ExecutorService pool = Executors.newFixedThreadPool(2);
        CountDownLatch start = new CountDownLatch(1);
        try {
            Future<PermitConsumeResult> firstFuture = pool.submit(() -> {
                start.await(15, TimeUnit.SECONDS);
                return permitService.consume(first.getOrderId(), firstToken);
            });
            Future<PermitConsumeResult> secondFuture = pool.submit(() -> {
                start.await(15, TimeUnit.SECONDS);
                return permitService.consume(second.getOrderId(), secondToken);
            });
            start.countDown();
            PermitConsumeResult firstResult = firstFuture.get(20, TimeUnit.SECONDS);
            PermitConsumeResult secondResult = secondFuture.get(20, TimeUnit.SECONDS);
            // 两笔同桶/同任务意图共用按 id 升序的意图行锁：先到者消费成功并把本意图置
            // SENDING，后到者在锁内看到本交易出现其它待核对意图被 UNKNOWN_ORDER_PENDING 拒绝
            // （不会死锁、不会两笔同时发出）。
            assertThat(firstResult.allowed() ^ secondResult.allowed()).isTrue();
            PermitConsumeResult rejected = firstResult.allowed() ? secondResult : firstResult;
            assertThat(rejected.code()).isEqualTo("UNKNOWN_ORDER_PENDING");
            assertThat(rejected.messageZh()).isNotBlank();
        } finally {
            pool.shutdownNow();
        }
        long sending = List.of(first.getId(), second.getId()).stream()
                .map(id -> intentRepository.findById(id).orElseThrow().getState())
                .filter("SENDING"::equals)
                .count();
        assertThat(sending).isEqualTo(1);
        assertThat(DEEPCOIN.tradeWriteRequests()).isZero();
    }

    private static String bearer(String token) {
        return "Bearer " + token;
    }
}
