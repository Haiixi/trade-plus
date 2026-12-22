package com.tradepulse.execution;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatThrownBy;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.post;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.status;

import java.math.BigDecimal;
import java.net.URI;
import java.net.URLEncoder;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.nio.file.Paths;
import java.sql.Connection;
import java.sql.DatabaseMetaData;
import java.time.Instant;
import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.UUID;
import java.util.concurrent.CopyOnWriteArrayList;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.ExecutionException;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import java.util.concurrent.Future;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.atomic.AtomicReference;
import java.util.function.BooleanSupplier;

import org.junit.jupiter.api.AfterAll;
import org.junit.jupiter.api.AfterEach;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.boot.webmvc.test.autoconfigure.AutoConfigureMockMvc;
import org.springframework.context.annotation.Import;
import org.springframework.core.env.Environment;
import org.springframework.http.MediaType;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.test.context.DynamicPropertyRegistry;
import org.springframework.test.context.DynamicPropertySource;
import org.springframework.test.web.servlet.MockMvc;
import org.springframework.test.web.servlet.MvcResult;
import org.springframework.transaction.support.TransactionTemplate;

import jakarta.persistence.EntityManager;

import com.tradepulse.execution.ExecutionBucketGate.BucketKey;
import com.tradepulse.execution.ExecutionBucketGate.GatePhase;
import com.tradepulse.execution.domain.OrderSubmitIntent;
import com.tradepulse.execution.repo.OrderSubmitIntentRepository;
import com.tradepulse.execution.support.DeepcoinTestServer;
import com.tradepulse.execution.support.RealExecutionFixtureService;
import com.tradepulse.execution.support.RealExecutionFixtureService.Fixture;
import com.tradepulse.paper.domain.Order;
import com.tradepulse.paper.dto.request.CreateOrderRequest;
import com.tradepulse.paper.dto.response.OrderResponse;
import com.tradepulse.paper.repo.OrderRepository;
import com.tradepulse.paper.service.PaperService;
import com.tradepulse.position.domain.StrategyAllocation;
import com.tradepulse.position.dto.request.CreateStrategyAllocationRequest;
import com.tradepulse.position.dto.request.UpdateStrategyAllocationRequest;
import com.tradepulse.position.dto.response.AllocationView;
import com.tradepulse.position.repo.StrategyAllocationRepository;
import com.tradepulse.position.service.StrategyAllocationService;
import com.tradepulse.strategy.domain.Strategy;
import com.tradepulse.subscription.domain.StrategySubscription;
import com.tradepulse.subscription.repo.StrategySubscriptionRepository;
import com.tradepulse.trade.domain.TradeTask;
import com.tradepulse.trade.repo.TradeTaskRepository;
import com.tradepulse.trade.dto.request.EnableTradeTaskRequest;
import com.tradepulse.trade.dto.response.EnableTradeTaskResponse;
import com.tradepulse.trade.service.TradeTaskService;
import com.tradepulse.web.ApiException;

import tools.jackson.databind.JsonNode;
import tools.jackson.databind.json.JsonMapper;

/**
 * F-34（第 25 轮）规范资金桶事务级串行门集成测试：真实 PostgreSQL + SpringBootTest，
 * 所有交错使用 gate hook / latch / Deepcoin pause / pg_stat_activity 等待条件，不使用 sleep 或固定延时。
 */
@SpringBootTest
@AutoConfigureMockMvc
@Import(RealExecutionFixtureService.class)
class ExecutionBucketGateIntegrationTest {

    private static final String INTERNAL_TOKEN = "r25-gate-internal-token";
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
    private MockMvc mockMvc;
    @Autowired
    private JsonMapper jsonMapper;
    @Autowired
    private Environment environment;
    @Autowired
    private RealExecutionFixtureService fixtures;
    @Autowired
    private JdbcTemplate jdbcTemplate;
    @Autowired
    private TransactionTemplate transactionTemplate;
    @Autowired
    private EntityManager entityManager;
    @Autowired
    private ExecutionBucketGate bucketGate;
    @Autowired
    private RealExecutionAdmissionService admissionService;
    @Autowired
    private RealExecutionPermitService permitService;
    @Autowired
    private PaperService paperService;
    @Autowired
    private StrategyAllocationService allocationService;
    @Autowired
    private TradeTaskService tradeTaskService;
    @Autowired
    private OrderRepository orderRepository;
    @Autowired
    private OrderSubmitIntentRepository intentRepository;
    @Autowired
    private StrategyAllocationRepository allocationRepository;
    @Autowired
    private StrategySubscriptionRepository subscriptionRepository;
    @Autowired
    private TradeTaskRepository taskRepository;

    @BeforeEach
    void resetServer() {
        DEEPCOIN.reset();
        ExecutionBucketGate.testHook = null;
    }

    @AfterEach
    void cleanup() {
        DEEPCOIN.reset();
        ExecutionBucketGate.testHook = null;
    }

    // ------------------------------------------------------------------
    // helpers

    private Fixture fresh() {
        return fresh("60000");
    }

    private Fixture fresh(String taskAmount) {
        DEEPCOIN.reset();
        Fixture f = fixtures.newRealFixture(
                RealExecutionFixtureService.BTC, "100000", taskAmount, true, true);
        fixtures.prepareFreshCandle(
                RealExecutionFixtureService.BTC, "1h", new BigDecimal("100000"));
        return f;
    }

    private record RecordedAdmission(AdmissionResult result, AdmissionEvalContext context) {
    }

    private RecordedAdmission evaluateRecording(OrderSubmitIntent intent) {
        Order order = orderRepository.findById(intent.getOrderId()).orElseThrow();
        TradeTask task = taskRepository.findById(order.getTradeTaskId()).orElseThrow();
        AdmissionEvalContext context = AdmissionEvalContext.recording();
        AdmissionResult result = admissionService.evaluate(
                admissionService.orderRequest(order, task), context);
        assertThat(result.allowed()).as("阶段 A 录制评估应通过：" + result).isTrue();
        return new RecordedAdmission(result, context);
    }

    private record Fallback(Fixture fixture, StrategyAllocation bucket) {
    }

    private Fallback fallbackScenario(String amount, boolean createBucketRow) {
        DEEPCOIN.reset();
        Fixture f = fixtures.newRealFixture(
                RealExecutionFixtureService.BTC, "100000", amount, true, false);
        fixtures.prepareFreshCandle(
                RealExecutionFixtureService.BTC, "1h", new BigDecimal("100000"));
        StrategyAllocation bucket = null;
        if (createBucketRow) {
            bucket = allocationRepository.saveAndFlush(StrategyAllocation.of(
                    f.user().getId(), f.account().getId(), f.strategy().getId(),
                    new BigDecimal(amount), null));
        }
        return new Fallback(f, bucket);
    }

    private OrderSubmitIntent pendingOpenIntent(Fixture f) {
        return fixtures.seedOrderAndIntent(
                f, "PENDING", "LONG", "OPEN", "MARKET",
                new BigDecimal("0.01"), new BigDecimal("100000"), new BigDecimal("200"));
    }

    private CreateOrderRequest orderRequest(
            Fixture f, String instrumentId, String quantity, String clientOrderId) {
        return new CreateOrderRequest(
                f.account().getPublicId().toString(),
                instrumentId,
                "BUY",
                quantity,
                "100000",
                "MARKET",
                null,
                clientOrderId,
                "PAPER",
                null,
                "LONG",
                "OPEN",
                5);
    }

    private OrderResponse createRealOrder(
            Fixture f, TradeTask task, String instrumentId, String quantity, String clientOrderId) {
        return paperService.createOrder(
                f.principal(),
                orderRequest(f, instrumentId, quantity, clientOrderId),
                null, null, null, task.getStrategyId(), false,
                task.getAllocationId(), task.getId());
    }

    private OrderResponse createRealOrder(Fixture f, String quantity, String clientOrderId) {
        return createRealOrder(f, f.task(), f.task().getInstrumentId(), quantity, clientOrderId);
    }

    private JsonNode admission(long orderId) throws Exception {
        MvcResult result = mockMvc.perform(post("/internal/v1/execution/admission")
                        .header("X-Internal-Token", INTERNAL_TOKEN)
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("{\"orderId\":" + orderId + "}"))
                .andExpect(status().isOk())
                .andReturn();
        return jsonMapper.readTree(result.getResponse().getContentAsString());
    }

    private JsonNode consume(long orderId, String token) throws Exception {
        MvcResult result = mockMvc.perform(post("/internal/v1/execution/admission/consume")
                        .header("X-Internal-Token", INTERNAL_TOKEN)
                        .contentType(MediaType.APPLICATION_JSON)
                        .content(jsonMapper.writeValueAsString(
                                Map.of("orderId", orderId, "token", token))))
                .andExpect(status().isOk())
                .andReturn();
        return jsonMapper.readTree(result.getResponse().getContentAsString());
    }

    private String issueAllowed(OrderSubmitIntent intent) throws Exception {
        JsonNode result = admission(intent.getOrderId());
        assertThat(result.get("allowed").asBoolean()).as(result.toString()).isTrue();
        return result.get("authorization").get("token").asString();
    }

    private static List<String> failedCodes(JsonNode result) {
        List<String> codes = new ArrayList<>();
        JsonNode checks = result.get("checks");
        if (checks != null && checks.isArray()) {
            for (JsonNode check : checks) {
                if (!check.get("passed").asBoolean()) {
                    codes.add(check.get("code").asString());
                }
            }
        }
        return codes;
    }

