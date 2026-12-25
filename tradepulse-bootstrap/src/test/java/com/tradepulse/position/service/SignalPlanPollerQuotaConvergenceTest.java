package com.tradepulse.position.service;

import static org.assertj.core.api.Assertions.assertThat;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.patch;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.put;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.status;

import java.math.BigDecimal;
import java.math.RoundingMode;
import java.net.URI;
import java.net.URLEncoder;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.nio.file.Paths;
import java.sql.DatabaseMetaData;
import java.time.Instant;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.UUID;
import java.util.concurrent.TimeUnit;

import org.junit.jupiter.api.AfterAll;
import org.junit.jupiter.api.Assumptions;
import org.junit.jupiter.api.BeforeAll;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.TestInstance;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.boot.webmvc.test.autoconfigure.AutoConfigureMockMvc;
import org.springframework.core.env.Environment;
import org.springframework.http.HttpHeaders;
import org.springframework.http.MediaType;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.test.web.servlet.MockMvc;
import org.springframework.transaction.support.TransactionTemplate;

import com.tradepulse.auth.domain.User;
import com.tradepulse.auth.domain.UserRole;
import com.tradepulse.auth.domain.UserStatus;
import com.tradepulse.auth.repo.UserRepository;
import com.tradepulse.auth.security.AuthUserPrincipal;
import com.tradepulse.auth.security.JwtService;
import com.tradepulse.book.repo.BookRepository;
import com.tradepulse.exchange.domain.Connection;
import com.tradepulse.exchange.repo.ConnectionRepository;
import com.tradepulse.marketdata.domain.AssetClass;
import com.tradepulse.marketdata.domain.Candle;
import com.tradepulse.marketdata.domain.Instrument;
import com.tradepulse.marketdata.domain.InstrumentTradingFilter;
import com.tradepulse.marketdata.repo.CandleRepository;
import com.tradepulse.marketdata.repo.InstrumentRepository;
import com.tradepulse.marketdata.repo.InstrumentTradingFilterRepository;
import com.tradepulse.paper.domain.Account;
import com.tradepulse.paper.domain.Order;
import com.tradepulse.paper.domain.Position;
import com.tradepulse.paper.repo.AccountRepository;
import com.tradepulse.paper.repo.OrderRepository;
import com.tradepulse.paper.repo.PositionRepository;
import com.tradepulse.position.domain.AllocationConfig;
import com.tradepulse.position.domain.ExecutionMode;
import com.tradepulse.position.domain.ExecutionTaskCursor;
import com.tradepulse.position.domain.PositionAllocation;
import com.tradepulse.position.domain.PositionPlan;
import com.tradepulse.position.domain.RiskTier;
import com.tradepulse.position.domain.ShadowOrder;
import com.tradepulse.position.domain.StrategyAllocation;
import com.tradepulse.position.repo.ExecutionModeRepository;
import com.tradepulse.position.repo.ExecutionTaskCursorRepository;
import com.tradepulse.position.repo.PositionAllocationRepository;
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
import com.tradepulse.trade.domain.TradeTaskLog;
import com.tradepulse.trade.dto.request.CreateTradeTaskRequest;
import com.tradepulse.trade.dto.request.EnableTradeTaskRequest;
import com.tradepulse.trade.dto.response.EnableTradeTaskResponse;
import com.tradepulse.trade.repo.TradeTaskLogRepository;
import com.tradepulse.trade.repo.TradeTaskRepository;
import com.tradepulse.trade.service.TradeTaskService;

import jakarta.persistence.EntityManager;
import tools.jackson.databind.json.JsonMapper;

/**
 * R35-1 / F-98：PAPER 渠道信号计划在计划阶段按「有效单笔最大名义」收敛。
 *
 * <p>有效单笔最大名义 = min(层级剩余额度, 交易 maxNotionalPerOrder, 订阅 maxNotional)；
 * 层级额度的权益 / 已用名义口径与自动执行预检 OrderRiskEvaluator → AllocationCalculator.checkOpen
 * 一致（绑定资金桶时 equity=allocatedAmount、used=usedNotionalByAllocation）。收敛只缩小不放大，
 * 计划内校验基于收敛后的数量；收敛事实写入 plan.computed.convergence、executionNote 与
 * trade_task_logs；无法构成最小仓位时在计划阶段拒绝并给出可操作原因。
 *
 * <p>真实 Testcontainers PostgreSQL；成交断言沿用 TradeTaskLegacyPlanOpeningApiTest r12b2
 * 调真实 Python 执行引擎的方式（不手写成交落库）。REAL 渠道由独立用例钉住走既有准入。
 */
@SpringBootTest
@AutoConfigureMockMvc
@TestInstance(TestInstance.Lifecycle.PER_CLASS)
class SignalPlanPollerQuotaConvergenceTest {

    private static final String CLASS_EMAIL = "signal-plan-quota-convergence@test.local";
    private static final BigDecimal ACCOUNT_CASH = new BigDecimal("10000");
    private static final BigDecimal AMOUNT = new BigDecimal("1000");
    private static final BigDecimal SHARED_AMOUNT = new BigDecimal("5000");
    private static final BigDecimal LAYER_CAP = new BigDecimal("240.00");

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
    private StrategyAllocationRepository allocationRepository;

    @Autowired
    private ConnectionRepository connectionRepository;

    @Autowired
    private ExecutionModeRepository executionModeRepository;

    @Autowired
    private PositionAllocationRepository positionAllocationRepository;

    @Autowired
    private InstrumentTradingFilterRepository tradingFilterRepository;

    @Autowired
    private TransactionTemplate transactionTemplate;

    @Autowired
    private JdbcTemplate jdbcTemplate;

    @Autowired
    private Environment environment;

    @Autowired
    private EntityManager entityManager;

    @Autowired
    private JsonMapper jsonMapper;

    @Autowired
    private MockMvc mockMvc;

    @Autowired
    private JwtService jwtService;

    @Autowired
    private ExecutionModeService executionModeService;

    // ------------------------------------------------------------------
    // 1) 5m ATR 窄止损 → 收敛到层级额度 240，FILLED，持仓名义 ≤ 层级额度，现金/保证金一致

