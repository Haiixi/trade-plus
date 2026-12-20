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
import org.springframework.test.web.servlet.MvcResult;

import com.tradepulse.execution.api.ExecutionEligibilityResponse;
import com.tradepulse.execution.domain.OrderSubmitIntent;
import com.tradepulse.execution.repo.OrderSubmitIntentRepository;
import com.tradepulse.execution.support.DeepcoinTestServer;
import com.tradepulse.execution.support.RealExecutionFixtureService;
import com.tradepulse.execution.support.RealExecutionFixtureService.Fixture;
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
import com.tradepulse.position.dto.response.PlanViews;
import com.tradepulse.position.repo.ExecutionTaskCursorRepository;
import com.tradepulse.position.repo.PositionPlanRepository;
import com.tradepulse.position.repo.ShadowOrderRepository;
import com.tradepulse.position.service.PositionPlanService;
import com.tradepulse.position.service.SignalPlanPoller;
import com.tradepulse.strategy.domain.Signal;
import com.tradepulse.strategy.repo.SignalRepository;
import com.tradepulse.trade.domain.TradeTask;
import com.tradepulse.trade.domain.TradeTaskLog;
import com.tradepulse.trade.dto.request.EnableTradeTaskRequest;
import com.tradepulse.trade.dto.response.EnableTradeTaskResponse;
import com.tradepulse.trade.dto.response.TradeTaskView;
import com.tradepulse.trade.repo.TradeTaskLogRepository;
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
        assertThat(DEEPCOIN.seenPaths()).anyMatch(p -> p.startsWith("/deepcoin/account/leverage-info"));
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
        assertBlocked(request(f, "LONG", "OPEN", "MARKET", 5, "0.01", null), "MARGIN_INSUFFICIENT");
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
                "[{\"instId\":\"BTC-USDT-SWAP\",\"clOrdId\":\"TPUNKNOWN0000000000\"}]");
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
        OrderSubmitIntent pending = fixtures.seedOrderAndIntent(
                f, "PENDING", "LONG", "OPEN", "MARKET", new BigDecimal("0.01"),
                new BigDecimal("100000"), new BigDecimal("200"));
        tradeTaskService.disable(f.principal(), f.task().getPublicId().toString(), false);
        OrderSubmitIntent after = intentRepository.findById(pending.getId()).orElseThrow();
        assertThat(after.getState()).isEqualTo(OrderSubmitIntent.STATE_CANCELED);
        assertThat(after.getLastReason()).isEqualTo("TASK_DISABLED");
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
        OrderSubmitIntent sending = fixtures.seedOrderAndIntent(
                f, "SENDING", "LONG", "OPEN", "MARKET", new BigDecimal("0.01"),
                new BigDecimal("100000"), new BigDecimal("200"));
        OrderSubmitIntent unknown = fixtures.seedOrderAndIntent(
                f, "UNKNOWN", "LONG", "OPEN", "MARKET", new BigDecimal("0.01"),
                new BigDecimal("100000"), new BigDecimal("200"));
        OrderSubmitIntent held = fixtures.seedOrderAndIntent(
                f, "BOOKING_HELD", "LONG", "OPEN", "MARKET", new BigDecimal("0.01"),
                new BigDecimal("100000"), new BigDecimal("200"));
        tradeTaskService.disable(f.principal(), f.task().getPublicId().toString(), false);
        assertThat(intentRepository.findById(sending.getId()).orElseThrow().getState())
                .isEqualTo("SENDING");
        assertThat(intentRepository.findById(unknown.getId()).orElseThrow().getState())
                .isEqualTo("UNKNOWN");
        assertThat(intentRepository.findById(held.getId()).orElseThrow().getState())
                .isEqualTo("BOOKING_HELD");
        List<TradeTaskLog> logs = tradeTaskLogRepository.findByTradeTaskIdOrderByCreatedAtDesc(
                f.task().getId());
        assertThat(logs).anySatisfy(log -> assertThat(log.getMessage())
                .contains("待核对（SENDING/UNKNOWN/BOOKING_HELD）"));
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

        // 200: REAL 订单通过，返回 allowed/checks/snapshot
        OrderSubmitIntent seeded = fixtures.seedOrderAndIntent(
                f, "FILLED", "LONG", "OPEN", "MARKET", new BigDecimal("0.01"),
                new BigDecimal("100000"), BigDecimal.ZERO);
        mockMvc.perform(post("/internal/v1/execution/admission")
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
                .andExpect(jsonPath("$.snapshot.required").value("211"));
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

    private static String bearer(String token) {
        return "Bearer " + token;
    }
}
