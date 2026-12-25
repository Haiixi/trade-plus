package com.tradepulse.position.service;

import static org.assertj.core.api.Assertions.assertThat;

import java.math.BigDecimal;
import java.math.RoundingMode;
import java.net.URI;
import java.net.URLEncoder;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.nio.file.Paths;
import java.sql.DatabaseMetaData;
import java.time.Clock;
import java.time.Duration;
import java.time.Instant;
import java.time.temporal.ChronoUnit;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.UUID;
import java.util.concurrent.TimeUnit;

import org.junit.jupiter.api.AfterAll;
import org.junit.jupiter.api.AfterEach;
import org.junit.jupiter.api.Assumptions;
import org.junit.jupiter.api.BeforeAll;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.TestInstance;
import org.mockito.Mockito;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.core.env.Environment;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.test.context.bean.override.mockito.MockitoSpyBean;
import org.springframework.transaction.support.TransactionTemplate;

import com.tradepulse.auth.domain.User;
import com.tradepulse.auth.domain.UserRole;
import com.tradepulse.auth.domain.UserStatus;
import com.tradepulse.auth.repo.UserRepository;
import com.tradepulse.auth.security.AuthUserPrincipal;
import com.tradepulse.book.repo.BookRepository;
import com.tradepulse.exchange.domain.Connection;
import com.tradepulse.exchange.repo.ConnectionRepository;
import com.tradepulse.execution.AdmissionResult;
import com.tradepulse.execution.RealExecutionAdmissionService;
import com.tradepulse.marketdata.domain.AssetClass;
import com.tradepulse.marketdata.domain.Candle;
import com.tradepulse.marketdata.domain.Instrument;
import com.tradepulse.marketdata.repo.CandleRepository;
import com.tradepulse.marketdata.repo.InstrumentRepository;
import com.tradepulse.paper.domain.Account;
import com.tradepulse.paper.domain.Order;
import com.tradepulse.paper.domain.Position;
import com.tradepulse.paper.repo.AccountRepository;
import com.tradepulse.paper.repo.OrderRepository;
import com.tradepulse.paper.repo.PositionRepository;
import com.tradepulse.paper.service.PaperPositionService;
import com.tradepulse.position.domain.ExecutionTaskCursor;
import com.tradepulse.position.domain.PositionPlan;
import com.tradepulse.position.domain.ShadowOrder;
import com.tradepulse.position.domain.StrategyAllocation;
import com.tradepulse.position.repo.ExecutionTaskCursorRepository;
import com.tradepulse.position.repo.PositionPlanRepository;
import com.tradepulse.position.repo.ShadowOrderRepository;
import com.tradepulse.position.repo.StrategyAllocationRepository;
import com.tradepulse.strategy.domain.Signal;
import com.tradepulse.strategy.domain.Strategy;
import com.tradepulse.strategy.repo.SignalRepository;
import com.tradepulse.strategy.repo.StrategyRepository;
import com.tradepulse.strategy.support.ExecutionConfigFactory;
import com.tradepulse.subscription.domain.StrategySubscription;
import com.tradepulse.subscription.repo.StrategySubscriptionRepository;
import com.tradepulse.trade.domain.TradeTask;
import com.tradepulse.trade.dto.request.CreateTradeTaskRequest;
import com.tradepulse.trade.dto.request.EnableTradeTaskRequest;
import com.tradepulse.trade.dto.response.EnableTradeTaskResponse;
import com.tradepulse.trade.repo.TradeTaskLogRepository;
import com.tradepulse.trade.repo.TradeTaskRepository;
import com.tradepulse.trade.service.TradeTaskService;

import jakarta.persistence.EntityManager;
import tools.jackson.databind.json.JsonMapper;

/**
 * R35-2 / F-99：反向平仓先于每日上限；每日上限只计自动开仓计划（结构化排除反向草稿）。
 *
 * <ul>
 *   <li>当日已有 3 条开仓计划且本交易持多 → SELL 信号先平多（真实执行引擎 FILLED），
 *       开新仓部分记 PLAN_REJECTED 影子 reason=DAILY_SIGNAL_LIMIT；AUTO / MANUAL 同口径；</li>
 *   <li>3 条反向草稿不计入每日上限 → 第 4 个开仓信号仍可生成计划（AUTO 成交 / MANUAL 草稿）；</li>
 *   <li>D3：同账户同标的其它交易的持仓不被平；</li>
 *   <li>REAL 渠道保持原有闸门顺序（每日上限仍在反向平仓之前，不改 REAL 行为）。</li>
 * </ul>
 *
 * <p>真实 Testcontainers PostgreSQL。
 */
@SpringBootTest
@TestInstance(TestInstance.Lifecycle.PER_CLASS)
class SignalPlanPollerDailyCapReversalTest {

    private static final String CLASS_EMAIL = "signal-plan-daily-cap-reversal@test.local";
    private static final BigDecimal ACCOUNT_CASH = new BigDecimal("10000");
    private static final BigDecimal AMOUNT = new BigDecimal("1000");
    private static final String SELL_PAYLOAD_STOP = "105";
    private static final String SELL_PAYLOAD_TARGET = "85";
    private static final String BUY_PAYLOAD_STOP = "95";
    private static final String BUY_PAYLOAD_TARGET = "115";

    @Autowired
    private SignalPlanPoller poller;

    @Autowired
    private TradeTaskService tradeTaskService;

    @Autowired
    private UserRepository userRepository;

    @Autowired
    private AccountRepository accountRepository;

    @Autowired
    private InstrumentRepository instrumentRepository;

    @Autowired
    private CandleRepository candleRepository;

    @Autowired
    private StrategyRepository strategyRepository;

    @Autowired
    private SignalRepository signalRepository;

    @Autowired
    private StrategySubscriptionRepository subscriptionRepository;

    @Autowired
    private PositionPlanRepository planRepository;

    @Autowired
    private ShadowOrderRepository shadowOrderRepository;

    @Autowired
    private PositionRepository positionRepository;

    @Autowired
    private OrderRepository orderRepository;