    private static BucketKey key(Fixture f) {
        return new BucketKey(f.account().getId(), f.strategy().getId());
    }

    private static void awaitLatch(CountDownLatch latch) {
        try {
            if (!latch.await(20, TimeUnit.SECONDS)) {
                throw new AssertionError("latch timeout");
            }
        } catch (InterruptedException ex) {
            Thread.currentThread().interrupt();
            throw new AssertionError("latch interrupted", ex);
        }
    }

    private ExecutorService namedPool(String name) {
        return Executors.newSingleThreadExecutor(r -> new Thread(r, name));
    }

    private void awaitCondition(String description, BooleanSupplier condition) {
        long deadline = System.nanoTime() + TimeUnit.SECONDS.toNanos(15);
        while (System.nanoTime() < deadline) {
            if (condition.getAsBoolean()) {
                return;
            }
            Thread.onSpinWait();
        }
        throw new AssertionError("等待条件超时：" + description);
    }

    private void awaitDbCountAtLeast(String description, String sql, long atLeast, Object... args) {
        awaitCondition(description, () -> {
            Long count = jdbcTemplate.queryForObject(sql, Long.class, args);
            return count != null && count >= atLeast;
        });
    }

    private boolean hasPgLockWait(String queryLike) {
        Long count = jdbcTemplate.queryForObject(
                "select count(*) from pg_stat_activity where wait_event_type = 'Lock' "
                        + "and query ilike ?",
                Long.class, queryLike);
        return count != null && count > 0;
    }

    private BigDecimal bucketUsed(Long accountId, Long strategyId, Long bucketId) {
        String positionClause = bucketId == null
                ? "(p.allocation_id is null and t.account_id = ? and t.allocation_id is null "
                        + "and t.strategy_id = ?)"
                : "(p.allocation_id = ? or (p.allocation_id is null and t.account_id = ? "
                        + "and (t.allocation_id = ? or (t.allocation_id is null and t.strategy_id = ?))))";
        Object[] positionArgs = bucketId == null
                ? new Object[] {accountId, strategyId}
                : new Object[] {bucketId, accountId, bucketId, strategyId};
        BigDecimal positionMargin = jdbcTemplate.queryForObject(
                "select coalesce(sum(p.margin), 0) from positions p "
                        + "join trade_tasks t on t.id = p.trade_task_id "
                        + "where t.execution_channel = 'REAL' and p.trade_task_id is not null "
                        + "and " + positionClause,
                BigDecimal.class, positionArgs);
        String intentClause = bucketId == null
                ? "(i.allocation_id is null and t.account_id = ? and t.allocation_id is null "
                        + "and t.strategy_id = ?)"
                : "(i.allocation_id = ? or (i.allocation_id is null and t.account_id = ? "
                        + "and (t.allocation_id = ? or (t.allocation_id is null and t.strategy_id = ?))))";
        Object[] intentArgs = bucketId == null
                ? new Object[] {accountId, strategyId}
                : new Object[] {bucketId, accountId, bucketId, strategyId};
        BigDecimal intentMargin = jdbcTemplate.queryForObject(
                "select coalesce(sum(i.est_margin), 0) from order_submit_intents i "
                        + "join trade_tasks t on t.id = i.trade_task_id "
                        + "where t.execution_channel = 'REAL' and i.trade_task_id is not null "
                        + "and i.state not in ('FILLED', 'CANCELED', 'REJECTED') "
                        + "and upper(i.position_effect) = 'OPEN' and " + intentClause,
                BigDecimal.class, intentArgs);
        return positionMargin.add(intentMargin);
    }

    private static OrderResponse awaitOrder(Future<OrderResponse> future, String description)
            throws Exception {
        try {
            return future.get(30, TimeUnit.SECONDS);
        } catch (ExecutionException ex) {
            throw new AssertionError(description + " 失败：" + ex.getCause(), ex.getCause());
        }
    }

    private static ApiException awaitApiFailure(Future<?> future, String code)
            throws Exception {
        try {
            Object value = future.get(30, TimeUnit.SECONDS);
            throw new AssertionError("期望失败但成功返回：" + value);
        } catch (ExecutionException ex) {
            Throwable cause = ex.getCause();
            assertThat(cause).isInstanceOf(ApiException.class);
            ApiException api = (ApiException) cause;
            assertThat(api.getHttpStatus().value()).isEqualTo(422);
            assertThat(api.getMessage()).isEqualTo("REAL_ADMISSION_FAILED: " + code);
            return api;
        }
    }

    // ------------------------------------------------------------------
    // 1. 目标 issue/consume 持门，写者等待；目标持门期间提交环境占用变化

    @Test
    void targetIssueHoldsGate_writerWaits_gateFreshOccupancyRejectsFullAndAllowsRoom() throws Exception {
        // 满桶：目标持门期间注入 ETH 同桶持仓 59800；目标自身排除自身后 59800+200=60000 通过，
        // 写者门后重评看到目标 pending 200 + 持仓 59800 + 自身 200 > 60000 拒绝。
        runTargetIssueHoldingGate("59800", false, new BigDecimal("60000"));
        // 有余量：注入 10000；目标通过，写者门后重算 10000+200+200=10400 通过并落单。
        runTargetIssueHoldingGate("10000", true, new BigDecimal("10400"));
    }

    private void runTargetIssueHoldingGate(
            String injectedMargin, boolean writerAllowed, BigDecimal expectedUsed) throws Exception {
        DEEPCOIN.reset();
        Fixture f = fresh();
        TradeTask ethTask = fixtures.newTaskSameAccountStrategy(
                f, RealExecutionFixtureService.ETH, f.task().getAllocationId(), "60000");
        fixtures.prepareFreshCandle(
                RealExecutionFixtureService.ETH, "1h", new BigDecimal("100000"));
        OrderSubmitIntent target = pendingOpenIntent(f);
        BucketKey expectedKey = key(f);
        CountDownLatch targetHeld = new CountDownLatch(1);
        CountDownLatch targetRelease = new CountDownLatch(1);
        CountDownLatch writerAtGate = new CountDownLatch(1);
        ExecutionBucketGate.testHook = (phase, bucketKey) -> {
            if (!expectedKey.equals(bucketKey)) {
                return;
            }
            String name = Thread.currentThread().getName();
            if ("target-issue".equals(name) && phase == GatePhase.AFTER_ACQUIRE) {
                targetHeld.countDown();
                awaitLatch(targetRelease);
            } else if ("writer".equals(name) && phase == GatePhase.BEFORE_ACQUIRE) {
                writerAtGate.countDown();
            }
        };
        ExecutorService targetPool = namedPool("target-issue");
        ExecutorService writerPool = namedPool("writer");
        try {
            Future<JsonNode> issueFuture = targetPool.submit(() -> admission(target.getOrderId()));
            assertThat(targetHeld.await(15, TimeUnit.SECONDS)).isTrue();
            assertThat(issueFuture.isDone()).isFalse();

            String writerClientId = "gate-writer-" + UUID.randomUUID();
            Future<OrderResponse> writerFuture = writerPool.submit(
                    () -> createRealOrder(f, "0.01", writerClientId));
            assertThat(writerAtGate.await(15, TimeUnit.SECONDS))
                    .as("写者预检后必须到达规范桶门").isTrue();
            assertThat(writerFuture.isDone()).isFalse();
            assertThat(orderRepository.findByClientOrderId(writerClientId)).isEmpty();

            // 独立事务提交环境占用变化（目标仍持门暂停）。
            fixtures.seedPositionForTask(
                    f, ethTask, null, "LONG", "0.01", "100000", 5, injectedMargin);

            targetRelease.countDown();
            JsonNode issueResult = issueFuture.get(30, TimeUnit.SECONDS);
            assertThat(issueResult.get("allowed").asBoolean())
                    .as("目标 issue 应通过：" + issueResult).isTrue();

            if (writerAllowed) {
                OrderResponse response = awaitOrder(writerFuture, "写者门后重评");
                assertThat(response.publicId()).isNotNull();
                Order savedWriter = orderRepository.findByClientOrderId(writerClientId).orElseThrow();
                assertThat(intentRepository.findByOrderId(savedWriter.getId())).isPresent();
            } else {
                awaitApiFailure(writerFuture, "BUCKET_BUDGET_EXCEEDED");
                assertThat(orderRepository.findByClientOrderId(writerClientId)).isEmpty();
            }
            assertThat(bucketUsed(f.account().getId(), f.strategy().getId(), f.allocation().getId()))
                    .isEqualByComparingTo(expectedUsed);
            assertThat(expectedUsed).isLessThanOrEqualTo(new BigDecimal("60000"));
            assertThat(DEEPCOIN.tradeWriteRequests()).isZero();
        } finally {
            targetRelease.countDown();
            targetPool.shutdownNow();
            writerPool.shutdownNow();
            ExecutionBucketGate.testHook = null;
        }
    }

