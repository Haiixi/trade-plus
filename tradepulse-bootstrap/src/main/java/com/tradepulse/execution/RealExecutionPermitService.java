package com.tradepulse.execution;

import java.math.BigDecimal;
import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.time.Clock;
import java.time.Instant;
import java.time.LocalDate;
import java.time.ZoneOffset;
import java.util.ArrayList;
import java.util.Collection;
import java.util.Comparator;
import java.util.HashMap;
import java.util.LinkedHashMap;
import java.util.LinkedHashSet;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.Objects;
import java.util.Set;
import java.util.TreeMap;
import java.util.TreeSet;
import java.util.UUID;

import jakarta.persistence.EntityManager;
import jakarta.persistence.PersistenceContext;

import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;

import com.tradepulse.exchange.domain.Connection;
import com.tradepulse.exchange.repo.ConnectionRepository;
import com.tradepulse.execution.AdmissionEvalContext.ExecutionModeLayer;
import com.tradepulse.execution.AdmissionEvalContext.ExecutionModeResolution;
import com.tradepulse.execution.AdmissionEvalContext.LockedInputs;
import com.tradepulse.execution.domain.OrderSubmitIntent;
import com.tradepulse.execution.repo.OrderSubmitIntentRepository;
import com.tradepulse.marketdata.domain.Candle;
import com.tradepulse.marketdata.repo.CandleRepository;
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

import tools.jackson.databind.JsonNode;
import tools.jackson.databind.json.JsonMapper;

/**
 * F-26/F-29：真实执行短期授权（permit）服务。
 *
 * <p>阶段 A（内部准入接口调用 {@link RealExecutionAdmissionService#evaluate}）通过后，
 * {@link #issue(Long, AdmissionResult, AdmissionEvalContext)} 与 {@link #consume} 均先在无业务
 * 行锁时解析全部规范桶键并取得事务级 {@link ExecutionBucketGate}（全序去重），门后清一级缓存并
 * 重读/复核键集合，再按与 consume 相同的固定锁序锁定全部门禁行（资金桶行仅门内普通读取），
 * 回放阶段 A 录制的交易所事实并在纯模式下重新执行完整评估，只对重评通过的结果签发 32 位大写
 * hex 令牌与 gate v3 快照；任一检查失败不写令牌、意图保持 PENDING。
 *
 * <p>发单前的原子复核与不可逆 CAS 由 {@link #consume(Long, String)} 完成：锁定同一锁序重算
 * gate v3 并逐段精确比较，全部一致才把意图 PENDING→SENDING。事务内不发起任何交易所 HTTP 请求。
 */
@Service
@Transactional
public class RealExecutionPermitService {

    public static final String CODE_INTENT_MISSING = "INTENT_MISSING";
    public static final String CODE_INTENT_NOT_PENDING = "INTENT_NOT_PENDING";
    public static final String CODE_ADMISSION_CONTEXT_MISSING = "ADMISSION_CONTEXT_MISSING";

    public static final String CODE_PERMIT_INVALID = "ADMISSION_PERMIT_INVALID";
    public static final String CODE_PERMIT_REVOKED = "ADMISSION_PERMIT_REVOKED";
    public static final String CODE_PERMIT_CONSUMED = "ADMISSION_PERMIT_CONSUMED";
    public static final String CODE_PERMIT_EXPIRED = "ADMISSION_PERMIT_EXPIRED";

    public static final String CODE_POSITION_ALLOCATION_CHANGED = "POSITION_ALLOCATION_CHANGED";
    public static final String CODE_ORDERS_PER_DAY_CHANGED = "ORDERS_PER_DAY_CHANGED";
    public static final String CODE_PRICE_STALE = "PRICE_STALE";

    private static final int GATE_VERSION = 3;
    private static final long PERMIT_TTL_SECONDS = 30L;
    private static final String LOCK_TIMEOUT_SQL = "SET LOCAL lock_timeout = '3s'";
    private static final Set<String> TERMINAL_STATES = Set.of("FILLED", "CANCELED", "REJECTED");
    private static final Set<String> UNKNOWN_PENDING_STATES = Set.of(
            OrderSubmitIntent.STATE_SENDING,
            OrderSubmitIntent.STATE_UNKNOWN,
            OrderSubmitIntent.STATE_BOOKING_HELD,
            OrderSubmitIntent.STATE_MANUAL_REVIEW);
    private static final Set<String> CLOSE_IGNORED_TASK_FIELDS =
            Set.of("enabled", "suspendedReason");
    private static final List<String> GATE_SEGMENTS = List.of(
            "task", "account", "connection", "subscription", "strategy", "riskState",
            "riskLimits", "positionAllocation", "allocation", "bucket", "executionMode", "price",
            "localPositions", "unknownPendingIntents", "ordersToday", "occupancy", "exchange");

    private final OrderSubmitIntentRepository intentRepository;
    private final TradeTaskRepository taskRepository;
    private final OrderRepository orderRepository;
    private final AccountRepository accountRepository;
    private final ConnectionRepository connectionRepository;
    private final StrategySubscriptionRepository subscriptionRepository;
    private final StrategyRepository strategyRepository;
    private final RiskStateRepository riskStateRepository;
    private final RiskLimitRepository riskLimitRepository;
    private final RiskLimitItemRepository riskLimitItemRepository;
    private final StrategyAllocationRepository allocationRepository;
    private final PositionAllocationRepository positionAllocationRepository;
    private final ExecutionModeRepository executionModeRepository;
    private final PositionRepository positionRepository;
    private final CandleRepository candleRepository;
    private final RealExecutionAdmissionService admissionService;
    private final ExecutionModeLock executionModeLock;
    private final JsonMapper jsonMapper;
    private final ExecutionBucketGate bucketGate;
    private final ExecutionBucketKeyResolver keyResolver;
    private final RealExecutionLockedInputsLoader lockedLoader;

    /** 许可签发/过期与行情新鲜度统一时钟：生产 UTC 系统时钟，测试可注入固定时钟（useClock）。 */
    private Clock clock = Clock.systemUTC();

    @PersistenceContext
    private EntityManager entityManager;

    public RealExecutionPermitService(
            OrderSubmitIntentRepository intentRepository,
            TradeTaskRepository taskRepository,
            OrderRepository orderRepository,
            AccountRepository accountRepository,
            ConnectionRepository connectionRepository,
            StrategySubscriptionRepository subscriptionRepository,
            StrategyRepository strategyRepository,
            RiskStateRepository riskStateRepository,
            RiskLimitRepository riskLimitRepository,
            RiskLimitItemRepository riskLimitItemRepository,
            StrategyAllocationRepository allocationRepository,
            PositionAllocationRepository positionAllocationRepository,
            ExecutionModeRepository executionModeRepository,
            PositionRepository positionRepository,
            CandleRepository candleRepository,
            RealExecutionAdmissionService admissionService,
            ExecutionModeLock executionModeLock,
            JsonMapper jsonMapper,
            ExecutionBucketGate bucketGate,
            ExecutionBucketKeyResolver keyResolver,
            RealExecutionLockedInputsLoader lockedLoader) {
        this.intentRepository = intentRepository;
        this.taskRepository = taskRepository;
        this.orderRepository = orderRepository;
        this.accountRepository = accountRepository;
        this.connectionRepository = connectionRepository;
        this.subscriptionRepository = subscriptionRepository;
        this.strategyRepository = strategyRepository;
        this.riskStateRepository = riskStateRepository;
        this.riskLimitRepository = riskLimitRepository;
        this.riskLimitItemRepository = riskLimitItemRepository;
        this.allocationRepository = allocationRepository;
        this.positionAllocationRepository = positionAllocationRepository;
        this.executionModeRepository = executionModeRepository;
        this.positionRepository = positionRepository;
        this.candleRepository = candleRepository;
        this.admissionService = admissionService;
        this.executionModeLock = executionModeLock;
        this.jsonMapper = jsonMapper;
        this.bucketGate = bucketGate;
        this.keyResolver = keyResolver;
        this.lockedLoader = lockedLoader;
    }

    /** 测试注入时钟（包级可见）：只影响本服务的许可时序、行情新鲜度与冷静期判断。 */
    void useClock(Clock clock) {
        this.clock = clock == null ? Clock.systemUTC() : clock;
    }

