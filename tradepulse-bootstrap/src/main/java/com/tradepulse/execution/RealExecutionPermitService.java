package com.tradepulse.execution;

import java.math.BigDecimal;
import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.time.Instant;
import java.util.ArrayList;
import java.util.Comparator;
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
import com.tradepulse.execution.domain.OrderSubmitIntent;
import com.tradepulse.execution.repo.OrderSubmitIntentRepository;
import com.tradepulse.marketdata.domain.Candle;
import com.tradepulse.marketdata.repo.CandleRepository;
import com.tradepulse.paper.domain.Account;
import com.tradepulse.paper.domain.Order;
import com.tradepulse.paper.domain.Position;
import com.tradepulse.paper.repo.AccountRepository;
import com.tradepulse.paper.repo.PositionRepository;
import com.tradepulse.position.domain.ExecutionMode;
import com.tradepulse.position.domain.RiskLimit;
import com.tradepulse.position.domain.RiskLimitItem;
import com.tradepulse.position.domain.RiskState;
import com.tradepulse.position.domain.StrategyAllocation;
import com.tradepulse.position.repo.ExecutionModeRepository;
import com.tradepulse.position.repo.RiskLimitItemRepository;
import com.tradepulse.position.repo.RiskLimitRepository;
import com.tradepulse.position.repo.RiskStateRepository;
import com.tradepulse.position.repo.StrategyAllocationRepository;
import com.tradepulse.strategy.domain.Strategy;
import com.tradepulse.strategy.repo.StrategyRepository;
import com.tradepulse.subscription.domain.StrategySubscription;
import com.tradepulse.subscription.repo.StrategySubscriptionRepository;
import com.tradepulse.trade.domain.TradeTask;
import com.tradepulse.trade.repo.TradeTaskRepository;

import tools.jackson.databind.JsonNode;
import tools.jackson.databind.json.JsonMapper;

