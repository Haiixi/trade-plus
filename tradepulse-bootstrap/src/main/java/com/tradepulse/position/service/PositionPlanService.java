package com.tradepulse.position.service;

import java.math.BigDecimal;
import java.time.Instant;
import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.Objects;
import java.util.UUID;

import org.springframework.beans.factory.annotation.Value;
import org.springframework.data.domain.PageRequest;
import org.springframework.http.HttpStatus;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;

import com.tradepulse.auth.repo.UserRepository;
import com.tradepulse.auth.security.AuthUserPrincipal;
import com.tradepulse.execution.ExecutionBucketGate;
import com.tradepulse.execution.ExecutionBucketKeyResolver;
import com.tradepulse.execution.RealExecutionPreflightService;
import com.tradepulse.marketdata.domain.InstrumentTradingFilter;
import com.tradepulse.marketdata.repo.InstrumentTradingFilterRepository;
import com.tradepulse.paper.domain.Account;
import com.tradepulse.paper.domain.Order;
import com.tradepulse.paper.domain.Position;
import com.tradepulse.paper.dto.request.CreateOrderRequest;
import com.tradepulse.paper.dto.response.OrderResponse;
import com.tradepulse.paper.repo.AccountRepository;
import com.tradepulse.paper.repo.PositionRepository;
import com.tradepulse.paper.service.PaperPositionService;
import com.tradepulse.paper.service.PaperService;
import com.tradepulse.permission.domain.PermissionPayload;
import com.tradepulse.permission.service.PermissionGate;
import com.tradepulse.permission.service.PermissionStateService;
import com.tradepulse.position.domain.Calculation;
import com.tradepulse.position.domain.ExecutionMode;
import com.tradepulse.position.domain.Decimals;
import com.tradepulse.position.domain.Layer;
import com.tradepulse.position.domain.Period;
import com.tradepulse.position.domain.PositionCalculator;
import com.tradepulse.position.domain.PositionPlan;
import com.tradepulse.position.domain.PositionTag;
import com.tradepulse.position.domain.RiskState;
import com.tradepulse.position.domain.RiskTier;
import com.tradepulse.position.domain.Side;
import com.tradepulse.position.domain.SizingInput;
import com.tradepulse.position.domain.StopMode;
import com.tradepulse.position.dto.request.CalculatePositionPlanRequest;
import com.tradepulse.position.dto.request.PrecheckRequest;
import com.tradepulse.position.dto.request.SavePlanRequest;
import com.tradepulse.position.dto.response.PlanViews;
import com.tradepulse.position.dto.response.PrecheckResponse;
import com.tradepulse.position.dto.response.PositionPlanCalculationResponse;
import com.tradepulse.position.dto.response.PositionPlanCalculationResponse.CheckView;
import com.tradepulse.position.dto.response.PositionPlanCalculationResponse.Computed;
import com.tradepulse.position.dto.response.PositionPlanCalculationResponse.InputEcho;
import com.tradepulse.position.dto.response.PositionPlanCalculationResponse.VerdictView;
import com.tradepulse.position.repo.PositionPlanRepository;
import com.tradepulse.position.repo.StrategyAllocationRepository;
import com.tradepulse.position.repo.PositionTagRepository;
import com.tradepulse.protection.service.PositionProtectionRegistrar;
import com.tradepulse.strategy.domain.Signal;
import com.tradepulse.strategy.repo.SignalRepository;
import com.tradepulse.trade.domain.TradeTask;
import com.tradepulse.web.ApiException;
import com.tradepulse.web.ErrorCode;

import jakarta.persistence.EntityManager;
import jakarta.persistence.PersistenceContext;
import lombok.RequiredArgsConstructor;
import lombok.extern.slf4j.Slf4j;
import tools.jackson.databind.json.JsonMapper;

/** 仓位计算与计划生命周期：计算 → 保存 → 审批 → 执行（设计 API §1）。 */
@Service
@RequiredArgsConstructor
@Slf4j
public class PositionPlanService {

    /** A 股一手股数：数量必须是 100 的整数倍（与执行引擎撮合规则一致，需求 §16.5）。 */
    private static final BigDecimal CN_LOT_SIZE = BigDecimal.valueOf(100);

    private final PositionPlanRepository planRepository;
    private final StrategyAllocationRepository allocationRepository;
    private final AccountRepository accountRepository;
    private final PositionRepository positionRepository;
    private final PositionTagRepository positionTagRepository;
    private final OrderTokenStore tokenStore;
    private final PaperService paperService;
    private final PaperPositionService paperPositionService;
    private final com.tradepulse.paper.repo.OrderRepository orderRepository;
    private final JsonMapper jsonMapper;
    private final ExecutionModeService executionModeService;
    private final RiskPrecheckService riskPrecheckService;
    private final RiskStateService riskStateService;
    private final PositionPlanReconciler planReconciler;
    private final AutoExecuteRejectionTracker rejectionTracker;
    private final ExecutionModeGuard executionModeGuard;
    private final UserRepository userRepository;
    private final SignalRepository signalRepository;
    private final PermissionStateService permissionStateService;
    private final PermissionGate permissionGate;
    private final InstrumentTradingFilterRepository tradingFilterRepository;
    private final TradePlanOpeningGuard openingGuard;
    private final ExecutionBucketGate bucketGate;
    private final ExecutionBucketKeyResolver bucketKeyResolver;
    private final PositionProtectionRegistrar protectionRegistrar;

    @PersistenceContext
    private EntityManager entityManager;

    /**
     * 审批有效期（小时）：审批时写入 {@code expires_at}，过期后不能执行、扫描置为 EXPIRED。
     * 字段注入（非构造参数）：单元测试直连构造时沿用默认 24。
     */
    @Value("${tradepulse.position.plan-ttl-hours:24}")
    private long planTtlHours = 24;

    /**
     * 需求 §6.1 第 6 条：连续 N 次自动单被风控拒绝后自动降级为 MANUAL 的阈值。
     * 字段注入（非构造参数）：单元测试直连构造时沿用默认 3。
     */
    @Value("${tradepulse.execution.auto-max-consecutive-rejections:3}")
    private int autoMaxConsecutiveRejections = 3;

    public PositionPlanCalculationResponse calculate(CalculatePositionPlanRequest request) {
        return toResponse(compute(request, null));
    }

    /**
     * R35-1：供信号计划轮询器（同包）在计划阶段核对收敛前后的完整计算结果。
     * 复用同一套 toInput / PositionCalculator 计算链（含规则行最小量、账户费率），不落库、不写副作用。
     */
    Calculation computeForPoller(CalculatePositionPlanRequest request, Account account) {
        return compute(request, account);
    }

    @Transactional
    public PlanViews.Plan save(Long userId, SavePlanRequest request) {
        if (request == null || request.plan() == null) {
            throw bad("plan 不能为空");
        }
        CalculatePositionPlanRequest calc = request.plan();
        Account account = requireAccount(userId, calc.accountPublicId());
        Calculation calculation = compute(calc, account);
        UUID zonePublicId = optionalUuid(calc.zonePublicId());
        String stopSource = stopSource(calc, zonePublicId);
        String inputJson = writeJson(inputMap(calculation, zonePublicId, stopSource));
        String computedJson = writeJson(computedMap(calculation));
        String verdictJson = writeJson(verdictMap(calculation));
        PositionPlan plan = PositionPlan.draft(
                userId,
                account.getId(),
                calc.instrumentId(),
                calculation.input().stopMode().name(),
                inputJson,
                computedJson,
                verdictJson);
        plan.setNote(request.note());
        plan.setZonePublicId(zonePublicId);
        plan.setStopSource(stopSource);
        return toView(planRepository.save(plan));
    }

    @Transactional(readOnly = true)
    public PlanViews.PlanList list(Long userId, String status, int page, int size) {
        var pageable = PageRequest.of(Math.max(page, 0), Math.min(Math.max(size, 1), 100));
        List<PositionPlan> plans = status == null || status.isBlank()
                ? planRepository.findByUserIdOrderByCreatedAtDesc(userId, pageable)
                : planRepository.findByUserIdAndStatusOrderByCreatedAtDesc(
                        userId, status.trim().toUpperCase(), pageable);
        return new PlanViews.PlanList(
                plans.stream().map(this::toView).toList(), Math.max(page, 0), pageable.getPageSize());
    }

    @Transactional(readOnly = true)
    public PlanViews.Plan get(Long userId, String publicId) {
        return toView(require(userId, publicId));
    }

    @Transactional
    public PlanViews.Plan approve(Long userId, String publicId) {
        PositionPlan plan = require(userId, publicId);
        if (plan.statusEnum() != PositionPlan.Status.DRAFT) {
            throw conflict("只有 DRAFT 计划可以审批，当前 " + plan.getStatus());
        }
        if (!verdictAllowed(plan)) {
            throw conflict("计划存在拦截项，不能审批");
        }
        plan.moveTo(PositionPlan.Status.APPROVED);
        markApproved(plan, userId);
        return toView(planRepository.save(plan));
    }