    /**
     * F-29 阶段 B：先无锁解析并取得全部规范桶事务级咨询门，门后清除一级缓存、重新解析复核键
     * 未变化，再按固定锁序锁定全部门禁行（桶行门内普通读取）、回放阶段 A 交易所录制并重评，
     * 只对重评通过且行情仍新鲜的决策签发 gate v3 短期授权。
     */
    public PermitIssueResult issue(
            Long orderId, AdmissionResult evaluated, AdmissionEvalContext context) {
        entityManager.createNativeQuery(LOCK_TIMEOUT_SQL).executeUpdate();
        if (orderId == null) {
            return PermitIssueResult.failed(CODE_INTENT_MISSING, "真实执行提交意图不存在");
        }
        if (evaluated == null || context == null) {
            return PermitIssueResult.failed(
                    CODE_ADMISSION_CONTEXT_MISSING, "准入上下文缺失（缺少阶段 A 评估上下文）");
        }
        List<Object[]> identities = intentRepository.findConsumeIdentityByOrderIdUnlocked(orderId);
        if (identities.isEmpty()) {
            return PermitIssueResult.failed(CODE_INTENT_MISSING, "真实执行提交意图不存在");
        }
        Object[] identity = identities.get(0);
        Long intentId = asLong(identity.length > 0 ? identity[0] : null);
        Long taskId = asLong(identity.length > 1 ? identity[1] : null);
        String instId = identity.length > 2 && identity[2] != null
                ? String.valueOf(identity[2])
                : null;
        Long identityAllocationId = asLong(identity.length > 3 ? identity[3] : null);
        if (intentId == null) {
            return PermitIssueResult.failed(CODE_INTENT_MISSING, "真实执行提交意图不存在");
        }
        if (taskId == null) {
            return PermitIssueResult.failed("TASK_CHANGED", "真实执行提交意图缺少交易归属");
        }

        // F-34：先无锁解析全部规范桶键，在持有任何业务行锁之前取得资金桶串行门。
        List<ExecutionBucketGate.BucketKey> gateKeys;
        try {
            ExecutionBucketKeyResolver.TaskScope taskScope = keyResolver.findTaskScope(taskId)
                    .orElseThrow(() -> new ExecutionBucketKeyResolver.KeyResolutionException(
                            "TASK_CHANGED", "交易不存在或已删除"));
            ExecutionBucketKeyResolver.OrderScope orderScope = keyResolver.findOrderScope(orderId)
                    .orElseThrow(() -> new ExecutionBucketKeyResolver.KeyResolutionException(
                            CODE_INTENT_MISSING, "真实执行订单不存在"));
            gateKeys = keyResolver.resolveKeys(
                    taskScope,
                    explicitAllocationIds(
                            orderScope.allocationId(), taskScope.allocationId(), identityAllocationId),
                    "BUCKET_BUDGET_EXCEEDED",
                    null);
        } catch (ExecutionBucketKeyResolver.KeyResolutionException ex) {
            return PermitIssueResult.failed(ex.code(), ex.messageZh());
        }
        bucketGate.lockAll(gateKeys);
        // 门后清空一级缓存，重新解析并核对门键集合未变化；禁止复用门前的任何查询结果。
        entityManager.clear();
        List<Object[]> freshIdentities = intentRepository.findConsumeIdentityByOrderIdUnlocked(orderId);
        if (freshIdentities.isEmpty()) {
            return PermitIssueResult.failed(CODE_INTENT_MISSING, "真实执行提交意图不存在");
        }
        Object[] freshIdentity = freshIdentities.get(0);
        Long freshIntentId = asLong(freshIdentity.length > 0 ? freshIdentity[0] : null);
        Long freshTaskId = asLong(freshIdentity.length > 1 ? freshIdentity[1] : null);
        String freshInstId = freshIdentity.length > 2 && freshIdentity[2] != null
                ? String.valueOf(freshIdentity[2])
                : null;
        Long freshIdentityAllocationId = asLong(freshIdentity.length > 3 ? freshIdentity[3] : null);
        if (!Objects.equals(intentId, freshIntentId)) {
            return PermitIssueResult.failed(
                    CODE_INTENT_MISSING, "真实执行提交意图在取门后发生变化");
        }
        if (!Objects.equals(taskId, freshTaskId)) {
            return PermitIssueResult.failed(
                    "TASK_CHANGED", "真实执行提交意图归属在取门后发生变化");
        }
        if (!Objects.equals(instId, freshInstId)) {
            return PermitIssueResult.failed(
                    "TASK_CHANGED", "真实执行提交意图合约在取门后发生变化");
        }
        List<ExecutionBucketGate.BucketKey> verifiedKeys;
        try {
            ExecutionBucketKeyResolver.TaskScope freshTaskScope = keyResolver.findTaskScope(taskId)
                    .orElseThrow(() -> new ExecutionBucketKeyResolver.KeyResolutionException(
                            "TASK_CHANGED", "交易不存在或已删除"));
            ExecutionBucketKeyResolver.OrderScope freshOrderScope = keyResolver.findOrderScope(orderId)
                    .orElseThrow(() -> new ExecutionBucketKeyResolver.KeyResolutionException(
                            CODE_INTENT_MISSING, "真实执行订单不存在"));
            verifiedKeys = keyResolver.resolveKeys(
                    freshTaskScope,
                    explicitAllocationIds(
                            freshOrderScope.allocationId(),
                            freshTaskScope.allocationId(),
                            freshIdentityAllocationId),
                    "BUCKET_BUDGET_EXCEEDED",
                    null);
        } catch (ExecutionBucketKeyResolver.KeyResolutionException ex) {
            return PermitIssueResult.failed(ex.code(), ex.messageZh());
        }
        if (!new TreeSet<>(gateKeys).containsAll(verifiedKeys)) {
            return PermitIssueResult.failed(
                    "BUCKET_BUDGET_EXCEEDED", "资金桶归属在取门后发生变化");
        }

        RealExecutionLockedInputsLoader.IntentLockResult lock;
        try {
            lock = lockedLoader.lockIntentRows(new RealExecutionLockedInputsLoader.LoadSpec(
                    RealExecutionLockedInputsLoader.Mode.ISSUE,
                    taskId,
                    intentId,
                    orderId,
                    null,
                    freshInstId,
                    new LinkedHashSet<>(lockedLoader.pendingOrderIntentIds(context, freshInstId)),
                    "BUCKET_BUDGET_EXCEEDED"));
        } catch (RealExecutionLockedInputsLoader.AdmissionLoadException ex) {
            return PermitIssueResult.failed(ex.code(), ex.messageZh());
        }
        OrderSubmitIntent intent = lock.intent();
        if (intent == null) {
            return PermitIssueResult.failed(CODE_INTENT_MISSING, "真实执行提交意图不存在");
        }
        if (!OrderSubmitIntent.STATE_PENDING.equals(intent.getState())) {
            return PermitIssueResult.failed(
                    CODE_INTENT_NOT_PENDING,
                    "真实执行提交意图状态不是 PENDING（当前 " + intent.getState() + "），不能签发短期授权");
        }
        try {
            lockedLoader.verifyOccupancyUnchanged(lock);
            lockedLoader.verifyBucketIntentIdsUnchanged(lock, lock.bucketHintRow());
        } catch (RealExecutionLockedInputsLoader.AdmissionLoadException ex) {
            return PermitIssueResult.failed(ex.code(), ex.messageZh());
        }

        RealExecutionLockedInputsLoader.LoadedInputs loaded;
        try {
            loaded = lockedLoader.loadRemainingRows(lock, "BUCKET_BUDGET_EXCEEDED");
            lockedLoader.verifyBucketIntentIdsUnchanged(lock, loaded.lockedBucketRow());
        } catch (RealExecutionLockedInputsLoader.AdmissionLoadException ex) {
            return PermitIssueResult.failed(ex.code(), ex.messageZh());
        }

        // 执行模式解析链在阶段 A 与签发之间变化：evaluate 不校验执行模式，但短许可必须基于同一事实。
        // CLOSE 为减仓路径，不因执行模式变化误杀。
        if (!context.executionModeRecorded()) {
            return PermitIssueResult.failed(
                    CODE_ADMISSION_CONTEXT_MISSING, "准入上下文缺失（缺少阶段 A 执行模式录制）");
        }
        if (!isClose(intent)
                && !Objects.equals(context.executionModeResolution(),
                        loaded.executionModeResolution())) {
            return PermitIssueResult.failed("EXECUTION_MODE_CHANGED", "执行模式配置在授权签发前发生变化");
        }

        // 4) 锁定重评：不再发起任何交易所 HTTP；数据库读取全部来自门后锁定的最新实体；
        // 不沿用门外阶段 A 的 snapshot/bucket 输入。
        Order freshOrder = lock.order();
        if (freshOrder == null) {
            return PermitIssueResult.failed(CODE_INTENT_MISSING, "真实执行订单不存在");
        }
        AdmissionRequest request = admissionService.orderRequest(freshOrder, loaded.task());
        AdmissionEvalContext replayContext = context.replayWith(loaded.lockedInputs());
        AdmissionResult reEvaluated = admissionService.evaluate(request, replayContext);
        if (!reEvaluated.allowed()) {
            AdmissionCheck failed = reEvaluated.firstFailedCheck();
            if (failed == null) {
                return PermitIssueResult.failed(
                        CODE_ADMISSION_CONTEXT_MISSING, "锁定重评未通过且缺少失败原因");
            }
            return PermitIssueResult.failed(failed.code(), failed.messageZh());
        }

        // 5) 行情新鲜期硬约束：freshUntil <= issuedAt 不签发；expiresAt 不超过 freshUntil
        PriceInfo priceInfo = replayContext.resolvedPrice();
        if (priceInfo == null || priceInfo.close() == null || priceInfo.close().signum() <= 0) {
            return PermitIssueResult.failed("PRICE_MISSING", "缺少行情标的最新收盘价");
        }
        Instant issuedAt = Instant.now(clock);
        Instant freshUntil = priceInfo.freshUntil();
        if (freshUntil == null || !freshUntil.isAfter(issuedAt)) {
            return PermitIssueResult.failed(
                    CODE_PRICE_STALE, "最新收盘价已过期（超过 max(3×交易周期, 5 分钟)）");
        }
        Instant expiresAt = issuedAt.plusSeconds(PERMIT_TTL_SECONDS);
        if (freshUntil.isBefore(expiresAt)) {
            expiresAt = freshUntil;
        }

        if (reEvaluated.riskSnapshot() == null) {
            return PermitIssueResult.failed(
                    CODE_ADMISSION_CONTEXT_MISSING, "准入上下文缺失（缺少风控快照）");
        }

        BigDecimal bucketUsedMargin = admissionService.bucketUsedMarginLocked(
                loaded.lockedInputs(), loaded.lockedBucketRow(), orderId);
        Instant ordersDayStart = ordersDayStart(issuedAt);
        long ordersToday = loaded.task().getAccountId() == null
                ? 0L
                : orderRepository.countByAccountIdAndCreatedAtAfter(
                        loaded.task().getAccountId(), ordersDayStart);

        String token = UUID.randomUUID().toString().replace("-", "").toUpperCase(Locale.ROOT);
        List<OrderSubmitIntent> taskIntents = loaded.lockedIntents().stream()
                .filter(row -> Objects.equals(taskId, row.getTradeTaskId()))
                .toList();
        Map<String, Object> gate = buildGate(new GateInput(
                taskId,
                loaded.task(),
                intent,
                loaded.account(),
                loaded.connection(),
                loaded.subscription(),
                loaded.strategy(),
                loaded.riskState(),
                loaded.riskLimits(),
                loaded.riskLimitItems(),
                loaded.effectiveAllocation(),
                loaded.fallbackBucket(),
                loaded.positionAllocation(),
                loaded.positionConfig(),
                bucketUsedMargin,
                loaded.executionModeResolution(),
                priceInfo,
                loaded.positions(),
                loaded.lockedIntents(),
                taskIntents,
                ordersToday,
                ordersDayStart,
                exchangeSegment(reEvaluated.riskSnapshot()),
                issuedAt,
                expiresAt));
        String gateJson = jsonMapper.writeValueAsString(gate);

        intent.setAdmissionToken(token);
        intent.setAdmissionIssuedAt(issuedAt);
        intent.setAdmissionExpiresAt(expiresAt);
        intent.setAdmissionSnapshot(gateJson);
        intent.setAdmissionConsumedAt(null);
        intent.setAdmissionRevokedAt(null);
        intent.setAdmissionRevokedReason(null);
        intent.setUpdatedAt(issuedAt);
        intentRepository.save(intent);
        return PermitIssueResult.success(token, expiresAt, gateJson);
    }