    @Test
    void fiveMinuteAtrSignalConvergesToLayerQuotaAndFills() throws Exception {
        Path python = requirePython();
        Instant now = Instant.now();
        Instant barTime = now.minusSeconds(300 + 60);
        TaskFixture fixture = createAndEnableTask("Q5", "5m", "AUTO", null, null, null,
                barTime, 100, 100.5, 99.5, 20);
        Signal signal = newSignal(fixture, "BUY", barTime, Map.of());

        poller.pollOnce();

        List<PositionPlan> plans = plansOfSignal(signal.getId());
        assertThat(plans).as("5m ATR 窄止损信号应生成一份计划").hasSize(1);
        PositionPlan plan = plans.get(0);
        assertThat(plan.getStatus()).isEqualTo(PositionPlan.Status.EXECUTED.name());
        assertThat(plan.getOrderPublicId()).isNotNull();

        assertConverged(plan, fixture.task().getId(), "LAYER_CAP", LAYER_CAP,
                "SATELLITE", "240.00", "800.00", "240.00");

        Order order = orderRepository.findByPublicId(plan.getOrderPublicId()).orElseThrow();
        assertThat(order.getStatus()).isEqualTo("NEW");
        assertThat(order.isAutoExecuted()).isTrue();
        runPythonFill(python, order);
        Order filled = orderRepository.findByPublicId(order.getPublicId()).orElseThrow();
        assertThat(filled.getStatus()).isEqualTo("FILLED");

        List<Position> positions = positionsOfTask(fixture);
        assertThat(positions).hasSize(1);
        Position position = positions.get(0);
        assertThat(position.getQuantity()).isEqualByComparingTo("2.4");
        BigDecimal notional = position.getQuantity().multiply(position.getAvgPrice());
        assertThat(notional).as("持仓名义不得超过卫星层额度").isLessThanOrEqualTo(LAYER_CAP);
        assertFilledCashAndMarginConsistent(fixture, filled);
    }

    // ------------------------------------------------------------------
    // 2) 30m（INTRADAY 风险 2%）同样收敛并成交

    @Test
    void thirtyMinuteAtrSignalConvergesToLayerQuotaAndFills() throws Exception {
        Path python = requirePython();
        Instant now = Instant.now();
        Instant barTime = now.minusSeconds(1800 + 60);
        TaskFixture fixture = createDirectPaperTask("Q30", "30m", barTime, 100, 100.5, 99.5, 20);
        Signal signal = newSignal(fixture, "BUY", barTime, Map.of());

        poller.pollOnce();

        List<PositionPlan> plans = plansOfSignal(signal.getId());
        assertThat(plans).as("30m ATR 窄止损信号应生成一份计划").hasSize(1);
        PositionPlan plan = plans.get(0);
        assertThat(plan.getStatus()).isEqualTo(PositionPlan.Status.EXECUTED.name());
        // INTRADAY 风险 2% → 风险预算 20；ATR 1.0 × (1.0+1.5)/2 = 1.25 止损距离；
        // 收敛前经 PositionSizer 保证金上限收敛到名义 800.00（数量 8），再按层级额度 240.00 收敛
        assertConverged(plan, fixture.task().getId(), "LAYER_CAP", LAYER_CAP,
                "SATELLITE", "240.00", "800.00", "240.00");
        Map<?, ?> computed = jsonMap(plan.getComputed());
        assertThat(new BigDecimal(String.valueOf(computed.get("riskBudget"))))
                .as("收敛后风险预算按有效名义上限重算：2.4 × 1.25 = 3.00")
                .isEqualByComparingTo("3.00");

        Order order = orderRepository.findByPublicId(plan.getOrderPublicId()).orElseThrow();
        runPythonFill(python, order);
        Order filled = orderRepository.findByPublicId(order.getPublicId()).orElseThrow();
        assertThat(filled.getStatus()).isEqualTo("FILLED");
        List<Position> positions = positionsOfTask(fixture);
        assertThat(positions).hasSize(1);
        BigDecimal notional = positions.get(0).getQuantity().multiply(positions.get(0).getAvgPrice());
        assertThat(notional).isLessThanOrEqualTo(LAYER_CAP);
        assertFilledCashAndMarginConsistent(fixture, filled);
    }

    // ------------------------------------------------------------------
    // 3) 交易 maxNotionalPerOrder=200 + 最小信号 → 计划名义 ≤200 且 FILLED

    @Test
    void tradeMaxNotionalPerOrderConvergesPlanAndFills() throws Exception {
        Path python = requirePython();
        Instant now = Instant.now();
        Instant barTime = now.minusSeconds(300 + 60);
        TaskFixture fixture = createAndEnableTask("QMN", "5m", "AUTO", null, "200", null,
                barTime, 100, 100.5, 99.5, 20);
        Signal signal = newSignal(fixture, "BUY", barTime, Map.of());

        poller.pollOnce();

        List<PositionPlan> plans = plansOfSignal(signal.getId());
        assertThat(plans).hasSize(1);
        PositionPlan plan = plans.get(0);
        assertThat(plan.getStatus()).isEqualTo(PositionPlan.Status.EXECUTED.name());
        assertConverged(plan, fixture.task().getId(), "MAX_NOTIONAL_PER_ORDER",
                new BigDecimal("200.00"), "SATELLITE", "200.00", "800.00", "200.00");
        Map<?, ?> computed = jsonMap(plan.getComputed());
        assertThat(new BigDecimal(String.valueOf(computed.get("notional"))))
                .isLessThanOrEqualTo(new BigDecimal("200.00"));

        Order order = orderRepository.findByPublicId(plan.getOrderPublicId()).orElseThrow();
        runPythonFill(python, order);
        Order filled = orderRepository.findByPublicId(order.getPublicId()).orElseThrow();
        assertThat(filled.getStatus()).isEqualTo("FILLED");
        assertFilledCashAndMarginConsistent(fixture, filled);
    }

    // ------------------------------------------------------------------
    // 4) 既有行为不回归：riskPct=0.3 + 最小信号 → 风险预算 3.0、名义 72.00、FILLED、不触发收敛

    @Test
    void riskPctPointThreeKeepsLegacySizingAndFills() throws Exception {
        Path python = requirePython();
        Instant now = Instant.now();
        Instant barTime = now.minusSeconds(300 + 60);
        TaskFixture fixture = createAndEnableTask("QRP", "5m", "AUTO", "0.3", null, null,
                barTime, 3060, 3145, 2975, 20);
        Signal signal = newSignal(fixture, "BUY", barTime, Map.of());

        poller.pollOnce();

        List<PositionPlan> plans = plansOfSignal(signal.getId());
        assertThat(plans).hasSize(1);
        PositionPlan plan = plans.get(0);
        assertThat(plan.getStatus()).isEqualTo(PositionPlan.Status.EXECUTED.name());
        Map<?, ?> computed = jsonMap(plan.getComputed());
        assertThat(new BigDecimal(String.valueOf(computed.get("riskBudget"))))
                .isEqualByComparingTo("3.00");
        assertThat(new BigDecimal(String.valueOf(computed.get("notional"))))
                .isEqualByComparingTo("72.00");
        assertThat(new BigDecimal(String.valueOf(computed.get("qty"))))
                .isEqualByComparingTo("0.02352941");
        assertThat(computed.get("convergence"))
                .as("未超出有效单笔最大名义时不应记录收敛").isNull();

        Order order = orderRepository.findByPublicId(plan.getOrderPublicId()).orElseThrow();
        runPythonFill(python, order);
        Order filled = orderRepository.findByPublicId(order.getPublicId()).orElseThrow();
        assertThat(filled.getStatus()).isEqualTo("FILLED");
        assertFilledCashAndMarginConsistent(fixture, filled);
    }