    @Test
    void writerHoldsGate_issueWaitsThenAllowsWithFreshOccupancy() throws Exception {
        Fixture f = fresh("500");
        OrderSubmitIntent target = pendingOpenIntent(f);
        RecordedAdmission targetRecording = evaluateRecording(target);
        String writerClientId = "writer-holds-" + UUID.randomUUID();
        CountDownLatch writerLocked = new CountDownLatch(1);
        CountDownLatch writerRelease = new CountDownLatch(1);
        CountDownLatch targetAtGate = new CountDownLatch(1);
        AtomicReference<Throwable> writerError = new AtomicReference<>();
        BucketKey expectedKey = key(f);
        ExecutionBucketGate.testHook = (phase, bucketKey) -> {
            if (expectedKey.equals(bucketKey)
                    && "target".equals(Thread.currentThread().getName())
                    && phase == GatePhase.BEFORE_ACQUIRE) {
                targetAtGate.countDown();
            }
        };
        ExecutorService writerPool = namedPool("writer");
        ExecutorService targetPool = namedPool("target");
        try {
            Future<OrderResponse> writerFuture = writerPool.submit(() -> {
                try {
                    return transactionTemplate.execute(status -> {
                        // 0.01 BTC -> 10 张 -> 200 保证金；桶 500，与目标 pending 200 合计 400。
                        OrderResponse response = createRealOrder(f, "0.01", writerClientId);
                        writerLocked.countDown();
                        awaitLatch(writerRelease);
                        return response;
                    });
                } catch (Throwable ex) {
                    writerError.set(ex);
                    writerLocked.countDown();
                    throw ex;
                }
            });
            assertThat(writerLocked.await(15, TimeUnit.SECONDS)).isTrue();
            assertThat(writerError.get()).as("持门写者建单应成功").isNull();
            assertThat(writerFuture.isDone()).isFalse();

            Future<PermitIssueResult> issueFuture = targetPool.submit(
                    () -> permitService.issue(
                            target.getOrderId(), targetRecording.result(), targetRecording.context()));
            assertThat(targetAtGate.await(15, TimeUnit.SECONDS)).isTrue();
            assertThat(issueFuture.isDone()).as("目标 issue 必须等待写者提交释放门").isFalse();

            writerRelease.countDown();
            awaitOrder(writerFuture, "持门写者提交");
            PermitIssueResult issueResult = issueFuture.get(30, TimeUnit.SECONDS);
            assertThat(issueResult.ok()).as(issueResult.toString()).isTrue();
            JsonNode gate = jsonMapper.readTree(issueResult.gateJson());
            assertThat(gate.get("bucket").get("usedMargin").asString()).isEqualTo("200");
            assertThat(bucketUsed(f.account().getId(), f.strategy().getId(), f.allocation().getId()))
                    .isEqualByComparingTo("400");
            Order savedWriter = orderRepository.findByClientOrderId(writerClientId).orElseThrow();
            assertThat(intentRepository.findByOrderId(savedWriter.getId()).orElseThrow().getEstMargin())
                    .isEqualByComparingTo("200");
            assertThat(DEEPCOIN.tradeWriteRequests()).isZero();
        } finally {
            writerRelease.countDown();
            writerPool.shutdownNow();
            targetPool.shutdownNow();
            ExecutionBucketGate.testHook = null;
        }
    }

    @Test
    void writerHoldsGate_issueWaitsThenRejectsOnFreshOccupancy() throws Exception {
        Fixture f = fresh();
        OrderSubmitIntent target = pendingOpenIntent(f);
        RecordedAdmission targetRecording = evaluateRecording(target);
        String writerClientId = "writer-holds-reject-" + UUID.randomUUID();
        CountDownLatch writerLocked = new CountDownLatch(1);
        CountDownLatch writerRelease = new CountDownLatch(1);
        CountDownLatch targetAtGate = new CountDownLatch(1);
        AtomicReference<Throwable> writerError = new AtomicReference<>();
        BucketKey expectedKey = key(f);
        ExecutionBucketGate.testHook = (phase, bucketKey) -> {
            if (expectedKey.equals(bucketKey)
                    && "target".equals(Thread.currentThread().getName())
                    && phase == GatePhase.BEFORE_ACQUIRE) {
                targetAtGate.countDown();
            }
        };
        ExecutorService writerPool = namedPool("writer");
        ExecutorService targetPool = namedPool("target");
        try {
            Future<OrderResponse> writerFuture = writerPool.submit(() -> {
                try {
                    return transactionTemplate.execute(status -> {
                        OrderResponse response = createRealOrder(f, "0.01", writerClientId);
                        // 同一持门事务内再提交真实持仓贡献（模拟成交入账），使桶占用超过预算。
                        fixtures.seedPositionForTask(
                                f, f.task(), f.task().getAllocationId(),
                                "LONG", "0.01", "100000", 5, "59800");
                        writerLocked.countDown();
                        awaitLatch(writerRelease);
                        return response;
                    });
                } catch (Throwable ex) {
                    writerError.set(ex);
                    writerLocked.countDown();
                    throw ex;
                }
            });
            assertThat(writerLocked.await(15, TimeUnit.SECONDS)).isTrue();
            assertThat(writerError.get()).as("持门写者应成功").isNull();

            Future<PermitIssueResult> issueFuture = targetPool.submit(
                    () -> permitService.issue(
                            target.getOrderId(), targetRecording.result(), targetRecording.context()));
            assertThat(targetAtGate.await(15, TimeUnit.SECONDS)).isTrue();
            assertThat(issueFuture.isDone()).isFalse();

            writerRelease.countDown();
            awaitOrder(writerFuture, "持门写者提交");
            PermitIssueResult issueResult = issueFuture.get(30, TimeUnit.SECONDS);
            assertThat(issueResult.ok()).as(issueResult.toString()).isFalse();
            assertThat(issueResult.code()).isEqualTo("BUCKET_BUDGET_EXCEEDED");
            assertThat(intentRepository.findById(target.getId()).orElseThrow().getState())
                    .isEqualTo(OrderSubmitIntent.STATE_PENDING);
            assertThat(intentRepository.findById(target.getId()).orElseThrow().getAdmissionToken())
                    .isNull();
            assertThat(bucketUsed(f.account().getId(), f.strategy().getId(), f.allocation().getId()))
                    .isEqualByComparingTo("60200");
            assertThat(DEEPCOIN.tradeWriteRequests()).isZero();
        } finally {
            writerRelease.countDown();
            writerPool.shutdownNow();
            targetPool.shutdownNow();
            ExecutionBucketGate.testHook = null;
        }
    }

    @Test
    void targetConsumeHoldsGate_writerOnEthTaskWaits_thenAllowsWithFreshRoom() throws Exception {
        Fixture f = fresh();
        TradeTask ethTask = fixtures.newTaskSameAccountStrategy(
                f, RealExecutionFixtureService.ETH, f.task().getAllocationId(), "60000");
        fixtures.prepareFreshCandle(
                RealExecutionFixtureService.ETH, "1h", new BigDecimal("100000"));
        OrderSubmitIntent target = pendingOpenIntent(f);
        String token = issueAllowed(target);
        BucketKey expectedKey = key(f);
        CountDownLatch targetHeld = new CountDownLatch(1);
        CountDownLatch targetRelease = new CountDownLatch(1);
        CountDownLatch writerAtGate = new CountDownLatch(1);
        ExecutionBucketGate.testHook = (phase, bucketKey) -> {
            if (!expectedKey.equals(bucketKey)) {
                return;
            }
            String name = Thread.currentThread().getName();
            if ("target-consume".equals(name) && phase == GatePhase.AFTER_ACQUIRE) {
                targetHeld.countDown();
                awaitLatch(targetRelease);
            } else if ("writer".equals(name) && phase == GatePhase.BEFORE_ACQUIRE) {
                writerAtGate.countDown();
            }
        };
        ExecutorService targetPool = namedPool("target-consume");
        ExecutorService writerPool = namedPool("writer");
        try {
            Future<JsonNode> consumeFuture = targetPool.submit(() -> consume(target.getOrderId(), token));
            assertThat(targetHeld.await(15, TimeUnit.SECONDS)).isTrue();
            assertThat(consumeFuture.isDone()).isFalse();

            String writerClientId = "consume-writer-" + UUID.randomUUID();
            Future<OrderResponse> writerFuture = writerPool.submit(
                    () -> createRealOrder(
                            f, ethTask, RealExecutionFixtureService.ETH,
                            "0.1", writerClientId));
            assertThat(writerAtGate.await(15, TimeUnit.SECONDS)).isTrue();
            assertThat(writerFuture.isDone()).isFalse();

            fixtures.seedPositionForTask(
                    f, ethTask, null, "LONG", "0.01", "100000", 5, "10000");

            targetRelease.countDown();
            JsonNode consumed = consumeFuture.get(30, TimeUnit.SECONDS);
            assertThat(consumed.get("allowed").asBoolean())
                    .as(consumed.toString()).isTrue();
            OrderResponse response = awaitOrder(writerFuture, "写者等待 consume 后建单");
            assertThat(response.publicId()).isNotNull();
            assertThat(intentRepository.findByOrderId(
                    orderRepository.findByPublicId(response.publicId()).orElseThrow().getId()))
                    .isPresent();
            assertThat(intentRepository.findById(target.getId()).orElseThrow().getState())
                    .isEqualTo(OrderSubmitIntent.STATE_SENDING);
            // ETH 持仓 10000 + 目标 SENDING 意图 200 + 写者 ETH 意图 2000 = 12200。
            assertThat(bucketUsed(f.account().getId(), f.strategy().getId(), f.allocation().getId()))
                    .isEqualByComparingTo("12200");
            assertThat(DEEPCOIN.tradeWriteRequests()).isZero();
        } finally {
            targetRelease.countDown();
            targetPool.shutdownNow();
            writerPool.shutdownNow();
            ExecutionBucketGate.testHook = null;
        }
    }

    @Test
    void positionWriterHoldsGate_consumeWaitsThenRejectsOrAllowsByFreshMargin() throws Exception {
        // 拒绝：跨合约 ETH 持仓 59900 => consume 门后重算 59900+200 > 60000。
        runPositionWriterConsume("59900", false, new BigDecimal("60100"));
        // 放行：ETH 持仓 10000 => 10000+200 <= 60000。
        runPositionWriterConsume("10000", true, new BigDecimal("10200"));
    }