    /**
     * 消费短期授权：在固定锁序下重算 gate v3 并逐段精确比较，全部一致才把意图
     * PENDING→SENDING（send_attempts+1、last_submitted_at、admission_consumed_at）。
     *
     * <p>先无锁解析并取得全部规范桶事务级咨询门（全序去重，门持有至 commit/rollback），门后
     * 清除一级缓存并复核键集合；固定锁序：trade_tasks FOR SHARE → 本意图 + occupancy/bucket/
     * task/挂单候选意图单条 {@code FOR UPDATE ... ORDER BY id} → accounts → exchange_connections →
     * strategy_subscriptions → strategies → risk_states → risk_limits（含明细）→
     * strategy_allocations 门内普通读取（不再 FOR SHARE）→ position_allocations → execution_modes →
     * positions FOR SHARE（账户×标的正数量交易持仓 与 按资金桶持仓合并一条按 id 排序语句）。
     * 本方法不修改 orders、不发起任何交易所 HTTP 请求。
     */
    public PermitConsumeResult consume(Long orderId, String token) {
        entityManager.createNativeQuery(LOCK_TIMEOUT_SQL).executeUpdate();
        if (orderId == null) {
            return PermitConsumeResult.failed(CODE_INTENT_MISSING, "真实执行提交意图不存在");
        }
        List<Object[]> identities = intentRepository.findConsumeIdentityByOrderIdUnlocked(orderId);
        if (identities.isEmpty()) {
            return PermitConsumeResult.failed(CODE_INTENT_MISSING, "真实执行提交意图不存在");
        }
        Object[] identity = identities.get(0);
        Long intentId = asLong(identity.length > 0 ? identity[0] : null);
        Long taskId = asLong(identity.length > 1 ? identity[1] : null);
        String instId = identity.length > 2 && identity[2] != null
                ? String.valueOf(identity[2])
                : null;
        Long identityAllocationId = asLong(identity.length > 3 ? identity[3] : null);
        if (intentId == null) {
            return PermitConsumeResult.failed(CODE_INTENT_MISSING, "真实执行提交意图不存在");
        }
        if (taskId == null) {
            return PermitConsumeResult.failed("TASK_CHANGED", "真实执行提交意图缺少交易归属");
        }

        // F-34：先无锁解析全部规范桶键并在任何业务行锁之前取门。
        List<ExecutionBucketGate.BucketKey> gateKeys;
        try {
            ExecutionBucketKeyResolver.TaskScope taskScope = keyResolver.findTaskScope(taskId)
                    .orElseThrow(() -> new ExecutionBucketKeyResolver.KeyResolutionException(
                            "TASK_CHANGED", "交易不存在或已删除"));
            ExecutionBucketKeyResolver.OrderScope orderScope = keyResolver.findOrderScope(orderId)
                    .orElseThrow(() -> new ExecutionBucketKeyResolver.KeyResolutionException(
                            CODE_INTENT_MISSING, "真实执行订单不存在"));
            gateKeys = keyResolver.resolveKeys(
                    taskScope,
                    explicitAllocationIds(
                            orderScope.allocationId(), taskScope.allocationId(), identityAllocationId),
                    "ALLOCATION_CHANGED",
                    null);
        } catch (ExecutionBucketKeyResolver.KeyResolutionException ex) {
            return PermitConsumeResult.failed(ex.code(), ex.messageZh());
        }
        bucketGate.lockAll(gateKeys);
        entityManager.clear();
        List<Object[]> freshIdentities = intentRepository.findConsumeIdentityByOrderIdUnlocked(orderId);
        if (freshIdentities.isEmpty()) {
            return PermitConsumeResult.failed(CODE_INTENT_MISSING, "真实执行提交意图不存在");
        }
        Object[] freshIdentity = freshIdentities.get(0);
        Long freshIntentId = asLong(freshIdentity.length > 0 ? freshIdentity[0] : null);
        Long freshTaskId = asLong(freshIdentity.length > 1 ? freshIdentity[1] : null);
        String freshInstId = freshIdentity.length > 2 && freshIdentity[2] != null
                ? String.valueOf(freshIdentity[2])
                : null;
        Long freshIdentityAllocationId = asLong(freshIdentity.length > 3 ? freshIdentity[3] : null);
        if (!Objects.equals(intentId, freshIntentId)) {
            return PermitConsumeResult.failed(
                    CODE_INTENT_MISSING, "真实执行提交意图在取门后发生变化");
        }
        if (!Objects.equals(taskId, freshTaskId)) {
            return PermitConsumeResult.failed(
                    "TASK_CHANGED", "真实执行提交意图归属在取门后发生变化");
        }
        if (!Objects.equals(instId, freshInstId)) {
            return PermitConsumeResult.failed(
                    "TASK_CHANGED", "真实执行提交意图合约在取门后发生变化");
        }
        List<ExecutionBucketGate.BucketKey> verifiedKeys;
        try {
            ExecutionBucketKeyResolver.TaskScope freshTaskScope = keyResolver.findTaskScope(taskId)
                    .orElseThrow(() -> new ExecutionBucketKeyResolver.KeyResolutionException(
                            "TASK_CHANGED", "交易不存在或已删除"));
            ExecutionBucketKeyResolver.OrderScope freshOrderScope = keyResolver.findOrderScope(orderId)
                    .orElseThrow(() -> new ExecutionBucketKeyResolver.KeyResolutionException(
                            CODE_INTENT_MISSING, "真实执行订单不存在"));
            verifiedKeys = keyResolver.resolveKeys(
                    freshTaskScope,
                    explicitAllocationIds(
                            freshOrderScope.allocationId(),
                            freshTaskScope.allocationId(),
                            freshIdentityAllocationId),
                    "ALLOCATION_CHANGED",
                    null);
        } catch (ExecutionBucketKeyResolver.KeyResolutionException ex) {
            return PermitConsumeResult.failed(ex.code(), ex.messageZh());
        }
        if (!new TreeSet<>(gateKeys).containsAll(verifiedKeys)) {
            return PermitConsumeResult.failed(
                    "ALLOCATION_CHANGED", "资金桶归属在取门后发生变化");
        }

        RealExecutionLockedInputsLoader.IntentLockResult lock;
        try {
            lock = lockedLoader.lockIntentRows(new RealExecutionLockedInputsLoader.LoadSpec(
                    RealExecutionLockedInputsLoader.Mode.CONSUME,
                    taskId,
                    intentId,
                    null,
                    null,
                    freshInstId,
                    java.util.Set.of(),
                    "ALLOCATION_CHANGED"));
        } catch (RealExecutionLockedInputsLoader.AdmissionLoadException ex) {
            return PermitConsumeResult.failed(ex.code(), ex.messageZh());
        }
        OrderSubmitIntent intent = lock.intent();
        if (intent == null) {
            return PermitConsumeResult.failed(CODE_INTENT_MISSING, "真实执行提交意图不存在");
        }

        // 锁后只做不依赖时间的结构校验（令牌/撤销/消费/状态），保持既有拒绝码优先级；
        // 过期判定必须等所有门禁行锁取完之后用最新时钟执行（F-36）。
        PermitConsumeResult structuralFailure = validatePermitStructure(intent, token);
        if (structuralFailure != null) {
            return structuralFailure;
        }

        // 加锁后复核候选集合未变
        try {
            lockedLoader.verifyOccupancyUnchanged(lock);
            lockedLoader.verifyBucketIntentIdsUnchanged(lock, lock.bucketHintRow());
        } catch (RealExecutionLockedInputsLoader.AdmissionLoadException ex) {
            return PermitConsumeResult.failed(ex.code(), ex.messageZh());
        }

        Long actualAllocationId = intent.getAllocationId() != null
                ? intent.getAllocationId()
                : lock.task().getAllocationId();
        if (!Objects.equals(actualAllocationId, lock.effectiveAllocationId())) {
            return PermitConsumeResult.failed(
                    "BUCKET_BUDGET_EXCEEDED", "资金桶在加锁期间发生变化");
        }

        RealExecutionLockedInputsLoader.LoadedInputs loaded;
        try {
            loaded = lockedLoader.loadRemainingRows(lock, "ALLOCATION_CHANGED");
            lockedLoader.verifyBucketIntentIdsUnchanged(lock, loaded.lockedBucketRow());
        } catch (RealExecutionLockedInputsLoader.AdmissionLoadException ex) {
            return PermitConsumeResult.failed(ex.code(), ex.messageZh());
        }

        // F-36：所有门禁行锁（accounts→...→execution_modes→positions）取完后才取最新时钟并做
        // 令牌/过期校验；后续行情新鲜度、ordersDayStart、claim 全部使用同一 now。
        Instant now = Instant.now(clock);
        PermitConsumeResult permitFailure = validatePermit(intent, token, now);
        if (permitFailure != null) {
            return permitFailure;
        }

        // 解析签发时落库的 gate v3 快照
        if (intent.getAdmissionSnapshot() == null || intent.getAdmissionSnapshot().isBlank()) {
            return PermitConsumeResult.failed(CODE_PERMIT_INVALID, "短期授权快照缺失");
        }
        JsonNode stored;
        try {
            stored = jsonMapper.readTree(intent.getAdmissionSnapshot());
        } catch (RuntimeException ex) {
            return PermitConsumeResult.failed(CODE_PERMIT_INVALID, "短期授权快照不可解析");
        }
        JsonNode versionNode = stored == null || !stored.isObject() ? null : stored.get("version");
        if (versionNode == null || !versionNode.isNumber() || versionNode.asInt() != GATE_VERSION) {
            return PermitConsumeResult.failed(CODE_PERMIT_INVALID, "短期授权快照版本不受支持");
        }
        for (String segment : GATE_SEGMENTS) {
            if (!stored.has(segment)) {
                return PermitConsumeResult.failed(
                        CODE_PERMIT_INVALID, "短期授权快照缺少分段：" + segment);
            }
        }

        // 实时最新 K 线与行情新鲜期（OPEN/CLOSE 都要求行情仍新鲜；CLOSE 不要求 K 线相同）
        Candle price = latestCandle(loaded.task());
        PriceInfo livePrice = PriceInfo.of(price, loaded.task().getBarInterval());
        if (livePrice == null || livePrice.stale(now)) {
            return PermitConsumeResult.failed(
                    CODE_PRICE_STALE, "最新收盘价已过期（超过 max(3×交易周期, 5 分钟)）");
        }

        List<OrderSubmitIntent> taskIntents = loaded.lockedIntents().stream()
                .filter(row -> Objects.equals(taskId, row.getTradeTaskId()))
                .toList();
        BigDecimal liveBucketUsedMargin = admissionService.bucketUsedMarginLocked(
                loaded.lockedInputs(), loaded.lockedBucketRow(), intent.getOrderId());
        Instant ordersDayStart = ordersDayStart(now);
        long ordersToday = loaded.task().getAccountId() == null
                ? 0L
                : orderRepository.countByAccountIdAndCreatedAtAfter(
                        loaded.task().getAccountId(), ordersDayStart);

        Map<String, Object> liveGateMap = buildGate(new GateInput(
                taskId,
                loaded.task(),
                intent,
                loaded.account(),
                loaded.connection(),
                loaded.subscription(),
                loaded.strategy(),
                loaded.riskState(),
                loaded.riskLimits(),
                loaded.riskLimitItems(),
                loaded.effectiveAllocation(),
                loaded.fallbackBucket(),
                loaded.positionAllocation(),
                loaded.positionConfig(),
                liveBucketUsedMargin,
                loaded.executionModeResolution(),
                livePrice,
                loaded.positions(),
                loaded.lockedIntents(),
                taskIntents,
                ordersToday,
                ordersDayStart,
                stored.get("exchange"),
                intent.getAdmissionIssuedAt(),
                intent.getAdmissionExpiresAt()));
        JsonNode live;
        try {
            live = jsonMapper.valueToTree(liveGateMap);
        } catch (RuntimeException ex) {
            return PermitConsumeResult.failed(CODE_PERMIT_INVALID, "门禁快照生成失败");
        }

        PermitConsumeResult mismatch = compareGate(live, stored, intent);
        if (mismatch != null) {
            return mismatch;
        }

        // 4) 全部一致：不可逆 CAS（意图行已 FOR UPDATE 锁定并校验）
        int updated = intentRepository.claimPermitForSending(intentId, now);
        if (updated != 1) {
            OrderSubmitIntent after = intentRepository.findById(intentId).orElse(null);
            if (after != null && after.getAdmissionConsumedAt() != null) {
                return PermitConsumeResult.failed(CODE_PERMIT_CONSUMED, "短期授权已消费");
            }
            if (after != null && after.getAdmissionRevokedAt() != null) {
                return PermitConsumeResult.failed(CODE_PERMIT_REVOKED, "短期授权已被撤销");
            }
            return PermitConsumeResult.failed(CODE_PERMIT_INVALID, "授权消费条件更新未命中");
        }
        return PermitConsumeResult.success();
    }

