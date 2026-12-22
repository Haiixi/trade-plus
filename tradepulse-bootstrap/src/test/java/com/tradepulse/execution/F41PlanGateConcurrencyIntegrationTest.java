package com.tradepulse.execution;

import static org.assertj.core.api.Assertions.assertThat;

import java.math.BigDecimal;
import java.time.Instant;
import java.util.Collection;
import java.util.List;
import java.util.UUID;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.ExecutionException;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import java.util.concurrent.Future;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.TimeoutException;
import java.util.concurrent.atomic.AtomicInteger;
import java.util.function.BooleanSupplier;

import org.junit.jupiter.api.AfterAll;
import org.junit.jupiter.api.AfterEach;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import org.mockito.Mockito;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.context.annotation.Import;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.test.context.DynamicPropertyRegistry;
import org.springframework.test.context.DynamicPropertySource;
import org.springframework.test.context.bean.override.mockito.MockitoSpyBean;

import com.tradepulse.execution.domain.OrderSubmitIntent;
import com.tradepulse.execution.repo.OrderSubmitIntentRepository;
import com.tradepulse.execution.support.DeepcoinTestServer;
import com.tradepulse.execution.support.RealExecutionFixtureService;
import com.tradepulse.execution.support.RealExecutionFixtureService.Fixture;
import com.tradepulse.paper.domain.Order;
import com.tradepulse.paper.repo.OrderRepository;
import com.tradepulse.position.domain.PositionPlan;
import com.tradepulse.position.domain.StrategyAllocation;
import com.tradepulse.position.dto.response.PlanViews;
import com.tradepulse.position.repo.PositionPlanRepository;
import com.tradepulse.position.repo.StrategyAllocationRepository;
import com.tradepulse.position.service.OrderTokenStore;
import com.tradepulse.position.service.PositionPlanService;
import com.tradepulse.position.service.TradePlanOpeningGuard;
import com.tradepulse.strategy.domain.Strategy;
import com.tradepulse.trade.domain.TradeTask;
import com.tradepulse.trade.dto.request.EnableTradeTaskRequest;
import com.tradepulse.trade.dto.response.EnableTradeTaskResponse;
import com.tradepulse.trade.dto.response.TradeTaskView;
import com.tradepulse.trade.repo.TradeTaskRepository;
import com.tradepulse.trade.service.TradeTaskLock;
import com.tradepulse.trade.service.TradeTaskService;
import com.tradepulse.web.ApiException;

/**
 * 第 26 轮 F-41 并发集成测试：真实 PostgreSQL + SpringBootTest。
 *
 * <p>覆盖：计划开仓执行必须先取得账户/桶门再进入开仓守卫的交易行锁，与 disable（先门后交易行锁）
 * 线性化；门后任务已关闭或桶归属变化必须失败关闭且零订单/零外部写；反向只平仓分支不取门、
 * 不调用开仓守卫。所有交错使用 latch / spy 屏障 / pg_stat_activity 轮询，不使用 sleep 或固定延时。
 */
@SpringBootTest
@Import(RealExecutionFixtureService.class)
class F41PlanGateConcurrencyIntegrationTest {

    private static final String INTERNAL_TOKEN = "r26-f41-internal-token";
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
    private TradeTaskService tradeTaskService;
    @Autowired
    private OrderTokenStore tokenStore;
    @Autowired
    private PositionPlanRepository planRepository;
    @Autowired
    private StrategyAllocationRepository allocationRepository;
    @Autowired
    private OrderRepository orderRepository;
    @Autowired
    private OrderSubmitIntentRepository intentRepository;
    @Autowired
    private TradeTaskRepository taskRepository;
    @Autowired
    private JdbcTemplate jdbcTemplate;

    @MockitoSpyBean
    private TradeTaskLock tradeTaskLock;
    @MockitoSpyBean
    private ExecutionBucketGate bucketGate;
    @MockitoSpyBean
    private TradePlanOpeningGuard openingGuard;

    @BeforeEach
    void resetServer() {
        DEEPCOIN.reset();
    }

    @AfterEach
    void cleanup() {
        DEEPCOIN.reset();
        Mockito.reset(tradeTaskLock, bucketGate, openingGuard);
    }

    // ------------------------------------------------------------------
    // helpers

    private Fixture newFixture() {
        DEEPCOIN.reset();
        Fixture f = fixtures.newRealFixture(BTC, "100000", "60000", true, true);
        fixtures.prepareFreshCandle(BTC, "1h", new BigDecimal("100000"));
        return f;
    }

