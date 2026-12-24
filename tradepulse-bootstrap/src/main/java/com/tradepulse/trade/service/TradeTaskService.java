package com.tradepulse.trade.service;

import java.math.BigDecimal;
import java.time.Instant;
import java.time.format.DateTimeParseException;
import java.util.ArrayList;
import java.util.Comparator;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.Objects;
import java.util.Optional;
import java.util.UUID;

import org.springframework.dao.DataIntegrityViolationException;
import org.springframework.http.HttpStatus;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Propagation;
import org.springframework.transaction.annotation.Transactional;
import org.springframework.transaction.support.TransactionTemplate;

import com.tradepulse.account.support.AccountAuthStatus;
import com.tradepulse.auth.security.AuthUserPrincipal;
import com.tradepulse.config.DeepcoinProperties;
import com.tradepulse.exchange.domain.Connection;
import com.tradepulse.exchange.repo.ConnectionRepository;
import com.tradepulse.execution.AdmissionCheck;
import com.tradepulse.execution.AdmissionEvalContext;
import com.tradepulse.execution.AdmissionRequest;
import com.tradepulse.execution.AdmissionResult;
import com.tradepulse.execution.ExecutionBucketGate;
import com.tradepulse.execution.ExecutionBucketKeyResolver;
import com.tradepulse.execution.RealExecutionLockedInputsLoader;
import com.tradepulse.execution.RealExecutionPreflightService;
import com.tradepulse.execution.domain.OrderSubmitIntent;
import com.tradepulse.execution.RealExecutionAdmissionService;
import com.tradepulse.execution.RealExecutionRouteService;
import com.tradepulse.execution.RouteOutcome;
import com.tradepulse.execution.repo.OrderSubmitIntentRepository;
import com.tradepulse.marketdata.domain.Instrument;
import com.tradepulse.marketdata.repo.CandleRepository;
import com.tradepulse.marketdata.repo.InstrumentRepository;
import com.tradepulse.paper.domain.Account;
import com.tradepulse.paper.domain.Order;
import com.tradepulse.paper.domain.Position;
import com.tradepulse.paper.repo.AccountRepository;
import com.tradepulse.paper.repo.OrderRepository;
import com.tradepulse.paper.repo.PositionRepository;
import com.tradepulse.paper.service.PaperPositionService;
import com.tradepulse.position.domain.ExecutionMode;
import com.tradepulse.position.domain.RiskState;
import com.tradepulse.position.domain.StrategyAllocation;
import com.tradepulse.position.repo.PositionPlanRepository;
import com.tradepulse.position.repo.RiskStateRepository;
import com.tradepulse.position.repo.ShadowOrderRepository;
import com.tradepulse.position.repo.StrategyAllocationRepository;
import com.tradepulse.position.service.AccountValuationService;
import com.tradepulse.position.service.ExecutionModeService;
import com.tradepulse.protection.repo.PositionProtectionRepository;
import com.tradepulse.protection.service.PositionProtectionCloseSupport;
import com.tradepulse.strategy.domain.Strategy;
import com.tradepulse.strategy.dto.request.UpdateExecutionRequest;
import com.tradepulse.strategy.repo.SignalRepository;
import com.tradepulse.strategy.repo.StrategyRepository;
import com.tradepulse.strategy.support.ExecutionConfigFactory;
import com.tradepulse.strategy.support.StrategyNotifyPublisher;
import com.tradepulse.subscription.domain.StrategySubscription;
import com.tradepulse.subscription.repo.StrategySubscriptionRepository;
import com.tradepulse.trade.domain.TradeTask;
import com.tradepulse.trade.domain.TradeTaskLog;
import com.tradepulse.trade.domain.TradeTaskSchedule;
import com.tradepulse.trade.dto.request.CreateTradeTaskRequest;
import com.tradepulse.trade.dto.request.EnableTradeTaskRequest;
import com.tradepulse.trade.dto.request.ResumeByReasonRequest;
import com.tradepulse.trade.dto.response.EnableTradeTaskResponse;
import com.tradepulse.trade.dto.response.ResumeByReasonResponse;
import com.tradepulse.trade.dto.response.TradeTaskView;
import com.tradepulse.trade.repo.TradeTaskLogRepository;
import com.tradepulse.trade.repo.TradeTaskRepository;
import com.tradepulse.web.ApiException;
import com.tradepulse.web.ErrorCode;

import jakarta.persistence.EntityManager;
import jakarta.persistence.PersistenceContext;
import lombok.RequiredArgsConstructor;
import lombok.extern.slf4j.Slf4j;

/**
 * 交易编排（需求 §5）：保存（默认未开启、不产生任何下单）、开启（一次写好订阅执行配置 /
 * 资金桶 / 执行模式）、关闭（复位 + 撤销 NEW 模拟挂单）、归档删除、冻结联动与存量懒迁移。
 *
 * <p>不新造执行引擎、不改信号 → 计划 → 订单链路的核心逻辑；实盘账户开启后由轮询器的
 * 现成机制进入影子运行（只记假设订单，不下真单）。
 */
@Service
@RequiredArgsConstructor
@Slf4j
public class TradeTaskService {

    /** 实盘自动下单未就绪：开启实盘账户交易的固定提示（Q-11 影子运行）。 */
    static final String LIVE_SHADOW_NOTICE_ZH =
            "实盘自动下单尚未开放：本交易将影子运行，只记录假设订单与盈亏，不真实下单";

    /** REAL 交易开启成功提示（此时 noticeZh 为 null）。 */
    static final String REAL_NOTICE_ZH =
            "真实执行已开启：订单将发送到 Deepcoin USDT 永续（全仓/合并仓位）";

    private static final java.util.Set<String> UNKNOWN_INTENT_STATES = java.util.Set.of(
            OrderSubmitIntent.STATE_SENDING,
            OrderSubmitIntent.STATE_UNKNOWN,
            OrderSubmitIntent.STATE_BOOKING_HELD,
            OrderSubmitIntent.STATE_MANUAL_REVIEW);

    /** 仍在交易所挂着或撤单尚未确认的意图：停用并平仓前必须先拒绝，避免挂单成交后仓位变大。 */
    private static final java.util.Set<String> RESTING_INTENT_STATES = java.util.Set.of(
            OrderSubmitIntent.STATE_OPEN,
            OrderSubmitIntent.STATE_PARTIAL,
            OrderSubmitIntent.STATE_CANCEL_PENDING,
            OrderSubmitIntent.STATE_CANCEL_SENDING);

    private static final int MAX_AMOUNT_SCALE = 8;
    private static final BigDecimal MAX_RISK_PCT = new BigDecimal("10");
    private static final String MODE_PAPER = "PAPER";
    private static final String MODE_LIVE = "LIVE";
    private static final String ORDER_STATUS_NEW = "NEW";
    private static final String ORDER_STATUS_CANCELLED = "CANCELLED";
    private static final String SUBSCRIPTION_STATUS_ACTIVE = "ACTIVE";
    private static final String SUBSCRIPTION_STATUS_PAUSED = "PAUSED";

    private final TradeTaskRepository taskRepository;
    private final TradeTaskLogRepository logRepository;
    private final TradeTaskQueryService queryService;
    private final AccountRepository accountRepository;
    private final StrategyRepository strategyRepository;
    private final InstrumentRepository instrumentRepository;
    private final StrategySubscriptionRepository subscriptionRepository;
    private final StrategyAllocationRepository allocationRepository;
    private final ConnectionRepository connectionRepository;
    private final SignalRepository signalRepository;
    private final OrderRepository orderRepository;
    private final PositionPlanRepository planRepository;
    private final ShadowOrderRepository shadowOrderRepository;
    private final PositionRepository positionRepository;
    private final RiskStateRepository riskStateRepository;
    private final CandleRepository candleRepository;
    private final ExecutionConfigFactory executionConfigFactory;
    private final ExecutionModeService executionModeService;
    private final AccountValuationService valuationService;
    private final PaperPositionService paperPositionService;
    private final StrategyNotifyPublisher strategyNotifyPublisher;
    private final TransactionTemplate transactionTemplate;
    private final TradeTaskLock tradeTaskLock;
    private final AccountMembershipLock accountMembershipLock;
    private final RealExecutionAdmissionService realExecutionAdmissionService;
    private final RealExecutionRouteService realExecutionRouteService;
    private final OrderSubmitIntentRepository orderSubmitIntentRepository;
    private final DeepcoinProperties deepcoinProperties;
    private final ExecutionBucketGate bucketGate;
    private final ExecutionBucketKeyResolver bucketKeyResolver;
    private final RealExecutionLockedInputsLoader lockedInputsLoader;
    private final RealExecutionPreflightService preflightService;
    private final PositionProtectionRepository protectionRepository;
    private final PositionProtectionCloseSupport closeSupport;

    @PersistenceContext
    private EntityManager entityManager;

    // —— 保存（需求 §5.3 / §5.6） ——

    /**
     * 新建交易：默认未开启；复用同键订阅（已被其他交易占用 409），不存在则新建（PAUSED / OFF）。
     * 不建桶、不改执行模式——这些在开启时才写。
     */
    @Transactional
    public TradeTaskView create(AuthUserPrincipal principal, CreateTradeTaskRequest request) {
        Long userId = principal.getUserId();
        Account account = accountRepository
                .findByPublicIdAndUserId(parseUuid(request.accountPublicId(), "accountPublicId"), userId)
                .orElseThrow(() -> notFound("账户不存在"));
        Strategy strategy = requireOwnedStrategy(userId, request.strategyPublicId());
        Instrument instrument = instrumentRepository
                .findByInstrumentId(request.instrumentId() == null ? "" : request.instrumentId().trim())
                .orElseThrow(() -> notFound("标的不存在"));
        String assetClass = instrument.getAssetClass().name();
        if (!assetClass.equals(strategy.getAssetClass())) {
            throw validation("标的的市场（" + assetClass + "）与策略（" + strategy.getAssetClass() + "）不一致");
        }
        if (!assetClass.equals(account.getAssetClass())) {
            throw validation("标的的市场（" + assetClass + "）与账户（" + account.getAssetClass() + "）不一致");
        }
        String interval = ExecutionConfigFactory.requireInterval(request.interval());
        BigDecimal amount = parseAmount(request.amount());
        String executionMode = parseExecutionMode(request.executionMode());
        String executionChannel = parseExecutionChannel(request.executionChannel());
        Long executionConnectionId = resolveExecutionRoute(
                userId, account.getId(), executionChannel, request.executionConnectionPublicId());
        BigDecimal riskPct = parseOptionalPct(request.riskPct());
        BigDecimal maxNotionalPerOrder = parseOptionalPositive(request.maxNotionalPerOrder(), "maxNotionalPerOrder");
        Integer maxAutoOrdersPerDay = request.maxAutoOrdersPerDay() == null
                ? null
                : Math.max(0, request.maxAutoOrdersPerDay());
        String name = resolveName(request.name(), strategy, instrument.getInstrumentId(), interval);
        String notes = validateNotes(request.notes());
        Instant scheduledStartAt = parseOptionalInstant(request.scheduledStartAt(), "scheduledStartAt");
        Instant expiresAt = parseOptionalInstant(request.expiresAt(), "expiresAt");
        TradeTaskSchedule.validate(scheduledStartAt, expiresAt, Instant.now());

        StrategySubscription subscription = acquireSubscription(userId, strategy, instrument.getInstrumentId(), interval);

        TradeTask task = TradeTask.of(
                UUID.randomUUID(), userId, name, account.getId(), strategy.getId(), subscription.getId(),
                instrument.getInstrumentId(), interval, amount, executionMode, TradeTask.ORIGIN_MANUAL);
        task.setExecutionChannel(executionChannel);
        task.setExecutionConnectionId(executionConnectionId);
        task.setRiskPct(riskPct);
        task.setMaxNotionalPerOrder(maxNotionalPerOrder);
        task.setMaxAutoOrdersPerDay(maxAutoOrdersPerDay);
        task.setNotes(notes);
        task.setScheduledStartAt(scheduledStartAt);
        task.setExpiresAt(expiresAt);
        try {
            taskRepository.saveAndFlush(task);
        } catch (org.springframework.dao.DataIntegrityViolationException ex) {
            // uq_trade_tasks_subscription：并发下同键订阅被另一个交易占用
            throw conflict("该策略、标的与周期已被另一个交易使用");
        }
        logRepository.save(TradeTaskLog.of(
                task.getId(), userId, TradeTaskLog.EVENT_CREATED,
                "创建交易：" + name + "（金额 " + amount.stripTrailingZeros().toPlainString() + "）"));
        return queryService.viewOf(task);
    }

    // —— 编辑（需求 §5.6） ——