    /** 不依赖时钟的令牌/状态结构校验（锁前最小检查与锁后完整校验共用）。 */
    private PermitConsumeResult validatePermitStructure(
            OrderSubmitIntent intent, String token) {
        String storedToken = intent.getAdmissionToken();
        if (token == null || token.isBlank()
                || storedToken == null || storedToken.isBlank()
                || !MessageDigest.isEqual(
                        storedToken.getBytes(StandardCharsets.UTF_8),
                        token.getBytes(StandardCharsets.UTF_8))) {
            return PermitConsumeResult.failed(CODE_PERMIT_INVALID, "短期授权令牌缺失或不匹配");
        }
        if (intent.getAdmissionRevokedAt() != null) {
            String reason = intent.getAdmissionRevokedReason();
            return PermitConsumeResult.failed(
                    CODE_PERMIT_REVOKED,
                    reason == null || reason.isBlank()
                            ? "短期授权已被撤销"
                            : "短期授权已被撤销（" + reason + "）");
        }
        if (intent.getAdmissionConsumedAt() != null) {
            return PermitConsumeResult.failed(CODE_PERMIT_CONSUMED, "短期授权已消费");
        }
        if (!OrderSubmitIntent.STATE_PENDING.equals(intent.getState())) {
            return PermitConsumeResult.failed(
                    CODE_PERMIT_INVALID,
                    "真实执行提交意图状态不是 PENDING（当前 " + intent.getState() + "）");
        }
        return null;
    }

