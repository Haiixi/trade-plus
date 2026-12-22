package com.tradepulse.execution;

import java.sql.SQLException;
import java.util.Collection;
import java.util.Locale;
import java.util.Objects;
import java.util.Set;
import java.util.TreeSet;
import java.util.function.BiConsumer;

import org.springframework.dao.CannotAcquireLockException;
import org.springframework.dao.DeadlockLoserDataAccessException;
import org.springframework.stereotype.Component;
import org.springframework.transaction.support.TransactionSynchronization;
import org.springframework.transaction.support.TransactionSynchronizationManager;

import jakarta.persistence.EntityManager;
import jakarta.persistence.PersistenceContext;

/**
 * F-34 / F-42（第 26 轮）：账户 + 资金桶统一执行串行门。
 *
 * <p>所有会决定或改变资金桶占用、账户现金或分配总额口径的参与者（Java 的订单/意图审批与写入、
 * 任务开启/关闭/编辑/删除/导入、资金桶配置、账户冻结/解冻/金额调整/删除、持仓强删，以及
 * Python 的成交入账）必须在本事务进入业务域的第一个业务行锁之前调用 {@link #lockAll(Collection)}
 * 或 {@link #lockAccount(long)}；门以 PostgreSQL 事务级咨询锁实现，保持到事务 commit/rollback
 * 自动释放。
 *
 * <p>规范键与 Python 侧逐字一致：
 * <ul>
 *   <li>账户门：{@code tradepulse:execution-account:v1:<accountId>}；</li>
 *   <li>桶门：{@code tradepulse:execution-bucket:v1:<accountId>:<strategyId>}。</li>
 * </ul>
 * SQL 为 {@code SELECT pg_advisory_xact_lock(hashtextextended(CAST(:key AS text), 0))}。
 * 全局固定取得顺序：先按 {@code accountId} 升序取得全部账户门，再按
 * {@code (accountId, strategyId)} 升序取得全部桶门；{@link #lockAll(Collection)} 会从桶键隐式
 * 派生去重排序的账户门并先取得，因此任何桶域调用方都自动先过账户门。随后才允许取得业务行锁
 * （AccountMembershipLock / ExecutionModeLock / trade_task FOR SHARE / NO KEY UPDATE，以及
 * intents / orders / accounts / positions 等）。门内只做短数据库读写，外部 HTTP 永不放在门内。
 *
 * <p>取新门期间临时设置 {@code SET LOCAL lock_timeout = '3s'}，仅约束咨询锁获取；全部新门取得后
 * 通过 {@code set_config('lock_timeout', :previous, true)} 恢复事务原值，避免把 3 秒超时泄漏给后续
 * 业务行锁。取门超时/死锁/失败关闭并向上抛出可在内部准入 controller 捕获为 BUSY 的锁异常。
 * 同一事务内只能请求已持有的门键（子集幂等）；出现未持有的新键失败关闭，禁止在持有业务行锁后
 * 增量扩大门集合。
 */
@Component
public class ExecutionBucketGate {

    public static final String KEY_PREFIX = "tradepulse:execution-bucket:v1:";
    public static final String ACCOUNT_KEY_PREFIX = "tradepulse:execution-account:v1:";
    private static final String LOCK_TIMEOUT_SQL = "SET LOCAL lock_timeout = '3s'";
    private static final String CURRENT_LOCK_TIMEOUT_SQL = "SELECT current_setting('lock_timeout')";
    private static final String RESTORE_LOCK_TIMEOUT_SQL =
            "SELECT set_config('lock_timeout', :previous, true)";
    private static final String ADVISORY_LOCK_SQL =
            "SELECT pg_advisory_xact_lock(hashtextextended(CAST(:key AS text), 0))";

    /** 门内阶段（测试屏障用）：取得锁前 / 取得锁后。 */
    public enum GatePhase {
        BEFORE_ACQUIRE,
        AFTER_ACQUIRE
    }

    /**
     * 仅包级可见的确定性测试屏障：生产默认 null。测试复用并须在 @AfterEach 清空；
     * 实现不得在此引入 sleep。
     */
    static volatile BiConsumer<GatePhase, BucketKey> testHook;

    /** 规范账户键（账户级串行门：accountId）。 */
    public record AccountKey(long accountId) implements Comparable<AccountKey> {

        public AccountKey {
            if (accountId <= 0L) {
                throw new IllegalArgumentException(
                        "account key requires positive accountId: " + accountId);
            }
        }

        public String keyString() {
            return ExecutionBucketGate.accountKeyString(accountId);
        }

        @Override
        public int compareTo(AccountKey other) {
            return Long.compare(this.accountId, other.accountId);
        }
    }

    /** 规范桶键（有效资金桶：(accountId, strategyId)）。 */
    public record BucketKey(long accountId, long strategyId) implements Comparable<BucketKey> {

