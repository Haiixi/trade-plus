package com.tradepulse.trade;

import static org.assertj.core.api.Assertions.assertThat;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.get;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.patch;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.post;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.put;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.jsonPath;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.status;

import java.math.BigDecimal;
import java.math.RoundingMode;
import java.net.URI;
import java.net.URLEncoder;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.nio.file.Paths;
import java.sql.Connection;
import java.sql.DatabaseMetaData;
import java.sql.Timestamp;
import java.time.Instant;
import java.util.ArrayList;
import java.util.Comparator;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.UUID;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.ExecutionException;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import java.util.concurrent.Future;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.TimeoutException;
import java.util.concurrent.atomic.AtomicReference;

import org.junit.jupiter.api.AfterEach;
import org.junit.jupiter.api.Assumptions;
import org.junit.jupiter.api.Test;
import org.mockito.Mockito;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.boot.webmvc.test.autoconfigure.AutoConfigureMockMvc;
import org.springframework.core.env.Environment;
import org.springframework.data.domain.PageRequest;
import org.springframework.data.domain.Sort;
import org.springframework.http.HttpHeaders;
import org.springframework.http.MediaType;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.test.context.bean.override.mockito.MockitoSpyBean;
import org.springframework.test.web.servlet.MockMvc;
import org.springframework.test.web.servlet.MvcResult;

import com.tradepulse.auth.domain.User;
import com.tradepulse.auth.repo.UserRepository;
import com.tradepulse.execution.ExecutionBucketGate;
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
import com.tradepulse.position.domain.ExecutionTaskCursor;
import com.tradepulse.position.domain.PositionPlan;
import com.tradepulse.position.dto.request.CalculatePositionPlanRequest;
import com.tradepulse.position.dto.request.SavePlanRequest;
import com.tradepulse.position.domain.ShadowOrder;
import com.tradepulse.alert.repo.AlertEventRepository;
import com.tradepulse.position.repo.ShadowOrderRepository;
import com.tradepulse.position.dto.response.PlanViews;
import com.tradepulse.position.service.PositionPlanService;
import com.tradepulse.trade.service.TradeTaskLock;
import com.tradepulse.position.domain.StrategyAllocation;
import com.tradepulse.position.repo.ExecutionTaskCursorRepository;
import com.tradepulse.position.repo.PositionPlanRepository;
import com.tradepulse.position.repo.StrategyAllocationRepository;
import com.tradepulse.position.service.ExecutionModeService;
import com.tradepulse.position.service.SignalPlanPoller;
import com.tradepulse.strategy.domain.Signal;
import com.tradepulse.strategy.domain.Strategy;
import com.tradepulse.strategy.repo.SignalRepository;
import com.tradepulse.strategy.repo.StrategyRepository;
import com.tradepulse.subscription.domain.StrategySubscription;
import com.tradepulse.subscription.repo.StrategySubscriptionRepository;
import com.tradepulse.trade.domain.TradeTask;
import com.tradepulse.trade.domain.TradeTaskLog;
import com.tradepulse.trade.repo.TradeTaskLogRepository;
import com.tradepulse.trade.repo.TradeTaskRepository;
import com.tradepulse.trade.service.AccountMembershipLock;

import tools.jackson.databind.JsonNode;
import tools.jackson.databind.json.JsonMapper;

/**
 * 第 12 轮缺陷修复覆盖（R12-1 / F-10）：冻结前生成的存量信号计划没有 trade_task_id，只带
 * subscription_id；冻结事务导入的存量交易在解冻后仍暂停、恢复后也不得为旧信号开仓。
 *
 * <ul>
 *   <li>r12a：暂停中放行：计划停在 DRAFT，executionNote 写明交易已暂停（ACCOUNT_FROZEN），
 *       存在 AUTO_REJECTED 影子与「自动执行被拒」告警，账户订单 0；</li>
 *   <li>r12b：恢复后放行：旧计划按信号早于生效时间被拒；随后新鲜信号正常开一张自动单且复投幂等；</li>
 *   <li>r12b2：真实 Python 执行引擎成交恢复后的新鲜订单，复投后仍 1 单 1 成交，现金与持仓一致；</li>
 *   <li>r12c：人工执行路径：审批 → 预检 → 执行 409（暂停 / 恢复后信号早于生效时间），订单 0；</li>
 *   <li>r12d：补派发路径：计划已落库未派发，冻结+解冻后补派发记 MANUAL 影子与说明，不自动下单；
 *       恢复后再次轮询也不重复派发；</li>
 *   <li>r12e：计划生成与冻结交错：计划落库前冻结完成，e1 不恢复走预检拦截，e2 恢复后走守卫时效拦截；</li>
 *   <li>r12f：关闭 / 再次冻结的先后：关闭后旧计划拒于交易已关闭，再次冻结恢复后仍不得开仓；</li>
 *   <li>r12g：原行为保留：从未冻结的存量订阅（懒导入前后）照常开仓；独立手动计划、其他账户、
 *       已正确归因计划、订阅改绑到另一账户后不被跨账户认领；</li>
 *   <li>r12h：锁后刷新：守卫取交易行锁前另一线程完成恢复，放行后按最新 RESUMED 拦截旧计划。</li>
 * </ul>
 *
 * <p>真实 Spring MockMvc + Testcontainers；测试内只通过正式 API 与真实轮询器驱动。
 */
@SpringBootTest
@AutoConfigureMockMvc
class TradeTaskLegacyPlanOpeningApiTest {

    private static final String CURSOR_NAME = "signals_plan.last_id";
    private static final long AWAIT_SECONDS = 15;
    private static final long AWAIT_TIMEOUT_SECONDS = 15;
    private static final long PROBE_TIMEOUT_SECONDS = 30;
    private static final long MUST_STILL_WAIT_SECONDS = 1;

    @Autowired
    private MockMvc mockMvc;

    @Autowired
    private JsonMapper jsonMapper;

    @Autowired
    private JdbcTemplate jdbcTemplate;

    @Autowired
    private Environment environment;

    @Autowired
    private UserRepository userRepository;

    @Autowired
    private InstrumentRepository instrumentRepository;

    @Autowired
    private CandleRepository candleRepository;

    @Autowired
    private StrategyRepository strategyRepository;

    @Autowired
    private SignalRepository signalRepository;

    @Autowired
    private AccountRepository accountRepository;

    @Autowired
    private OrderRepository orderRepository;

    @Autowired
    private FillRepository fillRepository;

    @Autowired
    private PaperAuditRepository paperAuditRepository;

    @Autowired
    private PositionRepository positionRepository;

    @Autowired
    private StrategySubscriptionRepository subscriptionRepository;

    @Autowired
    private StrategyAllocationRepository allocationRepository;

    @Autowired
    private ExecutionModeService executionModeService;

    @Autowired
    private TradeTaskRepository tradeTaskRepository;

    @Autowired
    private TradeTaskLogRepository tradeTaskLogRepository;

    @Autowired
    private ExecutionTaskCursorRepository cursorRepository;

    @Autowired
    private PositionPlanRepository planRepository;

    @Autowired
    private SignalPlanPoller poller;

    @Autowired
    private ShadowOrderRepository shadowOrderRepository;

    @Autowired
    private AlertEventRepository alertEventRepository;

    @MockitoSpyBean
    private PositionPlanService planService;

    @MockitoSpyBean
    private AccountMembershipLock accountMembershipLock;

    @MockitoSpyBean
    private TradeTaskLock tradeTaskLock;

    @MockitoSpyBean
    private ExecutionBucketGate bucketGate;

    @AfterEach
    void resetSpies() {
        Mockito.reset(accountMembershipLock, tradeTaskLock, planService, bucketGate);
    }

    // ------------------------------------------------------------------
    // r12a：暂停中放行：冻结前生成的存量信号计划（无交易归因）不得开仓

    @Test
    void r12a_legacyPlanWhileSuspendedIsRejectedWithShadowAndAlert() throws Exception {
        UserContext ctx = newUser();
        String symbol = seedInstrument("R12A");
        String accountPublicId = createAccount(ctx.token(), "R12a暂停中放行", "10000");
        LegacyFixture legacy = setUpLegacySubscription(ctx, accountPublicId, symbol, "5m");
        Account account = accountByPublicId(accountPublicId);

        Signal signal = saveLegacySignal(legacy, symbol, Instant.now().minusSeconds(300));
        CountDownLatch ready = new CountDownLatch(1);
        CountDownLatch release = new CountDownLatch(1);
        latchBeforeAutoExecute(ready, release);
        ExecutorService polling = Executors.newSingleThreadExecutor();
        try {
            Future<?> pollFuture = polling.submit(() -> poller.pollOnce());
            assertThat(ready.await(AWAIT_TIMEOUT_SECONDS, TimeUnit.SECONDS))
                    .as("R12a 轮询线程应停在 autoExecute 前").isTrue();
            List<PositionPlan> created = plansBySignal(signal.getId());
            assertThat(created).hasSize(1);
            PositionPlan draft = created.get(0);
            assertThat(draft.getStatus()).isEqualTo("DRAFT");
            assertThat(draft.getSubscriptionId()).isEqualTo(legacy.subscriptionId());
            assertThat(draft.getTradeTaskId()).isNull();
            assertThat(ordersOfAccount(account.getId())).isEmpty();

            freezeAccount(ctx.token(), accountPublicId);
            unfreezeAccount(ctx.token(), accountPublicId);
            TradeTask imported = tradeTaskRepository.findBySubscriptionId(legacy.subscriptionId()).orElseThrow();
            assertThat(imported.getSuspendedReason()).isEqualTo(TradeTask.REASON_ACCOUNT_FROZEN);
            assertThat(eventsByIdAsc(imported.getId())).containsExactly("IMPORTED", "SUSPENDED");

            release.countDown();
            pollFuture.get(AWAIT_TIMEOUT_SECONDS, TimeUnit.SECONDS);

            PositionPlan after = planRepository.findById(draft.getId()).orElseThrow();
            ShadowOrder shadow = shadowOfSignal(signal.getId());
            assertThat(ordersOfAccount(account.getId())).isEmpty();
            assertThat(fillsOfAccount(account.getId())).isEmpty();
            assertThat(positionsOfAccount(account.getId())).isEmpty();
            assertThat(after.getStatus()).isEqualTo("DRAFT");
            assertThat(after.getExecutionNote()).contains("交易已暂停（原因 ACCOUNT_FROZEN）");
            assertThat(shadow.getReason()).isEqualTo("AUTO_REJECTED");
            assertThat(shadow.getReasonDetail()).contains("交易已暂停（原因 ACCOUNT_FROZEN）");
            assertThat(hasOrderRejectedAlert(ctx)).isTrue();
            assertThat(after.getTradeTaskId()).isNull();
        } finally {
            release.countDown();
            polling.shutdownNow();
        }
    }