    @Autowired
    private ExecutionTaskCursorRepository cursorRepository;

    @Autowired
    private TradeTaskRepository tradeTaskRepository;

    @Autowired
    private TradeTaskLogRepository tradeTaskLogRepository;

    @Autowired
    private BookRepository bookRepository;

    @Autowired
    private ConnectionRepository connectionRepository;

    @Autowired
    private StrategyAllocationRepository allocationRepository;

    @Autowired
    private TransactionTemplate transactionTemplate;

    @Autowired
    private JdbcTemplate jdbcTemplate;

    @Autowired
    private Environment environment;

    @Autowired
    private EntityManager entityManager;

    @Autowired
    private PositionPlanService planService;

    @Autowired
    private OrderTokenStore orderTokenStore;

    @Autowired
    private JsonMapper jsonMapper;

    @MockitoSpyBean
    private RealExecutionAdmissionService realExecutionAdmissionService;

    @MockitoSpyBean
    private PaperPositionService paperPositionService;

    @AfterEach
    void resetSpies() {
        Mockito.reset(realExecutionAdmissionService, paperPositionService);
    }

    // ------------------------------------------------------------------
    // 1) 当日 3 条计划 + 持多 + SELL → 平仓单创建并成交、开新仓影子 DAILY_SIGNAL_LIMIT

    @Test
    void autoReversalClosePrecedesDailyCapAndOpeningPartIsRejected() throws Exception {
        runCapReversalScenario("AUTO");
    }

    @Test
    void manualReversalClosePrecedesDailyCapAndOpeningPartIsRejected() throws Exception {
        runCapReversalScenario("MANUAL");
    }

    private void runCapReversalScenario(String executionMode) throws Exception {
        Path python = requirePython();
        TaskFixture fixture = createEnabledTask("CAP-" + executionMode, executionMode, null);
        Instant base = sameDayBase();
        seedOhlcBar(fixture.instrumentId(), fixture.interval(), base, 100);
        seedPriorOpeningPlans(fixture, 3, base);
        Position longPosition = seedLongPosition(fixture, new BigDecimal("2"), new BigDecimal("100"));
        Signal signal = newSignal(fixture, "SELL", base, Map.of(
                "stop", SELL_PAYLOAD_STOP, "target", SELL_PAYLOAD_TARGET));

        poller.pollOnce();

        List<Order> closes = closeOrdersOfTask(fixture, "NEW");
        assertThat(closes).as("反向平仓单必须先于每日上限创建（%s）", executionMode).hasSize(1);
        Order close = closes.get(0);
        assertThat(close.getSide()).isEqualTo("SELL");
        assertThat(close.getDirection()).isEqualTo("LONG");
        assertThat(close.getPositionEffect()).isEqualTo("CLOSE");
        assertThat(close.getQuantity()).isEqualByComparingTo("2");
        assertThat(close.getTradeTaskId()).isEqualTo(fixture.task().getId());

        assertThat(plansOfSignal(signal.getId())).isEmpty();
        List<ShadowOrder> shadows = shadowsOfSignal(signal.getId());
        assertThat(shadows).hasSize(1);
        assertThat(shadows.get(0).getReason()).isEqualTo(ShadowOrder.Reason.PLAN_REJECTED.name());
        assertThat(shadows.get(0).getReasonDetail()).contains("DAILY_SIGNAL_LIMIT");
        assertThat(shadows.get(0).getTradeTaskId()).isEqualTo(fixture.task().getId());

        runPythonFill(python, close);
        Order filled = orderRepository.findByPublicId(close.getPublicId()).orElseThrow();
        assertThat(filled.getStatus()).isEqualTo("FILLED");
        assertThat(positionRepository.findById(longPosition.getId())).isEmpty();
        assertThat(positionsOfTask(fixture)).isEmpty();
        assertThat(openOrdersOfTask(fixture)).isEmpty();
    }

    // ------------------------------------------------------------------
    // 2) 3 条反向草稿不计入每日上限：第 4 个开仓信号仍可执行（AUTO / MANUAL）

    @Test
    void autoReversalDraftsDoNotCountTowardDailyCap() throws Exception {
        runDraftExclusionScenario("AUTO");
    }

    @Test
    void manualReversalDraftsDoNotCountTowardDailyCap() throws Exception {
        runDraftExclusionScenario("MANUAL");
    }