/**
 * F-26：真实执行短期授权（permit）服务。
 *
 * <p>内部准入通过后，在同一事务内锁定该订单的 {@code order_submit_intents} 行（要求 PENDING），
 * 签发 32 位大写 hex 令牌与 30 秒有效期，并把完整的 gate v2 快照（交易/账户/连接/订阅/策略/
 * 风控状态与限额/资金桶/执行模式/价格/本地持仓/D3 占用/交易所风控快照）落库到意图行。
 *
 * <p>发单前的原子复核与不可逆 CAS 由 Java {@link #consume(Long, String)} 完成：Python 执行引擎
 * 不再对门禁表加 {@code FOR SHARE}（runtime_executor 对 risk_limits / strategy_allocations /
 * execution_modes 无权限，且 PostgreSQL 的 FOR SHARE 需要 UPDATE 权限），只调用本接口并发送。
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

    private static final long PERMIT_TTL_SECONDS = 30L;
    private static final String CONSUME_LOCK_TIMEOUT_SQL = "SET LOCAL lock_timeout = '3s'";
    private static final Set<String> TERMINAL_STATES = Set.of("FILLED", "CANCELED", "REJECTED");
    private static final Set<String> CLOSE_IGNORED_TASK_FIELDS =
            Set.of("enabled", "suspendedReason");
    private static final List<String> GATE_SEGMENTS = List.of(
            "task", "account", "connection", "subscription", "strategy", "riskState",
            "riskLimits", "allocation", "bucket", "executionMode", "price",
            "localPositions", "occupancy", "exchange");

    private final OrderSubmitIntentRepository intentRepository;
    private final TradeTaskRepository taskRepository;
    private final AccountRepository accountRepository;
    private final ConnectionRepository connectionRepository;
    private final StrategySubscriptionRepository subscriptionRepository;
    private final StrategyRepository strategyRepository;
    private final RiskStateRepository riskStateRepository;
    private final RiskLimitRepository riskLimitRepository;
    private final RiskLimitItemRepository riskLimitItemRepository;
    private final StrategyAllocationRepository allocationRepository;
    private final ExecutionModeRepository executionModeRepository;
    private final PositionRepository positionRepository;
    private final CandleRepository candleRepository;
    private final JsonMapper jsonMapper;

    @PersistenceContext
    private EntityManager entityManager;

    public RealExecutionPermitService(
            OrderSubmitIntentRepository intentRepository,
            TradeTaskRepository taskRepository,
            AccountRepository accountRepository,
            ConnectionRepository connectionRepository,
            StrategySubscriptionRepository subscriptionRepository,
            StrategyRepository strategyRepository,
            RiskStateRepository riskStateRepository,
            RiskLimitRepository riskLimitRepository,
            RiskLimitItemRepository riskLimitItemRepository,
            StrategyAllocationRepository allocationRepository,
            ExecutionModeRepository executionModeRepository,
            PositionRepository positionRepository,
            CandleRepository candleRepository,
            JsonMapper jsonMapper) {
        this.intentRepository = intentRepository;
        this.taskRepository = taskRepository;
        this.accountRepository = accountRepository;
        this.connectionRepository = connectionRepository;
        this.subscriptionRepository = subscriptionRepository;
        this.strategyRepository = strategyRepository;
        this.riskStateRepository = riskStateRepository;
        this.riskLimitRepository = riskLimitRepository;
        this.riskLimitItemRepository = riskLimitItemRepository;
        this.allocationRepository = allocationRepository;
        this.executionModeRepository = executionModeRepository;
        this.positionRepository = positionRepository;
        this.candleRepository = candleRepository;
        this.jsonMapper = jsonMapper;
    }

    /** 签发短期授权；失败返回稳定原因码（内部准入接口据其返回 allowed=false）。 */
    public PermitIssueResult issue(Order order, TradeTask task, AdmissionResult result) {
        OrderSubmitIntent intent = order == null || order.getId() == null
                ? null
                : intentRepository.findByOrderIdForUpdate(order.getId()).orElse(null);
        if (intent == null) {
            return PermitIssueResult.failed(CODE_INTENT_MISSING, "真实执行提交意图不存在");
        }
        if (!OrderSubmitIntent.STATE_PENDING.equals(intent.getState())) {
            return PermitIssueResult.failed(
                    CODE_INTENT_NOT_PENDING,
                    "真实执行提交意图状态不是 PENDING（当前 " + intent.getState() + "），不能签发短期授权");
        }
        if (result == null || result.riskSnapshot() == null || task == null) {
            return PermitIssueResult.failed(
                    CODE_ADMISSION_CONTEXT_MISSING, "准入上下文缺失（缺少风控快照或交易信息）");
        }
        Long taskId = task.getId() != null
                ? task.getId()
                : taskRepository.findByPublicId(task.getPublicId()).map(TradeTask::getId).orElse(null);
        Account account = task.getAccountId() == null
                ? null
                : accountRepository.findById(task.getAccountId()).orElse(null);
        Connection connection = task.getExecutionConnectionId() == null
                ? null
                : connectionRepository.findById(task.getExecutionConnectionId()).orElse(null);
        StrategySubscription subscription = task.getSubscriptionId() == null
                ? null
                : subscriptionRepository.findById(task.getSubscriptionId()).orElse(null);
        Strategy strategy = task.getStrategyId() == null
                ? null
                : strategyRepository.findById(task.getStrategyId()).orElse(null);
        Candle price = task.getInstrumentId() == null || task.getBarInterval() == null
                ? null
                : candleRepository
                        .findFirstByInstrumentIdAndBarIntervalOrderByOpenTimeDesc(
                                task.getInstrumentId(), task.getBarInterval())
                        .orElse(null);
        if (account == null || connection == null || subscription == null
                || strategy == null || price == null) {
            return PermitIssueResult.failed(
                    CODE_ADMISSION_CONTEXT_MISSING, "准入上下文缺失（账户/连接/订阅/策略/行情不可用）");
        }

        RiskState riskState = riskStateRepository.findById(account.getId()).orElse(null);
        List<RiskLimit> riskLimits =
                riskLimitRepository.findApplicable(task.getUserId(), task.getAccountId());
        Map<Long, List<RiskLimitItem>> riskLimitItems = loadRiskLimitItems(riskLimits);
        StrategyAllocation allocation = task.getAllocationId() == null
                ? null
                : allocationRepository.findById(task.getAllocationId()).orElse(null);
        BigDecimal bucketUsedMargin = allocation == null
                ? BigDecimal.ZERO
                : bucketUsedMargin(
                        allocation.getId(), intent.getId(), intentRepository.findByAllocationId(allocation.getId()));
        ExecutionMode executionMode = task.getAccountId() == null
                || task.getStrategyId() == null
                || task.getInstrumentId() == null
                ? null
                : executionModeRepository
                        .findByAccountIdAndStrategyIdAndInstrumentId(
                                task.getAccountId(), task.getStrategyId(), task.getInstrumentId())
                        .orElse(null);
        List<Position> positions = task.getAccountId() == null || task.getInstrumentId() == null
                ? List.of()
                : positionRepository.findAllByAccountIdAndInstrumentId(
                        task.getAccountId(), task.getInstrumentId());
        List<OrderSubmitIntent> occupancyIntents = task.getAccountId() == null
                ? List.of()
                : intentRepository.findByAccountIdAndInstId(task.getAccountId(), intent.getInstId());

        Instant issuedAt = Instant.now();
        Instant expiresAt = issuedAt.plusSeconds(PERMIT_TTL_SECONDS);
        String token = UUID.randomUUID().toString().replace("-", "").toUpperCase(Locale.ROOT);

        Map<String, Object> gate = buildGate(
                taskId, task, intent, account, connection, subscription, strategy,
                riskState, riskLimits, riskLimitItems, allocation, bucketUsedMargin,
                executionMode, price, positions, occupancyIntents,
                exchangeSegment(result.riskSnapshot()), issuedAt, expiresAt);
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
     * 消费短期授权：在固定锁序下重算 gate v2 并逐段精确比较，全部一致才把意图
     * PENDING→SENDING（send_attempts+1、last_submitted_at、admission_consumed_at）。
     *
     * <p>锁序：trade_tasks FOR SHARE → 本意图 + occupancy/bucket 候选意图单条
     * {@code FOR UPDATE ... ORDER BY id} → accounts → exchange_connections →
     * strategy_subscriptions → strategies → risk_states → risk_limits（含明细）→
     * strategy_allocations → execution_modes → positions FOR SHARE。
     * 本方法不修改 orders、不发起任何交易所 HTTP 请求。
     */
    public PermitConsumeResult consume(Long orderId, String token) {
        // 事务级锁等待上限：任何门禁行锁等待超过 3 秒即失败（SQLSTATE 55P03），
        // 避免拖到调用方 HTTP 超时；事务结束自动失效。必须与后续查询在同一 JPA 事务/连接内。
        entityManager.createNativeQuery(CONSUME_LOCK_TIMEOUT_SQL).executeUpdate();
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
        if (intentId == null) {
            return PermitConsumeResult.failed(CODE_INTENT_MISSING, "真实执行提交意图不存在");
        }
        if (taskId == null) {
            return PermitConsumeResult.failed("TASK_CHANGED", "真实执行提交意图缺少交易归属");
        }

        // 1) trade_tasks FOR SHARE
        TradeTask task = taskRepository.findByIdForShare(taskId).orElse(null);
        if (task == null) {
            return PermitConsumeResult.failed("TASK_CHANGED", "交易不存在或已删除");
        }
        Long accountId = task.getAccountId();
        Long allocationId = task.getAllocationId();

        // 加锁前先确定 occupancy / bucket 候选意图 id 集合
        List<Long> occupancyBefore = accountId == null || instId == null
                ? List.of()
                : intentRepository.findOtherActiveIntentIds(accountId, instId, taskId);
        List<Long> bucketBefore = allocationId == null
                ? List.of()
                : intentRepository.findOpenBudgetIntentIds(allocationId, intentId);

        // 2) 本意图 + occupancy/bucket 候选意图合并成一条按 id 升序的 FOR UPDATE 语句
        Set<Long> lockIds = new TreeSet<>();
        lockIds.add(intentId);
        lockIds.addAll(occupancyBefore);
        lockIds.addAll(bucketBefore);
        List<OrderSubmitIntent> lockedIntents = intentRepository.findByIdInForUpdateOrderById(lockIds);
        Map<Long, OrderSubmitIntent> intentsById = new LinkedHashMap<>();
        for (OrderSubmitIntent row : lockedIntents) {
            intentsById.put(row.getId(), row);
        }
        OrderSubmitIntent intent = intentsById.get(intentId);
        if (intent == null) {
            return PermitConsumeResult.failed(CODE_INTENT_MISSING, "真实执行提交意图不存在");
        }

        // 令牌/状态/撤销/消费/过期校验
        PermitConsumeResult permitFailure = validatePermit(intent, token, Instant.now());
        if (permitFailure != null) {
            return permitFailure;
        }

        // 加锁后复核候选集合未变（新插入或状态变化都会导致集合不同）
        List<Long> occupancyAfter = accountId == null || instId == null
                ? List.of()
                : intentRepository.findOtherActiveIntentIds(accountId, instId, taskId);
        List<Long> bucketAfter = allocationId == null
                ? List.of()
                : intentRepository.findOpenBudgetIntentIds(allocationId, intentId);
        if (!new LinkedHashSet<>(occupancyBefore).equals(new LinkedHashSet<>(occupancyAfter))) {
            return PermitConsumeResult.failed(
                    "D3_TRADE_OCCUPIED", "门禁占用意图集合在加锁期间发生变化");
        }
        if (!new LinkedHashSet<>(bucketBefore).equals(new LinkedHashSet<>(bucketAfter))) {
            return PermitConsumeResult.failed(
                    "BUCKET_BUDGET_EXCEEDED", "资金桶占用意图集合在加锁期间发生变化");
        }

        // 3) 其余门禁表按固定顺序 FOR SHARE / 读最新已提交状态
        Account account = task.getAccountId() == null
                ? null
                : accountRepository.findByIdForShare(task.getAccountId()).orElse(null);
        Connection connection = task.getExecutionConnectionId() == null
                ? null
                : connectionRepository.findByIdForShare(task.getExecutionConnectionId()).orElse(null);
        StrategySubscription subscription = task.getSubscriptionId() == null
                ? null
                : subscriptionRepository.findByIdForShare(task.getSubscriptionId()).orElse(null);
        Strategy strategy = task.getStrategyId() == null
                ? null
                : strategyRepository.findByIdForShare(task.getStrategyId()).orElse(null);
        RiskState riskState = task.getAccountId() == null
                ? null
                : riskStateRepository.findByIdForShare(task.getAccountId()).orElse(null);
        List<RiskLimit> riskLimits = task.getUserId() == null && task.getAccountId() == null
                ? List.of()
                : riskLimitRepository.findApplicableForShare(task.getUserId(), task.getAccountId());
        Map<Long, List<RiskLimitItem>> riskLimitItems = new LinkedHashMap<>();
        List<Long> limitIds = riskLimits.stream()
                .map(RiskLimit::getId)
                .filter(Objects::nonNull)
                .sorted()
                .toList();
        if (!limitIds.isEmpty()) {
            for (RiskLimitItem item : riskLimitItemRepository.findByLimitIdsForShare(limitIds)) {
                riskLimitItems.computeIfAbsent(item.getLimitId(), key -> new ArrayList<>()).add(item);
            }
        }
        StrategyAllocation allocation = task.getAllocationId() == null
                ? null
                : allocationRepository.findByIdForShare(task.getAllocationId()).orElse(null);
        ExecutionMode executionMode = task.getAccountId() == null
                || task.getStrategyId() == null
                || task.getInstrumentId() == null
                ? null
                : executionModeRepository
                        .findForShare(task.getAccountId(), task.getStrategyId(), task.getInstrumentId())
                        .orElse(null);
        List<Position> positions = task.getAccountId() == null || task.getInstrumentId() == null
                ? List.of()
                : positionRepository.findOpenTaskPositionsForShare(
                        task.getAccountId(), task.getInstrumentId());
        Candle price = task.getInstrumentId() == null || task.getBarInterval() == null
                ? null
                : candleRepository
                        .findFirstByInstrumentIdAndBarIntervalOrderByOpenTimeDesc(
                                task.getInstrumentId(), task.getBarInterval())
                        .orElse(null);

        // 解析签发时落库的 gate v2 快照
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
        if (versionNode == null || !versionNode.isNumber() || versionNode.asInt() != 2) {
            return PermitConsumeResult.failed(CODE_PERMIT_INVALID, "短期授权快照版本不受支持");
        }
        for (String segment : GATE_SEGMENTS) {
            if (!stored.has(segment)) {
                return PermitConsumeResult.failed(
                        CODE_PERMIT_INVALID, "短期授权快照缺少分段：" + segment);
            }
        }

        BigDecimal liveBucketUsedMargin = allocation == null
                ? BigDecimal.ZERO
                : bucketUsedMargin(allocation.getId(), intentId, lockedIntents);
        Map<String, Object> liveGateMap = buildGate(
                taskId, task, intent, account, connection, subscription, strategy,
                riskState, riskLimits, riskLimitItems, allocation, liveBucketUsedMargin,
                executionMode, price, positions, lockedIntents,
                stored.get("exchange"), intent.getAdmissionIssuedAt(), intent.getAdmissionExpiresAt());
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
        Instant now = Instant.now();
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

    private PermitConsumeResult validatePermit(
            OrderSubmitIntent intent, String token, Instant now) {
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
            // task/account/connection/price/localPositions；跳过订阅、策略、风控状态/限额、
            // 资金桶预算、执行模式与 D3 occupancy。task 的 enabled/suspendedReason 也不阻止平仓。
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
            if (!same(live.get("price"), stored.get("price"))) {
                return PermitConsumeResult.failed("PRICE_CHANGED", "行情标的最新收盘价在授权签发后发生变化");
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
        if (!same(live.get("occupancy"), stored.get("occupancy"))) {
            return PermitConsumeResult.failed(
                    "D3_TRADE_OCCUPIED", "同合约其它交易的持仓或非终态意图在授权签发后发生变化");
        }
        // exchange 段只由 Python 做容忍比较；Java consume 不重建、不比较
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

    private Map<String, Object> buildGate(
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
            BigDecimal bucketUsedMargin,
            ExecutionMode executionMode,
            Candle price,
            List<Position> positions,
            List<OrderSubmitIntent> occupancyIntents,
            Object exchangeSegment,
            Instant issuedAt,
            Instant expiresAt) {
        Map<String, Object> gate = new LinkedHashMap<>();
        gate.put("version", 2);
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
        gate.put("issuedAtMicros", micros(issuedAt));
        gate.put("expiresAtMicros", micros(expiresAt));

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

        if (subscription == null) {
            gate.put("subscription", null);
        } else {
            Map<String, Object> subscriptionMap = new LinkedHashMap<>();
            subscriptionMap.put("id", subscription.getId());
            subscriptionMap.put("status", subscription.getStatus());
            subscriptionMap.put("executionJson", subscription.getExecutionJson());
            gate.put("subscription", subscriptionMap);
        }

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

        if (riskState == null) {
            gate.put("riskState", null);
        } else {
            Map<String, Object> stateMap = new LinkedHashMap<>();
            stateMap.put("killTriggeredAtMicros", micros(riskState.getKillTriggeredAt()));
            stateMap.put("cooldownUntilMicros", micros(riskState.getCooldownUntil()));
            gate.put("riskState", stateMap);
        }

        List<Map<String, Object>> limits = new ArrayList<>();
        List<RiskLimit> sortedLimits = riskLimits == null
                ? List.of()
                : riskLimits.stream()
                        .filter(Objects::nonNull)
                        .sorted(Comparator.comparing(
                                RiskLimit::getId, Comparator.nullsFirst(Comparator.naturalOrder())))
                        .toList();
        for (RiskLimit limit : sortedLimits) {
            Map<String, Object> limitMap = new LinkedHashMap<>();
            limitMap.put("scope", limit.getScope());
            limitMap.put("ownerId", limit.getOwnerId());
            Map<String, Object> values = new LinkedHashMap<>();
            List<RiskLimitItem> items = riskLimitItems == null
                    ? List.of()
                    : riskLimitItems.getOrDefault(limit.getId(), List.of());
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

        if (allocation == null) {
            gate.put("allocation", null);
            gate.put("bucket", null);
        } else {
            Map<String, Object> allocationMap = new LinkedHashMap<>();
            allocationMap.put("id", allocation.getId());
            allocationMap.put("status", allocation.getStatus());
            allocationMap.put("allocatedAmount", decimal(allocation.getAllocatedAmount()));
            allocationMap.put("riskPct", decimal(allocation.getRiskPct()));
            allocationMap.put("maxPositionNotional", decimal(allocation.getMaxPositionNotional()));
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

            Map<String, Object> bucketMap = new LinkedHashMap<>();
            bucketMap.put("allocationId", allocation.getId());
            bucketMap.put("allocatedAmount", decimal(allocation.getAllocatedAmount()));
            bucketMap.put("status", allocation.getStatus());
            bucketMap.put("usedMargin", decimal(
                    bucketUsedMargin == null ? BigDecimal.ZERO : bucketUsedMargin));
            gate.put("bucket", bucketMap);
        }

        if (executionMode == null) {
            gate.put("executionMode", null);
        } else {
            Map<String, Object> modeMap = new LinkedHashMap<>();
            modeMap.put("mode", executionMode.getMode());
            modeMap.put("maxNotionalPerOrder", decimal(executionMode.getMaxNotionalPerOrder()));
            modeMap.put("maxAutoOrdersPerDay", executionMode.getMaxAutoOrdersPerDay());
            modeMap.put("acknowledgedRisk", executionMode.isAcknowledgedRisk());
            Map<String, Object> modeValues = new LinkedHashMap<>();
            modeValues.put("id", executionMode.getId());
            modeValues.put("accountId", executionMode.getAccountId());
            modeValues.put("strategyId", executionMode.getStrategyId());
            modeValues.put("instrumentId", executionMode.getInstrumentId());
            modeMap.put("values", modeValues);
            gate.put("executionMode", modeMap);
        }

        if (price == null) {
            gate.put("price", null);
        } else {
            Map<String, Object> priceMap = new LinkedHashMap<>();
            priceMap.put("instrumentId", price.getInstrumentId());
            priceMap.put("interval", price.getBarInterval());
            priceMap.put("openTimeMicros", micros(price.getOpenTime()));
            priceMap.put("close", decimal(price.getClose()));
            gate.put("price", priceMap);
        }

        List<Position> sortedPositions = positions == null
                ? List.of()
                : positions.stream()
                        .filter(Objects::nonNull)
                        .filter(position -> position.getQuantity() != null
                                && position.getQuantity().signum() > 0)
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
        List<OrderSubmitIntent> sortedIntents = occupancyIntents == null
                ? List.of()
                : occupancyIntents.stream()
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

        gate.put("exchange", exchangeSegment);
        return gate;
    }

    private Map<Long, List<RiskLimitItem>> loadRiskLimitItems(List<RiskLimit> limits) {
        Map<Long, List<RiskLimitItem>> result = new LinkedHashMap<>();
        if (limits == null) {
            return result;
        }
        for (RiskLimit limit : limits) {
            if (limit == null || limit.getId() == null) {
                continue;
            }
            result.put(limit.getId(), riskLimitItemRepository.findByLimitId(limit.getId()));
        }
        return result;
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

    private static BigDecimal bucketUsedMargin(
            Long allocationId, Long excludeIntentId, List<OrderSubmitIntent> intents) {
        BigDecimal sum = BigDecimal.ZERO;
        if (allocationId == null || intents == null) {
            return sum;
        }
        for (OrderSubmitIntent intent : intents) {
            if (intent == null) {
                continue;
            }
            if (!Objects.equals(allocationId, intent.getAllocationId())) {
                continue;
            }
            if (excludeIntentId != null && excludeIntentId.equals(intent.getId())) {
                continue;
            }
            if (TERMINAL_STATES.contains(upper(intent.getState()))) {
                continue;
            }
            if (!"OPEN".equalsIgnoreCase(intent.getPositionEffect())) {
                continue;
            }
            if (intent.getEstMargin() != null) {
                sum = sum.add(intent.getEstMargin());
            }
        }
        return sum;
    }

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