    // ------------------------------------------------------------------
    // 5) 负向：额度不足以构成最小仓位 → 计划阶段拒绝，原因含上限与可操作建议

    @Test
    void quotaTooSmallForMinPositionRejectsWithActionableReason() {
        Instant now = Instant.now();
        Instant barTime = now.minusSeconds(300 + 60);
        TaskFixture fixture = createAndEnableTask("QNEG", "5m", "AUTO", null, null, null,
                barTime, 100, 100.5, 99.5, 20);
        // 卫星层缩到 5%：额度 = 1000 × 0.8 × 5% = 40；规则行最小数量 1（100 名义）
        PositionAllocation allocation = positionAllocationRepository
                .findByAccountId(fixture.account().getId())
                .orElseGet(() -> PositionAllocation.defaults(
                        fixture.account().getId(),
                        new AllocationConfig(new BigDecimal("60"), new BigDecimal("30"),
                                new BigDecimal("10"), 2, RiskTier.MEDIUM)));
        allocation.apply(new AllocationConfig(
                new BigDecimal("55"), new BigDecimal("5"), new BigDecimal("40"),
                2, RiskTier.MEDIUM));
        positionAllocationRepository.save(allocation);
        tradingFilterRepository.save(new InstrumentTradingFilter(
                fixture.instrumentId(), new BigDecimal("1"), new BigDecimal("0.0001"),
                new BigDecimal("10"), "R35_TEST", Instant.now()));
        Signal signal = newSignal(fixture, "BUY", barTime, Map.of());

        poller.pollOnce();

        assertThat(plansOfSignal(signal.getId())).isEmpty();
        assertThat(ordersOfTask(fixture)).isEmpty();
        List<ShadowOrder> shadows = shadowsOfSignal(signal.getId());
        assertThat(shadows).hasSize(1);
        ShadowOrder shadow = shadows.get(0);
        assertThat(shadow.getReason()).isEqualTo(ShadowOrder.Reason.PLAN_REJECTED.name());
        assertThat(shadow.getReasonDetail())
                .as("拒绝原因必须写明额度上限、本单名义与可行调整")
                .contains("上限", "40.00", "LAYER_CAP", "800.00", "MIN_QTY",
                        "riskPct", "更宽止损");
    }

    // ------------------------------------------------------------------
    // 6) maxAutoOrdersPerDay 每日自动执行上限不被放宽

    @Test
    void maxAutoOrdersPerDayStillLimitsAutoExecution() {
        Instant now = Instant.now();
        Instant barTime = now.minusSeconds(300 + 60);
        Long userId = seedUserId();
        AuthUserPrincipal principal = principalOf(userId);
        Account account = newAccount(userId, "PAPER");
        // 显式 5% 止损：名义 200 < 卫星层额度 240，无收敛也能成交；两笔都挂在同一账户
        TaskFixture first = createAndEnableOnAccount(account, principal, "QDAY1", "5m", "AUTO",
                null, null, null, barTime, 100, 100.5, 99.5, 1);
        TaskFixture second = createAndEnableOnAccount(account, principal, "QDAY2", "5m", "AUTO",
                null, null, 1, barTime, 100, 100.5, 99.5, 1);

        Signal firstSignal = newSignal(first, "BUY", barTime,
                Map.of("stop", "95", "target", "115"));
        poller.pollOnce();
        List<PositionPlan> firstPlans = plansOfSignal(firstSignal.getId());
        assertThat(firstPlans).hasSize(1);
        assertThat(firstPlans.get(0).getStatus()).isEqualTo(PositionPlan.Status.EXECUTED.name());
        assertThat(ordersOfTask(first)).hasSize(1);

        Signal secondSignal = newSignal(second, "BUY", barTime,
                Map.of("stop", "95", "target", "115"));
        poller.pollOnce();
        List<PositionPlan> secondPlans = plansOfSignal(secondSignal.getId());
        assertThat(secondPlans).hasSize(1);
        PositionPlan secondPlan = secondPlans.get(0);
        assertThat(secondPlan.getStatus()).isEqualTo(PositionPlan.Status.DRAFT.name());
        assertThat(secondPlan.getExecutionNote()).contains("当日自动执行笔数上限 1");
        assertThat(ordersOfTask(second)).isEmpty();
        List<ShadowOrder> shadows = shadowsOfSignal(secondSignal.getId());
        assertThat(shadows).hasSize(1);
        assertThat(shadows.get(0).getReason()).isEqualTo(ShadowOrder.Reason.AUTO_REJECTED.name());
    }

    // ------------------------------------------------------------------
    // 7) REAL 渠道保持现状：不适用收敛，仍整单走既有准入（失败只落 PLAN_REJECTED 影子）