    // ------------------------------------------------------------------
    // r12b：恢复后放行：旧计划按信号早于生效时间被拒；新鲜信号开一张自动单且复投幂等

    @Test
    void r12b_legacyPlanAfterResumeRejectedBySignalTimeThenFreshSignalOpensOne() throws Exception {
        UserContext ctx = newUser();
        String symbol = seedInstrument("R12B");
        String accountPublicId = createAccount(ctx.token(), "R12b恢复后放行", "10000");
        LegacyFixture legacy = setUpLegacySubscription(ctx, accountPublicId, symbol, "5m");
        Account account = accountByPublicId(accountPublicId);

        Signal signal = saveLegacySignal(legacy, symbol, Instant.now().minusSeconds(300));
        CountDownLatch ready = new CountDownLatch(1);
        CountDownLatch release = new CountDownLatch(1);
        latchBeforeAutoExecute(ready, release);
        ExecutorService polling = Executors.newSingleThreadExecutor();
        PositionPlan draft = null;
        TradeTask resumed = null;
        try {
            Future<?> pollFuture = polling.submit(() -> poller.pollOnce());
            assertThat(ready.await(AWAIT_TIMEOUT_SECONDS, TimeUnit.SECONDS)).isTrue();
            draft = plansBySignal(signal.getId()).get(0);
            assertThat(draft.getTradeTaskId()).isNull();

            freezeAccount(ctx.token(), accountPublicId);
            unfreezeAccount(ctx.token(), accountPublicId);
            MvcResult resume = resumeByReason(ctx.token(), accountPublicId);
            assertThat(resume.getResponse().getStatus()).isEqualTo(200);
            assertThat(body(resume).get("resumed").asInt()).isEqualTo(1);
            resumed = tradeTaskRepository.findBySubscriptionId(legacy.subscriptionId()).orElseThrow();
            assertThat(eventsByIdAsc(resumed.getId())).containsExactly("IMPORTED", "SUSPENDED", "RESUMED");

            release.countDown();
            pollFuture.get(AWAIT_TIMEOUT_SECONDS, TimeUnit.SECONDS);
        } finally {
            release.countDown();
            polling.shutdownNow();
        }
        PositionPlan oldAfter = planRepository.findById(draft.getId()).orElseThrow();
        assertThat(ordersOfAccount(account.getId())).isEmpty();
        assertThat(oldAfter.getExecutionNote()).contains("信号早于交易本次生效时间");
        assertThat(shadowOfSignal(signal.getId()).getReason()).isEqualTo("AUTO_REJECTED");

        backdateEnabledLogs(resumed.getId(), Instant.now().minusSeconds(150));
        Signal fresh = saveFreshSignal(resumed, 340);
        poller.pollOnce();
        List<Order> orders = ordersOfAccount(account.getId());
        assertThat(orders).hasSize(1);
        assertThat(orders.get(0).getTradeTaskId()).isEqualTo(resumed.getId());
        assertThat(orders.get(0).getStatus()).isEqualTo("NEW");

        poller.pollOnce();
        poller.pollOnce();
        resetCursorBefore(fresh.getId());
        poller.pollOnce();
        assertThat(ordersOfAccount(account.getId())).hasSize(1);
    }

    // ------------------------------------------------------------------
    // r12b2：恢复后的新鲜信号订单由真实 Python 执行引擎成交，复投仍 1 单 1 成交

    @Test
    void r12b2_freshOrderAfterResumeFillsByRealEngine() throws Exception {
        Path repoRoot = locateRepoRoot();
        Path python = locatePython(repoRoot);
        Assumptions.assumeTrue(python != null,
                "需要 runtime/python 执行引擎（PAPER_ENGINE_PYTHON 或仓库虚拟环境），不可用时跳过");

        UserContext ctx = newUser();
        String symbol = seedInstrument("R12B2");
        String accountPublicId = createAccount(ctx.token(), "R12b2引擎成交", "10000");
        LegacyFixture legacy = setUpLegacySubscription(ctx, accountPublicId, symbol, "5m");
        Account account = accountByPublicId(accountPublicId);

        freezeAccount(ctx.token(), accountPublicId);
        unfreezeAccount(ctx.token(), accountPublicId);
        MvcResult resume = resumeByReason(ctx.token(), accountPublicId);
        assertThat(resume.getResponse().getStatus()).isEqualTo(200);
        TradeTask resumed = tradeTaskRepository.findBySubscriptionId(legacy.subscriptionId()).orElseThrow();
        assertThat(resumed.getSuspendedReason()).isNull();

        backdateEnabledLogs(resumed.getId(), Instant.now().minusSeconds(150));
        Signal fresh = saveFreshSignal(resumed, 340);
        poller.pollOnce();
        List<Order> orders = ordersOfAccount(account.getId());
        assertThat(orders).hasSize(1);
        Order order = orders.get(0);
        assertThat(order.getStatus()).isEqualTo("NEW");
        assertThat(order.getTradeTaskId()).isEqualTo(resumed.getId());

        runPythonFill(repoRoot, python, order);
        Order filled = orderRepository.findByPublicId(order.getPublicId()).orElseThrow();
        assertThat(filled.getStatus()).isEqualTo("FILLED");
        assertThat(fillsOfAccount(account.getId())).hasSize(1);
        assertThat(positionsOfAccount(account.getId())).hasSize(1);
        int leverage = filled.getLeverage();
        BigDecimal expectedMargin = leverage == 1
                ? filled.getQuantity().multiply(filled.getPrice())
                : filled.getQuantity().multiply(filled.getPrice())
                        .divide(BigDecimal.valueOf(leverage), 18, RoundingMode.DOWN);
        assertThat(filled.getMargin()).isNotNull();
        assertThat(filled.getMargin()).isEqualByComparingTo(expectedMargin);
        BigDecimal expectedCash = new BigDecimal("10000").subtract(expectedMargin);
        assertThat(accountByPublicId(accountPublicId).getCash()).isEqualByComparingTo(expectedCash);

        resetCursorBefore(fresh.getId());
        poller.pollOnce();
        poller.pollOnce();
        assertThat(ordersOfAccount(account.getId())).hasSize(1);
        assertThat(fillsOfAccount(account.getId())).hasSize(1);
        assertThat(positionsOfAccount(account.getId())).hasSize(1);
        assertThat(accountByPublicId(accountPublicId).getCash()).isEqualByComparingTo(expectedCash);
    }

    // ------------------------------------------------------------------
    // r12c：人工执行路径：审批 → 预检 → 执行 409（暂停），显式恢复后仍 409（信号早于生效时间）

    @Test
    void r12c_manualExecutePathBlockedByPauseThenBySignalTime() throws Exception {
        UserContext ctx = newUser();
        String symbol = seedInstrument("R12C");
        String accountPublicId = createAccount(ctx.token(), "R12c人工执行", "10000");
        LegacyFixture legacy = setUpLegacySubscription(ctx, accountPublicId, symbol, "5m");
        Account account = accountByPublicId(accountPublicId);
        assertThat(putExecutionMode(ctx.token(), accountPublicId, "MANUAL").getResponse().getStatus())
                .isEqualTo(200);

        Signal signal = saveLegacySignal(legacy, symbol, Instant.now().minusSeconds(300));
        poller.pollOnce();
        PositionPlan plan = plansBySignal(signal.getId()).get(0);
        assertThat(plan.getStatus()).isEqualTo("DRAFT");
        assertThat(plan.getTradeTaskId()).isNull();
        ShadowOrder manualShadow = shadowOfSignal(signal.getId());
        assertThat(manualShadow.getReason()).isEqualTo("MANUAL");

        freezeAccount(ctx.token(), accountPublicId);
        unfreezeAccount(ctx.token(), accountPublicId);

        approve(ctx.token(), plan.getPublicId().toString());
        String token1 = precheckToken(
                ctx.token(), accountPublicId, symbol, planRepository.findById(plan.getId()).orElseThrow());
        MvcResult first = execute(ctx.token(), plan.getPublicId().toString(), token1);
        assertThat(first.getResponse().getStatus()).isEqualTo(409);
        assertThat(body(first).get("message").asString()).contains("交易已暂停（原因 ACCOUNT_FROZEN）");
        assertThat(ordersOfAccount(account.getId())).isEmpty();

        assertThat(resumeByReason(ctx.token(), accountPublicId).getResponse().getStatus()).isEqualTo(200);
        String token2 = precheckToken(
                ctx.token(), accountPublicId, symbol, planRepository.findById(plan.getId()).orElseThrow());
        MvcResult second = execute(ctx.token(), plan.getPublicId().toString(), token2);
        assertThat(second.getResponse().getStatus()).isEqualTo(409);
        assertThat(body(second).get("message").asString()).contains("信号早于交易本次生效时间");
        PositionPlan finalPlan = planRepository.findById(plan.getId()).orElseThrow();
        assertThat(finalPlan.getStatus()).isEqualTo("APPROVED");
        assertThat(finalPlan.getExecutionNote()).contains("信号早于交易本次生效时间");
        assertThat(ordersOfAccount(account.getId())).isEmpty();
        assertThat(fillsOfAccount(account.getId())).isEmpty();
    }