    private PermitConsumeResult validatePermit(
            OrderSubmitIntent intent, String token, Instant now) {
        PermitConsumeResult structural = validatePermitStructure(intent, token);
        if (structural != null) {
            return structural;
        }
        if (intent.getAdmissionExpiresAt() == null) {
            return PermitConsumeResult.failed(CODE_PERMIT_INVALID, "短期授权缺少过期时间");
        }
        if (!intent.getAdmissionExpiresAt().isAfter(now)) {
            return PermitConsumeResult.failed(CODE_PERMIT_EXPIRED, "短期授权已过期");
        }
        return null;
    }

    private PermitConsumeResult compareGate(
            JsonNode live, JsonNode stored, OrderSubmitIntent intent) {
        if (isClose(intent)) {
            // CLOSE 为减仓路径：与准入「平仓只减仓不受限」一致，只比较影响订单可执行性的
            // task/account/connection/localPositions；行情新鲜度已在上面按实时最新 K 线校验，
            // 但不再要求 K 线与签发时相同（新 K 线到达不误拒减仓）。跳过订阅、策略、风控状态/限额、
            // 分仓配置、资金桶预算、本交易其它意图、当日订单数、执行模式与 D3 occupancy。
            if (!sameIgnoringFields(
                    live.get("task"), stored.get("task"), CLOSE_IGNORED_TASK_FIELDS)) {
                return taskMismatch(live.get("task"), stored.get("task"), intent);
            }
            if (!same(live.get("account"), stored.get("account"))) {
                return PermitConsumeResult.failed("ACCOUNT_FROZEN", "账户状态在授权签发后发生变化");
            }
            if (!same(live.get("connection"), stored.get("connection"))) {
                return PermitConsumeResult.failed("ROUTE_INVALID", "执行连接在授权签发后发生变化");
            }
            if (!same(live.get("localPositions"), stored.get("localPositions"))) {
                return PermitConsumeResult.failed(
                        "LOCAL_POSITION_CHANGED", "本交易本地持仓在授权签发后发生变化");
            }
            return null;
        }
        if (!same(live.get("task"), stored.get("task"))) {
            return taskMismatch(live.get("task"), stored.get("task"), intent);
        }
        if (!same(live.get("account"), stored.get("account"))) {
            return PermitConsumeResult.failed("ACCOUNT_FROZEN", "账户状态在授权签发后发生变化");
        }
        if (!same(live.get("connection"), stored.get("connection"))) {
            return PermitConsumeResult.failed("ROUTE_INVALID", "执行连接在授权签发后发生变化");
        }
        if (!same(live.get("subscription"), stored.get("subscription"))) {
            return PermitConsumeResult.failed(
                    "SUBSCRIPTION_MISMATCH", "订阅状态或执行配置在授权签发后发生变化");
        }
        if (!same(live.get("strategy"), stored.get("strategy"))) {
            return PermitConsumeResult.failed("STRATEGY_MISMATCH", "策略状态在授权签发后发生变化");
        }
        if (!same(live.get("riskState"), stored.get("riskState"))) {
            return riskStateMismatch(live.get("riskState"), stored.get("riskState"));
        }
        if (!same(live.get("riskLimits"), stored.get("riskLimits"))) {
            return PermitConsumeResult.failed(
                    "RISK_LIMIT_CHANGED", "适用风险限额在授权签发后发生变化");
        }
        // positionAllocation 只比较生效配置 effective；rowId/updatedAtMicros 仅作信息字段，
        // 避免 30 秒窗口内重新保存相同配置或用默认值建行造成误拒。
        if (!same(
                field(live.get("positionAllocation"), "effective"),
                field(stored.get("positionAllocation"), "effective"))) {
            return PermitConsumeResult.failed(
                    CODE_POSITION_ALLOCATION_CHANGED, "分仓配置在授权签发后发生变化");
        }
        if (!same(live.get("allocation"), stored.get("allocation"))) {
            return PermitConsumeResult.failed(
                    "ALLOCATION_CHANGED", "资金桶配置在授权签发后发生变化");
        }
        PermitConsumeResult bucketFailure = bucketMismatch(
                live.get("bucket"), stored.get("bucket"), intent);
        if (bucketFailure != null) {
            return bucketFailure;
        }
        if (!same(live.get("executionMode"), stored.get("executionMode"))) {
            return PermitConsumeResult.failed(
                    "EXECUTION_MODE_CHANGED", "执行模式配置在授权签发后发生变化");
        }
        if (!same(live.get("price"), stored.get("price"))) {
            return PermitConsumeResult.failed("PRICE_CHANGED", "行情标的最新收盘价在授权签发后发生变化");
        }
        if (!same(live.get("localPositions"), stored.get("localPositions"))) {
            return PermitConsumeResult.failed(
                    "LOCAL_POSITION_CHANGED", "本交易本地持仓在授权签发后发生变化");
        }
        // OPEN 只关心本交易其它待核对意图（SENDING/UNKNOWN/BOOKING_HELD/MANUAL_REVIEW）；签发时必为空，
        // 实时集合非空且与签发时不一致即返回既有准入码 UNKNOWN_ORDER_PENDING。
        JsonNode liveUnknownPending = live.get("unknownPendingIntents");
        boolean liveUnknownPendingNonEmpty = liveUnknownPending != null
                && liveUnknownPending.isArray()
                && liveUnknownPending.size() > 0;
        if (liveUnknownPendingNonEmpty
                && !same(liveUnknownPending, stored.get("unknownPendingIntents"))) {
            return PermitConsumeResult.failed(
                    "UNKNOWN_ORDER_PENDING",
                    "本交易存在待核对（SENDING/UNKNOWN/BOOKING_HELD/MANUAL_REVIEW）的真实执行意图");
        }
        PermitConsumeResult ordersFailure = ordersTodayMismatch(
                live.get("ordersToday"), stored.get("ordersToday"));
        if (ordersFailure != null) {
            return ordersFailure;
        }
        if (!same(live.get("occupancy"), stored.get("occupancy"))) {
            return PermitConsumeResult.failed(
                    "D3_TRADE_OCCUPIED", "同合约其它交易的持仓或非终态意图在授权签发后发生变化");
        }
        // exchange 段只由 Python 做容忍比较；Java consume 不重建、不比较
        return null;
    }

    private PermitConsumeResult ordersTodayMismatch(JsonNode live, JsonNode stored) {
        Long liveDay = longField(live, "dayStartMicros");
        Long storedDay = longField(stored, "dayStartMicros");
        Long liveCount = longField(live, "count");
        Long storedCount = longField(stored, "count");
        if (liveDay == null || storedDay == null || liveCount == null || storedCount == null) {
            return PermitConsumeResult.failed(CODE_PERMIT_INVALID, "短期授权快照 ordersToday 不可解析");
        }
        if (!liveDay.equals(storedDay)) {
            // 跨 UTC 日不比较当日订单数
            return null;
        }
        if (liveCount > storedCount) {
            return PermitConsumeResult.failed(
                    CODE_ORDERS_PER_DAY_CHANGED,
                    "当日订单数在授权签发后增加（" + storedCount + " → " + liveCount + "）");
        }
        return null;
    }

    private PermitConsumeResult taskMismatch(
            JsonNode liveTask, JsonNode storedTask, OrderSubmitIntent intent) {
        boolean archivedChanged = !same(
                field(liveTask, "archived"), field(storedTask, "archived"));
        JsonNode liveArchived = field(liveTask, "archived");
        if (archivedChanged && liveArchived != null && liveArchived.asBoolean(false)) {
            return PermitConsumeResult.failed("TASK_ARCHIVED", "交易已归档");
        }
        boolean enabledChanged = !same(
                field(liveTask, "enabled"), field(storedTask, "enabled"));
        if (!isClose(intent) && enabledChanged) {
            JsonNode liveEnabled = field(liveTask, "enabled");
            if (liveEnabled != null && !liveEnabled.asBoolean(true)) {
                return PermitConsumeResult.failed("TASK_DISABLED", "交易已停用或暂停");
            }
            return PermitConsumeResult.failed("TASK_DISABLED", "交易开启状态在授权签发后发生变化");
        }
        return PermitConsumeResult.failed("TASK_CHANGED", "交易配置在授权签发后发生变化");
    }

    private PermitConsumeResult riskStateMismatch(JsonNode liveState, JsonNode storedState) {
        if (liveState != null && !liveState.isNull()) {
            JsonNode liveKill = field(liveState, "killTriggeredAtMicros");
            if (liveKill != null && !liveKill.isNull()
                    && !same(liveKill, field(storedState, "killTriggeredAtMicros"))) {
                return PermitConsumeResult.failed("RISK_KILL_SWITCH", "账户已触发熔断");
            }
            JsonNode liveCooldown = field(liveState, "cooldownUntilMicros");
            if (liveCooldown != null && !liveCooldown.isNull()
                    && !same(liveCooldown, field(storedState, "cooldownUntilMicros"))) {
                return PermitConsumeResult.failed("RISK_COOLDOWN", "账户处于冷静期");
            }
        }
        return PermitConsumeResult.failed("RISK_STATE_CHANGED", "风控状态在授权签发后发生变化");
    }