    /** 记录审批人与审批时间，并按 {@code tradepulse.position.plan-ttl-hours}（默认 24）写入过期时间。 */
    private void markApproved(PositionPlan plan, Long userId) {
        Instant now = Instant.now();
        plan.setApprovedBy(userId);
        plan.setApprovedAt(now);
        plan.setExpiresAt(now.plusSeconds(ttlHours() * 3600));
    }

    private long ttlHours() {
        return planTtlHours > 0 ? planTtlHours : 24;
    }

    @Transactional
    public PlanViews.Plan reject(Long userId, String publicId, String reason) {
        PositionPlan plan = require(userId, publicId);
        if (plan.statusEnum() != PositionPlan.Status.DRAFT) {
            throw conflict("只有 DRAFT 计划可以拒绝，当前 " + plan.getStatus());
        }
        plan.setNote(reason);
        plan.moveTo(PositionPlan.Status.REJECTED);
        return toView(planRepository.save(plan));
    }

    @Transactional
    public void delete(Long userId, String publicId) {
        PositionPlan plan = require(userId, publicId);
        PositionPlan.Status status = plan.statusEnum();
        if (status == PositionPlan.Status.EXECUTED || status == PositionPlan.Status.APPROVED) {
            throw conflict("已审批或已执行的计划不能删除");
        }
        planRepository.delete(plan);
    }

    /** 执行：过期校验 → 消费预检令牌 → 复核参数与风控状态 → PAPER 下单 → 打分仓标签 → 置为 EXECUTED。 */
    @Transactional
    public PlanViews.Plan execute(AuthUserPrincipal principal, String publicId, String orderToken) {
        return doExecute(principal, publicId, orderToken, false);
    }

