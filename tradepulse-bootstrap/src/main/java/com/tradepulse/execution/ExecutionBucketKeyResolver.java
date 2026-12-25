package com.tradepulse.execution;

import java.util.ArrayList;
import java.util.Collection;
import java.util.LinkedHashMap;
import java.util.LinkedHashSet;
import java.util.List;
import java.util.Map;
import java.util.Objects;
import java.util.Optional;
import java.util.Set;
import java.util.TreeSet;
import java.util.UUID;

import org.springframework.stereotype.Component;

import com.tradepulse.execution.ExecutionBucketGate.BucketKey;

import jakarta.persistence.EntityManager;
import jakarta.persistence.PersistenceContext;

/**
 * F-34（第 25 轮）：规范资金桶键的无锁标量解析。
 *
 * <p>解析阶段只做无锁只读查询，不取业务行锁；调用方必须在取得 {@link ExecutionBucketGate} 后
 * 用同一套方法重新解析并核对键集合未变化（未持有的键必须失败关闭）。显式 allocationId 对应的
 * {@code strategy_allocations} 行不存在或与任务归属不一致时按调用方传入的失败语义失败关闭，
 * 不猜测键。
 */
@Component
public class ExecutionBucketKeyResolver {

    public record TaskScope(Long id, Long accountId, Long strategyId, Long allocationId) {
        public boolean hasFallbackAttribution() {
            return accountId != null && strategyId != null;
        }
    }

    public record OrderScope(Long id, Long allocationId, Long tradeTaskId, Long accountId) {
    }

    public record IntentScope(Long id, Long allocationId, Long tradeTaskId) {
    }

    public record AllocationOwner(Long id, Long accountId, Long strategyId) {
    }

    public record PositionRef(Long allocationId, Long tradeTaskId) {
    }

    public record AccountRef(Long id, String status) {
    }

    public record SubscriptionImportRow(
            Long subscriptionId,
            Long strategyId,
            String mode,
            String accountPublicIdRaw,
            String allocationPublicIdRaw,
            Long existingTaskId) {
    }

    /** 解析失败（调用方映射为既有拒绝码或 422）。 */
    public static final class KeyResolutionException extends RuntimeException {
        private final String code;
        private final String messageZh;

        public KeyResolutionException(String code, String messageZh) {
            super(messageZh);
            this.code = code;
            this.messageZh = messageZh;
        }

        public String code() {
            return code;
        }

        public String messageZh() {
            return messageZh;
        }
    }

    @PersistenceContext
    private EntityManager entityManager;

    // ------------------------------------------------------------------
    // 无锁标量读取

    public Optional<TaskScope> findTaskScope(long taskId) {
        List<?> rows = entityManager
                .createNativeQuery(
                        "SELECT id, account_id, strategy_id, allocation_id "
                                + "FROM trade_tasks WHERE id = :id")
                .setParameter("id", taskId)
                .getResultList();
        if (rows.isEmpty()) {
            return Optional.empty();
        }
        return Optional.of(toTaskScope(rows.get(0)));
    }

    public TaskScope requireTaskScope(long taskId, String missingCode, String missingMessageZh) {
        return findTaskScope(taskId)
                .orElseThrow(() -> new KeyResolutionException(missingCode, missingMessageZh));
    }

    public Optional<OrderScope> findOrderScope(long orderId) {
        List<?> rows = entityManager
                .createNativeQuery(
                        "SELECT id, allocation_id, trade_task_id, account_id "
                                + "FROM orders WHERE id = :id")
                .setParameter("id", orderId)
                .getResultList();
        if (rows.isEmpty()) {
            return Optional.empty();
        }
        Object[] row = (Object[]) rows.get(0);
        return Optional.of(new OrderScope(
                asLong(row[0]), asLong(row[1]), asLong(row[2]), asLong(row[3])));
    }

    public Optional<IntentScope> findIntentScope(long intentId) {
        List<?> rows = entityManager
                .createNativeQuery(
                        "SELECT id, allocation_id, trade_task_id "
                                + "FROM order_submit_intents WHERE id = :id")
                .setParameter("id", intentId)
                .getResultList();
        if (rows.isEmpty()) {
            return Optional.empty();
        }
        Object[] row = (Object[]) rows.get(0);
        return Optional.of(new IntentScope(asLong(row[0]), asLong(row[1]), asLong(row[2])));
    }

