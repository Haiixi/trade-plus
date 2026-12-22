package com.tradepulse.execution;

import static org.assertj.core.api.Assertions.assertThat;

import java.math.BigDecimal;
import java.util.List;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.ExecutionException;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import java.util.concurrent.Future;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.TimeoutException;
import java.util.concurrent.atomic.AtomicBoolean;
import java.util.function.BooleanSupplier;

import org.junit.jupiter.api.AfterEach;
import org.junit.jupiter.api.Test;
import org.mockito.Mockito;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.context.annotation.Import;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.test.context.bean.override.mockito.MockitoSpyBean;
import org.springframework.transaction.support.TransactionTemplate;

import com.tradepulse.account.dto.request.CashAdjustRequest;
import com.tradepulse.account.dto.request.FreezeAccountRequest;
import com.tradepulse.account.dto.response.AccountView;
import com.tradepulse.account.dto.response.FreezeAccountResponse;
import com.tradepulse.account.service.AccountManagementService;
import com.tradepulse.execution.support.RealExecutionFixtureService;
import com.tradepulse.execution.support.RealExecutionFixtureService.Fixture;
import com.tradepulse.position.domain.StrategyAllocation;
import com.tradepulse.position.dto.request.CreateStrategyAllocationRequest;
import com.tradepulse.position.dto.request.UpdateStrategyAllocationRequest;
import com.tradepulse.position.dto.response.AllocationView;
import com.tradepulse.position.repo.StrategyAllocationRepository;
import com.tradepulse.position.service.StrategyAllocationService;
import com.tradepulse.strategy.domain.Strategy;
import com.tradepulse.web.ApiException;

/**
 * 第 26 轮 F-42 并发集成测试：账户分配合计 / 现金 / 冻结必须共享账户级串行门。
 *
 * <p>旧实现仅对单桶 (accountId, strategyId) 取门：同账户不同策略桶的 create/update 各读
 * sumAllocatedByAccount 可同时超配现金；现金重置与冻结不取门。本测试用 spy 屏障与
 * pg_stat_activity 咨询锁等待条件（无 sleep/固定延时）验证新实现串行化与门后重读。
 */
@SpringBootTest
@Import(RealExecutionFixtureService.class)
class F42AccountAllocationConcurrencyIntegrationTest {

    private static final String BTC = RealExecutionFixtureService.BTC;

    @Autowired
    private RealExecutionFixtureService fixtures;
    @Autowired
    private StrategyAllocationService allocationService;
    @Autowired
    private AccountManagementService accountManagementService;
    @Autowired
    private JdbcTemplate jdbcTemplate;
    @Autowired
    private TransactionTemplate transactionTemplate;
    @MockitoSpyBean
    private ExecutionBucketGate bucketGate;

    @MockitoSpyBean
    private StrategyAllocationRepository allocationRepository;

    @AfterEach
    void resetSpy() {
        Mockito.reset(allocationRepository, bucketGate);
    }

    // ------------------------------------------------------------------
    // helpers

    private Fixture newFixture(String cash) {
        return fixtures.newRealFixture(BTC, cash, "1", false, false);
    }

    private record Bucket(Strategy strategy, StrategyAllocation allocation) {
    }

    private Bucket newBucket(Fixture f, String amount, String status) {
        Strategy strategy = fixtures.newStrategy(f.user(), BTC);
        StrategyAllocation allocation = StrategyAllocation.of(
                f.user().getId(), f.account().getId(), strategy.getId(),
                new BigDecimal(amount), null);
        if (status != null) {
            allocation.setStatus(status);
        }
        return new Bucket(strategy, allocationRepository.saveAndFlush(allocation));
    }

    private CreateStrategyAllocationRequest createRequest(
            Fixture f, Strategy strategy, String amount) {
        return new CreateStrategyAllocationRequest(
                f.account().getPublicId().toString(),
                strategy.getPublicId().toString(),
                amount,
                null,
                null);
    }

    private static UpdateStrategyAllocationRequest updateAmount(String amount) {
        return new UpdateStrategyAllocationRequest(amount, null, null, null);
    }

    private static UpdateStrategyAllocationRequest updateStatus(String status) {
        return new UpdateStrategyAllocationRequest(null, null, null, status);
    }

    private BigDecimal effectiveSum(Long accountId) {
        BigDecimal sum = jdbcTemplate.queryForObject(
                "select coalesce(sum(allocated_amount), 0) from strategy_allocations "
                        + "where account_id = ? and status <> 'CLOSED'",
                BigDecimal.class, accountId);
        return sum == null ? BigDecimal.ZERO : sum;
    }

    private String allocationStatus(Long allocationId) {
        return jdbcTemplate.queryForObject(
                "select status from strategy_allocations where id = ?", String.class, allocationId);
    }

