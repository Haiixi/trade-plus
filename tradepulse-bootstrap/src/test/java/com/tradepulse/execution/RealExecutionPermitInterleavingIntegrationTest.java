package com.tradepulse.execution;

import static org.assertj.core.api.Assertions.assertThat;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.post;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.put;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.status;

import java.math.BigDecimal;
import java.time.Instant;
import java.util.List;
import java.util.Map;
import java.util.UUID;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import java.util.concurrent.Future;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.atomic.AtomicReference;

import org.junit.jupiter.api.AfterAll;
import org.junit.jupiter.api.AfterEach;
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

import jakarta.persistence.EntityManager;

import com.tradepulse.execution.domain.OrderSubmitIntent;
import com.tradepulse.execution.repo.OrderSubmitIntentRepository;
import com.tradepulse.execution.support.DeepcoinTestServer;
import com.tradepulse.execution.support.RealExecutionFixtureService;
import com.tradepulse.execution.support.RealExecutionFixtureService.Fixture;
import com.tradepulse.marketdata.domain.Candle;
import com.tradepulse.marketdata.repo.CandleRepository;
import com.tradepulse.paper.dto.request.CreateOrderRequest;
import com.tradepulse.paper.service.PaperService;
import com.tradepulse.position.domain.StrategyAllocation;
import com.tradepulse.position.repo.StrategyAllocationRepository;
import com.tradepulse.position.service.ExecutionModeService;
import com.tradepulse.trade.domain.TradeTask;

import tools.jackson.databind.JsonNode;
import tools.jackson.databind.json.JsonMapper;

/**
 * F-29 / F-30 / F-31 黑盒确定性交错测试：只使用 R21 之前已有的公开接口
 * （REST 内部准入、consume、分仓 PUT、既有仓储/fixture 与 JdbcTemplate），
 * 不引用本轮新增的任何 Java 方法或 seam。
 *
 * <p>交错方式：通过 {@link DeepcoinTestServer.PauseOnPath} 在阶段 A 的某次交易所只读调用处
 * 暂停请求线程，此时用独立已提交事务改变门禁状态，再放行；断言准入失败码正确、
 * 意图无令牌且仍 PENDING、交易所写请求为 0。
 */
@SpringBootTest
@AutoConfigureMockMvc
@Import(RealExecutionFixtureService.class)
class RealExecutionPermitInterleavingIntegrationTest {

    private static final String INTERNAL_TOKEN = "r22-internal-token-test";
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
    private RealExecutionFixtureService fixtures;
    @Autowired
    private OrderSubmitIntentRepository intentRepository;
    @Autowired
    private StrategyAllocationRepository allocationRepository;
    @Autowired
    private CandleRepository candleRepository;
    @Autowired
    private JdbcTemplate jdbcTemplate;
    @Autowired
    private TransactionTemplate transactionTemplate;
    @Autowired
    private EntityManager entityManager;
    @Autowired
    private ExecutionModeService executionModeService;
    @Autowired
    private ExecutionModeLock executionModeLock;
    @Autowired
    private PaperService paperService;
    @Autowired
    private ExecutionBucketGate bucketGate;

    @BeforeEach
    void resetServer() {
        DEEPCOIN.reset();
    }

    @AfterEach
    void restoreSystemClock() {
        DEEPCOIN.reset();
        ExecutionBucketGate.testHook = null;
    }

    // ------------------------------------------------------------------
    // helpers（只用旧接口）