    public Optional<AllocationOwner> findAllocationOwner(Long allocationId) {
        if (allocationId == null) {
            return Optional.empty();
        }
        List<?> rows = entityManager
                .createNativeQuery(
                        "SELECT id, account_id, strategy_id FROM strategy_allocations WHERE id = :id")
                .setParameter("id", allocationId)
                .getResultList();
        if (rows.isEmpty()) {
            return Optional.empty();
        }
        Object[] row = (Object[]) rows.get(0);
        return Optional.of(new AllocationOwner(
                asLong(row[0]), asLong(row[1]), asLong(row[2])));
    }

    public Optional<AllocationOwner> findAllocationOwnerByPublicId(UUID publicId, long userId) {
        if (publicId == null) {
            return Optional.empty();
        }
        List<?> rows = entityManager
                .createNativeQuery(
                        "SELECT id, account_id, strategy_id FROM strategy_allocations "
                                + "WHERE public_id = :publicId AND user_id = :userId")
                .setParameter("publicId", publicId)
                .setParameter("userId", userId)
                .getResultList();
        if (rows.isEmpty()) {
            return Optional.empty();
        }
        Object[] row = (Object[]) rows.get(0);
        return Optional.of(new AllocationOwner(
                asLong(row[0]), asLong(row[1]), asLong(row[2])));
    }

    public Optional<AccountRef> findOwnedAccountRef(UUID publicId, long userId) {
        if (publicId == null) {
            return Optional.empty();
        }
        List<?> rows = entityManager
                .createNativeQuery(
                        "SELECT id, status FROM accounts WHERE public_id = :publicId AND user_id = :userId")
                .setParameter("publicId", publicId)
                .setParameter("userId", userId)
                .getResultList();
        if (rows.isEmpty()) {
            return Optional.empty();
        }
        Object[] row = (Object[]) rows.get(0);
        return Optional.of(new AccountRef(asLong(row[0]), row[1] == null ? null : String.valueOf(row[1])));
    }

    public List<Long> findTaskIntentAllocationIds(long taskId) {
        List<?> rows = entityManager
                .createNativeQuery(
                        "SELECT DISTINCT allocation_id FROM order_submit_intents "
                                + "WHERE trade_task_id = :taskId AND allocation_id IS NOT NULL "
                                + "ORDER BY allocation_id")
                .setParameter("taskId", taskId)
                .getResultList();
        List<Long> ids = new ArrayList<>();
        for (Object value : rows) {
            Long id = asLong(value);
            if (id != null) {
                ids.add(id);
            }
        }
        return ids;
    }

    public List<PositionRef> findTaskPositionRefs(long taskId) {
        List<?> rows = entityManager
                .createNativeQuery(
                        "SELECT allocation_id, trade_task_id FROM positions "
                                + "WHERE trade_task_id = :taskId ORDER BY id")
                .setParameter("taskId", taskId)
                .getResultList();
        List<PositionRef> refs = new ArrayList<>();
        for (Object value : rows) {
            Object[] row = (Object[]) value;
            refs.add(new PositionRef(asLong(row[0]), asLong(row[1])));
        }
        return refs;
    }

    public List<PositionRef> findAccountPositionRefs(long accountId) {
        List<?> rows = entityManager
                .createNativeQuery(
                        "SELECT allocation_id, trade_task_id FROM positions "
                                + "WHERE account_id = :accountId ORDER BY id")
                .setParameter("accountId", accountId)
                .getResultList();
        List<PositionRef> refs = new ArrayList<>();
        for (Object value : rows) {
            Object[] row = (Object[]) value;
            refs.add(new PositionRef(asLong(row[0]), asLong(row[1])));
        }
        return refs;
    }

    public List<TaskScope> findAccountTaskScopes(long accountId) {
        List<?> rows = entityManager
                .createNativeQuery(
                        "SELECT id, account_id, strategy_id, allocation_id FROM trade_tasks "
                                + "WHERE account_id = :accountId ORDER BY id")
                .setParameter("accountId", accountId)
                .getResultList();
        List<TaskScope> scopes = new ArrayList<>();
        for (Object value : rows) {
            scopes.add(toTaskScope(value));
        }
        return scopes;
    }