    private PositionPlan approveRealPlan(Fixture f, String side, String qty) {
        String input = "{\"side\":\"" + side + "\",\"entry\":\"100000\",\"leverage\":5,"
                + "\"period\":\"INTRADAY\"}";
        String computed = "{\"qty\":\"" + qty + "\",\"notional\":\"1000\"}";
        PositionPlan plan = PositionPlan.draft(
                f.user().getId(), f.account().getId(), BTC, "ZONE", input, computed,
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

    private String issueToken(Fixture f, String side, String qty) {
        return tokenStore.issue(
                f.user().getId(), f.account().getId(), BTC, side,
                new BigDecimal(qty), new BigDecimal("100000"));
    }

    private static void awaitLatch(CountDownLatch latch, String description, long timeoutSeconds) {
        try {
            if (!latch.await(timeoutSeconds, TimeUnit.SECONDS)) {
                throw new AssertionError("等待超时：" + description);
            }
        } catch (InterruptedException ex) {
            Thread.currentThread().interrupt();
            throw new AssertionError("等待被中断：" + description, ex);
        }
    }

    private static ExecutorService namedPool(String name) {
        return Executors.newSingleThreadExecutor(r -> new Thread(r, name));
    }

    private static String awaitDetection(
            String description,
            BooleanSupplier newPathSignal,
            String newPathLabel,
            BooleanSupplier oldPathSignal,
            String oldPathLabel) {
        long deadline = System.nanoTime() + TimeUnit.SECONDS.toNanos(15);
        while (System.nanoTime() < deadline) {
            if (newPathSignal.getAsBoolean()) {
                return newPathLabel;
            }
            if (oldPathSignal.getAsBoolean()) {
                return oldPathLabel;
            }
            Thread.onSpinWait();
        }
        throw new AssertionError("等待条件超时：" + description);
    }

    private boolean hasPgLockWait(String queryLike) {
        Long count = jdbcTemplate.queryForObject(
                "select count(*) from pg_stat_activity where wait_event_type = 'Lock' "
                        + "and query ilike ?",
                Long.class, queryLike);
        return count != null && count > 0;
    }

    private record Outcome<T>(T value, Throwable failure) {
    }

    private static <T> Outcome<T> awaitFuture(Future<T> future, String description) {
        try {
            return new Outcome<>(future.get(30, TimeUnit.SECONDS), null);
        } catch (ExecutionException ex) {
            return new Outcome<>(null, ex.getCause());
        } catch (TimeoutException ex) {
            return new Outcome<>(null, new AssertionError(description + " 超时 30 秒"));
        } catch (InterruptedException ex) {
            Thread.currentThread().interrupt();
            return new Outcome<>(null, new AssertionError(description + " 等待被中断", ex));
        }
    }

    private static String failureSummary(Throwable failure) {
        if (failure == null) {
            return "none";
        }
        String raw = failure.getClass().getName() + ": " + failure.getMessage();
        if (failure.getCause() != null) {
            raw += " <- " + failure.getCause().getClass().getName() + ": "
                    + failure.getCause().getMessage();
        }
        raw = raw.replaceAll("postgresql://[^\\s\"']+", "postgresql://<redacted>");
        raw = raw.replaceAll("jdbc:[^\\s\"']+", "jdbc:<redacted>");
        return raw.length() > 600 ? raw.substring(0, 600) : raw;
    }

    // ------------------------------------------------------------------
    // 1. 计划执行先持门后交易行锁，与 disable 线性化；旧实现（先任务行锁后门）会超时/死锁

    @Test
    void planExecuteHoldingGateFirst_linearizesWithDisable_noLockTimeoutOrPartialState()
            throws Exception {
        Fixture f = newFixture();
        PositionPlan plan = approveRealPlan(f, "LONG", "0.01");
        String token = issueToken(f, "LONG", "0.01");

        CountDownLatch planHoldsTaskLock = new CountDownLatch(1);
        CountDownLatch releasePlan = new CountDownLatch(1);
        CountDownLatch disableEntered = new CountDownLatch(1);
        Mockito.doAnswer(invocation -> {
            String thread = Thread.currentThread().getName();
            if ("plan-exec".equals(thread)) {
                invocation.callRealMethod();
                planHoldsTaskLock.countDown();
                awaitLatch(releasePlan, "releasePlan", 20);
                return null;
            }
            if ("disable".equals(thread)) {
                disableEntered.countDown();
            }
            return invocation.callRealMethod();
        }).when(tradeTaskLock).lock(Mockito.any(TradeTask.class));

        ExecutorService planPool = namedPool("plan-exec");
        ExecutorService disablePool = namedPool("disable");
        try {
            Future<PlanViews.Plan> planFuture = planPool.submit(
                    () -> positionPlanService.execute(
                            f.principal(), plan.getPublicId().toString(), token));
            awaitLatch(planHoldsTaskLock, "计划线程持有交易行锁", 15);

            Future<TradeTaskView> disableFuture = disablePool.submit(
                    () -> tradeTaskService.disable(
                            f.principal(), f.task().getPublicId().toString(), false));

            String detection = awaitDetection(
                    "disable 到达旧实现任务行锁或新实现咨询门等待",
                    () -> hasPgLockWait("%pg_advisory_xact_lock%"),
                    "pg_advisory_lock_wait",
                    () -> disableEntered.getCount() == 0,
                    "disable_entered_task_lock");
            System.out.println("R26 F41 T1 detection=" + detection
                    + " disableEntered=" + (disableEntered.getCount() == 0)
                    + " pgAdvisoryWait=" + hasPgLockWait("%pg_advisory_xact_lock%"));

            releasePlan.countDown();
            Outcome<PlanViews.Plan> planOutcome = awaitFuture(planFuture, "plan execute");
            Outcome<TradeTaskView> disableOutcome = awaitFuture(disableFuture, "disable");

            TradeTask reloaded = taskRepository.findById(f.task().getId()).orElse(null);
            List<Order> orders = orderRepository.findByTradeTaskId(f.task().getId());
            List<OrderSubmitIntent> intents =
                    intentRepository.findByTradeTaskId(f.task().getId());
            System.out.println("R26 F41 T1 outcomes plan="
                    + (planOutcome.value() == null ? "FAIL" : planOutcome.value().status())
                    + " planFailure=" + failureSummary(planOutcome.failure())
                    + " disable=" + (disableOutcome.failure() == null ? "OK" : "FAIL")
                    + " disableFailure=" + failureSummary(disableOutcome.failure())
                    + " taskEnabled=" + (reloaded == null ? null : reloaded.isEnabled())
                    + " orders=" + orders.stream()
                            .map(o -> o.getStatus() + ":" + o.getClientOrderId()).toList()
                    + " intents=" + intents.stream()
                            .map(OrderSubmitIntent::getState).toList()
                    + " tradeWrites=" + DEEPCOIN.tradeWriteRequests());

            assertThat(planOutcome.failure())
                    .as("计划执行必须线性化完成，不能锁超时/死锁；planFailure=%s",
                            failureSummary(planOutcome.failure()))
                    .isNull();
            assertThat(disableOutcome.failure())
                    .as("disable 必须线性化完成，不能锁超时/死锁；disableFailure=%s",
                            failureSummary(disableOutcome.failure()))
                    .isNull();
            assertThat(planOutcome.value()).isNotNull();
            assertThat(planOutcome.value().status()).isEqualTo("EXECUTED");
            assertThat(reloaded).isNotNull();
            assertThat(reloaded.isEnabled()).isFalse();

            assertThat(orders).as("计划执行应只产生一笔订单，且经 disable 后无半成品 NEW 单").hasSize(1);
            Order order = orders.get(0);
            assertThat(order.getClientOrderId()).isEqualTo("plan-" + plan.getPublicId());
            assertThat(order.getStatus()).isEqualTo("CANCELLED");
            assertThat(intents).hasSize(1);
            assertThat(intents.get(0).getState()).isEqualTo(OrderSubmitIntent.STATE_CANCELED);
            assertThat(DEEPCOIN.tradeWriteRequests()).isZero();
        } finally {
            releasePlan.countDown();
            planPool.shutdownNow();
            disablePool.shutdownNow();
        }
    }

    // ------------------------------------------------------------------
    // 2. 计划等待门期间任务被 disable；门后 openingGuard 必须拦截且不下单

    @Test
    void taskDisabledAfterPlanWaitsAtGate_rejectedByOpeningGuard_noOrder() throws Exception {
        Fixture f = newFixture();
        PositionPlan plan = approveRealPlan(f, "LONG", "0.01");
        String token = issueToken(f, "LONG", "0.01");

        CountDownLatch planAtGate = new CountDownLatch(1);
        CountDownLatch releasePlan = new CountDownLatch(1);
        Mockito.clearInvocations(bucketGate, openingGuard);
        Mockito.doAnswer(invocation -> {
            if ("plan-gate".equals(Thread.currentThread().getName())) {
                planAtGate.countDown();
                awaitLatch(releasePlan, "releasePlan", 20);
            }
            return invocation.callRealMethod();
        }).when(bucketGate).lockAll(Mockito.anyCollection());

        ExecutorService planPool = namedPool("plan-gate");
        try {
            Future<PlanViews.Plan> planFuture = planPool.submit(
                    () -> positionPlanService.execute(
                            f.principal(), plan.getPublicId().toString(), token));
            awaitLatch(planAtGate, "计划线程停在取门之前", 15);

            TradeTaskView disabled = tradeTaskService.disable(
                    f.principal(), f.task().getPublicId().toString(), false);
            assertThat(disabled.enabled()).isFalse();
            assertThat(taskRepository.findById(f.task().getId()).orElseThrow().isEnabled()).isFalse();

            releasePlan.countDown();
            Outcome<PlanViews.Plan> planOutcome = awaitFuture(planFuture, "plan execute");
            System.out.println("R26 F41 T2 planFailure=" + failureSummary(planOutcome.failure())
                    + " taskEnabled="
                    + taskRepository.findById(f.task().getId()).orElseThrow().isEnabled()
                    + " orders=" + orderRepository.findByTradeTaskId(f.task().getId()).size()
                    + " tradeWrites=" + DEEPCOIN.tradeWriteRequests());

            assertThat(planOutcome.failure()).isInstanceOf(ApiException.class);
            ApiException api = (ApiException) planOutcome.failure();
            assertThat(api.getHttpStatus().value()).isEqualTo(409);
            String message = String.valueOf(api.getMessage()) + " "
                    + String.valueOf(api.getMessageZh());
            assertThat(message).contains("交易已关闭");
            Mockito.verify(openingGuard, Mockito.atLeastOnce())
                    .openingBlockReason(Mockito.any(PositionPlan.class));
            assertThat(orderRepository.findByTradeTaskId(f.task().getId())).isEmpty();
            assertThat(orderRepository.findByClientOrderId("plan-" + plan.getPublicId())).isEmpty();
            assertThat(DEEPCOIN.tradeWriteRequests()).isZero();
        } finally {
            releasePlan.countDown();
            planPool.shutdownNow();
        }
    }

    // ------------------------------------------------------------------
    // 3. 计划等待门期间交易桶归属变更；门后必须失败关闭且零订单

    @Test
    void bucketAttributionChangedWhileWaitingAtGate_failsClosedNoOrder() throws Exception {
        Fixture f = newFixture();
        PositionPlan plan = approveRealPlan(f, "LONG", "0.01");
        String token = issueToken(f, "LONG", "0.01");
        Strategy newStrategy = fixtures.newStrategy(f.user(), BTC);
        StrategyAllocation newBucket = allocationRepository.saveAndFlush(StrategyAllocation.of(
                f.user().getId(), f.account().getId(), newStrategy.getId(),
                new BigDecimal("60000"), null));

        CountDownLatch planAtGate = new CountDownLatch(1);
        CountDownLatch releasePlan = new CountDownLatch(1);
        Mockito.doAnswer(invocation -> {
            if ("plan-gate".equals(Thread.currentThread().getName())) {
                planAtGate.countDown();
                awaitLatch(releasePlan, "releasePlan", 20);
            }
            return invocation.callRealMethod();
        }).when(bucketGate).lockAll(Mockito.anyCollection());

        ExecutorService planPool = namedPool("plan-gate");
        ExecutorService jdbcPool = namedPool("attribution-update");
        try {
            Future<PlanViews.Plan> planFuture = planPool.submit(
                    () -> positionPlanService.execute(
                            f.principal(), plan.getPublicId().toString(), token));
            awaitLatch(planAtGate, "计划线程停在取门之前", 15);

            Future<Integer> updateFuture = jdbcPool.submit(() -> jdbcTemplate.update(
                    "update trade_tasks set allocation_id = ? where id = ?",
                    newBucket.getId(), f.task().getId()));
            int updated;
            try {
                updated = updateFuture.get(15, TimeUnit.SECONDS);
            } catch (TimeoutException ex) {
                throw new AssertionError("交易归属更新被阻塞：计划在取门前持有了交易行锁（旧实现）", ex);
            }
            assertThat(updated).isEqualTo(1);

            releasePlan.countDown();
            Outcome<PlanViews.Plan> planOutcome = awaitFuture(planFuture, "plan execute");
            System.out.println("R26 F41 T3 planFailure=" + failureSummary(planOutcome.failure())
                    + " allocationId=" + taskRepository.findById(f.task().getId())
                            .orElseThrow().getAllocationId()
                    + " orders=" + orderRepository.findByTradeTaskId(f.task().getId()).size()
                    + " tradeWrites=" + DEEPCOIN.tradeWriteRequests());

            assertThat(planOutcome.failure()).isInstanceOf(ApiException.class);
            ApiException api = (ApiException) planOutcome.failure();
            assertThat(api.getHttpStatus().value()).isEqualTo(409);
            assertThat(orderRepository.findByTradeTaskId(f.task().getId())).isEmpty();
            assertThat(orderRepository.findByClientOrderId("plan-" + plan.getPublicId())).isEmpty();
            assertThat(DEEPCOIN.tradeWriteRequests()).isZero();
        } finally {
            releasePlan.countDown();
            planPool.shutdownNow();
            jdbcPool.shutdownNow();
        }
    }

    // ------------------------------------------------------------------
    // 4. 反向只平仓分支不取桶门、不调用开仓守卫、不锁交易行；复用既有待成交平仓单

    @Test
    void closeOnlyBranchDoesNotAcquireBucketGateOrOpeningGuard() {
        Fixture f = newFixture();
        fixtures.seedPosition(f, "LONG", "5", "100000", 5, "100");

        Instant now = Instant.now();
        Order pendingClose = new Order(
                UUID.randomUUID(), f.account().getId(), BTC, "SELL",
                new BigDecimal("0.01"), new BigDecimal("100000"), "NEW", "LIVE",
                "close-" + UUID.randomUUID(), now, now);
        pendingClose.setOrderType("MARKET");
        pendingClose.setTradeTaskId(f.task().getId());
        pendingClose.setAllocationId(f.allocation().getId());
        pendingClose.setConnectionId(f.connection().getId());
        pendingClose.setVenue("DEEPCOIN");
        pendingClose.setDirection("LONG");
        pendingClose.setPositionEffect("CLOSE");
        pendingClose.setLeverage(5);
        pendingClose.setStrategyId(f.strategy().getId());
        pendingClose = orderRepository.saveAndFlush(pendingClose);

        PositionPlan plan = approveRealPlan(f, "SHORT", "0.01");
        String token = issueToken(f, "SHORT", "0.01");
        Mockito.clearInvocations(bucketGate, openingGuard, tradeTaskLock);

        PlanViews.Plan executed = positionPlanService.execute(
                f.principal(), plan.getPublicId().toString(), token);
        System.out.println("R26 F41 T4 status=" + executed.status()
                + " note=" + executed.executionNote()
                + " orderPublicId=" + executed.orderPublicId()
                + " tradeWrites=" + DEEPCOIN.tradeWriteRequests());

        assertThat(executed.status()).isEqualTo("EXECUTED");
        assertThat(executed.executionNote()).contains("反向信号：仅平仓");
        assertThat(executed.orderPublicId()).isEqualTo(pendingClose.getPublicId().toString());
        assertThat(planRepository.findById(plan.getId()).orElseThrow().getStatus())
                .isEqualTo("EXECUTED");
        Mockito.verify(openingGuard, Mockito.never())
                .openingBlockReason(Mockito.any(PositionPlan.class));
        Mockito.verify(bucketGate, Mockito.never())
                .lockAll(Mockito.<Collection<ExecutionBucketGate.BucketKey>>any());
        Mockito.verify(tradeTaskLock, Mockito.never()).lock(Mockito.any(TradeTask.class));
        assertThat(orderRepository.findByTradeTaskId(f.task().getId())).hasSize(1);
        assertThat(DEEPCOIN.tradeWriteRequests()).isZero();
    }

    // ------------------------------------------------------------------
    // 5. R27 F41 T1：enable 先持门暂停 → 计划在咨询门等待（不先锁业务行）→ 放行后门后重读执行

    @Test
    void enableHoldsGateFirst_planWaitsAtGateThenExecutes() throws Exception {
        Fixture f = newFixture();
        PositionPlan plan = approveRealPlan(f, "LONG", "0.01");
        String token = issueToken(f, "LONG", "0.01");

        CountDownLatch gateHeldByEnable = new CountDownLatch(1);
        CountDownLatch releaseEnable = new CountDownLatch(1);
        AtomicInteger planTaskLockCalls = new AtomicInteger();

        Mockito.doAnswer(invocation -> {
            if ("r27-enable".equals(Thread.currentThread().getName())) {
                invocation.callRealMethod();
                gateHeldByEnable.countDown();
                awaitLatch(releaseEnable, "releaseEnable", 20);
                return null;
            }
            return invocation.callRealMethod();
        }).when(bucketGate).lockAll(Mockito.anyCollection());
        Mockito.doAnswer(invocation -> {
            if ("r27-plan".equals(Thread.currentThread().getName())) {
                planTaskLockCalls.incrementAndGet();
            }
            return invocation.callRealMethod();
        }).when(tradeTaskLock).lock(Mockito.any(TradeTask.class));

        ExecutorService enablePool = namedPool("r27-enable");
        ExecutorService planPool = namedPool("r27-plan");
        try {
            Future<EnableTradeTaskResponse> enableFuture = enablePool.submit(
                    () -> tradeTaskService.enable(
                            f.principal(), f.task().getPublicId().toString(),
                            new EnableTradeTaskRequest(true)));
            awaitLatch(gateHeldByEnable, "enable 已持有账户/桶门并暂停", 20);

            Future<PlanViews.Plan> planFuture = planPool.submit(
                    () -> positionPlanService.execute(
                            f.principal(), plan.getPublicId().toString(), token));

            String detection = awaitDetection(
                    "计划到达旧实现任务行锁/咨询门等待",
                    () -> hasPgLockWait("%pg_advisory_xact_lock%"),
                    "pg_advisory_lock_wait",
                    planFuture::isDone,
                    "plan_done_early");
            int planTaskLockCallsBeforeRelease = planTaskLockCalls.get();
            boolean planDoneWhileEnablePaused = planFuture.isDone();
            System.out.println("R27 F41 T1 beforeRelease detection=" + detection
                    + " planTaskLockCallsBeforeRelease=" + planTaskLockCallsBeforeRelease
                    + " planDoneWhileEnablePaused=" + planDoneWhileEnablePaused
                    + " enableDoneWhilePaused=" + enableFuture.isDone());

            releaseEnable.countDown();
            Outcome<EnableTradeTaskResponse> enableOutcome = awaitFuture(enableFuture, "enable");
            Outcome<PlanViews.Plan> planOutcome = awaitFuture(planFuture, "plan execute");

            TradeTask reloaded = taskRepository.findById(f.task().getId()).orElse(null);
            StrategyAllocation allocation =
                    allocationRepository.findById(f.allocation().getId()).orElse(null);
            List<Order> orders = orderRepository.findByTradeTaskId(f.task().getId());
            List<OrderSubmitIntent> intents =
                    intentRepository.findByTradeTaskId(f.task().getId());
            EnableTradeTaskResponse enableResponse = enableOutcome.value();
            System.out.println("R27 F41 T1 detection=" + detection
                    + " planTaskLockCallsBeforeRelease=" + planTaskLockCallsBeforeRelease
                    + " planTaskLockCallsFinal=" + planTaskLockCalls.get()
                    + " planDoneWhileEnablePaused=" + planDoneWhileEnablePaused
                    + " enableOutcome=" + (enableOutcome.failure() == null ? "OK" : "FAIL")
                    + " enableFailure=" + failureSummary(enableOutcome.failure())
                    + " enableOk=" + (enableResponse == null ? null : enableResponse.ok())
                    + " enableEnabled=" + (enableResponse == null || enableResponse.task() == null
                            ? null : enableResponse.task().enabled())
                    + " enableFailures=" + (enableResponse == null ? null : enableResponse.failures())
                    + " planStatus=" + (planOutcome.value() == null ? "FAIL" : planOutcome.value().status())
                    + " planFailure=" + failureSummary(planOutcome.failure())
                    + " taskEnabled=" + (reloaded == null ? null : reloaded.isEnabled())
                    + " taskSuspendedReason=" + (reloaded == null ? null : reloaded.getSuspendedReason())
                    + " allocationStatus=" + (allocation == null ? null : allocation.getStatus())
                    + " allocationAmount=" + (allocation == null
                            ? null : allocation.getAllocatedAmount().toPlainString())
                    + " orders=" + orders.stream()
                            .map(o -> o.getStatus() + ":" + o.getClientOrderId()).toList()
                    + " orderCount=" + orders.size()
                    + " intents=" + intents.stream().map(OrderSubmitIntent::getState).toList()
                    + " intentCount=" + intents.size()
                    + " tradeWrites=" + DEEPCOIN.tradeWriteRequests());

            assertThat(detection)
                    .as("计划必须先在账户/桶咨询门等待，不允许先持业务行锁；detection=%s", detection)
                    .isEqualTo("pg_advisory_lock_wait");
            assertThat(planOutcome.failure())
                    .as("enable 先持门时计划执行必须门后重读完成，不能锁超时/死锁；planFailure=%s",
                            failureSummary(planOutcome.failure()))
                    .isNull();
            assertThat(enableOutcome.failure())
                    .as("enable 必须线性化完成，不能锁超时/死锁；enableFailure=%s",
                            failureSummary(enableOutcome.failure()))
                    .isNull();
            assertThat(planOutcome.value()).isNotNull();
            assertThat(planOutcome.value().status()).isEqualTo("EXECUTED");
            assertThat(enableResponse).isNotNull();
            assertThat(enableResponse.ok()).isTrue();
            assertThat(enableResponse.task()).isNotNull();
            assertThat(enableResponse.task().enabled()).isTrue();
            assertThat(planTaskLockCallsBeforeRelease)
                    .as("新实现计划在门前不得取得 trade_task 行锁")
                    .isZero();
            assertThat(reloaded).isNotNull();
            assertThat(reloaded.isEnabled()).isTrue();
            assertThat(reloaded.getSuspendedReason()).isNull();
            assertThat(allocation).isNotNull();
            assertThat(allocation.getStatus()).isEqualTo(StrategyAllocation.STATUS_ACTIVE);
            assertThat(allocation.getAllocatedAmount()).isEqualByComparingTo("60000");
            assertThat(orders).hasSize(1);
            assertThat(orders.get(0).getStatus()).isEqualTo("NEW");
            assertThat(orders.get(0).getClientOrderId()).isEqualTo("plan-" + plan.getPublicId());
            assertThat(intents).hasSize(1);
            assertThat(intents.get(0).getState()).isEqualTo(OrderSubmitIntent.STATE_PENDING);
            assertThat(DEEPCOIN.tradeWriteRequests()).isZero();
        } finally {
            releaseEnable.countDown();
            enablePool.shutdownNow();
            planPool.shutdownNow();
        }
    }

    // ------------------------------------------------------------------
    // 6. R27 F41 T2：计划先持门并持交易行锁暂停 → enable 在咨询门等待（不进入反向行锁）→ 线性化

    @Test
    void planHoldsGateFirst_enableWaitsAtGateThenSucceeds() throws Exception {
        Fixture f = newFixture();
        PositionPlan plan = approveRealPlan(f, "LONG", "0.01");
        String token = issueToken(f, "LONG", "0.01");

        CountDownLatch planHoldsTaskLock = new CountDownLatch(1);
        CountDownLatch releasePlan = new CountDownLatch(1);
        CountDownLatch enableEnteredTaskLock = new CountDownLatch(1);
        AtomicInteger enableEnteredTaskLockCount = new AtomicInteger();

        Mockito.doAnswer(invocation -> {
            String thread = Thread.currentThread().getName();
            if ("r27-plan".equals(thread)) {
                invocation.callRealMethod();
                planHoldsTaskLock.countDown();
                awaitLatch(releasePlan, "releasePlan", 20);
                return null;
            }
            if ("r27-enable".equals(thread)) {
                enableEnteredTaskLockCount.incrementAndGet();
                enableEnteredTaskLock.countDown();
            }
            return invocation.callRealMethod();
        }).when(tradeTaskLock).lock(Mockito.any(TradeTask.class));

        ExecutorService planPool = namedPool("r27-plan");
        ExecutorService enablePool = namedPool("r27-enable");
        try {
            Future<PlanViews.Plan> planFuture = planPool.submit(
                    () -> positionPlanService.execute(
                            f.principal(), plan.getPublicId().toString(), token));
            awaitLatch(planHoldsTaskLock, "计划线程已持门并持有交易行锁", 15);

            Future<EnableTradeTaskResponse> enableFuture = enablePool.submit(
                    () -> tradeTaskService.enable(
                            f.principal(), f.task().getPublicId().toString(),
                            new EnableTradeTaskRequest(true)));

            String detection = awaitDetection(
                    "enable 到达旧实现任务行锁或新实现咨询门等待",
                    () -> hasPgLockWait("%pg_advisory_xact_lock%"),
                    "pg_advisory_lock_wait",
                    () -> enableEnteredTaskLockCount.get() > 0,
                    "enable_entered_task_lock");
            int enableEnteredTaskLockCountBeforeRelease = enableEnteredTaskLockCount.get();
            boolean enableDoneWhilePlanPaused = enableFuture.isDone();
            boolean planDoneWhilePaused = planFuture.isDone();
            System.out.println("R27 F41 T2 beforeRelease detection=" + detection
                    + " enableEnteredTaskLockCountBeforeRelease="
                    + enableEnteredTaskLockCountBeforeRelease
                    + " enableEnteredTaskLockSignaled=" + (enableEnteredTaskLock.getCount() == 0)
                    + " enableDoneWhilePlanPaused=" + enableDoneWhilePlanPaused
                    + " planDoneWhilePaused=" + planDoneWhilePaused);

            releasePlan.countDown();
            Outcome<PlanViews.Plan> planOutcome = awaitFuture(planFuture, "plan execute");
            Outcome<EnableTradeTaskResponse> enableOutcome = awaitFuture(enableFuture, "enable");

            TradeTask reloaded = taskRepository.findById(f.task().getId()).orElse(null);
            StrategyAllocation allocation =
                    allocationRepository.findById(f.allocation().getId()).orElse(null);
            List<Order> orders = orderRepository.findByTradeTaskId(f.task().getId());
            List<OrderSubmitIntent> intents =
                    intentRepository.findByTradeTaskId(f.task().getId());
            EnableTradeTaskResponse enableResponse = enableOutcome.value();
            System.out.println("R27 F41 T2 detection=" + detection
                    + " enableEnteredTaskLockCountBeforeRelease="
                    + enableEnteredTaskLockCountBeforeRelease
                    + " enableEnteredTaskLockCountFinal=" + enableEnteredTaskLockCount.get()
                    + " enableDoneWhilePlanPaused=" + enableDoneWhilePlanPaused
                    + " planDoneWhilePaused=" + planDoneWhilePaused
                    + " planStatus=" + (planOutcome.value() == null ? "FAIL" : planOutcome.value().status())
                    + " planFailure=" + failureSummary(planOutcome.failure())
                    + " enableOutcome=" + (enableOutcome.failure() == null ? "OK" : "FAIL")
                    + " enableFailure=" + failureSummary(enableOutcome.failure())
                    + " enableOk=" + (enableResponse == null ? null : enableResponse.ok())
                    + " enableEnabled=" + (enableResponse == null || enableResponse.task() == null
                            ? null : enableResponse.task().enabled())
                    + " enableFailures=" + (enableResponse == null ? null : enableResponse.failures())
                    + " taskEnabled=" + (reloaded == null ? null : reloaded.isEnabled())
                    + " taskSuspendedReason=" + (reloaded == null ? null : reloaded.getSuspendedReason())
                    + " allocationStatus=" + (allocation == null ? null : allocation.getStatus())
                    + " allocationAmount=" + (allocation == null
                            ? null : allocation.getAllocatedAmount().toPlainString())
                    + " orders=" + orders.stream()
                            .map(o -> o.getStatus() + ":" + o.getClientOrderId()).toList()
                    + " orderCount=" + orders.size()
                    + " intents=" + intents.stream().map(OrderSubmitIntent::getState).toList()
                    + " intentCount=" + intents.size()
                    + " tradeWrites=" + DEEPCOIN.tradeWriteRequests());

            assertThat(detection)
                    .as("enable 必须先在账户/桶咨询门等待，不得进入反向交易行锁；detection=%s", detection)
                    .isEqualTo("pg_advisory_lock_wait");
            assertThat(enableEnteredTaskLockCountBeforeRelease)
                    .as("新实现 enable 在门外不得取得 trade_task 行锁")
                    .isZero();
            assertThat(planOutcome.failure())
                    .as("计划先持门时必须线性化完成，不能锁超时/死锁；planFailure=%s",
                            failureSummary(planOutcome.failure()))
                    .isNull();
            assertThat(enableOutcome.failure())
                    .as("enable 必须门后线性化完成，不能锁超时/死锁；enableFailure=%s",
                            failureSummary(enableOutcome.failure()))
                    .isNull();
            assertThat(planOutcome.value()).isNotNull();
            assertThat(planOutcome.value().status()).isEqualTo("EXECUTED");
            assertThat(enableResponse).isNotNull();
            assertThat(enableResponse.ok()).isTrue();
            assertThat(enableResponse.task()).isNotNull();
            assertThat(enableResponse.task().enabled()).isTrue();
            assertThat(reloaded).isNotNull();
            assertThat(reloaded.isEnabled()).isTrue();
            assertThat(reloaded.getSuspendedReason()).isNull();
            assertThat(allocation).isNotNull();
            assertThat(allocation.getStatus()).isEqualTo(StrategyAllocation.STATUS_ACTIVE);
            assertThat(allocation.getAllocatedAmount()).isEqualByComparingTo("60000");
            assertThat(orders).hasSize(1);
            assertThat(orders.get(0).getStatus()).isEqualTo("NEW");
            assertThat(orders.get(0).getClientOrderId()).isEqualTo("plan-" + plan.getPublicId());
            assertThat(intents).hasSize(1);
            assertThat(intents.get(0).getState()).isEqualTo(OrderSubmitIntent.STATE_PENDING);
            assertThat(DEEPCOIN.tradeWriteRequests()).isZero();
        } finally {
            releasePlan.countDown();
            planPool.shutdownNow();
            enablePool.shutdownNow();
        }
    }

    // ------------------------------------------------------------------
    // 7. R27 F41 T3：门前禁用（SHADOW/PAPER）任务，enable 持门后变更；计划等门后重读新状态并执行

    @Test
    void enableHoldsGateFirst_planWaitsAndObservesFreshEnabledTask() throws Exception {
        DEEPCOIN.reset();
        Fixture f = fixtures.newRealFixture(BTC, "100000", "60000", false, true);
        fixtures.prepareFreshCandle(BTC, "1h", new BigDecimal("100000"));
        int accountUpdated = jdbcTemplate.update(
                "update accounts set mode = 'PAPER' where id = ?", f.account().getId());
        int taskUpdated = jdbcTemplate.update(
                "update trade_tasks set execution_channel = 'SHADOW', execution_connection_id = null "
                        + "where id = ?",
                f.task().getId());
        assertThat(accountUpdated).isEqualTo(1);
        assertThat(taskUpdated).isEqualTo(1);
        PositionPlan plan = approveRealPlan(f, "LONG", "0.01");
        String token = issueToken(f, "LONG", "0.01");

        CountDownLatch gateHeldByEnable = new CountDownLatch(1);
        CountDownLatch releaseEnable = new CountDownLatch(1);
        AtomicInteger planTaskLockCalls = new AtomicInteger();

        Mockito.doAnswer(invocation -> {
            if ("r27-enable".equals(Thread.currentThread().getName())) {
                invocation.callRealMethod();
                gateHeldByEnable.countDown();
                awaitLatch(releaseEnable, "releaseEnable", 20);
                return null;
            }
            return invocation.callRealMethod();
        }).when(bucketGate).lockAll(Mockito.anyCollection());
        Mockito.doAnswer(invocation -> {
            if ("r27-plan".equals(Thread.currentThread().getName())) {
                planTaskLockCalls.incrementAndGet();
            }
            return invocation.callRealMethod();
        }).when(tradeTaskLock).lock(Mockito.any(TradeTask.class));

        ExecutorService enablePool = namedPool("r27-enable");
        ExecutorService planPool = namedPool("r27-plan");
        try {
            Future<EnableTradeTaskResponse> enableFuture = enablePool.submit(
                    () -> tradeTaskService.enable(
                            f.principal(), f.task().getPublicId().toString(),
                            new EnableTradeTaskRequest(true)));
            awaitLatch(gateHeldByEnable, "enable 已持有账户/桶门并暂停", 20);

            Future<PlanViews.Plan> planFuture = planPool.submit(
                    () -> positionPlanService.execute(
                            f.principal(), plan.getPublicId().toString(), token));

            String detection = awaitDetection(
                    "计划等待门后重读启用状态（旧实现直接按旧状态拒绝）",
                    () -> hasPgLockWait("%pg_advisory_xact_lock%"),
                    "pg_advisory_lock_wait",
                    planFuture::isDone,
                    "plan_done_early");
            int planTaskLockCallsBeforeRelease = planTaskLockCalls.get();
            boolean planDoneWhileEnablePaused = planFuture.isDone();
            System.out.println("R27 F41 T3 beforeRelease detection=" + detection
                    + " planTaskLockCallsBeforeRelease=" + planTaskLockCallsBeforeRelease
                    + " planDoneWhileEnablePaused=" + planDoneWhileEnablePaused
                    + " enableDoneWhilePaused=" + enableFuture.isDone());

            releaseEnable.countDown();
            Outcome<EnableTradeTaskResponse> enableOutcome = awaitFuture(enableFuture, "enable");
            Outcome<PlanViews.Plan> planOutcome = awaitFuture(planFuture, "plan execute");

            TradeTask reloaded = taskRepository.findById(f.task().getId()).orElse(null);
            StrategyAllocation allocation =
                    allocationRepository.findById(f.allocation().getId()).orElse(null);
            String subscriptionStatus = jdbcTemplate.queryForObject(
                    "select status from strategy_subscriptions where id = ?",
                    String.class, f.subscription().getId());
            List<Order> orders = orderRepository.findByTradeTaskId(f.task().getId());
            List<OrderSubmitIntent> intents =
                    intentRepository.findByTradeTaskId(f.task().getId());
            EnableTradeTaskResponse enableResponse = enableOutcome.value();
            System.out.println("R27 F41 T3 detection=" + detection
                    + " planTaskLockCallsBeforeRelease=" + planTaskLockCallsBeforeRelease
                    + " planTaskLockCallsFinal=" + planTaskLockCalls.get()
                    + " planDoneWhileEnablePaused=" + planDoneWhileEnablePaused
                    + " planStatus=" + (planOutcome.value() == null ? "FAIL" : planOutcome.value().status())
                    + " planFailure=" + failureSummary(planOutcome.failure())
                    + " planOrderPublicId="
                    + (planOutcome.value() == null ? null : planOutcome.value().orderPublicId())
                    + " enableOutcome=" + (enableOutcome.failure() == null ? "OK" : "FAIL")
                    + " enableFailure=" + failureSummary(enableOutcome.failure())
                    + " enableOk=" + (enableResponse == null ? null : enableResponse.ok())
                    + " enableEnabled=" + (enableResponse == null || enableResponse.task() == null
                            ? null : enableResponse.task().enabled())
                    + " enableFailures=" + (enableResponse == null ? null : enableResponse.failures())
                    + " taskEnabled=" + (reloaded == null ? null : reloaded.isEnabled())
                    + " taskSuspendedReason=" + (reloaded == null ? null : reloaded.getSuspendedReason())
                    + " subscriptionStatus=" + subscriptionStatus
                    + " allocationStatus=" + (allocation == null ? null : allocation.getStatus())
                    + " allocationAmount=" + (allocation == null
                            ? null : allocation.getAllocatedAmount().toPlainString())
                    + " orders=" + orders.stream()
                            .map(o -> o.getStatus() + ":" + o.getMode() + ":" + o.getClientOrderId())
                            .toList()
                    + " orderCount=" + orders.size()
                    + " intents=" + intents.stream().map(OrderSubmitIntent::getState).toList()
                    + " intentCount=" + intents.size()
                    + " tradeWrites=" + DEEPCOIN.tradeWriteRequests()
                    + " nonGetRequests=" + DEEPCOIN.nonGetRequests());

            assertThat(detection)
                    .as("计划必须先在咨询门等待，门后重读新启用状态；detection=%s", detection)
                    .isEqualTo("pg_advisory_lock_wait");
            assertThat(planTaskLockCallsBeforeRelease)
                    .as("新实现计划在门前不得取得 trade_task 行锁")
                    .isZero();
            assertThat(planOutcome.failure())
                    .as("计划必须门后重读 enabled=true 并执行，不能按旧状态拒绝；planFailure=%s",
                            failureSummary(planOutcome.failure()))
                    .isNull();
            assertThat(enableOutcome.failure())
                    .as("enable 必须线性化完成；enableFailure=%s",
                            failureSummary(enableOutcome.failure()))
                    .isNull();
            assertThat(planOutcome.value()).isNotNull();
            assertThat(planOutcome.value().status()).isEqualTo("EXECUTED");
            assertThat(planOutcome.value().orderPublicId()).isNotNull();
            assertThat(enableResponse).isNotNull();
            assertThat(enableResponse.ok()).isTrue();
            assertThat(enableResponse.task()).isNotNull();
            assertThat(enableResponse.task().enabled()).isTrue();
            assertThat(reloaded).isNotNull();
            assertThat(reloaded.isEnabled()).isTrue();
            assertThat(reloaded.getSuspendedReason()).isNull();
            assertThat(subscriptionStatus).isEqualTo("ACTIVE");
            assertThat(allocation).isNotNull();
            assertThat(allocation.getStatus()).isEqualTo(StrategyAllocation.STATUS_ACTIVE);
            assertThat(allocation.getAllocatedAmount()).isEqualByComparingTo("60000");
            assertThat(orders).hasSize(1);
            assertThat(orders.get(0).getStatus()).isEqualTo("NEW");
            assertThat(orders.get(0).getMode()).isEqualTo("PAPER");
            assertThat(orders.get(0).getClientOrderId()).isEqualTo("plan-" + plan.getPublicId());
            assertThat(intents).isEmpty();
            assertThat(DEEPCOIN.tradeWriteRequests()).isZero();
            assertThat(DEEPCOIN.nonGetRequests()).isZero();
        } finally {
            releaseEnable.countDown();
            enablePool.shutdownNow();
            planPool.shutdownNow();
        }
    }
}