    private void runDraftExclusionScenario(String executionMode) throws Exception {
        Path python = requirePython();
        TaskFixture fixture = createEnabledTask("DRAFT-" + executionMode, executionMode, null);
        Instant base = sameDayBase();
        List<Long> draftIds = new java.util.ArrayList<>();
        for (int i = 0; i < 3; i++) {
            Instant barTime = base.plusSeconds(i * 20L);
            seedOhlcBar(fixture.instrumentId(), fixture.interval(), barTime, 100);
            seedLongPosition(fixture, new BigDecimal("2"), new BigDecimal("100"));
            Signal sell = newSignal(fixture, "SELL", barTime, Map.of(
                    "stop", SELL_PAYLOAD_STOP, "target", SELL_PAYLOAD_TARGET));
            poller.pollOnce();

            List<PositionPlan> plans = plansOfSignal(sell.getId());
            assertThat(plans).as("第 %d 个反向信号应生成等待人工确认的草稿", i + 1).hasSize(1);
            PositionPlan draft = plans.get(0);
            assertThat(draft.getStatus()).isEqualTo(PositionPlan.Status.DRAFT.name());
            assertThat(draft.getAutoAttemptedAt()).isNotNull();
            draftIds.add(draft.getId());

            List<Order> closes = closeOrdersOfTask(fixture, "NEW");
            assertThat(closes).as("第 %d 个反向信号应先平掉旧仓", i + 1).hasSize(1);
            runPythonFill(python, closes.get(0));
            assertThat(positionsOfTask(fixture)).isEmpty();
        }
        assertThat(planRepository.findAll().stream()
                .filter(p -> fixture.task().getId().equals(p.getTradeTaskId())).count())
                .isEqualTo(3);

        // 第 4 个开仓信号：3 条反向草稿不能占用每日上限
        Instant buyBarTime = base.plusSeconds(80);
        seedOhlcBar(fixture.instrumentId(), fixture.interval(), buyBarTime, 100);
        Signal buy = newSignal(fixture, "BUY", buyBarTime, Map.of(
                "stop", BUY_PAYLOAD_STOP, "target", BUY_PAYLOAD_TARGET));
        poller.pollOnce();

        List<PositionPlan> opened = plansOfSignal(buy.getId());
        assertThat(opened).as("3 条反向草稿后第 4 个开仓信号仍应进入计划（%s）", executionMode).hasSize(1);
        PositionPlan openPlan = opened.get(0);
        if ("AUTO".equals(executionMode)) {
            assertThat(openPlan.getStatus()).isEqualTo(PositionPlan.Status.EXECUTED.name());
            assertThat(openPlan.getOrderPublicId()).isNotNull();
            Order openOrder = orderRepository.findByPublicId(openPlan.getOrderPublicId()).orElseThrow();
            runPythonFill(python, openOrder);
            assertThat(orderRepository.findByPublicId(openOrder.getPublicId()).orElseThrow().getStatus())
                    .isEqualTo("FILLED");
            assertThat(positionsOfTask(fixture)).hasSize(1);
        } else {
            assertThat(openPlan.getStatus()).isEqualTo(PositionPlan.Status.DRAFT.name());
            List<ShadowOrder> shadows = shadowsOfSignal(buy.getId());
            assertThat(shadows).hasSize(1);
            assertThat(shadows.get(0).getReason()).isEqualTo(ShadowOrder.Reason.MANUAL.name());
        }

        // 结构化标记（修复后由 V73 列承载；基线在上一断言已失败，不会执行到这里）
        for (Long draftId : draftIds) {
            Boolean pending = jdbcTemplate.queryForObject(
                    "select reversal_pending_confirmation from position_plans where id = ?",
                    Boolean.class, draftId);
            assertThat(pending).as("反向等待人工确认草稿必须带结构化标记").isTrue();
        }
        Boolean openPending = jdbcTemplate.queryForObject(
                "select reversal_pending_confirmation from position_plans where id = ?",
                Boolean.class, openPlan.getId());
        assertThat(openPending).as("普通开仓计划不应带反向草稿标记").isFalse();
    }

    // ------------------------------------------------------------------
    // 3) D3：同账户同标的其它交易持仓不被平，仍受每日上限约束

    @Test
    void reversalClosesOnlyOwnTradeShareWhenDailyCapIntervenes() throws Exception {
        Path python = requirePython();
        Long userId = seedUserId();
        AuthUserPrincipal principal = principalOf(userId);
        Account account = newAccount(userId, "PAPER");
        String instrumentId = ensureCryptoInstrument("D3CAP");
        seedOhlcBar(instrumentId, "5m", Instant.now().minusSeconds(3600), 100);
        TaskFixture taskA = createEnabledOnAccount(account, principal, "D3A", "5m", "AUTO", instrumentId);
        TaskFixture taskB = createEnabledOnAccount(account, principal, "D3B", "5m", "AUTO", instrumentId);
        Instant base = sameDayBase();
        seedOhlcBar(instrumentId, "5m", base, 100);
        seedPriorOpeningPlans(taskA, 3, base);
        Position positionA = seedLongPosition(taskA, new BigDecimal("2"), new BigDecimal("100"));
        Position positionB = seedLongPosition(taskB, new BigDecimal("5"), new BigDecimal("100"));
        Signal signal = newSignal(taskA, "SELL", base, Map.of(
                "stop", SELL_PAYLOAD_STOP, "target", SELL_PAYLOAD_TARGET));

        poller.pollOnce();

        List<Order> closesA = closeOrdersOfTask(taskA, "NEW");
        assertThat(closesA).hasSize(1);
        assertThat(orderRepository.findByTradeTaskId(taskB.task().getId())).isEmpty();
        assertThat(plansOfSignal(signal.getId())).isEmpty();
        assertThat(shadowsOfSignal(signal.getId())).hasSize(1);
        assertThat(shadowsOfSignal(signal.getId()).get(0).getReasonDetail())
                .contains("DAILY_SIGNAL_LIMIT");

        runPythonFill(python, closesA.get(0));
        assertThat(positionRepository.findById(positionA.getId())).isEmpty();
        assertThat(positionRepository.findById(positionB.getId()).orElseThrow().getQuantity())
                .isEqualByComparingTo("5");
    }

    // ------------------------------------------------------------------
    // 4) REAL 渠道回归不变：原有闸门顺序下每日上限仍先于反向平仓