    /**
     * 执行主体：{@code autoExecuted} 区分自动执行与人工确认执行（需求 §6.1 第 4 条）——
     * 只有 auto-execute（AUTO / AUTO_LIMITED）链路下单带 {@code autoExecuted=true} 标记。
     */
    private PlanViews.Plan doExecute(
            AuthUserPrincipal principal, String publicId, String orderToken, boolean autoExecuted) {
        // 1) 门前只做无锁读取 / 参数校验 / 内存令牌消费；不取得业务行锁、不写库。
        PositionPlan plan = require(principal.getUserId(), publicId);
        if (!statusAllowedForExecution(plan, autoExecuted)) {
            throw conflict(autoExecuted
                    ? "计划状态不允许自动执行：" + plan.getStatus()
                    : "计划未审批，当前 " + plan.getStatus());
        }
        if (isExpired(plan)) {
            // 旧行为在消费令牌前即返回过期冲突；R26-1 要求门前不写库，先取门再门内重读落 EXPIRED。
            return failExpiredPlanBeforeToken(principal, publicId, plan, autoExecuted);
        }
        OrderTokenStore.Token token = tokenStore.consume(orderToken, principal.getUserId());
        if (token == null) {
            throw new ApiException(ErrorCode.ORDER_TOKEN_INVALID, HttpStatus.BAD_REQUEST,
                    "预检令牌无效、已过期或已使用");
        }
        if (!token.accountId().equals(plan.getAccountId())) {
            throw new ApiException(ErrorCode.ORDER_TOKEN_INVALID, HttpStatus.BAD_REQUEST, "令牌与计划账户不匹配");
        }
        Map<?, ?> input = readJson(plan.getInput());
        Map<?, ?> computed = readJson(plan.getComputed());
        String planSide = String.valueOf(input.get("side"));
        BigDecimal planQty = decimalOf(computed.get("qty"));
        BigDecimal planEntry = decimalOf(input.get("entry"));
        // 令牌绑定预检参数：用极小数量过预检再放大执行在这里被拒绝（设计 §6）
        if (planQty == null || planEntry == null || !OrderTokenStore.matches(
                token, plan.getInstrumentId(), planSide, planQty, planEntry)) {
            throw new ApiException(ErrorCode.ORDER_TOKEN_INVALID, HttpStatus.BAD_REQUEST,
                    "令牌与计划订单参数不匹配，请用计划参数重新预检");
        }
        if (!verdictAllowed(plan)) {
            throw new ApiException(ErrorCode.RISK_LIMIT_BREACH, HttpStatus.UNPROCESSABLE_ENTITY,
                      "计划存在拦截项，不能执行" + (blockedSummary(plan) == null ? "" : "：" + blockedSummary(plan)));
        }

        // 2) 需求 A12 / B22：同资金桶、同标的已有反向持仓时「只平不开」。反向持仓的方向与计划方向
        // 相反；这种只平仓的执行不受熔断 / 冷静期拦截，也不取新的账户/桶门或任务锁。
        String planDirection = "SHORT".equalsIgnoreCase(planSide) ? "SHORT" : "LONG";
        String oppositeDirection = "SHORT".equalsIgnoreCase(planDirection) ? "LONG" : "SHORT";
        Position opposite = positionOfBucket(plan, oppositeDirection);
        if (opposite != null && opposite.getQuantity() != null && opposite.getQuantity().signum() > 0) {
            if (isExpired(plan)) {
                // 只平仓分支不取额外门/任务锁，允许独立事务先落 EXPIRED（外层事务因 409 回滚）
                planReconciler.expireImmediately(plan.getId());
                throw conflict("计划已过期（审批后 " + ttlHours() + " 小时内有效），请重新计算并审批");
            }
            Account closeAccount = accountRepository.findById(plan.getAccountId())
                    .orElseThrow(() -> new ApiException(
                            ErrorCode.NOT_FOUND, HttpStatus.NOT_FOUND, "账户不存在"));
            return executeReverseSignalCloseOnly(
                    principal, plan, closeAccount, opposite, planQty, input, autoExecuted);
        }

        // 3) 开仓路径：先无锁解析门键与下单参数；REAL 任务在取门前完成只读预检（录制交易所事实），
        //    门内不得再发起外部 HTTP。随后取得全部规范门（隐式账户门 + 桶门），清上下文并重读权威状态。
        TradeTask preTask = openingGuard.currentTradeTask(plan).orElse(null);
        List<ExecutionBucketGate.BucketKey> gateKeys;
        try {
            gateKeys = resolveOpeningGateKeys(plan, preTask);
        } catch (ExecutionBucketKeyResolver.KeyResolutionException ex) {
            throw conflictWithCode(ex.code(), ex.messageZh());
        }
        Account preAccount = accountRepository.findById(plan.getAccountId()).orElse(null);
        PlanOrderParams preParams = planOrderParams(plan, input, computed, preAccount, autoExecuted);
        RealExecutionPreflightService.RealExecutionPreflight preflight = null;
        if (isRealTask(preTask)) {
            preflight = paperService.preflightPlanOrder(
                    plan.getAccountId(),
                    plan.getInstrumentId(),
                    preParams.side(),
                    preParams.direction(),
                    preParams.quantity(),
                    preParams.price(),
                    preParams.leverage(),
                    autoExecuted,
                    preParams.strategyId(),
                    preParams.allocationId(),
                    preParams.tradeTaskId(),
                    preTask.getExecutionConnectionId(),
                    preParams.clientOrderId());
            if (preflight == null) {
                throw new ApiException(
                                ErrorCode.VALIDATION_ERROR,
                                HttpStatus.UNPROCESSABLE_ENTITY,
                                "REAL_ADMISSION_FAILED: UNKNOWN")
                        .withMessageZh("真实执行准入预检失败");
            }
        }
        bucketGate.lockAll(gateKeys);
        clearPersistenceContext();

        PositionPlan freshPlan = require(principal.getUserId(), publicId);
        if (!sameAttribution(plan, freshPlan)) {
            throw conflictWithCode("PLAN_CHANGED", "计划归属在等待期间发生变化，请重试");
        }
        if (!statusAllowedForExecution(freshPlan, autoExecuted)) {
            throw conflict(autoExecuted
                    ? "计划状态不允许自动执行：" + freshPlan.getStatus()
                    : "计划未审批，当前 " + freshPlan.getStatus());
        }
        if (isExpired(freshPlan)) {
            // 独立事务先落 EXPIRED（在门内执行，门前不写库）：外层事务因 409 回滚，状态变更必须保留
            planReconciler.expireImmediately(freshPlan.getId());
            throw conflict("计划已过期（审批后 " + ttlHours() + " 小时内有效），请重新计算并审批");
        }
        Map<?, ?> freshInput = readJson(freshPlan.getInput());
        Map<?, ?> freshComputed = readJson(freshPlan.getComputed());
        String freshPlanSide = String.valueOf(freshInput.get("side"));
        BigDecimal freshPlanQty = decimalOf(freshComputed.get("qty"));
        BigDecimal freshPlanEntry = decimalOf(freshInput.get("entry"));
        Account freshAccount = accountRepository.findById(freshPlan.getAccountId()).orElse(null);
        PlanOrderParams freshParams =
                planOrderParams(freshPlan, freshInput, freshComputed, freshAccount, autoExecuted);
        if (!samePlanOrderParams(preParams, freshParams)) {
            throw conflictWithCode("PLAN_CHANGED", "计划参数在等待期间发生变化，请重试");
        }
        if (freshPlanQty == null || freshPlanEntry == null || !OrderTokenStore.matches(
                token, freshPlan.getInstrumentId(), freshPlanSide, freshPlanQty, freshPlanEntry)) {
            throw new ApiException(ErrorCode.ORDER_TOKEN_INVALID, HttpStatus.BAD_REQUEST,
                    "令牌与计划订单参数不匹配，请用计划参数重新预检");
        }
        TradeTask freshTask = openingGuard.currentTradeTask(freshPlan).orElse(null);
        if (!samePreflightTask(preTask, freshTask)) {
            throw conflictWithCode("PLAN_CHANGED", "计划关联交易在等待期间发生变化，请重试");
        }
        if (isRealTask(freshTask) && preflight == null) {
            throw conflictWithCode("PLAN_CHANGED", "真实执行预检缺失，请重新执行");
        }
        List<ExecutionBucketGate.BucketKey> freshGateKeys;
        try {
            freshGateKeys = resolveOpeningGateKeys(freshPlan, freshTask);
        } catch (ExecutionBucketKeyResolver.KeyResolutionException ex) {
            throw conflictWithCode(ex.code(), ex.messageZh());
        }
        if (!new java.util.TreeSet<>(gateKeys).containsAll(freshGateKeys)) {
            throw conflictWithCode("PLAN_BUCKET_CHANGED", "计划资金桶归属在等待期间发生变化，请重试");
        }
        String freshDirection = freshParams.direction();
        String freshOppositeDirection = "SHORT".equalsIgnoreCase(freshDirection) ? "LONG" : "SHORT";
        Position freshOpposite = positionOfBucket(freshPlan, freshOppositeDirection);
        if (freshOpposite != null && freshOpposite.getQuantity() != null
                && freshOpposite.getQuantity().signum() > 0) {
            throw conflictWithCode("PLAN_POSITION_CHANGED", "反向持仓在等待期间发生变化，请重试");
        }

        // 门后重读权威风控 / 权限 / 账户 / 守卫状态并重新决策（RISK_LIMIT_BREACH 语义同前）。
        RiskState state = riskStateService.stateOf(freshPlan.getAccountId());
        String blocked = state.killed()
                ? "账户已熔断：" + state.getKillReason()
                : riskStateService.inCooldown(state) ? "冷静期至 " + state.getCooldownUntil() : null;
        if (!verdictAllowed(freshPlan)) {
            throw new ApiException(ErrorCode.RISK_LIMIT_BREACH, HttpStatus.UNPROCESSABLE_ENTITY,
                    "计划存在拦截项，不能执行" + (blockedSummary(freshPlan) == null ? "" : "：" + blockedSummary(freshPlan)));
        }
        if (blocked != null) {
            throw new ApiException(ErrorCode.RISK_LIMIT_BREACH, HttpStatus.UNPROCESSABLE_ENTITY,
                    blocked + "，不能执行计划");
        }
        Account account = freshAccount != null
                ? freshAccount
                : accountRepository.findById(freshPlan.getAccountId())
                        .orElseThrow(() -> new ApiException(
                                ErrorCode.NOT_FOUND, HttpStatus.NOT_FOUND, "账户不存在"));
        // B31：仅开新仓受权限闸门约束；上面的反向只平仓不受影响。
        ensurePermissionAllows(freshPlan);
        // F-07：门后调用开仓守卫（此时才锁定 trade_task 行，顺序为账户/桶门 → 业务行锁）。
        String openingBlock = openingGuard.openingBlockReason(freshPlan).orElse(null);
        if (openingBlock != null) {
            // 独立事务先落 executionNote，外层事务因 409 回滚不影响说明
            planReconciler.noteImmediately(freshPlan.getId(), openingBlock);
            throw conflict(openingBlock);
        }
        // R28-1：真实开仓的保护价格方向校验（零写入即失败；在订单落库前完成）。
        // 两者皆空不登记、保持既有行为；仅 REAL 任务且至少一个非空时校验（fail-closed：
        // 真实持仓不允许带着方向非法的保护开仓，拒绝原因经既有 422 / autoExecute 拒绝记录持久化）。
        // 反向信号只平仓分支、手动下单、PAPER/SHADOW 任务均不登记也不受此校验影响。
        protectionRegistrar.validatePlanProtection(freshTask, freshInput);
        // 自动执行 DRAFT 计划在门内、守卫通过后才审批落库（不再门前预审批）。
        if (autoExecuted && freshPlan.statusEnum() == PositionPlan.Status.DRAFT) {
            freshPlan.moveTo(PositionPlan.Status.APPROVED);
            markApproved(freshPlan, principal.getUserId());
            planRepository.save(freshPlan);
        }

        // 计划单带计划上下文（stop / leverage / period，source = PLAN）下单，
        // 避免被缺省口径（无止损、缺省杠杆与分仓层级）误拒；
        // 信号计划把 plan.strategyId 带到 orders.strategy_id（阶梯统计归因），手动计划为 NULL 不影响直下单
        CreateOrderRequest orderRequest = new CreateOrderRequest(
                account.getPublicId().toString(),
                freshPlan.getInstrumentId(),
                freshParams.side(),
                String.valueOf(freshComputed.get("qty")),
                String.valueOf(freshInput.get("entry")),
                "MARKET",
                null,
                freshParams.clientOrderId(),
                null,
                null,
                freshParams.direction(),
                "OPEN",
                freshParams.leverage());
        OrderResponse order = preflight == null
                ? paperService.createOrder(
                        principal,
                        orderRequest,
                        freshParams.stop(),
                        freshParams.leverageInput(),
                        freshParams.period(),
                        freshParams.strategyId(),
                        autoExecuted,
                        freshParams.allocationId(),
                        freshParams.tradeTaskId())
                : paperService.createOrder(
                        principal,
                        orderRequest,
                        freshParams.stop(),
                        freshParams.leverageInput(),
                        freshParams.period(),
                        freshParams.strategyId(),
                        autoExecuted,
                        freshParams.allocationId(),
                        freshParams.tradeTaskId(),
                        preflight);
        Order persistedOrder = orderRepository.findByPublicId(order.publicId()).orElse(null);
        // F-08：clientOrderId 幂等会返回既有订单；若原订单已撤销 / 被拒，不得把计划标为 EXECUTED
        if (persistedOrder != null) {
            String orderStatus = persistedOrder.getStatus();
            boolean cancelledOrder = "CANCELLED".equalsIgnoreCase(orderStatus);
            boolean rejectedOrder = "REJECTED".equalsIgnoreCase(orderStatus);
            if (cancelledOrder || rejectedOrder) {
                String label = cancelledOrder ? "撤销" : "被拒";
                String note = "原订单已" + label + "，未重复下单；计划不再执行";
                planReconciler.rejectImmediately(freshPlan.getId(), note);
                throw conflict("原订单已" + label + "，未重复下单：请等待新的信号计划或重新计算");
            }
        }
        // R28-1：真实开仓订单与提交意图已同事务落库，登记保护需求（同一物理事务，
        // 不开新事务；后续计划置 EXECUTED 或任何异常回滚时保护记录一并回滚）。
        if (isRealTask(freshTask)) {
            if (persistedOrder == null) {
                throw new IllegalStateException(
                        "REAL 开仓订单落库后未找到：" + order.publicId());
            }
            protectionRegistrar.registerRealEntry(freshTask, freshPlan, persistedOrder, freshInput);
        }
        // V66 D3：开仓单的资金桶与交易归属已在 PaperService 首次落库前写好，不再事后补写
        freshPlan.setOrderPublicId(order.publicId());
        freshPlan.moveTo(PositionPlan.Status.EXECUTED);
        planRepository.save(freshPlan);

        tagPosition(account, freshPlan, freshComputed);
        return toView(freshPlan);
    }

    private static boolean statusAllowedForExecution(PositionPlan plan, boolean autoExecuted) {
        PositionPlan.Status status = plan.statusEnum();
        if (autoExecuted) {
            return status == PositionPlan.Status.DRAFT || status == PositionPlan.Status.APPROVED;
        }
        return status == PositionPlan.Status.APPROVED;
    }

    private static boolean sameAttribution(PositionPlan before, PositionPlan after) {
        return Objects.equals(before.getAccountId(), after.getAccountId())
                && Objects.equals(before.getInstrumentId(), after.getInstrumentId())
                && Objects.equals(before.getStrategyId(), after.getStrategyId())
                && Objects.equals(before.getSubscriptionId(), after.getSubscriptionId())
                && Objects.equals(before.getAllocationId(), after.getAllocationId())
                && Objects.equals(before.getTradeTaskId(), after.getTradeTaskId());
    }

    /**
     * 计划开仓下单参数的取门前快照（F-41）：用于取门前构造真实执行预检，并在取门后与
     * freshPlan 重新计算的参数逐项比对；等待期间任何参数变化都必须以 PLAN_CHANGED 失败关闭。
     */
    private record PlanOrderParams(
            Long accountId,
            String instrumentId,
            String side,
            String direction,
            BigDecimal quantity,
            BigDecimal price,
            BigDecimal stop,
            Integer leverageInput,
            int leverage,
            String period,
            String clientOrderId,
            Long allocationId,
            Long tradeTaskId,
            Long strategyId,
            boolean autoExecuted) {
    }