    private void runPositionWriterConsume(
            String margin, boolean allowed, BigDecimal expectedUsed) throws Exception {
        DEEPCOIN.reset();
        Fixture f = fresh();
        TradeTask ethTask = fixtures.newTaskSameAccountStrategy(
                f, RealExecutionFixtureService.ETH, f.task().getAllocationId(), "60000");
        fixtures.prepareFreshCandle(
                RealExecutionFixtureService.ETH, "1h", new BigDecimal("100000"));
        OrderSubmitIntent pending = pendingOpenIntent(f);
        String token = issueAllowed(pending);
        CountDownLatch writerLocked = new CountDownLatch(1);
        CountDownLatch writerRelease = new CountDownLatch(1);
        CountDownLatch targetAtGate = new CountDownLatch(1);
        BucketKey expectedKey = key(f);
        ExecutionBucketGate.testHook = (phase, bucketKey) -> {
            if (expectedKey.equals(bucketKey)
                    && "target".equals(Thread.currentThread().getName())
                    && phase == GatePhase.BEFORE_ACQUIRE) {
                targetAtGate.countDown();
            }
        };
        ExecutorService writerPool = namedPool("writer");
        ExecutorService targetPool = namedPool("target");
        try {
            Future<?> writerFuture = writerPool.submit(() -> transactionTemplate.executeWithoutResult(status -> {
                bucketGate.lock(f.account().getId(), f.strategy().getId());
                fixtures.seedPositionForTask(
                        f, ethTask, null, "LONG", "0.01", "100000", 5, margin);
                writerLocked.countDown();
                awaitLatch(writerRelease);
            }));
            assertThat(writerLocked.await(15, TimeUnit.SECONDS)).isTrue();

            Future<JsonNode> consumeFuture = targetPool.submit(() -> consume(pending.getOrderId(), token));
            assertThat(targetAtGate.await(15, TimeUnit.SECONDS)).isTrue();
            assertThat(consumeFuture.isDone()).isFalse();

            writerRelease.countDown();
            writerFuture.get(30, TimeUnit.SECONDS);
            JsonNode result = consumeFuture.get(30, TimeUnit.SECONDS);
            if (allowed) {
                assertThat(result.get("allowed").asBoolean()).as(result.toString()).isTrue();
                assertThat(intentRepository.findById(pending.getId()).orElseThrow().getState())
                        .isEqualTo(OrderSubmitIntent.STATE_SENDING);
            } else {
                assertThat(result.get("allowed").asBoolean()).as(result.toString()).isFalse();
                assertThat(result.get("code").asString()).isEqualTo("BUCKET_BUDGET_EXCEEDED");
                OrderSubmitIntent after = intentRepository.findById(pending.getId()).orElseThrow();
                assertThat(after.getState()).isEqualTo(OrderSubmitIntent.STATE_PENDING);
                assertThat(after.getAdmissionConsumedAt()).isNull();
                assertThat(after.getSendAttempts()).isZero();
            }
            assertThat(bucketUsed(f.account().getId(), f.strategy().getId(), f.allocation().getId()))
                    .isEqualByComparingTo(expectedUsed);
            assertThat(DEEPCOIN.tradeWriteRequests()).isZero();
        } finally {
            writerRelease.countDown();
            writerPool.shutdownNow();
            targetPool.shutdownNow();
            ExecutionBucketGate.testHook = null;
        }
    }

    // ------------------------------------------------------------------
    // 2. 同桶两写者并发（旧实现各自读旧占用都通过；门后第二写者必须拒绝）

    @Test
    void twoConcurrentRealWriters_sameBucket_serializedSecondRejected_finalUsedWithinBudget()
            throws Exception {
        Fixture f = fresh("300");
        BucketKey expectedKey = key(f);
        CountDownLatch firstHeld = new CountDownLatch(1);
        CountDownLatch firstRelease = new CountDownLatch(1);
        CountDownLatch secondAtGate = new CountDownLatch(1);
        ExecutionBucketGate.testHook = (phase, bucketKey) -> {
            if (!expectedKey.equals(bucketKey)) {
                return;
            }
            String name = Thread.currentThread().getName();
            if ("first".equals(name) && phase == GatePhase.AFTER_ACQUIRE) {
                firstHeld.countDown();
                awaitLatch(firstRelease);
            } else if ("second".equals(name) && phase == GatePhase.BEFORE_ACQUIRE) {
                secondAtGate.countDown();
            }
        };
        ExecutorService firstPool = namedPool("first");
        ExecutorService secondPool = namedPool("second");
        try {
            String firstClient = "first-" + UUID.randomUUID();
            String secondClient = "second-" + UUID.randomUUID();
            Future<OrderResponse> firstFuture = firstPool.submit(
                    () -> createRealOrder(f, "0.01", firstClient));
            assertThat(firstHeld.await(15, TimeUnit.SECONDS)).isTrue();
            assertThat(firstFuture.isDone()).isFalse();

            Future<OrderResponse> secondFuture = secondPool.submit(
                    () -> createRealOrder(f, "0.01", secondClient));
            assertThat(secondAtGate.await(15, TimeUnit.SECONDS)).isTrue();
            assertThat(secondFuture.isDone()).isFalse();

            firstRelease.countDown();
            OrderResponse first = awaitOrder(firstFuture, "第一写者建单");
            assertThat(first.publicId()).isNotNull();
            awaitApiFailure(secondFuture, "BUCKET_BUDGET_EXCEEDED");

            // 每笔 0.01 BTC => 10 张 * 0.001 * 100000 / 5 = 200；桶 300，仅第一笔落库且 <= 300。
            assertThat(orderRepository.findByClientOrderId(firstClient)).isPresent();
            assertThat(orderRepository.findByClientOrderId(secondClient)).isEmpty();
            assertThat(intentRepository.findByClientOrderId(secondClient)).isEmpty();
            assertThat(jdbcTemplate.queryForObject(
                    "select count(*) from orders o join trade_tasks t on t.id = o.trade_task_id "
                            + "where t.execution_channel = 'REAL' and t.account_id = ?",
                    Long.class, f.account().getId())).isEqualTo(1L);
            Order firstOrder = orderRepository.findByPublicId(first.publicId()).orElseThrow();
            OrderSubmitIntent only = intentRepository.findByOrderId(firstOrder.getId()).orElseThrow();
            assertThat(only.getEstMargin()).isEqualByComparingTo("200");
            BigDecimal used = bucketUsed(f.account().getId(), f.strategy().getId(), f.allocation().getId());
            assertThat(used).isEqualByComparingTo("200");
            assertThat(used).isLessThanOrEqualTo(f.allocation().getAllocatedAmount());
            assertThat(DEEPCOIN.tradeWriteRequests()).isZero();
        } finally {
            firstRelease.countDown();
            firstPool.shutdownNow();
            secondPool.shutdownNow();
            ExecutionBucketGate.testHook = null;
        }
    }

    // ------------------------------------------------------------------
    // 3. 归属路径、无桶行、跨合约同桶、有效桶+身份桶多门

    @Test
    void attributionPaths_mapToCanonicalGate_andNoBucketRowDoesNotCreateBucket() {
        // (a) 显式 task 桶
        Fixture f1 = fresh();
        List<BucketKey> observed = captureCreateOrderKeys(
                f1, f1.task(), RealExecutionFixtureService.BTC, "0.01", f1.task().getAllocationId());
        assertThat(observed).containsExactly(key(f1));
        assertThat(intentRepository.findByTradeTaskId(f1.task().getId())).hasSize(1);

        // (b) 显式 order 桶（task allocation 为空，订单显式指定桶）
        DEEPCOIN.reset();
        Fixture f2 = fixtures.newRealFixture(
                RealExecutionFixtureService.BTC, "100000", "60000", true, false);
        fixtures.prepareFreshCandle(RealExecutionFixtureService.BTC, "1h", new BigDecimal("100000"));
        StrategyAllocation orderBucket = allocationRepository.saveAndFlush(StrategyAllocation.of(
                f2.user().getId(), f2.account().getId(), f2.strategy().getId(),
                new BigDecimal("60000"), null));
        pointSubscriptionAtBucket(f2, orderBucket);
        observed = captureCreateOrderKeys(
                f2, f2.task(), RealExecutionFixtureService.BTC, "0.01", orderBucket.getId());
        assertThat(observed).containsExactly(key(f2));
        OrderResponse orderResp = createRealOrderForF2(f2, orderBucket.getId());
        assertThat(orderRepository.findByPublicId(orderResp.publicId()).orElseThrow().getAllocationId())
                .isEqualTo(orderBucket.getId());

        // (c) NULL 回退 + 存在同账户同策略桶行
        Fallback s3 = fallbackScenario("60000", true);
        observed = captureCreateOrderKeys(
                s3.fixture(), s3.fixture().task(), RealExecutionFixtureService.BTC, "0.01", null);
        assertThat(observed).containsExactly(key(s3.fixture()));
        assertThat(intentRepository.findByTradeTaskId(s3.fixture().task().getId())).hasSize(1);
        assertThat(bucketUsed(
                s3.fixture().account().getId(), s3.fixture().strategy().getId(), s3.bucket().getId()))
                .isEqualByComparingTo("200");

        // (d) NULL 回退 + 无桶行：仍按 (account, strategy) 取门，不凭空建桶，回退 task.amount 预算。
        Fallback s4 = fallbackScenario("60000", false);
        observed = captureCreateOrderKeys(
                s4.fixture(), s4.fixture().task(), RealExecutionFixtureService.BTC, "0.01", null);
        assertThat(observed).containsExactly(key(s4.fixture()));
        OrderSubmitIntent nullFallback = intentRepository
                .findByTradeTaskId(s4.fixture().task().getId()).get(0);
        assertThat(nullFallback.getAllocationId()).isNull();
        assertThat(jdbcTemplate.queryForObject(
                "select count(*) from strategy_allocations where account_id = ?",
                Long.class, s4.fixture().account().getId())).isZero();
        assertThat(bucketUsed(
                s4.fixture().account().getId(), s4.fixture().strategy().getId(), null))
                .isEqualByComparingTo("200");

        // (e) 跨合约（BTC/ETH）同账户同策略同桶：门键一致，预算合计。
        Fixture f5 = fresh();
        TradeTask ethTask = fixtures.newTaskSameAccountStrategy(
                f5, RealExecutionFixtureService.ETH, f5.task().getAllocationId(), "60000");
        fixtures.prepareFreshCandle(
                RealExecutionFixtureService.ETH, "1h", new BigDecimal("100000"));
        List<BucketKey> btcKeys = captureCreateOrderKeys(
                f5, f5.task(), RealExecutionFixtureService.BTC, "0.01", f5.task().getAllocationId());
        List<BucketKey> ethKeys = captureCreateOrderKeys(
                f5, ethTask, RealExecutionFixtureService.ETH, "0.1", ethTask.getAllocationId());
        assertThat(btcKeys).containsExactly(key(f5));
        assertThat(ethKeys).containsExactly(key(f5));
        assertThat(bucketUsed(f5.account().getId(), f5.strategy().getId(), f5.allocation().getId()))
                .isEqualByComparingTo("2200");
    }