    @Test
    void realChannelKeepsExistingGateOrder() {
        Instant now = Instant.now();
        Long userId = seedUserId();
        Account account = newAccount(userId, "LIVE");
        String instrumentId = ensureCryptoInstrument("REALCAP");
        Strategy strategy = newStrategy(userId, instrumentId, "5m");
        StrategyAllocation bucket = allocationRepository.save(StrategyAllocation.of(
                userId, account.getId(), strategy.getId(), AMOUNT, null));
        Map<String, Object> execution = new LinkedHashMap<>();
        execution.put("mode", "LIVE");
        execution.put("accountPublicId", account.getPublicId().toString());
        execution.put("allocationPublicId", bucket.getPublicId().toString());
        StrategySubscription subscription = subscriptionRepository.save(new StrategySubscription(
                UUID.randomUUID(), strategy.getId(), userId, instrumentId, "5m",
                "ACTIVE", execution, now, now));
        TradeTask task = TradeTask.of(
                UUID.randomUUID(), userId, "r35-real-cap-" + UUID.randomUUID(),
                account.getId(), strategy.getId(), subscription.getId(), instrumentId, "5m",
                AMOUNT, TradeTask.MODE_AUTO, TradeTask.ORIGIN_MANUAL);
        task.setExecutionChannel(TradeTask.EXECUTION_CHANNEL_REAL);
        Connection connection = connectionRepository.save(new Connection(
                UUID.randomUUID(), userId, "DEEPCOIN", "MAINNET", "r35-real-cap-conn",
                "READ_TRADE", "ACTIVE", now, null, now));
        connection.setAccountId(account.getId());
        connection = connectionRepository.save(connection);
        task.setExecutionConnectionId(connection.getId());
        task.setAllocationId(bucket.getId());
        task.setCreatedAt(now.minusSeconds(3600));
        task.setUpdatedAt(now.minusSeconds(3600));
        task = tradeTaskRepository.save(task);
        Instant base = sameDayBase();
        seedOhlcBar(instrumentId, "5m", base, 100);
        seedPriorOpeningPlans(new TaskFixture(account, instrumentId, strategy, task, "5m", base), 3, base);
        Position longPosition = new Position(
                account.getId(), instrumentId, new BigDecimal("2"), new BigDecimal("100"), strategy.getId());
        longPosition.setDirection("LONG");
        longPosition.setLeverage(2);
        longPosition.setMargin(new BigDecimal("100"));
        longPosition.setAllocationId(bucket.getId());
        longPosition.setTradeTaskId(task.getId());
        longPosition = positionRepository.save(longPosition);
        freshCursorAtHead();
        Signal signal = signalRepository.save(new Signal(
                strategy.getId(), null, subscription.getId(), instrumentId, "5m", "SELL",
                BigDecimal.ONE, base, Map.of("stop", SELL_PAYLOAD_STOP, "target", SELL_PAYLOAD_TARGET),
                "r35-real-cap-test", Instant.now()));

        poller.pollOnce();

        // 本轮不改 REAL 渠道：上限在反向平仓之前执行，因此不生成平仓单、持仓不动
        assertThat(orderRepository.findByTradeTaskId(task.getId())).isEmpty();
        assertThat(positionRepository.findById(longPosition.getId()).orElseThrow().getQuantity())
                .isEqualByComparingTo("2");
        assertThat(plansOfSignal(signal.getId())).isEmpty();
        List<ShadowOrder> shadows = shadowsOfSignal(signal.getId());
        assertThat(shadows).hasSize(1);
        assertThat(shadows.get(0).getReason()).isEqualTo(ShadowOrder.Reason.PLAN_REJECTED.name());
        assertThat(shadows.get(0).getReasonDetail()).contains("DAILY_SIGNAL_LIMIT");
    }

    // ------------------------------------------------------------------
    // 5) R36-2 / F-104：反向草稿离开 DRAFT（确认执行 / 拒绝 / 过期）后重新计入每日上限

    @Test
    void executedReversalDraftCountsTowardDailyCapInAutoMode() throws Exception {
        runExecutedDraftRecheck("AUTO");
    }

    @Test
    void executedReversalDraftCountsTowardDailyCapInManualMode() throws Exception {
        runExecutedDraftRecheck("MANUAL");
    }

    private void runExecutedDraftRecheck(String executionMode) throws Exception {
        Path python = requirePython();
        DraftScenario scenario = prepareReversalDraftScenario(python, "R36EXEC-" + executionMode, executionMode);
        approveAndExecuteDraft(scenario.fixture(), scenario.draft());
        PositionPlan after = planRepository.findById(scenario.draft().getId()).orElseThrow();
        assertThat(after.getStatus()).isEqualTo(PositionPlan.Status.EXECUTED.name());
        assertThat(jdbcFlag(scenario.draft().getId()))
                .as("离开 DRAFT 后反向等待确认标记应清除").isFalse();
        assertDailyCapRejectsNextOpening(scenario, "R36EXEC-" + executionMode);
    }

    @Test
    void rejectedReversalDraftCountsTowardDailyCap() throws Exception {
        Path python = requirePython();
        DraftScenario scenario = prepareReversalDraftScenario(python, "R36REJ", "AUTO");
        planService.reject(scenario.fixture().account().getUserId(),
                scenario.draft().getPublicId().toString(), "人工拒绝");
        PositionPlan after = planRepository.findById(scenario.draft().getId()).orElseThrow();
        assertThat(after.getStatus()).isEqualTo(PositionPlan.Status.REJECTED.name());
        assertThat(jdbcFlag(scenario.draft().getId())).isFalse();
        assertDailyCapRejectsNextOpening(scenario, "R36REJ");
    }

    @Test
    void expiredReversalDraftCountsTowardDailyCap() throws Exception {
        Path python = requirePython();
        DraftScenario scenario = prepareReversalDraftScenario(python, "R36EXP", "AUTO");
        try {
            poller.useClock(Clock.offset(Clock.systemUTC(), Duration.ofHours(25)));
            poller.pollOnce();
        } finally {
            poller.useClock(null);
        }
        PositionPlan after = planRepository.findById(scenario.draft().getId()).orElseThrow();
        assertThat(after.getStatus()).isEqualTo(PositionPlan.Status.EXPIRED.name());
        assertThat(after.getExecutionNote()).contains("过期");
        assertThat(jdbcFlag(scenario.draft().getId())).isFalse();
        assertDailyCapRejectsNextOpening(scenario, "R36EXP");
    }

    // ------------------------------------------------------------------
    // 6) R36-2 / F-104：REAL 渠道反向草稿不置标记、继续计入每日上限（REAL 基线行为）