    private static PlanOrderParams planOrderParams(
            PositionPlan plan,
            Map<?, ?> input,
            Map<?, ?> computed,
            Account account,
            boolean autoExecuted) {
        String planSide = String.valueOf(input.get("side"));
        String side = "LONG".equalsIgnoreCase(planSide) ? "BUY" : "SELL";
        String direction = "SHORT".equalsIgnoreCase(planSide) ? "SHORT" : "LONG";
        return new PlanOrderParams(
                plan.getAccountId(),
                plan.getInstrumentId(),
                side,
                direction,
                decimalOf(computed.get("qty")),
                decimalOf(input.get("entry")),
                decimalOf(input.get("stop")),
                input.get("leverage") == null
                        ? null
                        : Integer.valueOf(String.valueOf(input.get("leverage"))),
                planLeverage(input, account),
                input.get("period") == null ? null : String.valueOf(input.get("period")),
                "plan-" + plan.getPublicId(),
                plan.getAllocationId(),
                plan.getTradeTaskId(),
                plan.getStrategyId(),
                autoExecuted);
    }

    private static boolean samePlanOrderParams(PlanOrderParams before, PlanOrderParams after) {
        return Objects.equals(before.accountId(), after.accountId())
                && Objects.equals(before.instrumentId(), after.instrumentId())
                && Objects.equals(before.side(), after.side())
                && Objects.equals(before.direction(), after.direction())
                && sameDecimal(before.quantity(), after.quantity())
                && sameDecimal(before.price(), after.price())
                && sameDecimal(before.stop(), after.stop())
                && Objects.equals(before.leverageInput(), after.leverageInput())
                && before.leverage() == after.leverage()
                && Objects.equals(before.period(), after.period())
                && Objects.equals(before.clientOrderId(), after.clientOrderId())
                && Objects.equals(before.allocationId(), after.allocationId())
                && Objects.equals(before.tradeTaskId(), after.tradeTaskId())
                && Objects.equals(before.strategyId(), after.strategyId())
                && before.autoExecuted() == after.autoExecuted();
    }

    private static boolean sameDecimal(BigDecimal before, BigDecimal after) {
        if (before == null || after == null) {
            return before == after;
        }
        return before.compareTo(after) == 0;
    }

    /** 取门前真实预检所依据的任务执行方式/连接在等待期间不得变化，否则预检上下文不得复用。 */
    private static boolean samePreflightTask(TradeTask before, TradeTask after) {
        boolean beforeReal = isRealTask(before);
        boolean afterReal = isRealTask(after);
        if (beforeReal != afterReal) {
            return false;
        }
        if (!beforeReal) {
            return true;
        }
        return Objects.equals(before.getId(), after.getId())
                && Objects.equals(before.getExecutionConnectionId(), after.getExecutionConnectionId());
    }

    private static boolean isRealTask(TradeTask task) {
        return task != null && TradeTask.EXECUTION_CHANNEL_REAL.equals(task.getExecutionChannel());
    }

    /**
     * 无锁解析计划开仓所需的规范门键：有当前交易时严格按交易身份 + 计划/交易显式桶解析
     * （与 createRealOrder 同口径）；无交易时按计划显式桶（须存在且账户一致）与 (accountId,
     * strategyId) 回退键解析；全无归属的手动任务计划返回空集合（保持原无门执行语义）。
     */
    private List<ExecutionBucketGate.BucketKey> resolveOpeningGateKeys(
            PositionPlan plan, TradeTask task) {
        if (task != null) {
            ExecutionBucketKeyResolver.TaskScope scope = new ExecutionBucketKeyResolver.TaskScope(
                    task.getId(), task.getAccountId(), task.getStrategyId(), task.getAllocationId());
            List<Long> explicit = new ArrayList<>();
            if (plan.getAllocationId() != null) {
                explicit.add(plan.getAllocationId());
            }
            if (task.getAllocationId() != null) {
                explicit.add(task.getAllocationId());
            }
            return bucketKeyResolver.resolveKeys(
                    scope,
                    explicit,
                    "PLAN_BUCKET_CHANGED",
                    "计划资金桶归属在等待期间发生变化，请重试");
        }
        java.util.Set<ExecutionBucketGate.BucketKey> keys = new java.util.TreeSet<>();
        if (plan.getAllocationId() != null) {
            ExecutionBucketKeyResolver.AllocationOwner owner = bucketKeyResolver
                    .findAllocationOwner(plan.getAllocationId())
                    .orElseThrow(() -> new ExecutionBucketKeyResolver.KeyResolutionException(
                            "PLAN_BUCKET_CHANGED",
                            "计划归属的资金桶不存在（allocationId=" + plan.getAllocationId() + "）"));
            if (owner.accountId() == null || owner.strategyId() == null
                    || !Objects.equals(owner.accountId(), plan.getAccountId())) {
                throw new ExecutionBucketKeyResolver.KeyResolutionException(
                        "PLAN_BUCKET_CHANGED",
                        "资金桶归属与计划账户不一致（allocationId=" + plan.getAllocationId() + "）");
            }
            keys.add(new ExecutionBucketGate.BucketKey(owner.accountId(), owner.strategyId()));
        }
        if (plan.getAccountId() != null && plan.getStrategyId() != null
                && plan.getAccountId() > 0L && plan.getStrategyId() > 0L) {
            keys.add(new ExecutionBucketGate.BucketKey(plan.getAccountId(), plan.getStrategyId()));
        }
        return List.copyOf(keys);
    }

    private void clearPersistenceContext() {
        if (entityManager != null) {
            entityManager.flush();
            entityManager.clear();
        }
    }

    /**
     * F-41：取门前发现计划已过期时的专用失败路径（在令牌消费之前）。旧行为在消费令牌前即返回
     * 过期冲突；R26-1 要求门前不写库，因此先按开仓门序取门，再于门内重读确认并落 EXPIRED。
     * 等待期间计划不再过期或状态/归属发生变化时失败关闭为 PLAN_CHANGED，不消费令牌、不下单。
     */
    private PlanViews.Plan failExpiredPlanBeforeToken(
            AuthUserPrincipal principal,
            String publicId,
            PositionPlan plan,
            boolean autoExecuted) {
        TradeTask preTask = openingGuard.currentTradeTask(plan).orElse(null);
        List<ExecutionBucketGate.BucketKey> gateKeys;
        try {
            gateKeys = resolveOpeningGateKeys(plan, preTask);
        } catch (ExecutionBucketKeyResolver.KeyResolutionException ex) {
            throw conflictWithCode(ex.code(), ex.messageZh());
        }
        bucketGate.lockAll(gateKeys);
        clearPersistenceContext();
        PositionPlan fresh = require(principal.getUserId(), publicId);
        if (!isExpired(fresh)
                || fresh.statusEnum() != plan.statusEnum()
                || !statusAllowedForExecution(fresh, autoExecuted)
                || !sameAttribution(plan, fresh)) {
            throw conflictWithCode("PLAN_CHANGED", "计划状态或归属在等待期间发生变化，请重试");
        }
        // 独立事务先落 EXPIRED（门内执行，门前不写库）：外层事务因 409 回滚，状态变更必须保留
        planReconciler.expireImmediately(fresh.getId());
        throw conflict("计划已过期（审批后 " + ttlHours() + " 小时内有效），请重新计算并审批");
    }

    /**
     * B22「反向信号只平不开」的执行：以「计划数量与反向持仓数量取小」通过平仓接口创建一笔平仓单，
     * 方向取现有持仓方向（杠杆由平仓接口沿用持仓杠杆），计划置 EXECUTED 并在 executionNote 写说明。
     *
     * <p>按设计文档的规划假设（逐仓、多空各一行互不抵消）：同一资金桶（为空即默认桶）、
     * 同一标的已有反向持仓时，不新开仓、不自动反手。只平仓不经过熔断 / 冷静期拦截
     * （这两类闸门只拦开仓），由平仓接口的显式 CLOSE 分支放行。
     *
     * <p>信号链路可能在计划生成前已经按 B22 预平了反向仓：同账户、同标的、同方向、同桶
     * 已有一笔待成交（NEW）的平仓单时直接复用，不重复下单。
     */
    private PlanViews.Plan executeReverseSignalCloseOnly(
            AuthUserPrincipal principal,
            PositionPlan plan,
            Account account,
            Position opposite,
            BigDecimal planQty,
            Map<?, ?> input,
            boolean autoExecuted) {
        BigDecimal closeQty = opposite.getQuantity();
        if (planQty != null && planQty.signum() > 0) {
            closeQty = closeQty.min(planQty);
        }
        String direction = "SHORT".equalsIgnoreCase(opposite.getDirection()) ? "SHORT" : "LONG";
        Order pending = pendingCloseOrder(account, plan, direction);
        OrderResponse order;
        if (pending != null) {
            // 复用待成交平仓单（PaperService 的公开转换与私有 toOrderResponse 同口径），
            // 不再改动既有订单的归因字段
            order = paperService.orderResponseOf(pending, account.getPublicId());
        } else {
            // V66 D3：按本交易份额行平仓，订单落库即带份额的桶与 trade_task_id
            order = paperPositionService.closePositionShare(
                    principal, account.getPublicId().toString(), opposite, closeQty);
        }
        plan.setOrderPublicId(order.publicId());
        plan.setExecutionNote("反向信号：仅平仓 " + closeQty.stripTrailingZeros().toPlainString()
                + "，不开新仓");
        plan.moveTo(PositionPlan.Status.EXECUTED);
        planRepository.save(plan);
        // 只平仓不开新仓：不给同向的既有持仓打这个计划的标签
        return toView(plan);
    }