    private OrderResponse createRealOrderForF2(Fixture f2, Long allocationId) {
        return paperService.createOrder(
                f2.principal(),
                new CreateOrderRequest(
                        f2.account().getPublicId().toString(),
                        RealExecutionFixtureService.BTC,
                        "BUY", "0.01", "100000", "MARKET", null,
                        "f2-" + UUID.randomUUID(), "PAPER", null, "LONG", "OPEN", 5),
                null, null, null, f2.strategy().getId(), false,
                allocationId, f2.task().getId());
    }

    private List<BucketKey> captureCreateOrderKeys(
            Fixture f, TradeTask task, String instrumentId, String quantity, Long allocationId) {
        List<BucketKey> observed = new CopyOnWriteArrayList<>();
        ExecutionBucketGate.testHook = (phase, bucketKey) -> {
            if (phase == GatePhase.AFTER_ACQUIRE) {
                observed.add(bucketKey);
            }
        };
        try {
            OrderResponse response = paperService.createOrder(
                    f.principal(),
                    orderRequest(f, instrumentId, quantity, "attr-" + UUID.randomUUID()),
                    null, null, null, task.getStrategyId(), false,
                    allocationId, task.getId());
            assertThat(response.publicId()).isNotNull();
            return new ArrayList<>(observed);
        } finally {
            ExecutionBucketGate.testHook = null;
        }
    }

    private void pointSubscriptionAtBucket(Fixture f, StrategyAllocation bucket) {
        StrategySubscription subscription = subscriptionRepository.findById(f.subscription().getId())
                .orElseThrow();
        Map<String, Object> execution = new LinkedHashMap<>();
        execution.put("mode", "LIVE");
        execution.put("accountPublicId", f.account().getPublicId().toString());
        execution.put("allocationPublicId", bucket.getPublicId().toString());
        subscription.setExecutionJson(execution);
        subscription.setUpdatedAt(Instant.now());
        subscriptionRepository.saveAndFlush(subscription);
    }

    @Test
    void effectiveBucketAndIdentityBucketDifferent_locksBothSorted_issueAndConsumeReplayConsistent()
            throws Exception {
        Fixture f = fresh();
        Strategy otherStrategy = fixtures.newStrategy(f.user(), RealExecutionFixtureService.BTC);
        StrategyAllocation otherBucket = allocationRepository.saveAndFlush(StrategyAllocation.of(
                f.user().getId(), f.account().getId(), otherStrategy.getId(),
                new BigDecimal("60000"), null));
        // 订阅执行配置指向订单/有效桶 B；任务仍指向身份桶 A（不同策略 key）。
        pointSubscriptionAtBucket(f, otherBucket);
        OrderSubmitIntent pending = fixtures.seedOrderAndIntentForTask(
                f, f.task(), otherBucket.getId(), "PENDING", "LONG", "OPEN",
                new BigDecimal("0.01"), new BigDecimal("100000"), new BigDecimal("200"));
        fixtures.prepareFreshCandle(RealExecutionFixtureService.BTC, "1h", new BigDecimal("100000"));

        List<BucketKey> identityFirst = List.of(key(f), new BucketKey(
                f.account().getId(), otherStrategy.getId()));
        List<BucketKey> sortedExpected = identityFirst.stream()
                .sorted()
                .toList();
        List<BucketKey> observed = new CopyOnWriteArrayList<>();
        ExecutionBucketGate.testHook = (phase, bucketKey) -> {
            if (phase == GatePhase.AFTER_ACQUIRE) {
                observed.add(bucketKey);
            }
        };
        try {
            JsonNode issueResult = admission(pending.getOrderId());
            assertThat(issueResult.get("allowed").asBoolean())
                    .as(issueResult.toString()).isTrue();
            assertThat(observed).containsExactlyElementsOf(sortedExpected);
            String token = issueResult.get("authorization").get("token").asString();

            observed.clear();
            JsonNode consumeResult = consume(pending.getOrderId(), token);
            assertThat(consumeResult.get("allowed").asBoolean())
                    .as(consumeResult.toString()).isTrue();
            assertThat(observed).containsExactlyElementsOf(sortedExpected);
            assertThat(intentRepository.findById(pending.getId()).orElseThrow().getState())
                    .isEqualTo(OrderSubmitIntent.STATE_SENDING);
            assertThat(DEEPCOIN.tradeWriteRequests()).isZero();
        } finally {
            ExecutionBucketGate.testHook = null;
        }
    }

    @Test
    void createOrder_explicitMissingOrCrossAccountBucket_failsClosedNoWrite() {
        Fixture f = fresh();
        String missingClient = "missing-bucket-" + UUID.randomUUID();
        assertThatThrownBy(() -> paperService.createOrder(
                f.principal(),
                orderRequest(f, RealExecutionFixtureService.BTC, "0.01", missingClient),
                null, null, null, f.strategy().getId(), false,
                999_999_999L, f.task().getId()))
                .isInstanceOfSatisfying(ApiException.class, ex -> {
                    assertThat(ex.getHttpStatus().value()).isEqualTo(422);
                    assertThat(ex.getMessage()).isEqualTo(
                            "REAL_ADMISSION_FAILED: BUCKET_BUDGET_EXCEEDED");
                });
        assertThat(orderRepository.findByClientOrderId(missingClient)).isEmpty();

        Fixture other = fixtures.newRealFixture(
                RealExecutionFixtureService.ETH, "100000", "60000", true, true);
        String crossClient = "cross-account-" + UUID.randomUUID();
        assertThatThrownBy(() -> paperService.createOrder(
                f.principal(),
                orderRequest(f, RealExecutionFixtureService.BTC, "0.01", crossClient),
                null, null, null, f.strategy().getId(), false,
                other.allocation().getId(), f.task().getId()))
                .isInstanceOfSatisfying(ApiException.class, ex -> {
                    assertThat(ex.getHttpStatus().value()).isEqualTo(422);
                    assertThat(ex.getMessage()).isEqualTo(
                            "REAL_ADMISSION_FAILED: BUCKET_BUDGET_EXCEEDED");
                });
        assertThat(orderRepository.findByClientOrderId(crossClient)).isEmpty();
        assertThat(DEEPCOIN.tradeWriteRequests()).isZero();
    }

    @Test
    void crossContractSameBucket_ethWriterWaitsOnSameGate() throws Exception {
        Fixture f = fresh();
        TradeTask ethTask = fixtures.newTaskSameAccountStrategy(
                f, RealExecutionFixtureService.ETH, f.task().getAllocationId(), "60000");
        fixtures.prepareFreshCandle(
                RealExecutionFixtureService.ETH, "1h", new BigDecimal("100000"));
        CountDownLatch holderLocked = new CountDownLatch(1);
        CountDownLatch holderRelease = new CountDownLatch(1);
        CountDownLatch writerAtGate = new CountDownLatch(1);
        BucketKey expectedKey = key(f);
        ExecutionBucketGate.testHook = (phase, bucketKey) -> {
            if (expectedKey.equals(bucketKey)
                    && "eth-writer".equals(Thread.currentThread().getName())
                    && phase == GatePhase.BEFORE_ACQUIRE) {
                writerAtGate.countDown();
            }
        };
        ExecutorService holderPool = namedPool("holder");
        ExecutorService writerPool = namedPool("eth-writer");
        try {
            Future<?> holder = holderPool.submit(() -> transactionTemplate.executeWithoutResult(status -> {
                bucketGate.lock(f.account().getId(), f.strategy().getId());
                holderLocked.countDown();
                awaitLatch(holderRelease);
            }));
            assertThat(holderLocked.await(15, TimeUnit.SECONDS)).isTrue();

            String clientId = "eth-gate-" + UUID.randomUUID();
            Future<OrderResponse> writer = writerPool.submit(
                    () -> createRealOrder(
                            f, ethTask, RealExecutionFixtureService.ETH, "0.1", clientId));
            assertThat(writerAtGate.await(15, TimeUnit.SECONDS)).isTrue();
            assertThat(writer.isDone()).isFalse();

            holderRelease.countDown();
            holder.get(20, TimeUnit.SECONDS);
            OrderResponse response = awaitOrder(writer, "跨合约写者通过同门");
            assertThat(response.publicId()).isNotNull();
            assertThat(orderRepository.findByClientOrderId(clientId)).isPresent();
            assertThat(bucketUsed(f.account().getId(), f.strategy().getId(), f.allocation().getId()))
                    .isEqualByComparingTo("2000");
        } finally {
            holderRelease.countDown();
            holderPool.shutdownNow();
            writerPool.shutdownNow();
            ExecutionBucketGate.testHook = null;
        }
    }