    // ------------------------------------------------------------------
    // r12d：补派发路径：计划已落库未派发，冻结+解冻后补派发记 MANUAL 影子；恢复后不重复派发

    @Test
    void r12d_pendingDispatchRejectsLegacyPlanAndDoesNotRepeatAfterResume() throws Exception {
        UserContext ctx = newUser();
        String symbol = seedInstrument("R12D");
        String accountPublicId = createAccount(ctx.token(), "R12d补派发", "10000");
        LegacyFixture legacy = setUpLegacySubscription(ctx, accountPublicId, symbol, "5m");
        Account account = accountByPublicId(accountPublicId);

        Instant open = Instant.now().minusSeconds(300);
        seedCandle(symbol, "5m", open, 100);
        Signal signal = signalRepository.save(new Signal(
                legacy.strategyId(), null, legacy.subscriptionId(), symbol, "5m",
                "BUY", BigDecimal.ONE, open, Map.of("stop", "93", "target", "121"),
                "r12", Instant.now()));

        CalculatePositionPlanRequest request = new CalculatePositionPlanRequest(
                accountPublicId, symbol, "10000", 2, "LONG", "PRICE", "100", "93",
                null, null, null, null, null, "121", "INTRADAY", "MEDIUM",
                null, null, null, null, null, null);
        PlanViews.Plan saved = planService.save(ctx.userId(),
                new SavePlanRequest(request, "r12 补派发计划"));
        PositionPlan plan = planRepository.findByPublicIdAndUserId(
                UUID.fromString(saved.publicId()), ctx.userId()).orElseThrow();
        plan.setOrigin(PositionPlan.Origin.SIGNAL.name());
        plan.setSignalId(signal.getId());
        plan.setSubscriptionId(legacy.subscriptionId());
        plan.setStrategyId(legacy.strategyId());
        plan.setAllocationId(legacy.allocationId());
        plan.setExecutionMode("PAPER");
        plan.setTradeTaskId(null);
        plan.setAutoAttemptedAt(null);
        plan.touch();
        planRepository.save(plan);
        freshCursorAtHead();

        freezeAccount(ctx.token(), accountPublicId);
        unfreezeAccount(ctx.token(), accountPublicId);
        TradeTask imported = tradeTaskRepository.findBySubscriptionId(legacy.subscriptionId()).orElseThrow();

        poller.pollOnce();
        PositionPlan afterDispatch = planRepository.findById(plan.getId()).orElseThrow();
        ShadowOrder shadow = shadowOfSignal(signal.getId());
        assertThat(ordersOfAccount(account.getId())).isEmpty();
        assertThat(afterDispatch.getStatus()).isEqualTo("DRAFT");
        assertThat(afterDispatch.getExecutionNote()).isEqualTo("交易未开启或已暂停，未自动执行");
        assertThat(afterDispatch.getAutoAttemptedAt()).isNull();
        assertThat(shadow.getReason()).isEqualTo("MANUAL");
        assertThat(shadow.getReasonDetail()).isEqualTo("交易未开启或已暂停，未自动执行");
        assertThat(shadow.getTradeTaskId()).isEqualTo(imported.getId());

        assertThat(resumeByReason(ctx.token(), accountPublicId).getResponse().getStatus()).isEqualTo(200);
        poller.pollOnce();
        poller.pollOnce();
        assertThat(ordersOfAccount(account.getId())).isEmpty();
        assertThat(fillsOfAccount(account.getId())).isEmpty();
    }

    // ------------------------------------------------------------------
    // r12e：计划生成与冻结交错：计划落库前冻结完成

    @Test
    void r12e1_planSaveBeforeFreezeThenSuspendedNoResume() throws Exception {
        UserContext ctx = newUser();
        String symbol = seedInstrument("R12E1");
        String accountPublicId = createAccount(ctx.token(), "R12e1生成交错", "10000");
        LegacyFixture legacy = setUpLegacySubscription(ctx, accountPublicId, symbol, "5m");
        Account account = accountByPublicId(accountPublicId);

        Signal signal = saveLegacySignal(legacy, symbol, Instant.now().minusSeconds(300));
        CountDownLatch ready = new CountDownLatch(1);
        CountDownLatch release = new CountDownLatch(1);
        Mockito.doAnswer(inv -> {
            ready.countDown();
            if (!release.await(20, TimeUnit.SECONDS)) {
                throw new AssertionError("save timeout");
            }
            return inv.callRealMethod();
        }).when(planService).save(Mockito.anyLong(), Mockito.any(SavePlanRequest.class));
        ExecutorService polling = Executors.newSingleThreadExecutor();
        try {
            Future<?> pollFuture = polling.submit(() -> poller.pollOnce());
            assertThat(ready.await(AWAIT_TIMEOUT_SECONDS, TimeUnit.SECONDS))
                    .as("R12e1 轮询线程应停在计划落库前").isTrue();
            freezeAccount(ctx.token(), accountPublicId);
            unfreezeAccount(ctx.token(), accountPublicId);
            TradeTask imported = tradeTaskRepository.findBySubscriptionId(legacy.subscriptionId()).orElseThrow();
            release.countDown();
            pollFuture.get(AWAIT_TIMEOUT_SECONDS, TimeUnit.SECONDS);

            List<PositionPlan> plans = plansBySignal(signal.getId());
            assertThat(plans).hasSize(1);
            PositionPlan plan = plans.get(0);
            ShadowOrder shadow = shadowOfSignal(signal.getId());
            assertThat(plan.getTradeTaskId()).isNull();
            assertThat(plan.getStatus()).isEqualTo("DRAFT");
            assertThat(plan.getExecutionNote()).isEqualTo("交易未开启或已暂停，未自动执行");
            assertThat(shadow.getReason()).isEqualTo("MANUAL");
            assertThat(shadow.getTradeTaskId()).isEqualTo(imported.getId());
            assertThat(ordersOfAccount(account.getId())).isEmpty();
            assertThat(eventsByIdAsc(imported.getId())).containsExactly("IMPORTED", "SUSPENDED");
        } finally {
            release.countDown();
            polling.shutdownNow();
        }
    }

    @Test
    void r12e2_planSaveBeforeFreezeThenResumeRejectedBySignalTime() throws Exception {
        UserContext ctx = newUser();
        String symbol = seedInstrument("R12E2");
        String accountPublicId = createAccount(ctx.token(), "R12e2生成交错恢复", "10000");
        LegacyFixture legacy = setUpLegacySubscription(ctx, accountPublicId, symbol, "5m");
        Account account = accountByPublicId(accountPublicId);

        Signal signal = saveLegacySignal(legacy, symbol, Instant.now().minusSeconds(300));
        CountDownLatch ready = new CountDownLatch(1);
        CountDownLatch release = new CountDownLatch(1);
        Mockito.doAnswer(inv -> {
            ready.countDown();
            if (!release.await(20, TimeUnit.SECONDS)) {
                throw new AssertionError("save timeout");
            }
            return inv.callRealMethod();
        }).when(planService).save(Mockito.anyLong(), Mockito.any(SavePlanRequest.class));
        ExecutorService polling = Executors.newSingleThreadExecutor();
        try {
            Future<?> pollFuture = polling.submit(() -> poller.pollOnce());
            assertThat(ready.await(AWAIT_TIMEOUT_SECONDS, TimeUnit.SECONDS)).isTrue();
            freezeAccount(ctx.token(), accountPublicId);
            unfreezeAccount(ctx.token(), accountPublicId);
            assertThat(resumeByReason(ctx.token(), accountPublicId).getResponse().getStatus()).isEqualTo(200);
            release.countDown();
            pollFuture.get(AWAIT_TIMEOUT_SECONDS, TimeUnit.SECONDS);

            List<PositionPlan> plans = plansBySignal(signal.getId());
            assertThat(plans).hasSize(1);
            PositionPlan plan = plans.get(0);
            ShadowOrder shadow = shadowOfSignal(signal.getId());
            assertThat(plan.getTradeTaskId()).isNull();
            assertThat(plan.getStatus()).isEqualTo("DRAFT");
            assertThat(plan.getExecutionNote()).contains("信号早于交易本次生效时间");
            assertThat(shadow.getReason()).isEqualTo("AUTO_REJECTED");
            assertThat(ordersOfAccount(account.getId())).isEmpty();
        } finally {
            release.countDown();
            polling.shutdownNow();
        }
    }

    // ------------------------------------------------------------------
    // r12f：关闭 / 再次冻结的先后