    /**
     * 编辑：账户 / 策略 / 标的 / 周期只允许在未开启时修改；名称、备注、金额、执行方式与
     * 风险参数开启中也可改，金额调整仍受桶剩余额度约束。用 Map 接收以区分「未出现」。
     */
    @Transactional
    public TradeTaskView patch(AuthUserPrincipal principal, String publicId, Map<String, Object> body) {
        Long userId = principal.getUserId();
        TradeTask initial = queryService.requireOwned(userId, publicId);
        long taskId = initial.getId();
        // F-34：门前只读解析旧键与 body 可能的新账户/策略键，先取全部规范桶门再锁交易行。
        Long preNewAccountId = initial.getAccountId();
        if (body.containsKey("accountPublicId")) {
            preNewAccountId = accountRepository
                    .findByPublicIdAndUserId(parseUuid(text(body.get("accountPublicId")), "accountPublicId"), userId)
                    .orElseThrow(() -> notFound("账户不存在"))
                    .getId();
        }
        Long preNewStrategyId = initial.getStrategyId();
        if (body.containsKey("strategyPublicId")) {
            preNewStrategyId = requireOwnedStrategy(userId, text(body.get("strategyPublicId"))).getId();
        }
        List<ExecutionBucketGate.BucketKey> gateKeys;
        try {
            ExecutionBucketKeyResolver.TaskScope initialScope = bucketKeyResolver.findTaskScope(taskId)
                    .orElseThrow(() -> new ExecutionBucketKeyResolver.KeyResolutionException(
                            "TASK_CHANGED", "交易不存在或已删除"));
            gateKeys = bucketKeyResolver.resolveTaskConcernKeys(
                    initialScope, preNewAccountId, preNewStrategyId, List.of());
        } catch (ExecutionBucketKeyResolver.KeyResolutionException ex) {
            throw new ApiException(ErrorCode.CONFLICT, HttpStatus.CONFLICT, ex.code())
                    .withMessageZh(ex.messageZh());
        }
        bucketGate.lockAll(gateKeys);
        entityManager.flush();
        entityManager.clear();
        TradeTask task = taskRepository.findById(taskId)
                .orElseThrow(() -> new jakarta.persistence.EntityNotFoundException(
                        "trade_task " + taskId + " 不存在或已被删除"));
        // F-07：取得资金桶门后再锁交易行（第一处业务行锁）。
        tradeTaskLock.lock(task);
        Strategy strategy = strategyRepository.findById(task.getStrategyId()).orElseThrow(() -> notFound("策略不存在"));
        Account account = accountRepository.findById(task.getAccountId()).orElseThrow(() -> notFound("账户不存在"));

        boolean identityChange = body.containsKey("accountPublicId")
                || body.containsKey("strategyPublicId")
                || body.containsKey("instrumentId")
                || body.containsKey("interval");
        if (identityChange && task.isEnabled()) {
            throw validation("账户、策略、标的与周期要先关闭交易再修改");
        }

        // 1) 身份字段（未开启才走到这里）
        Long newStrategyId = strategy.getId();
        String newInstrumentId = task.getInstrumentId();
        String newInterval = task.getBarInterval();
        Account targetAccount = account;
        if (body.containsKey("strategyPublicId")) {
            Strategy newStrategy = requireOwnedStrategy(userId, text(body.get("strategyPublicId")));
            newStrategyId = newStrategy.getId();
            strategy = newStrategy;
        }
        if (body.containsKey("instrumentId")) {
            Instrument instrument = instrumentRepository
                    .findByInstrumentId(text(body.get("instrumentId")))
                    .orElseThrow(() -> notFound("标的不存在"));
            if (!instrument.getAssetClass().name().equals(strategy.getAssetClass())) {
                throw validation("标的的市场与策略不一致");
            }
            newInstrumentId = instrument.getInstrumentId();
        }
        if (body.containsKey("interval")) {
            newInterval = ExecutionConfigFactory.requireInterval(text(body.get("interval")));
        }
        if (body.containsKey("accountPublicId")) {
            targetAccount = accountRepository
                    .findByPublicIdAndUserId(parseUuid(text(body.get("accountPublicId")), "accountPublicId"), userId)
                    .orElseThrow(() -> notFound("账户不存在"));
            if (!targetAccount.getAssetClass().equals(strategy.getAssetClass())) {
                throw validation("账户的市场与策略不一致");
            }
        }
        // F-34：门后核对实际旧/新桶归属键均在已持有的门键集合内（未取门的新键失败关闭）。
        try {
            ExecutionBucketKeyResolver.TaskScope lockedScope = bucketKeyResolver.findTaskScope(task.getId())
                    .orElseThrow(() -> new ExecutionBucketKeyResolver.KeyResolutionException(
                            "TASK_CHANGED", "交易不存在或已删除"));
            List<ExecutionBucketGate.BucketKey> actualKeys = bucketKeyResolver.resolveTaskConcernKeys(
                    lockedScope, targetAccount.getId(), newStrategyId, List.of());
            if (!new java.util.TreeSet<>(gateKeys).containsAll(actualKeys)) {
                throw new ApiException(ErrorCode.CONFLICT, HttpStatus.CONFLICT, "BUCKET_CHANGED")
                        .withMessageZh("交易资金桶归属在等待期间发生变化，请重试");
            }
        } catch (ExecutionBucketKeyResolver.KeyResolutionException ex) {
            throw new ApiException(ErrorCode.CONFLICT, HttpStatus.CONFLICT, ex.code())
                    .withMessageZh(ex.messageZh());
        }

        // 1b) 真实执行路由（R20）：开启中改执行方式/执行连接要先关闭；REAL 保存即做结构校验
        String currentExecutionChannel = effectiveExecutionChannel(task);
        boolean executionChannelKeyPresent = body.containsKey("executionChannel");
        boolean executionConnectionKeyPresent = body.containsKey("executionConnectionPublicId");
        String requestedExecutionChannel = executionChannelKeyPresent
                ? parseExecutionChannel(text(body.get("executionChannel")))
                : currentExecutionChannel;
        if (task.isEnabled() && (executionChannelKeyPresent || executionConnectionKeyPresent)) {
            if (!requestedExecutionChannel.equals(currentExecutionChannel)) {
                throw validation("执行方式（真实/影子）要先关闭交易再修改");
            }
            if (TradeTask.EXECUTION_CHANNEL_REAL.equals(requestedExecutionChannel)
                    && executionConnectionKeyPresent) {
                UUID requestedConnectionPublicId =
                        parseUuidOrNull(text(body.get("executionConnectionPublicId")));
                Connection currentConnection = task.getExecutionConnectionId() == null
                        ? null
                        : connectionRepository.findById(task.getExecutionConnectionId()).orElse(null);
                if (currentConnection == null
                        || requestedConnectionPublicId == null
                        || !currentConnection.getPublicId().equals(requestedConnectionPublicId)) {
                    throw validation("执行连接要先关闭交易再修改");
                }
            }
        }
        String routeConnectionPublicId = null;
        if (TradeTask.EXECUTION_CHANNEL_REAL.equals(requestedExecutionChannel)) {
            if (executionConnectionKeyPresent) {
                routeConnectionPublicId = text(body.get("executionConnectionPublicId"));
            } else if (task.getExecutionConnectionId() != null) {
                routeConnectionPublicId = connectionRepository
                        .findById(task.getExecutionConnectionId())
                        .map(connection -> connection.getPublicId().toString())
                        .orElse(null);
            }
        }
        Long resolvedExecutionConnectionId = resolveExecutionRoute(
                userId, targetAccount.getId(), requestedExecutionChannel, routeConnectionPublicId);

        // 2) 金额（开启中可改，仍受桶剩余额度约束；显式改金额会把整桶型转为子额度型）
        boolean amountChanged = body.containsKey("amount");
        BigDecimal newAmount = task.getAmount();
        if (amountChanged) {
            newAmount = parseAmount(text(body.get("amount")));
        }

        // 3) 身份变化 → 换订阅（同键复用 / 新建，被占用 409）
        Long originalStrategyId = task.getStrategyId();
        boolean identityActuallyChanged = !newStrategyId.equals(originalStrategyId)
                || !newInstrumentId.equals(task.getInstrumentId())
                || !newInterval.equals(task.getBarInterval())
                || !targetAccount.getId().equals(task.getAccountId());
        Long newSubscriptionId = task.getSubscriptionId();
        if (identityActuallyChanged) {
            StrategySubscription subscription =
                    acquireSubscription(userId, strategy, newInstrumentId, newInterval);
            newSubscriptionId = subscription.getId();
        }

        // 4) 桶剩余额度约束：引用的桶已被删除/释放时清空 allocationId 并跳过校验（下次开启重新判定）；
        //    显式改金额（含整桶型转子额度型）才按子额度型校验
        if (task.getAllocationId() != null) {
            StrategyAllocation bucket = allocationRepository.findById(task.getAllocationId()).orElse(null);
            if (bucket == null) {
                task.setAllocationId(null);
            } else if (amountChanged) {
                BigDecimal remaining = bucketRemaining(bucket.getId(), task.getId());
                if (newAmount.compareTo(remaining) > 0) {
                    throw validation("金额超过所在资金桶的剩余额度（剩余 "
                            + remaining.stripTrailingZeros().toPlainString() + "）：调低金额，"
                            + "或到账户详情的资金分配里调高该策略的额度");
                }
            }
        }

        // 5) 应用其余字段
        if (identityActuallyChanged) {
            task.setAccountId(targetAccount.getId());
            task.setStrategyId(newStrategyId);
            task.setInstrumentId(newInstrumentId);
            task.setBarInterval(newInterval);
            task.setSubscriptionId(newSubscriptionId);
            // 桶是账户 × 策略，换账户或换策略后清空，下次开启按有无桶重新判定占额方式
            if (!newStrategyId.equals(originalStrategyId)
                    || !targetAccount.getId().equals(account.getId())) {
                task.setAllocationId(null);
            }
        }
        if (amountChanged && task.isSharedBucket()) {
            // 整桶型交易一旦被显式设置金额即转为子额度型（校验已在第 4 步完成）
            task.setSharedBucket(false);
        }
        task.setAmount(newAmount);
        if (body.containsKey("executionMode")) {
            task.setExecutionMode(parseExecutionMode(text(body.get("executionMode"))));
        }
        if (executionChannelKeyPresent) {
            task.setExecutionChannel(requestedExecutionChannel);
        }
        if (TradeTask.EXECUTION_CHANNEL_REAL.equals(requestedExecutionChannel)) {
            task.setExecutionConnectionId(resolvedExecutionConnectionId);
        } else {
            task.setExecutionConnectionId(null);
        }
        if (body.containsKey("riskPct")) {
            task.setRiskPct(parseOptionalPct(text(body.get("riskPct"))));
        }
        if (body.containsKey("maxNotionalPerOrder")) {
            task.setMaxNotionalPerOrder(parseOptionalPositive(text(body.get("maxNotionalPerOrder")),
                    "maxNotionalPerOrder"));
        }
        if (body.containsKey("maxAutoOrdersPerDay")) {
            Object raw = body.get("maxAutoOrdersPerDay");
            task.setMaxAutoOrdersPerDay(raw instanceof Integer i ? Math.max(0, i) : null);
        }
        if (body.containsKey("name")) {
            task.setName(resolveName(text(body.get("name")), strategy, task.getInstrumentId(), task.getBarInterval()));
        }
        if (body.containsKey("notes")) {
            task.setNotes(validateNotes(text(body.get("notes"))));
        }
        boolean scheduleChanged = false;
        if (body.containsKey("scheduledStartAt")) {
            task.setScheduledStartAt(parseOptionalInstant(text(body.get("scheduledStartAt")), "scheduledStartAt"));
            scheduleChanged = true;
        }
        if (body.containsKey("expiresAt")) {
            task.setExpiresAt(parseOptionalInstant(text(body.get("expiresAt")), "expiresAt"));
            scheduleChanged = true;
        }
        if (scheduleChanged) {
            TradeTaskSchedule.validate(task.getScheduledStartAt(), task.getExpiresAt(), Instant.now());
            // 用户改了计划时间，允许重新尝试定时开启
            task.setAutoStartAttemptedAt(null);
        }
        task.touch();

        // 6) 开启中同步：执行模式行（AUTO ↔ MANUAL、限额参数）与订阅执行配置（整桶型不写 maxNotional）
        if (task.isEnabled()) {
            syncExecutionModeWhileEnabled(task);
            if (amountChanged && task.getAllocationId() != null) {
                StrategyAllocation bucket = allocationRepository.findById(task.getAllocationId()).orElse(null);
                StrategySubscription subscription = subscriptionRepository.findById(task.getSubscriptionId())
                        .orElse(null);
                if (bucket != null && subscription != null) {
                    subscription.setExecutionJson(buildExecutionJson(
                            principal, account, strategy, bucket,
                            task.isSharedBucket() ? null : task.getAmount().stripTrailingZeros().toPlainString()));
                    subscription.setUpdatedAt(Instant.now());
                    subscriptionRepository.save(subscription);
                    strategyNotifyPublisher.publish(strategy.getPublicId(), strategy.getStatus());
                }
            }
        }
        logRepository.save(TradeTaskLog.of(task.getId(), userId, TradeTaskLog.EVENT_UPDATED, "修改交易配置"));
        return queryService.viewOf(task);
    }

    // —— 开启（需求 §5.4 / §5.5，任务说明 §3.4） ——

