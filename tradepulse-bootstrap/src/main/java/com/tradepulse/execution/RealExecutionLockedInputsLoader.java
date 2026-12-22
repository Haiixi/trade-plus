package com.tradepulse.execution;

import java.util.ArrayList;
import java.util.Collection;
import java.util.LinkedHashMap;
import java.util.LinkedHashSet;
import java.util.List;
import java.util.Map;
import java.util.Objects;
import java.util.Set;
import java.util.TreeSet;

import org.springframework.stereotype.Component;

import com.tradepulse.exchange.domain.Connection;
import com.tradepulse.exchange.repo.ConnectionRepository;
import com.tradepulse.execution.AdmissionEvalContext.ExecutionModeResolution;
import com.tradepulse.execution.AdmissionEvalContext.LockedInputs;
import com.tradepulse.execution.domain.OrderSubmitIntent;
import com.tradepulse.execution.repo.OrderSubmitIntentRepository;
import com.tradepulse.paper.domain.Account;
import com.tradepulse.paper.domain.Order;
import com.tradepulse.paper.domain.Position;
import com.tradepulse.paper.repo.AccountRepository;
import com.tradepulse.paper.repo.OrderRepository;
import com.tradepulse.paper.repo.PositionRepository;
import com.tradepulse.position.domain.AllocationConfig;
import com.tradepulse.position.domain.ExecutionMode;
import com.tradepulse.position.domain.PositionAllocation;
import com.tradepulse.position.domain.RiskLimit;
import com.tradepulse.position.domain.RiskLimitItem;
import com.tradepulse.position.domain.RiskLimits;
import com.tradepulse.position.domain.RiskState;
import com.tradepulse.position.domain.RiskTier;
import com.tradepulse.position.domain.StrategyAllocation;
import com.tradepulse.position.repo.ExecutionModeRepository;
import com.tradepulse.position.repo.PositionAllocationRepository;
import com.tradepulse.position.repo.RiskLimitItemRepository;
import com.tradepulse.position.repo.RiskLimitRepository;
import com.tradepulse.position.repo.RiskStateRepository;
import com.tradepulse.position.repo.StrategyAllocationRepository;
import com.tradepulse.position.service.RiskLimitService;
import com.tradepulse.strategy.domain.Strategy;
import com.tradepulse.strategy.repo.StrategyRepository;
import com.tradepulse.subscription.domain.StrategySubscription;
import com.tradepulse.subscription.repo.StrategySubscriptionRepository;
import com.tradepulse.trade.domain.TradeTask;
import com.tradepulse.trade.repo.TradeTaskRepository;

import lombok.RequiredArgsConstructor;
import tools.jackson.databind.JsonNode;

/**
 * F-34（第 25 轮）：门内固定锁序装载 {@link LockedInputs}。
 *
 * <p>调用方必须已在任何业务行锁之前取得 {@link ExecutionBucketGate}，并已清理持久化上下文
 * （需要保留外层未提交修改时先 flush 再 clear）。锁序：
 * {@code trade_tasks FOR SHARE → executionModeLock.lockShared → 本意图 + occupancy/bucket/
 * 任务非终态/挂单归属候选意图单条 FOR UPDATE ORDER BY id → accounts → exchange_connections →
 * strategy_subscriptions → strategies → risk_states → risk_limits（含明细）→ strategy_allocations
 * 门内普通读取（不再 FOR SHARE）→ position_allocations → execution_modes → positions FOR SHARE}。
 *
 * <p>所有门禁实体均来自门后／锁后最新已提交状态（外加本事务自身未提交修改），不沿用门前的
 * 快照或缓存实体。
 */
@Component
@RequiredArgsConstructor
public class RealExecutionLockedInputsLoader {

    public enum Mode {
        ISSUE,
        CONSUME,
        PAPER_NEW,
        ELIGIBILITY
    }

    public record LoadSpec(
            Mode mode,
            long taskId,
            Long intentId,
            Long orderId,
            Long explicitOrderAllocationId,
            String instId,
            Set<Long> extraIntentIds,
            String allocationFailureCode) {
    }

    public record IntentLockResult(
            Mode mode,
            TradeTask task,
            Order order,
            Long accountId,
            Long strategyId,
            String instId,
            Long effectiveAllocationId,
            Long identityAllocationId,
            Long bucketIdHint,
            StrategyAllocation bucketHintRow,
            Long intentId,
            OrderSubmitIntent intent,
            List<OrderSubmitIntent> lockedIntents,
            List<Long> occupancyBefore,
            List<Long> bucketBefore) {
    }