    @Test
    void r12f1_disableImportedTradeBlocksLegacyPlan() throws Exception {
        UserContext ctx = newUser();
        String symbol = seedInstrument("R12F1");
        String accountPublicId = createAccount(ctx.token(), "R12f1关闭后放行", "10000");
        LegacyFixture legacy = setUpLegacySubscription(ctx, accountPublicId, symbol, "5m");
        Account account = accountByPublicId(accountPublicId);

        Signal signal = saveLegacySignal(legacy, symbol, Instant.now().minusSeconds(300));
        CountDownLatch ready = new CountDownLatch(1);
        CountDownLatch release = new CountDownLatch(1);
        latchBeforeAutoExecute(ready, release);
        ExecutorService polling = Executors.newSingleThreadExecutor();
        PositionPlan plan = null;
        try {
            Future<?> pollFuture = polling.submit(() -> poller.pollOnce());
            assertThat(ready.await(AWAIT_TIMEOUT_SECONDS, TimeUnit.SECONDS)).isTrue();
            plan = plansBySignal(signal.getId()).get(0);
            freezeAccount(ctx.token(), accountPublicId);
            unfreezeAccount(ctx.token(), accountPublicId);
            TradeTask imported = tradeTaskRepository.findBySubscriptionId(legacy.subscriptionId()).orElseThrow();
            MvcResult disabled = disableRequest(ctx.token(), imported.getPublicId().toString());
            assertThat(disabled.getResponse().getStatus()).isEqualTo(200);
            assertThat(taskByPublicId(imported.getPublicId().toString()).isEnabled()).isFalse();
            // 关闭把执行模式复位为 MANUAL；为验证自动执行链路确实在守卫处按「交易已关闭」拒绝，
            // 单独恢复该策略 × 标的的执行模式（订阅保持 OFF，不影响守卫判定）。
            mockMvc.perform(put("/api/v1/execution-modes")
                            .header(HttpHeaders.AUTHORIZATION, bearer(ctx.token()))
                            .contentType(MediaType.APPLICATION_JSON)
                            .content("{\"accountPublicId\":\"" + accountPublicId
                                    + "\",\"strategyId\":" + legacy.strategyId()
                                    + ",\"instrumentId\":\"" + symbol
                                    + "\",\"mode\":\"AUTO\",\"acknowledgedRisk\":true}"))
                    .andExpect(status().isOk());

            release.countDown();
            pollFuture.get(AWAIT_TIMEOUT_SECONDS, TimeUnit.SECONDS);
        } finally {
            release.countDown();
            polling.shutdownNow();
        }
        assertThat(ordersOfAccount(account.getId())).isEmpty();
        PositionPlan afterAutoAttempt = planRepository.findById(plan.getId()).orElseThrow();
        assertThat(afterAutoAttempt.getStatus()).isEqualTo("DRAFT");
        assertThat(afterAutoAttempt.getExecutionNote()).contains("交易已关闭");
        assertThat(shadowOfSignal(signal.getId()).getReason()).isEqualTo("AUTO_REJECTED");

        // 关闭后人工路径：审批 → 预检 → 执行被守卫以「交易已关闭」拦截
        approve(ctx.token(), plan.getPublicId().toString());
        String token = precheckToken(
                ctx.token(), accountPublicId, symbol, planRepository.findById(plan.getId()).orElseThrow());
        MvcResult executed = execute(ctx.token(), plan.getPublicId().toString(), token);
        assertThat(executed.getResponse().getStatus()).isEqualTo(409);
        assertThat(body(executed).get("message").asString()).contains("交易已关闭");
        PositionPlan finalPlan = planRepository.findById(plan.getId()).orElseThrow();
        assertThat(finalPlan.getExecutionNote()).contains("交易已关闭");
        assertThat(ordersOfAccount(account.getId())).isEmpty();
    }

    @Test
    void r12f2_secondFreezeSuspendsResumedTradeAndLegacyPlanStaysRejected() throws Exception {
        UserContext ctx = newUser();
        String symbol = seedInstrument("R12F2");
        String accountPublicId = createAccount(ctx.token(), "R12f2再次冻结", "10000");
        LegacyFixture legacy = setUpLegacySubscription(ctx, accountPublicId, symbol, "5m");
        Account account = accountByPublicId(accountPublicId);

        Signal signal = saveLegacySignal(legacy, symbol, Instant.now().minusSeconds(300));
        CountDownLatch ready = new CountDownLatch(1);
        CountDownLatch release = new CountDownLatch(1);
        latchBeforeAutoExecute(ready, release);
        ExecutorService polling = Executors.newSingleThreadExecutor();
        PositionPlan plan = null;
        try {
            Future<?> pollFuture = polling.submit(() -> poller.pollOnce());
            assertThat(ready.await(AWAIT_TIMEOUT_SECONDS, TimeUnit.SECONDS)).isTrue();
            plan = plansBySignal(signal.getId()).get(0);
            freezeAccount(ctx.token(), accountPublicId);
            unfreezeAccount(ctx.token(), accountPublicId);
            assertThat(resumeByReason(ctx.token(), accountPublicId).getResponse().getStatus()).isEqualTo(200);
            freezeAccount(ctx.token(), accountPublicId);

            release.countDown();
            pollFuture.get(AWAIT_TIMEOUT_SECONDS, TimeUnit.SECONDS);
        } finally {
            release.countDown();
            polling.shutdownNow();
        }
        PositionPlan after = planRepository.findById(plan.getId()).orElseThrow();
        assertThat(ordersOfAccount(account.getId())).isEmpty();
        assertThat(after.getExecutionNote()).contains("交易已暂停（原因 ACCOUNT_FROZEN）");
        assertThat(shadowOfSignal(signal.getId()).getReason()).isEqualTo("AUTO_REJECTED");
        TradeTask imported = tradeTaskRepository.findBySubscriptionId(legacy.subscriptionId()).orElseThrow();
        assertThat(imported.getSuspendedReason()).isEqualTo(TradeTask.REASON_ACCOUNT_FROZEN);

        unfreezeAccount(ctx.token(), accountPublicId);
        assertThat(resumeByReason(ctx.token(), accountPublicId).getResponse().getStatus()).isEqualTo(200);
        poller.pollOnce();
        poller.pollOnce();
        assertThat(ordersOfAccount(account.getId())).isEmpty();
        assertThat(fillsOfAccount(account.getId())).isEmpty();
        assertThat(planRepository.findById(plan.getId()).orElseThrow().getStatus()).isEqualTo("DRAFT");
    }

    // ------------------------------------------------------------------
    // r12g：原行为保留（逐项独立方法）

    @Test
    void r12g1_neverFrozenLegacySubscriptionStillAutoOpensOneOrderWithoutTask() throws Exception {
        UserContext ctx = newUser();
        String symbol = seedInstrument("R12G1");
        String accountPublicId = createAccount(ctx.token(), "R12g1未冻结", "10000");
        LegacyFixture legacy = setUpLegacySubscription(ctx, accountPublicId, symbol, "5m");
        Account account = accountByPublicId(accountPublicId);

        Signal signal = saveLegacySignal(legacy, symbol, Instant.now().minusSeconds(300));
        CountDownLatch ready = new CountDownLatch(1);
        CountDownLatch release = new CountDownLatch(1);
        latchBeforeAutoExecute(ready, release);
        ExecutorService polling = Executors.newSingleThreadExecutor();
        try {
            Future<?> pollFuture = polling.submit(() -> poller.pollOnce());
            assertThat(ready.await(AWAIT_TIMEOUT_SECONDS, TimeUnit.SECONDS)).isTrue();
            release.countDown();
            pollFuture.get(AWAIT_TIMEOUT_SECONDS, TimeUnit.SECONDS);
        } finally {
            release.countDown();
            polling.shutdownNow();
        }
        List<Order> orders = ordersOfAccount(account.getId());
        assertThat(orders).hasSize(1);
        assertThat(orders.get(0).getTradeTaskId()).isNull();
        assertThat(orders.get(0).isAutoExecuted()).isTrue();
        PositionPlan plan = plansBySignal(signal.getId()).get(0);
        assertThat(plan.getStatus()).isEqualTo("EXECUTED");
        assertThat(plan.getTradeTaskId()).isNull();
    }

    @Test
    void r12g2_lazyImportDuringLatchKeepsLegacyPlanRunningWithoutTaskOnOrder() throws Exception {
        UserContext ctx = newUser();
        String symbol = seedInstrument("R12G2");
        String accountPublicId = createAccount(ctx.token(), "R12g2懒导入", "10000");
        LegacyFixture legacy = setUpLegacySubscription(ctx, accountPublicId, symbol, "5m");
        Account account = accountByPublicId(accountPublicId);

        Signal signal = saveLegacySignal(legacy, symbol, Instant.now().minusSeconds(300));
        CountDownLatch ready = new CountDownLatch(1);
        CountDownLatch release = new CountDownLatch(1);
        latchBeforeAutoExecute(ready, release);
        ExecutorService polling = Executors.newSingleThreadExecutor();
        TradeTask imported;
        try {
            Future<?> pollFuture = polling.submit(() -> poller.pollOnce());
            assertThat(ready.await(AWAIT_TIMEOUT_SECONDS, TimeUnit.SECONDS)).isTrue();
            MvcResult list = listTradeTasks(ctx);
            assertThat(list.getResponse().getStatus()).isEqualTo(200);
            assertThat(body(list).get("items").size()).isEqualTo(1);
            imported = tradeTaskRepository.findBySubscriptionId(legacy.subscriptionId()).orElseThrow();
            assertThat(imported.isEnabled()).isTrue();
            assertThat(imported.getSuspendedReason()).isNull();
            assertThat(eventsByIdAsc(imported.getId())).containsExactly("IMPORTED");
            release.countDown();
            pollFuture.get(AWAIT_TIMEOUT_SECONDS, TimeUnit.SECONDS);
        } finally {
            release.countDown();
            polling.shutdownNow();
        }
        List<Order> orders = ordersOfAccount(account.getId());
        assertThat(orders).hasSize(1);
        assertThat(orders.get(0).getTradeTaskId()).isNull();
        PositionPlan plan = plansBySignal(signal.getId()).get(0);
        assertThat(plan.getStatus()).isEqualTo("EXECUTED");
        assertThat(plan.getTradeTaskId()).isNull();
    }

