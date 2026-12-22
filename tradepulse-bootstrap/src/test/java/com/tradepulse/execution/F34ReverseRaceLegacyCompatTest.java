package com.tradepulse.execution;

import static org.assertj.core.api.Assertions.assertThat;

import java.math.BigDecimal;
import java.sql.Connection;
import java.sql.PreparedStatement;
import java.sql.ResultSet;
import java.util.UUID;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.ExecutionException;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import java.util.concurrent.Future;
import java.util.concurrent.TimeUnit;

import javax.sql.DataSource;

import org.junit.jupiter.api.AfterAll;
import org.junit.jupiter.api.AfterEach;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.context.annotation.Import;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.test.context.DynamicPropertyRegistry;
import org.springframework.test.context.DynamicPropertySource;

import com.tradepulse.execution.support.DeepcoinTestServer;
import com.tradepulse.execution.support.RealExecutionFixtureService;
import com.tradepulse.execution.support.RealExecutionFixtureService.Fixture;
import com.tradepulse.paper.dto.request.CreateOrderRequest;
import com.tradepulse.paper.dto.response.OrderResponse;
import com.tradepulse.paper.repo.OrderRepository;
import com.tradepulse.paper.service.PaperService;
import com.tradepulse.web.ApiException;

/**
 * F-34 原始反向时序确定性反例（兼容 9efd8dc 旧实现，只使用旧公共接口与 JDBC）。
 *
 * <p>独立 JDBC 事务同时持有旧方案所需的 {@code strategy_allocations ... FOR SHARE} 行锁与
 * 新方案规范桶门 advisory lock；启动真实 {@link PaperService#createOrder} 写者，等待其到达
 * 旧行锁 / 新咨询门（pg_stat_activity 条件查询，无 sleep）。持锁事务随后把桶
 * {@code allocated_amount} 更新为 0 并提交：
 * <ul>
 *   <li>旧实现（9efd8dc）：写者已在门前用旧 snapshot（60000）通过准入；等桶行 FOR UPDATE
 *       放行后仍按旧 snapshot 落单与意图 → 本测试应失败（实际落单，未抛 422）；</li>
 *   <li>新实现（第 25 轮）：写者等待 advisory gate，门后 clear/重读最新 allocated_amount=0
 *       重评拒绝，抛 422 {@code REAL_ADMISSION_FAILED: BUCKET_BUDGET_EXCEEDED} 且零订单/意图。</li>
 * </ul>
 * 本文件不引用第 25 轮新增类/方法/hook，可直接复制到 9efd8dc 工作树编译运行。
 */
@SpringBootTest
@Import(RealExecutionFixtureService.class)
class F34ReverseRaceLegacyCompatTest {

    private static final DeepcoinTestServer DEEPCOIN = new DeepcoinTestServer().start();
    private volatile String waitDiagnostic = "";

    @DynamicPropertySource
    static void deepcoinProperties(DynamicPropertyRegistry registry) {
        registry.add("tradepulse.deepcoin.base-url", () -> DEEPCOIN.baseUrl());
        registry.add("tradepulse.deepcoin.real-submit-armed", () -> "true");
    }

    @AfterAll
    static void shutdownServer() {
        DEEPCOIN.shutdown();
    }

    @Autowired
    private RealExecutionFixtureService fixtures;
    @Autowired
    private PaperService paperService;
    @Autowired
    private OrderRepository orderRepository;
    @Autowired
    private com.tradepulse.execution.repo.OrderSubmitIntentRepository intentRepository;
    @Autowired
    private JdbcTemplate jdbcTemplate;
    @Autowired
    private DataSource dataSource;

    @BeforeEach
    void resetServer() {
        DEEPCOIN.reset();
    }

    @AfterEach
    void cleanServer() {
        DEEPCOIN.reset();
    }