    /**
     * 开启：逐项前置校验并一次返回全部失败项（不抛异常，Controller 直接构造 422 响应体）；
     * 通过后同一事务里完成订阅启用、资金桶、执行模式与交易开关。
     * 「已开启且被暂停」的交易调本方法即恢复（日志记 RESUMED）。属于用户主动开启，
     * 不做批量恢复的候选资格复核（见 {@link #doEnable}）。
     */
    @Transactional
    public EnableTradeTaskResponse enable(
            AuthUserPrincipal principal, String publicId, EnableTradeTaskRequest request) {
        return doEnable(principal, publicId, request == null ? null : request.acknowledgedRisk(), null)
                .orElseThrow(() -> new IllegalStateException("用户主动开启不应返回空结果"));
    }

    /**
     * 开启逻辑本体：校验 + 变更。供 @Transactional enable 与 resumeByReason 的事务模板共用。
     *
     * <p>F-11：{@code resumeOnlyIfReason != null} 表示按原因批量恢复（{@link #resumeByReason}）。
     * 批量恢复的候选清单在逐笔事务之前选取，期间候选可能已被关闭、已被恢复或已被删除；因此必须在
     * 账户咨询锁与交易行锁内、实体刷新为最新已提交状态之后复核资格：只有交易仍开启且暂停原因等于
     * {@code resumeOnlyIfReason} 才继续，否则返回 {@link Optional#empty()}（跳过：不计成功、
     * 不记失败、不写任何状态或日志）。行锁时发现交易行已被删除（{@code EntityNotFoundException}）
     * 也返回空。用户主动开启（单笔 enable、enable-batch、定时开启）传 {@code null}，不做资格复核，
     * 行消失时异常照常抛出并由事务回滚。
     */
    Optional<EnableTradeTaskResponse> doEnable(
            AuthUserPrincipal principal, String publicId, Boolean acknowledgedRisk, String resumeOnlyIfReason) {
        Long userId = principal.getUserId();
        TradeTask initial = queryService.requireOwned(userId, publicId);
        long taskId = initial.getId();
        // F-11：显而易见已失效的批量恢复候选在预检/取门前直接跳过，不产生外部只读请求或锁。
        if (resumeOnlyIfReason != null
                && (!initial.isEnabled() || !resumeOnlyIfReason.equals(initial.getSuspendedReason()))) {
            return Optional.empty();
        }
        boolean initialReal = TradeTask.EXECUTION_CHANNEL_REAL.equals(initial.getExecutionChannel());

        // F-34：门前无锁解析规范桶键（task 回退键 + 旧显式桶键），在任何业务行锁之前取门。
        List<ExecutionBucketGate.BucketKey> gateKeys;
        ExecutionBucketKeyResolver.TaskScope initialScope;
        try {
            initialScope = bucketKeyResolver.findTaskScope(taskId)
                    .orElseThrow(() -> new ExecutionBucketKeyResolver.KeyResolutionException(
                            "TASK_CHANGED", "交易不存在或已删除"));
            if (!initialScope.hasFallbackAttribution()) {
                throw new ExecutionBucketKeyResolver.KeyResolutionException(
                        "TASK_CHANGED", "交易缺少账户或策略归属");
            }
            gateKeys = bucketKeyResolver.resolveTaskConcernKeys(initialScope, null, null, List.of());
        } catch (ExecutionBucketKeyResolver.KeyResolutionException ex) {
            if (resumeOnlyIfReason != null) {
                return Optional.empty();
            }
            throw new ApiException(ErrorCode.CONFLICT, HttpStatus.CONFLICT, ex.code())
                    .withMessageZh(ex.messageZh());
        }

        // 真实执行资格口径预检在门外的独立 REQUIRES_NEW 事务中录制交易所事实；失败不得在门内重发 HTTP。
        RealExecutionPreflightService.RealExecutionPreflight preflight = null;
        if (initialReal) {
            preflight = preflightService.preflightTaskEligibility(taskId, "LONG", true);
        }

        bucketGate.lockAll(gateKeys);
        entityManager.flush();
        entityManager.clear();

        TradeTask task = taskRepository.findById(taskId).orElse(null);
        if (task == null) {
            if (resumeOnlyIfReason != null) {
                return Optional.empty();
            }
            throw new jakarta.persistence.EntityNotFoundException("trade_task " + taskId + " 不存在或已被删除");
        }
        boolean freshReal = TradeTask.EXECUTION_CHANNEL_REAL.equals(task.getExecutionChannel());
        if (freshReal != initialReal) {
            return Optional.of(EnableTradeTaskResponse.failure(
                    queryService.viewOf(task),
                    List.of(failure("TRADE_TASK_CHANGED", "交易执行方式在等待期间发生变化", "请重试"))));
        }

        // F-10：与同账户冻结按账户串行（门之后、交易行锁之前）；随后由交易行锁保持行内顺序。
        accountMembershipLock.lock(task.getAccountId());
        // F-07：先锁交易行；开启后续会更新资金桶 / 订阅 / 执行模式行。
        try {
            tradeTaskLock.lock(task);
        } catch (jakarta.persistence.EntityNotFoundException ex) {
            if (resumeOnlyIfReason != null) {
                return Optional.empty();
            }
            throw ex;
        }
        // 门后重读实际归属键，若出现未持有的新键则失败关闭（不得在已锁业务行后增量取门）。
        try {
            ExecutionBucketKeyResolver.TaskScope freshScope = bucketKeyResolver.findTaskScope(taskId)
                    .orElseThrow(() -> new ExecutionBucketKeyResolver.KeyResolutionException(
                            "TASK_CHANGED", "交易不存在或已删除"));
            List<ExecutionBucketGate.BucketKey> freshKeys = bucketKeyResolver
                    .resolveTaskConcernKeys(freshScope, null, null, List.of());
            if (!new java.util.TreeSet<>(gateKeys).containsAll(freshKeys)) {
                return Optional.of(EnableTradeTaskResponse.failure(
                        queryService.viewOf(task),
                        List.of(failure("TRADE_TASK_CHANGED", "交易归属在等待期间发生变化", "请重试"))));
            }
        } catch (ExecutionBucketKeyResolver.KeyResolutionException ex) {
            return Optional.of(EnableTradeTaskResponse.failure(
                    queryService.viewOf(task),
                    List.of(failure(ex.code(), ex.messageZh(), "请重试"))));
        }
        Account account = accountRepository.findById(task.getAccountId()).orElseThrow(() -> notFound("账户不存在"));
        // F-10：取锁后刷新账户，让「账户冻结」检查读到最新已提交状态（而非持久化上下文旧副本）。
        accountMembershipLock.refresh(account);
        // F-11：批量恢复在行锁内按最新实体状态复核资格（候选清单在逐笔事务之前选取，可能已过期）。
        if (resumeOnlyIfReason != null
                && (!task.isEnabled() || !resumeOnlyIfReason.equals(task.getSuspendedReason()))) {
            return Optional.empty();
        }
        Strategy strategy = strategyRepository.findById(task.getStrategyId()).orElseThrow(() -> notFound("策略不存在"));

        List<EnableTradeTaskResponse.Failure> failures = new ArrayList<>();
        // 1) 账户冻结
        if (Account.STATUS_FROZEN.equals(account.getStatus())) {
            failures.add(failure("ACCOUNT_FROZEN", "账户已冻结", "先解冻账户"));
        }
        // 2) 熔断 / 冷静期
        RiskState riskState = riskStateRepository.findById(account.getId()).orElse(null);
        Instant now = Instant.now();
        if (riskState != null
                && (riskState.killed()
                        || (riskState.getCooldownUntil() != null && riskState.getCooldownUntil().isAfter(now)))) {
            failures.add(failure("ACCOUNT_CIRCUIT_BREAKER", "账户处于熔断或冷静期", "到仓位风控处理"));
        }
        // 3) / 4) 实盘授权
        boolean live = AccountAuthStatus.isLiveCrypto(account);
        Connection connection = null;
        if (live) {
            connection = connectionRepository.findByAccountId(account.getId()).orElse(null);
            if (connection == null) {
                failures.add(failure("AUTH_REQUIRED", "实盘账户尚未绑定交易所授权", "在账户页完成交易所授权"));
            } else if ("INVALID".equalsIgnoreCase(connection.getStatus())) {
                failures.add(failure("AUTH_INVALID", "交易所授权已失效", "重新授权或测试连接"));
            }
        }
        // 5) 策略可用
        if (strategy.isPlatform()
                || !userId.equals(strategy.getUserId())
                || !"ACTIVE".equals(strategy.getStatus())) {
            failures.add(failure("STRATEGY_UNAVAILABLE", "策略不可用（不存在、平台只读或未启用）", "去策略页处理"));
        }
        // 6) 市场一致
        if (!account.getAssetClass().equals(strategy.getAssetClass())) {
            failures.add(failure("ASSET_CLASS_MISMATCH",
                    "策略的市场（" + strategy.getAssetClass() + "）与账户（" + account.getAssetClass() + "）不一致",
                    "换账户或换策略"));
        }
        // 7) K 线数据
        if (!candleRepository.existsByInstrumentIdAndBarInterval(task.getInstrumentId(), task.getBarInterval())) {
            failures.add(failure("NO_CANDLE_DATA",
                    "该标的在 " + task.getBarInterval() + " 周期没有 K 线数据", "换周期或换标的"));
        }
        // 8) 资金桶（门后重读最新桶/现金，不使用门前缓存实体）
        StrategyAllocation bucket = allocationRepository
                .findByAccountIdAndStrategyId(account.getId(), strategy.getId())
                .orElse(null);
        if (bucket != null && StrategyAllocation.STATUS_CLOSED.equals(bucket.getStatus())) {
            failures.add(failure("ALLOCATION_OVER_BUDGET",
                    "该账户该策略的资金桶已关闭", "先在账户详情的资金页恢复资金分配"));
        } else if (bucket == null) {
            BigDecimal allocated = allocationRepository.sumAllocatedByAccount(account.getId());
            if (allocated == null) {
                allocated = BigDecimal.ZERO;
            }
            if (allocated.add(task.getAmount()).compareTo(
                    account.getCash() == null ? BigDecimal.ZERO : account.getCash()) > 0) {
                failures.add(failure("ALLOCATION_OVER_BUDGET",
                        "已分配合计 " + allocated.stripTrailingZeros().toPlainString() + " 加本交易金额超过账户现金",
                        "调低金额或先入金"));
            }
        } else if (!task.isSharedBucket() || !bucket.getId().equals(task.getAllocationId())) {
            BigDecimal remaining = bucketRemaining(bucket.getId(), task.getId());
            if (task.getAmount().compareTo(remaining) > 0) {
                failures.add(failure("AMOUNT_EXCEEDS_BUCKET",
                        "金额超过所在资金桶的剩余额度（剩余 " + remaining.stripTrailingZeros().toPlainString() + "）",
                        "调低金额，或到账户详情的资金分配里调高该策略的额度"));
            }
        }
        // 10) 实盘 + AUTO 需要风险声明
        if (live && TradeTask.MODE_AUTO.equals(task.getExecutionMode())
                && !Boolean.TRUE.equals(acknowledgedRisk)) {
            failures.add(failure("RISK_ACK_REQUIRED",
                    "实盘账户自动执行需要勾选风险声明", "勾选风险声明"));
        }
        // 11) R20 / F-34：REAL 交易资格口径最终决定——门内固定锁序重读权威输入并回放预检记录的
        // 交易所事实重评（不再在门内发起任何 HTTP；预检失败则按失败项拒绝）。
        boolean realTask = TradeTask.EXECUTION_CHANNEL_REAL.equals(task.getExecutionChannel());
        if (realTask) {
            if (preflight == null || preflight.result() == null) {
                failures.add(failure("ADMISSION_CONTEXT_MISSING", "缺少真实执行资格预检上下文", "重试"));
            } else if (!preflight.result().allowed()) {
                for (AdmissionCheck check : preflight.result().checks()) {
                    if (!check.passed()) {
                        failures.add(failure(check.code(), check.messageZh(), admissionHint(check.code())));
                    }
                }
            } else {
                try {
                    String mappedInstId = RealExecutionAdmissionService.INSTRUMENT_MAP.get(task.getInstrumentId());
                    RealExecutionLockedInputsLoader.IntentLockResult lock =
                            lockedInputsLoader.lockIntentRows(new RealExecutionLockedInputsLoader.LoadSpec(
                                    RealExecutionLockedInputsLoader.Mode.ELIGIBILITY,
                                    task.getId(),
                                    null,
                                    null,
                                    null,
                                    mappedInstId,
                                    new java.util.LinkedHashSet<>(
                                            lockedInputsLoader.pendingOrderIntentIds(
                                                    preflight.context(), mappedInstId)),
                                    "BUCKET_BUDGET_EXCEEDED"));
                    lockedInputsLoader.verifyOccupancyUnchanged(lock);
                    lockedInputsLoader.verifyBucketIntentIdsUnchanged(lock, lock.bucketHintRow());
                    RealExecutionLockedInputsLoader.LoadedInputs loaded =
                            lockedInputsLoader.loadRemainingRows(lock, "BUCKET_BUDGET_EXCEEDED");
                    lockedInputsLoader.verifyBucketIntentIdsUnchanged(lock, loaded.lockedBucketRow());
                    AdmissionRequest request = eligibilityRequest(loaded.task(), "LONG", true);
                    AdmissionResult admission = realExecutionAdmissionService.evaluate(
                            request, preflight.context().replayWith(loaded.lockedInputs()));
                    for (AdmissionCheck check : admission.checks()) {
                        if (!check.passed()) {
                            failures.add(failure(check.code(), check.messageZh(), admissionHint(check.code())));
                        }
                    }
                } catch (RealExecutionLockedInputsLoader.AdmissionLoadException ex) {
                    failures.add(failure(ex.code(), ex.messageZh(), admissionHint(ex.code())));
                }
            }
        }

        if (!failures.isEmpty()) {
            return Optional.of(EnableTradeTaskResponse.failure(queryService.viewOf(task), failures));
        }

        // —— 通过后：同一事务（同一资金桶门内）完成四步 ——
        // 1) 资金桶：不存在 → 用本交易金额建桶（整桶型）；存在 → 复用（PAUSED 重新激活）
        boolean attachedSharedBucket = bucket != null
                && task.isSharedBucket()
                && bucket.getId().equals(task.getAllocationId());
        if (bucket == null) {
            bucket = StrategyAllocation.of(
                    userId, account.getId(), strategy.getId(),
                    task.getAmount().setScale(MAX_AMOUNT_SCALE, java.math.RoundingMode.HALF_UP),
                    StrategyAllocation.ORIGIN_MANUAL);
            bucket = allocationRepository.save(bucket);
            task.setSharedBucket(true);
        } else {
            if (StrategyAllocation.STATUS_PAUSED.equals(bucket.getStatus())) {
                bucket.setStatus(StrategyAllocation.STATUS_ACTIVE);
            }
            bucket.touch();
            bucket = allocationRepository.save(bucket);
            task.setSharedBucket(attachedSharedBucket);
        }
        task.setAllocationId(bucket.getId());

        // 2) 订阅执行配置
        Map<String, Object> executionJson = buildExecutionJson(
                principal, account, strategy, bucket,
                task.isSharedBucket() ? null : task.getAmount().stripTrailingZeros().toPlainString());
        StrategySubscription subscription = subscriptionRepository.findById(task.getSubscriptionId())
                .orElseThrow(() -> notFound("订阅不存在"));
        subscription.setExecutionJson(executionJson);
        subscription.setStatus(SUBSCRIPTION_STATUS_ACTIVE);
        subscription.setUpdatedAt(now);
        subscriptionRepository.save(subscription);
        strategyNotifyPublisher.publish(strategy.getPublicId(), strategy.getStatus());

        // 3) 执行模式：AUTO（无限额）→ AUTO；任一限额 → AUTO_LIMITED；MANUAL → MANUAL
        String resolvedMode = TradeTask.MODE_AUTO.equals(task.getExecutionMode())
                ? (task.getMaxNotionalPerOrder() == null && task.getMaxAutoOrdersPerDay() == null
                        ? ExecutionMode.Mode.AUTO.name()
                        : ExecutionMode.Mode.AUTO_LIMITED.name())
                : ExecutionMode.Mode.MANUAL.name();
        String enableMaxNotional = task.getMaxNotionalPerOrder() == null
                ? null
                : task.getMaxNotionalPerOrder().stripTrailingZeros().toPlainString();
        executionModeService.upsert(
                account,
                strategy.getId(),
                task.getInstrumentId(),
                resolvedMode,
                enableMaxNotional,
                enableMaxNotional == null,
                task.getMaxAutoOrdersPerDay(),
                true);

        // 4) 交易开关：置开、清暂停原因；恢复场景记 RESUMED
        boolean resumed = task.isEnabled() && task.getSuspendedReason() != null;
        task.setEnabled(true);
        task.setSuspendedReason(null);
        task.touch();
        logRepository.save(TradeTaskLog.of(
                task.getId(), userId,
                resumed ? TradeTaskLog.EVENT_RESUMED : TradeTaskLog.EVENT_ENABLED,
                resumed ? "恢复交易运行" : "开启交易：订阅已启用并绑定资金桶"));

        if (realTask) {
            return Optional.of(EnableTradeTaskResponse.realSuccess(queryService.viewOf(task), REAL_NOTICE_ZH));
        }
        String noticeZh = MODE_LIVE.equals(account.getMode()) ? LIVE_SHADOW_NOTICE_ZH : null;
        return Optional.of(EnableTradeTaskResponse.success(queryService.viewOf(task), noticeZh));
    }