    private BigDecimal allocationAmount(Long allocationId) {
        return jdbcTemplate.queryForObject(
                "select allocated_amount from strategy_allocations where id = ?",
                BigDecimal.class, allocationId);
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

    private static void awaitQuietly(Future<?> future, long timeoutSeconds) {
        if (future == null) {
            return;
        }
        try {
            future.get(timeoutSeconds, TimeUnit.SECONDS);
        } catch (Exception ignored) {
            // 清理阶段仅用于等待后台事务收敛
        }
    }

    private static String successSummary(Outcome<?> outcome) {
        if (outcome.failure() != null) {
            return "FAIL(" + summarize(outcome.failure()) + ")";
        }
        return "OK(" + outcome.value() + ")";
    }

    private static String summarize(Throwable failure) {
        if (failure == null) {
            return "none";
        }
        String raw = failure.getClass().getSimpleName() + ": " + failure.getMessage();
        if (failure instanceof ApiException api) {
            raw += " [status=" + api.getHttpStatus().value() + ", messageZh="
                    + api.getMessageZh() + "]";
        }
        raw = raw.replaceAll("postgresql://[^\\s\"']+", "postgresql://<redacted>");
        raw = raw.replaceAll("jdbc:[^\\s\"']+", "jdbc:<redacted>");
        return raw.length() > 400 ? raw.substring(0, 400) : raw;
    }

    private static String apiMessage(Throwable failure) {
        assertThat(failure).isInstanceOf(ApiException.class);
        ApiException api = (ApiException) failure;
        return String.valueOf(api.getMessage()) + " " + String.valueOf(api.getMessageZh());
    }

    // ------------------------------------------------------------------
    // 1. 两个不同策略桶各 create 80（现金 100）：旧实现 160，新实现最多 100

    @Test
    void twoDifferentStrategyBucketsCreate80WithCash100_oldAllows160_newSerializesAtMost100()
            throws Exception {
        Fixture f = newFixture("100");
        Strategy strategyA = fixtures.newStrategy(f.user(), BTC);
        Strategy strategyB = fixtures.newStrategy(f.user(), BTC);

        CountDownLatch aRead = new CountDownLatch(1);
        CountDownLatch releaseA = new CountDownLatch(1);
        CountDownLatch bRead = new CountDownLatch(1);
        AtomicBoolean firstA = new AtomicBoolean(true);
        AtomicBoolean firstB = new AtomicBoolean(true);
        Mockito.doAnswer(invocation -> {
            Long accountId = ((Number) invocation.getArgument(0)).longValue();
            BigDecimal result = jdbcTemplate.queryForObject(
                    "select coalesce(sum(allocated_amount), 0) from strategy_allocations "
                            + "where account_id = ? and status <> 'CLOSED'",
                    BigDecimal.class, accountId);
            String thread = Thread.currentThread().getName();
            if ("alloc-A".equals(thread) && firstA.compareAndSet(true, false)) {
                aRead.countDown();
                awaitLatch(releaseA, "releaseA", 20);
            } else if ("alloc-B".equals(thread) && firstB.compareAndSet(true, false)) {
                bRead.countDown();
            }
            return result;
        }).when(allocationRepository).sumAllocatedByAccount(Mockito.anyLong());

        ExecutorService poolA = namedPool("alloc-A");
        ExecutorService poolB = namedPool("alloc-B");
        Future<AllocationView> futureA = null;
        Future<AllocationView> futureB = null;
        try {
            futureA = poolA.submit(() -> allocationService.create(
                    f.user().getId(), createRequest(f, strategyA, "80")));
            awaitLatch(aRead, "alloc-A 门后读取账户分配合计", 15);

            futureB = poolB.submit(() -> allocationService.create(
                    f.user().getId(), createRequest(f, strategyB, "80")));
            String detection = awaitDetection(
                    "alloc-B 到达旧实现 sum 读取或新实现账户门等待",
                    () -> hasPgLockWait("%pg_advisory_xact_lock%"),
                    "pg_advisory_lock_wait",
                    () -> bRead.getCount() == 0,
                    "sum_read");
            System.out.println("R26 F42 T1 detection=" + detection
                    + " bSumRead=" + (bRead.getCount() == 0)
                    + " pgAdvisoryWait=" + hasPgLockWait("%pg_advisory_xact_lock%"));

            releaseA.countDown();
            Outcome<AllocationView> outA = awaitFuture(futureA, "create A");
            Outcome<AllocationView> outB = awaitFuture(futureB, "create B");
            BigDecimal finalSum = effectiveSum(f.account().getId());
            List<StrategyAllocation> rows = allocationRepository
                    .findByAccountIdOrderByCreatedAtAsc(f.account().getId());
            System.out.println("R26 F42 T1 A=" + successSummary(outA)
                    + " B=" + successSummary(outB)
                    + " finalSum=" + finalSum.toPlainString()
                    + " rows=" + rows.stream()
                            .map(r -> r.getStatus() + ":" + r.getAllocatedAmount().toPlainString())
                            .toList());

            int successes = (outA.failure() == null ? 1 : 0) + (outB.failure() == null ? 1 : 0);
            assertThat(successes)
                    .as("恰有一方成功；A=%s B=%s finalSum=%s",
                            successSummary(outA), successSummary(outB), finalSum)
                    .isEqualTo(1);
            Throwable failure = outA.failure() != null ? outA.failure() : outB.failure();
            assertThat(apiMessage(failure)).contains("超出账户现金");
            assertThat(finalSum)
                    .as("effective sum must not exceed cash; rows=%s", rows.size())
                    .isLessThanOrEqualTo(new BigDecimal("100"));
            assertThat(finalSum).isEqualByComparingTo("80");
        } finally {
            releaseA.countDown();
            awaitQuietly(futureA, 15);
            awaitQuietly(futureB, 15);
            poolA.shutdownNow();
            poolB.shutdownNow();
        }
    }

    // ------------------------------------------------------------------
    // 2. create 80 与不同桶 update 20/21 并发：边界 80+20 允许（合计 100），80+21 拒绝一方

    @Test
    void createVsUpdate80plus20_bothSucceed_total100() throws Exception {
        runCreateVsUpdateBoundary("20", true);
    }

    @Test
    void createVsUpdate80plus21_oldOverAllocates101_newRejectsOne() throws Exception {
        runCreateVsUpdateBoundary("21", false);
    }

    private void runCreateVsUpdateBoundary(String updateAmount, boolean expectBothSuccess)
            throws Exception {
        Fixture f = newFixture("100");
        Bucket bucketA = newBucket(f, "0", StrategyAllocation.STATUS_ACTIVE);
        Strategy strategyB = fixtures.newStrategy(f.user(), BTC);

        CountDownLatch updateRead = new CountDownLatch(1);
        CountDownLatch releaseUpdate = new CountDownLatch(1);
        CountDownLatch createRead = new CountDownLatch(1);
        AtomicBoolean firstUpdate = new AtomicBoolean(true);
        AtomicBoolean firstCreate = new AtomicBoolean(true);
        Mockito.doAnswer(invocation -> {
            Long accountId = ((Number) invocation.getArgument(0)).longValue();
            BigDecimal result = jdbcTemplate.queryForObject(
                    "select coalesce(sum(allocated_amount), 0) from strategy_allocations "
                            + "where account_id = ? and status <> 'CLOSED'",
                    BigDecimal.class, accountId);
            String thread = Thread.currentThread().getName();
            if ("alloc-update".equals(thread) && firstUpdate.compareAndSet(true, false)) {
                updateRead.countDown();
                awaitLatch(releaseUpdate, "releaseUpdate", 20);
            } else if ("alloc-create".equals(thread) && firstCreate.compareAndSet(true, false)) {
                createRead.countDown();
            }
            return result;
        }).when(allocationRepository).sumAllocatedByAccount(Mockito.anyLong());

        ExecutorService updatePool = namedPool("alloc-update");
        ExecutorService createPool = namedPool("alloc-create");
        Future<AllocationView> updateFuture = null;
        Future<AllocationView> createFuture = null;
        try {
            updateFuture = updatePool.submit(() -> allocationService.update(
                    f.user().getId(),
                    bucketA.allocation().getPublicId().toString(),
                    updateAmount(updateAmount)));
            awaitLatch(updateRead, "update 门后读取账户分配合计", 15);

            createFuture = createPool.submit(() -> allocationService.create(
                    f.user().getId(), createRequest(f, strategyB, "80")));
            String detection = awaitDetection(
                    "create 到达旧实现 sum 读取或新实现账户门等待",
                    () -> hasPgLockWait("%pg_advisory_xact_lock%"),
                    "pg_advisory_lock_wait",
                    () -> createRead.getCount() == 0,
                    "sum_read");
            System.out.println("R26 F42 T2 updateAmount=" + updateAmount
                    + " detection=" + detection);

            releaseUpdate.countDown();
            Outcome<AllocationView> updateOut = awaitFuture(updateFuture, "update A");
            Outcome<AllocationView> createOut = awaitFuture(createFuture, "create B");
            BigDecimal finalSum = effectiveSum(f.account().getId());
            BigDecimal amountA = allocationAmount(bucketA.allocation().getId());
            System.out.println("R26 F42 T2 updateAmount=" + updateAmount
                    + " update=" + successSummary(updateOut)
                    + " create=" + successSummary(createOut)
                    + " finalSum=" + finalSum.toPlainString()
                    + " amountA=" + (amountA == null ? null : amountA.toPlainString()));

            if (expectBothSuccess) {
                assertThat(updateOut.failure())
                        .as("80+20 在现金 100 内应双方成功：update=%s create=%s",
                                successSummary(updateOut), successSummary(createOut))
                        .isNull();
                assertThat(createOut.failure()).isNull();
                assertThat(finalSum).isEqualByComparingTo("100");
            } else {
                assertThat(updateOut.failure())
                        .as("update 先持门应成功：%s", successSummary(updateOut))
                        .isNull();
                assertThat(apiMessage(createOut.failure())).contains("超出账户现金");
                assertThat(finalSum)
                        .as("旧实现会 101 超配；finalSum=%s", finalSum)
                        .isLessThanOrEqualTo(new BigDecimal("100"));
            }
        } finally {
            releaseUpdate.countDown();
            awaitQuietly(updateFuture, 15);
            awaitQuietly(createFuture, 15);
            updatePool.shutdownNow();
            createPool.shutdownNow();
        }
    }

    // ------------------------------------------------------------------
    // 3. 重开已关闭桶（80）与不同桶 create 100 并发：旧实现超配 180，新实现拒绝重开

    @Test
    void reopenClosedBucketVsCreate_oldOverAllocates180_newRejectsReopenOrCreate()
            throws Exception {
        Fixture f = newFixture("100");
        Bucket bucketA = newBucket(f, "80", StrategyAllocation.STATUS_CLOSED);
        Strategy strategyB = fixtures.newStrategy(f.user(), BTC);

        CountDownLatch createRead = new CountDownLatch(1);
        CountDownLatch releaseCreate = new CountDownLatch(1);
        AtomicBoolean firstCreate = new AtomicBoolean(true);
        Mockito.doAnswer(invocation -> {
            Long accountId = ((Number) invocation.getArgument(0)).longValue();
            BigDecimal result = jdbcTemplate.queryForObject(
                    "select coalesce(sum(allocated_amount), 0) from strategy_allocations "
                            + "where account_id = ? and status <> 'CLOSED'",
                    BigDecimal.class, accountId);
            if ("alloc-create".equals(Thread.currentThread().getName())
                    && firstCreate.compareAndSet(true, false)) {
                createRead.countDown();
                awaitLatch(releaseCreate, "releaseCreate", 20);
            }
            return result;
        }).when(allocationRepository).sumAllocatedByAccount(Mockito.anyLong());

        ExecutorService createPool = namedPool("alloc-create");
        ExecutorService reopenPool = namedPool("alloc-reopen");
        Future<AllocationView> createFuture = null;
        Future<AllocationView> reopenFuture = null;
        try {
            createFuture = createPool.submit(() -> allocationService.create(
                    f.user().getId(), createRequest(f, strategyB, "100")));
            awaitLatch(createRead, "create 门后读取账户分配合计为 0", 15);

            final Future<AllocationView> reopenSubmitted = reopenPool.submit(
                    () -> allocationService.update(
                            f.user().getId(),
                            bucketA.allocation().getPublicId().toString(),
                            updateStatus(StrategyAllocation.STATUS_ACTIVE)));
            reopenFuture = reopenSubmitted;
            String detection = awaitDetection(
                    "reopen 旧实现完成或新实现等待账户门",
                    () -> hasPgLockWait("%pg_advisory_xact_lock%"),
                    "pg_advisory_lock_wait",
                    () -> reopenSubmitted.isDone(),
                    "reopen_done");
            System.out.println("R26 F42 T3 detection=" + detection
                    + " reopenDoneWhileCreatePaused=" + reopenSubmitted.isDone());

            releaseCreate.countDown();
            Outcome<AllocationView> createOut = awaitFuture(createFuture, "create B100");
            Outcome<AllocationView> reopenOut = awaitFuture(reopenFuture, "reopen A");
            BigDecimal finalSum = effectiveSum(f.account().getId());
            String statusA = allocationStatus(bucketA.allocation().getId());
            StrategyAllocation bucketB = allocationRepository
                    .findByAccountIdAndStrategyId(f.account().getId(), strategyB.getId())
                    .orElse(null);
            System.out.println("R26 F42 T3 create=" + successSummary(createOut)
                    + " reopen=" + successSummary(reopenOut)
                    + " finalSum=" + finalSum.toPlainString()
                    + " A=" + statusA + ":" + allocationAmount(bucketA.allocation().getId())
                    + " B=" + (bucketB == null ? "ABSENT"
                            : bucketB.getStatus() + ":" + bucketB.getAllocatedAmount().toPlainString()));

            assertThat(createOut.failure())
                    .as("create B100 在门内应成功：%s", successSummary(createOut))
                    .isNull();
            assertThat(apiMessage(reopenOut.failure())).contains("超出账户现金");
            assertThat(statusA).isEqualTo(StrategyAllocation.STATUS_CLOSED);
            assertThat(allocationAmount(bucketA.allocation().getId()))
                    .isEqualByComparingTo("80");
            assertThat(bucketB).isNotNull();
            assertThat(bucketB.getStatus()).isEqualTo(StrategyAllocation.STATUS_ACTIVE);
            assertThat(bucketB.getAllocatedAmount()).isEqualByComparingTo("100");
            assertThat(finalSum)
                    .as("旧实现会 180 超配；finalSum=%s", finalSum)
                    .isLessThanOrEqualTo(new BigDecimal("100"));
            assertThat(finalSum).isEqualByComparingTo("100");
        } finally {
            releaseCreate.countDown();
            awaitQuietly(createFuture, 15);
            awaitQuietly(reopenFuture, 15);
            createPool.shutdownNow();
            reopenPool.shutdownNow();
        }
    }

    // ------------------------------------------------------------------
    // 4. delete 与 create 并发：新实现 delete 必须等 create 释放账户门，不产生过期合计

    @Test
    void deleteConcurrentWithCreate_waitsOnAccountGate_noStaleSum() throws Exception {
        Fixture f = newFixture("100");
        Bucket bucketA = newBucket(f, "80", StrategyAllocation.STATUS_ACTIVE);
        Strategy strategyB = fixtures.newStrategy(f.user(), BTC);

        CountDownLatch createRead = new CountDownLatch(1);
        CountDownLatch releaseCreate = new CountDownLatch(1);
        AtomicBoolean firstCreate = new AtomicBoolean(true);
        Mockito.doAnswer(invocation -> {
            Long accountId = ((Number) invocation.getArgument(0)).longValue();
            BigDecimal result = jdbcTemplate.queryForObject(
                    "select coalesce(sum(allocated_amount), 0) from strategy_allocations "
                            + "where account_id = ? and status <> 'CLOSED'",
                    BigDecimal.class, accountId);
            if ("alloc-create".equals(Thread.currentThread().getName())
                    && firstCreate.compareAndSet(true, false)) {
                createRead.countDown();
                awaitLatch(releaseCreate, "releaseCreate", 20);
            }
            return result;
        }).when(allocationRepository).sumAllocatedByAccount(Mockito.anyLong());

        ExecutorService createPool = namedPool("alloc-create");
        ExecutorService deletePool = namedPool("alloc-delete");
        Future<AllocationView> createFuture = null;
        Future<Void> deleteFuture = null;
        try {
            createFuture = createPool.submit(() -> allocationService.create(
                    f.user().getId(), createRequest(f, strategyB, "20")));
            awaitLatch(createRead, "create 门后读取账户分配合计为 80", 15);

            final Future<Void> deleteSubmitted = deletePool.submit(() -> {
                allocationService.delete(
                        f.user().getId(), bucketA.allocation().getPublicId().toString());
                return null;
            });
            deleteFuture = deleteSubmitted;
            String detection = awaitDetection(
                    "delete 旧实现完成或新实现等待账户门",
                    () -> hasPgLockWait("%pg_advisory_xact_lock%"),
                    "pg_advisory_lock_wait",
                    () -> deleteSubmitted.isDone(),
                    "delete_done");
            System.out.println("R26 F42 T4 detection=" + detection
                    + " deleteDoneWhileCreatePaused=" + deleteSubmitted.isDone());

            assertThat(deleteSubmitted.isDone())
                    .as("新实现：create 持账户门期间 delete 必须等待，不能提前完成")
                    .isFalse();

            releaseCreate.countDown();
            Outcome<AllocationView> createOut = awaitFuture(createFuture, "create B20");
            Outcome<Void> deleteOut = awaitFuture(deleteFuture, "delete A");
            BigDecimal finalSum = effectiveSum(f.account().getId());
            StrategyAllocation bucketB = allocationRepository
                    .findByAccountIdAndStrategyId(f.account().getId(), strategyB.getId())
                    .orElse(null);
            System.out.println("R26 F42 T4 create=" + successSummary(createOut)
                    + " delete=" + (deleteOut.failure() == null ? "OK" : summarize(deleteOut.failure()))
                    + " finalSum=" + finalSum.toPlainString()
                    + " Aexists=" + jdbcTemplate.queryForObject(
                            "select count(*) from strategy_allocations where id = ?",
                            Long.class, bucketA.allocation().getId())
                    + " B=" + (bucketB == null ? "ABSENT"
                            : bucketB.getStatus() + ":" + bucketB.getAllocatedAmount().toPlainString()));

            assertThat(createOut.failure()).isNull();
            assertThat(deleteOut.failure()).isNull();
            assertThat(jdbcTemplate.queryForObject(
                    "select count(*) from strategy_allocations where id = ?",
                    Long.class, bucketA.allocation().getId())).isZero();
            assertThat(bucketB).isNotNull();
            assertThat(bucketB.getAllocatedAmount()).isEqualByComparingTo("20");
            assertThat(finalSum).isEqualByComparingTo("20");
        } finally {
            releaseCreate.countDown();
            awaitQuietly(createFuture, 15);
            awaitQuietly(deleteFuture, 15);
            createPool.shutdownNow();
            deletePool.shutdownNow();
        }
    }

    // ------------------------------------------------------------------
    // 5a. 账户现金 RESET 必须等待账户门（与持仓/分配共享门）

    @Test
    void accountCashReset_waitsOnAccountGate() throws Exception {
        Fixture f = newFixture("100");
        Bucket bucketA = newBucket(f, "80", StrategyAllocation.STATUS_ACTIVE);
        long accountId = f.account().getId();

        CountDownLatch holderReady = new CountDownLatch(1);
        CountDownLatch releaseBlocker = new CountDownLatch(1);
        ExecutorService holderPool = namedPool("gate-holder");
        ExecutorService cashPool = namedPool("cash-reset");
        Future<Void> blockerFuture = null;
        Future<AccountView> cashFuture = null;
        try {
            blockerFuture = submitGateBlocker(
                    holderPool, accountId, bucketA.strategy().getId(), holderReady, releaseBlocker);
            awaitLatch(holderReady, "blocker 持有账户门", 15);

            final Future<AccountView> cashSubmitted = cashPool.submit(
                    () -> accountManagementService.cash(
                            f.principal(), f.account().getPublicId().toString(),
                            new CashAdjustRequest("RESET", "80", null)));
            cashFuture = cashSubmitted;
            String detection = awaitDetection(
                    "cash reset 旧实现完成或新实现等待账户门",
                    () -> hasPgLockWait("%pg_advisory_xact_lock%"),
                    "pg_advisory_lock_wait",
                    () -> cashSubmitted.isDone(),
                    "cash_done");
            System.out.println("R26 F42 T5a detection=" + detection
                    + " cashDoneWhileGateHeld=" + cashSubmitted.isDone());

            assertThat(cashSubmitted.isDone())
                    .as("新实现：账户门被持有时 cash RESET 必须等待，不能提前完成")
                    .isFalse();

            releaseBlocker.countDown();
            Outcome<Void> blockerOut = awaitFuture(blockerFuture, "gate blocker");
            Outcome<AccountView> cashOut = awaitFuture(cashFuture, "cash RESET");
            BigDecimal cash = jdbcTemplate.queryForObject(
                    "select cash from accounts where id = ?", BigDecimal.class, accountId);
            BigDecimal finalSum = effectiveSum(accountId);
            System.out.println("R26 F42 T5a cash=" + successSummary(cashOut)
                    + " blocker=" + (blockerOut.failure() == null ? "OK" : summarize(blockerOut.failure()))
                    + " finalCash=" + (cash == null ? null : cash.toPlainString())
                    + " finalSum=" + finalSum.toPlainString());

            assertThat(blockerOut.failure()).isNull();
            assertThat(cashOut.failure()).isNull();
            assertThat(cash).isNotNull();
            assertThat(cash).isEqualByComparingTo("80");
            assertThat(finalSum).isLessThanOrEqualTo(new BigDecimal("80"));
        } finally {
            releaseBlocker.countDown();
            awaitQuietly(blockerFuture, 15);
            awaitQuietly(cashFuture, 15);
            holderPool.shutdownNow();
            cashPool.shutdownNow();
        }
    }

    // ------------------------------------------------------------------
    // 5b. 账户冻结必须先取账户门；门被持有时冻结等待，释放后完成 FROZEN

    @Test
    void accountFreeze_waitsOnAccountGate() throws Exception {
        Fixture f = fixtures.newRealFixture(BTC, "100", "1", true, false);
        long accountId = f.account().getId();

        CountDownLatch holderReady = new CountDownLatch(1);
        CountDownLatch releaseBlocker = new CountDownLatch(1);
        ExecutorService holderPool = namedPool("gate-holder");
        ExecutorService freezePool = namedPool("freeze");
        Future<Void> blockerFuture = null;
        Future<FreezeAccountResponse> freezeFuture = null;
        try {
            blockerFuture = submitGateBlocker(
                    holderPool, accountId, f.strategy().getId(), holderReady, releaseBlocker);
            awaitLatch(holderReady, "blocker 持有账户门", 15);

            final Future<FreezeAccountResponse> freezeSubmitted = freezePool.submit(
                    () -> accountManagementService.freeze(
                            f.principal(), f.account().getPublicId().toString(),
                            new FreezeAccountRequest("r26-freeze", true)));
            freezeFuture = freezeSubmitted;
            String detection = awaitDetection(
                    "freeze 旧实现完成或新实现等待账户门",
                    () -> hasPgLockWait("%pg_advisory_xact_lock%"),
                    "pg_advisory_lock_wait",
                    () -> freezeSubmitted.isDone(),
                    "freeze_done");
            System.out.println("R26 F42 T5b detection=" + detection
                    + " freezeDoneWhileGateHeld=" + freezeSubmitted.isDone());

            assertThat(freezeSubmitted.isDone())
                    .as("新实现：账户门被持有时 freeze 必须等待，不能提前完成")
                    .isFalse();

            releaseBlocker.countDown();
            Outcome<Void> blockerOut = awaitFuture(blockerFuture, "gate blocker");
            Outcome<FreezeAccountResponse> freezeOut = awaitFuture(freezeFuture, "freeze");
            String status = jdbcTemplate.queryForObject(
                    "select status from accounts where id = ?", String.class, accountId);
            System.out.println("R26 F42 T5b freeze=" + successSummary(freezeOut)
                    + " blocker=" + (blockerOut.failure() == null ? "OK" : summarize(blockerOut.failure()))
                    + " accountStatus=" + status);

            assertThat(blockerOut.failure()).isNull();
            assertThat(freezeOut.failure()).isNull();
            assertThat(status).isEqualTo("FROZEN");
        } finally {
            releaseBlocker.countDown();
            awaitQuietly(blockerFuture, 15);
            awaitQuietly(freezeFuture, 15);
            holderPool.shutdownNow();
            freezePool.shutdownNow();
        }
    }

    // ------------------------------------------------------------------
    // 6. 第 27 轮 F-42 补齐：活动分配关闭/删除与另一桶 create/update 并发必须共享账户门

    @Test
    void closeActiveBucketVsCreate_waitsOnAccountGate_noStaleSum() throws Exception {
        Fixture f = newFixture("100");
        Bucket bucketA = newBucket(f, "80", StrategyAllocation.STATUS_ACTIVE);
        Strategy strategyB = fixtures.newStrategy(f.user(), BTC);

        CountDownLatch closeHoldsGate = new CountDownLatch(1);
        CountDownLatch releaseClose = new CountDownLatch(1);
        pauseGateAfterAcquire("r27-close", closeHoldsGate, releaseClose);

        ExecutorService closePool = namedPool("r27-close");
        ExecutorService createPool = namedPool("r27-create");
        Future<AllocationView> closeFuture = null;
        Future<AllocationView> createFuture = null;
        try {
            closeFuture = closePool.submit(() -> allocationService.update(
                    f.user().getId(),
                    bucketA.allocation().getPublicId().toString(),
                    updateStatus(StrategyAllocation.STATUS_CLOSED)));
            awaitLatch(closeHoldsGate, "close A 已持账户门暂停", 15);

            createFuture = createPool.submit(() -> allocationService.create(
                    f.user().getId(), createRequest(f, strategyB, "80")));
            final Future<AllocationView> createSubmitted = createFuture;
            String detection = awaitDetection(
                    "create B 旧实现完成或新实现等待账户门",
                    () -> hasPgLockWait("%pg_advisory_xact_lock%"),
                    "pg_advisory_lock_wait",
                    createSubmitted::isDone,
                    "create_done");
            boolean createDoneWhileClosePaused = createSubmitted.isDone();
            System.out.println("R27 F42 T1 detection=" + detection
                    + " createDoneWhileClosePaused=" + createDoneWhileClosePaused);

            releaseClose.countDown();
            Outcome<AllocationView> closeOut = awaitFuture(closeFuture, "close A");
            Outcome<AllocationView> createOut = awaitFuture(createFuture, "create B");
            BigDecimal finalSum = effectiveSum(f.account().getId());
            BigDecimal finalCash = jdbcTemplate.queryForObject(
                    "select cash from accounts where id = ?",
                    BigDecimal.class, f.account().getId());
            String accountStatus = jdbcTemplate.queryForObject(
                    "select status from accounts where id = ?",
                    String.class, f.account().getId());
            long rowCount = jdbcTemplate.queryForObject(
                    "select count(*) from strategy_allocations where account_id = ?",
                    Long.class, f.account().getId());
            String statusA = allocationStatus(bucketA.allocation().getId());
            BigDecimal amountA = allocationAmount(bucketA.allocation().getId());
            StrategyAllocation bucketB = allocationRepository
                    .findByAccountIdAndStrategyId(f.account().getId(), strategyB.getId())
                    .orElse(null);
            long aExists = jdbcTemplate.queryForObject(
                    "select count(*) from strategy_allocations where id = ?",
                    Long.class, bucketA.allocation().getId());
            System.out.println("R27 F42 T1 close=" + successSummary(closeOut)
                    + " create=" + successSummary(createOut)
                    + " finalSum=" + finalSum.toPlainString()
                    + " finalCash=" + finalCash.toPlainString()
                    + " accountStatus=" + accountStatus
                    + " rowCount=" + rowCount
                    + " A=" + statusA + ":" + (amountA == null ? null : amountA.toPlainString())
                    + " B=" + (bucketB == null ? "ABSENT"
                            : bucketB.getStatus() + ":"
                                    + bucketB.getAllocatedAmount().toPlainString())
                    + " Aexists=" + aExists);

            assertThat(detection)
                    .as("close A 持账户门时 create B 必须等待账户咨询锁")
                    .isEqualTo("pg_advisory_lock_wait");
            assertThat(createDoneWhileClosePaused).isFalse();
            assertThat(closeOut.failure())
                    .as("close A 应成功：%s", successSummary(closeOut))
                    .isNull();
            assertThat(createOut.failure())
                    .as("create B 应成功：%s", successSummary(createOut))
                    .isNull();
            assertThat(statusA).isEqualTo(StrategyAllocation.STATUS_CLOSED);
            assertThat(amountA).isEqualByComparingTo("80");
            assertThat(bucketB).isNotNull();
            assertThat(bucketB.getStatus()).isEqualTo(StrategyAllocation.STATUS_ACTIVE);
            assertThat(bucketB.getAllocatedAmount()).isEqualByComparingTo("80");
            assertThat(finalSum)
                    .as("A 关闭后 B=80，合计应为 80；Aexists=%s", aExists)
                    .isEqualByComparingTo("80");
            assertThat(finalCash)
                    .as("账户现金不得因分配操作越界或改动")
                    .isEqualByComparingTo("100");
            assertThat(accountStatus).isEqualTo("ACTIVE");
            assertThat(rowCount)
                    .as("T1 最终应有 A(CLOSED) + B(ACTIVE) 两行")
                    .isEqualTo(2L);
        } finally {
            releaseClose.countDown();
            awaitQuietly(closeFuture, 15);
            awaitQuietly(createFuture, 15);
            closePool.shutdownNow();
            createPool.shutdownNow();
        }
    }

    @Test
    void closeActiveBucketVsUpdate21_waitsOnAccountGate_boundary() throws Exception {
        Fixture f = newFixture("100");
        Bucket bucketA = newBucket(f, "80", StrategyAllocation.STATUS_ACTIVE);
        Bucket bucketB = newBucket(f, "20", StrategyAllocation.STATUS_ACTIVE);

        CountDownLatch closeHoldsGate = new CountDownLatch(1);
        CountDownLatch releaseClose = new CountDownLatch(1);
        pauseGateAfterAcquire("r27-close", closeHoldsGate, releaseClose);

        ExecutorService closePool = namedPool("r27-close");
        ExecutorService updatePool = namedPool("r27-update");
        Future<AllocationView> closeFuture = null;
        Future<AllocationView> updateFuture = null;
        try {
            closeFuture = closePool.submit(() -> allocationService.update(
                    f.user().getId(),
                    bucketA.allocation().getPublicId().toString(),
                    updateStatus(StrategyAllocation.STATUS_CLOSED)));
            awaitLatch(closeHoldsGate, "close A 已持账户门暂停", 15);

            updateFuture = updatePool.submit(() -> allocationService.update(
                    f.user().getId(),
                    bucketB.allocation().getPublicId().toString(),
                    updateAmount("21")));
            final Future<AllocationView> updateSubmitted = updateFuture;
            String detection = awaitDetection(
                    "update B 旧实现完成或新实现等待账户门",
                    () -> hasPgLockWait("%pg_advisory_xact_lock%"),
                    "pg_advisory_lock_wait",
                    updateSubmitted::isDone,
                    "update_done");
            boolean updateDoneWhileClosePaused = updateSubmitted.isDone();
            System.out.println("R27 F42 T2 detection=" + detection
                    + " updateDoneWhileClosePaused=" + updateDoneWhileClosePaused);

            releaseClose.countDown();
            Outcome<AllocationView> closeOut = awaitFuture(closeFuture, "close A");
            Outcome<AllocationView> updateOut = awaitFuture(updateFuture, "update B");
            BigDecimal finalSum = effectiveSum(f.account().getId());
            BigDecimal finalCash = jdbcTemplate.queryForObject(
                    "select cash from accounts where id = ?",
                    BigDecimal.class, f.account().getId());
            String accountStatus = jdbcTemplate.queryForObject(
                    "select status from accounts where id = ?",
                    String.class, f.account().getId());
            long rowCount = jdbcTemplate.queryForObject(
                    "select count(*) from strategy_allocations where account_id = ?",
                    Long.class, f.account().getId());
            String statusA = allocationStatus(bucketA.allocation().getId());
            BigDecimal amountA = allocationAmount(bucketA.allocation().getId());
            String statusB = allocationStatus(bucketB.allocation().getId());
            BigDecimal amountB = allocationAmount(bucketB.allocation().getId());
            System.out.println("R27 F42 T2 close=" + successSummary(closeOut)
                    + " update=" + successSummary(updateOut)
                    + " finalSum=" + finalSum.toPlainString()
                    + " finalCash=" + finalCash.toPlainString()
                    + " accountStatus=" + accountStatus
                    + " rowCount=" + rowCount
                    + " A=" + statusA + ":" + (amountA == null ? null : amountA.toPlainString())
                    + " B=" + statusB + ":" + (amountB == null ? null : amountB.toPlainString()));

            assertThat(detection)
                    .as("close A 持账户门时 update B 必须等待账户咨询锁")
                    .isEqualTo("pg_advisory_lock_wait");
            assertThat(updateDoneWhileClosePaused).isFalse();
            assertThat(closeOut.failure())
                    .as("close A 应成功：%s", successSummary(closeOut))
                    .isNull();
            assertThat(updateOut.failure())
                    .as("update B 20->21 应按最新集合成功：%s", successSummary(updateOut))
                    .isNull();
            assertThat(statusA).isEqualTo(StrategyAllocation.STATUS_CLOSED);
            assertThat(amountA).isEqualByComparingTo("80");
            assertThat(statusB).isEqualTo(StrategyAllocation.STATUS_ACTIVE);
            assertThat(amountB).isEqualByComparingTo("21");
            assertThat(finalSum)
                    .as("A 关闭后仅 B=21 计入合计")
                    .isEqualByComparingTo("21");
            assertThat(finalCash)
                    .as("账户现金不得因分配操作越界或改动")
                    .isEqualByComparingTo("100");
            assertThat(accountStatus).isEqualTo("ACTIVE");
            assertThat(rowCount)
                    .as("T2 最终应有 A(CLOSED) + B(ACTIVE) 两行")
                    .isEqualTo(2L);
        } finally {
            releaseClose.countDown();
            awaitQuietly(closeFuture, 15);
            awaitQuietly(updateFuture, 15);
            closePool.shutdownNow();
            updatePool.shutdownNow();
        }
    }

    @Test
    void deleteBucketVsUpdate_waitsOnAccountGate_latestValidSet() throws Exception {
        Fixture f = newFixture("100");
        Bucket bucketA = newBucket(f, "80", StrategyAllocation.STATUS_ACTIVE);
        Bucket bucketB = newBucket(f, "20", StrategyAllocation.STATUS_ACTIVE);

        CountDownLatch deleteHoldsGate = new CountDownLatch(1);
        CountDownLatch releaseDelete = new CountDownLatch(1);
        pauseGateAfterAcquire("r27-delete", deleteHoldsGate, releaseDelete);

        ExecutorService deletePool = namedPool("r27-delete");
        ExecutorService updatePool = namedPool("r27-update");
        Future<Void> deleteFuture = null;
        Future<AllocationView> updateFuture = null;
        try {
            deleteFuture = deletePool.submit(() -> {
                allocationService.delete(
                        f.user().getId(), bucketA.allocation().getPublicId().toString());
                return null;
            });
            awaitLatch(deleteHoldsGate, "delete A 已持账户门暂停", 15);

            updateFuture = updatePool.submit(() -> allocationService.update(
                    f.user().getId(),
                    bucketB.allocation().getPublicId().toString(),
                    updateAmount("80")));
            final Future<AllocationView> updateSubmitted = updateFuture;
            String detection = awaitDetection(
                    "update B 旧实现完成或新实现等待账户门",
                    () -> hasPgLockWait("%pg_advisory_xact_lock%"),
                    "pg_advisory_lock_wait",
                    updateSubmitted::isDone,
                    "update_done");
            boolean updateDoneWhileDeletePaused = updateSubmitted.isDone();
            System.out.println("R27 F42 T3 detection=" + detection
                    + " updateDoneWhileDeletePaused=" + updateDoneWhileDeletePaused);

            releaseDelete.countDown();
            Outcome<Void> deleteOut = awaitFuture(deleteFuture, "delete A");
            Outcome<AllocationView> updateOut = awaitFuture(updateFuture, "update B");
            BigDecimal finalSum = effectiveSum(f.account().getId());
            BigDecimal finalCash = jdbcTemplate.queryForObject(
                    "select cash from accounts where id = ?",
                    BigDecimal.class, f.account().getId());
            String accountStatus = jdbcTemplate.queryForObject(
                    "select status from accounts where id = ?",
                    String.class, f.account().getId());
            long rowCount = jdbcTemplate.queryForObject(
                    "select count(*) from strategy_allocations where account_id = ?",
                    Long.class, f.account().getId());
            long aExists = jdbcTemplate.queryForObject(
                    "select count(*) from strategy_allocations where id = ?",
                    Long.class, bucketA.allocation().getId());
            String statusB = allocationStatus(bucketB.allocation().getId());
            BigDecimal amountB = allocationAmount(bucketB.allocation().getId());
            System.out.println("R27 F42 T3 delete=" + successSummary(deleteOut)
                    + " update=" + successSummary(updateOut)
                    + " finalSum=" + finalSum.toPlainString()
                    + " finalCash=" + finalCash.toPlainString()
                    + " accountStatus=" + accountStatus
                    + " rowCount=" + rowCount
                    + " Aexists=" + aExists
                    + " B=" + statusB + ":" + (amountB == null ? null : amountB.toPlainString()));

            assertThat(detection)
                    .as("delete A 持账户门时 update B 必须等待账户咨询锁")
                    .isEqualTo("pg_advisory_lock_wait");
            assertThat(updateDoneWhileDeletePaused).isFalse();
            assertThat(deleteOut.failure())
                    .as("delete A 应成功：%s", successSummary(deleteOut))
                    .isNull();
            assertThat(updateOut.failure())
                    .as("update B 20->80 应在 A 删除后成功：%s", successSummary(updateOut))
                    .isNull();
            assertThat(aExists).isZero();
            assertThat(statusB).isEqualTo(StrategyAllocation.STATUS_ACTIVE);
            assertThat(amountB).isEqualByComparingTo("80");
            assertThat(finalSum)
                    .as("A 删除后仅 B=80 计入合计")
                    .isEqualByComparingTo("80");
            assertThat(finalCash)
                    .as("账户现金不得因分配操作越界或改动")
                    .isEqualByComparingTo("100");
            assertThat(accountStatus).isEqualTo("ACTIVE");
            assertThat(rowCount)
                    .as("T3 最终仅 B(ACTIVE) 一行")
                    .isEqualTo(1L);
        } finally {
            releaseDelete.countDown();
            awaitQuietly(deleteFuture, 15);
            awaitQuietly(updateFuture, 15);
            deletePool.shutdownNow();
            updatePool.shutdownNow();
        }
    }

    private void pauseGateAfterAcquire(
            String threadName, CountDownLatch held, CountDownLatch release) {
        Mockito.doAnswer(invocation -> {
            if (threadName.equals(Thread.currentThread().getName())) {
                Object result = invocation.callRealMethod();
                held.countDown();
                awaitLatch(release, "releaseGate(" + threadName + ")", 20);
                return result;
            }
            return invocation.callRealMethod();
        }).when(bucketGate).lockAll(Mockito.anyCollection());
    }

    private Future<Void> submitGateBlocker(
            ExecutorService pool,
            long accountId,
            long strategyId,
            CountDownLatch holderReady,
            CountDownLatch releaseBlocker) {
        return pool.submit(() -> {
            transactionTemplate.executeWithoutResult(status -> {
                bucketGate.lockAll(List.of(
                        new ExecutionBucketGate.BucketKey(accountId, strategyId)));
                holderReady.countDown();
                awaitLatch(releaseBlocker, "releaseBlocker", 20);
            });
            return null;
        });
    }
}