    // ------------------------------------------------------------------
    // 4. StrategyAllocationService.create / update / delete 同门与门后复核

    @Test
    void strategyAllocationCreate_waitsOnSameGate_andRechecksDuplicateAfterGate() throws Exception {
        DEEPCOIN.reset();
        Fixture f = fixtures.newRealFixture(
                RealExecutionFixtureService.BTC, "100000", "60000", false, false);
        CountDownLatch holderLocked = new CountDownLatch(1);
        CountDownLatch holderRelease = new CountDownLatch(1);
        CountDownLatch createAtGate = new CountDownLatch(1);
        BucketKey expectedKey = key(f);
        ExecutionBucketGate.testHook = (phase, bucketKey) -> {
            if (expectedKey.equals(bucketKey)
                    && "alloc-create".equals(Thread.currentThread().getName())
                    && phase == GatePhase.BEFORE_ACQUIRE) {
                createAtGate.countDown();
            }
        };
        ExecutorService holderPool = namedPool("holder");
        ExecutorService createPool = namedPool("alloc-create");
        try {
            Future<?> holder = holderPool.submit(() -> transactionTemplate.executeWithoutResult(status -> {
                bucketGate.lock(f.account().getId(), f.strategy().getId());
                holderLocked.countDown();
                awaitLatch(holderRelease);
            }));
            assertThat(holderLocked.await(15, TimeUnit.SECONDS)).isTrue();

            Future<AllocationView> createFuture = createPool.submit(() -> allocationService.create(
                    f.user().getId(),
                    new CreateStrategyAllocationRequest(
                            f.account().getPublicId().toString(),
                            f.strategy().getPublicId().toString(),
                            "60000", null, null)));
            assertThat(createAtGate.await(15, TimeUnit.SECONDS)).isTrue();
            assertThat(createFuture.isDone()).isFalse();

            // 持门期间另一真实事务插入同账户同策略桶；门后唯一性复核必须看到并拒绝。
            allocationRepository.saveAndFlush(StrategyAllocation.of(
                    f.user().getId(), f.account().getId(), f.strategy().getId(),
                    new BigDecimal("10000"), null));
            holderRelease.countDown();
            holder.get(20, TimeUnit.SECONDS);
            try {
                createFuture.get(30, TimeUnit.SECONDS);
                throw new AssertionError("应因重复桶失败");
            } catch (ExecutionException ex) {
                assertThat(ex.getCause()).isInstanceOf(ApiException.class);
                assertThat(ex.getCause().getMessage()).contains("已为该策略分配资金");
            }
            assertThat(allocationRepository.findByAccountIdOrderByCreatedAtAsc(f.account().getId()))
                    .hasSize(1);
            assertThat(allocationRepository.findByAccountIdAndStrategyId(
                    f.account().getId(), f.strategy().getId()).orElseThrow().getAllocatedAmount())
                    .isEqualByComparingTo("10000");
        } finally {
            holderRelease.countDown();
            holderPool.shutdownNow();
            createPool.shutdownNow();
            ExecutionBucketGate.testHook = null;
        }
    }

    @Test
    void strategyAllocationUpdateAndDelete_mappingChangedWhileWaitingGate_failClosedBucketChanged()
            throws Exception {
        runAllocationMappingChanged("update");
        runAllocationMappingChanged("delete");
    }

    private void runAllocationMappingChanged(String action) throws Exception {
        DEEPCOIN.reset();
        Fixture f = fixtures.newRealFixture(
                RealExecutionFixtureService.BTC, "100000", "60000", false, true);
        Strategy otherStrategy = fixtures.newStrategy(f.user(), RealExecutionFixtureService.BTC);
        CountDownLatch holderLocked = new CountDownLatch(1);
        CountDownLatch holderRelease = new CountDownLatch(1);
        CountDownLatch actionAtGate = new CountDownLatch(1);
        BucketKey expectedKey = key(f);
        ExecutionBucketGate.testHook = (phase, bucketKey) -> {
            if (expectedKey.equals(bucketKey)
                    && "alloc-action".equals(Thread.currentThread().getName())
                    && phase == GatePhase.BEFORE_ACQUIRE) {
                actionAtGate.countDown();
            }
        };
        ExecutorService holderPool = namedPool("holder");
        ExecutorService actionPool = namedPool("alloc-action");
        try {
            Future<?> holder = holderPool.submit(() -> transactionTemplate.executeWithoutResult(status -> {
                bucketGate.lock(f.account().getId(), f.strategy().getId());
                holderLocked.countDown();
                awaitLatch(holderRelease);
            }));
            assertThat(holderLocked.await(15, TimeUnit.SECONDS)).isTrue();

            Future<?> actionFuture = actionPool.submit(() -> {
                if ("update".equals(action)) {
                    allocationService.update(
                            f.user().getId(), f.allocation().getPublicId().toString(),
                            new UpdateStrategyAllocationRequest("50000", null, null, null));
                } else {
                    allocationService.delete(f.user().getId(), f.allocation().getPublicId().toString());
                }
            });
            assertThat(actionAtGate.await(15, TimeUnit.SECONDS)).isTrue();
            assertThat(actionFuture.isDone()).isFalse();

            // 持门期间把桶行映射到另一策略（独立提交）；门后重读必须发现门键不再匹配。
            jdbcTemplate.update(
                    "update strategy_allocations set strategy_id = ? where id = ?",
                    otherStrategy.getId(), f.allocation().getId());
            holderRelease.countDown();
            holder.get(20, TimeUnit.SECONDS);
            try {
                actionFuture.get(30, TimeUnit.SECONDS);
                throw new AssertionError("映射变化后应失败关闭");
            } catch (ExecutionException ex) {
                assertThat(ex.getCause()).isInstanceOf(ApiException.class);
                ApiException api = (ApiException) ex.getCause();
                assertThat(api.getHttpStatus().value()).isEqualTo(409);
                assertThat(api.getMessage()).isEqualTo("BUCKET_CHANGED");
            }
            StrategyAllocation fresh = allocationRepository.findById(f.allocation().getId()).orElseThrow();
            assertThat(fresh.getStrategyId()).isEqualTo(otherStrategy.getId());
            assertThat(fresh.getAllocatedAmount()).isEqualByComparingTo("60000");
        } finally {
            holderRelease.countDown();
            holderPool.shutdownNow();
            actionPool.shutdownNow();
            ExecutionBucketGate.testHook = null;
        }
    }

    @Test
    void tradeTaskEnable_waitsOnSameBucketGate() throws Exception {
        DEEPCOIN.reset();
        Fixture f = fixtures.newRealFixture(
                RealExecutionFixtureService.BTC, "100000", "60000", false, true);
        fixtures.prepareFreshCandle(RealExecutionFixtureService.BTC, "1h", new BigDecimal("100000"));
        CountDownLatch holderLocked = new CountDownLatch(1);
        CountDownLatch holderRelease = new CountDownLatch(1);
        CountDownLatch enableAtGate = new CountDownLatch(1);
        BucketKey expectedKey = key(f);
        ExecutionBucketGate.testHook = (phase, bucketKey) -> {
            if (expectedKey.equals(bucketKey)
                    && "enable".equals(Thread.currentThread().getName())
                    && phase == GatePhase.BEFORE_ACQUIRE) {
                enableAtGate.countDown();
            }
        };
        ExecutorService holderPool = namedPool("holder");
        ExecutorService enablePool = namedPool("enable");
        try {
            Future<?> holder = holderPool.submit(() -> transactionTemplate.executeWithoutResult(status -> {
                bucketGate.lock(f.account().getId(), f.strategy().getId());
                holderLocked.countDown();
                awaitLatch(holderRelease);
            }));
            assertThat(holderLocked.await(15, TimeUnit.SECONDS)).isTrue();

            Future<EnableTradeTaskResponse> enableFuture = enablePool.submit(
                    () -> tradeTaskService.enable(
                            f.principal(), f.task().getPublicId().toString(),
                            new EnableTradeTaskRequest(true)));
            assertThat(enableAtGate.await(15, TimeUnit.SECONDS)).isTrue();
            assertThat(enableFuture.isDone()).isFalse();

            holderRelease.countDown();
            holder.get(20, TimeUnit.SECONDS);
            EnableTradeTaskResponse response;
            try {
                response = enableFuture.get(30, TimeUnit.SECONDS);
            } catch (ExecutionException ex) {
                throw new AssertionError("enable 失败：" + ex.getCause(), ex.getCause());
            }
            assertThat(response.ok()).isTrue();
            assertThat(response.task().enabled()).isTrue();
        } finally {
            holderRelease.countDown();
            holderPool.shutdownNow();
            enablePool.shutdownNow();
            ExecutionBucketGate.testHook = null;
        }
    }