    @Test
    void r12g3_independentManualPlanExecutesWhileOtherTaskPaused() throws Exception {
        UserContext ctx = newUser();
        String symbol = seedInstrument("R12G3");
        String accountPublicId = createAccount(ctx.token(), "R12g3独立手动", "10000");
        setUpLegacySubscription(ctx, accountPublicId, symbol, "5m");
        freezeAccount(ctx.token(), accountPublicId);
        unfreezeAccount(ctx.token(), accountPublicId);
        Account account = accountByPublicId(accountPublicId);

        String manualPublicId = saveManualPlan(
                ctx.token(), accountPublicId, symbol, "LONG", "100", "90", "130", "10000");
        approve(ctx.token(), manualPublicId);
        PositionPlan manual = planRepository.findByPublicIdAndUserId(
                UUID.fromString(manualPublicId), ctx.userId()).orElseThrow();
        String token = precheckToken(ctx.token(), accountPublicId, symbol, manual);
        MvcResult executed = execute(ctx.token(), manualPublicId, token);
        assertThat(executed.getResponse().getStatus()).isEqualTo(200);
        assertThat(ordersOfAccount(account.getId())).hasSize(1);
        PositionPlan after = planRepository.findById(manual.getId()).orElseThrow();
        assertThat(after.getStatus()).isEqualTo("EXECUTED");
    }

    @Test
    void r12g4_otherAccountLegacySubscriptionUnaffectedByFrozenAccount() throws Exception {
        UserContext ctx = newUser();
        String accountA = createAccount(ctx.token(), "R12g4冻结账户A", "10000");
        String accountB = createAccount(ctx.token(), "R12g4未冻结账户B", "10000");
        Account accountAEntity = accountByPublicId(accountA);
        Account accountBEntity = accountByPublicId(accountB);

        String symbolA = seedInstrument("R12G4A");
        LegacyFixture legacyA = setUpLegacySubscription(ctx, accountA, symbolA, "5m");
        freezeAccount(ctx.token(), accountA);
        unfreezeAccount(ctx.token(), accountA);
        TradeTask importedA = tradeTaskRepository.findBySubscriptionId(legacyA.subscriptionId()).orElseThrow();
        assertThat(importedA.getSuspendedReason()).isEqualTo(TradeTask.REASON_ACCOUNT_FROZEN);

        String symbolB = seedInstrument("R12G4B");
        LegacyFixture legacyB = setUpLegacySubscription(ctx, accountB, symbolB, "5m");
        Signal signalB = saveLegacySignal(legacyB, symbolB, Instant.now().minusSeconds(300));
        CountDownLatch ready = new CountDownLatch(1);
        CountDownLatch release = new CountDownLatch(1);
        latchBeforeAutoExecute(ready, release);
        ExecutorService polling = Executors.newSingleThreadExecutor();
        try {
            Future<?> pollFuture = polling.submit(() -> poller.pollOnce());
            assertThat(ready.await(AWAIT_TIMEOUT_SECONDS, TimeUnit.SECONDS)).isTrue();
            release.countDown();
            pollFuture.get(AWAIT_TIMEOUT_SECONDS, TimeUnit.SECONDS);
        } finally {
            release.countDown();
            polling.shutdownNow();
        }
        List<Order> ordersB = ordersOfAccount(accountBEntity.getId());
        assertThat(ordersB).hasSize(1);
        assertThat(ordersB.get(0).getTradeTaskId()).isNull();
        assertThat(plansBySignal(signalB.getId()).get(0).getStatus()).isEqualTo("EXECUTED");
        assertThat(ordersOfAccount(accountAEntity.getId())).isEmpty();
    }

    @Test
    void r12g5_alreadyAttributedPlanStillExecutes() throws Exception {
        UserContext ctx = newUser();
        String symbol = seedInstrument("R12G5");
        String accountPublicId = createAccount(ctx.token(), "R12g5已归因", "10000");
        LegacyFixture legacy = setUpLegacySubscription(ctx, accountPublicId, symbol, "5m");
        Account account = accountByPublicId(accountPublicId);
        freezeAccount(ctx.token(), accountPublicId);
        unfreezeAccount(ctx.token(), accountPublicId);
        assertThat(resumeByReason(ctx.token(), accountPublicId).getResponse().getStatus()).isEqualTo(200);
        TradeTask resumed = tradeTaskRepository.findBySubscriptionId(legacy.subscriptionId()).orElseThrow();
        backdateEnabledLogs(resumed.getId(), Instant.now().minusSeconds(150));

        Signal fresh = saveFreshSignal(resumed, 340);
        poller.pollOnce();
        PositionPlan plan = plansBySignal(fresh.getId()).get(0);
        assertThat(plan.getTradeTaskId()).isEqualTo(resumed.getId());
        assertThat(plan.getStatus()).isEqualTo("EXECUTED");
        List<Order> orders = ordersOfAccount(account.getId());
        assertThat(orders).hasSize(1);
        assertThat(orders.get(0).getTradeTaskId()).isEqualTo(resumed.getId());
    }

    @Test
    void r12g6_reboundSubscriptionIsNotClaimedAcrossAccounts() throws Exception {
        UserContext ctx = newUser();
        String accountA = createAccount(ctx.token(), "R12g6原账户A", "10000");
        String accountB = createAccount(ctx.token(), "R12g6改绑账户B", "10000");
        Account accountAEntity = accountByPublicId(accountA);
        Account accountBEntity = accountByPublicId(accountB);
        String symbol = seedInstrument("R12G6");
        LegacyFixture legacy = setUpLegacySubscription(ctx, accountA, symbol, "5m");

        Signal signal = saveLegacySignal(legacy, symbol, Instant.now().minusSeconds(300));
        CountDownLatch ready = new CountDownLatch(1);
        CountDownLatch release = new CountDownLatch(1);
        latchBeforeAutoExecute(ready, release);
        ExecutorService polling = Executors.newSingleThreadExecutor();
        TradeTask taskB = null;
        try {
            Future<?> pollFuture = polling.submit(() -> poller.pollOnce());
            assertThat(ready.await(AWAIT_TIMEOUT_SECONDS, TimeUnit.SECONDS)).isTrue();
            PositionPlan plan = plansBySignal(signal.getId()).get(0);
            assertThat(plan.getAccountId()).isEqualTo(accountAEntity.getId());
            assertThat(plan.getTradeTaskId()).isNull();

            // 闩锁期间把订阅改绑到账户 B，并调用列表让它在 B 上懒导入
            assertThat(patchSubscription(ctx.token(), legacy.subscriptionPublicId(),
                    "{\"mode\":\"PAPER\",\"accountPublicId\":\"" + accountB + "\"}")
                    .getResponse().getStatus()).isEqualTo(200);
            MvcResult list = listTradeTasks(ctx);
            assertThat(list.getResponse().getStatus()).isEqualTo(200);
            taskB = tradeTaskRepository.findBySubscriptionId(legacy.subscriptionId()).orElseThrow();
            assertThat(taskB.getAccountId()).isEqualTo(accountBEntity.getId());
            assertThat(taskB.isEnabled()).isTrue();

            // B 冻结 + 解冻：B 上那笔交易变为暂停 ACCOUNT_FROZEN
            freezeAccount(ctx.token(), accountB);
            unfreezeAccount(ctx.token(), accountB);
            TradeTask taskBAfter = taskByPublicId(taskB.getPublicId().toString());
            assertThat(taskBAfter.getSuspendedReason()).isEqualTo(TradeTask.REASON_ACCOUNT_FROZEN);

            release.countDown();
            pollFuture.get(AWAIT_TIMEOUT_SECONDS, TimeUnit.SECONDS);
        } finally {
            release.countDown();
            polling.shutdownNow();
        }
        // A 上的计划不认领 B 上暂停的交易：照常开仓一张（tradeTaskId 为空），B 无订单
        List<Order> ordersA = ordersOfAccount(accountAEntity.getId());
        assertThat(ordersA).hasSize(1);
        assertThat(ordersA.get(0).getTradeTaskId()).isNull();
        assertThat(plansBySignal(signal.getId()).get(0).getStatus()).isEqualTo("EXECUTED");
        assertThat(ordersOfAccount(accountBEntity.getId())).isEmpty();
    }

    // ------------------------------------------------------------------
    // r12h：锁后刷新：守卫取交易行锁前另一线程完成恢复，放行后按最新生效时间拦截旧计划

