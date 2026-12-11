package com.tradepulse.position.service;

import static org.assertj.core.api.Assertions.assertThat;

import java.math.BigDecimal;
import java.time.Instant;
import java.util.ArrayList;
import java.util.List;
import java.util.UUID;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import java.util.concurrent.Future;
import java.util.concurrent.TimeUnit;

import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.jdbc.core.JdbcTemplate;

import com.tradepulse.auth.repo.UserRepository;
import com.tradepulse.paper.domain.Account;
import com.tradepulse.paper.repo.AccountRepository;
import com.tradepulse.position.domain.RiskState;
import com.tradepulse.position.domain.RiskTier;
import com.tradepulse.position.repo.RiskStateRepository;

/**
 * A09：新建账户的第一笔单，持仓监控任务与下单请求可能同时首次创建风控状态行。
 * 两个入口都必须用 {@code INSERT ... ON CONFLICT (account_id) DO NOTHING} + 重读，
 * 并发时不抛主键冲突、且每账户只有一行。
 *
 * <p>测试必须通过 Spring 代理调用（{@link RiskStateService} / {@link AccountRiskTracker}
 * 的 {@code REQUIRES_NEW} 才生效），用 Testcontainers 的真实 PostgreSQL。
 */
@SpringBootTest
class RiskStateConcurrencyTest {

    private static final String SEED_EMAIL = "guojiawei@tradepulse.local";
    private static final int ROUNDS = 10;

    @Autowired
    private RiskStateService riskStateService;

    @Autowired
    private AccountRiskTracker accountRiskTracker;

    @Autowired
    private RiskStateRepository riskStateRepository;

    @Autowired
    private AccountRepository accountRepository;

    @Autowired
    private UserRepository userRepository;

    @Autowired
    private JdbcTemplate jdbcTemplate;

    /** stateOf：同一新账户两个线程同时首次获取，两个线程都正常返回且只建一行（10 轮）。 */
    @Test
    void stateOf_concurrentFirstTouchCreatesSingleRow() throws Exception {
        Long userId = seedUserId();
        for (int round = 0; round < ROUNDS; round++) {
            Account account = newAccount(userId);
            List<RiskState> results = runConcurrently(
                    () -> riskStateService.stateOf(account.getId()),
                    () -> riskStateService.stateOf(account.getId()));

            assertThat(results).hasSize(2);
            assertThat(results).allSatisfy(state -> assertThat(state.getAccountId()).isEqualTo(account.getId()));
            assertThat(riskStateRepository.findById(account.getId())).isPresent();
            assertThat(rowCount(account.getId())).as("round %s 只能有一行", round).isEqualTo(1);
        }
    }

    /** observe（另一处改动点）：并发首触同样不冲突；行被创建且水位被更新。 */
    @Test
    void observe_concurrentFirstTouchCreatesSingleRowAndTracksWatermarks() throws Exception {
        Long userId = seedUserId();
        for (int round = 0; round < ROUNDS; round++) {
            Account account = newAccount(userId);
            BigDecimal equity = new BigDecimal("10000.50");

            List<AccountRiskTracker.Observation> results = runConcurrently(
                    () -> accountRiskTracker.observe(account, equity, RiskTier.MEDIUM),
                    () -> accountRiskTracker.observe(account, equity, RiskTier.MEDIUM));

            assertThat(results).hasSize(2);
            assertThat(results).allSatisfy(observation -> {
                assertThat(observation.dayStartEquity()).isEqualByComparingTo(equity);
                assertThat(observation.peakEquity()).isEqualByComparingTo(equity);
                assertThat(observation.peakAt()).isNotNull();
            });
            assertThat(rowCount(account.getId())).as("round %s 只能有一行", round).isEqualTo(1);

            RiskState stored = riskStateRepository.findById(account.getId()).orElseThrow();
            assertThat(stored.getDayStartEquity()).isEqualByComparingTo(equity);
            assertThat(stored.getPeakEquity()).isEqualByComparingTo(equity);
            assertThat(stored.getEquityDay()).isNotNull();
            assertThat(stored.getLastRiskTier()).isEqualTo(RiskTier.MEDIUM.name());
        }
    }

    // ------------------------------------------------------------------
    // helpers

    private <T> List<T> runConcurrently(ThrowingSupplier<T> first, ThrowingSupplier<T> second)
            throws Exception {
        ExecutorService pool = Executors.newFixedThreadPool(2);
        try {
            CountDownLatch start = new CountDownLatch(1);
            List<Future<T>> futures = new ArrayList<>();
            for (ThrowingSupplier<T> task : List.of(first, second)) {
                futures.add(pool.submit(() -> {
                    start.await(10, TimeUnit.SECONDS);
                    return task.get();
                }));
            }
            start.countDown();
            List<T> results = new ArrayList<>();
            for (Future<T> future : futures) {
                // get() 会把线程内的异常原样抛出：任何主键冲突 / 事务中止都会让用例失败
                results.add(future.get(30, TimeUnit.SECONDS));
            }
            return results;
        } finally {
            pool.shutdownNow();
        }
    }

    private Long seedUserId() {
        return userRepository.findByEmailIgnoreCase(SEED_EMAIL).orElseThrow().getId();
    }

    private Account newAccount(Long userId) {
        Instant now = Instant.now();
        return accountRepository.save(new Account(
                UUID.randomUUID(),
                userId,
                "PAPER",
                "CRYPTO",
                "USDT",
                new BigDecimal("10000"),
                "risk-state-concurrency-" + UUID.randomUUID(),
                now));
    }

    private int rowCount(Long accountId) {
        Integer count = jdbcTemplate.queryForObject(
                "SELECT COUNT(*) FROM risk_states WHERE account_id = ?", Integer.class, accountId);
        return count == null ? 0 : count;
    }

    @FunctionalInterface
    private interface ThrowingSupplier<T> {
        T get() throws Exception;
    }
}