    /**
     * 本交易、本计划桶（NULL 安全相等）的待成交平仓单；没有返回 null（V66 D3）。
     * 订单的资金桶与 trade_task_id 都必须与计划 NULL 安全相等：计划无桶时只匹配无桶订单，
     * 别的交易或归属未定的待成交单不复用、不改写归因。
     * 判断「平仓单」：订单开平为 CLOSE，或旧订单开平为空且 {@code side = SELL}。
     */
    private Order pendingCloseOrder(Account account, PositionPlan plan, String direction) {
        List<Order> news = orderRepository.findByAccountIdAndInstrumentIdAndDirectionAndStatus(
                account.getId(), plan.getInstrumentId(), direction, "NEW");
        for (Order order : news) {
            if (!Objects.equals(plan.getAllocationId(), order.getAllocationId())
                    || !Objects.equals(plan.getTradeTaskId(), order.getTradeTaskId())) {
                continue;
            }
            String effect = order.getPositionEffect();
            boolean closing = effect != null && !effect.isBlank()
                    ? "CLOSE".equalsIgnoreCase(effect.trim())
                    : "SELL".equals(order.getSide());
            if (closing) {
                return order;
            }
        }
        return null;
    }

    /** 本交易在对应方向是否有反向持仓（B22 / V66 D3）。 */
    private boolean hasOppositePosition(PositionPlan plan) {
        String planSide = String.valueOf(readJson(plan.getInput()).get("side"));
        String oppositeDirection = "SHORT".equalsIgnoreCase(planSide) ? "LONG" : "SHORT";
        Position opposite = positionOfBucket(plan, oppositeDirection);
        return opposite != null && opposite.getQuantity() != null && opposite.getQuantity().signum() > 0;
    }

    /**
     * 本交易份额行（V66 D3）：账户、标的、桶 NULL 安全相等、方向、trade_task_id 相等。
     * 同一键出现多行属于数据异常（引擎按交易归属拆行后不应发生），记日志并失败关闭，
     * 绝不在多行里任选一行去平。
     */
    private Position positionOfBucket(PositionPlan plan, String direction) {
        if (plan.getInstrumentId() == null) {
            return null;
        }
        List<Position> rows = plan.getAllocationId() == null
                ? positionRepository
                        .findAllByAccountIdAndInstrumentIdAndAllocationIdIsNullAndDirection(
                                plan.getAccountId(), plan.getInstrumentId(), direction)
                : positionRepository
                        .findAllByAccountIdAndInstrumentIdAndAllocationIdAndDirection(
                                plan.getAccountId(), plan.getInstrumentId(),
                                plan.getAllocationId(), direction);
        List<Position> matched = rows.stream()
                .filter(p -> Objects.equals(plan.getTradeTaskId(), p.getTradeTaskId()))
                .toList();
        if (matched.size() > 1) {
            log.error("计划 {} 对应交易 {} 在桶 {} 方向 {} 出现 {} 行份额，数据异常，失败关闭",
                    plan.getPublicId(), plan.getTradeTaskId(), plan.getAllocationId(),
                    direction, matched.size());
            throw new IllegalStateException("multiple position shares for one trade and bucket");
        }
        return matched.isEmpty() ? null : matched.get(0);
    }

    /**
     * 计划下单杠杆：input.leverage（缺失按 2，与仓位计算的默认一致），夹在 1..10；
     * A 股账户强制 1（按设计文档的规划假设：A 股保持现货，只能做多、1 倍）。
     */
    private static int planLeverage(Map<?, ?> input, Account account) {
        if (account != null && "CN_STOCK".equalsIgnoreCase(account.getAssetClass())) {
            return 1;
        }
        Object raw = input.get("leverage");
        if (raw == null) {
            return 2;
        }
        try {
            int value = Integer.parseInt(String.valueOf(raw).trim());
            return Math.max(1, Math.min(value, 10));
        } catch (NumberFormatException ex) {
            return 2;
        }
    }

    /**
     * B31：执行前用最新权限状态复核（人工确认与自动执行同一条路径）。
     * 优先读 permission_states 当前行；没有行时回退信号 payload 快照；两者都没有按旧信号放行。
     */
    private void ensurePermissionAllows(PositionPlan plan) {
        if (plan.getSignalId() == null) {
            return;
        }
        Signal signal = signalRepository.findById(plan.getSignalId()).orElse(null);
        if (signal == null) {
            return;
        }
        PermissionPayload permission = permissionStateService.latest(signal);
        if (permission == null) {
            permission = PermissionPayload.from(signal.getPayload());
        }
        if (permission == null) {
            return;
        }
        Map<?, ?> input = readJson(plan.getInput());
        Side side = "SHORT".equalsIgnoreCase(String.valueOf(input.get("side")))
                ? Side.SHORT
                : Side.LONG;
        PermissionGate.Decision decision = permissionGate.evaluate(permission, side);
        if (!decision.allowed()) {
            throw new ApiException(
                            ErrorCode.RISK_LIMIT_BREACH,
                            HttpStatus.UNPROCESSABLE_ENTITY,
                            decision.code() + ": " + decision.reason())
                    .withMessageZh("入场权限拦截：" + decision.reason());
        }
    }

    /**
     * 自动执行（按 userId）：供信号计划轮询器等无 HTTP 上下文的后台链路调用——
     * {@link #autoExecute(AuthUserPrincipal, String)} 内部只用到 {@code principal.getUserId()}，
     * 这里按 userId 从用户表构造等价 principal。
     */
    @Transactional
    public PlanViews.Plan autoExecute(Long userId, String publicId) {
        return autoExecute(principalOf(userId), publicId);
    }

    /** 按用户 id 构造鉴权主体（后台链路用；角色与令牌版本取自用户表，不参与授权外逻辑）。 */
    private AuthUserPrincipal principalOf(Long userId) {
        var user = userRepository.findById(userId)
                .orElseThrow(() -> new ApiException(
                        ErrorCode.NOT_FOUND, HttpStatus.NOT_FOUND, "用户不存在"));
        return new AuthUserPrincipal(user.getPublicId(), user.getId(), user.getRole(), user.getTokenVersion());
    }