    @Test
    void r12h_resumeCommitsBeforeGuardLockRefreshStillRejectsLegacyPlan() throws Exception {
        UserContext ctx = newUser();
        String symbol = seedInstrument("R12H");
        String accountPublicId = createAccount(ctx.token(), "R12h锁后刷新", "10000");
        LegacyFixture legacy = setUpLegacySubscription(ctx, accountPublicId, symbol, "5m");
        Account account = accountByPublicId(accountPublicId);

        Signal signal = saveLegacySignal(legacy, symbol, Instant.now().minusSeconds(300));
        CountDownLatch autoReady = new CountDownLatch(1);
        CountDownLatch autoRelease = new CountDownLatch(1);
        latchBeforeAutoExecute(autoReady, autoRelease);
        CountDownLatch lockEntered = new CountDownLatch(1);
        CountDownLatch lockRelease = new CountDownLatch(1);
        AtomicReference<Thread> guardThread = new AtomicReference<>();
        Mockito.doAnswer(inv -> {
            if (Thread.currentThread() == guardThread.get()) {
                lockEntered.countDown();
                if (!lockRelease.await(AWAIT_TIMEOUT_SECONDS, TimeUnit.SECONDS)) {
                    throw new AssertionError("guard gate timeout");
                }
            }
            return inv.callRealMethod();
        }).when(bucketGate).lockAll(Mockito.anyCollection());

        ExecutorService polling = Executors.newSingleThreadExecutor();
        ExecutorService resumePool = Executors.newSingleThreadExecutor();
        try {
            Future<?> pollFuture = polling.submit(() -> {
                guardThread.set(Thread.currentThread());
                poller.pollOnce();
            });
            assertThat(autoReady.await(AWAIT_TIMEOUT_SECONDS, TimeUnit.SECONDS))
                    .as("R12h 轮询线程应停在 autoExecute 前").isTrue();
            PositionPlan plan = plansBySignal(signal.getId()).get(0);
            freezeAccount(ctx.token(), accountPublicId);
            unfreezeAccount(ctx.token(), accountPublicId);

            autoRelease.countDown();
            assertThat(lockEntered.await(AWAIT_TIMEOUT_SECONDS, TimeUnit.SECONDS))
                    .as("gate 已到达取门前探针").isTrue();

            Future<MvcResult> resume = resumePool.submit(
                    () -> resumeByReason(ctx.token(), accountPublicId));
            MvcResult resumeResult = resume.get(AWAIT_TIMEOUT_SECONDS, TimeUnit.SECONDS);
            assertThat(resumeResult.getResponse().getStatus()).isEqualTo(200);
            assertThat(body(resumeResult).get("resumed").asInt()).isEqualTo(1);
            TradeTask resumed = tradeTaskRepository.findBySubscriptionId(legacy.subscriptionId()).orElseThrow();
            assertThat(resumed.getSuspendedReason()).isNull();
            assertThat(eventsByIdAsc(resumed.getId())).containsExactly("IMPORTED", "SUSPENDED", "RESUMED");

            lockRelease.countDown();
            pollFuture.get(AWAIT_TIMEOUT_SECONDS, TimeUnit.SECONDS);

            PositionPlan after = planRepository.findById(plan.getId()).orElseThrow();
            assertThat(ordersOfAccount(account.getId())).isEmpty();
            assertThat(after.getStatus()).isEqualTo("DRAFT");
            assertThat(after.getExecutionNote()).contains("信号早于交易本次生效时间");
            ShadowOrder shadow = shadowOfSignal(signal.getId());
            assertThat(shadow.getReason()).isEqualTo("AUTO_REJECTED");
            assertThat(hasOrderRejectedAlert(ctx)).isTrue();
        } finally {
            autoRelease.countDown();
            lockRelease.countDown();
            polling.shutdownNow();
            resumePool.shutdownNow();
        }
    }

    // ------------------------------------------------------------------
    // 第 12 轮：人工执行与轮询辅助

    private void approve(String token, String planPublicId) throws Exception {
        mockMvc.perform(post("/api/v1/position-plans/{publicId}/approve", planPublicId)
                        .header(HttpHeaders.AUTHORIZATION, bearer(token)))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.status").value("APPROVED"));
    }

    private String saveManualPlan(
            String token, String accountPublicId, String instrumentId,
            String side, String entry, String stop, String target, String equity) throws Exception {
        String body = "{\"plan\":{\"accountPublicId\":\"" + accountPublicId
                + "\",\"instrumentId\":\"" + instrumentId
                + "\",\"equity\":\"" + equity
                + "\",\"leverage\":2,\"side\":\"" + side
                + "\",\"stopMode\":\"PRICE\",\"entry\":\"" + entry
                + "\",\"stop\":\"" + stop
                + "\",\"target\":\"" + target
                + "\",\"period\":\"INTRADAY\",\"riskLevel\":\"MEDIUM\"},\"note\":\"R7 测试计划\"}";
        MvcResult result = mockMvc.perform(post("/api/v1/position-plans")
                        .header(HttpHeaders.AUTHORIZATION, bearer(token))
                        .contentType(MediaType.APPLICATION_JSON)
                        .content(body))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.status").value("DRAFT"))
                .andReturn();
        return jsonField(result, "publicId");
    }

    /** 用计划自身参数签发预检令牌（与真实前端「预检 → 执行」同口径）。 */
    private String precheckToken(
            String token, String accountPublicId, String instrumentId, PositionPlan plan) throws Exception {
        JsonNode input = jsonMapper.readTree(plan.getInput());
        JsonNode computed = jsonMapper.readTree(plan.getComputed());
        Map<String, Object> payload = new LinkedHashMap<>();
        payload.put("accountPublicId", accountPublicId);
        payload.put("instrumentId", instrumentId);
        payload.put("side", input.get("side").asString());
        payload.put("qty", computed.get("qty").asString());
        payload.put("entry", input.get("entry").asString());
        if (input.hasNonNull("stop")) {
            payload.put("stop", input.get("stop").asString());
        }
        if (input.hasNonNull("leverage")) {
            payload.put("leverage", input.get("leverage").asInt());
        }
        if (input.hasNonNull("period")) {
            payload.put("period", input.get("period").asString());
        }
        MvcResult result = mockMvc.perform(post("/api/v1/risk/precheck")
                        .header(HttpHeaders.AUTHORIZATION, bearer(token))
                        .contentType(MediaType.APPLICATION_JSON)
                        .content(jsonMapper.writeValueAsString(payload)))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.allowed").value(true))
                .andReturn();
        return jsonField(result, "orderToken");
    }

    private MvcResult execute(String token, String planPublicId, String orderToken) throws Exception {
        return mockMvc.perform(post("/api/v1/position-plans/{publicId}/execute", planPublicId)
                        .header(HttpHeaders.AUTHORIZATION, bearer(token))
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("{\"orderToken\":\"" + orderToken + "\"}"))
                .andReturn();
    }

    /** 闩在 autoExecute 前：ready 到达后停在放行前，release 后调用真实方法。 */
    private void latchBeforeAutoExecute(CountDownLatch ready, CountDownLatch release) {
        Mockito.doAnswer(inv -> {
            ready.countDown();
            if (!release.await(20, TimeUnit.SECONDS)) {
                throw new AssertionError("dispatch timeout");
            }
            return inv.callRealMethod();
        }).when(planService).autoExecute(Mockito.anyLong(), Mockito.anyString());
    }

    /** 送一条新鲜 BUY 信号（先种 K 线、游标置顶），不触发轮询。 */
    private Signal saveLegacySignal(LegacyFixture legacy, String symbol, Instant open) {
        freshCursorAtHead();
        seedCandle(symbol, "5m", open, 100);
        return signalRepository.save(new Signal(
                legacy.strategyId(), null, legacy.subscriptionId(), symbol, "5m",
                "BUY", BigDecimal.ONE, open, Map.of("stop", "93", "target", "121"),
                "r12", Instant.now()));
    }

    private List<PositionPlan> plansBySignal(Long signalId) {
        return planRepository.findAll().stream()
                .filter(plan -> signalId.equals(plan.getSignalId()))
                .toList();
    }

    private ShadowOrder shadowOfSignal(Long signalId) {
        return shadowOrderRepository.findBySignalId(signalId).orElseThrow(
                () -> new AssertionError("未找到信号 " + signalId + " 的影子订单"));
    }

    private boolean hasOrderRejectedAlert(UserContext ctx) {
        return alertEventRepository.findByUserIdOrderByCreatedAtDesc(
                        ctx.userId(), PageRequest.of(0, 50)).stream()
                .anyMatch(event -> "ORDER_REJECTED".equals(event.getEventType())
                        && event.getTitle() != null
                        && event.getTitle().contains("自动执行被拒"));
    }

    private record UserContext(String email, String token, Long userId) {
    }

    private record LegacyFixture(
            Long strategyId,
            String strategyPublicId,
            Long subscriptionId,
            String subscriptionPublicId,
            Long allocationId,
            String allocationPublicId) {
    }

    private record SubscriptionFixture(
            Long strategyId,
            String strategyPublicId,
            Long subscriptionId,
            String subscriptionPublicId) {
    }

    private UserContext newUser() throws Exception {
        String email = "r11-freeze-legacy-" + System.nanoTime() + "@tradepulse.local";
        MvcResult registered = mockMvc.perform(post("/api/v1/auth/register")
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("{\"email\":\"" + email + "\",\"password\":\"123456\"}"))
                .andExpect(status().isCreated())
                .andReturn();
        String token = jsonField(registered, "accessToken");
        User user = userRepository.findByEmailIgnoreCase(email).orElseThrow();
        return new UserContext(email, token, user.getId());
    }

    private static String bearer(String token) {
        return "Bearer " + token;
    }

    private String seedInstrument(String prefix) {
        String instrumentId = "BINANCE:SPOT:" + prefix
                + UUID.randomUUID().toString().substring(0, 6).toUpperCase();
        Instant now = Instant.now();
        instrumentRepository.save(new Instrument(
                instrumentId, AssetClass.CRYPTO, "BINANCE", prefix + "USDT",
                "R11 冻结存量导入测试", prefix, "USDT", "SPOT", "ACTIVE", now, now));
        return instrumentId;
    }

    private String seedStrategy(Long userId, String instrumentId, String interval) {
        Strategy strategy = new Strategy(
                UUID.randomUUID(), userId, "r11-freeze-legacy-" + UUID.randomUUID(), "CRYPTO",
                instrumentId, interval, "ACTIVE", 0, null, Instant.now(), Instant.now());
        strategy.setExecutionJson(Map.of("mode", "OFF"));
        return strategyRepository.save(strategy).getPublicId().toString();
    }