    @Test
    void realReversalDraftContinuesToCountTowardDailyCap() {
        TaskFixture fixture = createRealTaskFixture("R36REAL");
        Instant base = sameDayBase();
        seedLongPosition(fixture, new BigDecimal("2"), new BigDecimal("100"));
        Mockito.doReturn(new AdmissionResult(true, List.of(), null, null, null))
                .when(realExecutionAdmissionService).evaluatePlan(Mockito.anyLong(), Mockito.anyString());
        Mockito.doReturn(null).when(paperPositionService).closePositionShare(
                Mockito.any(), Mockito.anyString(), Mockito.any(Position.class), Mockito.any());
        List<Long> draftIds = new java.util.ArrayList<>();
        try {
            for (int i = 0; i < 3; i++) {
                Instant barTime = base.plusSeconds(i * 20L);
                seedOhlcBar(fixture.instrumentId(), fixture.interval(), barTime, 100);
                Signal sell = newSignal(fixture, "SELL", barTime, Map.of(
                        "stop", SELL_PAYLOAD_STOP, "target", SELL_PAYLOAD_TARGET));
                poller.pollOnce();
                List<PositionPlan> plans = plansOfSignal(sell.getId());
                assertThat(plans).as("第 %d 个 REAL 反向信号应生成等待确认草稿", i + 1).hasSize(1);
                assertThat(plans.get(0).getStatus()).isEqualTo(PositionPlan.Status.DRAFT.name());
                draftIds.add(plans.get(0).getId());
            }
        } finally {
            Mockito.reset(realExecutionAdmissionService, paperPositionService);
        }
        for (Long draftId : draftIds) {
            assertThat(jdbcFlag(draftId)).as("REAL 反向草稿不应置 PAPER 等待确认标记").isFalse();
        }
        Instant dayStart = base.atZone(java.time.ZoneOffset.UTC).toLocalDate()
                .atStartOfDay(java.time.ZoneOffset.UTC).toInstant();
        // R36-2 口径：只排除「flag=TRUE 且 status='DRAFT'」的等待确认草稿；REAL 草稿应计入。
        Long counted = jdbcTemplate.queryForObject(
                "select count(*) from position_plans where subscription_id = ? "
                        + "and created_at between ? and ? "
                        + "and not (reversal_pending_confirmation = true and status = 'DRAFT')",
                Long.class, fixture.task().getSubscriptionId(),
                java.sql.Timestamp.from(dayStart),
                java.sql.Timestamp.from(dayStart.plusSeconds(86400)));
        assertThat(counted).as("3 条 REAL 反向草稿仍应计入每日上限").isEqualTo(3L);

        Instant buyBarTime = base.plusSeconds(80);
        seedOhlcBar(fixture.instrumentId(), fixture.interval(), buyBarTime, 100);
        Signal buy = newSignal(fixture, "BUY", buyBarTime, Map.of(
                "stop", BUY_PAYLOAD_STOP, "target", BUY_PAYLOAD_TARGET));
        poller.pollOnce();

        assertThat(plansOfSignal(buy.getId())).as("REAL 同日第 4 个开仓仍被每日上限拦截").isEmpty();
        List<ShadowOrder> shadows = shadowsOfSignal(buy.getId());
        assertThat(shadows).hasSize(1);
        assertThat(shadows.get(0).getReason()).isEqualTo(ShadowOrder.Reason.PLAN_REJECTED.name());
        assertThat(shadows.get(0).getReasonDetail()).contains("DAILY_SIGNAL_LIMIT");
    }

    // ------------------------------------------------------------------
    // 夹具与工具

    private record DraftScenario(TaskFixture fixture, Instant base, PositionPlan draft) {
    }

    private DraftScenario prepareReversalDraftScenario(Path python, String prefix, String executionMode)
            throws Exception {
        TaskFixture fixture = createEnabledTask(prefix, executionMode, null);
        Instant base = sameDayBase();
        seedOhlcBar(fixture.instrumentId(), fixture.interval(), base, 100);
        seedPriorOpeningPlans(fixture, 2, base);
        seedLongPosition(fixture, new BigDecimal("2"), new BigDecimal("100"));
        Signal sell = newSignal(fixture, "SELL", base, Map.of(
                "stop", SELL_PAYLOAD_STOP, "target", SELL_PAYLOAD_TARGET));
        poller.pollOnce();
        List<Order> closes = closeOrdersOfTask(fixture, "NEW");
        assertThat(closes).as("反向信号应先平旧仓").hasSize(1);
        runPythonFill(python, closes.get(0));
        List<PositionPlan> plans = plansOfSignal(sell.getId());
        assertThat(plans).as("2 条已有计划后反向下单应生成等待确认草稿").hasSize(1);
        PositionPlan draft = plans.get(0);
        assertThat(draft.getStatus()).isEqualTo(PositionPlan.Status.DRAFT.name());
        assertThat(jdbcFlag(draft.getId())).as("PAPER 反向等待确认草稿应带结构化标记").isTrue();
        return new DraftScenario(fixture, base, draft);
    }

    private void approveAndExecuteDraft(TaskFixture fixture, PositionPlan draft) {
        Long userId = fixture.account().getUserId();
        User user = userRepository.findById(userId).orElseThrow();
        AuthUserPrincipal principal = new AuthUserPrincipal(
                user.getPublicId(), user.getId(), user.getRole(), user.getTokenVersion());
        planService.approve(userId, draft.getPublicId().toString());
        Map<?, ?> input = jsonMap(draft.getInput());
        Map<?, ?> computed = jsonMap(draft.getComputed());
        String token = orderTokenStore.issue(
                userId,
                fixture.account().getId(),
                fixture.instrumentId(),
                String.valueOf(input.get("side")),
                new BigDecimal(String.valueOf(computed.get("qty"))),
                new BigDecimal(String.valueOf(input.get("entry"))));
        planService.execute(principal, draft.getPublicId().toString(), token);
    }

    private void assertDailyCapRejectsNextOpening(DraftScenario scenario, String prefix) {
        Instant buyBarTime = scenario.base().plusSeconds(60);
        seedOhlcBar(scenario.fixture().instrumentId(), scenario.fixture().interval(), buyBarTime, 100);
        Signal buy = newSignal(scenario.fixture(), "BUY", buyBarTime, Map.of(
                "stop", BUY_PAYLOAD_STOP, "target", BUY_PAYLOAD_TARGET));
        poller.pollOnce();
        assertThat(plansOfSignal(buy.getId()))
                .as("反向草稿重新计入后第 4 个开仓应被每日上限拒绝（%s）", prefix).isEmpty();
        List<ShadowOrder> shadows = shadowsOfSignal(buy.getId());
        assertThat(shadows).hasSize(1);
        assertThat(shadows.get(0).getReason()).isEqualTo(ShadowOrder.Reason.PLAN_REJECTED.name());
        assertThat(shadows.get(0).getReasonDetail()).contains("DAILY_SIGNAL_LIMIT");
    }