    @Test
    void realChannelStillRejectedByAdmissionWithoutConvergence() {
        Instant now = Instant.now();
        Long userId = seedUserId();
        Account account = newAccount(userId, "LIVE");
        String instrumentId = ensureCryptoInstrument("QREAL");
        Instant barTime = now.minusSeconds(300 + 60);
        seedOhlcBar(instrumentId, "5m", barTime, 100, 100.5, 99.5, 100);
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
                UUID.randomUUID(), userId, "DEEPCOIN", "MAINNET", "r35-real-conn",
                "READ_TRADE", "ACTIVE", now, null, now));
        connection.setAccountId(account.getId());
        connection = connectionRepository.save(connection);
        TradeTask task = TradeTask.of(
                UUID.randomUUID(), userId, "r35-real-" + UUID.randomUUID(),
                account.getId(), strategy.getId(), subscription.getId(), instrumentId, "5m",
                AMOUNT, TradeTask.MODE_AUTO, TradeTask.ORIGIN_MANUAL);
        task.setExecutionChannel(TradeTask.EXECUTION_CHANNEL_REAL);
        task.setExecutionConnectionId(connection.getId());
        task.setAllocationId(bucket.getId());
        task.setCreatedAt(now.minusSeconds(3600));
        task.setUpdatedAt(now.minusSeconds(3600));
        task = tradeTaskRepository.save(task);
        freshCursorAtHead();
        Signal signal = signalRepository.save(new Signal(
                strategy.getId(), null, subscription.getId(), instrumentId, "5m", "BUY",
                BigDecimal.ONE, barTime, Map.of("stop", "99", "target", "101"),
                "r35-real-test", Instant.now()));

        poller.pollOnce();

        assertThat(plansOfSignal(signal.getId())).isEmpty();
        assertThat(orderRepository.findByAccountIdOrderByCreatedAtDesc(account.getId())).isEmpty();
        List<ShadowOrder> shadows = shadowsOfSignal(signal.getId());
        assertThat(shadows).hasSize(1);
        assertThat(shadows.get(0).getReason()).isEqualTo(ShadowOrder.Reason.PLAN_REJECTED.name());
        assertThat(shadows.get(0).getReasonDetail()).startsWith("REAL_ADMISSION:");
    }

    // ------------------------------------------------------------------
    // R36-1 / F-103：权限半仓乘数（0.5）与订阅 maxNotional 顺序恢复——先订阅折算后乘乘数，只缩小不放大

    @Test
    void halfSizePermissionWithSubscriptionMaxNotionalNeverEnlargesPlan() throws Exception {
        Path python = requirePython();
        Instant barTime = Instant.now().minusSeconds(300 + 60);
        TaskFixture fixture = createAndEnableTask("R36QSUB", "5m", "AUTO", null, null, null,
                barTime, 100, 100.5, 99.5, 20);
        setSubscriptionMaxNotional(fixture, "200");
        Signal signal = newSignal(fixture, "BUY", barTime,
                halfSizePermissionPayload("98", "106"));

        poller.pollOnce();

        PositionPlan plan = singlePlanOfSignal(signal);
        assertThat(plan.getStatus()).isEqualTo(PositionPlan.Status.EXECUTED.name());
        Map<?, ?> computed = jsonMap(plan.getComputed());
        assertThat(decimal(computed.get("notional")))
                .as("半仓 × 订阅上限 200：基线口径 100.00，不得放大到 200.00")
                .isEqualByComparingTo("100.00");
        assertThat(decimal(computed.get("qty"))).isEqualByComparingTo("1");
        assertThat(computed.get("convergence"))
                .as("基线口径已满足订阅上限，不应再收敛放大").isNull();

        Order order = orderRepository.findByPublicId(plan.getOrderPublicId()).orElseThrow();
        runPythonFill(python, order);
        Order filled = orderRepository.findByPublicId(order.getPublicId()).orElseThrow();
        assertThat(filled.getStatus()).isEqualTo("FILLED");
        assertFilledCashAndMarginConsistent(fixture, filled);
    }

    @Test
    void halfSizePermissionWithLayerQuotaConvergesBelowBaselineAndFills() throws Exception {
        Path python = requirePython();
        Instant barTime = Instant.now().minusSeconds(300 + 60);
        TaskFixture fixture = createAndEnableTask("R36QLAY", "5m", "AUTO", null, null, null,
                barTime, 100, 100.5, 99.5, 20);
        Signal signal = newSignal(fixture, "BUY", barTime,
                halfSizePermissionPayload("98", "106"));

        poller.pollOnce();

        PositionPlan plan = singlePlanOfSignal(signal);
        assertThat(plan.getStatus()).isEqualTo(PositionPlan.Status.EXECUTED.name());
        Map<?, ?> computed = jsonMap(plan.getComputed());
        Map<?, ?> convergence = (Map<?, ?>) computed.get("convergence");
        assertThat(convergence).isNotNull();
        assertThat(String.valueOf(convergence.get("reason"))).contains("LAYER_CAP");
        assertThat(decimal(convergence.get("effectiveMaxNotional"))).isEqualByComparingTo("240.00");
        assertThat(decimal(computed.get("notional")))
                .as("收敛后名义 ≤ 层级额度 240 且 ≤ 半仓未收敛基线 250")
                .isLessThanOrEqualTo(new BigDecimal("240.00"))
                .isLessThanOrEqualTo(new BigDecimal("250.00"))
                .isEqualByComparingTo("240.00");

        Order order = orderRepository.findByPublicId(plan.getOrderPublicId()).orElseThrow();
        runPythonFill(python, order);
        Order filled = orderRepository.findByPublicId(order.getPublicId()).orElseThrow();
        assertThat(filled.getStatus()).isEqualTo("FILLED");
        assertFilledCashAndMarginConsistent(fixture, filled);
    }

    @Test
    void halfSizePermissionWithTradeMaxNotionalConvergesAndFills() throws Exception {
        Path python = requirePython();
        Instant barTime = Instant.now().minusSeconds(300 + 60);
        TaskFixture fixture = createAndEnableTask("R36QTAS", "5m", "AUTO", null, "200", null,
                barTime, 100, 100.5, 99.5, 20);
        Signal signal = newSignal(fixture, "BUY", barTime,
                halfSizePermissionPayload("98", "106"));

        poller.pollOnce();

        PositionPlan plan = singlePlanOfSignal(signal);
        assertThat(plan.getStatus()).isEqualTo(PositionPlan.Status.EXECUTED.name());
        Map<?, ?> computed = jsonMap(plan.getComputed());
        Map<?, ?> convergence = (Map<?, ?>) computed.get("convergence");
        assertThat(convergence).isNotNull();
        assertThat(String.valueOf(convergence.get("reason"))).contains("MAX_NOTIONAL_PER_ORDER");
        assertThat(decimal(convergence.get("effectiveMaxNotional"))).isEqualByComparingTo("200.00");
        assertThat(decimal(computed.get("notional")))
                .isLessThanOrEqualTo(new BigDecimal("200.00"))
                .isEqualByComparingTo("200.00");

        Order order = orderRepository.findByPublicId(plan.getOrderPublicId()).orElseThrow();
        runPythonFill(python, order);
        Order filled = orderRepository.findByPublicId(order.getPublicId()).orElseThrow();
        assertThat(filled.getStatus()).isEqualTo("FILLED");
        assertFilledCashAndMarginConsistent(fixture, filled);
    }

    // ------------------------------------------------------------------
    // R36-3 / F-105：计划侧与自动执行侧 maxNotionalPerOrder 生效来源统一

    @Test
    void sharedExecutionModeRowHigherThenLowerLimitConvergesBothTasksToRowLimitAndFills() throws Exception {
        Path python = requirePython();
        runSharedRowOrder(python, "R36SHR1", "15m", "500", "5m", "200",
                new BigDecimal("200.00"), new BigDecimal("200.00"));
    }

    @Test
    void sharedExecutionModeRowLowerThenHigherLimitConvergesBothTasksToEffectiveLimitsAndFills() throws Exception {
        Path python = requirePython();
        runSharedRowOrder(python, "R36SHR2", "5m", "200", "15m", "500",
                new BigDecimal("200.00"), new BigDecimal("500.00"));
    }

    private void runSharedRowOrder(Path python, String prefix,
            String firstInterval, String firstLimit, String secondInterval, String secondLimit,
            BigDecimal firstExpected, BigDecimal secondExpected) throws Exception {
        Long userId = seedUserId();
        Account account = newAccount(userId, "PAPER");
        String instrumentId = ensureCryptoInstrument(prefix);
        Instant firstBarTime = freshBarTime(firstInterval);
        Instant secondBarTime = freshBarTime(secondInterval);
        seedOhlcBar(instrumentId, firstInterval, firstBarTime, 100, 100.5, 99.5, 100);
        seedOhlcBar(instrumentId, secondInterval, secondBarTime, 100, 100.5, 99.5, 100);
        Strategy strategy = newStrategy(userId, instrumentId, firstInterval);
        TaskFixture first = createTaskOnSharedStrategy(account, strategy, instrumentId, firstInterval,
                firstLimit, null, SHARED_AMOUNT, firstBarTime);
        TaskFixture second = createTaskOnSharedStrategy(account, strategy, instrumentId, secondInterval,
                secondLimit, null, SHARED_AMOUNT, secondBarTime);
        assertThat(resolvedModeMax(first))
                .as("共享执行模式行（账户×策略×标的）由后开启交易覆盖")
                .isEqualByComparingTo(secondLimit);

        assertSharedTaskPlanAndFill(python, first, firstExpected, firstLimit, secondLimit);
        assertSharedTaskPlanAndFill(python, second, secondExpected, secondLimit, secondLimit);
    }

    private void assertSharedTaskPlanAndFill(Path python, TaskFixture fixture,
            BigDecimal expectedNotional, String taskLimit, String rowLimit) throws Exception {
        Signal signal = newSignal(fixture, "BUY", fixture.signalBarTime(),
                Map.of("stop", "95", "target", "115"));
        poller.pollOnce();
        PositionPlan plan = singlePlanOfSignal(signal);
        assertThat(plan.getStatus())
                .as("共享行 %s / 任务 %s 的计划应自动成交而非被 AUTO_LIMITED 拒绝：%s",
                        rowLimit, taskLimit, plan.getExecutionNote())
                .isEqualTo(PositionPlan.Status.EXECUTED.name());
        Map<?, ?> computed = jsonMap(plan.getComputed());
        assertThat(decimal(computed.get("notional")))
                .isLessThanOrEqualTo(expectedNotional)
                .isEqualByComparingTo(expectedNotional);
        Map<?, ?> convergence = (Map<?, ?>) computed.get("convergence");
        assertThat(convergence).isNotNull();
        assertThat(decimal(convergence.get("effectiveMaxNotional"))).isEqualByComparingTo(expectedNotional);
        Order order = orderRepository.findByPublicId(plan.getOrderPublicId()).orElseThrow();
        assertThat(order.getStatus()).isEqualTo("NEW");
        runPythonFill(python, order);
        assertThat(orderRepository.findByPublicId(order.getPublicId()).orElseThrow().getStatus())
                .isEqualTo("FILLED");
        assertThat(positionsOfTask(fixture)).hasSize(1);
    }

    @Test
    void executionModeApiLoweredLimitDrivesPlanConvergenceAndFills() throws Exception {
        Path python = requirePython();
        Instant barTime = Instant.now().minusSeconds(300 + 60);
        TaskFixture fixture = createEnabledTaskWithAmount("R36API1", "5m", "AUTO", null, "500", null,
                SHARED_AMOUNT, barTime, 100, 100.5, 99.5, 20);

        putExecutionMode(fixture, "AUTO_LIMITED", "200", 3);
        assertThat(resolvedModeMax(fixture)).isEqualByComparingTo("200");

        Signal signal = newSignal(fixture, "BUY", barTime, Map.of("stop", "95", "target", "115"));
        poller.pollOnce();

        PositionPlan plan = singlePlanOfSignal(signal);
        assertThat(plan.getStatus()).isEqualTo(PositionPlan.Status.EXECUTED.name());
        Map<?, ?> computed = jsonMap(plan.getComputed());
        assertThat(decimal(computed.get("notional")))
                .isLessThanOrEqualTo(new BigDecimal("200.00"))
                .isEqualByComparingTo("200.00");
        Map<?, ?> convergence = (Map<?, ?>) computed.get("convergence");
        assertThat(convergence).isNotNull();
        assertThat(String.valueOf(convergence.get("reason"))).contains("MAX_NOTIONAL_PER_ORDER");
        assertThat(decimal(convergence.get("tradeMaxNotionalPerOrder"))).isEqualByComparingTo("500.00");
        assertThat(decimal(convergence.get("executionModeMaxNotionalPerOrder")))
                .isEqualByComparingTo("200.00");

        Order order = orderRepository.findByPublicId(plan.getOrderPublicId()).orElseThrow();
        runPythonFill(python, order);
        Order filled = orderRepository.findByPublicId(order.getPublicId()).orElseThrow();
        assertThat(filled.getStatus()).isEqualTo("FILLED");
        assertFilledCashAndMarginConsistent(fixture, filled);
    }

    @Test
    void executionModeApiExplicitNullClearsMaxNotionalAndPlanMatchesExecution() throws Exception {
        Path python = requirePython();
        Instant barTime = Instant.now().minusSeconds(300 + 60);
        TaskFixture fixture = createEnabledTaskWithAmount("R36API2", "5m", "AUTO", null, null, 3,
                SHARED_AMOUNT, barTime, 100, 100.5, 99.5, 20);
        putExecutionMode(fixture, "AUTO_LIMITED", "200", 3);
        assertThat(resolvedModeMax(fixture)).isEqualByComparingTo("200");

        Map<String, Object> clearBody = executionModeBody(fixture, "AUTO_LIMITED", 3);
        clearBody.put("maxNotionalPerOrder", null);
        mockMvc.perform(put("/api/v1/execution-modes")
                        .header(HttpHeaders.AUTHORIZATION, authToken())
                        .contentType(MediaType.APPLICATION_JSON)
                        .content(jsonMapper.writeValueAsString(clearBody)))
                .andExpect(status().isOk());
        assertThat(resolvedModeMax(fixture)).as("显式 null 应清空共享执行模式行旧上限").isNull();

        Signal signal = newSignal(fixture, "BUY", barTime, Map.of("stop", "95", "target", "115"));
        poller.pollOnce();

        PositionPlan plan = singlePlanOfSignal(signal);
        assertThat(plan.getStatus()).isEqualTo(PositionPlan.Status.EXECUTED.name());
        Map<?, ?> computed = jsonMap(plan.getComputed());
        assertThat(decimal(computed.get("notional")))
                .as("清空后计划按 1000.00 成交，不再被旧 200 残留限制")
                .isEqualByComparingTo("1000.00");
        assertThat(computed.get("convergence")).isNull();

        Order order = orderRepository.findByPublicId(plan.getOrderPublicId()).orElseThrow();
        runPythonFill(python, order);
        Order filled = orderRepository.findByPublicId(order.getPublicId()).orElseThrow();
        assertThat(filled.getStatus()).isEqualTo("FILLED");
        assertFilledCashAndMarginConsistent(fixture, filled);
    }

    @Test
    void clearingTradeTaskMaxNotionalClearsSharedModeRowAndFills() throws Exception {
        Path python = requirePython();
        Instant barTime = Instant.now().minusSeconds(300 + 60);
        TaskFixture fixture = createEnabledTaskWithAmount("R36TCLR", "5m", "AUTO", null, "500", 3,
                SHARED_AMOUNT, barTime, 100, 100.5, 99.5, 20);
        assertThat(resolvedModeMax(fixture)).isEqualByComparingTo("500");

        patchTradeTaskMaxNotional(fixture, "300");
        assertThat(resolvedModeMax(fixture)).as("修改任务上限应同步共享行").isEqualByComparingTo("300");

        patchTradeTaskMaxNotional(fixture, null);
        assertThat(resolvedModeMax(fixture)).as("清空任务上限应清除共享行残留值").isNull();

        Signal signal = newSignal(fixture, "BUY", barTime, Map.of("stop", "95", "target", "115"));
        poller.pollOnce();

        PositionPlan plan = singlePlanOfSignal(signal);
        assertThat(plan.getStatus()).isEqualTo(PositionPlan.Status.EXECUTED.name());
        Map<?, ?> computed = jsonMap(plan.getComputed());
        assertThat(decimal(computed.get("notional"))).isEqualByComparingTo("1000.00");
        assertThat(computed.get("convergence")).isNull();

        Order order = orderRepository.findByPublicId(plan.getOrderPublicId()).orElseThrow();
        runPythonFill(python, order);
        Order filled = orderRepository.findByPublicId(order.getPublicId()).orElseThrow();
        assertThat(filled.getStatus()).isEqualTo("FILLED");
        assertFilledCashAndMarginConsistent(fixture, filled);
    }

    // ------------------------------------------------------------------
    // 断言辅助

    private PositionPlan singlePlanOfSignal(Signal signal) {
        List<PositionPlan> plans = plansOfSignal(signal.getId());
        assertThat(plans).as("信号 #%s 应生成一份计划", signal.getId()).hasSize(1);
        return plans.get(0);
    }

    private BigDecimal resolvedModeMax(TaskFixture fixture) {
        return executionModeService.resolve(fixture.account().getId(), fixture.strategy().getId(),
                fixture.instrumentId()).getMaxNotionalPerOrder();
    }

    private String authToken() {
        User user = userRepository.findByEmailIgnoreCase(CLASS_EMAIL).orElseThrow();
        return "Bearer " + jwtService.createAccessToken(
                user.getPublicId(), user.getEmail(), user.getRole().name(), user.getTokenVersion());
    }

    private Map<String, Object> executionModeBody(
            TaskFixture fixture, String mode, Integer maxAutoOrdersPerDay) {
        Map<String, Object> body = new LinkedHashMap<>();
        body.put("accountPublicId", fixture.account().getPublicId().toString());
        body.put("strategyId", fixture.strategy().getId());
        body.put("instrumentId", fixture.instrumentId());
        body.put("mode", mode);
        if (maxAutoOrdersPerDay != null) {
            body.put("maxAutoOrdersPerDay", maxAutoOrdersPerDay);
        }
        body.put("acknowledgedRisk", true);
        return body;
    }

    private void putExecutionMode(TaskFixture fixture, String mode, String maxNotional,
            Integer maxAutoOrdersPerDay) throws Exception {
        Map<String, Object> body = executionModeBody(fixture, mode, maxAutoOrdersPerDay);
        body.put("maxNotionalPerOrder", maxNotional);
        mockMvc.perform(put("/api/v1/execution-modes")
                        .header(HttpHeaders.AUTHORIZATION, authToken())
                        .contentType(MediaType.APPLICATION_JSON)
                        .content(jsonMapper.writeValueAsString(body)))
                .andExpect(status().isOk());
    }

    private void patchTradeTaskMaxNotional(TaskFixture fixture, String maxNotional) throws Exception {
        Map<String, Object> body = new LinkedHashMap<>();
        body.put("maxNotionalPerOrder", maxNotional);
        mockMvc.perform(patch("/api/v1/trade-tasks/" + fixture.task().getPublicId())
                        .header(HttpHeaders.AUTHORIZATION, authToken())
                        .contentType(MediaType.APPLICATION_JSON)
                        .content(jsonMapper.writeValueAsString(body)))
                .andExpect(status().isOk());
    }

    private void setSubscriptionMaxNotional(TaskFixture fixture, String maxNotional) {
        StrategySubscription subscription = subscriptionRepository
                .findById(fixture.task().getSubscriptionId()).orElseThrow();
        Map<String, Object> execution = new LinkedHashMap<>();
        if (subscription.getExecutionJson() != null) {
            execution.putAll(subscription.getExecutionJson());
        }
        execution.put("maxNotional", maxNotional);
        subscription.setExecutionJson(execution);
        subscription.setUpdatedAt(Instant.now());
        subscriptionRepository.save(subscription);
    }

    private static Map<String, Object> halfSizePermissionPayload(String stop, String target) {
        Map<String, Object> payload = new LinkedHashMap<>();
        payload.put("stop", stop);
        payload.put("target", target);
        Map<String, Object> permission = new LinkedHashMap<>();
        permission.put("state", "BOTH_REDUCED");
        permission.put("allowLong", true);
        permission.put("allowShort", true);
        permission.put("sizeMultiplier", "0.5");
        permission.put("reason", "区间半仓");
        payload.put("permission", permission);
        return payload;
    }

    private static Instant freshBarTime(String interval) {
        int seconds = switch (interval) {
            case "15m" -> 900;
            case "30m" -> 1800;
            default -> 300;
        };
        return Instant.now().minusSeconds(seconds + 60L);
    }

    private TaskFixture createEnabledTaskWithAmount(
            String prefix, String interval, String executionMode, String riskPct,
            String maxNotionalPerOrder, Integer maxAutoOrdersPerDay, BigDecimal amount,
            Instant barTime, double close, double high, double low, int historyBars) {
        Long userId = seedUserId();
        Account account = newAccount(userId, "PAPER");
        String instrumentId = ensureCryptoInstrument(prefix);
        int intervalSeconds = interval.equals("15m") ? 900 : interval.equals("30m") ? 1800 : 300;
        for (int i = 0; i < Math.max(historyBars, 1); i++) {
            Instant open = barTime.minusSeconds((long) intervalSeconds * (Math.max(historyBars, 1) - 1 - i));
            seedOhlcBar(instrumentId, interval, open, close, high, low, close);
        }
        Strategy strategy = newStrategy(userId, instrumentId, interval);
        AuthUserPrincipal principal = principalOf(userId);
        var view = tradeTaskService.create(principal, new CreateTradeTaskRequest(
                account.getPublicId().toString(), strategy.getPublicId().toString(),
                instrumentId, interval, amount.toPlainString(), executionMode,
                riskPct, maxNotionalPerOrder, maxAutoOrdersPerDay,
                "r36-" + prefix + "-" + UUID.randomUUID(), null, null, null, null, null));
        EnableTradeTaskResponse enabled = tradeTaskService.enable(
                principal, view.publicId().toString(), new EnableTradeTaskRequest(null));
        assertThat(enabled.ok()).as("交易开启应成功：%s", enabled.failures()).isTrue();
        TradeTask task = tradeTaskRepository.findByPublicId(view.publicId()).orElseThrow();
        backdateEnabledLog(task.getId(), Instant.now().minusSeconds(3600));
        return new TaskFixture(account, instrumentId, strategy, task, interval, barTime);
    }

    private TaskFixture createTaskOnSharedStrategy(
            Account account, Strategy strategy, String instrumentId, String interval,
            String maxNotionalPerOrder, Integer maxAutoOrdersPerDay, BigDecimal amount,
            Instant barTime) {
        AuthUserPrincipal principal = principalOf(account.getUserId());
        var view = tradeTaskService.create(principal, new CreateTradeTaskRequest(
                account.getPublicId().toString(), strategy.getPublicId().toString(),
                instrumentId, interval, amount.toPlainString(), "AUTO",
                null, maxNotionalPerOrder, maxAutoOrdersPerDay,
                "r36-shared-" + interval + "-" + UUID.randomUUID(), null, null, null, null, null));
        EnableTradeTaskResponse enabled = tradeTaskService.enable(
                principal, view.publicId().toString(), new EnableTradeTaskRequest(null));
        assertThat(enabled.ok()).as("交易开启应成功：%s", enabled.failures()).isTrue();
        TradeTask task = tradeTaskRepository.findByPublicId(view.publicId()).orElseThrow();
        backdateEnabledLog(task.getId(), Instant.now().minusSeconds(3600));
        return new TaskFixture(account, instrumentId, strategy, task, interval, barTime);
    }

    private void assertConverged(
            PositionPlan plan, Long taskId, String reasonPart, BigDecimal expectedMax,
            String... noteFragments) {
        Map<?, ?> computed = jsonMap(plan.getComputed());
        Object raw = computed.get("convergence");
        assertThat(raw).as("plan.computed 应包含 convergence 结构化收敛记录").isInstanceOf(Map.class);
        Map<?, ?> convergence = (Map<?, ?>) raw;
        assertThat(convergence.get("converged")).isEqualTo(Boolean.TRUE);
        assertThat(String.valueOf(convergence.get("reason"))).contains(reasonPart);
        assertThat(String.valueOf(convergence.get("layer"))).isEqualTo("SATELLITE");
        BigDecimal beforeQty = decimal(convergence.get("beforeQty"));
        BigDecimal afterQty = decimal(convergence.get("afterQty"));
        BigDecimal beforeNotional = decimal(convergence.get("beforeNotional"));
        BigDecimal afterNotional = decimal(convergence.get("afterNotional"));
        assertThat(beforeQty).isNotNull().isGreaterThan(afterQty);
        assertThat(beforeNotional).isNotNull().isGreaterThan(afterNotional);
        assertThat(afterNotional).isLessThanOrEqualTo(expectedMax);
        assertThat(decimal(convergence.get("effectiveMaxNotional"))).isEqualByComparingTo(expectedMax);
        assertThat(decimal(convergence.get("layerRemaining"))).isEqualByComparingTo(LAYER_CAP);

        assertThat(plan.getExecutionNote()).isNotNull();
        for (String fragment : noteFragments) {
            assertThat(plan.getExecutionNote()).contains(fragment);
        }
        List<TradeTaskLog> logs = tradeTaskLogRepository
                .findByTradeTaskIdOrderByCreatedAtDesc(taskId);
        assertThat(logs).anySatisfy(log -> {
            assertThat(log.getMessage()).contains("SATELLITE", "240");
            assertThat(log.getMessage()).contains("800.00");
        });
    }

    private void assertFilledCashAndMarginConsistent(TaskFixture fixture, Order filled) {
        assertThat(filled.getStatus()).isEqualTo("FILLED");
        assertThat(filled.getLeverage()).isNotNull().isGreaterThanOrEqualTo(1);
        BigDecimal expectedMargin = filled.getQuantity().multiply(filled.getPrice())
                .divide(BigDecimal.valueOf(filled.getLeverage()), 18, RoundingMode.DOWN);
        assertThat(filled.getMargin()).isNotNull();
        assertThat(filled.getMargin()).isEqualByComparingTo(expectedMargin);
        Account account = accountRepository.findById(fixture.account().getId()).orElseThrow();
        BigDecimal expectedCash = ACCOUNT_CASH.subtract(expectedMargin);
        assertThat(account.getCash()).isEqualByComparingTo(expectedCash);
        List<Position> positions = positionsOfTask(fixture);
        assertThat(positions).hasSize(1);
        assertThat(positions.get(0).getMargin()).isEqualByComparingTo(expectedMargin);
    }

    private Map<?, ?> jsonMap(String json) {
        return jsonMapper.readValue(json, Map.class);
    }

    private static BigDecimal decimal(Object raw) {
        if (raw == null) {
            return null;
        }
        return new BigDecimal(String.valueOf(raw).trim());
    }

    // ------------------------------------------------------------------
    // 夹具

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
                "$2a$10$signalplanquotaconvergencefixturehash00000000000000",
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

    private TaskFixture createAndEnableTask(
            String prefix, String interval, String executionMode, String riskPct,
            String maxNotionalPerOrder, Integer maxAutoOrdersPerDay,
            Instant barTime, double close, double high, double low, int historyBars) {
        Long userId = seedUserId();
        Account account = newAccount(userId, "PAPER");
        return createAndEnableOnAccount(account, principalOf(userId), prefix, interval, executionMode,
                riskPct, maxNotionalPerOrder, maxAutoOrdersPerDay, barTime, close, high, low, historyBars);
    }

    private TaskFixture createAndEnableOnAccount(
            Account account, AuthUserPrincipal principal, String prefix, String interval,
            String executionMode, String riskPct, String maxNotionalPerOrder,
            Integer maxAutoOrdersPerDay, Instant barTime, double close, double high, double low,
            int historyBars) {
        String instrumentId = ensureCryptoInstrument(prefix);
        int intervalSeconds = interval.equals("30m") ? 1800 : 300;
        for (int i = 0; i < Math.max(historyBars, 1); i++) {
            Instant open = barTime.minusSeconds((long) intervalSeconds * (Math.max(historyBars, 1) - 1 - i));
            seedOhlcBar(instrumentId, interval, open, close, high, low, close);
        }
        Strategy strategy = newStrategy(account.getUserId(), instrumentId, interval);
        var view = tradeTaskService.create(principal, new CreateTradeTaskRequest(
                account.getPublicId().toString(), strategy.getPublicId().toString(),
                instrumentId, interval, AMOUNT.toPlainString(), executionMode,
                riskPct, maxNotionalPerOrder, maxAutoOrdersPerDay,
                "r35-" + prefix + "-" + UUID.randomUUID(), null, null, null, null, null));
        EnableTradeTaskResponse enabled = tradeTaskService.enable(
                principal, view.publicId().toString(), new EnableTradeTaskRequest(null));
        assertThat(enabled.ok()).as("交易开启应成功：%s", enabled.failures()).isTrue();
        TradeTask task = tradeTaskRepository.findByPublicId(view.publicId()).orElseThrow();
        backdateEnabledLog(task.getId(), Instant.now().minusSeconds(3600));
        return new TaskFixture(account, instrumentId, strategy, task, interval, barTime);
    }

    /**
     * 直接落库的 PAPER / AUTO 交易（用于 30m 档：ExecutionConfigFactory 的 API 周期白名单不含 30m，
     * 但 periodForInterval 将 30m 归 INTRADAY；直接构造等价于 enable 后的订阅 / 资金桶 / 执行模式 / 交易）。
     */
    private TaskFixture createDirectPaperTask(
            String prefix, String interval, Instant barTime,
            double close, double high, double low, int historyBars) {
        Long userId = seedUserId();
        Account account = newAccount(userId, "PAPER");
        String instrumentId = ensureCryptoInstrument(prefix);
        int intervalSeconds = 1800;
        for (int i = 0; i < historyBars; i++) {
            Instant open = barTime.minusSeconds((long) intervalSeconds * (historyBars - 1 - i));
            seedOhlcBar(instrumentId, interval, open, close, high, low, close);
        }
        Strategy strategy = newStrategy(userId, instrumentId, interval);
        StrategyAllocation bucket = allocationRepository.save(StrategyAllocation.of(
                userId, account.getId(), strategy.getId(), AMOUNT, null));
        Map<String, Object> execution = new LinkedHashMap<>();
        execution.put("mode", "PAPER");
        execution.put("accountPublicId", account.getPublicId().toString());
        execution.put("allocationPublicId", bucket.getPublicId().toString());
        StrategySubscription subscription = subscriptionRepository.save(new StrategySubscription(
                UUID.randomUUID(), strategy.getId(), userId, instrumentId, interval,
                "ACTIVE", execution, Instant.now(), Instant.now()));
        TradeTask task = TradeTask.of(
                UUID.randomUUID(), userId, "r35-direct-" + prefix + "-" + UUID.randomUUID(),
                account.getId(), strategy.getId(), subscription.getId(), instrumentId, interval,
                AMOUNT, TradeTask.MODE_AUTO, TradeTask.ORIGIN_MANUAL);
        task.setAllocationId(bucket.getId());
        task.setEnabled(true);
        task.setCreatedAt(Instant.now().minusSeconds(3600));
        task.setUpdatedAt(Instant.now().minusSeconds(3600));
        task = tradeTaskRepository.save(task);
        ExecutionMode mode = ExecutionMode.of(account.getId(), null, null);
        mode.setMode(ExecutionMode.Mode.AUTO.name());
        mode.setAcknowledgedRisk(true);
        executionModeRepository.save(mode);
        return new TaskFixture(account, instrumentId, strategy, task, interval, barTime);
    }

    private void backdateEnabledLog(Long taskId, Instant at) {
        transactionTemplate.executeWithoutResult(status -> entityManager
                .createNativeQuery("update trade_task_logs set created_at = :t "
                        + "where trade_task_id = :id and event in ('ENABLED','RESUMED')")
                .setParameter("t", java.sql.Timestamp.from(at))
                .setParameter("id", taskId)
                .executeUpdate());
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
                barTime, payload, "r35-quota-test", Instant.now()));
    }

    private Account newAccount(Long userId, String mode) {
        Account account = new Account(
                UUID.randomUUID(), userId, mode, "CRYPTO", "USDT",
                ACCOUNT_CASH, "r35-quota-" + UUID.randomUUID(), Instant.now());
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
                "R35 额度收敛测试", prefix, "USDT", "SPOT", "ACTIVE", now, now));
        return instrumentId;
    }

    private Strategy newStrategy(Long userId, String instrumentId, String interval) {
        Strategy strategy = new Strategy(
                UUID.randomUUID(), userId, "r35-quota-" + UUID.randomUUID(), "CRYPTO",
                instrumentId, interval, "ACTIVE", 0, null, Instant.now(), Instant.now());
        strategy.setExecutionJson(ExecutionConfigFactory.defaultOff());
        return strategyRepository.save(strategy);
    }

    private void seedOhlcBar(String instrumentId, String interval, Instant openTime,
                             double open, double high, double low, double close) {
        candleRepository.save(new Candle(
                instrumentId, "BINANCE", interval, openTime,
                BigDecimal.valueOf(open), BigDecimal.valueOf(high),
                BigDecimal.valueOf(low), BigDecimal.valueOf(close),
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

    private List<Order> ordersOfTask(TaskFixture fixture) {
        return orderRepository.findByTradeTaskId(fixture.task().getId());
    }

    private List<Position> positionsOfTask(TaskFixture fixture) {
        return positionRepository.findByAccountIdOrderByInstrumentIdAsc(fixture.account().getId())
                .stream()
                .filter(p -> fixture.instrumentId().equals(p.getInstrumentId()))
                .filter(p -> fixture.task().getId().equals(p.getTradeTaskId()))
                .toList();
    }

    // ------------------------------------------------------------------
    // 真实 Python 执行引擎（与 TradeTaskLegacyPlanOpeningApiTest r12b2 同口径）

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