    /**
     * 自动执行：按执行模式判定 → 内部预检 → 自动审批 → 下单（设计 §9）。
     *
     * <p>AUTO_LIMITED 额外受「单笔名义上限」与「当日自动笔数」约束；长线档禁止自动执行。
     *
     * <p>需求 §6.1 第 6 条：模式检查通过（确为 AUTO / AUTO_LIMITED）之后，凡被风控拒绝
     * （{@code RISK_LIMIT_BREACH}：额度超限、预检不通过、执行时熔断 / 冷静期拦截）都记一次
     * 连续拒绝；连续达到 {@code tradepulse.execution.auto-max-consecutive-rejections}
     * （默认 3）次时把执行模式强制降级为 MANUAL 并告警，随后照常向外抛出原异常
     * （接口对调用方的响应不变）。计划不存在、令牌无效、409 过期、AUTO_NOT_ALLOWED 等
     * 非风控异常不计数；计划结论不允许的拒绝发生在模式检查之前，也不计数。
     */
    @Transactional
    public PlanViews.Plan autoExecute(AuthUserPrincipal principal, String publicId) {
        PositionPlan plan = require(principal.getUserId(), publicId);
        if (plan.statusEnum() != PositionPlan.Status.DRAFT
                && plan.statusEnum() != PositionPlan.Status.APPROVED) {
            throw conflict("计划状态不允许自动执行：" + plan.getStatus());
        }
        if (!verdictAllowed(plan)) {
            throw new ApiException(ErrorCode.RISK_LIMIT_BREACH, HttpStatus.UNPROCESSABLE_ENTITY,
                      "计划存在拦截项，不能执行" + (blockedSummary(plan) == null ? "" : "：" + blockedSummary(plan)));
        }
        Account account = accountRepository.findById(plan.getAccountId())
                .orElseThrow(() -> new ApiException(
                        ErrorCode.NOT_FOUND, HttpStatus.NOT_FOUND, "账户不存在"));
        // 信号计划带 strategyId：策略级执行模式行（账户+策略 / 账户+策略+标的）对其生效；
        // 手动计划 strategyId 为 NULL，回退顺序与原先一致
        ExecutionMode mode = executionModeService.resolve(
                account.getId(), plan.getStrategyId(), plan.getInstrumentId());
        if (mode.modeEnum() == ExecutionMode.Mode.MANUAL) {
            throw new ApiException(ErrorCode.AUTO_NOT_ALLOWED, HttpStatus.UNPROCESSABLE_ENTITY,
                    "当前为 MANUAL 模式，请走审批后执行");
        }

        try {
            Map<?, ?> input = readJson(plan.getInput());
            Map<?, ?> computed = readJson(plan.getComputed());
            if ("POSITION".equalsIgnoreCase(String.valueOf(input.get("period")))) {
                throw new ApiException(ErrorCode.AUTO_NOT_ALLOWED_FOR_PERIOD,
                        HttpStatus.UNPROCESSABLE_ENTITY, "长线档不允许自动执行，请人工审批");
            }

            BigDecimal notional = new BigDecimal(String.valueOf(computed.get("notional")));
            if (mode.modeEnum() == ExecutionMode.Mode.AUTO_LIMITED) {
                if (mode.getMaxNotionalPerOrder() != null
                        && notional.compareTo(mode.getMaxNotionalPerOrder()) > 0) {
                    throw new ApiException(ErrorCode.RISK_LIMIT_BREACH, HttpStatus.UNPROCESSABLE_ENTITY,
                            "超出 AUTO_LIMITED 单笔名义上限 " + mode.getMaxNotionalPerOrder());
                }
                long today = executionModeService.autoExecutionsToday(account.getId());
                if (today >= mode.getMaxAutoOrdersPerDay()) {
                    throw new ApiException(ErrorCode.RISK_LIMIT_BREACH, HttpStatus.UNPROCESSABLE_ENTITY,
                            "已达当日自动执行笔数上限 " + mode.getMaxAutoOrdersPerDay());
                }
            }

            // B22（需求 A12）：同桶已有反向持仓时只平不开——这是减仓动作，预检与熔断 / 冷静期
            // 都只拦开仓，不应挡住；直接按计划参数签发令牌后走 doExecute 的只平仓分支。
            if (hasOppositePosition(plan)) {
                String reverseToken = tokenStore.issue(
                        principal.getUserId(),
                        account.getId(),
                        plan.getInstrumentId(),
                        String.valueOf(input.get("side")),
                        new BigDecimal(String.valueOf(computed.get("qty"))),
                        new BigDecimal(String.valueOf(input.get("entry"))));
                if (plan.statusEnum() == PositionPlan.Status.DRAFT) {
                    plan.moveTo(PositionPlan.Status.APPROVED);
                    markApproved(plan, principal.getUserId());
                    planRepository.save(plan);
                }
                PlanViews.Plan executed = doExecute(principal, publicId, reverseToken, true);
                executionModeService.auditAutoExecute(
                        account.getId(),
                        plan.getId(),
                        "mode=" + mode.modeEnum() + ";notional=" + notional.toPlainString()
                                + ";autoExecuted=true;reverseCloseOnly=true");
                rejectionTracker.recordSuccess(account.getId(), plan.getInstrumentId());
                return executed;
            }

            // 自动执行的预检不带 riskLevel：等级由成交后口径与账户上限决定；period 用计划保存的值定分仓层级
            String allocationPublicId = plan.getAllocationId() == null ? null
                    : allocationRepository.findById(plan.getAllocationId())
                            .map(a -> a.getPublicId().toString()).orElse(null);
            PrecheckResponse precheck = riskPrecheckService.precheck(
                    principal.getUserId(),
                    new PrecheckRequest(
                            account.getPublicId().toString(),
                            plan.getInstrumentId(),
                            String.valueOf(input.get("side")),
                            String.valueOf(computed.get("qty")),
                            String.valueOf(input.get("entry")),
                            input.get("stop") == null ? null : String.valueOf(input.get("stop")),
                            input.get("leverage") == null
                                    ? null
                                    : Integer.valueOf(String.valueOf(input.get("leverage"))),
                            null,
                            input.get("period") == null ? null : String.valueOf(input.get("period")),
                            allocationPublicId));
            if (!precheck.allowed() || precheck.orderToken() == null) {
                // 拒绝消息与 blockedMessage 同一口径：检查中文名 + detail，不输出英文检查码（需求 §16.0）
                String detail = precheck.checks().stream()
                        .filter(check -> !check.pass() && check.blocking())
                        .map(check -> {
                            String nameZh =
                                    com.tradepulse.paper.support.OrderRiskEvaluation.checkNameZh(check.code());
                            return nameZh == null ? check.detail() : nameZh + " " + check.detail();
                        })
                        .reduce((a, b) -> a + "; " + b)
                        .orElse("预检未通过");
                throw new ApiException(ErrorCode.RISK_LIMIT_BREACH,
                        HttpStatus.UNPROCESSABLE_ENTITY, detail)
                        .withMessageZh(detail);
            }
            // F-41：开仓守卫与 DRAFT→APPROVED 审批移到 doExecute 取得账户/桶门并重读权威状态之后，
            // 不在门前预审批或锁 trade_task 行。
            PlanViews.Plan executed = doExecute(principal, publicId, precheck.orderToken(), true);
            executionModeService.auditAutoExecute(
                    account.getId(),
                    plan.getId(),
                    "mode=" + mode.modeEnum() + ";notional=" + notional.toPlainString()
                            + ";autoExecuted=true");
            rejectionTracker.recordSuccess(account.getId(), plan.getInstrumentId());
            return executed;
        } catch (ApiException ex) {
            if (ex.getCode() == ErrorCode.RISK_LIMIT_BREACH) {
                recordAutoRejection(account.getId(), plan.getInstrumentId(), ex.getMessage());
            }
            throw ex;
        }
    }

    /**
     * 记一次「自动单被风控拒绝」；连续次数达到阈值时把执行模式强制降级为 MANUAL 并告警
     * （{@link ExecutionModeGuard} 内部为 REQUIRES_NEW：外层事务随后回滚，降级与告警必须保留），
     * 之后由调用方照常抛出原异常。
     */
    private void recordAutoRejection(Long accountId, String instrumentId, String reason) {
        int consecutive = rejectionTracker.recordRejection(accountId, instrumentId, reason);
        if (autoMaxConsecutiveRejections > 0 && consecutive >= autoMaxConsecutiveRejections) {
            executionModeGuard.forceManualForScope(
                    accountId, instrumentId, reason, consecutive, autoMaxConsecutiveRejections);
        }
    }

    /**
     * 打仓位标签（需求 A12 / V66 D3）：按「账户、标的、计划的资金桶、计划方向、trade_task_id」
     * 定位本交易份额行（List 查询，不在多行里任选；多行时记日志并跳过，不抛异常阻断执行）。
     */
    private void tagPosition(Account account, PositionPlan plan, Map<?, ?> computed) {
        String direction = "SHORT".equalsIgnoreCase(String.valueOf(readJson(plan.getInput()).get("side")))
                ? "SHORT"
                : "LONG";
        List<Position> rows = plan.getAllocationId() == null
                ? positionRepository
                        .findAllByAccountIdAndInstrumentIdAndAllocationIdIsNullAndDirection(
                                account.getId(), plan.getInstrumentId(), direction)
                : positionRepository
                        .findAllByAccountIdAndInstrumentIdAndAllocationIdAndDirection(
                                account.getId(), plan.getInstrumentId(), plan.getAllocationId(), direction);
        List<Position> matched = rows.stream()
                .filter(p -> Objects.equals(plan.getTradeTaskId(), p.getTradeTaskId()))
                .toList();
        if (matched.size() > 1) {
            log.warn("计划 {} 对应交易 {} 在桶 {} 方向 {} 出现 {} 行份额，跳过打标",
                    plan.getPublicId(), plan.getTradeTaskId(), plan.getAllocationId(),
                    direction, matched.size());
            return;
        }
        Position position = matched.isEmpty() ? null : matched.get(0);
        if (position == null) {
            return;
        }
        Layer layer = "POSITION".equalsIgnoreCase(String.valueOf(readJson(plan.getInput()).get("period")))
                ? Layer.CORE
                : Layer.SATELLITE;
        PositionTag tag = positionTagRepository.findByPositionId(position.getId())
                .orElseGet(() -> PositionTag.of(position.getId(), layer));
        tag.setLayer(layer.name());
        tag.setPeriod(String.valueOf(readJson(plan.getInput()).get("period")));
        Object risk = computed.get("riskBudget");
        if (risk != null) {
            tag.setRiskAmount(new BigDecimal(String.valueOf(risk)));
        }
        Object riskPct = computed.get("riskPct");
        if (riskPct != null) {
            tag.setRiskPct(new BigDecimal(String.valueOf(riskPct)));
        }
        positionTagRepository.save(tag);
    }

    private Calculation compute(CalculatePositionPlanRequest request, Account knownAccount) {
        SizingInput input = toInput(request, knownAccount);
        try {
            return PositionCalculator.calculate(input);
        } catch (IllegalArgumentException ex) {
            throw bad(ex.getMessage());
        }
    }