    private Boolean jdbcFlag(Long planId) {
        return jdbcTemplate.queryForObject(
                "select reversal_pending_confirmation from position_plans where id = ?",
                Boolean.class, planId);
    }

    private Map<?, ?> jsonMap(String json) {
        return jsonMapper.readValue(json, Map.class);
    }

    private TaskFixture createRealTaskFixture(String prefix) {
        Long userId = seedUserId();
        Account account = newAccount(userId, "LIVE");
        String instrumentId = ensureCryptoInstrument(prefix);
        Instant now = Instant.now();
        seedOhlcBar(instrumentId, "5m", now.minusSeconds(3600), 100);
        Strategy strategy = newStrategy(userId, instrumentId, "5m");
        StrategyAllocation bucket = allocationRepository.save(StrategyAllocation.of(
                userId, account.getId(), strategy.getId(), AMOUNT, null));
        Map<String, Object> execution = new LinkedHashMap<>();
        execution.put("mode", "LIVE");
        execution.put("accountPublicId", account.getPublicId().toString());
        execution.put("allocationPublicId", bucket.getPublicId().toString());
        StrategySubscription subscription = subscriptionRepository.save(new StrategySubscription(
                UUID.randomUUID(), strategy.getId(), userId, instrumentId, "5m",
                "ACTIVE", execution, now, now));
        Connection connection = connectionRepository.save(new Connection(
                UUID.randomUUID(), userId, "DEEPCOIN", "MAINNET", "r36-real-conn",
                "READ_TRADE", "ACTIVE", now, null, now));
        connection.setAccountId(account.getId());
        connection = connectionRepository.save(connection);
        TradeTask task = TradeTask.of(
                UUID.randomUUID(), userId, "r36-real-" + UUID.randomUUID(),
                account.getId(), strategy.getId(), subscription.getId(), instrumentId, "5m",
                AMOUNT, TradeTask.MODE_AUTO, TradeTask.ORIGIN_MANUAL);
        task.setExecutionChannel(TradeTask.EXECUTION_CHANNEL_REAL);
        task.setExecutionConnectionId(connection.getId());
        task.setAllocationId(bucket.getId());
        task.setEnabled(true);
        task.setCreatedAt(now.minusSeconds(3600));
        task.setUpdatedAt(now.minusSeconds(3600));
        task = tradeTaskRepository.save(task);
        return new TaskFixture(account, instrumentId, strategy, task, "5m", null);
    }

    private record TaskFixture(
            Account account, String instrumentId, Strategy strategy,
            TradeTask task, String interval, Instant signalBarTime) {
    }

    @BeforeAll
    void setUpClassUser() {
        cleanupClassUser();
        Instant now = Instant.now();
        userRepository.save(new User(
                UUID.randomUUID(), CLASS_EMAIL,
                "$2a$10$signalplandailycapreversalfixturehash00000000000000",
                UserRole.USER, UserStatus.ACTIVE, 0, now, now));
    }

    @AfterAll
    void tearDownClassUser() {
        cleanupClassUser();
    }

    private void cleanupClassUser() {
        transactionTemplate.executeWithoutResult(status -> {
            userRepository.findByEmailIgnoreCase(CLASS_EMAIL).ifPresent(user -> {
                List<Long> accountIds = accountRepository.findByUserIdOrderByCreatedAtDesc(user.getId())
                        .stream().map(Account::getId).toList();
                if (!accountIds.isEmpty()) {
                    accountRepository.findByUserIdOrderByCreatedAtDesc(user.getId()).forEach(account ->
                            bookRepository.findByAccountId(account.getId()).forEach(book -> {
                                book.setExecutionEnabled(false);
                                book.setUpdatedAt(Instant.now());
                            }));
                    entityManager.createQuery(
                                    "DELETE FROM Fill f WHERE f.orderId IN "
                                            + "(SELECT o.id FROM Order o WHERE o.accountId IN :ids)")
                            .setParameter("ids", accountIds).executeUpdate();
                    entityManager.createQuery("DELETE FROM Order o WHERE o.accountId IN :ids")
                            .setParameter("ids", accountIds).executeUpdate();
                    entityManager.createQuery("DELETE FROM Account a WHERE a.id IN :ids")
                            .setParameter("ids", accountIds).executeUpdate();
                    entityManager.createQuery("DELETE FROM Book b WHERE b.userId = :uid")
                            .setParameter("uid", user.getId()).executeUpdate();
                }
                strategyRepository.findByUserIdOrderByUpdatedAtDesc(user.getId()).forEach(strategy -> {
                    signalRepository.deleteByStrategyId(strategy.getId());
                    strategyRepository.delete(strategy);
                });
            });
        });
        transactionTemplate.executeWithoutResult(status ->
                userRepository.findByEmailIgnoreCase(CLASS_EMAIL).ifPresent(userRepository::delete));
    }

    private Long seedUserId() {
        return userRepository.findByEmailIgnoreCase(CLASS_EMAIL).orElseThrow().getId();
    }

    private AuthUserPrincipal principalOf(Long userId) {
        User user = userRepository.findById(userId).orElseThrow();
        return new AuthUserPrincipal(user.getPublicId(), user.getId(), user.getRole(), user.getTokenVersion());
    }

    /** 与 SignalPlanPollerTest#dailySignalCapRejectsFourthSignalWithShadow 同一自然日夹具。 */
    private Instant sameDayBase() {
        Instant today = Instant.now().truncatedTo(ChronoUnit.DAYS);
        Instant base = Instant.now().truncatedTo(ChronoUnit.MINUTES).minusSeconds(180);
        return base.isBefore(today) ? today : base;
    }

    private TaskFixture createEnabledTask(String prefix, String executionMode, String existingInstrumentId) {
        Long userId = seedUserId();
        Account account = newAccount(userId, "PAPER");
        if (existingInstrumentId == null) {
            String instrumentId = ensureCryptoInstrument(prefix);
            seedOhlcBar(instrumentId, "5m", Instant.now().minusSeconds(3600), 100);
            return createEnabledOnAccount(account, principalOf(userId), prefix, "5m", executionMode, instrumentId);
        }
        return createEnabledOnAccount(account, principalOf(userId), prefix, "5m", executionMode, existingInstrumentId);
    }