    @Test
    void lockAll_restoresPreviousLockTimeout_onlyForNewGateAcquisitions() {
        BucketKey first = new BucketKey(990001L, 990001L);
        BucketKey second = new BucketKey(990001L, 990002L);
        List<String> observedDuringAcquire = new CopyOnWriteArrayList<>();
        transactionTemplate.executeWithoutResult(status -> {
            entityManager.createNativeQuery("SET LOCAL lock_timeout = '17s'").executeUpdate();
            assertThat(currentLockTimeout()).isEqualTo("17s");

            bucketGate.lockAll(List.of());
            assertThat(currentLockTimeout()).isEqualTo("17s");

            ExecutionBucketGate.testHook = (phase, bucketKey) -> {
                if (phase == GatePhase.AFTER_ACQUIRE) {
                    observedDuringAcquire.add(currentLockTimeout());
                }
            };
            try {
                bucketGate.lockAll(List.of(first, second));
            } finally {
                ExecutionBucketGate.testHook = null;
            }
            assertThat(observedDuringAcquire).containsExactly("3s", "3s");
            assertThat(currentLockTimeout()).isEqualTo("17s");

            bucketGate.lockAll(List.of(first, second));
            assertThat(currentLockTimeout()).isEqualTo("17s");
        });
    }

    private String currentLockTimeout() {
        return String.valueOf(entityManager
                .createNativeQuery("SELECT current_setting('lock_timeout')")
                .getSingleResult());
    }

    // ------------------------------------------------------------------
    // 5. 跨语言：真实 Python venv 子进程调用 db.apply_perp_fill

    @Test
    void crossLanguage_pythonFill_openIncreaseAndClose_updatesMarginAndBucketOccupancy() throws Exception {
        Fixture f = fresh();
        String suffix = UUID.randomUUID().toString().substring(0, 8);
        String openOrd = "ord-py-open-" + suffix;
        OrderSubmitIntent openIntent = seedPythonFillIntent(
                f, f.task(), f.allocation().getId(), "LONG", "OPEN",
                "0.01", "100000", openOrd);
        Map<String, Object> openFill = fill(
                openOrd, openIntent.getClientOrderId(), "100000", "10", "0.1",
                "buy", "long", "BTC-USDT-SWAP", "trade-open-" + suffix);
        assertThat(runPythonApply(openIntent.getId(), openFill).awaitResult()).isEqualTo("APPLIED");
        assertThat(positionQuantity(f.account().getId(), f.task().getId())).isEqualByComparingTo("0.01");
        assertThat(positionMargin(f.account().getId(), f.task().getId())).isEqualByComparingTo("200");
        assertThat(accountCash(f.account().getId())).isEqualByComparingTo("99799.9");
        assertThat(bucketUsed(f.account().getId(), f.strategy().getId(), f.allocation().getId()))
                .isEqualByComparingTo("200");

        String addOrd = "ord-py-add-" + suffix;
        OrderSubmitIntent addIntent = seedPythonFillIntent(
                f, f.task(), f.allocation().getId(), "LONG", "OPEN",
                "0.01", "100000", addOrd);
        Map<String, Object> addFill = fill(
                addOrd, addIntent.getClientOrderId(), "100000", "5", "0.05",
                "buy", "long", "BTC-USDT-SWAP", "trade-add-" + suffix);
        assertThat(runPythonApply(addIntent.getId(), addFill).awaitResult()).isEqualTo("APPLIED");
        assertThat(positionQuantity(f.account().getId(), f.task().getId())).isEqualByComparingTo("0.015");
        assertThat(positionMargin(f.account().getId(), f.task().getId())).isEqualByComparingTo("300");
        assertThat(accountCash(f.account().getId())).isEqualByComparingTo("99699.85");
        assertThat(bucketUsed(f.account().getId(), f.strategy().getId(), f.allocation().getId()))
                .isEqualByComparingTo("300");

        String closeOrd = "ord-py-close-" + suffix;
        OrderSubmitIntent closeIntent = seedPythonFillIntent(
                f, f.task(), f.allocation().getId(), "LONG", "CLOSE",
                "0.015", "110000", closeOrd);
        Map<String, Object> closeFill = fill(
                closeOrd, closeIntent.getClientOrderId(), "110000", "15", "0.1",
                "sell", "long", "BTC-USDT-SWAP", "trade-close-" + suffix);
        assertThat(runPythonApply(closeIntent.getId(), closeFill).awaitResult()).isEqualTo("APPLIED");
        assertThat(jdbcTemplate.queryForObject(
                "select count(*) from positions where account_id = ? and trade_task_id = ?",
                Long.class, f.account().getId(), f.task().getId())).isZero();
        assertThat(accountCash(f.account().getId())).isEqualByComparingTo("100149.75");
        assertThat(jdbcTemplate.queryForObject(
                "select realized_pnl from order_submit_intents where id = ?",
                BigDecimal.class, closeIntent.getId())).isEqualByComparingTo("150");
        assertThat(bucketUsed(f.account().getId(), f.strategy().getId(), f.allocation().getId()))
                .isEqualByComparingTo("0");
        assertThat(DEEPCOIN.tradeWriteRequests()).isZero();
    }

    @Test
    void crossLanguage_javaIssueHoldsGate_pythonFillWaitsThenBooks() throws Exception {
        Fixture f = fresh();
        TradeTask ethTask = fixtures.newTaskSameAccountStrategy(
                f, RealExecutionFixtureService.ETH, f.task().getAllocationId(), "60000");
        fixtures.prepareFreshCandle(
                RealExecutionFixtureService.ETH, "1h", new BigDecimal("100000"));
        String suffix = UUID.randomUUID().toString().substring(0, 8);
        String pyOrd = "ord-py-java-gate-" + suffix;
        OrderSubmitIntent pyIntent = seedPythonFillIntent(
                f, ethTask, f.allocation().getId(), "LONG", "OPEN",
                "0.1", "100000", pyOrd);
        OrderSubmitIntent target = pendingOpenIntent(f);
        BucketKey expectedKey = key(f);
        CountDownLatch targetHeld = new CountDownLatch(1);
        CountDownLatch targetRelease = new CountDownLatch(1);
        ExecutionBucketGate.testHook = (phase, bucketKey) -> {
            if (expectedKey.equals(bucketKey)
                    && "target-issue".equals(Thread.currentThread().getName())
                    && phase == GatePhase.AFTER_ACQUIRE) {
                targetHeld.countDown();
                awaitLatch(targetRelease);
            }
        };
        ExecutorService targetPool = namedPool("target-issue");
        try {
            Future<JsonNode> issueFuture = targetPool.submit(() -> admission(target.getOrderId()));
            assertThat(targetHeld.await(15, TimeUnit.SECONDS)).isTrue();
            PythonRun python = startPythonApply(pyIntent.getId(), fill(
                    pyOrd, pyIntent.getClientOrderId(), "100000", "1", "0",
                    "buy", "long", "ETH-USDT-SWAP", "trade-" + suffix));
            try {
                awaitDbCountAtLeast(
                        "Python 必须等待 Java 持有的规范桶事务门",
                        "select count(*) from pg_stat_activity where wait_event_type = 'Lock' "
                                + "and query ilike '%pg_advisory_xact_lock%'",
                        1);
                assertThat(python.process().isAlive()).isTrue();
                // Python 等待门时尚未取得任何业务行锁（intent/accounts 可 NOWAIT 独占）。
                assertThat(jdbcTemplate.queryForObject(
                        "select id from accounts where id = ? for update nowait",
                        Long.class, f.account().getId())).isEqualTo(f.account().getId());
                assertThat(jdbcTemplate.queryForObject(
                        "select id from order_submit_intents where id = ? for update nowait",
                        Long.class, pyIntent.getId())).isEqualTo(pyIntent.getId());

                targetRelease.countDown();
                JsonNode issueResult = issueFuture.get(30, TimeUnit.SECONDS);
                assertThat(issueResult.get("allowed").asBoolean())
                        .as(issueResult.toString()).isTrue();
                assertThat(python.awaitResult()).isEqualTo("APPLIED");
            } finally {
                targetRelease.countDown();
                python.close();
            }
            // ETH 持仓 margin 2000 + 目标 pending 200（pyIntent estMargin=0）= 2200 <= 60000。
            assertThat(positionMargin(f.account().getId(), ethTask.getId()))
                    .isEqualByComparingTo("2000");
            assertThat(bucketUsed(f.account().getId(), f.strategy().getId(), f.allocation().getId()))
                    .isEqualByComparingTo("2200");
            assertThat(DEEPCOIN.tradeWriteRequests()).isZero();
        } finally {
            targetPool.shutdownNow();
            ExecutionBucketGate.testHook = null;
        }
    }

    @Test
    void crossLanguage_pythonHoldsGate_javaConsumeWaitsThenRecomputesRejectOrAllow() throws Exception {
        runPythonHoldsGateConsume("2995", "1000", false, new BigDecimal("60100"));
        runPythonHoldsGateConsume("500", "1000", true, new BigDecimal("10200"));
    }