    private SizingInput toInput(CalculatePositionPlanRequest r, Account knownAccount) {
        StopMode stopMode = parseEnum(StopMode.class, r.stopMode(), StopMode.ZONE, "stopMode");
        Side side = parseEnum(Side.class, r.side(), null, "side");
        Period period = parseEnum(Period.class, r.period(), Period.INTRADAY, "period");
        RiskTier tier = r.riskLevel() == null || r.riskLevel().isBlank()
                ? null
                : parseEnum(RiskTier.class, r.riskLevel(), null, "riskLevel");

        if (stopMode == StopMode.PRICE && isBlank(r.stop())) {
            throw bad("stopMode=PRICE 时必须提供 stop");
        }
        if (stopMode == StopMode.ZONE && (isBlank(r.zoneTop()) || isBlank(r.zoneBottom()))) {
            throw bad("stopMode=ZONE 时必须提供 zoneTop 与 zoneBottom");
        }
        if (stopMode == StopMode.NO_STOP) {
            throw bad("NO_STOP 接针请在 M1.5 使用专用接口（需保证金口径与 watchdog）");
        }

        // 账户只查一次：同时供 A 股默认整手判断与账户手续费率使用（A02）。
        // 查不到 / publicId 非法时返回 null：保持宽松行为（不套 A 股默认值、费率回退默认）。
        Account account = knownAccount != null ? knownAccount : findAccountOrNull(r.accountPublicId());
        BigDecimal minQty = dec(r.minQty(), "minQty");
        BigDecimal qtyStep = dec(r.qtyStep(), "qtyStep");
        if (minQty == null && qtyStep == null && isCnStockAccount(account)) {
            // A 股默认按整手取整并检查最小下单量（需求 §16.5）：执行引擎要求数量是
            // 100 股的正整数倍（runtime/execution_engine/matching.py）。显式传了
            // qtyStep / minQty 就以请求为准；账户查不到保持宽松行为，不套默认值。
            minQty = CN_LOT_SIZE;
            qtyStep = CN_LOT_SIZE;
        }

        BigDecimal minNotional = dec(r.minNotional(), "minNotional");
        // A08：加密现货标的的交易所规则补缺（请求显式传参优先；规则行只存在于
        // 加密现货标的上，无规则行时行为与现状一致——三项都不生效）。
        if ((minQty == null || qtyStep == null || minNotional == null) && !isBlank(r.instrumentId())) {
            InstrumentTradingFilter rule = tradingFilterRepository.findByInstrumentId(r.instrumentId())
                    .orElse(null);
            if (rule != null) {
                if (minQty == null) {
                    minQty = rule.getMinQty();
                }
                if (qtyStep == null) {
                    qtyStep = rule.getQtyStep();
                }
                if (minNotional == null) {
                    minNotional = rule.getMinNotional();
                }
            }
        }

        // 费率解析（A02）：请求显式传了就用请求的；否则用账户费率；账户未设置则留 null，
        // 由 SizingInput.feeRateOr() 回退 DEFAULT_FEE_RATE。
        BigDecimal requestFeeRate = dec(r.feeRate(), "feeRate");
        BigDecimal feeRate = requestFeeRate != null
                ? requestFeeRate
                : (account == null ? null : account.getFeeRate());

        return SizingInput.builder()
                .instrumentId(r.instrumentId())
                .equity(dec(r.equity(), "equity"))
                .leverage(r.leverage() == null ? 2 : r.leverage())
                .side(side)
                .stopMode(stopMode)
                .entry(dec(r.entry(), "entry"))
                .stop(dec(r.stop(), "stop"))
                .zone(dec(r.zoneTop(), "zoneTop"), dec(r.zoneBottom(), "zoneBottom"))
                .atr(dec(r.atr(), "atr"))
                .tickSize(dec(r.tickSize(), "tickSize"))
                .target(dec(r.target(), "target"))
                .period(period)
                .riskTier(tier)
                .feeRate(feeRate)
                .minQty(minQty)
                .qtyStep(qtyStep)
                .minNotional(minNotional)
                .existingInstrumentNotional(dec(r.existingInstrumentNotional(), "existingInstrumentNotional"))
                .correlatedNotional(dec(r.correlatedNotional(), "correlatedNotional"))
                  .riskPctOverride(dec(r.riskPct(), "riskPct"))
                .build();
    }

    /**
     * 按 publicId 查账户（A 股判断与账户费率共用）：publicId 缺省 / 非法 / 查不到都返回 null，
     * 不抛异常（与既有 A 股默认整手的宽松口径一致）。
     */
    private Account findAccountOrNull(String accountPublicId) {
        if (isBlank(accountPublicId)) {
            return null;
        }
        try {
            return accountRepository.findByPublicId(UUID.fromString(accountPublicId.trim()))
                    .orElse(null);
        } catch (IllegalArgumentException ex) {
            return null;
        }
    }

    /** 计划所属账户是否为 A 股账户（assetClass = CN_STOCK）；账户为 null 时返回 false。 */
    private static boolean isCnStockAccount(Account account) {
        return account != null && "CN_STOCK".equals(account.getAssetClass());
    }

    private PositionPlanCalculationResponse toResponse(Calculation c) {
        var in = c.input();
        var stop = c.stop();
        var res = c.result();
        var verdict = c.verdict();

        InputEcho echo = new InputEcho(
                in.instrumentId(),
                Decimals.money(in.equity()),
                in.leverage(),
                in.riskTier() == null ? null : in.riskTier().name(),
                in.period() == null ? null : in.period().name(),
                in.side().name(),
                in.stopMode().name(),
                Decimals.price(in.entry()),
                stop.stop() == null ? null : Decimals.price(stop.stop()),
                in.target() == null ? null : Decimals.price(in.target()),
                in.zoneTop() == null ? null : Decimals.price(in.zoneTop()),
                in.zoneBottom() == null ? null : Decimals.price(in.zoneBottom()),
                Decimals.price(stop.buffer()),
                // A02：回显实际使用的费率（请求 → 账户 → 默认 0.0005），不是请求原值
                in.feeRateOr().stripTrailingZeros().toPlainString());

        Computed computed = new Computed(
                Decimals.money(res.riskBudget()),
                Decimals.pct(res.riskPct()),
                Decimals.price(res.stopDistance()),
                Decimals.pct(res.stopPct()),
                Decimals.qty(res.theoreticalQty()),
                Decimals.qty(res.qty()),
                Decimals.money(res.notional()),
                Decimals.money(res.margin()),
                Decimals.pct(res.marginUsagePct()),
                Decimals.multiple(res.exposureMultiple()),
                Decimals.pct(res.uCapPct()),
                Decimals.multiple(res.xCap()),
                res.rr() == null ? null : Decimals.multiple(res.rr()),
                Decimals.money(res.fees()),
                res.expectedProfit() == null ? null : Decimals.money(res.expectedProfit()),
                Decimals.money(res.expectedLoss()),
                res.converged(),
                res.convergeReason());

        VerdictView view = new VerdictView(
                verdict.allowed(),
                verdict.checks().stream()
                        .map(ch -> new CheckView(ch.code(), ch.pass(), ch.blocking(), ch.detail()))
                        .toList(),
                verdict.suggestions(),
                verdict.adjustments().stream()
                        .map(a -> new PositionPlanCalculationResponse.AdjustmentView(a.kind(), a.check(), a.value()))
                        .toList());

        return new PositionPlanCalculationResponse(echo, computed, view);
    }

    private Map<String, Object> inputMap(
            Calculation c, UUID zonePublicId, String stopSource) {
        Map<String, Object> map = new LinkedHashMap<>();
        map.put("instrumentId", c.input().instrumentId());
        map.put("equity", Decimals.money(c.input().equity()));
        map.put("leverage", c.input().leverage());
        map.put("side", c.input().side().name());
        map.put("stopMode", c.input().stopMode().name());
        map.put("entry", Decimals.price(c.input().entry()));
        map.put("stop", Decimals.price(c.stop().stop()));
        map.put("target", c.input().target() == null ? null : Decimals.price(c.input().target()));
        map.put("period", c.input().period().name());
        map.put("riskLevel", c.input().riskTier() == null ? null : c.input().riskTier().name());
        map.put("zonePublicId", zonePublicId == null ? null : zonePublicId.toString());
        map.put("zoneTop", c.input().zoneTop() == null ? null : Decimals.price(c.input().zoneTop()));
        map.put("zoneBottom", c.input().zoneBottom() == null ? null : Decimals.price(c.input().zoneBottom()));
        map.put("stopSource", stopSource);
        // A02：计划输入回显实际使用的费率（请求 → 账户 → 默认），只追加键
        map.put("feeRate", c.input().feeRateOr().stripTrailingZeros().toPlainString());
        return map;
    }