    @Test
    void targetHoldsLegacyBucketShare_andNewAdvisoryGate_allocationZeroedBeforeCommit_writerMustReject()
            throws Exception {
        Fixture f = fixtures.newRealFixture(
                RealExecutionFixtureService.BTC, "100000", "60000", true, true);
        fixtures.prepareFreshCandle(
                RealExecutionFixtureService.BTC, "1h", new BigDecimal("100000"));
        long accountId = f.account().getId();
        long strategyId = f.strategy().getId();
        long allocationId = f.allocation().getId();
        String bucketGateKey =
                "tradepulse:execution-bucket:v1:" + accountId + ":" + strategyId;
        String clientOrderId = "legacy-race-" + UUID.randomUUID();
        CreateOrderRequest request = new CreateOrderRequest(
                f.account().getPublicId().toString(),
                RealExecutionFixtureService.BTC,
                "BUY",
                "0.01",
                "100000",
                "MARKET",
                null,
                clientOrderId,
                "PAPER",
                null,
                "LONG",
                "OPEN",
                5);

        ExecutorService writerPool = Executors.newSingleThreadExecutor(
                r -> new Thread(r, "legacy-f34-writer"));
        try (Connection holder = dataSource.getConnection()) {
            holder.setAutoCommit(false);
            boolean committed = false;
            try {
                // 同时取得旧方案桶行 FOR SHARE 与新方案事务级 advisory gate（规范键逐字一致）。
                try (PreparedStatement ps = holder.prepareStatement(
                        "SELECT id FROM strategy_allocations WHERE id = ? FOR SHARE")) {
                    ps.setLong(1, allocationId);
                    try (ResultSet rs = ps.executeQuery()) {
                        assertThat(rs.next()).isTrue();
                    }
                }
                try (PreparedStatement ps = holder.prepareStatement(
                        "SELECT pg_advisory_xact_lock(hashtextextended(CAST(? AS text), 0))")) {
                    ps.setString(1, bucketGateKey);
                    ps.execute();
                }

                Future<OrderResponse> writerFuture = writerPool.submit(() -> paperService.createOrder(
                        f.principal(), request, null, null, null,
                        f.strategy().getId(), false, allocationId, f.task().getId()));

                boolean reached = awaitWriterAtLegacyRowLockOrNewGate(writerFuture);
                assertThat(reached)
                        .as("写者应先完成门前评估并阻塞在旧桶行 FOR SHARE 或新 advisory gate 上；diagnostic="
                                + waitDiagnostic)
                        .isTrue();
                assertThat(writerFuture.isDone())
                        .as("持锁事务提交前写者必须保持等待，不能提前落单").isFalse();

                // 持锁事务把预算改为 0 后提交：旧实现按旧 snapshot 继续；新实现门后重读拒绝。
                try (PreparedStatement ps = holder.prepareStatement(
                        "UPDATE strategy_allocations SET allocated_amount = 0 WHERE id = ?")) {
                    ps.setLong(1, allocationId);
                    assertThat(ps.executeUpdate()).isEqualTo(1);
                }
                holder.commit();
                committed = true;

                OrderResponse success = null;
                Throwable failure = null;
                try {
                    success = writerFuture.get(30, TimeUnit.SECONDS);
                } catch (ExecutionException ex) {
                    failure = ex.getCause();
                }
                assertThat(success)
                        .as("原始 F-34 反向时序：写者必须门后重读最新 allocated_amount=0 并拒绝；"
                                + "旧实现会按旧 snapshot 落单成功")
                        .isNull();
                assertThat(failure).isInstanceOf(ApiException.class);
                ApiException api = (ApiException) failure;
                assertThat(api.getHttpStatus().value()).isEqualTo(422);
                assertThat(api.getMessage())
                        .isEqualTo("REAL_ADMISSION_FAILED: BUCKET_BUDGET_EXCEEDED");
                assertThat(orderRepository.findByClientOrderId(clientOrderId)).isEmpty();
                assertThat(intentRepository.findByTradeTaskId(f.task().getId())).isEmpty();
                assertThat(DEEPCOIN.tradeWriteRequests()).isZero();
            } finally {
                if (!committed) {
                    try {
                        holder.rollback();
                    } catch (Exception ignored) {
                        // cleanup
                    }
                }
            }
        } finally {
            writerPool.shutdownNow();
        }
    }

    private boolean awaitWriterAtLegacyRowLockOrNewGate(Future<OrderResponse> writerFuture) {
        // 测试内唯一处于 Lock wait 的活跃会话就是写者（holder 为 idle in transaction；
        // 不依赖 SQL 文本或 relation 名，旧实现可能等待 tuple/transactionid 锁）。
        String waitSql = "SELECT count(*) FROM pg_stat_activity "
                + "WHERE datname = current_database() "
                + "AND state = 'active' AND wait_event_type = 'Lock'";
        long deadline = System.nanoTime() + TimeUnit.SECONDS.toNanos(20);
        while (System.nanoTime() < deadline) {
            Long waiting = jdbcTemplate.queryForObject(waitSql, Long.class);
            if (waiting != null && waiting > 0) {
                return true;
            }
            if (writerFuture.isDone()) {
                waitDiagnostic = "writerFuture done";
                return false;
            }
            Thread.onSpinWait();
        }
        waitDiagnostic = String.valueOf(jdbcTemplate.queryForList(
                "SELECT pid, state, wait_event_type, wait_event, left(query, 300) AS query "
                        + "FROM pg_stat_activity WHERE wait_event_type IS NOT NULL OR state <> 'idle'"));
        return false;
    }
}