    private static AdmissionRequest eligibilityRequest(TradeTask task, String direction, boolean enableMode) {
        return new AdmissionRequest(
                task.getId(),
                task.getAccountId(),
                task.getStrategyId(),
                task.getUserId(),
                task.getExecutionConnectionId(),
                task.getInstrumentId(),
                task.getAllocationId(),
                direction,
                "OPEN",
                "MARKET",
                null,
                null,
                null,
                null,
                true,
                false,
                enableMode,
                false);
    }

    private static String admissionHint(String code) {
        if (code == null) {
            return "查看资格检查项";
        }
        return switch (code) {
            case "REAL_SUBMIT_DISARMED" -> "真实提交总开关由部署环境变量控制，本轮保持关闭";
            case "TASK_ARCHIVED" -> "先取消归档再开启";
            case "ROUTE_CONNECTION_MISSING", "ROUTE_CONNECTION_NOT_OWNED",
                    "ROUTE_CONNECTION_ACCOUNT_MISMATCH", "ROUTE_CONNECTION_VENUE",
                    "ROUTE_CONNECTION_NETWORK", "ROUTE_CONNECTION_NOT_ACTIVE" ->
                    "在交易编辑中绑定可用的 Deepcoin MAINNET 执行连接";
            case "ACCOUNT_FROZEN" -> "先解冻账户";
            case "ACCOUNT_NOT_LIVE" -> "真实执行仅支持 LIVE 的 CRYPTO 账户";
            case "RISK_KILL_SWITCH", "RISK_COOLDOWN", "RISK_LIMIT_BREACH" -> "到仓位风控处理";
            case "STRATEGY_MISMATCH" -> "去策略页处理";
            case "SUBSCRIPTION_MISMATCH" -> "重新开启或调整交易执行配置";
            case "INSTRUMENT_NOT_MAPPED" -> "仅支持 BINANCE:SWAP:BTC-USDT / ETH-USDT";
            case "VENUE_READ_FAILED" -> "检查交易所连接与网络后重试";
            case "MARGIN_INSUFFICIENT" -> "补充可用保证金或降低数量";
            case "BUCKET_BUDGET_EXCEEDED" -> "到账户详情的资金分配里调高额度或降低数量";
            default -> "根据提示处理后再开启";
        };
    }

    // —— 关闭（需求 §5.4） ——