    private Map<String, Object> computedMap(Calculation c) {
        Map<String, Object> map = new LinkedHashMap<>();
        map.put("riskBudget", Decimals.money(c.result().riskBudget()));
        map.put("riskPct", Decimals.pct(c.result().riskPct()));
        map.put("stopDistance", Decimals.price(c.result().stopDistance()));
        map.put("stopPct", Decimals.pct(c.result().stopPct()));
        map.put("qty", Decimals.qty(c.result().qty()));
        map.put("notional", Decimals.money(c.result().notional()));
        map.put("margin", Decimals.money(c.result().margin()));
        map.put("marginUsagePct", Decimals.pct(c.result().marginUsagePct()));
        map.put("exposureMultiple", Decimals.multiple(c.result().exposureMultiple()));
        map.put("rr", c.result().rr() == null ? null : Decimals.multiple(c.result().rr()));
        // 2026-12-11 追加（A02）：按实际使用费率估算的费用；只追加键，不改既有键
        map.put("fees", Decimals.money(c.result().fees()));
        map.put("converged", c.result().converged());
        return map;
    }

    private Map<String, Object> verdictMap(Calculation c) {
        Map<String, Object> map = new LinkedHashMap<>();
        map.put("allowed", c.verdict().allowed());
        List<Map<String, Object>> checks = new ArrayList<>();
        for (var check : c.verdict().checks()) {
            Map<String, Object> item = new LinkedHashMap<>();
            item.put("code", check.code());
            item.put("pass", check.pass());
            item.put("blocking", check.blocking());
            item.put("detail", check.detail());
            checks.add(item);
        }
        map.put("checks", checks);
        map.put("suggestions", c.verdict().suggestions());
        // 2026-12-07 追加：结构化调整建议（键只追加、不改既有键）
        List<Map<String, Object>> adjustments = new ArrayList<>();
        for (var adjustment : c.verdict().adjustments()) {
            Map<String, Object> item = new LinkedHashMap<>();
            item.put("kind", adjustment.kind());
            item.put("check", adjustment.check());
            item.put("value", adjustment.value());
            adjustments.add(item);
        }
        map.put("adjustments", adjustments);
        return map;
    }

    private PlanViews.Plan toView(PositionPlan plan) {
        String accountPublicId = accountRepository.findById(plan.getAccountId())
                .map(account -> account.getPublicId().toString())
                .orElse(null);
        return new PlanViews.Plan(
                plan.getPublicId().toString(),
                accountPublicId,
                plan.getInstrumentId(),
                plan.getStopMode(),
                plan.getStopTriggerMode(),
                plan.getStatus(),
                plan.getInput(),
                plan.getComputed(),
                plan.getVerdict(),
                plan.getOrderPublicId() == null ? null : plan.getOrderPublicId().toString(),
                plan.getNote(),
                plan.getExpiresAt() == null ? null : plan.getExpiresAt().toString(),
                plan.getApprovedBy(),
                plan.getApprovedAt() == null ? null : plan.getApprovedAt().toString(),
                plan.getExecutionNote(),
                plan.getCreatedAt() == null ? null : plan.getCreatedAt().toString(),
                plan.getUpdatedAt() == null ? null : plan.getUpdatedAt().toString(),
                plan.getOrigin(),
                plan.getExecutionMode(),
                plan.getStrategyId(),
                plan.getZonePublicId() == null ? null : plan.getZonePublicId().toString(),
                plan.getStopSource(),
                plan.getPermissionState(),
                plan.getPermissionSizeMultiplier() == null
                        ? null
                        : plan.getPermissionSizeMultiplier().stripTrailingZeros().toPlainString());
    }

    /** 计划是否已过审批有效期：expiresAt 缺失（存量计划）视为不过期。 */
    private static boolean isExpired(PositionPlan plan) {
        return plan.getExpiresAt() != null && plan.getExpiresAt().isBefore(Instant.now());
    }

    private PositionPlan require(Long userId, String publicId) {
        return planRepository.findByPublicIdAndUserId(parseUuid(publicId), userId)
                .orElseThrow(() -> new ApiException(
                        ErrorCode.NOT_FOUND, HttpStatus.NOT_FOUND, "仓位计划不存在"));
    }

    private Account requireAccount(Long userId, String accountPublicId) {
        if (isBlank(accountPublicId)) {
            throw bad("accountPublicId 不能为空");
        }
        return accountRepository.findByPublicIdAndUserId(parseUuid(accountPublicId), userId)
                .orElseThrow(() -> new ApiException(
                        ErrorCode.NOT_FOUND, HttpStatus.NOT_FOUND, "账户不存在或不属于当前用户"));
    }

    private String writeJson(Map<String, Object> map) {
        return jsonMapper.writeValueAsString(map);
    }

    private Map<?, ?> readJson(String json) {
        return jsonMapper.readValue(json, Map.class);
    }

    /** 计划保存的结论是否允许执行：缺字段 / 解析失败一律按不允许处理。 */
    private boolean verdictAllowed(PositionPlan plan) {
        try {
            return Boolean.TRUE.equals(readJson(plan.getVerdict()).get("allowed"));
        } catch (RuntimeException ex) {
            return false;
        }
    }

    /** 计划结论被拦截时的可读摘要（中文检查名 + 明细），用于拒绝提示与告警。 */
    private String blockedSummary(PositionPlan plan) {
        try {
            Map<?, ?> verdict = readJson(plan.getVerdict());
            Object checks = verdict.get("checks");
            if (!(checks instanceof java.util.List<?> list)) {
                return null;
            }
            java.util.List<String> parts = new java.util.ArrayList<>();
            for (Object raw : list) {
                if (!(raw instanceof Map<?, ?> check)) {
                    continue;
                }
                if (!Boolean.FALSE.equals(check.get("pass")) || !Boolean.TRUE.equals(check.get("blocking"))) {
                    continue;
                }
                String code = String.valueOf(check.get("code"));
                String nameZh = com.tradepulse.paper.support.OrderRiskEvaluation.checkNameZh(code);
                String detail = String.valueOf(check.get("detail"));
                if (detail != null && nameZh != null && detail.startsWith(nameZh)) {
                    parts.add(detail);
                } else {
                    parts.add((nameZh == null ? code : nameZh) + (detail == null ? "" : " " + detail));
                }
            }
            return parts.isEmpty() ? null : String.join("；", parts);
        } catch (RuntimeException ex) {
            return null;
        }
    }

    private static BigDecimal decimalOf(Object raw) {
        if (raw == null) {
            return null;
        }
        try {
            return new BigDecimal(String.valueOf(raw).trim());
        } catch (NumberFormatException ex) {
            return null;
        }
    }

    private static <E extends Enum<E>> E parseEnum(Class<E> type, String raw, E defaultValue, String field) {
        if (raw == null || raw.isBlank()) {
            if (defaultValue == null) {
                throw bad(field + " 不能为空");
            }
            return defaultValue;
        }
        try {
            return Enum.valueOf(type, raw.trim().toUpperCase());
        } catch (IllegalArgumentException ex) {
            throw bad(field + " 取值非法：" + raw);
        }
    }

    private static BigDecimal dec(String raw, String field) {
        if (raw == null || raw.isBlank()) {
            return null;
        }
        try {
            return new BigDecimal(raw.trim());
        } catch (NumberFormatException ex) {
            throw bad(field + " 不是合法十进制数：" + raw);
        }
    }

    private static UUID parseUuid(String raw) {
        try {
            return UUID.fromString(raw);
        } catch (IllegalArgumentException | NullPointerException ex) {
            throw bad("publicId 非法");
        }
    }

    private static UUID optionalUuid(String raw) {
        if (isBlank(raw)) {
            return null;
        }
        return parseUuid(raw.trim());
    }

    /** 计划止损来源：显式值优先；区域引用 → ZONE；显式止损价 → MANUAL；否则 ATR。 */
    private static String stopSource(CalculatePositionPlanRequest calc, UUID zonePublicId) {
        if (!isBlank(calc.stopSource())) {
            String explicit = calc.stopSource().trim().toUpperCase(java.util.Locale.ROOT);
            if (!explicit.equals("ZONE") && !explicit.equals("MANUAL") && !explicit.equals("ATR")) {
                throw bad("stopSource 取值非法：" + calc.stopSource());
            }
            return explicit;
        }
        if (zonePublicId != null || "ZONE".equalsIgnoreCase(calc.stopMode())) {
            return "ZONE";
        }
        if (!isBlank(calc.stop())) {
            return "MANUAL";
        }
        return "ATR";
    }

    private static boolean isBlank(String value) {
        return value == null || value.isBlank();
    }

    private static ApiException bad(String message) {
        // 调用点传入的 message 均为中文文案（含中文透传的底层消息），直接透传
        return new ApiException(ErrorCode.VALIDATION_ERROR, HttpStatus.BAD_REQUEST, message)
                .withMessageZh(message);
    }

    private static ApiException conflict(String message) {
        // 调用点传入的 message 均为中文文案，直接透传为中文消息
        return new ApiException(ErrorCode.CONFLICT, HttpStatus.CONFLICT, message)
                .withMessageZh(message);
    }

    private static ApiException conflictWithCode(String code, String messageZh) {
        return new ApiException(ErrorCode.CONFLICT, HttpStatus.CONFLICT, code)
                .withMessageZh(messageZh);
    }
}