    private Fixture fresh() {
        DEEPCOIN.reset();
        Fixture fixture = fixtures.newRealFixture(
                RealExecutionFixtureService.BTC, "100000", "60000", true, true);
        fixtures.prepareFreshCandle(RealExecutionFixtureService.BTC, "1h", new BigDecimal("100000"));
        return fixture;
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

    private void updateAllocation(
            Fixture f, String core, String satellite, String reserve, int leverage, String riskTier)
            throws Exception {
        mockMvc.perform(put("/api/v1/positions/allocation")
                        .param("accountPublicId", f.account().getPublicId().toString())
                        .header(HttpHeaders.AUTHORIZATION, "Bearer " + f.token())
                        .contentType(MediaType.APPLICATION_JSON)
                        .content(jsonMapper.writeValueAsString(Map.of(
                                "corePct", core,
                                "satellitePct", satellite,
                                "reservePct", reserve,
                                "leverage", leverage,
                                "riskTier", riskTier))))
                .andExpect(status().isOk());
    }

    private String issueAllowed(OrderSubmitIntent intent) throws Exception {
        JsonNode result = admission(intent.getOrderId());
        assertThat(result.get("allowed").asBoolean()).as(result.toString()).isTrue();
        return result.get("authorization").get("token").asString();
    }

    private record FallbackScenario(Fixture fixture, StrategyAllocation bucket) {
    }

    /** F-34：本交易无显式 allocationId，同账户+同策略存在回退资金桶（task/intent 均为 NULL allocation）。 */
    private FallbackScenario fallbackScenario(String bucketAmount) {
        DEEPCOIN.reset();
        Fixture f = fixtures.newRealFixture(
                RealExecutionFixtureService.BTC, "100000", bucketAmount, true, false);
        fixtures.prepareFreshCandle(RealExecutionFixtureService.BTC, "1h", new BigDecimal("100000"));
        StrategyAllocation bucket = allocationRepository.saveAndFlush(StrategyAllocation.of(
                f.user().getId(), f.account().getId(), f.strategy().getId(),
                new BigDecimal(bucketAmount), null));
        return new FallbackScenario(f, bucket);
    }

    private void deleteExactExecutionMode(Fixture f) {
        jdbcTemplate.update(
                "delete from execution_modes where account_id = ? and strategy_id = ? "
                        + "and instrument_id = ?",
                f.account().getId(), f.strategy().getId(), f.task().getInstrumentId());
    }

    private void setInstrumentMode(
            Fixture f, String mode, String maxNotional, Integer maxAutoOrders, boolean acknowledgedRisk) {
        executionModeService.upsert(
                f.account(), null, f.task().getInstrumentId(), mode,
                maxNotional, maxAutoOrders, acknowledgedRisk);
    }

    private void setAccountDefaultMode(
            Fixture f, String mode, String maxNotional, Integer maxAutoOrders, boolean acknowledgedRisk) {
        executionModeService.upsert(
                f.account(), null, null, mode, maxNotional, maxAutoOrders, acknowledgedRisk);
    }

    private void assertConsumeRejectedNoWrite(
            OrderSubmitIntent intent, String token, String expectedCode) throws Exception {
        JsonNode result = consume(intent.getOrderId(), token);
        assertThat(result.get("allowed").asBoolean()).as(result.toString()).isFalse();
        assertThat(result.get("code").asString()).isEqualTo(expectedCode);
        OrderSubmitIntent after = intentRepository.findById(intent.getId()).orElseThrow();
        assertThat(after.getState()).isEqualTo(OrderSubmitIntent.STATE_PENDING);
        assertThat(after.getAdmissionConsumedAt()).isNull();
        assertThat(after.getSendAttempts()).isZero();
        assertThat(DEEPCOIN.tradeWriteRequests()).isZero();
        assertThat(DEEPCOIN.nonGetRequests()).isZero();
    }

    /** 异步 consume 返回拒绝后的统一断言：目标意图仍 PENDING、未消费、零外写。 */
    private void assertRejectedPendingNoWrite(
            OrderSubmitIntent intent, JsonNode result, String expectedCode) {
        assertThat(result.get("allowed").asBoolean()).as(result.toString()).isFalse();
        assertThat(result.get("code").asString()).isEqualTo(expectedCode);
        OrderSubmitIntent after = intentRepository.findById(intent.getId()).orElseThrow();
        assertThat(after.getState()).isEqualTo(OrderSubmitIntent.STATE_PENDING);
        assertThat(after.getAdmissionConsumedAt()).isNull();
        assertThat(after.getSendAttempts()).isZero();
        assertThat(DEEPCOIN.tradeWriteRequests()).isZero();
        assertThat(DEEPCOIN.nonGetRequests()).isZero();
    }

    private CreateOrderRequest realOpenRequest(Fixture f) {
        return new CreateOrderRequest(
                f.account().getPublicId().toString(),
                f.task().getInstrumentId(),
                "BUY",
                "0.01",
                "100000",
                "MARKET",
                null,
                "r24-" + UUID.randomUUID(),
                "PAPER",
                null,
                "LONG",
                "OPEN",
                5);
    }

    /**
     * 在独立事务中执行写者动作，动作返回后暂停在提交前（持锁且写入未提交），
     * 由测试线程并行触发 consume 并观察等待，再放行提交。
     */
    private Future<?> submitPausedWriter(
            ExecutorService pool,
            CountDownLatch locked,
            CountDownLatch release,
            AtomicReference<Throwable> error,
            Runnable lockedAction) {
        return pool.submit(() -> {
            try {
                transactionTemplate.executeWithoutResult(status -> {
                    lockedAction.run();
                    locked.countDown();
                    awaitLatch(release);
                });
            } catch (Throwable ex) {
                error.set(ex);
                locked.countDown();
                throw new IllegalStateException(ex);
            }
        });
    }

    private JsonNode runConsumeWhileWriterPaused(
            ExecutorService pool,
            Future<?> writer,
            CountDownLatch release,
            AtomicReference<Throwable> writerError,
            OrderSubmitIntent pending,
            String token,
            String waitReason)
            throws Exception {
        CountDownLatch gateAttempted = new CountDownLatch(1);
        ExecutionBucketGate.testHook = (phase, key) -> {
            if (phase == ExecutionBucketGate.GatePhase.BEFORE_ACQUIRE) {
                gateAttempted.countDown();
            }
        };
        Future<JsonNode> consumeFuture;
        try {
            consumeFuture = pool.submit(() -> consume(pending.getOrderId(), token));
            assertThat(gateAttempted.await(15, TimeUnit.SECONDS)).as(waitReason).isTrue();
            assertThat(consumeFuture.isDone()).as(waitReason).isFalse();
            release.countDown();
            writer.get(15, TimeUnit.SECONDS);
            assertThat(writerError.get()).as("持锁写者事务应成功提交").isNull();
            return consumeFuture.get(25, TimeUnit.SECONDS);
        } finally {
            ExecutionBucketGate.testHook = null;
        }
    }

    @FunctionalInterface
    private interface Mutation {
        void run() throws Exception;
    }

    /** 在阶段 A 命中指定交易所读取时暂停，用独立已提交事务改变门禁状态后再放行。 */
    private JsonNode runInterleaved(long orderId, String pausePath, Mutation mutation)
            throws Exception {
        DeepcoinTestServer.PauseOnPath pause = DEEPCOIN.pauseOnceOnPath(pausePath);
        ExecutorService pool = Executors.newSingleThreadExecutor();
        try {
            Future<JsonNode> future = pool.submit(() -> admission(orderId));
            assertThat(pause.awaitReached(15_000))
                    .as("阶段 A 应命中暂停点：" + pausePath).isTrue();
            mutation.run();
            pause.release();
            return future.get(25, TimeUnit.SECONDS);
        } finally {
            pause.release();
            pool.shutdownNow();
        }
    }

    private void assertIssueRejected(
            Fixture f, OrderSubmitIntent intent, JsonNode result, String expectedCode) {
        assertThat(result.get("allowed").asBoolean()).as(result.toString()).isFalse();
        JsonNode checks = result.get("checks");
        assertThat(checks.isArray()).isTrue();
        List<String> failedCodes = new java.util.ArrayList<>();
        for (JsonNode check : checks) {
            if (!check.get("passed").asBoolean()) {
                failedCodes.add(check.get("code").asString());
                assertThat(check.get("messageZh").asString()).isNotBlank();
            }
        }
        assertThat(failedCodes).as(result.toString()).contains(expectedCode);
        assertThat(result.get("authorization") == null || result.get("authorization").isNull())
                .isTrue();
        OrderSubmitIntent after = intentRepository.findById(intent.getId()).orElseThrow();
        assertThat(after.getState()).isEqualTo(OrderSubmitIntent.STATE_PENDING);
        assertThat(after.getAdmissionToken()).isNull();
        assertThat(after.getAdmissionIssuedAt()).isNull();
        assertThat(after.getAdmissionExpiresAt()).isNull();
        assertThat(after.getAdmissionConsumedAt()).isNull();
        assertThat(DEEPCOIN.tradeWriteRequests()).isZero();
        assertThat(DEEPCOIN.nonGetRequests()).isZero();
    }

    // ------------------------------------------------------------------
    // 1. 评估（阶段 A）后、签发（阶段 B）前的门禁交错

    @Test
    void interleave_accountFrozen_afterEvaluate_rejected() throws Exception {
        Fixture f = fresh();
        OrderSubmitIntent pending = pendingOpenIntent(f);
        JsonNode result = runInterleaved(pending.getOrderId(), "/deepcoin/account/leverage-info",
                () -> jdbcTemplate.update(
                        "update accounts set status = 'FROZEN' where id = ?", f.account().getId()));
        assertIssueRejected(f, pending, result, "ACCOUNT_FROZEN");
    }

    @Test
    void interleave_riskKill_afterEvaluate_rejected() throws Exception {
        Fixture f = fresh();
        OrderSubmitIntent pending = pendingOpenIntent(f);
        JsonNode result = runInterleaved(pending.getOrderId(), "/deepcoin/account/leverage-info",
                () -> jdbcTemplate.update(
                        "insert into risk_states (account_id, kill_triggered_at, kill_reason, updated_at) "
                                + "values (?, NOW(), 'interleave kill', NOW()) "
                                + "on conflict (account_id) do update set "
                                + "kill_triggered_at = EXCLUDED.kill_triggered_at, "
                                + "kill_reason = EXCLUDED.kill_reason, updated_at = NOW()",
                        f.account().getId()));
        assertIssueRejected(f, pending, result, "RISK_KILL_SWITCH");
    }

    @Test
    void interleave_riskCooldown_afterEvaluate_rejected() throws Exception {
        Fixture f = fresh();
        OrderSubmitIntent pending = pendingOpenIntent(f);
        JsonNode result = runInterleaved(pending.getOrderId(), "/deepcoin/account/leverage-info",
                () -> jdbcTemplate.update(
                        "insert into risk_states (account_id, cooldown_until, updated_at) "
                                + "values (?, NOW() + INTERVAL '1 hour', NOW()) "
                                + "on conflict (account_id) do update set "
                                + "cooldown_until = EXCLUDED.cooldown_until, updated_at = NOW()",
                        f.account().getId()));
        assertIssueRejected(f, pending, result, "RISK_COOLDOWN");
    }

    @Test
    void interleave_riskLimitsTightened_afterEvaluate_rejected() throws Exception {
        Fixture f = fresh();
        OrderSubmitIntent pending = pendingOpenIntent(f);
        JsonNode result = runInterleaved(pending.getOrderId(), "/deepcoin/account/leverage-info",
                () -> {
                    Long limitId = jdbcTemplate.queryForObject(
                            "insert into risk_limits (scope, owner_id, updated_at) "
                                    + "values ('USER', ?, NOW()) returning id",
                            Long.class, f.user().getId());
                    jdbcTemplate.update(
                            "insert into risk_limit_items (limit_id, limit_key, low_value, "
                                    + "medium_value, high_value, action) "
                                    + "values (?, 'maxOrderNotionalMultiple', ?, ?, ?, 'REJECT')",
                            limitId, new BigDecimal("0.001"), new BigDecimal("0.001"),
                            new BigDecimal("0.001"));
                });
        assertIssueRejected(f, pending, result, "RISK_LIMIT_BREACH");
    }

    @Test
    void interleave_connectionInvalid_afterEvaluate_rejected() throws Exception {
        Fixture f = fresh();
        OrderSubmitIntent pending = pendingOpenIntent(f);
        JsonNode result = runInterleaved(pending.getOrderId(), "/deepcoin/account/leverage-info",
                () -> jdbcTemplate.update(
                        "update exchange_connections set status = 'INVALID', "
                                + "status_reason = 'INVALID_API_KEY' where id = ?",
                        f.connection().getId()));
        assertIssueRejected(f, pending, result, "ROUTE_CONNECTION_NOT_ACTIVE");
    }

    @Test
    void interleave_executionModeChanged_afterEvaluate_rejected() throws Exception {
        Fixture f = fresh();
        OrderSubmitIntent pending = pendingOpenIntent(f);
        JsonNode result = runInterleaved(pending.getOrderId(), "/deepcoin/account/leverage-info",
                () -> jdbcTemplate.update(
                        "update execution_modes set mode = 'MANUAL' where account_id = ? "
                                + "and strategy_id = ? and instrument_id = ?",
                        f.account().getId(), f.strategy().getId(),
                        f.task().getInstrumentId()));
        assertIssueRejected(f, pending, result, "EXECUTION_MODE_CHANGED");
    }

    @Test
    void interleave_taskDisabled_afterEvaluate_rejected() throws Exception {
        Fixture f = fresh();
        OrderSubmitIntent pending = pendingOpenIntent(f);
        JsonNode result = runInterleaved(pending.getOrderId(), "/deepcoin/account/leverage-info",
                () -> jdbcTemplate.update(
                        "update trade_tasks set enabled = false, suspended_reason = 'TASK_DISABLED' "
                                + "where id = ?",
                        f.task().getId()));
        assertIssueRejected(f, pending, result, "TASK_DISABLED");
    }

    @Test
    void interleave_d3Occupied_afterEvaluate_rejected() throws Exception {
        Fixture f = fresh();
        OrderSubmitIntent pending = pendingOpenIntent(f);
        // 阶段 A 在 step 9 读取 D3 占用后，才调用按 instId 的 positions 接口
        JsonNode result = runInterleaved(
                pending.getOrderId(), "/deepcoin/account/positions?instId=",
                () -> {
                    TradeTask second = fixtures.newSecondaryRealTask(f);
                    fixtures.seedIntentForTask(
                            f, second, "OPEN", "LONG", "OPEN",
                            new BigDecimal("0.001"), new BigDecimal("100000"));
                });
        assertIssueRejected(f, pending, result, "D3_TRADE_OCCUPIED");
    }

    @Test
    void interleave_bucketBudgetExceeded_afterEvaluate_rejected() throws Exception {
        Fixture f = fresh();
        OrderSubmitIntent pending = pendingOpenIntent(f);
        JsonNode result = runInterleaved(
                pending.getOrderId(), "/deepcoin/account/positions?instId=",
                () -> fixtures.seedOrderAndIntent(
                        f, "PENDING", "LONG", "OPEN", "MARKET",
                        new BigDecimal("0.01"), new BigDecimal("100000"),
                        new BigDecimal("59900")));
        assertIssueRejected(f, pending, result, "BUCKET_BUDGET_EXCEEDED");
    }

    @Test
    void interleave_strategyAndSubscriptionChanged_afterEvaluate_rejected() throws Exception {
        Fixture f = fresh();
        OrderSubmitIntent pending = pendingOpenIntent(f);
        JsonNode strategyResult = runInterleaved(
                pending.getOrderId(), "/deepcoin/account/leverage-info",
                () -> jdbcTemplate.update(
                        "update strategies set status = 'PAUSED' where id = ?", f.strategy().getId()));
        assertIssueRejected(f, pending, strategyResult, "STRATEGY_MISMATCH");

        Fixture f2 = fresh();
        OrderSubmitIntent pending2 = pendingOpenIntent(f2);
        JsonNode subscriptionResult = runInterleaved(
                pending2.getOrderId(), "/deepcoin/account/leverage-info",
                () -> jdbcTemplate.update(
                        "update strategy_subscriptions set status = 'PAUSED' where id = ?",
                        f2.subscription().getId()));
        assertIssueRejected(f2, pending2, subscriptionResult, "SUBSCRIPTION_MISMATCH");
    }

    @Test
    void interleave_positionAllocationChangedByPut_afterEvaluate_rejected() throws Exception {
        Fixture f = fresh();
        OrderSubmitIntent pending = pendingOpenIntent(f);
        // 经 PUT 接口修改分仓配置（底仓 100 / 卫星 0），使重评触发分仓硬顶拦截
        JsonNode result = runInterleaved(pending.getOrderId(), "/deepcoin/account/leverage-info",
                () -> updateAllocation(f, "100", "0", "0", 2, "MEDIUM"));
        assertIssueRejected(f, pending, result, "RISK_LIMIT_BREACH");
    }

    @Test
    void interleave_priceChangedByNewCandle_afterEvaluate_rejected() throws Exception {
        Fixture f = fresh();
        OrderSubmitIntent pending = pendingOpenIntent(f);
        // 阶段 A 已用旧 K 线完成风控；暂停在按 instId 的 positions（step 9，晚于价格读取）
        JsonNode result = runInterleaved(
                pending.getOrderId(), "/deepcoin/account/positions?instId=",
                () -> candleRepository.saveAndFlush(new Candle(
                        RealExecutionFixtureService.BTC, "BINANCE", "1h",
                        Instant.now().minusSeconds(30),
                        new BigDecimal("11000000"), new BigDecimal("11000001"),
                        new BigDecimal("10999999"), new BigDecimal("11000000"),
                        new BigDecimal("100"), "TEST", Instant.now(), Instant.now())));
        assertIssueRejected(f, pending, result, "RISK_LIMIT_BREACH");
    }

    // ------------------------------------------------------------------
    // 2. F-30 分仓配置数值 / CLOSE 豁免 / 并发串行

    @Test
    void positionAllocationChange_coreSatelliteReserve_afterIssue_rejectsConsume() throws Exception {
        assertPositionAllocationMutationRejected("70", "20", "10", 2, "MEDIUM");
    }

    @Test
    void positionAllocationChange_leverage_afterIssue_rejectsConsume() throws Exception {
        assertPositionAllocationMutationRejected("60", "30", "10", 5, "MEDIUM");
    }

    @Test
    void positionAllocationChange_riskTier_afterIssue_rejectsConsume() throws Exception {
        assertPositionAllocationMutationRejected("60", "30", "10", 2, "LOW");
    }

    private void assertPositionAllocationMutationRejected(
            String core, String satellite, String reserve, int leverage, String riskTier)
            throws Exception {
        Fixture f = fresh();
        updateAllocation(f, "60", "30", "10", 2, "MEDIUM");
        OrderSubmitIntent pending = pendingOpenIntent(f);
        String token = issueAllowed(pending);
        updateAllocation(f, core, satellite, reserve, leverage, riskTier);

        JsonNode result = consume(pending.getOrderId(), token);
        assertThat(result.get("allowed").asBoolean()).as(result.toString()).isFalse();
        assertThat(result.get("code").asString()).isEqualTo("POSITION_ALLOCATION_CHANGED");
        OrderSubmitIntent after = intentRepository.findById(pending.getId()).orElseThrow();
        assertThat(after.getState()).isEqualTo(OrderSubmitIntent.STATE_PENDING);
        assertThat(after.getAdmissionConsumedAt()).isNull();
        assertThat(after.getSendAttempts()).isZero();
        assertThat(DEEPCOIN.tradeWriteRequests()).isZero();
    }

    @Test
    void positionAllocationChange_reAdmissionUsesNewConfigNumerically() throws Exception {
        Fixture f = fresh();
        // 收紧为卫星 0%：此前默认 30% 下可开仓，重评必然触发分仓硬顶拦截（数值差异）
        updateAllocation(f, "100", "0", "0", 2, "MEDIUM");
        OrderSubmitIntent rejectedIntent = pendingOpenIntent(f);
        JsonNode rejected = admission(rejectedIntent.getOrderId());
        assertThat(rejected.get("allowed").asBoolean()).isFalse();
        assertThat(failedCodes(rejected)).contains("RISK_LIMIT_BREACH");
        assertThat(rejected.get("checks").toString()).contains("分仓硬顶拦截");
        OrderSubmitIntent afterRejected = intentRepository.findById(rejectedIntent.getId()).orElseThrow();
        assertThat(afterRejected.getAdmissionToken()).isNull();

        // 放宽为非阻塞的新配置（底仓 70 / 卫星 20 / 储备 10、杠杆 3）：
        // 重新准入通过，签发的 gate.positionAllocation.effective 反映新配置
        updateAllocation(f, "70", "20", "10", 3, "MEDIUM");
        OrderSubmitIntent allowedIntent = pendingOpenIntent(f);
        JsonNode allowed = admission(allowedIntent.getOrderId());
        assertThat(allowed.get("allowed").asBoolean()).as(allowed.toString()).isTrue();
        JsonNode effective = allowed.get("authorization").get("gate")
                .get("positionAllocation").get("effective");
        assertThat(effective.get("corePct").asString()).isEqualTo("70");
        assertThat(effective.get("satellitePct").asString()).isEqualTo("20");
        assertThat(effective.get("reservePct").asString()).isEqualTo("10");
        assertThat(effective.get("leverage").asInt()).isEqualTo(3);
        assertThat(effective.get("riskTier").asString()).isEqualTo("MEDIUM");
    }

    @Test
    void positionAllocationChange_closePermitStillConsumable() throws Exception {
        Fixture f = fresh();
        OrderSubmitIntent close = seedCloseScenario(f);
        String token = issueAllowed(close);
        updateAllocation(f, "100", "0", "0", 2, "MEDIUM");
        JsonNode result = consume(close.getOrderId(), token);
        assertThat(result.get("allowed").asBoolean()).as(result.toString()).isTrue();
        OrderSubmitIntent after = intentRepository.findById(close.getId()).orElseThrow();
        assertThat(after.getState()).isEqualTo(OrderSubmitIntent.STATE_SENDING);
        assertThat(after.getAdmissionConsumedAt()).isNotNull();
        assertThat(DEEPCOIN.tradeWriteRequests()).isZero();
    }

    @Test
    void putUpdateWaitsForAccountRowLock_thenCommitsNewConfig() throws Exception {
        Fixture f = fresh();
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
                awaitLatch(release);
            }));
            assertThat(locked.await(15, TimeUnit.SECONDS)).isTrue();
            Future<?> putFuture = pool.submit(() -> {
                try {
                    updateAllocation(f, "70", "20", "10", 2, "MEDIUM");
                } catch (Exception ex) {
                    throw new IllegalStateException(ex);
                }
                return null;
            });
            Thread.sleep(400);
            assertThat(putFuture.isDone())
                    .as("PUT 必须先取账户行排他锁，等待持锁事务释放").isFalse();
            release.countDown();
            holder.get(15, TimeUnit.SECONDS);
            putFuture.get(15, TimeUnit.SECONDS);
        } finally {
            release.countDown();
            pool.shutdownNow();
        }
        Map<String, Object> row = jdbcTemplate.queryForMap(
                "select core_pct, satellite_pct, reserve_pct from position_allocations "
                        + "where account_id = ?",
                f.account().getId());
        assertThat(new BigDecimal(row.get("core_pct").toString())).isEqualByComparingTo("70");
        assertThat(new BigDecimal(row.get("satellite_pct").toString())).isEqualByComparingTo("20");
    }

    @Test
    void issueWaitsForAccountLock_andReEvaluatesCommittedAllocation() throws Exception {
        Fixture f = fresh();
        OrderSubmitIntent pending = pendingOpenIntent(f);
        CountDownLatch locked = new CountDownLatch(1);
        CountDownLatch release = new CountDownLatch(1);
        ExecutorService pool = Executors.newFixedThreadPool(2);
        DeepcoinTestServer.PauseOnPath pause =
                DEEPCOIN.pauseOnceOnPath("/deepcoin/account/positions?instId=");
        try {
            Future<JsonNode> admissionFuture = pool.submit(() -> admission(pending.getOrderId()));
            assertThat(pause.awaitReached(15_000)).isTrue();
            // 阶段 A 在 step 9 positions 暂停时，另一事务持账户行锁并插入收紧后的分仓配置
            Future<?> holder = pool.submit(() -> transactionTemplate.executeWithoutResult(status -> {
                entityManager.createNativeQuery(
                                "select id from accounts where id = :id for update")
                        .setParameter("id", f.account().getId())
                        .getResultList();
                entityManager.createNativeQuery(
                                "insert into position_allocations (account_id, core_pct, "
                                        + "satellite_pct, reserve_pct, leverage, risk_tier, updated_at) "
                                        + "values (:accountId, :core, :satellite, :reserve, :leverage, "
                                        + "'MEDIUM', NOW())")
                        .setParameter("accountId", f.account().getId())
                        .setParameter("core", new BigDecimal("100"))
                        .setParameter("satellite", new BigDecimal("0"))
                        .setParameter("reserve", new BigDecimal("0"))
                        .setParameter("leverage", 2)
                        .executeUpdate();
                locked.countDown();
                awaitLatch(release);
            }));
            assertThat(locked.await(15, TimeUnit.SECONDS)).isTrue();
            pause.release();
            Thread.sleep(700);
            assertThat(admissionFuture.isDone())
                    .as("签发阶段 B 必须在 accounts FOR SHARE 上等待持锁事务").isFalse();
            release.countDown();
            holder.get(15, TimeUnit.SECONDS);
            JsonNode result = admissionFuture.get(25, TimeUnit.SECONDS);
            assertIssueRejected(f, pending, result, "RISK_LIMIT_BREACH");
        } finally {
            pause.release();
            release.countDown();
            pool.shutdownNow();
        }
    }

    @Test
    void issue_positionAllocationRowLockTimeout_returnsIssueBusyRetryable() throws Exception {
        Fixture f = fresh();
        updateAllocation(f, "60", "30", "10", 2, "MEDIUM");
        OrderSubmitIntent pending = pendingOpenIntent(f);
        CountDownLatch locked = new CountDownLatch(1);
        CountDownLatch release = new CountDownLatch(1);
        ExecutorService pool = Executors.newSingleThreadExecutor();
        try {
            Future<?> holder = pool.submit(() -> transactionTemplate.executeWithoutResult(status -> {
                entityManager.createNativeQuery(
                                "select id from position_allocations where account_id = :accountId "
                                        + "for update")
                        .setParameter("accountId", f.account().getId())
                        .getResultList();
                locked.countDown();
                awaitLatch(release);
            }));
            assertThat(locked.await(15, TimeUnit.SECONDS)).isTrue();
            long started = System.nanoTime();
            JsonNode result = admission(pending.getOrderId());
            long elapsedMillis = TimeUnit.NANOSECONDS.toMillis(System.nanoTime() - started);
            assertThat(result.get("allowed").asBoolean()).as(result.toString()).isFalse();
            assertThat(failedCodes(result)).contains("ADMISSION_ISSUE_BUSY");
            assertThat(result.get("checks").toString())
                    .contains("短期授权签发遇到行锁冲突，请重试");
            assertThat(result.get("authorization") == null || result.get("authorization").isNull())
                    .isTrue();
            assertThat(elapsedMillis)
                    .as("lock_timeout=3s 应在 3–5 秒内快速失败（实测 %d ms）", elapsedMillis)
                    .isBetween(2_000L, 6_000L);
            OrderSubmitIntent after = intentRepository.findById(pending.getId()).orElseThrow();
            assertThat(after.getState()).isEqualTo(OrderSubmitIntent.STATE_PENDING);
            assertThat(after.getAdmissionToken()).isNull();
            assertThat(DEEPCOIN.tradeWriteRequests()).isZero();
            release.countDown();
            holder.get(15, TimeUnit.SECONDS);
        } finally {
            release.countDown();
            pool.shutdownNow();
        }
    }

    @Test
    void consumeWaitsForAccountLock_andSeesCommittedAllocationChange() throws Exception {
        Fixture f = fresh();
        updateAllocation(f, "60", "30", "10", 2, "MEDIUM");
        OrderSubmitIntent pending = pendingOpenIntent(f);
        String token = issueAllowed(pending);
        CountDownLatch locked = new CountDownLatch(1);
        CountDownLatch release = new CountDownLatch(1);
        ExecutorService pool = Executors.newFixedThreadPool(2);
        try {
            Future<?> holder = pool.submit(() -> transactionTemplate.executeWithoutResult(status -> {
                entityManager.createNativeQuery(
                                "select id from accounts where id = :id for update")
                        .setParameter("id", f.account().getId())
                        .getResultList();
                entityManager.createNativeQuery(
                                "update position_allocations set core_pct = :core, "
                                        + "satellite_pct = :satellite, reserve_pct = :reserve, "
                                        + "updated_at = NOW() where account_id = :accountId")
                        .setParameter("core", new BigDecimal("70"))
                        .setParameter("satellite", new BigDecimal("20"))
                        .setParameter("reserve", new BigDecimal("10"))
                        .setParameter("accountId", f.account().getId())
                        .executeUpdate();
                locked.countDown();
                awaitLatch(release);
            }));
            assertThat(locked.await(15, TimeUnit.SECONDS)).isTrue();
            Future<JsonNode> consumeFuture = pool.submit(
                    () -> consume(pending.getOrderId(), token));
            Thread.sleep(400);
            assertThat(consumeFuture.isDone())
                    .as("consume 必须在 accounts FOR SHARE 上等待分仓更新事务").isFalse();
            release.countDown();
            holder.get(15, TimeUnit.SECONDS);
            JsonNode result = consumeFuture.get(25, TimeUnit.SECONDS);
            assertThat(result.get("allowed").asBoolean()).isFalse();
            assertThat(result.get("code").asString()).isEqualTo("POSITION_ALLOCATION_CHANGED");
            OrderSubmitIntent after = intentRepository.findById(pending.getId()).orElseThrow();
            assertThat(after.getState()).isEqualTo(OrderSubmitIntent.STATE_PENDING);
            assertThat(after.getAdmissionConsumedAt()).isNull();
            assertThat(DEEPCOIN.tradeWriteRequests()).isZero();
        } finally {
            release.countDown();
            pool.shutdownNow();
        }
    }

    @Test
    void positionAllocationCreatedAfterIssue_withSameDefaults_allowsConsume() throws Exception {
        Fixture f = fresh();
        OrderSubmitIntent pending = pendingOpenIntent(f);
        String token = issueAllowed(pending);
        // 签发时无分仓配置行（effective=默认 60/30/10、杠杆 2、MEDIUM），
        // 签发后经 PUT 创建相同生效配置行：rowId/updatedAtMicros 变化但 effective 不变，不得误拒
        updateAllocation(f, "60", "30", "10", 2, "MEDIUM");
        JsonNode result = consume(pending.getOrderId(), token);
        assertThat(result.get("allowed").asBoolean()).as(result.toString()).isTrue();
        OrderSubmitIntent after = intentRepository.findById(pending.getId()).orElseThrow();
        assertThat(after.getState()).isEqualTo(OrderSubmitIntent.STATE_SENDING);
        assertThat(after.getAdmissionConsumedAt()).isNotNull();
        assertThat(DEEPCOIN.tradeWriteRequests()).isZero();
    }

    @Test
    void positionAllocationResavedSameConfig_allowsConsume() throws Exception {
        Fixture f = fresh();
        updateAllocation(f, "60", "30", "10", 2, "MEDIUM");
        OrderSubmitIntent pending = pendingOpenIntent(f);
        String token = issueAllowed(pending);
        java.sql.Timestamp before = jdbcTemplate.queryForObject(
                "select updated_at from position_allocations where account_id = ?",
                java.sql.Timestamp.class, f.account().getId());
        Thread.sleep(20);
        updateAllocation(f, "60", "30", "10", 2, "MEDIUM");
        java.sql.Timestamp afterSave = jdbcTemplate.queryForObject(
                "select updated_at from position_allocations where account_id = ?",
                java.sql.Timestamp.class, f.account().getId());
        assertThat(afterSave.getTime()).isGreaterThan(before.getTime());
        JsonNode result = consume(pending.getOrderId(), token);
        assertThat(result.get("allowed").asBoolean()).as(result.toString()).isTrue();
        OrderSubmitIntent after = intentRepository.findById(pending.getId()).orElseThrow();
        assertThat(after.getState()).isEqualTo(OrderSubmitIntent.STATE_SENDING);
        assertThat(after.getAdmissionConsumedAt()).isNotNull();
        assertThat(DEEPCOIN.tradeWriteRequests()).isZero();
    }

    @Test
    void terminalSiblingIntent_notLockedByIssueOrConsume() throws Exception {
        Fixture f = fresh();
        OrderSubmitIntent terminal = fixtures.seedOrderAndIntent(
                f, "FILLED", "LONG", "OPEN", "MARKET", new BigDecimal("0.01"),
                new BigDecimal("100000"), new BigDecimal("10"));
        OrderSubmitIntent pending = pendingOpenIntent(f);
        CountDownLatch locked = new CountDownLatch(1);
        CountDownLatch release = new CountDownLatch(1);
        ExecutorService pool = Executors.newSingleThreadExecutor();
        try {
            Future<?> holder = pool.submit(() -> transactionTemplate.executeWithoutResult(status -> {
                entityManager.createNativeQuery(
                                "select id from order_submit_intents where id = :id for update")
                        .setParameter("id", terminal.getId())
                        .getResultList();
                locked.countDown();
                awaitLatch(release);
            }));
            assertThat(locked.await(15, TimeUnit.SECONDS)).isTrue();
            // 已 FILLED 的兄弟意图行被另一连接排他锁定期间，issue 与 consume 都不应加锁该行或被阻塞
            JsonNode result = admission(pending.getOrderId());
            assertThat(result.get("allowed").asBoolean()).as(result.toString()).isTrue();
            String token = result.get("authorization").get("token").asString();
            JsonNode consumed = consume(pending.getOrderId(), token);
            assertThat(consumed.get("allowed").asBoolean()).as(consumed.toString()).isTrue();
            OrderSubmitIntent after = intentRepository.findById(pending.getId()).orElseThrow();
            assertThat(after.getState()).isEqualTo(OrderSubmitIntent.STATE_SENDING);
            assertThat(DEEPCOIN.tradeWriteRequests()).isZero();
            release.countDown();
            holder.get(15, TimeUnit.SECONDS);
        } finally {
            release.countDown();
            pool.shutdownNow();
        }
    }

    @Test
    void fallbackStrategyBucket_recordedInGateAndRecheckedAtConsume() throws Exception {
        DEEPCOIN.reset();
        Fixture f = fixtures.newRealFixture(
                RealExecutionFixtureService.BTC, "100000", "60000", true, false);
        fixtures.prepareFreshCandle(RealExecutionFixtureService.BTC, "1h", new BigDecimal("100000"));
        StrategyAllocation bucket = allocationRepository.saveAndFlush(StrategyAllocation.of(
                f.user().getId(), f.account().getId(), f.strategy().getId(),
                new BigDecimal("60000"), null));
        OrderSubmitIntent pending = pendingOpenIntent(f);

        JsonNode allowed = admission(pending.getOrderId());
        assertThat(allowed.get("allowed").asBoolean()).as(allowed.toString()).isTrue();
        JsonNode gate = allowed.get("authorization").get("gate");
        assertThat(gate.get("allocation").get("strategyBucketId").asLong())
                .isEqualTo(bucket.getId());
        assertThat(gate.get("bucket").get("allocationId").asLong()).isEqualTo(bucket.getId());
        String token = allowed.get("authorization").get("token").asString();
        JsonNode consumed = consume(pending.getOrderId(), token);
        assertThat(consumed.get("allowed").asBoolean()).as(consumed.toString()).isTrue();
        assertThat(DEEPCOIN.tradeWriteRequests()).isZero();

        // 第二个场景：签发后回退桶被删除 -> 重新消费时应复核 strategyBucketId 变化并拒绝
        DEEPCOIN.reset();
        Fixture f2 = fixtures.newRealFixture(
                RealExecutionFixtureService.BTC, "100000", "60000", true, false);
        fixtures.prepareFreshCandle(RealExecutionFixtureService.BTC, "1h", new BigDecimal("100000"));
        StrategyAllocation bucket2 = allocationRepository.saveAndFlush(StrategyAllocation.of(
                f2.user().getId(), f2.account().getId(), f2.strategy().getId(),
                new BigDecimal("60000"), null));
        OrderSubmitIntent pending2 = pendingOpenIntent(f2);
        JsonNode allowed2 = admission(pending2.getOrderId());
        assertThat(allowed2.get("allowed").asBoolean()).as(allowed2.toString()).isTrue();
        String token2 = allowed2.get("authorization").get("token").asString();
        assertThat(allowed2.get("authorization").get("gate").get("allocation")
                .get("strategyBucketId").asLong()).isEqualTo(bucket2.getId());
        allocationRepository.delete(bucket2);
        allocationRepository.flush();
        JsonNode rejected = consume(pending2.getOrderId(), token2);
        assertThat(rejected.get("allowed").asBoolean()).isFalse();
        assertThat(rejected.get("code").asString()).isEqualTo("ALLOCATION_CHANGED");
        OrderSubmitIntent after = intentRepository.findById(pending2.getId()).orElseThrow();
        assertThat(after.getState()).isEqualTo(OrderSubmitIntent.STATE_PENDING);
        assertThat(after.getAdmissionConsumedAt()).isNull();
        assertThat(DEEPCOIN.tradeWriteRequests()).isZero();
    }

    // ------------------------------------------------------------------
    // 3. F-29 执行模式解析链：回退层变更原子失效旧许可；无影响层变更仍允许；咨询锁协议

    @Test
    void fallbackInstrumentMode_invalidatesIssuedPermit_andReAdmissionReflectsNewMode() throws Exception {
        Fixture f = fresh();
        deleteExactExecutionMode(f);
        setInstrumentMode(f, "AUTO", null, 3, true);
        OrderSubmitIntent pending = pendingOpenIntent(f);

        JsonNode issued = admission(pending.getOrderId());
        assertThat(issued.get("allowed").asBoolean()).as(issued.toString()).isTrue();
        JsonNode gate = issued.get("authorization").get("gate");
        JsonNode modeGate = gate.get("executionMode");
        assertThat(modeGate.get("effective").get("scope").asString()).isEqualTo("INSTRUMENT");
        assertThat(modeGate.get("effective").get("mode").asString()).isEqualTo("AUTO");
        JsonNode chain = modeGate.get("chain");
        assertThat(chain.size()).isEqualTo(3);
        assertThat(chain.get(0).get("scope").asString()).isEqualTo("EXACT");
        assertThat(chain.get(0).get("present").asBoolean()).isFalse();
        assertThat(chain.get(1).get("scope").asString()).isEqualTo("STRATEGY");
        assertThat(chain.get(1).get("present").asBoolean()).isFalse();
        assertThat(chain.get(2).get("scope").asString()).isEqualTo("INSTRUMENT");
        assertThat(chain.get(2).get("present").asBoolean()).isTrue();
        assertThat(chain.get(2).get("mode").asString()).isEqualTo("AUTO");
        String token = issued.get("authorization").get("token").asString();

        setInstrumentMode(f, "MANUAL", null, 2, false);
        assertConsumeRejectedNoWrite(pending, token, "EXECUTION_MODE_CHANGED");

        JsonNode reAdmitted = admission(pending.getOrderId());
        assertThat(reAdmitted.get("allowed").asBoolean()).as(reAdmitted.toString()).isTrue();
        JsonNode reMode = reAdmitted.get("authorization").get("gate").get("executionMode");
        assertThat(reMode.get("effective").get("scope").asString()).isEqualTo("INSTRUMENT");
        assertThat(reMode.get("effective").get("mode").asString()).isEqualTo("MANUAL");
        assertThat(reMode.get("effective").get("maxAutoOrdersPerDay").asInt()).isEqualTo(2);
        assertThat(reMode.get("chain").get(2).get("mode").asString()).isEqualTo("MANUAL");
        assertThat(DEEPCOIN.tradeWriteRequests()).isZero();
    }

    @Test
    void fallbackAccountDefaultMode_invalidatesIssuedPermit_andReAdmissionReflectsNewMode() throws Exception {
        Fixture f = fresh();
        deleteExactExecutionMode(f);
        setAccountDefaultMode(f, "AUTO_LIMITED", "123.4500", 5, true);
        OrderSubmitIntent pending = pendingOpenIntent(f);

        JsonNode issued = admission(pending.getOrderId());
        assertThat(issued.get("allowed").asBoolean()).as(issued.toString()).isTrue();
        JsonNode modeGate = issued.get("authorization").get("gate").get("executionMode");
        assertThat(modeGate.get("effective").get("scope").asString()).isEqualTo("ACCOUNT_DEFAULT");
        assertThat(modeGate.get("effective").get("mode").asString()).isEqualTo("AUTO_LIMITED");
        assertThat(modeGate.get("effective").get("maxNotionalPerOrder").asString())
                .isEqualTo("123.45");
        assertThat(modeGate.get("effective").get("maxAutoOrdersPerDay").asInt()).isEqualTo(5);
        assertThat(modeGate.get("effective").get("acknowledgedRisk").asBoolean()).isTrue();
        JsonNode chain = modeGate.get("chain");
        assertThat(chain.size()).isEqualTo(4);
        assertThat(chain.get(0).get("scope").asString()).isEqualTo("EXACT");
        assertThat(chain.get(0).get("present").asBoolean()).isFalse();
        assertThat(chain.get(1).get("scope").asString()).isEqualTo("STRATEGY");
        assertThat(chain.get(1).get("present").asBoolean()).isFalse();
        assertThat(chain.get(2).get("scope").asString()).isEqualTo("INSTRUMENT");
        assertThat(chain.get(2).get("present").asBoolean()).isFalse();
        assertThat(chain.get(3).get("scope").asString()).isEqualTo("ACCOUNT_DEFAULT");
        assertThat(chain.get(3).get("present").asBoolean()).isTrue();
        String token = issued.get("authorization").get("token").asString();

        setAccountDefaultMode(f, "AUTO", "999.000", 2, true);
        assertConsumeRejectedNoWrite(pending, token, "EXECUTION_MODE_CHANGED");

        JsonNode reAdmitted = admission(pending.getOrderId());
        assertThat(reAdmitted.get("allowed").asBoolean()).as(reAdmitted.toString()).isTrue();
        JsonNode reMode = reAdmitted.get("authorization").get("gate").get("executionMode");
        assertThat(reMode.get("effective").get("scope").asString()).isEqualTo("ACCOUNT_DEFAULT");
        assertThat(reMode.get("effective").get("mode").asString()).isEqualTo("AUTO");
        assertThat(reMode.get("effective").get("maxNotionalPerOrder").asString())
                .isEqualTo("999");
        assertThat(DEEPCOIN.tradeWriteRequests()).isZero();
    }

    @Test
    void phaseA_fallbackModeChanged_issueRejected() throws Exception {
        Fixture f = fresh();
        deleteExactExecutionMode(f);
        setInstrumentMode(f, "AUTO", null, 3, true);
        OrderSubmitIntent pending = pendingOpenIntent(f);
        JsonNode result = runInterleaved(pending.getOrderId(), "/deepcoin/account/leverage-info",
                () -> setInstrumentMode(f, "MANUAL", null, 2, false));
        assertIssueRejected(f, pending, result, "EXECUTION_MODE_CHANGED");
    }

    @Test
    void exactModePresent_lowerFallbackLayerChanges_doNotInvalidatePermit() throws Exception {
        Fixture f = fresh();
        OrderSubmitIntent pending = pendingOpenIntent(f);
        JsonNode issued = admission(pending.getOrderId());
        assertThat(issued.get("allowed").asBoolean()).as(issued.toString()).isTrue();
        assertThat(issued.get("authorization").get("gate").get("executionMode")
                .get("effective").get("scope").asString()).isEqualTo("EXACT");
        String token = issued.get("authorization").get("token").asString();

        setInstrumentMode(f, "MANUAL", null, 2, false);
        setAccountDefaultMode(f, "MANUAL", null, 2, false);
        executionModeService.upsert(
                f.account(), f.strategy().getId(), null, "MANUAL", null, 2, false);

        JsonNode consumed = consume(pending.getOrderId(), token);
        assertThat(consumed.get("allowed").asBoolean()).as(consumed.toString()).isTrue();
        OrderSubmitIntent after = intentRepository.findById(pending.getId()).orElseThrow();
        assertThat(after.getState()).isEqualTo(OrderSubmitIntent.STATE_SENDING);
        assertThat(after.getAdmissionConsumedAt()).isNotNull();
        assertThat(DEEPCOIN.tradeWriteRequests()).isZero();
    }

    @Test
    void unrelatedExecutionModeRows_doNotInvalidatePermit() throws Exception {
        Fixture f = fresh();
        deleteExactExecutionMode(f);
        setInstrumentMode(f, "AUTO", null, 3, true);
        OrderSubmitIntent pending = pendingOpenIntent(f);
        String token = issueAllowed(pending);

        var otherStrategy = fixtures.newStrategy(f.user(), RealExecutionFixtureService.BTC);
        executionModeService.upsert(
                f.account(), otherStrategy.getId(), f.task().getInstrumentId(),
                "AUTO", null, 3, true);
        executionModeService.upsert(
                f.account(), f.strategy().getId(), "BINANCE:SWAP:SOL-USDT",
                "AUTO", null, 3, true);

        JsonNode consumed = consume(pending.getOrderId(), token);
        assertThat(consumed.get("allowed").asBoolean()).as(consumed.toString()).isTrue();
        OrderSubmitIntent after = intentRepository.findById(pending.getId()).orElseThrow();
        assertThat(after.getState()).isEqualTo(OrderSubmitIntent.STATE_SENDING);
        assertThat(DEEPCOIN.tradeWriteRequests()).isZero();
    }

    @Test
    void closePermit_afterModeChange_consumeStillAllowed() throws Exception {
        Fixture f = fresh();
        deleteExactExecutionMode(f);
        setInstrumentMode(f, "AUTO", null, 3, true);
        OrderSubmitIntent close = seedCloseScenario(f);
        String token = issueAllowed(close);

        setInstrumentMode(f, "MANUAL", null, 2, false);
        JsonNode consumed = consume(close.getOrderId(), token);
        assertThat(consumed.get("allowed").asBoolean()).as(consumed.toString()).isTrue();
        OrderSubmitIntent after = intentRepository.findById(close.getId()).orElseThrow();
        assertThat(after.getState()).isEqualTo(OrderSubmitIntent.STATE_SENDING);
        assertThat(after.getAdmissionConsumedAt()).isNotNull();
        assertThat(DEEPCOIN.tradeWriteRequests()).isZero();
    }

    @Test
    void closePhaseA_modeChanged_issueAndConsumeStillAllowed() throws Exception {
        Fixture f = fresh();
        OrderSubmitIntent close = seedCloseScenario(f);
        JsonNode issued = runInterleaved(close.getOrderId(), "/deepcoin/account/leverage-info",
                () -> jdbcTemplate.update(
                        "update execution_modes set mode = 'MANUAL' where account_id = ? "
                                + "and strategy_id = ? and instrument_id = ?",
                        f.account().getId(), f.strategy().getId(),
                        f.task().getInstrumentId()));
        assertThat(issued.get("allowed").asBoolean()).as(issued.toString()).isTrue();
        String token = issued.get("authorization").get("token").asString();
        JsonNode consumed = consume(close.getOrderId(), token);
        assertThat(consumed.get("allowed").asBoolean()).as(consumed.toString()).isTrue();
        OrderSubmitIntent after = intentRepository.findById(close.getId()).orElseThrow();
        assertThat(after.getState()).isEqualTo(OrderSubmitIntent.STATE_SENDING);
        assertThat(after.getAdmissionConsumedAt()).isNotNull();
        assertThat(DEEPCOIN.tradeWriteRequests()).isZero();
    }

    @Test
    void upsertWaitsForPermitSharedModeLock_thenCommitsNewMode() throws Exception {
        Fixture f = fresh();
        deleteExactExecutionMode(f);
        setInstrumentMode(f, "AUTO", null, 3, true);
        CountDownLatch locked = new CountDownLatch(1);
        CountDownLatch release = new CountDownLatch(1);
        ExecutorService pool = Executors.newFixedThreadPool(2);
        try {
            Future<?> holder = pool.submit(() -> transactionTemplate.executeWithoutResult(status -> {
                executionModeLock.lockShared(f.account().getId());
                locked.countDown();
                awaitLatch(release);
            }));
            assertThat(locked.await(15, TimeUnit.SECONDS)).isTrue();
            Future<?> upsertFuture = pool.submit(() -> {
                setInstrumentMode(f, "MANUAL", null, 2, false);
                return null;
            });
            Thread.sleep(400);
            assertThat(upsertFuture.isDone())
                    .as("执行模式写者必须等待签发/消费持有的共享咨询锁").isFalse();
            release.countDown();
            holder.get(15, TimeUnit.SECONDS);
            upsertFuture.get(15, TimeUnit.SECONDS);
        } finally {
            release.countDown();
            pool.shutdownNow();
        }
        String mode = jdbcTemplate.queryForObject(
                "select mode from execution_modes where account_id = ? and strategy_id is null "
                        + "and instrument_id = ?",
                String.class, f.account().getId(), f.task().getInstrumentId());
        assertThat(mode).isEqualTo("MANUAL");
    }

    @Test
    void consumeWaitsForExclusiveModeLock_andRejectsChangedMode() throws Exception {
        Fixture f = fresh();
        deleteExactExecutionMode(f);
        setInstrumentMode(f, "AUTO", null, 3, true);
        OrderSubmitIntent pending = pendingOpenIntent(f);
        String token = issueAllowed(pending);
        CountDownLatch locked = new CountDownLatch(1);
        CountDownLatch release = new CountDownLatch(1);
        ExecutorService pool = Executors.newFixedThreadPool(2);
        try {
            Future<?> holder = pool.submit(() -> transactionTemplate.executeWithoutResult(status -> {
                executionModeLock.lockExclusive(f.account().getId());
                entityManager.createNativeQuery(
                                "update execution_modes set mode = 'MANUAL' where account_id = :accountId "
                                        + "and strategy_id is null and instrument_id = :instrumentId")
                        .setParameter("accountId", f.account().getId())
                        .setParameter("instrumentId", f.task().getInstrumentId())
                        .executeUpdate();
                locked.countDown();
                awaitLatch(release);
            }));
            assertThat(locked.await(15, TimeUnit.SECONDS)).isTrue();
            Future<JsonNode> consumeFuture = pool.submit(
                    () -> consume(pending.getOrderId(), token));
            Thread.sleep(400);
            assertThat(consumeFuture.isDone())
                    .as("consume 必须等待执行模式写者的排他咨询锁").isFalse();
            release.countDown();
            holder.get(15, TimeUnit.SECONDS);
            JsonNode result = consumeFuture.get(25, TimeUnit.SECONDS);
            assertThat(result.get("allowed").asBoolean()).as(result.toString()).isFalse();
            assertThat(result.get("code").asString()).isEqualTo("EXECUTION_MODE_CHANGED");
            OrderSubmitIntent after = intentRepository.findById(pending.getId()).orElseThrow();
            assertThat(after.getState()).isEqualTo(OrderSubmitIntent.STATE_PENDING);
            assertThat(after.getAdmissionConsumedAt()).isNull();
            assertThat(after.getSendAttempts()).isZero();
            assertThat(DEEPCOIN.tradeWriteRequests()).isZero();
        } finally {
            release.countDown();
            pool.shutdownNow();
        }
    }

    // ------------------------------------------------------------------
    // 4. F-34 NULL allocation 归属回退桶：统计口径、跨合约共享、交错拒绝与不误伤

    @Test
    void fallbackBucket_nullAllocationIntent_reservesBudget_forNextAdmission() throws Exception {
        FallbackScenario s = fallbackScenario("60000");
        Fixture f = s.fixture();
        fixtures.seedOrderAndIntent(
                f, "PENDING", "LONG", "OPEN", "MARKET",
                new BigDecimal("0.01"), new BigDecimal("100000"), new BigDecimal("59900"));
        OrderSubmitIntent next = pendingOpenIntent(f);
        JsonNode result = admission(next.getOrderId());
        assertIssueRejected(f, next, result, "BUCKET_BUDGET_EXCEEDED");
    }

    @Test
    void fallbackBucket_nullAllocationPositionMargin_reservesBudget() throws Exception {
        FallbackScenario s = fallbackScenario("60000");
        Fixture f = s.fixture();
        fixtures.seedPositionForTask(
                f, f.task(), null, "LONG", "0.01", "100000", 5, "59900");
        OrderSubmitIntent next = pendingOpenIntent(f);
        JsonNode result = admission(next.getOrderId());
        assertIssueRejected(f, next, result, "BUCKET_BUDGET_EXCEEDED");
    }

    @Test
    void fallbackBucket_crossContractNullPosition_reservesBudget() throws Exception {
        FallbackScenario s = fallbackScenario("60000");
        Fixture f = s.fixture();
        fixtures.seedPositionForTask(
                f, f.task(), null, "LONG", "0.01", "100000", 5, "59900");
        TradeTask ethTask = fixtures.newTaskSameAccountStrategy(
                f, RealExecutionFixtureService.ETH, null, "60000");
        fixtures.prepareFreshCandle(
                RealExecutionFixtureService.ETH, "1h", new BigDecimal("100000"));
        OrderSubmitIntent ethIntent = fixtures.seedOrderAndIntentForTask(
                f, ethTask, null, "PENDING", "LONG", "OPEN",
                new BigDecimal("0.1"), new BigDecimal("100000"), new BigDecimal("2000"));
        JsonNode result = admission(ethIntent.getOrderId());
        assertIssueRejected(f, ethIntent, result, "BUCKET_BUDGET_EXCEEDED");
    }

    @Test
    void fallbackBucket_nullAndExplicitAllocation_mixedCountsOnce() throws Exception {
        FallbackScenario s = fallbackScenario("1000");
        Fixture f = s.fixture();
        fixtures.seedOrderAndIntentForTask(
                f, f.task(), s.bucket().getId(), "PENDING", "LONG", "OPEN",
                new BigDecimal("0.01"), new BigDecimal("100000"), new BigDecimal("400"));
        fixtures.seedOrderAndIntent(
                f, "PENDING", "LONG", "OPEN", "MARKET",
                new BigDecimal("0.01"), new BigDecimal("100000"), new BigDecimal("400"));
        OrderSubmitIntent next = pendingOpenIntent(f);

        JsonNode allowed = admission(next.getOrderId());
        assertThat(allowed.get("allowed").asBoolean()).as(allowed.toString()).isTrue();
        JsonNode gate = allowed.get("authorization").get("gate");
        assertThat(gate.get("bucket").get("allocationId").asLong()).isEqualTo(s.bucket().getId());
        assertThat(gate.get("bucket").get("usedMargin").asString()).isEqualTo("800");
        String token = allowed.get("authorization").get("token").asString();
        JsonNode consumed = consume(next.getOrderId(), token);
        assertThat(consumed.get("allowed").asBoolean()).as(consumed.toString()).isTrue();
        assertThat(DEEPCOIN.tradeWriteRequests()).isZero();
    }

    @Test
    void fallbackBucket_otherBucketIntents_notCounted() throws Exception {
        FallbackScenario s = fallbackScenario("60000");
        Fixture f = s.fixture();
        TradeTask otherTask = fixtures.newTaskWithNewStrategyAndBucket(
                f, RealExecutionFixtureService.ETH, "60000", "60000");
        fixtures.seedOrderAndIntentForTask(
                f, otherTask, otherTask.getAllocationId(), "PENDING", "LONG", "OPEN",
                new BigDecimal("0.001"), new BigDecimal("100000"), new BigDecimal("59900"));
        fixtures.seedOrderAndIntentForTask(
                f, otherTask, null, "PENDING", "LONG", "OPEN",
                new BigDecimal("0.001"), new BigDecimal("100000"), new BigDecimal("59900"));
        OrderSubmitIntent next = pendingOpenIntent(f);
        JsonNode allowed = admission(next.getOrderId());
        assertThat(allowed.get("allowed").asBoolean()).as(allowed.toString()).isTrue();
        JsonNode gate = allowed.get("authorization").get("gate");
        assertThat(gate.get("bucket").get("allocationId").asLong()).isEqualTo(s.bucket().getId());
        assertThat(gate.get("bucket").get("usedMargin").asString()).isEqualTo("0");
    }

    @Test
    void fallbackBucket_nullIntentInsertedAfterIssue_rejectsConsume() throws Exception {
        FallbackScenario s = fallbackScenario("60000");
        Fixture f = s.fixture();
        OrderSubmitIntent pending = pendingOpenIntent(f);
        String token = issueAllowed(pending);
        fixtures.seedOrderAndIntent(
                f, "PENDING", "LONG", "OPEN", "MARKET",
                new BigDecimal("0.01"), new BigDecimal("100000"), new BigDecimal("59900"));
        assertConsumeRejectedNoWrite(pending, token, "BUCKET_BUDGET_EXCEEDED");
    }

    @Test
    void fallbackBucket_nullPositionInsertedAfterIssue_otherContract_rejectsConsume() throws Exception {
        FallbackScenario s = fallbackScenario("60000");
        Fixture f = s.fixture();
        TradeTask ethTask = fixtures.newTaskSameAccountStrategy(
                f, RealExecutionFixtureService.ETH, null, "60000");
        OrderSubmitIntent pending = pendingOpenIntent(f);
        String token = issueAllowed(pending);
        fixtures.seedPositionForTask(
                f, ethTask, null, "LONG", "0.01", "100000", 5, "59900");
        assertConsumeRejectedNoWrite(pending, token, "BUCKET_BUDGET_EXCEEDED");
    }

    @Test
    void fallbackBucket_bucketLockWait_committedNullIntent_rejectsConsume() throws Exception {
        FallbackScenario s = fallbackScenario("60000");
        Fixture f = s.fixture();
        OrderSubmitIntent pending = pendingOpenIntent(f);
        String token = issueAllowed(pending);
        CountDownLatch locked = new CountDownLatch(1);
        CountDownLatch release = new CountDownLatch(1);
        ExecutorService pool = Executors.newFixedThreadPool(2);
        try {
            Future<?> holder = pool.submit(() -> transactionTemplate.executeWithoutResult(status -> {
                bucketGate.lock(f.account().getId(), f.strategy().getId());
                fixtures.seedOrderAndIntent(
                        f, "PENDING", "LONG", "OPEN", "MARKET",
                        new BigDecimal("0.01"), new BigDecimal("100000"),
                        new BigDecimal("59900"));
                locked.countDown();
                awaitLatch(release);
            }));
            assertThat(locked.await(15, TimeUnit.SECONDS)).isTrue();
            CountDownLatch gateAttempted = new CountDownLatch(1);
            ExecutionBucketGate.testHook = (phase, key) -> {
                if (phase == ExecutionBucketGate.GatePhase.BEFORE_ACQUIRE) {
                    gateAttempted.countDown();
                }
            };
            Future<JsonNode> consumeFuture = pool.submit(
                    () -> consume(pending.getOrderId(), token));
            assertThat(gateAttempted.await(15, TimeUnit.SECONDS))
                    .as("consume 必须先到达规范桶串行门").isTrue();
            assertThat(consumeFuture.isDone())
                    .as("consume 必须在规范桶串行门上等待持门事务").isFalse();
            release.countDown();
            holder.get(15, TimeUnit.SECONDS);
            JsonNode result = consumeFuture.get(25, TimeUnit.SECONDS);
            assertThat(result.get("allowed").asBoolean()).as(result.toString()).isFalse();
            assertThat(result.get("code").asString()).isEqualTo("BUCKET_BUDGET_EXCEEDED");
            OrderSubmitIntent after = intentRepository.findById(pending.getId()).orElseThrow();
            assertThat(after.getState()).isEqualTo(OrderSubmitIntent.STATE_PENDING);
            assertThat(after.getAdmissionConsumedAt()).isNull();
            assertThat(after.getSendAttempts()).isZero();
            assertThat(DEEPCOIN.tradeWriteRequests()).isZero();
        } finally {
            release.countDown();
            pool.shutdownNow();
        }
    }

    @Test
    void fallbackBucket_realOrderWriter_holdsBucketLock_consumeWaitsThenRejects() throws Exception {
        FallbackScenario s = fallbackScenario("60000");
        Fixture f = s.fixture();
        OrderSubmitIntent pending = pendingOpenIntent(f);
        String token = issueAllowed(pending);
        CountDownLatch locked = new CountDownLatch(1);
        CountDownLatch release = new CountDownLatch(1);
        AtomicReference<Throwable> writerError = new AtomicReference<>();
        ExecutorService pool = Executors.newFixedThreadPool(2);
        try {
            // 生产写者 PaperService.createOrder：任务/订单 allocationId 均为 NULL，归属回退桶
            Future<?> writer = submitPausedWriter(pool, locked, release, writerError, () ->
                    paperService.createOrder(
                            f.principal(), realOpenRequest(f), null, null, null,
                            f.strategy().getId(), false, null, f.task().getId()));
            assertThat(locked.await(15, TimeUnit.SECONDS))
                    .as("生产写者应完成建单并持回退桶行锁暂停在提交前").isTrue();
            assertThat(writerError.get()).as("生产写者建单应成功").isNull();
            JsonNode result = runConsumeWhileWriterPaused(
                    pool, writer, release, writerError, pending, token,
                    "consume 必须在规范桶串行门上等待持门生产写者事务");
            assertRejectedPendingNoWrite(pending, result, "ORDERS_PER_DAY_CHANGED");
        } finally {
            release.countDown();
            pool.shutdownNow();
        }
    }

    @Test
    void explicitTaskBucket_realOrderWriter_holdsBucketLock_consumeWaitsThenRejects() throws Exception {
        Fixture f = fresh();
        assertThat(f.task().getAllocationId()).isEqualTo(f.allocation().getId());
        OrderSubmitIntent pending = pendingOpenIntent(f);
        String token = issueAllowed(pending);
        CountDownLatch locked = new CountDownLatch(1);
        CountDownLatch release = new CountDownLatch(1);
        AtomicReference<Throwable> writerError = new AtomicReference<>();
        ExecutorService pool = Executors.newFixedThreadPool(2);
        try {
            // 任务有显式 allocationId（订单未显式传桶），生产写者必须按 task.getAllocationId 锁桶
            Future<?> writer = submitPausedWriter(pool, locked, release, writerError, () ->
                    paperService.createOrder(
                            f.principal(), realOpenRequest(f), null, null, null,
                            f.strategy().getId(), false, null, f.task().getId()));
            assertThat(locked.await(15, TimeUnit.SECONDS))
                    .as("生产写者应完成建单并持显式桶行锁暂停在提交前").isTrue();
            assertThat(writerError.get()).as("生产写者建单应成功").isNull();
            JsonNode result = runConsumeWhileWriterPaused(
                    pool, writer, release, writerError, pending, token,
                    "consume 必须在规范桶串行门上等待持门生产写者事务");
            assertRejectedPendingNoWrite(pending, result, "ORDERS_PER_DAY_CHANGED");
        } finally {
            release.countDown();
            pool.shutdownNow();
        }
    }

    @Test
    void explicitOrderBucket_realOrderWriter_holdsBucketLock_consumeWaitsThenRejects() throws Exception {
        Fixture f = fresh();
        OrderSubmitIntent pending = pendingOpenIntent(f);
        String token = issueAllowed(pending);
        CountDownLatch locked = new CountDownLatch(1);
        CountDownLatch release = new CountDownLatch(1);
        AtomicReference<Throwable> writerError = new AtomicReference<>();
        ExecutorService pool = Executors.newFixedThreadPool(2);
        try {
            // 订单显式 allocationId 优先于任务归属：生产写者必须锁订单指定的桶行
            Future<?> writer = submitPausedWriter(pool, locked, release, writerError, () ->
                    paperService.createOrder(
                            f.principal(), realOpenRequest(f), null, null, null,
                            f.strategy().getId(), false,
                            f.task().getAllocationId(), f.task().getId()));
            assertThat(locked.await(15, TimeUnit.SECONDS))
                    .as("生产写者应完成建单并持显式桶行锁暂停在提交前").isTrue();
            assertThat(writerError.get()).as("生产写者建单应成功").isNull();
            JsonNode result = runConsumeWhileWriterPaused(
                    pool, writer, release, writerError, pending, token,
                    "consume 必须在订单显式桶行 FOR SHARE 上等待持桶行锁的生产写者事务");
            assertRejectedPendingNoWrite(pending, result, "ORDERS_PER_DAY_CHANGED");
        } finally {
            release.countDown();
            pool.shutdownNow();
        }
    }

    @Test
    void fallbackBucket_crossContractPositionWriter_holdsBucketLock_consumeWaitsThenRejects()
            throws Exception {
        FallbackScenario s = fallbackScenario("60000");
        Fixture f = s.fixture();
        TradeTask ethTask = fixtures.newTaskSameAccountStrategy(
                f, RealExecutionFixtureService.ETH, null, "60000");
        OrderSubmitIntent pending = pendingOpenIntent(f);
        String token = issueAllowed(pending);
        CountDownLatch locked = new CountDownLatch(1);
        CountDownLatch release = new CountDownLatch(1);
        AtomicReference<Throwable> writerError = new AtomicReference<>();
        ExecutorService pool = Executors.newFixedThreadPool(2);
        try {
            // 持仓写者（与生产同口径先取规范桶门）持门后提交跨合约 ETH 高保证金持仓
            Future<?> writer = submitPausedWriter(pool, locked, release, writerError, () -> {
                bucketGate.lock(f.account().getId(), f.strategy().getId());
                fixtures.seedPositionForTask(
                        f, ethTask, null, "LONG", "0.01", "100000", 5, "59900");
            });
            assertThat(locked.await(15, TimeUnit.SECONDS))
                    .as("持仓写者应持回退桶行锁并插入跨合约持仓后暂停在提交前").isTrue();
            assertThat(writerError.get()).as("持仓写者插入应成功").isNull();
            JsonNode result = runConsumeWhileWriterPaused(
                    pool, writer, release, writerError, pending, token,
                    "consume 必须在规范桶串行门上等待持门跨合约持仓写者事务");
            assertRejectedPendingNoWrite(pending, result, "BUCKET_BUDGET_EXCEEDED");
        } finally {
            release.countDown();
            pool.shutdownNow();
        }
    }

    @Test
    void fallbackBucket_closePermit_allowed_evenWhenNullIntentOverBudget() throws Exception {
        FallbackScenario s = fallbackScenario("60000");
        Fixture f = s.fixture();
        fixtures.seedOrderAndIntent(
                f, "PENDING", "LONG", "OPEN", "MARKET",
                new BigDecimal("0.01"), new BigDecimal("100000"), new BigDecimal("100000"));
        OrderSubmitIntent close = seedCloseScenario(f);
        String token = issueAllowed(close);
        JsonNode consumed = consume(close.getOrderId(), token);
        assertThat(consumed.get("allowed").asBoolean()).as(consumed.toString()).isTrue();
        OrderSubmitIntent after = intentRepository.findById(close.getId()).orElseThrow();
        assertThat(after.getState()).isEqualTo(OrderSubmitIntent.STATE_SENDING);
        assertThat(after.getAdmissionConsumedAt()).isNotNull();
        assertThat(DEEPCOIN.tradeWriteRequests()).isZero();
    }

    @Test
    void phaseA_nullIntentInserted_issueRejected() throws Exception {
        FallbackScenario s = fallbackScenario("60000");
        Fixture f = s.fixture();
        OrderSubmitIntent pending = pendingOpenIntent(f);
        JsonNode result = runInterleaved(
                pending.getOrderId(), "/deepcoin/account/positions?instId=",
                () -> fixtures.seedOrderAndIntent(
                        f, "PENDING", "LONG", "OPEN", "MARKET",
                        new BigDecimal("0.01"), new BigDecimal("100000"),
                        new BigDecimal("59900")));
        assertIssueRejected(f, pending, result, "BUCKET_BUDGET_EXCEEDED");
    }

    private static List<String> failedCodes(JsonNode result) {
        List<String> codes = new java.util.ArrayList<>();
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

    private static void awaitLatch(CountDownLatch latch) {
        try {
            if (!latch.await(20, TimeUnit.SECONDS)) {
                throw new IllegalStateException("latch release timeout");
            }
        } catch (InterruptedException ex) {
            Thread.currentThread().interrupt();
            throw new IllegalStateException(ex);
        }
    }
}