    /** 关闭：订阅复位 OFF/PAUSED、执行模式复位 MANUAL、NEW 模拟挂单撤销；可选同时平仓（§5.4 T10）。 */
    @Transactional
    public TradeTaskView disable(AuthUserPrincipal principal, String publicId, boolean closePositions) {
        Long userId = principal.getUserId();
        TradeTask initial = queryService.requireOwned(userId, publicId);
        long taskId = initial.getId();
        boolean initialReal = TradeTask.EXECUTION_CHANNEL_REAL.equals(initial.getExecutionChannel());

        // F-34：先无锁解析 task 与相关意图/持仓的规范桶键，在 tradeTaskLock/意图行锁之前取门。
        List<ExecutionBucketGate.BucketKey> gateKeys;
        try {
            ExecutionBucketKeyResolver.TaskScope initialScope = bucketKeyResolver.findTaskScope(taskId)
                    .orElseThrow(() -> new ExecutionBucketKeyResolver.KeyResolutionException(
                            "TASK_CHANGED", "交易不存在或已删除"));
            gateKeys = bucketKeyResolver.resolveDisableOrDeleteKeys(initialScope);
        } catch (ExecutionBucketKeyResolver.KeyResolutionException ex) {
            throw new ApiException(ErrorCode.CONFLICT, HttpStatus.CONFLICT, ex.code())
                    .withMessageZh(ex.messageZh());
        }

        // 门外只做只读快照/预检：真实平仓的交易所只读 HTTP 必须在这里完成并录制，门内不得再发 HTTP。
        Account preAccount = accountRepository.findById(initial.getAccountId()).orElse(null);
        boolean prePaperAccount = preAccount != null && MODE_PAPER.equals(preAccount.getMode());
        List<Position> prePositions = positionRepository
                .findAllByAccountIdAndInstrumentId(initial.getAccountId(), initial.getInstrumentId()).stream()
                .filter(p -> p.getQuantity() != null && p.getQuantity().signum() > 0)
                .filter(p -> Objects.equals(taskId, p.getTradeTaskId()))
                .sorted(Comparator.comparing(Position::getId))
                .toList();
        boolean preRealClose = initialReal && closePositions && !prePositions.isEmpty();
        java.util.Map<Long, RealExecutionPreflightService.RealExecutionPreflight> closePreflights =
                new java.util.LinkedHashMap<>();
        if (preRealClose) {
            List<OrderSubmitIntent> preIntents = orderSubmitIntentRepository.findByTradeTaskId(taskId);
            long restingPending = preIntents.stream()
                    .filter(intent -> RESTING_INTENT_STATES.contains(intent.getState()))
                    .count();
            boolean unknownPending = preIntents.stream()
                    .anyMatch(intent -> UNKNOWN_INTENT_STATES.contains(intent.getState()));
            if (restingPending == 0 && !unknownPending) {
                var verification = realExecutionAdmissionService.verifyClosePositions(initial, prePositions);
                if (!verification.ok()) {
                    throw new ApiException(
                            ErrorCode.CONFLICT, HttpStatus.CONFLICT, "VENUE_POSITION_MISMATCH")
                            .withMessageZh("交易所持仓无法证明属于本交易："
                                    + verification.messageZh()
                                    + "（VENUE_POSITION_MISMATCH；不自动全平）");
                }
                for (Position position : prePositions) {
                    BigDecimal price = resolveClosePreflightPrice(position.getInstrumentId());
                    Order preflightOrder = buildClosePreflightOrder(position, price, initial);
                    var preflight = preflightService.preflightOrder(taskId, preflightOrder);
                    if (preflight == null || preflight.result() == null || !preflight.result().allowed()) {
                        AdmissionCheck failed = preflight == null || preflight.result() == null
                                ? null
                                : preflight.result().firstFailedCheck();
                        throw new ApiException(
                                ErrorCode.VALIDATION_ERROR,
                                HttpStatus.UNPROCESSABLE_ENTITY,
                                "REAL_ADMISSION_FAILED: " + (failed == null ? "UNKNOWN" : failed.code()))
                                .withMessageZh(failed == null
                                        ? "真实执行准入未通过"
                                        : failed.messageZh());
                    }
                    closePreflights.put(position.getId(), preflight);
                }
            }
        }

        bucketGate.lockAll(gateKeys);
        entityManager.flush();
        entityManager.clear();

        TradeTask task = taskRepository.findById(taskId).orElse(null);
        if (task == null) {
            throw new jakarta.persistence.EntityNotFoundException("trade_task " + taskId + " 已不存在");
        }
        // F-07：在任何决策读取（尤其撤单查询）之前先锁交易行——先提交的执行所建订单此时可见并被撤销
        tradeTaskLock.lock(task);
        boolean realTask = TradeTask.EXECUTION_CHANNEL_REAL.equals(task.getExecutionChannel());
        if (realTask != initialReal) {
            throw new ApiException(ErrorCode.CONFLICT, HttpStatus.CONFLICT, "TRADE_TASK_CHANGED")
                    .withMessageZh("交易执行方式在等待期间发生变化，请重试");
        }
        try {
            ExecutionBucketKeyResolver.TaskScope freshScope = bucketKeyResolver.findTaskScope(taskId)
                    .orElseThrow(() -> new ExecutionBucketKeyResolver.KeyResolutionException(
                            "TASK_CHANGED", "交易不存在或已删除"));
            List<ExecutionBucketGate.BucketKey> freshKeys =
                    bucketKeyResolver.resolveDisableOrDeleteKeys(freshScope);
            if (!new java.util.TreeSet<>(gateKeys).containsAll(freshKeys)) {
                throw new ApiException(ErrorCode.CONFLICT, HttpStatus.CONFLICT, "BUCKET_CHANGED")
                        .withMessageZh("交易资金桶归属在等待期间发生变化，请重试");
            }
        } catch (ExecutionBucketKeyResolver.KeyResolutionException ex) {
            throw new ApiException(ErrorCode.CONFLICT, HttpStatus.CONFLICT, ex.code())
                    .withMessageZh(ex.messageZh());
        }
        Account account = accountRepository.findById(task.getAccountId()).orElseThrow(() -> notFound("账户不存在"));
        Strategy strategy = strategyRepository.findById(task.getStrategyId()).orElseThrow(() -> notFound("策略不存在"));

        boolean paperAccount = MODE_PAPER.equals(account.getMode());
        List<Position> taskPositions = positionRepository
                .findAllByAccountIdAndInstrumentId(account.getId(), task.getInstrumentId()).stream()
                .filter(p -> p.getQuantity() != null && p.getQuantity().signum() > 0)
                .filter(p -> Objects.equals(task.getId(), p.getTradeTaskId()))
                .sorted(Comparator.comparing(Position::getId))
                .toList();
        boolean willClosePosition = closePositions && paperAccount && !taskPositions.isEmpty();
        if (willClosePosition) {
            if (valuationService.latestClose(task.getInstrumentId()).isEmpty()) {
                throw new ApiException(
                        ErrorCode.VALIDATION_ERROR,
                        HttpStatus.BAD_REQUEST,
                        "No market price available to close the position")
                        .withMessageZh("取不到最新行情，无法同时平仓；请稍后重试或取消勾选后再关闭");
            }
        }
        // R20：REAL 交易的停用语义（规格 §4.4）。所有校验在任何变更之前完成，校验失败整体回滚。
        List<OrderSubmitIntent> taskIntents = realTask
                ? orderSubmitIntentRepository.findByTradeTaskIdForUpdate(task.getId())
                : List.of();
        if (realTask && closePositions) {
            long restingPending = taskIntents.stream()
                    .filter(intent -> RESTING_INTENT_STATES.contains(intent.getState()))
                    .count();
            if (restingPending > 0) {
                throw new ApiException(
                        ErrorCode.CONFLICT, HttpStatus.CONFLICT, "RESTING_ORDER_PENDING")
                        .withMessageZh("本交易仍有 " + restingPending
                                + " 笔挂单或撤单处理中的真实执行订单，请先停用（不勾平仓）并等待撤单确认后再平仓"
                                + "（RESTING_ORDER_PENDING）");
            }
            boolean unknownPending = taskIntents.stream()
                    .anyMatch(intent -> UNKNOWN_INTENT_STATES.contains(intent.getState()));
            if (unknownPending) {
                throw new ApiException(
                        ErrorCode.CONFLICT, HttpStatus.CONFLICT, "UNKNOWN_ORDER_PENDING")
                        .withMessageZh("本交易存在待核对（SENDING/UNKNOWN/BOOKING_HELD/MANUAL_REVIEW）的真实执行意图，"
                                + "无法停用并平仓（UNKNOWN_ORDER_PENDING）");
            }
            if (!taskPositions.isEmpty()) {
                if (!samePositionSnapshot(prePositions, taskPositions)) {
                    throw new ApiException(
                            ErrorCode.CONFLICT, HttpStatus.CONFLICT, "VENUE_POSITION_MISMATCH")
                            .withMessageZh("持仓在等待资金桶门期间发生变化，请重试（VENUE_POSITION_MISMATCH）");
                }
                for (Position position : taskPositions) {
                    if (!closePreflights.containsKey(position.getId())) {
                        throw new ApiException(
                                ErrorCode.CONFLICT, HttpStatus.CONFLICT, "VENUE_POSITION_MISMATCH")
                                .withMessageZh("持仓预检快照缺失，请重试（VENUE_POSITION_MISMATCH）");
                    }
                }
            }
        }

        StrategySubscription subscription = subscriptionRepository.findById(task.getSubscriptionId())
                .orElseThrow(() -> notFound("订阅不存在"));
        subscription.setExecutionJson(ExecutionConfigFactory.defaultOff());
        subscription.setStatus(SUBSCRIPTION_STATUS_PAUSED);
        subscription.setUpdatedAt(Instant.now());
        subscriptionRepository.save(subscription);
        strategyNotifyPublisher.publish(strategy.getPublicId(), strategy.getStatus());

        boolean siblingEnabled = taskRepository.findByAccountIdAndEnabledTrue(account.getId()).stream()
                .anyMatch(other -> !Objects.equals(other.getId(), task.getId())
                        && Objects.equals(other.getStrategyId(), strategy.getId())
                        && Objects.equals(other.getInstrumentId(), task.getInstrumentId()));
        if (!siblingEnabled) {
            executionModeService.upsert(account, strategy.getId(), task.getInstrumentId(),
                    ExecutionMode.Mode.MANUAL.name(), null, null, true);
        }

        Instant now = Instant.now();
        int cancelled = 0;
        for (Order order : orderRepository.findByTradeTaskIdAndStatusAndMode(
                task.getId(), ORDER_STATUS_NEW, MODE_PAPER)) {
            // F-43：条件 CAS 只撤销仍为 NEW 的模拟单，不覆盖并发推进的状态。
            if (orderRepository.cancelNewOrder(order.getId(), now) > 0) {
                cancelled++;
            }
        }

        int realPendingCanceled = 0;
        int realCancelPending = 0;
        int realOpenLeft = 0;
        int realUnknownLeft = 0;
        if (realTask) {
            RouteOutcome route = realExecutionRouteService.routeOf(task);
            boolean canRequestCancel = deepcoinProperties.armed() && route.ok();
            for (OrderSubmitIntent intent : taskIntents) {
                boolean dirty = false;
                if (intent.getAdmissionToken() != null) {
                    intent.setAdmissionRevokedAt(now);
                    intent.setAdmissionRevokedReason("TASK_DISABLED");
                    dirty = true;
                }
                String state = intent.getState();
                if (OrderSubmitIntent.STATE_PENDING.equals(state)) {
                    // F-43：条件 CAS 撤销仍为 NEW 的订单；0 行时重读确认已被并发撤单/不存在，
                    // 其它状态（如已成交/在途）失败关闭，外层事务整体回滚。
                    if (orderRepository.cancelNewOrder(intent.getOrderId(), now) == 0) {
                        Order order = orderRepository.findById(intent.getOrderId()).orElse(null);
                        if (order != null && !ORDER_STATUS_CANCELLED.equals(order.getStatus())) {
                            throw new ApiException(
                                    ErrorCode.CONFLICT,
                                    HttpStatus.CONFLICT,
                                    "REAL_ORDER_STATE_CHANGED")
                                    .withMessageZh("真实执行订单状态已变化，无法取消 PENDING 意图");
                        }
                    }
                    intent.setState(OrderSubmitIntent.STATE_CANCELED);
                    intent.setLastReason("TASK_DISABLED");
                    dirty = true;
                    realPendingCanceled++;
                } else if (OrderSubmitIntent.STATE_OPEN.equals(state)
                        || OrderSubmitIntent.STATE_PARTIAL.equals(state)) {
                    if (canRequestCancel) {
                        intent.setState(OrderSubmitIntent.STATE_CANCEL_PENDING);
                        intent.setCancelRequestedAt(now);
                        dirty = true;
                        realCancelPending++;
                    } else {
                        realOpenLeft++;
                    }
                } else if (UNKNOWN_INTENT_STATES.contains(state)) {
                    realUnknownLeft++;
                }
                if (dirty) {
                    intent.setUpdatedAt(now);
                    orderSubmitIntentRepository.save(intent);
                }
            }
        }

        task.setEnabled(false);
        task.setSuspendedReason(null);
        task.touch();

        int closedPositions = 0;
        if (willClosePosition) {
            for (Position position : taskPositions) {
                RealExecutionPreflightService.RealExecutionPreflight pf = closePreflights.get(position.getId());
                if (pf != null) {
                    paperPositionService.closePositionShareWithPreflight(
                            principal, account.getPublicId().toString(), position, null, pf);
                } else {
                    paperPositionService.closePositionShare(
                            principal, account.getPublicId().toString(), position, null);
                }
                closedPositions++;
            }
        }
        if (realTask && closePositions && !taskPositions.isEmpty()) {
            for (Position position : taskPositions) {
                RealExecutionPreflightService.RealExecutionPreflight pf = closePreflights.get(position.getId());
                if (pf == null) {
                    throw new ApiException(
                            ErrorCode.CONFLICT, HttpStatus.CONFLICT, "VENUE_POSITION_MISMATCH")
                            .withMessageZh("持仓预检快照缺失，请重试（VENUE_POSITION_MISMATCH）");
                }
                paperPositionService.closePositionShareWithPreflight(
                        principal, account.getPublicId().toString(), position, null, pf);
                closedPositions++;
            }
            // R30 F-67：同事务多行全平在循环结束后再按覆盖口径统一置位一次（幂等）。
            java.util.Set<String> directions = new java.util.LinkedHashSet<>();
            for (Position position : taskPositions) {
                String raw = position.getDirection();
                directions.add(raw == null || raw.isBlank()
                        ? "LONG"
                        : raw.trim().toUpperCase(java.util.Locale.ROOT));
            }
            for (String direction : directions) {
                closeSupport.markProtectionCancelRequestedIfCovered(
                        task.getId(), task.getInstrumentId(), direction);
            }
        }

        StringBuilder realNote = new StringBuilder();
        if (realTask) {
            realNote.append("；真实意图：本地取消 PENDING ").append(realPendingCanceled).append(" 笔");
            if (realCancelPending > 0) {
                realNote.append("，挂单置 CANCEL_PENDING ").append(realCancelPending).append(" 笔");
            }
            if (realOpenLeft > 0) {
                realNote.append("；真实撤单未开启，挂单仍在交易所 ").append(realOpenLeft).append(" 笔");
            }
            if (realUnknownLeft > 0) {
                realNote.append("；待核对（SENDING/UNKNOWN/BOOKING_HELD/MANUAL_REVIEW）")
                        .append(realUnknownLeft).append(" 笔未改动，交由对账恢复");
            }
        }
        logRepository.save(TradeTaskLog.of(
                task.getId(), userId, TradeTaskLog.EVENT_DISABLED,
                "关闭交易：订阅停用、" + (siblingEnabled ? "共享作用域仍有开启交易（执行模式保持）" : "执行模式复位")
                        + "，撤销未成交模拟挂单 " + cancelled + " 笔"
                        + (closedPositions > 0 ? "，同时平仓 " + closedPositions + " 笔" : "")
                        + realNote));
        return queryService.viewOf(task);
    }

    private BigDecimal resolveClosePreflightPrice(String instrumentId) {
        java.util.Optional<BigDecimal> mark = valuationService.latestClose(instrumentId)
                .or(() -> valuationService.markPrice(instrumentId));
        if (mark.isEmpty()) {
            throw new ApiException(
                    ErrorCode.VALIDATION_ERROR,
                    HttpStatus.BAD_REQUEST,
                    "MARK_PRICE_UNAVAILABLE: no candle price for instrument")
                    .withMessageZh("无法获取现价，请指定平仓价格");
        }
        return mark.get();
    }

    private static Order buildClosePreflightOrder(Position position, BigDecimal price, TradeTask task) {
        String direction = position.getDirection() == null || position.getDirection().isBlank()
                ? "LONG"
                : position.getDirection().trim().toUpperCase(Locale.ROOT);
        String side = "SHORT".equals(direction) ? "BUY" : "SELL";
        Instant now = Instant.now();
        Order order = new Order(
                UUID.randomUUID(),
                position.getAccountId(),
                position.getInstrumentId(),
                side,
                position.getQuantity(),
                price,
                ORDER_STATUS_NEW,
                MODE_LIVE,
                "preflight-" + UUID.randomUUID(),
                now,
                now);
        order.setOrderType("MARKET");
        order.setAutoExecuted(false);
        order.setDirection(direction);
        order.setPositionEffect("CLOSE");
        order.setLeverage(position.getLeverage());
        order.setOrderSource("MANUAL");
        order.setAllocationId(position.getAllocationId());
        order.setTradeTaskId(position.getTradeTaskId());
        order.setConnectionId(task.getExecutionConnectionId());
        order.setVenue("DEEPCOIN");
        return order;
    }

    private static boolean samePositionSnapshot(List<Position> left, List<Position> right) {
        if (left.size() != right.size()) {
            return false;
        }
        for (int i = 0; i < left.size(); i++) {
            Position a = left.get(i);
            Position b = right.get(i);
            if (!Objects.equals(a.getId(), b.getId())
                    || !Objects.equals(a.getAccountId(), b.getAccountId())
                    || !Objects.equals(a.getInstrumentId(), b.getInstrumentId())
                    || !Objects.equals(a.getTradeTaskId(), b.getTradeTaskId())
                    || !Objects.equals(a.getAllocationId(), b.getAllocationId())
                    || !Objects.equals(a.getLeverage(), b.getLeverage())
                    || (a.getQuantity() == null ? b.getQuantity() != null
                            : b.getQuantity() == null || a.getQuantity().compareTo(b.getQuantity()) != 0)) {
                return false;
            }
            String dirA = a.getDirection() == null || a.getDirection().isBlank()
                    ? "LONG"
                    : a.getDirection().trim().toUpperCase(Locale.ROOT);
            String dirB = b.getDirection() == null || b.getDirection().isBlank()
                    ? "LONG"
                    : b.getDirection().trim().toUpperCase(Locale.ROOT);
            if (!dirA.equals(dirB)) {
                return false;
            }
        }
        return true;
    }

    // —— 归档 / 删除（需求 §5.6） ——