        public BucketKey {
            if (accountId <= 0L || strategyId <= 0L) {
                throw new IllegalArgumentException(
                        "bucket key requires positive accountId/strategyId: "
                                + accountId + ":" + strategyId);
            }
        }

        public String keyString() {
            return ExecutionBucketGate.keyString(accountId, strategyId);
        }

        @Override
        public int compareTo(BucketKey other) {
            int byAccount = Long.compare(this.accountId, other.accountId);
            if (byAccount != 0) {
                return byAccount;
            }
            return Long.compare(this.strategyId, other.strategyId);
        }
    }

    /** 当前事务已持有的不可变门集合（账户门与桶门分别记录）。 */
    private record HeldState(Set<AccountKey> accounts, Set<BucketKey> buckets) {
    }

    @PersistenceContext
    private EntityManager entityManager;

    /** 与 Python 完全一致的规范桶键字符串（十进制、无空格）。 */
    public static String keyString(long accountId, long strategyId) {
        return KEY_PREFIX + accountId + ":" + strategyId;
    }

    /** 与 Python 完全一致的规范账户键字符串（十进制、无空格）。 */
    public static String accountKeyString(long accountId) {
        if (accountId <= 0L) {
            throw new IllegalArgumentException(
                    "account key requires positive accountId: " + accountId);
        }
        return ACCOUNT_KEY_PREFIX + accountId;
    }

    public void lock(long accountId, long strategyId) {
        lockAll(java.util.List.of(new BucketKey(accountId, strategyId)));
    }

    /**
     * 在当前事务内取得指定账户门（排序去重实际为单键）；必须在第一个业务行锁之前调用。
     * 同事务已有持有状态时仅允许请求已持有的账户键，否则失败关闭（禁止增量取门）。
     */
    public void lockAccount(long accountId) {
        if (!TransactionSynchronizationManager.isActualTransactionActive()) {
            throw new IllegalStateException("ExecutionBucketGate 必须在活跃事务内调用");
        }
        AccountKey accountKey = new AccountKey(accountId);
        HeldState held = heldState();
        if (held != null) {
            if (!held.accounts().contains(accountKey)) {
                throw new IllegalStateException(
                        "执行串行门在已持有业务行锁后出现未持有的账户键，拒绝增量取门");
            }
            return;
        }
        String previousLockTimeout = String.valueOf(entityManager
                .createNativeQuery(CURRENT_LOCK_TIMEOUT_SQL)
                .getSingleResult());
        entityManager.createNativeQuery(LOCK_TIMEOUT_SQL).executeUpdate();
        try {
            acquireAdvisoryLock(accountKey.keyString());
        } catch (RuntimeException ex) {
            // 取门失败时事务已进入失败/回滚语义，不在中止事务里尝试恢复超时设置。
            throw translateLockFailure(ex, accountKey.keyString());
        }
        restoreLockTimeout(previousLockTimeout);
        bindHeldKeys(new HeldState(Set.of(accountKey), Set.of()));
    }

    /**
     * 在当前事务内取得全部规范门（排序去重）；必须在第一个业务行锁之前调用。
     * 桶键自动派生同账户账户门：先按 {@code accountId} 升序取得全部账户门，再按
     * {@code (accountId, strategyId)} 升序取得全部桶门。空桶集合不取任何门（也不取账户门）。
     * 同事务重复调用仅允许请求已持有的键（门不可在持有业务行锁后增量扩大）；
     * 若出现未持有的新键（桶键或派生账户键）则失败关闭，避免形成环或漏门。
     */
    public void lockAll(Collection<BucketKey> keys) {
        if (!TransactionSynchronizationManager.isActualTransactionActive()) {
            throw new IllegalStateException("ExecutionBucketGate 必须在活跃事务内调用");
        }
        Objects.requireNonNull(keys, "keys");
        TreeSet<BucketKey> sorted = new TreeSet<>();
        for (BucketKey key : keys) {
            if (key == null) {
                throw new IllegalArgumentException("bucket key must not be null");
            }
            sorted.add(key);
        }
        if (sorted.isEmpty()) {
            return;
        }
        TreeSet<AccountKey> accounts = new TreeSet<>();
        for (BucketKey key : sorted) {
            accounts.add(new AccountKey(key.accountId()));
        }
        HeldState held = heldState();
        if (held != null) {
            if (!held.buckets().containsAll(sorted) || !held.accounts().containsAll(accounts)) {
                throw new IllegalStateException(
                        "资金桶门在已持有业务行锁后出现未持有的规范键，拒绝增量取门");
            }
            return;
        }
        String previousLockTimeout = String.valueOf(entityManager
                .createNativeQuery(CURRENT_LOCK_TIMEOUT_SQL)
                .getSingleResult());
        entityManager.createNativeQuery(LOCK_TIMEOUT_SQL).executeUpdate();
        // 测试屏障：所有请求桶键的 BEFORE_ACQUIRE 必须在任何账户/桶咨询锁取得之前触发，
        // 这样等待新账户门的既有交错测试仍能观测到桶键门前哨。
        for (BucketKey key : sorted) {
            invokeHook(GatePhase.BEFORE_ACQUIRE, key);
        }
        for (AccountKey accountKey : accounts) {
            try {
                acquireAdvisoryLock(accountKey.keyString());
            } catch (RuntimeException ex) {
                throw translateLockFailure(ex, accountKey.keyString());
            }
        }
        TreeSet<BucketKey> acquired = new TreeSet<>();
        for (BucketKey key : sorted) {
            try {
                acquireAdvisoryLock(key.keyString());
            } catch (RuntimeException ex) {
                // 取门失败时事务已进入失败/回滚语义，不在中止事务里尝试恢复超时设置。
                throw translateLockFailure(ex, key.keyString());
            }
            acquired.add(key);
            invokeHook(GatePhase.AFTER_ACQUIRE, key);
        }
        restoreLockTimeout(previousLockTimeout);
        bindHeldKeys(new HeldState(Set.copyOf(accounts), Set.copyOf(acquired)));
    }