    private PermitConsumeResult bucketMismatch(
            JsonNode liveBucket, JsonNode storedBucket, OrderSubmitIntent intent) {
        boolean liveNull = liveBucket == null || liveBucket.isNull();
        boolean storedNull = storedBucket == null || storedBucket.isNull();
        if (liveNull || storedNull) {
            if (liveNull && storedNull) {
                return null;
            }
            return PermitConsumeResult.failed("ALLOCATION_CHANGED", "资金桶在授权签发后发生变化");
        }
        if (!same(field(liveBucket, "allocationId"), field(storedBucket, "allocationId"))
                || !same(field(liveBucket, "allocatedAmount"), field(storedBucket, "allocatedAmount"))
                || !same(field(liveBucket, "status"), field(storedBucket, "status"))) {
            return PermitConsumeResult.failed("ALLOCATION_CHANGED", "资金桶元数据在授权签发后发生变化");
        }
        BigDecimal allocated = parseDecimal(field(liveBucket, "allocatedAmount"));
        BigDecimal used = parseDecimal(field(liveBucket, "usedMargin"));
        BigDecimal estMargin = intent.getEstMargin();
        if (allocated == null || used == null || estMargin == null) {
            return PermitConsumeResult.failed("BUCKET_BUDGET_EXCEEDED", "资金桶预算数据不可用");
        }
        if (used.add(estMargin).compareTo(allocated) > 0) {
            return PermitConsumeResult.failed(
                    "BUCKET_BUDGET_EXCEEDED",
                    "资金桶预算不足：已占用 " + plain(used) + " + 本次 " + plain(estMargin)
                            + " > 桶金额 " + plain(allocated));
        }
        return null;
    }

    // ------------------------------------------------------------------
    // 锁辅助