    /** 归档：有开启中的交易不行，要先关闭。 */
    @Transactional
    public TradeTaskView archive(AuthUserPrincipal principal, String publicId) {
        TradeTask task = queryService.requireOwned(principal.getUserId(), publicId);
        if (task.isEnabled()) {
            throw conflict("开启中的交易要先关闭再归档");
        }
        task.setArchived(true);
        task.touch();
        logRepository.save(TradeTaskLog.of(task.getId(), task.getUserId(), TradeTaskLog.EVENT_ARCHIVED, "归档交易"));
        return queryService.viewOf(task);
    }

    @Transactional
    public TradeTaskView unarchive(AuthUserPrincipal principal, String publicId) {
        TradeTask task = queryService.requireOwned(principal.getUserId(), publicId);
        task.setArchived(false);
        task.touch();
        logRepository.save(TradeTaskLog.of(task.getId(), task.getUserId(), TradeTaskLog.EVENT_UNARCHIVED, "取消归档"));
        return queryService.viewOf(task);
    }

    /**
     * 删除：开启中的交易要先关闭（接口层兜底，前端已隐藏入口）；有信号 / 计划 / 订单 / 影子记录
     * 409（只能归档）。releaseAllocation=true 且该桶不被其它交易使用、无持仓与在途计划时一并删除
     * 资金桶，否则保留。订阅复位 OFF 并保留。
     */
    @Transactional
    public void delete(AuthUserPrincipal principal, String publicId, boolean releaseAllocation) {
        Long userId = principal.getUserId();
        TradeTask initial = queryService.requireOwned(userId, publicId);
        long taskId = initial.getId();
        List<ExecutionBucketGate.BucketKey> gateKeys;
        try {
            ExecutionBucketKeyResolver.TaskScope initialScope = bucketKeyResolver.findTaskScope(taskId)
                    .orElseThrow(() -> new ExecutionBucketKeyResolver.KeyResolutionException(
                            "TASK_CHANGED", "交易不存在或已删除"));
            gateKeys = bucketKeyResolver.resolveDisableOrDeleteKeys(initialScope);
        } catch (ExecutionBucketKeyResolver.KeyResolutionException ex) {
            throw new ApiException(ErrorCode.CONFLICT, HttpStatus.CONFLICT, ex.code())
                    .withMessageZh(ex.messageZh());
        }
        bucketGate.lockAll(gateKeys);
        entityManager.flush();
        entityManager.clear();
        TradeTask task = taskRepository.findById(taskId)
                .orElseThrow(() -> new jakarta.persistence.EntityNotFoundException(
                        "trade_task " + taskId + " 不存在或已被删除"));
        // F-07：取得资金桶门后再锁交易行（第一处业务行锁）。
        tradeTaskLock.lock(task);
        try {
            ExecutionBucketKeyResolver.TaskScope freshScope = bucketKeyResolver.findTaskScope(taskId)
                    .orElseThrow(() -> new ExecutionBucketKeyResolver.KeyResolutionException(
                            "TASK_CHANGED", "交易不存在或已删除"));
            List<ExecutionBucketGate.BucketKey> freshKeys =
                    bucketKeyResolver.resolveDisableOrDeleteKeys(freshScope);
            if (!new java.util.TreeSet<>(gateKeys).containsAll(freshKeys)) {
                throw new ApiException(ErrorCode.CONFLICT, HttpStatus.CONFLICT, "BUCKET_CHANGED")
                        .withMessageZh("交易资金桶归属在等待期间发生变化，请重试");
            }
        } catch (ExecutionBucketKeyResolver.KeyResolutionException ex) {
            throw new ApiException(ErrorCode.CONFLICT, HttpStatus.CONFLICT, ex.code())
                    .withMessageZh(ex.messageZh());
        }
        // R29 F-61/C7：存在真实交易保护与审计记录时拒绝硬删（只能归档），不删任何行。
        if (protectionRepository.existsByTradeTaskId(task.getId())) {
            throw new ApiException(
                            ErrorCode.CONFLICT,
                            HttpStatus.CONFLICT,
                            "PROTECTION_HISTORY_PRESENT")
                    .withMessageZh("存在真实交易的保护与审计记录，只能归档不能删除");
        }
        // 开启中的交易不能直接删：与「归档要先关闭」一致；直接删会留下
        // 仍显示「自动」的执行模式残留（删除不走 disable 的复位流程）
        if (task.isEnabled()) {
            throw new ApiException(
                    ErrorCode.CONFLICT,
                    HttpStatus.CONFLICT,
                    "Enabled trade task must be closed before deleting")
                    .withMessageZh("开启中的交易要先关闭再删除");
        }
        if (signalRepository.existsBySubscriptionId(task.getSubscriptionId())
                || planRepository.existsBySubscriptionId(task.getSubscriptionId())
                || planRepository.existsByTradeTaskId(task.getId())
                || orderRepository.existsByTradeTaskId(task.getId())
                || shadowOrderRepository.existsByTradeTaskId(task.getId())) {
            throw conflict("该交易已有运行记录，只能归档，不能删除");
        }

        StrategySubscription subscription = subscriptionRepository.findById(task.getSubscriptionId())
                .orElseThrow(() -> notFound("订阅不存在"));
        subscription.setExecutionJson(ExecutionConfigFactory.defaultOff());
        subscription.setStatus(SUBSCRIPTION_STATUS_PAUSED);
        subscription.setUpdatedAt(Instant.now());
        subscriptionRepository.save(subscription);
        Strategy strategy = strategyRepository.findById(task.getStrategyId()).orElse(null);
        if (strategy != null) {
            strategyNotifyPublisher.publish(strategy.getPublicId(), strategy.getStatus());
        }

        StrategyAllocation allocation = task.getAllocationId() == null
                ? null
                : allocationRepository.findById(task.getAllocationId()).orElse(null);
        taskRepository.delete(task);
        taskRepository.flush();

        // 交易删除后该桶不再被任何交易引用、无持仓与在途计划时一并删除
        if (releaseAllocation && allocation != null
                && taskRepository.countByAllocationId(allocation.getId()) == 0
                && positionRepository.countOpenByAllocation(allocation.getId()) == 0
                && planRepository.countActiveByAllocation(allocation.getId()) == 0) {
            allocationRepository.delete(allocation);
        }
    }

    // —— 批量恢复（需求 §6 Q-7） ——

    /**
     * 按原因批量恢复某账户下暂停的交易：每个交易独立事务，单个失败不影响其它。
     * 目前 reason 只支持 ACCOUNT_FROZEN（解冻不自动恢复，由用户显式触发）。
     *
     * <p>F-11：候选清单在逐笔事务之前选取，可能已被并发关闭、恢复或删除。每笔事务在账户咨询锁与
     * 交易行锁内按最新状态复核资格（{@link #doEnable} 的 {@code resumeOnlyIfReason}）：
     * 失效候选直接跳过——不计入 {@code resumed}，不进 {@code failed}，不写任何状态或日志；
     * 候选在取锁前已删除（{@code requireOwned} 抛 NOT_FOUND 且交易已不存在）同样按跳过处理；
     * 其余异常仍记入 {@code failed}。
     */
    public ResumeByReasonResponse resumeByReason(AuthUserPrincipal principal, ResumeByReasonRequest request) {
        if (!TradeTask.REASON_ACCOUNT_FROZEN.equals(request.reason())) {
            throw validation("reason 目前只支持 ACCOUNT_FROZEN");
        }
        Account account = accountRepository
                .findByPublicIdAndUserId(parseUuid(request.accountPublicId(), "accountPublicId"),
                        principal.getUserId())
                .orElseThrow(() -> notFound("账户不存在"));
        List<TradeTask> suspended = taskRepository
                .findByAccountIdAndEnabledTrue(account.getId()).stream()
                .filter(t -> request.reason().equals(t.getSuspendedReason()))
                .toList();
        int resumed = 0;
        List<ResumeByReasonResponse.FailedTask> failed = new ArrayList<>();
        for (TradeTask task : suspended) {
            try {
                Optional<EnableTradeTaskResponse> result = transactionTemplate.execute(status ->
                        doEnable(principal, task.getPublicId().toString(), null, request.reason()));
                if (result == null || result.isEmpty()) {
                    continue; // 候选已失效（已关闭 / 已恢复 / 已删除）：跳过，不计成功也不记失败
                }
                EnableTradeTaskResponse response = result.get();
                if (response.ok()) {
                    resumed++;
                } else {
                    failed.add(new ResumeByReasonResponse.FailedTask(task.getPublicId(), response.failures()));
                }
            } catch (ApiException ex) {
                if (ex.getCode() == ErrorCode.NOT_FOUND
                        && taskRepository.findByPublicId(task.getPublicId()).isEmpty()) {
                    // 选取后、取锁前交易已被删除：requireOwned 在事务开头抛 NOT_FOUND，按跳过处理
                    log.info("交易 {} 批量恢复跳过：交易已删除", task.getPublicId());
                } else {
                    log.warn("交易 {} 批量恢复失败：{}", task.getPublicId(), ex.getMessage());
                    failed.add(new ResumeByReasonResponse.FailedTask(task.getPublicId(), List.of(
                            failure("RESUME_FAILED", "恢复失败：" + ex.getMessage(), "请检查账户与策略状态后重试"))));
                }
            } catch (RuntimeException ex) {
                log.warn("交易 {} 批量恢复失败：{}", task.getPublicId(), ex.getMessage());
                failed.add(new ResumeByReasonResponse.FailedTask(task.getPublicId(), List.of(
                        failure("RESUME_FAILED", "恢复失败：" + ex.getMessage(), "请检查账户与策略状态后重试"))));
            }
        }
        return new ResumeByReasonResponse(resumed, failed);
    }

    // —— 存量懒迁移（需求 §5.9 T7） ——

    /**
     * 幂等导入：对当前用户每个「ACTIVE 且 execution_json.mode ∈ {PAPER, LIVE} 且绑定账户、
     * 且没有对应交易」的订阅生成 IMPORTED 交易。独立事务逐条执行，失败只记日志不阻断查询。
     */
    public void importExistingSafely(AuthUserPrincipal principal) {
        Long userId = principal.getUserId();
        for (StrategySubscription subscription : subscriptionRepository.findByUserIdOrderByUpdatedAtDesc(userId)) {
            try {
                Boolean created = transactionTemplate.execute(status ->
                        importSubscription(userId, subscription.getId()));
                if (Boolean.TRUE.equals(created)) {
                    log.info("订阅 {} 已懒迁移为 IMPORTED 交易", subscription.getPublicId());
                }
            } catch (RuntimeException ex) {
                log.warn("订阅 {} 懒迁移失败（不阻断查询）：{}", subscription.getPublicId(), ex.getMessage());
            }
        }
    }

    /**
     * 第 11 轮（F-10）：冻结事务内把该账户下仍处于运行状态、但尚无交易行的存量订阅导入为
     * 「已暂停（ACCOUNT_FROZEN）」的 IMPORTED 交易并写 IMPORTED + SUSPENDED 日志，使冻结约束在
     * 交易表上留下持久记录（解冻后首次列表或轮询前也不会恢复自动运行）。
     *
     * <p>调用方（{@code AccountManagementService.freeze}）已持有账户咨询锁并刷新账户、且已按 id
     * 升序锁定既有开启交易行，账户状态尚未改为 FROZEN；本方法不取锁、不刷新账户、不建资金桶，
     * 只做只读解析与建单。过滤条件与懒导入完全一致（ACTIVE、mode ∈ {PAPER,LIVE}、绑定账户归属
     * 当前用户、且没有交易行），并只处理绑定到传入账户的订阅。遇到并发创建导致的唯一键冲突
     * （{@code uq_trade_tasks_subscription}）转成 409 {@code CONFLICT}「交易正在被并发创建，请刷新后
     * 重试冻结」（与 {@code create} 的处理一致）；其它异常保持上抛。任一失败都由冻结事务整体回滚
     * （全有或全无）。必须在写事务中调用（{@code MANDATORY}）。
     */
    /**
     * F-34：冻结入口在取 accountMembershipLock / tradeTaskLock 之前预先取得所有可能导入订阅的
     * 资金桶门（只做无锁标量扫描），并复核候选键集合未变化；内部 createImportedTask 只能使用
     * 已持有的门键，出现新键失败关闭。
     */
    public void lockImportGatesForFreeze(Long userId, Account account) {
        List<ExecutionBucketGate.BucketKey> gates = scanImportKeysForFreeze(userId, account.getId());
        if (gates.isEmpty()) {
            // 无待导入候选时也必须取得账户门（冻结会改账户状态并撤单），覆盖零桶账户。
            bucketGate.lockAccount(account.getId());
        } else {
            // lockAll 隐式派生同账户账户门并先取得；保持 spy 在取门前暂停的兼容性。
            bucketGate.lockAll(gates);
        }
        List<ExecutionBucketGate.BucketKey> fresh = scanImportKeysForFreeze(userId, account.getId());
        if (!new java.util.TreeSet<>(gates).containsAll(fresh)) {
            throw conflict("交易导入归属在等待期间发生变化，请重试冻结");
        }
    }