    public record LoadedInputs(
            LockedInputs lockedInputs,
            TradeTask task,
            Order order,
            Long effectiveAllocationId,
            Long identityAllocationId,
            StrategyAllocation effectiveAllocation,
            StrategyAllocation fallbackBucket,
            StrategyAllocation lockedBucketRow,
            Account account,
            Connection connection,
            StrategySubscription subscription,
            Strategy strategy,
            RiskState riskState,
            List<RiskLimit> riskLimits,
            Map<Long, List<RiskLimitItem>> riskLimitItems,
            RiskLimits effectiveRiskLimits,
            Map<Long, StrategyAllocation> allocationsById,
            PositionAllocation positionAllocation,
            AllocationConfig positionConfig,
            ExecutionModeResolution executionModeResolution,
            List<Position> positions,
            List<OrderSubmitIntent> lockedIntents,
            OrderSubmitIntent intent) {
    }

    /** 门内装载/复核失败的失败码（调用方映射为既有结果码或 422）。 */
    public static final class AdmissionLoadException extends RuntimeException {
        private final String code;
        private final String messageZh;

        public AdmissionLoadException(String code, String messageZh) {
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

    private final TradeTaskRepository taskRepository;
    private final OrderRepository orderRepository;
    private final StrategyAllocationRepository allocationRepository;
    private final OrderSubmitIntentRepository intentRepository;
    private final AccountRepository accountRepository;
    private final ConnectionRepository connectionRepository;
    private final StrategySubscriptionRepository subscriptionRepository;
    private final StrategyRepository strategyRepository;
    private final RiskStateRepository riskStateRepository;
    private final RiskLimitRepository riskLimitRepository;
    private final RiskLimitItemRepository riskLimitItemRepository;
    private final PositionAllocationRepository positionAllocationRepository;
    private final ExecutionModeRepository executionModeRepository;
    private final PositionRepository positionRepository;
    private final ExecutionModeLock executionModeLock;
    private final ExecutionBucketKeyResolver keyResolver;

    public List<Long> pendingOrderIntentIds(AdmissionEvalContext context, String instId) {
        if (context == null) {
            return List.of();
        }
        Object recorded = context.recordedVenueFact("pendingOrders", instId);
        if (!(recorded instanceof JsonNode pendingNode)) {
            return List.of();
        }
        List<String> clOrdIds = RealExecutionAdmissionService.pendingOrderClientIds(pendingNode);
        if (clOrdIds.isEmpty()) {
            return List.of();
        }
        return intentRepository.findIdsByClientOrderIdIn(clOrdIds);
    }

    /**
     * 门内第一部分：锁定任务行、执行模式共享锁、候选意图行并返回解析后的有效/身份桶与候选集合。
     */
    public IntentLockResult lockIntentRows(LoadSpec spec) {
        if (spec == null || spec.mode() == null) {
            throw new IllegalArgumentException("load spec missing");
        }
        TradeTask task = taskRepository.findByIdForShare(spec.taskId())
                .orElseThrow(() -> new AdmissionLoadException("TASK_CHANGED", "交易不存在或已删除"));
        Long accountId = task.getAccountId();
        Long strategyId = task.getStrategyId();
        if (accountId != null) {
            executionModeLock.lockShared(accountId);
        }

        Order order = null;
        Long effectiveAllocationId;
        Long identityAllocationId;
        Long intentId = spec.intentId();
        switch (spec.mode()) {
            case ISSUE -> {
                if (spec.orderId() == null) {
                    throw new AdmissionLoadException("INTENT_MISSING", "真实执行订单不存在");
                }
                order = orderRepository.findById(spec.orderId())
                        .orElseThrow(() -> new AdmissionLoadException(
                                "INTENT_MISSING", "真实执行订单不存在"));
                effectiveAllocationId = order.getAllocationId() != null
                        ? order.getAllocationId()
                        : task.getAllocationId();
                identityAllocationId = readIntentAllocation(intentId);
            }
            case CONSUME -> {
                identityAllocationId = readIntentAllocation(intentId);
                effectiveAllocationId = identityAllocationId != null
                        ? identityAllocationId
                        : task.getAllocationId();
            }
            case PAPER_NEW -> {
                identityAllocationId = null;
                effectiveAllocationId = spec.explicitOrderAllocationId() != null
                        ? spec.explicitOrderAllocationId()
                        : task.getAllocationId();
            }
            case ELIGIBILITY -> {
                identityAllocationId = task.getAllocationId();
                effectiveAllocationId = task.getAllocationId();
            }
            default -> throw new IllegalStateException("unsupported mode: " + spec.mode());
        }

        StrategyAllocation bucketHintRow = null;
        if (effectiveAllocationId != null) {
            bucketHintRow = allocationRepository.findById(effectiveAllocationId)
                    .orElseThrow(() -> new AdmissionLoadException(
                            spec.allocationFailureCode(),
                            "本地资金桶不存在（allocationId=" + effectiveAllocationId + "）"));
            validateAllocationOwner(bucketHintRow, task, spec.allocationFailureCode());
        } else if (accountId != null && strategyId != null) {
            bucketHintRow = allocationRepository
                    .findByAccountIdAndStrategyId(accountId, strategyId)
                    .orElse(null);
        }
        Long bucketIdHint = bucketHintRow != null ? bucketHintRow.getId() : effectiveAllocationId;

        List<Long> occupancyBefore = accountId == null || spec.instId() == null
                ? List.of()
                : intentRepository.findOtherActiveIntentIds(accountId, spec.instId(), spec.taskId());
        List<Long> bucketBefore = openBudgetIntentIds(bucketHintRow, effectiveAllocationId, intentId);
        List<Long> nonTerminalTaskIntentIds =
                intentRepository.findNonTerminalIdsByTradeTaskId(spec.taskId());

        Set<Long> lockIds = new TreeSet<>();
        if (intentId != null) {
            lockIds.add(intentId);
        }
        lockIds.addAll(occupancyBefore);
        lockIds.addAll(bucketBefore);
        lockIds.addAll(nonTerminalTaskIntentIds);
        if (spec.extraIntentIds() != null) {
            lockIds.addAll(spec.extraIntentIds());
        }
        List<OrderSubmitIntent> lockedIntents = lockIds.isEmpty()
                ? List.of()
                : intentRepository.findByIdInForUpdateOrderById(lockIds);
        OrderSubmitIntent intent = null;
        if (intentId != null) {
            for (OrderSubmitIntent row : lockedIntents) {
                if (Objects.equals(intentId, row.getId())) {
                    intent = row;
                    break;
                }
            }
            if (intent == null) {
                throw new AdmissionLoadException("INTENT_MISSING", "真实执行提交意图不存在");
            }
        }
        return new IntentLockResult(
                spec.mode(),
                task,
                order,
                accountId,
                strategyId,
                spec.instId(),
                effectiveAllocationId,
                identityAllocationId,
                bucketIdHint,
                bucketHintRow,
                intentId,
                intent,
                List.copyOf(lockedIntents),
                List.copyOf(occupancyBefore),
                List.copyOf(bucketBefore));
    }

    private Long readIntentAllocation(Long intentId) {
        if (intentId == null) {
            throw new AdmissionLoadException("INTENT_MISSING", "真实执行提交意图不存在");
        }
        return keyResolver.findIntentScope(intentId)
                .orElseThrow(() -> new AdmissionLoadException(
                        "INTENT_MISSING", "真实执行提交意图不存在"))
                .allocationId();
    }

    /** 门内复核：同账户同合约其它交易非终态意图集合未在锁意图期间变化。 */
    public void verifyOccupancyUnchanged(IntentLockResult in) {
        if (in.accountId() == null || in.instId() == null) {
            return;
        }
        List<Long> occupancyAfter = intentRepository.findOtherActiveIntentIds(
                in.accountId(), in.instId(), in.task().getId());
        if (!new LinkedHashSet<>(in.occupancyBefore()).equals(new LinkedHashSet<>(occupancyAfter))) {
            throw new AdmissionLoadException(
                    "D3_TRADE_OCCUPIED", "门禁占用意图集合在加锁期间发生变化");
        }
    }

    /** 门内复核：资金桶非终态 OPEN 意图候选集合未在加锁期间变化。 */
    public void verifyBucketIntentIdsUnchanged(IntentLockResult in, StrategyAllocation bucketRow) {
        List<Long> bucketAfter = openBudgetIntentIds(
                bucketRow, in.effectiveAllocationId(), in.intentId());
        if (!new LinkedHashSet<>(in.bucketBefore()).equals(new LinkedHashSet<>(bucketAfter))) {
            throw new AdmissionLoadException(
                    "BUCKET_BUDGET_EXCEEDED", "资金桶占用意图集合在加锁期间发生变化");
        }
    }

    /**
     * 门内第二部分：按与签发/消费一致的固定锁序锁定其余门禁行，读取权威资金桶数据并构造
     * {@link LockedInputs}。桶行只做门内普通读取（调用方已持有串行门）。
     */
    public LoadedInputs loadRemainingRows(IntentLockResult in, String allocationFailureCode) {
        TradeTask task = in.task();
        Long accountId = in.accountId();

        Account account = accountId == null
                ? null
                : accountRepository.findByIdForShare(accountId).orElse(null);
        Connection connection = task.getExecutionConnectionId() == null
                ? null
                : connectionRepository.findByIdForShare(task.getExecutionConnectionId()).orElse(null);
        StrategySubscription subscription = task.getSubscriptionId() == null
                ? null
                : subscriptionRepository.findByIdForShare(task.getSubscriptionId()).orElse(null);
        Strategy strategy = task.getStrategyId() == null
                ? null
                : strategyRepository.findByIdForShare(task.getStrategyId()).orElse(null);
        RiskState riskState = accountId == null
                ? null
                : riskStateRepository.findByIdForShare(accountId).orElse(null);
        List<RiskLimit> riskLimits = task.getUserId() == null && task.getAccountId() == null
                ? List.of()
                : riskLimitRepository.findApplicableForShare(task.getUserId(), task.getAccountId());
        Map<Long, List<RiskLimitItem>> riskLimitItems = loadRiskLimitItemsForShare(riskLimits);
        RiskLimits effectiveRiskLimits = RiskLimitService.effectiveFromRows(
                task.getUserId(), task.getAccountId(), riskLimits, riskLimitItems);

        Map<Long, StrategyAllocation> allocationsById = new LinkedHashMap<>();
        if (in.effectiveAllocationId() != null) {
            StrategyAllocation row = allocationRepository.findById(in.effectiveAllocationId())
                    .orElseThrow(() -> new AdmissionLoadException(
                            allocationFailureCode,
                            "本地资金桶不存在（allocationId=" + in.effectiveAllocationId() + "）"));
            validateAllocationOwner(row, task, allocationFailureCode);
            allocationsById.put(row.getId(), row);
        }
        if (in.identityAllocationId() != null
                && !allocationsById.containsKey(in.identityAllocationId())) {
            StrategyAllocation row = allocationRepository.findById(in.identityAllocationId())
                    .orElseThrow(() -> new AdmissionLoadException(
                            allocationFailureCode,
                            "本地资金桶不存在（allocationId=" + in.identityAllocationId() + "）"));
            validateAllocationOwner(row, task, allocationFailureCode);
            allocationsById.put(row.getId(), row);
        }
        StrategyAllocation fallbackBucket = null;
        if (in.effectiveAllocationId() == null
                && accountId != null
                && task.getStrategyId() != null) {
            fallbackBucket = allocationRepository
                    .findByAccountIdAndStrategyId(accountId, task.getStrategyId())
                    .orElse(null);
            if (!Objects.equals(in.bucketIdHint(),
                    fallbackBucket == null ? null : fallbackBucket.getId())) {
                throw new AdmissionLoadException(
                        "BUCKET_BUDGET_EXCEEDED", "资金桶在加锁期间发生变化");
            }
        }
        StrategyAllocation effectiveAllocation = in.effectiveAllocationId() == null
                ? null
                : allocationsById.get(in.effectiveAllocationId());
        if (in.effectiveAllocationId() != null && effectiveAllocation == null) {
            throw new AdmissionLoadException(
                    allocationFailureCode,
                    "本地资金桶不存在（allocationId=" + in.effectiveAllocationId() + "）");
        }
        StrategyAllocation lockedBucketRow = effectiveAllocation != null
                ? effectiveAllocation
                : fallbackBucket;

        PositionAllocation positionAllocation = accountId == null
                ? null
                : positionAllocationRepository.findByAccountIdForShare(accountId).orElse(null);
        AllocationConfig positionConfig = positionAllocation == null
                ? AllocationConfig.defaults(2, RiskTier.MEDIUM)
                : positionAllocation.toConfig();

        List<ExecutionMode> modeRows = accountId == null
                ? List.of()
                : executionModeRepository.findByAccountIdForShare(accountId);
        ExecutionModeResolution executionModeResolution = ExecutionModeResolution.resolve(
                accountId, task.getStrategyId(), task.getInstrumentId(), modeRows);

        Set<Long> positionAllocationIds = new TreeSet<>();
        if (effectiveAllocation != null) {
            positionAllocationIds.add(effectiveAllocation.getId());
        }
        if (fallbackBucket != null) {
            positionAllocationIds.add(fallbackBucket.getId());
        }
        List<Position> positions = loadGatePositionsForShare(
                accountId, task.getInstrumentId(), positionAllocationIds, lockedBucketRow);

        LockedInputs lockedInputs = new LockedInputs(
                task,
                account,
                connection,
                subscription,
                strategy,
                riskState,
                riskLimits,
                riskLimitItems,
                effectiveRiskLimits,
                allocationsById,
                fallbackBucket,
                positionAllocation,
                positionConfig,
                executionModeResolution,
                positions,
                in.lockedIntents());
        return new LoadedInputs(
                lockedInputs,
                task,
                in.order(),
                in.effectiveAllocationId(),
                in.identityAllocationId(),
                effectiveAllocation,
                fallbackBucket,
                lockedBucketRow,
                account,
                connection,
                subscription,
                strategy,
                riskState,
                riskLimits,
                riskLimitItems,
                effectiveRiskLimits,
                allocationsById,
                positionAllocation,
                positionConfig,
                executionModeResolution,
                positions,
                in.lockedIntents(),
                in.intent());
    }

    private void validateAllocationOwner(
            StrategyAllocation allocation, TradeTask task, String failureCode) {
        if (allocation == null || task == null) {
            return;
        }
        if (task.getAccountId() != null
                && !Objects.equals(task.getAccountId(), allocation.getAccountId())) {
            throw new AdmissionLoadException(
                    failureCode, "资金桶归属与交易不一致（allocationId=" + allocation.getId() + "）");
        }
    }

    private List<Long> openBudgetIntentIds(
            StrategyAllocation bucketRow, Long explicitFallbackId, Long excludeIntentId) {
        if (bucketRow != null) {
            if (excludeIntentId == null) {
                return intentRepository.findOpenBudgetIntentIdsAll(
                        bucketRow.getId(), bucketRow.getAccountId(), bucketRow.getStrategyId());
            }
            return intentRepository.findOpenBudgetIntentIds(
                    bucketRow.getId(), bucketRow.getAccountId(),
                    bucketRow.getStrategyId(), excludeIntentId);
        }
        if (explicitFallbackId != null) {
            if (excludeIntentId == null) {
                return intentRepository.findOpenBudgetIntentIdsAll(
                        explicitFallbackId, null, null);
            }
            return intentRepository.findOpenBudgetIntentIds(
                    explicitFallbackId, null, null, excludeIntentId);
        }
        return List.of();
    }

    private Map<Long, List<RiskLimitItem>> loadRiskLimitItemsForShare(List<RiskLimit> limits) {
        Map<Long, List<RiskLimitItem>> result = new LinkedHashMap<>();
        List<Long> limitIds = limits == null
                ? List.of()
                : limits.stream()
                        .filter(Objects::nonNull)
                        .map(RiskLimit::getId)
                        .filter(Objects::nonNull)
                        .sorted()
                        .toList();
        if (!limitIds.isEmpty()) {
            for (RiskLimitItem item : riskLimitItemRepository.findByLimitIdsForShare(limitIds)) {
                result.computeIfAbsent(item.getLimitId(), key -> new ArrayList<>()).add(item);
            }
        }
        return result;
    }

    private List<Position> loadGatePositionsForShare(
            Long accountId,
            String instrumentId,
            Collection<Long> allocationIds,
            StrategyAllocation bucketRow) {
        if (accountId == null || instrumentId == null || instrumentId.isBlank()) {
            return List.of();
        }
        List<Long> ids = new ArrayList<>();
        if (allocationIds != null) {
            for (Long id : allocationIds) {
                if (id != null && !ids.contains(id)) {
                    ids.add(id);
                }
            }
        }
        if (ids.isEmpty()) {
            ids.add(-1L);
        }
        if (bucketRow == null) {
            return positionRepository.findGatePositionsForShare(accountId, instrumentId, ids);
        }
        return positionRepository.findGatePositionsForShareWithBucket(
                accountId, instrumentId, ids, bucketRow.getId(),
                bucketRow.getAccountId(), bucketRow.getStrategyId());
    }
}