    private List<Long> pendingOrderIntentIds(AdmissionEvalContext context, String instId) {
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

    /** 与准入 resolvePrice 相同的行情口径：优先任务周期，缺失时回退全周期最新 K 线。 */
    private Candle latestCandle(TradeTask task) {
        if (task == null || task.getInstrumentId() == null || task.getInstrumentId().isBlank()) {
            return null;
        }
        Candle candle = null;
        if (task.getBarInterval() != null && !task.getBarInterval().isBlank()) {
            candle = candleRepository
                    .findFirstByInstrumentIdAndBarIntervalOrderByOpenTimeDesc(
                            task.getInstrumentId(), task.getBarInterval())
                    .orElse(null);
        }
        if (candle == null) {
            candle = candleRepository
                    .findLatestCloseByInstrumentIdAndBarIntervalIn(task.getInstrumentId())
                    .orElse(null);
        }
        return candle;
    }

    /** F-34：按当前资金桶口径确定桶内至候选 OPEN 意图 id（日志/集合比较用）。 */
    private List<Long> openBudgetIntentIds(
            StrategyAllocation bucketRow, Long explicitFallbackId, Long excludeIntentId) {
        if (bucketRow != null) {
            return intentRepository.findOpenBudgetIntentIds(
                    bucketRow.getId(), bucketRow.getAccountId(),
                    bucketRow.getStrategyId(), excludeIntentId);
        }
        if (explicitFallbackId != null) {
            return intentRepository.findOpenBudgetIntentIds(
                    explicitFallbackId, null, null, excludeIntentId);
        }
        return List.of();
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

    private static Instant ordersDayStart(Instant now) {
        return LocalDate.ofInstant(now, ZoneOffset.UTC)
                .atStartOfDay()
                .toInstant(ZoneOffset.UTC);
    }


    private static java.util.List<Long> explicitAllocationIds(Long... ids) {
        java.util.List<Long> result = new ArrayList<>();
        if (ids != null) {
            for (Long id : ids) {
                if (id != null) {
                    result.add(id);
                }
            }
        }
        return result;
    }

    // ------------------------------------------------------------------
    // gate v3 构建

    private record GateInput(
            Long taskId,
            TradeTask task,
            OrderSubmitIntent intent,
            Account account,
            Connection connection,
            StrategySubscription subscription,
            Strategy strategy,
            RiskState riskState,
            List<RiskLimit> riskLimits,
            Map<Long, List<RiskLimitItem>> riskLimitItems,
            StrategyAllocation allocation,
            StrategyAllocation fallbackBucket,
            PositionAllocation positionAllocation,
            AllocationConfig positionConfig,
            BigDecimal bucketUsedMargin,
            ExecutionModeResolution executionModeResolution,
            PriceInfo price,
            List<Position> positions,
            List<OrderSubmitIntent> occupancyIntents,
            List<OrderSubmitIntent> taskIntents,
            long ordersToday,
            Instant ordersDayStart,
            Object exchangeSegment,
            Instant issuedAt,
            Instant expiresAt) {
    }

    private Map<String, Object> buildGate(GateInput in) {
        TradeTask task = in.task();
        OrderSubmitIntent intent = in.intent();
        Long taskId = in.taskId();
        Map<String, Object> gate = new LinkedHashMap<>();
        gate.put("version", GATE_VERSION);
        gate.put("taskId", taskId);
        gate.put("userId", task.getUserId());
        gate.put("accountId", task.getAccountId());
        gate.put("connectionId", task.getExecutionConnectionId());
        gate.put("subscriptionId", task.getSubscriptionId());
        gate.put("strategyId", task.getStrategyId());
        gate.put("allocationId", task.getAllocationId());
        gate.put("instrumentId", task.getInstrumentId());
        gate.put("interval", task.getBarInterval());
        gate.put("amount", decimal(task.getAmount()));
        gate.put("issuedAtMicros", micros(in.issuedAt()));
        gate.put("expiresAtMicros", micros(in.expiresAt()));

        Map<String, Object> taskMap = new LinkedHashMap<>();
        taskMap.put("id", taskId);
        taskMap.put("userId", task.getUserId());
        taskMap.put("accountId", task.getAccountId());
        taskMap.put("strategyId", task.getStrategyId());
        taskMap.put("subscriptionId", task.getSubscriptionId());
        taskMap.put("instrumentId", task.getInstrumentId());
        taskMap.put("interval", task.getBarInterval());
        taskMap.put("amount", decimal(task.getAmount()));
        taskMap.put("executionMode", task.getExecutionMode());
        taskMap.put("enabled", task.isEnabled());
        taskMap.put("suspendedReason", task.getSuspendedReason());
        taskMap.put("archived", task.isArchived());
        taskMap.put("executionChannel", task.getExecutionChannel());
        taskMap.put("executionConnectionId", task.getExecutionConnectionId());
        taskMap.put("allocationId", task.getAllocationId());
        taskMap.put("origin", task.getOrigin());
        taskMap.put("sharedBucket", task.isSharedBucket());
        taskMap.put("riskPct", decimal(task.getRiskPct()));
        taskMap.put("maxNotionalPerOrder", decimal(task.getMaxNotionalPerOrder()));
        taskMap.put("maxAutoOrdersPerDay", task.getMaxAutoOrdersPerDay());
        gate.put("task", taskMap);

        Account account = in.account();
        if (account == null) {
            gate.put("account", null);
        } else {
            Map<String, Object> accountMap = new LinkedHashMap<>();
            accountMap.put("id", account.getId());
            accountMap.put("status", account.getStatus());
            accountMap.put("mode", account.getMode());
            accountMap.put("assetClass", account.getAssetClass());
            gate.put("account", accountMap);
        }

        Connection connection = in.connection();
        if (connection == null) {
            gate.put("connection", null);
        } else {
            Map<String, Object> connectionMap = new LinkedHashMap<>();
            connectionMap.put("id", connection.getId());
            connectionMap.put("userId", connection.getUserId());
            connectionMap.put("accountId", connection.getAccountId());
            connectionMap.put("venue", connection.getVenue());
            connectionMap.put("network", connection.getNetwork());
            connectionMap.put("status", connection.getStatus());
            connectionMap.put("statusReason", connection.getStatusReason());
            connectionMap.put("lastVerifiedAtMicros", micros(connection.getLastVerifiedAt()));
            gate.put("connection", connectionMap);
        }

        StrategySubscription subscription = in.subscription();
        if (subscription == null) {
            gate.put("subscription", null);
        } else {
            Map<String, Object> subscriptionMap = new LinkedHashMap<>();
            subscriptionMap.put("id", subscription.getId());
            subscriptionMap.put("status", subscription.getStatus());
            subscriptionMap.put("executionJson", subscription.getExecutionJson());
            gate.put("subscription", subscriptionMap);
        }

        Strategy strategy = in.strategy();
        if (strategy == null) {
            gate.put("strategy", null);
        } else {
            Map<String, Object> strategyMap = new LinkedHashMap<>();
            strategyMap.put("id", strategy.getId());
            strategyMap.put("userId", strategy.getUserId());
            strategyMap.put("status", strategy.getStatus());
            strategyMap.put("assetClass", strategy.getAssetClass());
            gate.put("strategy", strategyMap);
        }

        RiskState riskState = in.riskState();
        if (riskState == null) {
            gate.put("riskState", null);
        } else {
            Map<String, Object> stateMap = new LinkedHashMap<>();
            stateMap.put("killTriggeredAtMicros", micros(riskState.getKillTriggeredAt()));
            stateMap.put("cooldownUntilMicros", micros(riskState.getCooldownUntil()));
            gate.put("riskState", stateMap);
        }

        List<Map<String, Object>> limits = new ArrayList<>();
        List<RiskLimit> sortedLimits = in.riskLimits() == null
                ? List.of()
                : in.riskLimits().stream()
                        .filter(Objects::nonNull)
                        .sorted(Comparator.comparing(
                                RiskLimit::getId, Comparator.nullsFirst(Comparator.naturalOrder())))
                        .toList();
        for (RiskLimit limit : sortedLimits) {
            Map<String, Object> limitMap = new LinkedHashMap<>();
            limitMap.put("scope", limit.getScope());
            limitMap.put("ownerId", limit.getOwnerId());
            Map<String, Object> values = new LinkedHashMap<>();
            List<RiskLimitItem> items = in.riskLimitItems() == null
                    ? List.of()
                    : in.riskLimitItems().getOrDefault(limit.getId(), List.of());
            List<RiskLimitItem> sortedItems = items.stream()
                    .filter(Objects::nonNull)
                    .sorted(Comparator.comparing(
                            RiskLimitItem::getLimitKey,
                            Comparator.nullsFirst(Comparator.naturalOrder())))
                    .toList();
            for (RiskLimitItem item : sortedItems) {
                Map<String, Object> valueMap = new LinkedHashMap<>();
                valueMap.put("lowValue", decimal(item.getLowValue()));
                valueMap.put("mediumValue", decimal(item.getMediumValue()));
                valueMap.put("highValue", decimal(item.getHighValue()));
                valueMap.put("action", item.getAction());
                values.put(item.getLimitKey(), valueMap);
            }
            limitMap.put("values", values);
            limits.add(limitMap);
        }
        gate.put("riskLimits", limits);

        // F-30：账户级分仓配置（positionAllocation.effective 与风险评估器使用同一 AllocationConfig）
        Map<String, Object> positionAllocationMap = new LinkedHashMap<>();
        PositionAllocation positionAllocation = in.positionAllocation();
        AllocationConfig positionConfig = in.positionConfig() == null
                ? AllocationConfig.defaults(2, RiskTier.MEDIUM)
                : in.positionConfig();
        positionAllocationMap.put("rowId", positionAllocation == null ? null : positionAllocation.getId());
        positionAllocationMap.put("updatedAtMicros", micros(
                positionAllocation == null ? null : positionAllocation.getUpdatedAt()));
        Map<String, Object> effectiveConfig = new LinkedHashMap<>();
        effectiveConfig.put("corePct", decimal(positionConfig.corePct()));
        effectiveConfig.put("satellitePct", decimal(positionConfig.satellitePct()));
        effectiveConfig.put("reservePct", decimal(positionConfig.reservePct()));
        effectiveConfig.put("leverage", positionConfig.leverage());
        effectiveConfig.put("riskTier", positionConfig.riskTier() == null
                ? null
                : positionConfig.riskTier().name());
        positionAllocationMap.put("effective", effectiveConfig);
        gate.put("positionAllocation", positionAllocationMap);

        StrategyAllocation allocation = in.allocation();
        StrategyAllocation fallbackBucket = in.fallbackBucket();
        StrategyAllocation bucketRow = allocation != null ? allocation : fallbackBucket;
        Long strategyBucketId = bucketRow == null ? null : bucketRow.getId();
        if (allocation == null && fallbackBucket == null) {
            gate.put("allocation", null);
        } else if (allocation != null) {
            Map<String, Object> allocationMap = new LinkedHashMap<>();
            allocationMap.put("id", allocation.getId());
            allocationMap.put("status", allocation.getStatus());
            allocationMap.put("allocatedAmount", decimal(allocation.getAllocatedAmount()));
            allocationMap.put("riskPct", decimal(allocation.getRiskPct()));
            allocationMap.put("maxPositionNotional", decimal(allocation.getMaxPositionNotional()));
            allocationMap.put("strategyBucketId", strategyBucketId);
            Map<String, Object> allocationValues = new LinkedHashMap<>();
            allocationValues.put("publicId", allocation.getPublicId() == null
                    ? null
                    : allocation.getPublicId().toString());
            allocationValues.put("userId", allocation.getUserId());
            allocationValues.put("accountId", allocation.getAccountId());
            allocationValues.put("strategyId", allocation.getStrategyId());
            allocationValues.put("origin", allocation.getOrigin());
            allocationMap.put("values", allocationValues);
            gate.put("allocation", allocationMap);
        } else {
            Map<String, Object> allocationMap = new LinkedHashMap<>();
            allocationMap.put("strategyBucketId", strategyBucketId);
            gate.put("allocation", allocationMap);
        }

        if (bucketRow == null) {
            gate.put("bucket", null);
        } else {
            Map<String, Object> bucketMap = new LinkedHashMap<>();
            bucketMap.put("allocationId", bucketRow.getId());
            bucketMap.put("allocatedAmount", decimal(bucketRow.getAllocatedAmount()));
            bucketMap.put("status", bucketRow.getStatus());
            bucketMap.put("usedMargin", decimal(
                    in.bucketUsedMargin() == null ? BigDecimal.ZERO : in.bucketUsedMargin()));
            gate.put("bucket", bucketMap);
        }

        ExecutionModeResolution executionModeResolution = in.executionModeResolution();
        if (executionModeResolution == null) {
            gate.put("executionMode", null);
        } else {
            Map<String, Object> modeMap = new LinkedHashMap<>();
            Map<String, Object> effective = new LinkedHashMap<>();
            effective.put("scope", executionModeResolution.scope());
            effective.put("mode", executionModeResolution.mode());
            effective.put("maxNotionalPerOrder", executionModeResolution.maxNotionalPerOrder());
            effective.put("maxAutoOrdersPerDay", executionModeResolution.maxAutoOrdersPerDay());
            effective.put("acknowledgedRisk", executionModeResolution.acknowledgedRisk());
            modeMap.put("effective", effective);
            List<Map<String, Object>> chain = new ArrayList<>();
            for (ExecutionModeLayer layer : executionModeResolution.chain()) {
                Map<String, Object> layerMap = new LinkedHashMap<>();
                layerMap.put("scope", layer.scope());
                layerMap.put("present", layer.present());
                if (layer.present()) {
                    layerMap.put("mode", layer.mode());
                    layerMap.put("maxNotionalPerOrder", layer.maxNotionalPerOrder());
                    layerMap.put("maxAutoOrdersPerDay", layer.maxAutoOrdersPerDay());
                    layerMap.put("acknowledgedRisk", layer.acknowledgedRisk());
                }
                chain.add(layerMap);
            }
            modeMap.put("chain", chain);
            gate.put("executionMode", modeMap);
        }

        PriceInfo price = in.price();
        if (price == null) {
            gate.put("price", null);
        } else {
            Map<String, Object> priceMap = new LinkedHashMap<>();
            priceMap.put("instrumentId", price.instrumentId());
            priceMap.put("interval", price.barInterval());
            priceMap.put("openTimeMicros", micros(price.openTime()));
            priceMap.put("close", decimal(price.close()));
            priceMap.put("allowedAgeMillis", price.allowedAgeMillis());
            priceMap.put("freshUntilMicros", micros(price.freshUntil()));
            gate.put("price", priceMap);
        }

        List<Position> sortedPositions = in.positions() == null
                ? List.of()
                : in.positions().stream()
                        .filter(Objects::nonNull)
                        .filter(position -> position.getQuantity() != null
                                && position.getQuantity().signum() > 0)
                        .filter(position -> Objects.equals(task.getAccountId(), position.getAccountId())
                                && Objects.equals(task.getInstrumentId(), position.getInstrumentId()))
                        .sorted(Comparator.comparing(
                                Position::getId, Comparator.nullsFirst(Comparator.naturalOrder())))
                        .toList();
        List<Map<String, Object>> localPositions = new ArrayList<>();
        for (Position position : sortedPositions) {
            if (!Objects.equals(taskId, position.getTradeTaskId())) {
                continue;
            }
            Map<String, Object> row = new LinkedHashMap<>();
            row.put("id", position.getId());
            row.put("direction", normalizeDirection(position.getDirection()));
            row.put("quantity", decimal(position.getQuantity()));
            localPositions.add(row);
        }
        gate.put("localPositions", localPositions);

        List<Map<String, Object>> otherTradePositions = new ArrayList<>();
        for (Position position : sortedPositions) {
            if (position.getTradeTaskId() == null
                    || Objects.equals(taskId, position.getTradeTaskId())) {
                continue;
            }
            Map<String, Object> row = new LinkedHashMap<>();
            row.put("tradeTaskId", position.getTradeTaskId());
            row.put("direction", normalizeDirection(position.getDirection()));
            row.put("quantity", decimal(position.getQuantity()));
            otherTradePositions.add(row);
        }

        List<Map<String, Object>> otherActiveIntents = new ArrayList<>();
        List<OrderSubmitIntent> sortedIntents = in.occupancyIntents() == null
                ? List.of()
                : in.occupancyIntents().stream()
                        .filter(Objects::nonNull)
                        .sorted(Comparator.comparing(
                                OrderSubmitIntent::getId,
                                Comparator.nullsFirst(Comparator.naturalOrder())))
                        .toList();
        String currentInstId = intent == null ? null : intent.getInstId();
        for (OrderSubmitIntent other : sortedIntents) {
            if (TERMINAL_STATES.contains(upper(other.getState()))) {
                continue;
            }
            if (!Objects.equals(task.getAccountId(), other.getAccountId())
                    || !Objects.equals(currentInstId, other.getInstId())) {
                continue;
            }
            if (Objects.equals(taskId, other.getTradeTaskId())) {
                continue;
            }
            Map<String, Object> row = new LinkedHashMap<>();
            row.put("id", other.getId());
            row.put("tradeTaskId", other.getTradeTaskId());
            row.put("state", upper(other.getState()));
            row.put("direction", normalizeDirection(other.getDirection()));
            row.put("positionEffect", upper(other.getPositionEffect()));
            otherActiveIntents.add(row);
        }
        Map<String, Object> occupancy = new LinkedHashMap<>();
        occupancy.put("otherTradePositions", otherTradePositions);
        occupancy.put("otherActiveIntents", otherActiveIntents);
        gate.put("occupancy", occupancy);

        // C.2：本交易其它待核对意图 id（SENDING/UNKNOWN/BOOKING_HELD/MANUAL_REVIEW，按 id 升序；
        // OPEN consume 比较 -> UNKNOWN_ORDER_PENDING）
        List<Long> unknownPending = new ArrayList<>();
        Long currentIntentId = intent == null ? null : intent.getId();
        List<OrderSubmitIntent> sortedTaskIntents = in.taskIntents() == null
                ? List.of()
                : in.taskIntents().stream()
                        .filter(Objects::nonNull)
                        .sorted(Comparator.comparing(
                                OrderSubmitIntent::getId,
                                Comparator.nullsFirst(Comparator.naturalOrder())))
                        .toList();
        for (OrderSubmitIntent other : sortedTaskIntents) {
            if (Objects.equals(currentIntentId, other.getId())) {
                continue;
            }
            if (!UNKNOWN_PENDING_STATES.contains(upper(other.getState()))) {
                continue;
            }
            unknownPending.add(other.getId());
        }
        gate.put("unknownPendingIntents", unknownPending);

        // C.3：当日订单数及 UTC 日起点（OPEN consume 同日比较 -> ORDERS_PER_DAY_CHANGED）
        Map<String, Object> ordersTodayMap = new LinkedHashMap<>();
        ordersTodayMap.put("dayStartMicros", micros(in.ordersDayStart()));
        ordersTodayMap.put("count", in.ordersToday());
        gate.put("ordersToday", ordersTodayMap);

        gate.put("exchange", in.exchangeSegment());
        return gate;
    }

    private static Map<String, Object> exchangeSegment(RealRiskSnapshot risk) {
        Map<String, Object> exchangeMap = new LinkedHashMap<>();
        exchangeMap.put("equity", decimal(risk.equity()));
        exchangeMap.put("available", decimal(risk.available()));
        List<Map<String, Object>> exchangePositions = new ArrayList<>();
        for (RealRiskSnapshot.ExchangePosition position : risk.positions()) {
            Map<String, Object> row = new LinkedHashMap<>();
            row.put("instId", position.instId());
            row.put("posSide", position.posSide());
            row.put("contracts", decimal(position.contracts()));
            row.put("notional", decimal(position.notional()));
            exchangePositions.add(row);
        }
        exchangeMap.put("positions", exchangePositions);
        List<Map<String, Object>> exchangePending = new ArrayList<>();
        for (RealRiskSnapshot.ExchangePendingOrder pending : risk.pendingOrders()) {
            Map<String, Object> row = new LinkedHashMap<>();
            row.put("instId", pending.instId());
            row.put("clOrdId", pending.clOrdId());
            row.put("notional", decimal(pending.notional()));
            exchangePending.add(row);
        }
        exchangeMap.put("pendingOrders", exchangePending);
        return exchangeMap;
    }

    // ------------------------------------------------------------------
    // 比较/解析工具

    private static boolean isClose(OrderSubmitIntent intent) {
        return intent != null
                && intent.getPositionEffect() != null
                && "CLOSE".equalsIgnoreCase(intent.getPositionEffect().trim());
    }

    private static boolean sameIgnoringFields(
            JsonNode left, JsonNode right, Set<String> ignoredFields) {
        boolean leftNull = left == null || left.isNull();
        boolean rightNull = right == null || right.isNull();
        if (leftNull || rightNull) {
            return leftNull && rightNull;
        }
        if (!left.isObject() || !right.isObject()) {
            return same(left, right);
        }
        Map<String, JsonNode> leftFields = new LinkedHashMap<>();
        for (Map.Entry<String, JsonNode> entry : left.properties()) {
            if (!ignoredFields.contains(entry.getKey())) {
                leftFields.put(entry.getKey(), entry.getValue());
            }
        }
        Map<String, JsonNode> rightFields = new LinkedHashMap<>();
        for (Map.Entry<String, JsonNode> entry : right.properties()) {
            if (!ignoredFields.contains(entry.getKey())) {
                rightFields.put(entry.getKey(), entry.getValue());
            }
        }
        if (!leftFields.keySet().equals(rightFields.keySet())) {
            return false;
        }
        for (String key : leftFields.keySet()) {
            if (!same(leftFields.get(key), rightFields.get(key))) {
                return false;
            }
        }
        return true;
    }

    private static boolean same(JsonNode left, JsonNode right) {
        boolean leftNull = left == null || left.isNull();
        boolean rightNull = right == null || right.isNull();
        if (leftNull || rightNull) {
            return leftNull && rightNull;
        }
        if (left.isNumber() && right.isNumber()) {
            return left.decimalValue().compareTo(right.decimalValue()) == 0;
        }
        if (left.isArray() && right.isArray()) {
            if (left.size() != right.size()) {
                return false;
            }
            for (int i = 0; i < left.size(); i++) {
                if (!same(left.get(i), right.get(i))) {
                    return false;
                }
            }
            return true;
        }
        if (left.isObject() && right.isObject()) {
            Map<String, JsonNode> leftFields = new LinkedHashMap<>();
            for (Map.Entry<String, JsonNode> entry : left.properties()) {
                leftFields.put(entry.getKey(), entry.getValue());
            }
            Map<String, JsonNode> rightFields = new LinkedHashMap<>();
            for (Map.Entry<String, JsonNode> entry : right.properties()) {
                rightFields.put(entry.getKey(), entry.getValue());
            }
            if (!leftFields.keySet().equals(rightFields.keySet())) {
                return false;
            }
            for (String key : leftFields.keySet()) {
                if (!same(leftFields.get(key), rightFields.get(key))) {
                    return false;
                }
            }
            return true;
        }
        return left.equals(right);
    }

    private static JsonNode field(JsonNode node, String name) {
        return node == null || !node.isObject() ? null : node.get(name);
    }

    private static BigDecimal parseDecimal(JsonNode node) {
        if (node == null || node.isNull()) {
            return null;
        }
        try {
            return new BigDecimal(node.asString());
        } catch (NumberFormatException ex) {
            return null;
        }
    }

    private static Long longField(JsonNode node, String name) {
        JsonNode value = field(node, name);
        if (value == null || value.isNull()) {
            return null;
        }
        try {
            if (value.isNumber()) {
                return value.asLong();
            }
            return Long.parseLong(value.asString().trim());
        } catch (RuntimeException ex) {
            return null;
        }
    }

    private static Long asLong(Object value) {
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

    private static String upper(String value) {
        return value == null ? null : value.trim().toUpperCase(Locale.ROOT);
    }

    private static String normalizeDirection(String raw) {
        return raw != null && "SHORT".equalsIgnoreCase(raw.trim()) ? "SHORT" : "LONG";
    }

    private static Long micros(Instant instant) {
        if (instant == null) {
            return null;
        }
        return instant.getEpochSecond() * 1_000_000L + instant.getNano() / 1000L;
    }

    private static String decimal(BigDecimal value) {
        return value == null ? null : value.stripTrailingZeros().toPlainString();
    }

    private static String plain(BigDecimal value) {
        return value == null ? "0" : value.stripTrailingZeros().toPlainString();
    }
}