    public List<AllocationOwner> findAccountAllocationOwners(long accountId) {
        List<?> rows = entityManager
                .createNativeQuery(
                        "SELECT id, account_id, strategy_id FROM strategy_allocations "
                                + "WHERE account_id = :accountId ORDER BY id")
                .setParameter("accountId", accountId)
                .getResultList();
        List<AllocationOwner> owners = new ArrayList<>();
        for (Object value : rows) {
            Object[] row = (Object[]) value;
            owners.add(new AllocationOwner(asLong(row[0]), asLong(row[1]), asLong(row[2])));
        }
        return owners;
    }

    public List<SubscriptionImportRow> findSubscriptionImportRows(long userId) {
        List<?> rows = entityManager
                .createNativeQuery(
                        "SELECT s.id, s.strategy_id, s.execution_json->>'mode', "
                                + "s.execution_json->>'accountPublicId', "
                                + "s.execution_json->>'allocationPublicId', "
                                + "(SELECT t.id FROM trade_tasks t WHERE t.subscription_id = s.id LIMIT 1) "
                                + "FROM strategy_subscriptions s "
                                + "WHERE s.user_id = :userId "
                                + "AND s.status = 'ACTIVE' "
                                + "AND UPPER(s.execution_json->>'mode') IN ('PAPER', 'LIVE') "
                                + "ORDER BY s.id")
                .setParameter("userId", userId)
                .getResultList();
        List<SubscriptionImportRow> result = new ArrayList<>();
        for (Object value : rows) {
            Object[] row = (Object[]) value;
            result.add(new SubscriptionImportRow(
                    asLong(row[0]),
                    asLong(row[1]),
                    row[2] == null ? null : String.valueOf(row[2]),
                    row[3] == null ? null : String.valueOf(row[3]),
                    row[4] == null ? null : String.valueOf(row[4]),
                    asLong(row[5])));
        }
        return result;
    }

    /**
     * 当前用户尚无 trade_task 的 ACTIVE 订阅策略 id（不限定 mode/是否绑定账户）。
     * 这些订阅可能被旧入口并发改为可导入状态，冻结需据此条件性扩大预取门键；
     * PAUSED/OFF 订阅（含并发删除交易后降为 PAUSED 的原任务订阅）不参与导入，
     * 不应让冻结在门后复核中误判归属变化（若期间被激活则新键仍按集合复核失败关闭）。
     */
    public List<Long> findNoTaskSubscriptionStrategyIds(long userId) {
        List<?> rows = entityManager
                .createNativeQuery(
                        "SELECT DISTINCT s.strategy_id FROM strategy_subscriptions s "
                                + "WHERE s.user_id = :userId AND s.status = 'ACTIVE' "
                                + "AND s.strategy_id IS NOT NULL "
                                + "AND NOT EXISTS (SELECT 1 FROM trade_tasks t "
                                + "WHERE t.subscription_id = s.id) "
                                + "ORDER BY s.strategy_id")
                .setParameter("userId", userId)
                .getResultList();
        List<Long> ids = new ArrayList<>();
        for (Object value : rows) {
            Long id = asLong(value);
            if (id != null) {
                ids.add(id);
            }
        }
        return ids;
    }

    // ------------------------------------------------------------------
    // 规范键解析

    /**
     * 规范门键集合：任务身份/回退键 {@code (task.accountId, task.strategyId)} 恒纳入（任务有归属时），
     * 并纳入全部显式 allocationId 对应桶行键（缺失/账户归属不一致失败关闭），TreeSet 去重并按
     * {@code (accountId, strategyId)} 全序排序。有效桶与身份桶不同时同事务取得全部门键。
     */
    public List<BucketKey> resolveKeys(
            TaskScope task,
            Collection<Long> explicitAllocationIds,
            String failureCode,
            String failureMessageZh) {
        LinkedHashSet<Long> explicit = new LinkedHashSet<>();
        if (explicitAllocationIds != null) {
            for (Long id : explicitAllocationIds) {
                if (id != null) {
                    explicit.add(id);
                }
            }
        }
        TreeSet<BucketKey> keys = new TreeSet<>();
        if (task != null && task.hasFallbackAttribution()) {
            keys.add(new BucketKey(task.accountId(), task.strategyId()));
        } else if (explicit.isEmpty()) {
            // 无任务归属且无显式桶：保持原有失败关闭语义。
            keys.add(fallbackKey(task, failureCode, failureMessageZh));
        }
        for (Long allocationId : explicit) {
            keys.add(requireExplicitKey(task, allocationId, failureCode, failureMessageZh));
        }
        return List.copyOf(keys);
    }