    private List<ExecutionBucketGate.BucketKey> scanImportKeysForFreeze(Long userId, long accountId) {
        java.util.Set<ExecutionBucketGate.BucketKey> keys = new java.util.TreeSet<>();
        for (ExecutionBucketKeyResolver.SubscriptionImportRow row
                : bucketKeyResolver.findSubscriptionImportRows(userId)) {
            if (row.existingTaskId() != null
                    || row.accountPublicIdRaw() == null
                    || row.accountPublicIdRaw().isBlank()) {
                continue;
            }
            UUID accountPublicId;
            try {
                accountPublicId = UUID.fromString(row.accountPublicIdRaw().trim());
            } catch (IllegalArgumentException ex) {
                continue;
            }
            ExecutionBucketKeyResolver.AccountRef ref =
                    bucketKeyResolver.findOwnedAccountRef(accountPublicId, userId).orElse(null);
            if (ref == null || !Objects.equals(ref.id(), accountId)) {
                continue;
            }
            String mode = row.mode() == null ? "" : row.mode().trim().toUpperCase(Locale.ROOT);
            if (!"PAPER".equals(mode) && !"LIVE".equals(mode)) {
                continue;
            }
            Long explicitAllocationId = allocationIdFromPublicIdRaw(
                    userId, row.allocationPublicIdRaw());
            keys.addAll(bucketKeyResolver.resolveImportKeys(
                    accountId, row.strategyId(), explicitAllocationId));
        }
        // 仅当用户存在尚无 trade_task 的订阅时，才条件性并入这些订阅的规范键与该账户现有桶键，
        // 以覆盖旧入口并发把 OFF/未绑定订阅改为可导入并补写 allocationPublicId 的情形；
        // 所有订阅都已有 task（r9 等）时保持原候选键集合，不额外持有账户全部门。
        List<Long> noTaskStrategyIds =
                bucketKeyResolver.findNoTaskSubscriptionStrategyIds(userId);
        if (!noTaskStrategyIds.isEmpty()) {
            keys.addAll(bucketKeyResolver.resolveAccountKeys(accountId));
            for (Long strategyId : noTaskStrategyIds) {
                if (strategyId != null && strategyId > 0) {
                    keys.add(new ExecutionBucketGate.BucketKey(accountId, strategyId));
                }
            }
        }
        return List.copyOf(keys);
    }

    private Long allocationIdFromPublicIdRaw(Long userId, String raw) {
        if (raw == null || raw.isBlank()) {
            return null;
        }
        try {
            UUID publicId = UUID.fromString(raw.trim());
            return bucketKeyResolver.findAllocationOwnerByPublicId(publicId, userId)
                    .map(ExecutionBucketKeyResolver.AllocationOwner::id)
                    .orElse(null);
        } catch (IllegalArgumentException ex) {
            return null;
        }
    }

    private List<ExecutionBucketGate.BucketKey> importKeysForCandidate(
            Long userId, Account account, StrategySubscription subscription, Map<String, Object> execution) {
        Long explicitAllocationId = allocationIdFromPublicIdRaw(
                userId, execution == null || execution.get("allocationPublicId") == null
                        ? null
                        : String.valueOf(execution.get("allocationPublicId")));
        return bucketKeyResolver.resolveImportKeys(
                account.getId(), subscription.getStrategyId(), explicitAllocationId);
    }

    @Transactional(propagation = Propagation.MANDATORY)
    public int importRunningSubscriptionsOnFreeze(Long userId, Account account) {
        int created = 0;
        for (StrategySubscription subscription : subscriptionRepository.findByUserIdOrderByUpdatedAtDesc(userId)) {
            ImportCandidate candidate = resolveImportCandidate(userId, subscription);
            if (candidate == null || !account.getId().equals(candidate.account().getId())) {
                continue;
            }
            if (taskRepository.existsBySubscriptionId(subscription.getId())) {
                continue;
            }
            try {
                createImportedTask(userId, candidate, true);
            } catch (DataIntegrityViolationException ex) {
                throw conflict("交易正在被并发创建，请刷新后重试冻结");
            }
            created++;
        }
        return created;
    }

    /**
     * 单个订阅的导入（独立事务内执行）：返回是否创建。
     *
     * <p>F-10：导入会把交易直接置为开启（{@code enabled=true}），属于「进入开启状态」的入口之一，
     * 必须与同账户的冻结、开启、恢复按账户串行，并在锁内按最新已提交的账户状态继承暂停：
     * 账户冻结期间首次导入的交易为「已暂停（ACCOUNT_FROZEN）」（{@code enabled=true} +
     * {@code suspendedReason=ACCOUNT_FROZEN}，日志 IMPORTED 后追加一条 SUSPENDED），解冻后仍需
     * 用户显式恢复（resume-by-reason）才会运行。锁前只做普通只读解析（不写任何数据、也不做
     * 交易是否已存在的快路径判断），账户咨询锁是本事务的第一把锁；取锁并刷新账户后复核订阅
     * 是否已被并发导入或已在冻结事务中导入（幂等）。
     */
    private boolean importSubscription(Long userId, Long subscriptionId) {
        StrategySubscription subscription = subscriptionRepository.findById(subscriptionId).orElse(null);
        if (subscription == null || !userId.equals(subscription.getUserId())) {
            return false;
        }
        ImportCandidate candidate = resolveImportCandidate(userId, subscription);
        if (candidate == null) {
            return false;
        }
        Account account = candidate.account();
        // F-34：导入写 task.allocation_id/启用状态前先取规范桶门（无业务行锁/写）。
        List<ExecutionBucketGate.BucketKey> gateKeys =
                importKeysForCandidate(userId, account, subscription, candidate.execution());
        bucketGate.lockAll(gateKeys);
        entityManager.flush();
        entityManager.clear();
        subscription = subscriptionRepository.findById(subscriptionId).orElse(null);
        if (subscription == null || !userId.equals(subscription.getUserId())) {
            return false;
        }
        candidate = resolveImportCandidate(userId, subscription);
        if (candidate == null) {
            return false;
        }
        account = candidate.account();
        List<ExecutionBucketGate.BucketKey> freshKeys =
                importKeysForCandidate(userId, account, subscription, candidate.execution());
        if (!new java.util.TreeSet<>(gateKeys).containsAll(freshKeys)) {
            throw conflict("交易导入归属在等待期间发生变化，请重试");
        }
        // F-10：账户咨询锁必须在业务行锁之前（门已先行取得）；取锁后刷新账户并复核幂等。
        accountMembershipLock.lock(account.getId());
        accountMembershipLock.refresh(account);
        if (taskRepository.existsBySubscriptionId(subscriptionId)) {
            return false;
        }
        boolean frozen = Account.STATUS_FROZEN.equals(account.getStatus());
        createImportedTask(userId, candidate, frozen);
        return true;
    }

    /** 只读解析导入候选：存活订阅、运行中的执行配置与绑定账户；不写任何数据、不取锁。 */
    private ImportCandidate resolveImportCandidate(Long userId, StrategySubscription subscription) {
        Map<String, Object> execution = subscription.getExecutionJson();
        String mode = execution == null ? "OFF" : String.valueOf(execution.getOrDefault("mode", "OFF"))
                .toUpperCase(Locale.ROOT);
        if (!"ACTIVE".equals(subscription.getStatus()) || !"PAPER".equals(mode) && !"LIVE".equals(mode)) {
            return null;
        }
        String accountPublicIdRaw = execution == null
                ? null
                : String.valueOf(execution.get("accountPublicId"));
        if (accountPublicIdRaw == null || accountPublicIdRaw.isBlank()) {
            return null;
        }
        UUID accountPublicId;
        try {
            accountPublicId = UUID.fromString(accountPublicIdRaw.trim());
        } catch (IllegalArgumentException ex) {
            return null;
        }
        Account account = accountRepository.findByPublicIdAndUserId(accountPublicId, userId).orElse(null);
        if (account == null) {
            return null; // 账户已不存在：跳过
        }
        return new ImportCandidate(subscription, execution, account);
    }

    private record ImportCandidate(
            StrategySubscription subscription, Map<String, Object> execution, Account account) {
    }

    /**
     * 按候选创建 IMPORTED 交易并落日志（调用方负责幂等复核与冻结状态判定）：
     * {@code frozen=true} 时保留开启意图并置 {@code suspendedReason=ACCOUNT_FROZEN}，
     * IMPORTED 后追加 SUSPENDED 日志，必须由用户显式恢复才会运行。
     */
    private void createImportedTask(Long userId, ImportCandidate candidate, boolean frozen) {
        StrategySubscription subscription = candidate.subscription();
        Map<String, Object> execution = candidate.execution();
        Account account = candidate.account();

        // F-34：task.allocation_id 映射写入必须在已持有的规范桶门内（外层统一取门或懒导入先取门）。
        bucketGate.assertHeld(importKeysForCandidate(userId, account, subscription, execution));

        // 金额与占额方式（需求 §5.3）：execution_json 有 maxNotional → 子额度型、amount=maxNotional；
        // 没有 → 整桶型（不占子额度、恢复后不新增名义上限），金额回退：桶金额 →（现金 − 已分配合计，
        // 大于 0 时）→ 现金 → 1
        StrategyAllocation allocation = resolveImportAllocation(execution, userId, account, subscription);
        boolean sharedBucket;
        BigDecimal amount;
        BigDecimal maxNotional = parseDecimalOr(
                execution == null ? null : execution.get("maxNotional"), null);
        if (maxNotional != null && maxNotional.signum() > 0) {
            sharedBucket = false;
            amount = maxNotional;
        } else {
            sharedBucket = true;
            if (allocation != null
                    && allocation.getAllocatedAmount() != null
                    && allocation.getAllocatedAmount().signum() > 0) {
                amount = allocation.getAllocatedAmount();
            } else {
                BigDecimal cash = account.getCash() == null ? BigDecimal.ZERO : account.getCash();
                BigDecimal allocatedSum = allocationRepository.sumAllocatedByAccount(account.getId());
                if (allocatedSum == null) {
                    allocatedSum = BigDecimal.ZERO;
                }
                BigDecimal unallocated = cash.subtract(allocatedSum);
                if (unallocated.signum() > 0) {
                    amount = unallocated;
                } else if (cash.signum() > 0) {
                    amount = cash;
                } else {
                    amount = BigDecimal.ONE;
                }
            }
        }

        // 执行方式：解析出的执行模式 AUTO / AUTO_LIMITED → AUTO，否则 MANUAL
        String resolved = executionModeService
                .resolve(account.getId(), subscription.getStrategyId(), subscription.getInstrumentId())
                .getMode();
        String executionMode = "AUTO".equals(resolved) || "AUTO_LIMITED".equals(resolved)
                ? TradeTask.MODE_AUTO
                : TradeTask.MODE_MANUAL;

        Strategy strategy = strategyRepository.findById(subscription.getStrategyId()).orElse(null);
        String name = defaultName(
                strategy == null ? "导入交易" : strategy.getName(),
                subscription.getInstrumentId(),
                subscription.getBarInterval());
        TradeTask task = TradeTask.of(
                UUID.randomUUID(), userId, name, account.getId(), subscription.getStrategyId(),
                subscription.getId(), subscription.getInstrumentId(), subscription.getBarInterval(),
                amount.signum() > 0 ? amount : BigDecimal.ONE, executionMode, TradeTask.ORIGIN_IMPORTED);
        task.setEnabled(true);
        if (frozen) {
            // F-10：冻结期间首次导入为「已暂停」：保留开启意图，但必须由用户显式恢复才会运行。
            task.setSuspendedReason(TradeTask.REASON_ACCOUNT_FROZEN);
        }
        task.setAllocationId(allocation == null ? null : allocation.getId());
        task.setSharedBucket(sharedBucket);
        taskRepository.saveAndFlush(task);
        logRepository.save(TradeTaskLog.of(
                task.getId(), userId, TradeTaskLog.EVENT_IMPORTED,
                "由已有的订阅执行配置导入（策略 × 标的 × 周期 " + subscription.getInstrumentId()
                        + " @" + subscription.getBarInterval() + "）"));
        if (frozen) {
            logRepository.save(TradeTaskLog.warn(
                    task.getId(), userId, TradeTaskLog.EVENT_SUSPENDED,
                    "账户已冻结，交易暂停（原因 ACCOUNT_FROZEN）"));
        }
    }

    private StrategyAllocation resolveImportAllocation(
            Map<String, Object> execution, Long userId, Account account, StrategySubscription subscription) {
        Object allocationRawObj = execution == null ? null : execution.get("allocationPublicId");
        if (allocationRawObj != null && !String.valueOf(allocationRawObj).isBlank()) {
            try {
                StrategyAllocation byPublicId = allocationRepository
                        .findByPublicIdAndUserId(UUID.fromString(String.valueOf(allocationRawObj).trim()), userId)
                        .orElse(null);
                if (byPublicId != null) {
                    return byPublicId;
                }
            } catch (IllegalArgumentException ex) {
                // allocationPublicId 非法：回退按账户 × 策略找桶
            }
        }
        return allocationRepository
                .findByAccountIdAndStrategyId(account.getId(), subscription.getStrategyId())
                .orElse(null);
    }