    /** 断言当前事务已持有指定规范桶门（用于外层统一取门后内部子步骤防漏门）。 */
    public void assertHeld(Collection<BucketKey> keys) {
        if (!TransactionSynchronizationManager.isActualTransactionActive()) {
            throw new IllegalStateException("ExecutionBucketGate 必须在活跃事务内调用");
        }
        if (keys == null || keys.isEmpty()) {
            return;
        }
        HeldState held = heldState();
        if (held == null || !held.buckets().containsAll(keys)) {
            throw new IllegalStateException("当前事务未持有全部所需资金桶门");
        }
    }

    private void acquireAdvisoryLock(String keyString) {
        entityManager
                .createNativeQuery(ADVISORY_LOCK_SQL)
                .setParameter("key", keyString)
                .getResultList();
    }

    private void restoreLockTimeout(String previousLockTimeout) {
        entityManager
                .createNativeQuery(RESTORE_LOCK_TIMEOUT_SQL)
                .setParameter("previous", previousLockTimeout)
                .getResultList();
    }

    private static void invokeHook(GatePhase phase, BucketKey key) {
        BiConsumer<GatePhase, BucketKey> hook = testHook;
        if (hook != null) {
            hook.accept(phase, key);
        }
    }

    private HeldState heldState() {
        if (!TransactionSynchronizationManager.hasResource(this)) {
            return null;
        }
        return (HeldState) TransactionSynchronizationManager.getResource(this);
    }

    private void bindHeldKeys(HeldState state) {
        if (TransactionSynchronizationManager.hasResource(this)) {
            return;
        }
        HeldState snapshot = new HeldState(
                Set.copyOf(state.accounts()), Set.copyOf(state.buckets()));
        TransactionSynchronizationManager.bindResource(this, snapshot);
        TransactionSynchronizationManager.registerSynchronization(new TransactionSynchronization() {
            @Override
            public void afterCompletion(int status) {
                if (TransactionSynchronizationManager.hasResource(ExecutionBucketGate.this)) {
                    TransactionSynchronizationManager.unbindResourceIfPossible(ExecutionBucketGate.this);
                }
            }
        });
    }

    private static RuntimeException translateLockFailure(RuntimeException ex, String keyString) {
        SQLException sql = findSqlException(ex);
        String state = sql == null ? null : sql.getSQLState();
        String message = ex.getMessage();
        boolean deadlock = "40P01".equals(state)
                || (message != null && message.toLowerCase(Locale.ROOT).contains("deadlock"));
        boolean timeout = "55P03".equals(state)
                || (message != null && message.toLowerCase(Locale.ROOT).contains("lock timeout"));
        String detail = "资金桶串行门获取失败（key=" + keyString
                + (state == null ? "" : ", sqlState=" + state) + "）";
        if (deadlock) {
            return new DeadlockLoserDataAccessException(detail, ex);
        }
        if (timeout) {
            return new CannotAcquireLockException(detail, ex);
        }
        String className = ex.getClass().getName().toLowerCase(Locale.ROOT);
        if (className.contains("lockacquisition") || className.contains("pessimistic")
                || className.contains("concurrency")) {
            return new CannotAcquireLockException(detail, ex);
        }
        return ex;
    }

    private static SQLException findSqlException(Throwable current) {
        Throwable cursor = current;
        int guard = 0;
        while (cursor != null && guard++ < 12) {
            if (cursor instanceof SQLException sql) {
                return sql;
            }
            if (cursor.getCause() == cursor) {
                break;
            }
            cursor = cursor.getCause();
        }
        return null;
    }
}