    private void seedCandle(String instrumentId, String interval, Instant openTime, long close) {
        BigDecimal closePrice = BigDecimal.valueOf(close);
        candleRepository.save(new Candle(
                instrumentId, "BINANCE", interval, openTime,
                closePrice, closePrice.add(BigDecimal.ONE), closePrice.subtract(BigDecimal.ONE), closePrice,
                new BigDecimal("100"), "TEST", Instant.now(), Instant.now()));
    }

    private String createAccount(String token, String name, String cash) throws Exception {
        MvcResult result = mockMvc.perform(post("/api/v1/accounts")
                        .header(HttpHeaders.AUTHORIZATION, bearer(token))
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("{\"category\":\"CRYPTO\",\"venue\":\"BINANCE\",\"name\":\"" + name
                                + "\",\"cash\":\"" + cash + "\"}"))
                .andExpect(status().isCreated())
                .andReturn();
        return jsonField(result, "publicId");
    }

    private String createAllocation(
            String token, String accountPublicId, String strategyPublicId, String amount)
            throws Exception {
        MvcResult result = mockMvc.perform(post("/api/v1/strategy-allocations")
                        .header(HttpHeaders.AUTHORIZATION, bearer(token))
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("{\"accountPublicId\":\"" + accountPublicId
                                + "\",\"strategyPublicId\":\"" + strategyPublicId
                                + "\",\"allocatedAmount\":\"" + amount + "\"}"))
                .andExpect(status().isCreated())
                .andReturn();
        return jsonField(result, "publicId");
    }

    private String createSubscription(
            String token, String strategyPublicId, String symbol, String interval) throws Exception {
        MvcResult result = mockMvc.perform(post("/api/v1/strategy-subscriptions")
                        .header(HttpHeaders.AUTHORIZATION, bearer(token))
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("{\"strategyPublicId\":\"" + strategyPublicId
                                + "\",\"instrumentId\":\"" + symbol
                                + "\",\"interval\":\"" + interval + "\"}"))
                .andExpect(status().isCreated())
                .andReturn();
        return jsonField(result, "publicId");
    }

    private SubscriptionFixture createSubscriptionFixture(
            UserContext ctx, String symbol, String interval) throws Exception {
        seedCandle(symbol, interval, Instant.now().minusSeconds(86400), 100);
        String strategyPublicId = seedStrategy(ctx.userId(), symbol, interval);
        String subscriptionPublicId = createSubscription(ctx.token(), strategyPublicId, symbol, interval);
        Strategy strategy = strategyRepository.findByPublicId(UUID.fromString(strategyPublicId)).orElseThrow();
        StrategySubscription subscription =
                subscriptionRepository.findByPublicId(UUID.fromString(subscriptionPublicId)).orElseThrow();
        return new SubscriptionFixture(
                strategy.getId(), strategyPublicId, subscription.getId(), subscriptionPublicId);
    }

    /**
     * 存量订阅搭法：现金 10000 → 资金桶 1000 → 订阅 → PATCH PAPER 绑定账户 →
     * PUT execution 绑定资金桶 → PUT 执行模式 AUTO（已确认风险）；标的 K 线与策略用 5m。
     */
    private LegacyFixture setUpLegacySubscription(
            UserContext ctx, String accountPublicId, String symbol, String interval) throws Exception {
        seedCandle(symbol, interval, Instant.now().minusSeconds(86400), 100);
        String strategyPublicId = seedStrategy(ctx.userId(), symbol, interval);
        String allocationPublicId = createAllocation(ctx.token(), accountPublicId, strategyPublicId, "1000");
        String subscriptionPublicId = createSubscription(ctx.token(), strategyPublicId, symbol, interval);
        MvcResult patched = patchSubscription(ctx.token(), subscriptionPublicId,
                "{\"mode\":\"PAPER\",\"accountPublicId\":\"" + accountPublicId + "\"}");
        assertThat(patched.getResponse().getStatus()).isEqualTo(200);
        MvcResult bound = putExecution(ctx.token(), subscriptionPublicId,
                "{\"mode\":\"PAPER\",\"accountPublicId\":\"" + accountPublicId
                        + "\",\"allocationPublicId\":\"" + allocationPublicId + "\"}");
        assertThat(bound.getResponse().getStatus()).isEqualTo(200);
        assertThat(putExecutionMode(ctx.token(), accountPublicId, "AUTO").getResponse().getStatus())
                .isEqualTo(200);
        Strategy strategy = strategyRepository.findByPublicId(UUID.fromString(strategyPublicId)).orElseThrow();
        StrategySubscription subscription =
                subscriptionRepository.findByPublicId(UUID.fromString(subscriptionPublicId)).orElseThrow();
        StrategyAllocation allocation = allocationRepository
                .findByPublicIdAndUserId(UUID.fromString(allocationPublicId), ctx.userId()).orElseThrow();
        return new LegacyFixture(strategy.getId(), strategyPublicId, subscription.getId(),
                subscriptionPublicId, allocation.getId(), allocationPublicId);
    }

    private String createTask(
            String token, String accountPublicId, String strategyPublicId,
            String instrumentId, String interval, String amount, String executionMode) throws Exception {
        MvcResult result = mockMvc.perform(post("/api/v1/trade-tasks")
                        .header(HttpHeaders.AUTHORIZATION, bearer(token))
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("{\"accountPublicId\":\"" + accountPublicId
                                + "\",\"strategyPublicId\":\"" + strategyPublicId
                                + "\",\"instrumentId\":\"" + instrumentId
                                + "\",\"interval\":\"" + interval
                                + "\",\"amount\":\"" + amount
                                + "\",\"executionMode\":\"" + executionMode + "\"}"))
                .andExpect(status().isCreated())
                .andReturn();
        return jsonField(result, "publicId");
    }

    /** 创建并开启一笔 5m 模拟交易：先用 API 建 K 线 / 策略 / 任务，再开启。 */
    private String createEnabledTask(
            UserContext ctx, String accountPublicId, String symbol, String amount, String executionMode)
            throws Exception {
        seedCandle(symbol, "5m", Instant.now().minusSeconds(86400), 100);
        String strategyPublicId = seedStrategy(ctx.userId(), symbol, "5m");
        String taskPublicId = createTask(ctx.token(), accountPublicId, strategyPublicId,
                symbol, "5m", amount, executionMode);
        enableTask(ctx.token(), taskPublicId);
        return taskPublicId;
    }

    private void enableTask(String token, String taskPublicId) throws Exception {
        MvcResult result = enableRequest(token, taskPublicId);
        assertThat(result.getResponse().getStatus()).isEqualTo(200);
        assertThat(body(result).get("ok").asBoolean()).isTrue();
    }

    private void disableTaskDefault(String token, String taskPublicId) throws Exception {
        MvcResult result = disableRequest(token, taskPublicId);
        assertThat(result.getResponse().getStatus()).isEqualTo(200);
    }

    private void freezeAccount(String token, String accountPublicId) throws Exception {
        MvcResult result = freezeRequest(token, accountPublicId);
        assertThat(result.getResponse().getStatus()).isEqualTo(200);
        assertThat(body(result).get("status").asString()).isEqualTo("FROZEN");
    }

    private void unfreezeAccount(String token, String accountPublicId) throws Exception {
        mockMvc.perform(post("/api/v1/accounts/" + accountPublicId + "/unfreeze")
                        .header(HttpHeaders.AUTHORIZATION, bearer(token)))
                .andExpect(status().isOk());
    }

    private MvcResult listTradeTasks(UserContext ctx) throws Exception {
        return mockMvc.perform(get("/api/v1/trade-tasks")
                        .header(HttpHeaders.AUTHORIZATION, bearer(ctx.token())))
                .andReturn();
    }

    private List<MvcResult> concurrentLists(UserContext ctx, int count) throws Exception {
        ExecutorService pool = Executors.newFixedThreadPool(count);
        CountDownLatch start = new CountDownLatch(1);
        try {
            List<Future<MvcResult>> futures = new ArrayList<>();
            for (int i = 0; i < count; i++) {
                futures.add(pool.submit(() -> {
                    start.await();
                    return listTradeTasks(ctx);
                }));
            }
            start.countDown();
            List<MvcResult> results = new ArrayList<>();
            for (Future<MvcResult> future : futures) {
                results.add(future.get(AWAIT_SECONDS, TimeUnit.SECONDS));
            }
            return results;
        } finally {
            pool.shutdownNow();
        }
    }

    private MvcResult patchSubscription(String token, String publicId, String json) throws Exception {
        return mockMvc.perform(patch("/api/v1/strategy-subscriptions/" + publicId)
                        .header(HttpHeaders.AUTHORIZATION, bearer(token))
                        .contentType(MediaType.APPLICATION_JSON)
                        .content(json))
                .andReturn();
    }

    private MvcResult putExecution(String token, String publicId, String json) throws Exception {
        return mockMvc.perform(put("/api/v1/strategy-subscriptions/" + publicId + "/execution")
                        .header(HttpHeaders.AUTHORIZATION, bearer(token))
                        .contentType(MediaType.APPLICATION_JSON)
                        .content(json))
                .andReturn();
    }

    private MvcResult putExecutionMode(String token, String accountPublicId, String mode)
            throws Exception {
        return mockMvc.perform(put("/api/v1/execution-modes")
                        .header(HttpHeaders.AUTHORIZATION, bearer(token))
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("{\"accountPublicId\":\"" + accountPublicId
                                + "\",\"mode\":\"" + mode + "\",\"acknowledgedRisk\":true}"))
                .andReturn();
    }