    // —— 内部工具 ——

    /**
     * 订阅执行配置（开启与「开启中的 patch 改金额」共用）：mode + accountPublicId +
     * allocationPublicId +（子额度型时）maxNotional。模拟账户走工厂复用其校验；
     * 实盘账户直接构造，不带 connectionPublicId（不要求连接 ACTIVE，也不让旧链路拿它下真单）。
     * {@code maxNotional} 传 null = 整桶型，不写名义上限。
     */
    private Map<String, Object> buildExecutionJson(
            AuthUserPrincipal principal,
            Account account,
            Strategy strategy,
            StrategyAllocation bucket,
            String maxNotional) {
        if (MODE_LIVE.equals(account.getMode())) {
            Map<String, Object> executionJson = new LinkedHashMap<>();
            executionJson.put("mode", MODE_LIVE);
            executionJson.put("accountPublicId", account.getPublicId().toString());
            executionJson.put("allocationPublicId", bucket.getPublicId().toString());
            if (maxNotional != null) {
                executionJson.put("maxNotional", maxNotional);
            }
            return executionJson;
        }
        return executionConfigFactory.fromRequest(
                principal,
                strategy.getAssetClass(),
                strategy.getId(),
                new UpdateExecutionRequest(
                        MODE_PAPER,
                        account.getPublicId().toString(),
                        null,
                        null,
                        bucket.getPublicId().toString(),
                        maxNotional));
    }

    /** 同键订阅：已存在则复用（被其它交易占用 409），不存在则新建（PAUSED / OFF）。 */
    private StrategySubscription acquireSubscription(
            Long userId, Strategy strategy, String instrumentId, String interval) {
        StrategySubscription existing = subscriptionRepository
                .findFirstByStrategyIdAndInstrumentIdAndBarInterval(strategy.getId(), instrumentId, interval)
                .orElse(null);
        if (existing != null) {
            if (taskRepository.existsBySubscriptionId(existing.getId())) {
                throw conflict("该策略、标的与周期已被另一个交易使用");
            }
            return existing;
        }
        Instant now = Instant.now();
        StrategySubscription subscription = new StrategySubscription(
                UUID.randomUUID(), strategy.getId(), userId, instrumentId, interval,
                SUBSCRIPTION_STATUS_PAUSED, ExecutionConfigFactory.defaultOff(), now, now);
        return subscriptionRepository.saveAndFlush(subscription);
    }

    /**
     * 桶剩余额度（需求 §5.3）：桶金额 − Σ 同桶其它未归档的<b>子额度型</b>交易金额（排除本交易）。
     * 整桶型交易不占子额度，不计入。
     */
    private BigDecimal bucketRemaining(Long allocationId, Long selfId) {
        StrategyAllocation allocation = allocationRepository.findById(allocationId).orElse(null);
        if (allocation == null) {
            return BigDecimal.ZERO;
        }
        BigDecimal others = BigDecimal.ZERO;
        for (TradeTask other : taskRepository.findByAllocationIdAndArchivedFalse(allocationId)) {
            if (!other.getId().equals(selfId) && !other.isSharedBucket() && other.getAmount() != null) {
                others = others.add(other.getAmount());
            }
        }
        return allocation.getAllocatedAmount().subtract(others).max(BigDecimal.ZERO);
    }

    /** 开启中修改执行方式 / 限额参数后同步执行模式行。 */
    private void syncExecutionModeWhileEnabled(TradeTask task) {
        Account account = accountRepository.findById(task.getAccountId()).orElse(null);
        if (account == null) {
            return;
        }
        String resolvedMode = TradeTask.MODE_AUTO.equals(task.getExecutionMode())
                ? (task.getMaxNotionalPerOrder() == null && task.getMaxAutoOrdersPerDay() == null
                        ? ExecutionMode.Mode.AUTO.name()
                        : ExecutionMode.Mode.AUTO_LIMITED.name())
                : ExecutionMode.Mode.MANUAL.name();
        String syncMaxNotional = task.getMaxNotionalPerOrder() == null
                ? null
                : task.getMaxNotionalPerOrder().stripTrailingZeros().toPlainString();
        executionModeService.upsert(
                account,
                task.getStrategyId(),
                task.getInstrumentId(),
                resolvedMode,
                syncMaxNotional,
                syncMaxNotional == null,
                task.getMaxAutoOrdersPerDay(),
                true);
    }

    private Strategy requireOwnedStrategy(Long userId, String strategyPublicIdRaw) {
        Strategy strategy = strategyRepository
                .findByPublicIdAndUserId(parseUuid(strategyPublicIdRaw, "strategyPublicId"), userId)
                .orElseThrow(() -> notFound("策略不存在"));
        if (strategy.isPlatform()) {
            throw validation("平台内置策略只读，请先复制为我的策略");
        }
        return strategy;
    }

    private static String resolveName(String raw, Strategy strategy, String instrumentId, String interval) {
        if (raw != null && !raw.isBlank()) {
            String name = raw.trim();
            return name.length() > 64 ? name.substring(0, 64) : name;
        }
        return defaultName(strategy == null ? "交易" : strategy.getName(), instrumentId, interval);
    }

    /** 缺省名称「策略名 · 标的 · 周期」，截断到 64 字。 */
    private static String defaultName(String strategyName, String instrumentId, String interval) {
        String name = strategyName + " · " + instrumentId + " · " + interval;
        return name.length() > 64 ? name.substring(0, 64) : name;
    }

    private static BigDecimal parseAmount(String raw) {
        if (raw == null || raw.isBlank()) {
            throw validation("必须提供 amount（大于 0，最多 8 位小数）");
        }
        BigDecimal value;
        try {
            value = new BigDecimal(raw.trim());
        } catch (NumberFormatException ex) {
            throw validation("amount 必须是十进制数字字符串");
        }
        if (value.signum() <= 0) {
            throw validation("amount 必须 > 0");
        }
        if (value.stripTrailingZeros().scale() > MAX_AMOUNT_SCALE) {
            throw validation("amount 最多 8 位小数");
        }
        return value;
    }

    private static String parseExecutionMode(String raw) {
        String mode = raw == null || raw.isBlank() ? TradeTask.MODE_AUTO : raw.trim().toUpperCase(Locale.ROOT);
        if (!TradeTask.MODE_AUTO.equals(mode) && !TradeTask.MODE_MANUAL.equals(mode)) {
            throw validation("executionMode 必须是 AUTO 或 MANUAL");
        }
        return mode;
    }

    /** 真实执行意图：缺省/空白归一为 SHADOW；只接受 SHADOW、REAL。 */
    private static String parseExecutionChannel(String raw) {
        if (raw == null || raw.isBlank()) {
            return TradeTask.EXECUTION_CHANNEL_SHADOW;
        }
        String channel = raw.trim().toUpperCase(Locale.ROOT);
        if (!TradeTask.EXECUTION_CHANNEL_SHADOW.equals(channel)
                && !TradeTask.EXECUTION_CHANNEL_REAL.equals(channel)) {
            throw validation("executionChannel 必须是 SHADOW 或 REAL");
        }
        return channel;
    }

    private static String effectiveExecutionChannel(TradeTask task) {
        return task.getExecutionChannel() == null
                ? TradeTask.EXECUTION_CHANNEL_SHADOW
                : task.getExecutionChannel();
    }

    /**
     * 真实执行路由的结构校验（保存时）：REAL 要求连接存在、属于交易属主、绑定同一账户、
     * DEEPCOIN、MAINNET、ACTIVE，任一不满足 422 + 稳定原因码；SHADOW/NULL 清空连接。
     */
    private Long resolveExecutionRoute(
            Long userId, Long accountId, String executionChannel, String connectionPublicIdRaw) {
        if (!TradeTask.EXECUTION_CHANNEL_REAL.equals(executionChannel)) {
            return null;
        }
        UUID connectionPublicId = parseUuidOrNull(connectionPublicIdRaw);
        if (connectionPublicId == null) {
            throw routeRejected("ROUTE_CONNECTION_MISSING", "真实执行必须绑定执行连接");
        }
        Connection connection = connectionRepository
                .findByPublicId(connectionPublicId)
                .orElseThrow(() -> routeRejected("ROUTE_CONNECTION_MISSING", "执行连接不存在"));
        if (!userId.equals(connection.getUserId())) {
            throw routeRejected("ROUTE_CONNECTION_NOT_OWNED", "执行连接不属于当前用户");
        }
        if (connection.getAccountId() == null || !connection.getAccountId().equals(accountId)) {
            throw routeRejected("ROUTE_CONNECTION_ACCOUNT_MISMATCH", "执行连接绑定的账户与交易账户不一致");
        }
        if (!"DEEPCOIN".equalsIgnoreCase(connection.getVenue())) {
            throw routeRejected("ROUTE_CONNECTION_VENUE", "执行连接的交易所必须是 DEEPCOIN");
        }
        if (!"MAINNET".equalsIgnoreCase(connection.getNetwork())) {
            throw routeRejected("ROUTE_CONNECTION_NETWORK", "执行连接的网络必须是 MAINNET");
        }
        if (!"ACTIVE".equalsIgnoreCase(connection.getStatus())) {
            throw routeRejected("ROUTE_CONNECTION_NOT_ACTIVE", "执行连接尚未通过校验（状态须为 ACTIVE）");
        }
        return connection.getId();
    }

    private static ApiException routeRejected(String code, String messageZh) {
        return new ApiException(ErrorCode.VALIDATION_ERROR, HttpStatus.UNPROCESSABLE_ENTITY, code)
                .withMessageZh(messageZh + "（" + code + "）");
    }

    private static UUID parseUuidOrNull(String raw) {
        if (raw == null || raw.isBlank()) {
            return null;
        }
        try {
            return UUID.fromString(raw.trim());
        } catch (IllegalArgumentException ex) {
            return null;
        }
    }

    private static BigDecimal parseOptionalPct(String raw) {
        if (raw == null || raw.isBlank()) {
            return null;
        }
        BigDecimal value;
        try {
            value = new BigDecimal(raw.trim());
        } catch (NumberFormatException ex) {
            throw validation("riskPct 必须是十进制数字字符串");
        }
        if (value.signum() <= 0 || value.compareTo(MAX_RISK_PCT) > 0) {
            throw validation("riskPct 必须在 0–10 之间");
        }
        return value.setScale(4, java.math.RoundingMode.HALF_UP);
    }

    private static BigDecimal parseOptionalPositive(String raw, String field) {
        if (raw == null || raw.isBlank()) {
            return null;
        }
        BigDecimal value;
        try {
            value = new BigDecimal(raw.trim());
        } catch (NumberFormatException ex) {
            throw validation(field + " 必须是十进制数字字符串");
        }
        if (value.signum() <= 0) {
            throw validation(field + " 必须 > 0");
        }
        return value;
    }

    private static String validateNotes(String raw) {
        if (raw == null || raw.isBlank()) {
            return null;
        }
        String notes = raw.trim();
        if (notes.length() > 500) {
            throw validation("notes 长度不能超过 500 个字符");
        }
        return notes;
    }

    private static BigDecimal parseDecimalOr(Object raw, BigDecimal fallback) {
        if (raw == null || String.valueOf(raw).isBlank()) {
            return fallback;
        }
        try {
            return new BigDecimal(String.valueOf(raw).trim());
        } catch (NumberFormatException ex) {
            return fallback;
        }
    }

    private static String text(Object raw) {
        return raw instanceof String s ? s : (raw == null ? null : String.valueOf(raw));
    }

    /** 可选 ISO-8601 时间；空白 / null 表示清空。 */
    private static Instant parseOptionalInstant(String raw, String field) {
        if (raw == null || raw.isBlank()) {
            return null;
        }
        try {
            return Instant.parse(raw.trim());
        } catch (DateTimeParseException ex) {
            throw validation(field + " 必须是 ISO-8601 时间");
        }
    }

    private static UUID parseUuid(String raw, String field) {
        if (raw == null || raw.isBlank()) {
            throw validation(field + " 不能为空");
        }
        try {
            return UUID.fromString(raw.trim());
        } catch (IllegalArgumentException ex) {
            throw validation(field + " 必须是 UUID");
        }
    }

    private static EnableTradeTaskResponse.Failure failure(String code, String messageZh, String hintZh) {
        return new EnableTradeTaskResponse.Failure(code, messageZh, hintZh);
    }

    private static ApiException validation(String messageZh) {
        return new ApiException(ErrorCode.VALIDATION_ERROR, HttpStatus.BAD_REQUEST, messageZh)
                .withMessageZh(messageZh);
    }

    private static ApiException conflict(String messageZh) {
        return new ApiException(ErrorCode.CONFLICT, HttpStatus.CONFLICT, messageZh).withMessageZh(messageZh);
    }

    private static ApiException notFound(String messageZh) {
        return new ApiException(ErrorCode.NOT_FOUND, HttpStatus.NOT_FOUND, messageZh).withMessageZh(messageZh);
    }
}