    private TaskFixture createEnabledOnAccount(
            Account account, AuthUserPrincipal principal, String prefix, String interval,
            String executionMode, String instrumentId) {
        if (!candleRepository.existsByInstrumentIdAndBarInterval(instrumentId, interval)) {
            seedOhlcBar(instrumentId, interval, Instant.now().minusSeconds(3600), 100);
        }
        Strategy strategy = newStrategy(account.getUserId(), instrumentId, interval);
        var view = tradeTaskService.create(principal, new CreateTradeTaskRequest(
                account.getPublicId().toString(), strategy.getPublicId().toString(),
                instrumentId, interval, AMOUNT.toPlainString(), executionMode,
                null, null, null, "r35-" + prefix + "-" + UUID.randomUUID(),
                null, null, null, null, null));
        EnableTradeTaskResponse enabled = tradeTaskService.enable(
                principal, view.publicId().toString(), new EnableTradeTaskRequest(null));
        assertThat(enabled.ok()).as("交易开启应成功：%s", enabled.failures()).isTrue();
        TradeTask task = tradeTaskRepository.findByPublicId(view.publicId()).orElseThrow();
        backdateEnabledLog(task.getId(), Instant.now().minusSeconds(3600));
        return new TaskFixture(account, instrumentId, strategy, task, interval, null);
    }

    private void backdateEnabledLog(Long taskId, Instant at) {
        transactionTemplate.executeWithoutResult(status -> entityManager
                .createNativeQuery("update trade_task_logs set created_at = :t "
                        + "where trade_task_id = :id and event in ('ENABLED','RESUMED')")
                .setParameter("t", java.sql.Timestamp.from(at))
                .setParameter("id", taskId)
                .executeUpdate());
    }

    /** 当日已存在的 N 条「自动开仓」计划（结构标记默认 false，会计入每日上限）。 */
    private void seedPriorOpeningPlans(TaskFixture fixture, int count, Instant createdAt) {
        for (int i = 0; i < count; i++) {
            PositionPlan plan = PositionPlan.draft(
                    fixture.account().getUserId(), fixture.account().getId(), fixture.instrumentId(),
                    "PRICE",
                    "{\"instrumentId\":\"" + fixture.instrumentId()
                            + "\",\"side\":\"LONG\",\"period\":\"SCALP\"}",
                    "{\"qty\":\"1\",\"notional\":\"100.00\"}",
                    "{\"allowed\":true,\"checks\":[],\"suggestions\":[]}");
            plan.setOrigin(PositionPlan.Origin.SIGNAL.name());
            plan.setStrategyId(fixture.strategy().getId());
            plan.setSubscriptionId(fixture.task().getSubscriptionId());
            plan.setTradeTaskId(fixture.task().getId());
            plan.setExecutionMode("PAPER");
            plan.setCreatedAt(createdAt.plusSeconds(i));
            plan.setUpdatedAt(createdAt.plusSeconds(i));
            planRepository.save(plan);
        }
    }

    private Position seedLongPosition(TaskFixture fixture, BigDecimal quantity, BigDecimal avgPrice) {
        Position position = new Position(
                fixture.account().getId(), fixture.instrumentId(), quantity, avgPrice,
                fixture.strategy().getId());
        position.setDirection("LONG");
        position.setLeverage(2);
        position.setMargin(quantity.multiply(avgPrice)
                .divide(BigDecimal.valueOf(2), 18, RoundingMode.DOWN));
        position.setAllocationId(fixture.task().getAllocationId());
        position.setTradeTaskId(fixture.task().getId());
        return positionRepository.save(position);
    }

    private void freshCursorAtHead() {
        long maxId = signalRepository.findFirstByOrderByIdDesc().map(Signal::getId).orElse(0L);
        ExecutionTaskCursor cursor = cursorRepository.findById(SignalPlanPoller.CURSOR_NAME)
                .orElseGet(() -> ExecutionTaskCursor.of(SignalPlanPoller.CURSOR_NAME, 0L));
        cursor.advance(maxId);
        cursorRepository.save(cursor);
    }

    private Signal newSignal(TaskFixture fixture, String side, Instant barTime,
                             Map<String, Object> payload) {
        freshCursorAtHead();
        return signalRepository.save(new Signal(
                fixture.strategy().getId(), null, fixture.task().getSubscriptionId(),
                fixture.instrumentId(), fixture.interval(), side, BigDecimal.ONE,
                barTime, payload, "r35-daily-cap-test", Instant.now()));
    }

    private Account newAccount(Long userId, String mode) {
        Account account = new Account(
                UUID.randomUUID(), userId, mode, "CRYPTO", "USDT",
                ACCOUNT_CASH, "r35-cap-" + UUID.randomUUID(), Instant.now());
        account.setCategory(Account.CATEGORY_CRYPTO);
        if ("LIVE".equals(mode)) {
            account.setVenue("BINANCE");
        }
        return accountRepository.save(account);
    }

    private String ensureCryptoInstrument(String prefix) {
        String instrumentId = "BINANCE:SPOT:" + prefix
                + UUID.randomUUID().toString().substring(0, 6).toUpperCase();
        Instant now = Instant.now();
        instrumentRepository.save(new Instrument(
                instrumentId, AssetClass.CRYPTO, "BINANCE", prefix + "USDT",
                "R35 每日上限反向测试", prefix, "USDT", "SPOT", "ACTIVE", now, now));
        return instrumentId;
    }

    private Strategy newStrategy(Long userId, String instrumentId, String interval) {
        Strategy strategy = new Strategy(
                UUID.randomUUID(), userId, "r35-cap-" + UUID.randomUUID(), "CRYPTO",
                instrumentId, interval, "ACTIVE", 0, null, Instant.now(), Instant.now());
        strategy.setExecutionJson(ExecutionConfigFactory.defaultOff());
        return strategyRepository.save(strategy);
    }