    /** 单个显式 allocationId：行存在且账户归属与任务一致时返回其 (accountId, strategyId)；策略不同的桶作为独立门并存。 */
    public BucketKey requireExplicitKey(
            TaskScope task,
            long allocationId,
            String failureCode,
            String failureMessageZh) {
        AllocationOwner owner = findAllocationOwner(allocationId)
                .orElseThrow(() -> new KeyResolutionException(
                        failureCode,
                        "本地资金桶不存在（allocationId=" + allocationId + "）"
                                + (failureMessageZh == null ? "" : "：" + failureMessageZh)));
        if (task != null) {
            if (task.accountId() != null && !Objects.equals(task.accountId(), owner.accountId())) {
                throw new KeyResolutionException(
                        failureCode,
                        "资金桶归属与交易不一致（allocationId=" + allocationId + "）");
            }
        }
        return new BucketKey(owner.accountId(), owner.strategyId());
    }

    public BucketKey fallbackKey(
            TaskScope task, String failureCode, String failureMessageZh) {
        if (task == null || !task.hasFallbackAttribution()) {
            throw new KeyResolutionException(
                    failureCode == null ? "TASK_CHANGED" : failureCode,
                    "交易缺少账户或策略归属，无法解析资金桶键"
                            + (failureMessageZh == null ? "" : "：" + failureMessageZh));
        }
        return new BucketKey(task.accountId(), task.strategyId());
    }

    /**
     * 非严格的任务相关键集合（关闭/编辑/删除/导入等映射变更路径）：
     * 任务自身显式桶（若存在）+ 任务回退键 + 额外显式 allocationId（行存在时纳入）。
     */
    public List<BucketKey> resolveTaskConcernKeys(
            TaskScope task,
            Long newAccountId,
            Long newStrategyId,
            Collection<Long> extraExplicitAllocationIds) {
        if (task == null) {
            throw new KeyResolutionException("TASK_CHANGED", "交易不存在或已删除");
        }
        Set<BucketKey> keys = new TreeSet<>();
        if (task.allocationId() != null) {
            findAllocationOwner(task.allocationId())
                    .ifPresent(owner -> keys.add(new BucketKey(owner.accountId(), owner.strategyId())));
        }
        if (task.hasFallbackAttribution()) {
            keys.add(new BucketKey(task.accountId(), task.strategyId()));
        }
        if (newAccountId != null && newStrategyId != null && newAccountId > 0 && newStrategyId > 0) {
            keys.add(new BucketKey(newAccountId, newStrategyId));
        }
        if (extraExplicitAllocationIds != null) {
            for (Long id : extraExplicitAllocationIds) {
                if (id == null) {
                    continue;
                }
                findAllocationOwner(id)
                        .ifPresent(owner -> keys.add(new BucketKey(owner.accountId(), owner.strategyId())));
            }
        }
        return List.copyOf(keys);
    }

    /** 关闭/删除交易相关的全部键：任务键 + 本交易意图/持仓的显式 allocationId 对应桶键。 */
    public List<BucketKey> resolveDisableOrDeleteKeys(TaskScope task) {
        if (task == null) {
            throw new KeyResolutionException("TASK_CHANGED", "交易不存在或已删除");
        }
        Set<Long> extras = new LinkedHashSet<>();
        if (task.id() != null) {
            extras.addAll(findTaskIntentAllocationIds(task.id()));
            for (PositionRef ref : findTaskPositionRefs(task.id())) {
                if (ref.allocationId() != null) {
                    extras.add(ref.allocationId());
                }
            }
        }
        return resolveTaskConcernKeys(task, null, null, extras);
    }