    private void runPythonHoldsGateConsume(
            String contracts, String price, boolean allowed, BigDecimal expectedUsed) throws Exception {
        DEEPCOIN.reset();
        Fixture f = fresh();
        TradeTask ethTask = fixtures.newTaskSameAccountStrategy(
                f, RealExecutionFixtureService.ETH, f.task().getAllocationId(), "60000");
        fixtures.prepareFreshCandle(
                RealExecutionFixtureService.ETH, "1h", new BigDecimal("100000"));
        String suffix = UUID.randomUUID().toString().substring(0, 8);
        String pyOrd = "ord-py-holds-" + suffix;
        BigDecimal quantity = new BigDecimal(contracts).multiply(new BigDecimal("0.1"));
        OrderSubmitIntent pyIntent = seedPythonFillIntent(
                f, ethTask, f.allocation().getId(), "LONG", "OPEN",
                quantity.toPlainString(), price, pyOrd);
        OrderSubmitIntent target = pendingOpenIntent(f);
        String token = issueAllowed(target);
        CountDownLatch blockerLocked = new CountDownLatch(1);
        CountDownLatch blockerRelease = new CountDownLatch(1);
        ExecutorService blockerPool = namedPool("account-blocker");
        ExecutorService consumePool = namedPool("target-consume");
        PythonRun python = null;
        try {
            Future<?> blocker = blockerPool.submit(() -> transactionTemplate.executeWithoutResult(status -> {
                entityManager.createNativeQuery(
                                "select id from accounts where id = :id for update")
                        .setParameter("id", f.account().getId())
                        .getSingleResult();
                blockerLocked.countDown();
                awaitLatch(blockerRelease);
            }));
            assertThat(blockerLocked.await(15, TimeUnit.SECONDS)).isTrue();

            python = startPythonApply(pyIntent.getId(), fill(
                    pyOrd, pyIntent.getClientOrderId(), price, contracts, "0",
                    "buy", "long", "ETH-USDT-SWAP", "trade-" + suffix));
            awaitDbCountAtLeast(
                    "Python 必须先取得规范桶门并等待 accounts 行锁",
                    "select count(*) from pg_stat_activity where wait_event_type = 'Lock' "
                            + "and query ilike '%accounts%'",
                    1);

            PermitConsumeResult[] holder = new PermitConsumeResult[1];
            Future<?> consumeFuture = consumePool.submit(
                    () -> holder[0] = permitService.consume(target.getOrderId(), token));
            awaitDbCountAtLeast(
                    "Java consume 必须先到达规范桶门并等待 Python 持门事务",
                    "select count(*) from pg_stat_activity where wait_event_type = 'Lock' "
                            + "and query ilike '%pg_advisory_xact_lock%'",
                    1);
            assertThat(consumeFuture.isDone()).isFalse();

            blockerRelease.countDown();
            blocker.get(20, TimeUnit.SECONDS);
            consumeFuture.get(30, TimeUnit.SECONDS);
            PermitConsumeResult consumeResult = holder[0];
            assertThat(consumeResult).isNotNull();
            assertThat(consumeResult.allowed()).as(consumeResult.toString()).isEqualTo(allowed);
            if (!allowed) {
                assertThat(consumeResult.code()).isEqualTo("BUCKET_BUDGET_EXCEEDED");
                OrderSubmitIntent after = intentRepository.findById(target.getId()).orElseThrow();
                assertThat(after.getState()).isEqualTo(OrderSubmitIntent.STATE_PENDING);
                assertThat(after.getAdmissionConsumedAt()).isNull();
                assertThat(after.getSendAttempts()).isZero();
            }
            assertThat(python.awaitResult()).isEqualTo("APPLIED");
            assertThat(positionMargin(f.account().getId(), ethTask.getId()))
                    .isEqualByComparingTo(expectedUsed.subtract(new BigDecimal("200")).toPlainString());
            assertThat(bucketUsed(f.account().getId(), f.strategy().getId(), f.allocation().getId()))
                    .isEqualByComparingTo(expectedUsed);
            if (allowed) {
                assertThat(expectedUsed).isLessThanOrEqualTo(new BigDecimal("60000"));
            }
            assertThat(DEEPCOIN.tradeWriteRequests()).isZero();
        } finally {
            blockerRelease.countDown();
            if (python != null) {
                python.close();
            }
            blockerPool.shutdownNow();
            consumePool.shutdownNow();
            ExecutionBucketGate.testHook = null;
        }
    }

    private OrderSubmitIntent seedPythonFillIntent(
            Fixture f,
            TradeTask task,
            Long allocationId,
            String direction,
            String effect,
            String quantity,
            String price,
            String venueOrderId) {
        OrderSubmitIntent intent = fixtures.seedOrderAndIntentForTask(
                f, task, allocationId, "OPEN", direction, effect,
                new BigDecimal(quantity), new BigDecimal(price), BigDecimal.ZERO);
        jdbcTemplate.update(
                "update order_submit_intents set venue_order_id = ? where id = ?",
                venueOrderId, intent.getId());
        jdbcTemplate.update(
                "update orders set venue_order_id = ?, status = 'SUBMITTED' where id = ?",
                venueOrderId, intent.getOrderId());
        return intentRepository.findById(intent.getId()).orElseThrow();
    }

    private static Map<String, Object> fill(
            String ordId,
            String clOrdId,
            String price,
            String size,
            String fee,
            String side,
            String posSide,
            String instId,
            String tradeId) {
        Map<String, Object> fill = new LinkedHashMap<>();
        fill.put("tradeId", tradeId);
        fill.put("ordId", ordId);
        fill.put("clOrdId", clOrdId);
        fill.put("fillPx", price);
        fill.put("fillSz", size);
        fill.put("feeCcy", "USDT");
        fill.put("fee", fee);
        fill.put("side", side);
        fill.put("posSide", posSide);
        fill.put("instId", instId);
        return fill;
    }

    private BigDecimal positionQuantity(long accountId, long taskId) {
        return jdbcTemplate.queryForObject(
                "select quantity from positions where account_id = ? and trade_task_id = ?",
                BigDecimal.class, accountId, taskId);
    }

    private BigDecimal positionMargin(long accountId, long taskId) {
        return jdbcTemplate.queryForObject(
                "select margin from positions where account_id = ? and trade_task_id = ?",
                BigDecimal.class, accountId, taskId);
    }

    private BigDecimal accountCash(long accountId) {
        return jdbcTemplate.queryForObject(
                "select cash from accounts where id = ?", BigDecimal.class, accountId);
    }

    private record PythonRun(Process process, Path outputFile) {
        String awaitResult() throws Exception {
            boolean finished = process.waitFor(60, TimeUnit.SECONDS);
            String output = Files.exists(outputFile)
                    ? Files.readString(outputFile, StandardCharsets.UTF_8)
                    : "";
            if (!finished) {
                process.destroyForcibly();
                throw new AssertionError("Python 子进程超时：" + sanitize(output));
            }
            if (process.exitValue() != 0) {
                throw new AssertionError("Python 子进程失败 exit=" + process.exitValue()
                        + " output=" + sanitize(output));
            }
            for (String line : output.split("\\R")) {
                if (line.startsWith("RESULT=")) {
                    return line.substring("RESULT=".length()).trim();
                }
            }
            throw new AssertionError("Python 子进程输出缺少 RESULT：" + sanitize(output));
        }

        void close() {
            if (process.isAlive()) {
                process.destroyForcibly();
            }
            try {
                Files.deleteIfExists(outputFile);
            } catch (Exception ignored) {
                // ignore cleanup
            }
        }
    }

    private PythonRun runPythonApply(long intentId, Map<String, Object> fill) throws Exception {
        PythonRun run = startPythonApply(intentId, fill);
        boolean finished = false;
        try {
            run.awaitResult();
            finished = true;
            return run;
        } finally {
            if (!finished) {
                run.close();
            }
        }
    }

    private PythonRun startPythonApply(long intentId, Map<String, Object> fill) throws Exception {
        Path repoRoot = locateRepoRoot();
        Path python = repoRoot.resolve("runtime/python/.venv/bin/python");
        Path scriptDir = repoRoot.resolve("runtime/python");
        if (!Files.isExecutable(python)) {
            throw new AssertionError("缺少 Python venv 解释器：" + python);
        }
        String code = """
                import json, sys
                from tradepulse_runtime.execution_engine import db
                conn = db.connect()
                try:
                    result = db.apply_perp_fill(conn, int(sys.argv[1]), json.loads(sys.argv[2]))
                    print("RESULT=" + str(result))
                finally:
                    conn.close()
                """;
        Path output = Files.createTempFile("r25-python-fill-", ".log");
        ProcessBuilder builder = new ProcessBuilder(
                python.toString(), "-c", code,
                Long.toString(intentId), jsonMapper.writeValueAsString(fill));
        builder.directory(scriptDir.toFile());
        builder.environment().put("PG_DSN", postgresDsn());
        builder.environment().put("PYTHONPATH", scriptDir.toString());
        builder.environment().put("PYTHONUNBUFFERED", "1");
        builder.redirectErrorStream(true);
        builder.redirectOutput(output.toFile());
        return new PythonRun(builder.start(), output);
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

    private static Path locateRepoRoot() {
        Path current = Paths.get(System.getProperty("user.dir")).toAbsolutePath();
        while (current != null) {
            if (Files.isDirectory(current.resolve("runtime/python"))
                    && Files.isDirectory(current.resolve("tradepulse-bootstrap"))) {
                return current;
            }
            current = current.getParent();
        }
        throw new IllegalStateException("repository root not found from " + System.getProperty("user.dir"));
    }

    private static String sanitize(String output) {
        String sanitized = output == null ? "" : output;
        sanitized = sanitized.replaceAll("postgresql://[^\\s\"']+", "postgresql://<redacted>");
        sanitized = sanitized.replaceAll("jdbc:[^\\s\"']+", "jdbc:<redacted>");
        return sanitized.length() > 2000 ? sanitized.substring(0, 2000) : sanitized;
    }

}