    private MvcResult resumeByReason(String token, String accountPublicId) throws Exception {
        return mockMvc.perform(post("/api/v1/trade-tasks/resume-by-reason")
                        .header(HttpHeaders.AUTHORIZATION, bearer(token))
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("{\"accountPublicId\":\"" + accountPublicId
                                + "\",\"reason\":\"ACCOUNT_FROZEN\"}"))
                .andReturn();
    }

    private MvcResult enableRequest(String token, String taskPublicId) throws Exception {
        return mockMvc.perform(post("/api/v1/trade-tasks/" + taskPublicId + "/enable")
                        .header(HttpHeaders.AUTHORIZATION, bearer(token))
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("{}"))
                .andReturn();
    }

    private MvcResult disableRequest(String token, String taskPublicId) throws Exception {
        return mockMvc.perform(post("/api/v1/trade-tasks/" + taskPublicId + "/disable")
                        .header(HttpHeaders.AUTHORIZATION, bearer(token)))
                .andReturn();
    }

    private MvcResult freezeRequest(String token, String accountPublicId) throws Exception {
        return mockMvc.perform(post("/api/v1/accounts/" + accountPublicId + "/freeze")
                        .header(HttpHeaders.AUTHORIZATION, bearer(token))
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("{\"reason\":\"r11冻结\",\"cancelOpenOrders\":true}"))
                .andReturn();
    }

    private void assertFrozenRejected(MvcResult result) throws Exception {
        assertThat(result.getResponse().getStatus()).isEqualTo(422);
        JsonNode body = body(result);
        assertThat(body.get("code").asString()).isEqualTo("VALIDATION_ERROR");
        assertThat(body.get("message").asString()).isEqualTo("ACCOUNT_FROZEN");
        assertThat(body.get("messageZh").asString())
                .isEqualTo("账户已冻结，暂不能开启自动交易，请先解冻账户");
        assertThat(result.getResponse().getContentAsString(StandardCharsets.UTF_8))
                .contains("ACCOUNT_FROZEN");
    }

    private String taskViewStatus(String token, String taskPublicId) throws Exception {
        MvcResult result = mockMvc.perform(get("/api/v1/trade-tasks/" + taskPublicId)
                        .header(HttpHeaders.AUTHORIZATION, bearer(token)))
                .andReturn();
        assertThat(result.getResponse().getStatus()).isEqualTo(200);
        return body(result).get("status").asString();
    }

    private void assertStillWaiting(Future<?> future, String label) throws Exception {
        try {
            future.get(MUST_STILL_WAIT_SECONDS, TimeUnit.SECONDS);
        } catch (TimeoutException expected) {
            return;
        } catch (ExecutionException ex) {
            throw new AssertionError(label + " finished with error instead of waiting", ex.getCause());
        }
        throw new AssertionError(label + " completed while the coordination/task lock was held");
    }

    private void backdateEnabledLogs(Long taskId, Instant at) {
        jdbcTemplate.update(
                "update trade_task_logs set created_at = ? "
                        + "where trade_task_id = ? and event in ('ENABLED', 'RESUMED')",
                Timestamp.from(at), taskId);
    }

    private TradeTask taskByPublicId(String publicId) {
        return tradeTaskRepository.findByPublicId(UUID.fromString(publicId)).orElseThrow();
    }

    private Account accountByPublicId(String publicId) {
        return accountRepository.findByPublicId(UUID.fromString(publicId)).orElseThrow();
    }

    private StrategySubscription subscriptionById(Long id) {
        return subscriptionRepository.findById(id)
                .orElseThrow(() -> new AssertionError("订阅不存在: " + id));
    }

    private static String executionField(StrategySubscription subscription, String key) {
        Map<String, Object> execution = subscription.getExecutionJson();
        if (execution == null) {
            return null;
        }
        Object value = execution.get(key);
        return value == null ? null : String.valueOf(value);
    }

    private List<Order> ordersOfTask(Long taskId) {
        return orderRepository.findByTradeTaskId(taskId);
    }

    private List<Order> ordersOfAccount(Long accountId) {
        return orderRepository.findByAccountIdOrderByCreatedAtDesc(accountId);
    }

    private List<Fill> fillsOfTask(Long taskId) {
        List<Long> orderIds = ordersOfTask(taskId).stream().map(Order::getId).toList();
        return orderIds.isEmpty() ? List.of() : fillRepository.findByOrderIdIn(orderIds);
    }

    private List<Fill> fillsOfAccount(Long accountId) {
        List<Long> orderIds = ordersOfAccount(accountId).stream().map(Order::getId).toList();
        return orderIds.isEmpty() ? List.of() : fillRepository.findByOrderIdIn(orderIds);
    }

    private List<Position> positionsOfAccount(Long accountId) {
        return positionRepository.findByAccountIdOrderByInstrumentIdAsc(accountId);
    }

    /** 运行日志按 id 升序（同事务内日志时间可能相同，按 id 才是确定的事件顺序）。 */
    private List<String> eventsByIdAsc(Long taskId) {
        return tradeTaskLogRepository.findByTradeTaskIdIn(List.of(taskId)).stream()
                .sorted(Comparator.comparing(TradeTaskLog::getId))
                .map(TradeTaskLog::getEvent)
                .toList();
    }

    private int taskLogCount(Long taskId) {
        Integer count = jdbcTemplate.queryForObject(
                "select count(*) from trade_task_logs where trade_task_id = ?",
                Integer.class, taskId);
        return count == null ? 0 : count;
    }

    private List<PositionPlan> plansOfTask(Long taskId) {
        return planRepository.findByTradeTaskId(
                        taskId, PageRequest.of(0, 20, Sort.by(Sort.Direction.DESC, "createdAt", "id")))
                .getContent();
    }

    private String subscriptionStatusOf(TradeTask task) {
        return subscriptionById(task.getSubscriptionId()).getStatus();
    }

    private String executionModeOf(TradeTask task) {
        return executionModeService
                .resolve(task.getAccountId(), task.getStrategyId(), task.getInstrumentId())
                .getMode();
    }

    private String latestFreezeAuditDetail(UserContext ctx, String accountPublicId) {
        List<PaperAudit> audits = paperAuditRepository
                .findByUserIdAndAccountPublicId(
                        ctx.userId(), UUID.fromString(accountPublicId),
                        PageRequest.of(0, 20, Sort.by(Sort.Direction.DESC, "id")))
                .getContent();
        return audits.stream()
                .filter(audit -> "FREEZE".equals(audit.getAction()))
                .findFirst()
                .map(PaperAudit::getDetail)
                .orElseThrow(() -> new AssertionError("未找到 FREEZE 审计"));
    }

    /** 送一条新鲜合法信号并用真实轮询器处理：信号 bar 收盘在 now − (offset − 300) 秒。 */
    private void sendFreshSignalAndPoll(TradeTask task, long barOpenOffsetSeconds) {
        saveFreshSignal(task, barOpenOffsetSeconds);
        poller.pollOnce();
    }

    private Signal saveFreshSignal(TradeTask task, long barOpenOffsetSeconds) {
        freshCursorAtHead();
        Instant barOpen = Instant.now().minusSeconds(barOpenOffsetSeconds);
        seedCandle(task.getInstrumentId(), task.getBarInterval(), barOpen, 100);
        return signalRepository.save(new Signal(
                task.getStrategyId(), null, task.getSubscriptionId(),
                task.getInstrumentId(), task.getBarInterval(), "BUY", BigDecimal.ONE, barOpen,
                Map.of("stop", "93", "target", "121"),
                "r11-freeze-legacy-import-test", Instant.now()));
    }

    private void freshCursorAtHead() {
        long maxId = signalRepository.findFirstByOrderByIdDesc().map(Signal::getId).orElse(0L);
        ExecutionTaskCursor cursor = cursorRepository.findById(CURSOR_NAME)
                .orElseGet(() -> ExecutionTaskCursor.of(CURSOR_NAME, 0L));
        cursor.advance(maxId);
        cursorRepository.save(cursor);
    }

    private void resetCursorBefore(long signalId) {
        ExecutionTaskCursor cursor = cursorRepository.findById(CURSOR_NAME).orElseThrow();
        cursor.setLastId(Math.max(0L, signalId - 1));
        cursorRepository.save(cursor);
    }

    private String jsonField(MvcResult result, String field) throws Exception {
        JsonNode value = body(result).get(field);
        if (value == null || value.isNull()) {
            throw new IllegalStateException("Field not found: " + field
                    + " in " + result.getResponse().getContentAsString(StandardCharsets.UTF_8));
        }
        return value.asString();
    }

    private JsonNode body(MvcResult result) throws Exception {
        return jsonMapper.readTree(result.getResponse().getContentAsString(StandardCharsets.UTF_8));
    }

    private static BigDecimal decimal(JsonNode node) {
        if (node == null || node.isNull()) {
            return null;
        }
        return node.isString() ? new BigDecimal(node.asString()) : node.decimalValue();
    }

    // ------------------------------------------------------------------
    // r11d2 成交帮助：真实 Python 执行引擎（无可用解释器时该用例跳过，不做手写落库）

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
        try (Connection connection = jdbcTemplate.getDataSource().getConnection()) {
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

    private void runPythonFill(Path repoRoot, Path python, Order order) throws Exception {
        Path scriptDir = repoRoot.resolve("runtime/python");
        Path output = Files.createTempFile("r11-python-fill-", ".log");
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
                throw new AssertionError("R11d Python 执行引擎超时");
            }
            if (process.exitValue() != 0) {
                throw new AssertionError("R11d Python 执行引擎失败 exit=" + process.exitValue()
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