    /** 读取/写入持仓清理或账户删除所需的全部相关桶键（只做标量与行存在性解析）。 */
    public List<BucketKey> resolveAccountKeys(long accountId) {
        Set<BucketKey> keys = new TreeSet<>();
        for (AllocationOwner owner : findAccountAllocationOwners(accountId)) {
            if (owner.accountId() != null && owner.strategyId() != null) {
                keys.add(new BucketKey(owner.accountId(), owner.strategyId()));
            }
        }
        Map<Long, TaskScope> tasksById = new LinkedHashMap<>();
        for (TaskScope task : findAccountTaskScopes(accountId)) {
            tasksById.put(task.id(), task);
            addTaskKeys(keys, task);
        }
        for (PositionRef ref : findAccountPositionRefs(accountId)) {
            if (ref.allocationId() != null) {
                findAllocationOwner(ref.allocationId()).ifPresent(owner ->
                        keys.add(new BucketKey(owner.accountId(), owner.strategyId())));
            }
            if (ref.tradeTaskId() != null) {
                TaskScope task = tasksById.get(ref.tradeTaskId());
                if (task == null) {
                    task = findTaskScope(ref.tradeTaskId()).orElse(null);
                    if (task != null) {
                        tasksById.put(task.id(), task);
                    }
                }
                if (task != null) {
                    addTaskKeys(keys, task);
                }
            }
        }
        return List.copyOf(keys);
    }

    /** 导入任务/开启任务候选键：显式 allocationPublicId 对应桶（存在时）与 (accountId, strategyId)。 */
    public List<BucketKey> resolveImportKeys(
            long accountId, Long strategyId, Long allocationId) {
        Set<BucketKey> keys = new TreeSet<>();
        if (allocationId != null) {
            findAllocationOwner(allocationId)
                    .ifPresent(owner -> keys.add(new BucketKey(owner.accountId(), owner.strategyId())));
        }
        if (strategyId != null) {
            keys.add(new BucketKey(accountId, strategyId));
        }
        return List.copyOf(keys);
    }

    public List<BucketKey> resolvePositionKeys(PositionRef position, Long fallbackAccountId) {
        if (position == null) {
            return List.of();
        }
        if (position.allocationId() != null) {
            Optional<AllocationOwner> owner = findAllocationOwner(position.allocationId());
            if (owner.isPresent()) {
                return List.of(new BucketKey(owner.get().accountId(), owner.get().strategyId()));
            }
            if (position.tradeTaskId() == null) {
                // 显式 allocationId 指向不存在的桶行：该持仓不归属任何有效桶，无桶贡献；
                // 但若存在交易归属则继续按任务键失败关闭/解析。
                return List.of();
            }
        }
        if (position.tradeTaskId() != null) {
            TaskScope task = findTaskScope(position.tradeTaskId())
                    .orElseThrow(() -> new KeyResolutionException(
                            "TASK_CHANGED", "持仓归属的交易不存在（tradeTaskId="
                                    + position.tradeTaskId() + "）"));
            Set<BucketKey> keys = new TreeSet<>(resolveDisableOrDeleteKeys(task));
            return List.copyOf(keys);
        }
        return List.of();
    }

    // ------------------------------------------------------------------
    // helpers

    private void addTaskKeys(Set<BucketKey> keys, TaskScope task) {
        if (task == null) {
            return;
        }
        if (task.hasFallbackAttribution()) {
            keys.add(new BucketKey(task.accountId(), task.strategyId()));
        }
        if (task.allocationId() != null) {
            findAllocationOwner(task.allocationId()).ifPresent(owner ->
                    keys.add(new BucketKey(owner.accountId(), owner.strategyId())));
        }
    }

    private static List<BucketKey> sortedUnique(Collection<BucketKey> keys) {
        return List.copyOf(new TreeSet<>(keys));
    }

    private static TaskScope toTaskScope(Object value) {
        Object[] row = (Object[]) value;
        return new TaskScope(
                asLong(row[0]), asLong(row[1]), asLong(row[2]), asLong(row[3]));
    }

    public static Long asLong(Object value) {
        if (value == null) {
            return null;
        }
        if (value instanceof Number number) {
            return number.longValue();
        }
        try {
            return Long.parseLong(String.valueOf(value).trim());
        } catch (NumberFormatException ex) {
            return null;
        }
    }
}