    private void seedOhlcBar(String instrumentId, String interval, Instant barTime, long close) {
        BigDecimal price = BigDecimal.valueOf(close);
        candleRepository.save(new Candle(
                instrumentId, "BINANCE", interval, barTime,
                price, price.add(BigDecimal.ONE), price.subtract(BigDecimal.ONE), price,
                new BigDecimal("100"), "TEST", Instant.now(), Instant.now()));
    }

    private List<PositionPlan> plansOfSignal(Long signalId) {
        return planRepository.findAll().stream()
                .filter(plan -> signalId.equals(plan.getSignalId()))
                .toList();
    }

    private List<ShadowOrder> shadowsOfSignal(Long signalId) {
        return shadowOrderRepository.findBySignalId(signalId).map(List::of).orElse(List.of());
    }

    private List<Order> closeOrdersOfTask(TaskFixture fixture, String status) {
        return orderRepository.findByTradeTaskId(fixture.task().getId()).stream()
                .filter(order -> "CLOSE".equals(order.getPositionEffect()))
                .filter(order -> status.equals(order.getStatus()))
                .toList();
    }

    private List<Order> openOrdersOfTask(TaskFixture fixture) {
        return orderRepository.findByTradeTaskId(fixture.task().getId()).stream()
                .filter(order -> !"CLOSE".equals(order.getPositionEffect()))
                .toList();
    }

    private List<Position> positionsOfTask(TaskFixture fixture) {
        return positionRepository.findByAccountIdOrderByInstrumentIdAsc(fixture.account().getId())
                .stream()
                .filter(p -> fixture.instrumentId().equals(p.getInstrumentId()))
                .filter(p -> fixture.task().getId().equals(p.getTradeTaskId()))
                .toList();
    }

    // ------------------------------------------------------------------
    // 真实 Python 执行引擎（接口契约同 TradeTaskLegacyPlanOpeningApiTest r12b2）

    private Path requirePython() {
        Path repoRoot = locateRepoRoot();
        Path python = locatePython(repoRoot);
        Assumptions.assumeTrue(python != null,
                "需要 runtime/python 执行引擎（PAPER_ENGINE_PYTHON 或仓库虚拟环境），不可用时跳过");
        return python;
    }

    private Path locateRepoRoot() {
        Path current = Paths.get(System.getProperty("user.dir")).toAbsolutePath();
        while (current != null) {
            if (Files.isDirectory(current.resolve("runtime/python"))
                    && Files.isDirectory(current.resolve("tradepulse-bootstrap"))) {
                return current;
            }
            current = current.getParent();
        }
        return Paths.get("/root/workspace/projects/trade-pulse");
    }

    private Path locatePython(Path repoRoot) {
        String override = System.getenv("PAPER_ENGINE_PYTHON");
        if (override != null && !override.isBlank()) {
            Path candidate = Paths.get(override.trim());
            if (Files.isExecutable(candidate)) {
                return candidate;
            }
        }
        Path local = repoRoot.resolve("runtime/python/.venv/bin/python");
        return Files.isExecutable(local) ? local : null;
    }

    private String postgresDsn() throws Exception {
        String jdbcUrl;
        String user;
        try (java.sql.Connection connection = jdbcTemplate.getDataSource().getConnection()) {
            DatabaseMetaData meta = connection.getMetaData();
            jdbcUrl = meta.getURL();
            user = meta.getUserName();
        }
        String password = environment.getProperty("spring.datasource.password", "");
        String raw = jdbcUrl.startsWith("jdbc:") ? jdbcUrl.substring(5) : jdbcUrl;
        URI uri = URI.create(raw);
        StringBuilder dsn = new StringBuilder("postgresql://");
        dsn.append(URLEncoder.encode(user, StandardCharsets.UTF_8));
        if (!password.isEmpty()) {
            dsn.append(':').append(URLEncoder.encode(password, StandardCharsets.UTF_8));
        }
        dsn.append('@').append(uri.getHost());
        if (uri.getPort() > 0) {
            dsn.append(':').append(uri.getPort());
        }
        dsn.append(uri.getPath());
        return dsn.toString();
    }

    private void runPythonFill(Path python, Order order) throws Exception {
        Path repoRoot = locateRepoRoot();
        Path scriptDir = repoRoot.resolve("runtime/python");
        Path output = Files.createTempFile("r35-python-fill-", ".log");
        String code = """
                import sys
                from tradepulse_runtime.execution_engine import db, engine
                conn = db.connect()
                try:
                    claimed = db.claim_public_id(conn, sys.argv[1])
                    if claimed is None:
                        raise RuntimeError("order not claimable")
                    engine.process_order(conn, claimed)
                finally:
                    conn.close()
                """;
        ProcessBuilder builder = new ProcessBuilder(
                python.toString(), "-c", code, order.getPublicId().toString());
        builder.directory(scriptDir.toFile());
        builder.environment().put("PG_DSN", postgresDsn());
        builder.environment().put("PYTHONPATH", scriptDir.toString());
        builder.redirectErrorStream(true);
        builder.redirectOutput(output.toFile());
        Process process = null;
        try {
            process = builder.start();
            boolean finished = process.waitFor(60, TimeUnit.SECONDS);
            String log = Files.readString(output, StandardCharsets.UTF_8);
            if (!finished) {
                process.destroyForcibly();
                throw new AssertionError("R35 Python 执行引擎超时");
            }
            if (process.exitValue() != 0) {
                throw new AssertionError("R35 Python 执行引擎失败 exit=" + process.exitValue()
                        + " output=" + sanitizeEngineOutput(log));
            }
        } finally {
            if (process != null && process.isAlive()) {
                process.destroyForcibly();
            }
            Files.deleteIfExists(output);
        }
    }

    private static String sanitizeEngineOutput(String output) {
        String sanitized = output == null ? "" : output;
        sanitized = sanitized.replaceAll("postgresql://[^\\s\"']+", "postgresql://<redacted>");
        sanitized = sanitized.replaceAll("jdbc:[^\\s\"']+", "jdbc:<redacted>");
        return sanitized.length() > 1500 ? sanitized.substring(0, 1500) : sanitized;
    }
}
