package com.tradepulse.execution;

import java.math.BigDecimal;
import java.math.RoundingMode;
import java.time.Clock;
import java.time.Instant;
import java.util.ArrayList;
import java.util.Comparator;
import java.util.EnumMap;
import java.util.HashMap;
import java.util.HashSet;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.Objects;
import java.util.Set;
import java.util.function.Supplier;
import java.util.stream.Collectors;

import org.springframework.stereotype.Service;

import com.tradepulse.config.DeepcoinProperties;
import com.tradepulse.exchange.crypto.SecretCrypto;
import com.tradepulse.exchange.deepcoin.DeepcoinClient;
import com.tradepulse.exchange.deepcoin.DeepcoinCredentials;
import com.tradepulse.exchange.deepcoin.DeepcoinException;
import com.tradepulse.exchange.deepcoin.DeepcoinUnavailableException;
import com.tradepulse.exchange.domain.Connection;
import com.tradepulse.exchange.domain.Secret;
import com.tradepulse.exchange.repo.SecretRepository;
import com.tradepulse.execution.domain.OrderSubmitIntent;
import com.tradepulse.execution.repo.OrderSubmitIntentRepository;
import com.tradepulse.marketdata.domain.Candle;
import com.tradepulse.marketdata.repo.CandleRepository;
import com.tradepulse.paper.domain.Account;
import com.tradepulse.paper.domain.Order;
import com.tradepulse.paper.domain.Position;
import com.tradepulse.paper.repo.AccountRepository;
import com.tradepulse.paper.repo.PositionRepository;
import com.tradepulse.paper.support.OrderRiskEvaluation;
import com.tradepulse.paper.support.OrderRiskEvaluationRequest;
import com.tradepulse.position.domain.ExecutionMode;
import com.tradepulse.position.domain.Layer;
import com.tradepulse.position.domain.RiskLimit;
import com.tradepulse.position.domain.RiskLimitItem;
import com.tradepulse.position.domain.RiskLimits;
import com.tradepulse.position.domain.RiskState;
import com.tradepulse.position.domain.RiskTier;
import com.tradepulse.position.domain.StrategyAllocation;
import com.tradepulse.position.repo.ExecutionModeRepository;
import com.tradepulse.position.repo.RiskStateRepository;
import com.tradepulse.position.repo.StrategyAllocationRepository;
import com.tradepulse.position.service.OrderRiskEvaluator;
import com.tradepulse.position.service.RiskBasis;
import com.tradepulse.strategy.domain.Strategy;
import com.tradepulse.strategy.repo.StrategyRepository;
import com.tradepulse.subscription.domain.StrategySubscription;
import com.tradepulse.subscription.repo.StrategySubscriptionRepository;
import com.tradepulse.trade.domain.TradeTask;
import com.tradepulse.trade.repo.TradeTaskRepository;
import com.tradepulse.web.ApiException;

import lombok.RequiredArgsConstructor;
import tools.jackson.databind.JsonNode;
import tools.jackson.databind.json.JsonMapper;

/**
 * 统一真实执行准入（R20，规格 §4.3）：资格展示、enable、计划生成、建单钩子与内部准入接口
 * 共用同一份固定顺序、稳定原因码的检查实现。任一检查失败即短路返回。
 *
 * <p>两种口径：
 * <ul>
 *   <li><b>订单口径</b>（下单钩子、内部接口）：使用订单真实方向/开平/类型/杠杆/数量/限价；</li>
 *   <li><b>资格/开启口径</b>（GET eligibility、enable、轮询器计划检查）：没有具体订单，
 *       以 minSz×ctVal 的最小可下单量执行，杠杆不参与数值比较（只校验 leverage-info 回显
 *       cross/merge），保证金/桶预算按最小量与 1 倍杠杆估算。</li>
 * </ul>
 *
 * <p>只读：本服务只调用 Deepcoin 只读客户端（含公开合约规格），绝不调用任何设杠杆/下单/撤单等写接口。
 * 凭据只在调用栈内组成 {@link DeepcoinCredentials}，不写日志、不进异常消息。
 */
@Service
@RequiredArgsConstructor
public class RealExecutionAdmissionService {

    public static final Map<String, String> INSTRUMENT_MAP = Map.of(
            "BINANCE:SWAP:BTC-USDT", "BTC-USDT-SWAP",
            "BINANCE:SWAP:ETH-USDT", "ETH-USDT-SWAP");

    private static final Map<String, String> REVERSE_INSTRUMENT_MAP = INSTRUMENT_MAP.entrySet().stream()
            .collect(Collectors.toUnmodifiableMap(Map.Entry::getValue, Map.Entry::getKey));

    /** 开平映射：方向/开平 → {side, posSide}；不在表内一律 ORDER_COMBO_UNSUPPORTED。 */
    public static final Map<String, String[]> ORDER_COMBO_MAP = Map.of(
            "LONG:OPEN", new String[] {"buy", "long"},
            "LONG:CLOSE", new String[] {"sell", "long"},
            "SHORT:OPEN", new String[] {"sell", "short"},
            "SHORT:CLOSE", new String[] {"buy", "short"});

    private static final String FEE_BUFFER_RATE = "0.001";
    private static final String SAFETY_RATE = "0.05";
    private static final int MONEY_SCALE = 18;
    private static final Set<String> TERMINAL_STATES =
            Set.of("FILLED", "CANCELED", "REJECTED");
    private static final Set<String> UNKNOWN_PENDING_STATES = Set.of(
            OrderSubmitIntent.STATE_SENDING,
            OrderSubmitIntent.STATE_UNKNOWN,
            OrderSubmitIntent.STATE_BOOKING_HELD,
            OrderSubmitIntent.STATE_MANUAL_REVIEW);
    private static final List<String> SPEC_KEYS = List.of(
            "ctVal", "ctValCcy", "lotSz", "minSz", "tickSz", "maxMktSz", "maxLmtSz",
            "lever", "state", "quoteCcy", "ctType");
    private static final JsonMapper MAPPER = JsonMapper.builder().build();

    private final DeepcoinProperties properties;
    private final DeepcoinClient deepcoinClient;
    private final SecretCrypto secretCrypto;
    private final SecretRepository secretRepository;
    private final TradeTaskRepository taskRepository;
    private final AccountRepository accountRepository;
    private final StrategyRepository strategyRepository;
    private final StrategySubscriptionRepository subscriptionRepository;
    private final StrategyAllocationRepository allocationRepository;
    private final PositionRepository positionRepository;
    private final OrderSubmitIntentRepository intentRepository;
    private final CandleRepository candleRepository;
    private final RiskStateRepository riskStateRepository;
    private final OrderRiskEvaluator orderRiskEvaluator;
    private final RealExecutionRouteService routeService;
    private final ExecutionModeRepository executionModeRepository;

    /** 许可/价格新鲜度/冷静期统一时钟：生产 UTC 系统时钟，测试可注入固定时钟（useClock）。 */
    private Clock clock = Clock.systemUTC();

    /** 测试注入时钟（包级可见）：只影响本服务的当前时间判定。 */
    void useClock(Clock clock) {
        this.clock = clock == null ? Clock.systemUTC() : clock;
    }

    // ------------------------------------------------------------------
    // 对外入口

    /** 订单口径准入（建单钩子 / 内部准入接口）。 */
    public AdmissionResult evaluateOrder(Order order) {
        TradeTask task = order.getTradeTaskId() == null
                ? null
                : taskRepository.findById(order.getTradeTaskId()).orElse(null);
        return evaluate(orderRequest(order, task));
    }

    /** 订单 → 准入请求（内部准入接口/测试复用）。 */
    public AdmissionRequest orderRequest(Order order, TradeTask task) {
        String direction = upper(order.getDirection());
        String effect = upper(order.getPositionEffect());
        String orderType = upper(order.getOrderType() == null ? "MARKET" : order.getOrderType());
        int leverage = order.getLeverage() == null ? 1 : order.getLeverage();
        return new AdmissionRequest(
                task == null ? order.getTradeTaskId() : task.getId(),
                order.getAccountId(),
                task == null ? null : task.getStrategyId(),
                task == null ? null : task.getUserId(),
                order.getConnectionId(),
                order.getInstrumentId(),
                order.getAllocationId(),
                direction,
                effect,
                orderType,
                leverage,
                order.getQuantity(),
                order.getLimitPrice(),
                order.getId(),
                false,
                false,
                false,
                false);
    }

    /** 资格/开启口径（任务级）：最小量、无订单杠杆；enableMode=true 时跳过 TASK_DISABLED 与订阅一致性。 */
    public AdmissionResult evaluateTaskEligibility(TradeTask task, String direction, boolean enableMode) {
        if (task == null) {
            return evaluate(new AdmissionRequest(
                    null, null, null, null, null, null, null,
                    direction, "OPEN", "MARKET", null, null, null, null,
                    true, false, false, false));
        }
        return evaluate(new AdmissionRequest(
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
                false));
    }

    /** 新建交易前（账户 + 标的 + 可选连接）资格预估：跳过 TASK_* 与策略/订阅检查。 */
    public AdmissionResult evaluateAccountEligibility(
            Long ownerUserId, Long accountId, String instrumentId, Long connectionId) {
        return evaluate(new AdmissionRequest(
                null,
                accountId,
                null,
                ownerUserId,
                connectionId,
                instrumentId,
                null,
                "LONG",
                "OPEN",
                "MARKET",
                null,
                null,
                null,
                null,
                true,
                true,
                false,
                true));
    }

    /** 计划生成前的资格口径检查：按信号方向与最小量跑开关/路由/账户/风控/映射/规格/杠杆/D3 等非数量检查。 */
    public AdmissionResult evaluatePlan(Long taskId, String direction) {
        TradeTask task = taskId == null ? null : taskRepository.findById(taskId).orElse(null);
        if (task == null) {
            return evaluateTaskEligibility(null, direction, false);
        }
        AdmissionResult base = evaluateTaskEligibility(task, direction, false);
        return base;
    }

    /** 通用准入核心（无上下文：保持 R20 行为不变）。 */
    public AdmissionResult evaluate(AdmissionRequest request) {
        return evaluate(request, null);
    }

    /**
     * 通用准入核心（F-29 两阶段）：
     * <ul>
     *   <li>{@code context == null}：与旧实现完全一致；</li>
     *   <li>{@code context} 为阶段 A 录制上下文（{@code !replayMode()}）：行为不变，额外把交易所只读事实
     *       与执行模式录制到 context；</li>
     *   <li>{@code context} 为阶段 B 锁定回放上下文（{@code replayMode()}）：所有数据库读取来自
     *       {@link AdmissionEvalContext.LockedInputs}，交易所读取只回放阶段 A 录制（缺失即 fail-closed），
     *       风险评估运行在纯模式（不重跑写副作用）。</li>
     * </ul>
     */
    public AdmissionResult evaluate(AdmissionRequest request, AdmissionEvalContext context) {
        boolean replay = context != null && context.replayMode();
        AdmissionEvalContext.LockedInputs locked = replay ? context.locked() : null;
        List<AdmissionCheck> checks = new ArrayList<>();
        RealRiskSnapshot riskSnapshot = null;
        String direction = upper(request.direction());
        String effect = upper(request.positionEffect());
        String orderType = upper(request.orderType());
        boolean isClose = "CLOSE".equals(effect);
        boolean eligibility = request.eligibilityMode();
        String instrumentId = trim(request.instrumentId());

        // 1) 部署级真实提交总开关
        if (!properties.armed()) {
            return fail(checks, "REAL_SUBMIT_DISARMED",
                    "本轮未开启真实下单：部署级真实提交开关处于关闭状态");
        }
        pass(checks, "REAL_SUBMIT_ARMED", "部署级真实提交开关已开启");

        // 2) 交易意图 / 开启 / 归档
        TradeTask task = null;
        if (!request.skipTaskChecks()) {
            if (request.taskId() == null) {
                return fail(checks, "TASK_NOT_REAL", "交易不存在或未声明真实执行意图");
            }
            task = locked != null
                    ? locked.task()
                    : taskRepository.findById(request.taskId()).orElse(null);
            if (task == null || !TradeTask.EXECUTION_CHANNEL_REAL.equals(task.getExecutionChannel())) {
                return fail(checks, "TASK_NOT_REAL", "交易未声明真实执行意图（影子交易不发真实订单）");
            }
            pass(checks, "TASK_REAL", "交易已声明真实执行意图");
            if (!isClose && !request.skipTaskDisabled()) {
                if (!task.isEnabled() || task.getSuspendedReason() != null) {
                    return fail(checks, "TASK_DISABLED", "交易未开启或已暂停，不能真实开仓");
                }
                pass(checks, "TASK_ENABLED", "交易已开启");
            }
            if (task.isArchived()) {
                return fail(checks, "TASK_ARCHIVED", "交易已归档，不能真实执行");
            }
            pass(checks, "TASK_NOT_ARCHIVED", "交易未归档");
        }

        Long ownerUserId = task != null ? task.getUserId() : request.ownerUserId();
        Long accountId = task != null ? task.getAccountId() : request.accountId();
        Long strategyId = task != null ? task.getStrategyId() : request.strategyId();
        Long allocationId = request.allocationId() != null
                ? request.allocationId()
                : (task != null ? task.getAllocationId() : null);

        // 阶段 A 录制执行模式解析链（evaluate 本身不校验执行模式，但签发必须基于与评估同一份事实）
        if (context != null && !replay && task != null) {
            List<ExecutionMode> modeRows = accountId == null
                    ? List.of()
                    : executionModeRepository.findByAccountId(accountId);
            context.recordExecutionMode(AdmissionEvalContext.ExecutionModeResolution.resolve(
                    accountId, strategyId, instrumentId, modeRows));
        }

        // 3) 路由
        RouteOutcome route;
        if (locked != null) {
            route = task != null
                    ? routeService.validate(locked.connection(), task.getUserId(), task.getAccountId())
                    : routeService.validate(
                            locked.connection(), request.ownerUserId(), request.accountId());
        } else {
            route = task != null
                    ? routeService.routeOf(task)
                    : routeService.routeOfConnectionId(request.connectionId(), ownerUserId, accountId);
        }
        if (!route.ok()) {
            return fail(checks, route.code(), route.messageZh());
        }
        Connection connection = route.connection();
        pass(checks, "ROUTE_CONNECTION_OK", "执行连接可用");

        // 4) 账户状态
        Account account = locked != null
                ? locked.account()
                : (accountId == null ? null : accountRepository.findById(accountId).orElse(null));
        if (account == null) {
            return fail(checks, "ACCOUNT_NOT_LIVE", "账户不存在或不是 LIVE 的 CRYPTO 账户");
        }
        if (Account.STATUS_FROZEN.equals(account.getStatus())) {
            return fail(checks, "ACCOUNT_FROZEN", "账户已冻结");
        }
        pass(checks, "ACCOUNT_NOT_FROZEN", "账户未冻结");
        if (!"LIVE".equalsIgnoreCase(account.getMode())
                || !"CRYPTO".equalsIgnoreCase(account.getAssetClass())) {
            return fail(checks, "ACCOUNT_NOT_LIVE", "真实执行仅支持 LIVE 的 CRYPTO 账户");
        }
        pass(checks, "ACCOUNT_LIVE", "账户为 LIVE 加密账户");

        int leverageForCalc = eligibility
                ? 1
                : (request.leverage() == null ? 1 : request.leverage());
        boolean leverageInRange = leverageForCalc >= 1 && leverageForCalc <= 10;
        VenueAccess venue = new VenueAccess(connection, context);

        // 5) 既有风控：熔断/冷静期只拦开仓；平仓只减仓不受限
        if (!isClose) {
            RiskState riskState = locked != null
                    ? locked.riskState()
                    : riskStateRepository.findById(account.getId()).orElse(null);
            if (riskState != null && riskState.killed()) {
                return fail(checks, "RISK_KILL_SWITCH", "账户处于熔断状态：只允许减仓");
            }
            if (riskState != null && riskState.getCooldownUntil() != null
                    && riskState.getCooldownUntil().isAfter(Instant.now(clock))) {
                return fail(checks, "RISK_COOLDOWN", "账户处于冷静期，禁止开新仓");
            }
            pass(checks, "RISK_STATE_OK", "未熔断且不在冷静期");

            String riskInstId = INSTRUMENT_MAP.get(instrumentId);
            if (riskInstId != null && leverageInRange) {
                BigDecimal riskQty = request.baseQty();
                BigDecimal riskEntry = null;
                if (eligibility) {
                    try {
                        SpecOutcome earlySpec = venue.spec(riskInstId);
                        if (earlySpec != null && earlySpec.valid()) {
                            riskQty = earlySpec.minSz().multiply(earlySpec.ctVal());
                        }
                    } catch (VenueReadFailure ignored) {
                        // 交易所读失败在 #8 报 VENUE_READ_FAILED；此处跳过限额评估但仍先拦截熔断/冷静期
                    }
                }
                PriceInfo priceInfo = resolvePrice(instrumentId, task == null ? null : task.getBarInterval(), context);
                if (priceInfo != null && priceInfo.close() != null && priceInfo.close().signum() > 0) {
                    riskEntry = priceInfo.close();
                } else if (request.limitPrice() != null && request.limitPrice().signum() > 0) {
                    riskEntry = request.limitPrice();
                }
                if (riskQty != null && riskQty.signum() > 0 && riskEntry != null && riskEntry.signum() > 0) {
                    try {
                        riskSnapshot = venue.riskSnapshot(task == null ? null : task.getBarInterval());
                    } catch (VenueReadFailure ex) {
                        return fail(checks, "VENUE_READ_FAILED", ex.getMessageZh());
                    }
                    RiskBasis basis = riskBasisOf(riskSnapshot);
                    OrderRiskEvaluator.RiskInputs riskInputs = locked == null
                            ? null
                            : new OrderRiskEvaluator.RiskInputs(
                                    locked.allocationsById().get(allocationId),
                                    locked.positionConfig(),
                                    locked.effectiveRiskLimits(),
                                    locked.riskState());
                    try {
                        OrderRiskEvaluator.EvaluationResult result = orderRiskEvaluator.evaluateCoreWithBasis(
                                account,
                                instrumentId,
                                riskQty.toPlainString(),
                                riskEntry.toPlainString(),
                                null,
                                leverageForCalc,
                                null,
                                null,
                                null,
                                strategyId,
                                OrderRiskEvaluationRequest.MODE_LIVE,
                                allocationId,
                                basis,
                                riskInputs);
                        if (!result.allowed()) {
                            String blocked = asRiskEvaluation(result).blockedMessage();
                            return fail(checks, "RISK_LIMIT_BREACH", blocked, null, null, riskSnapshot);
                        }
                    } catch (ApiException ex) {
                        String message = ex.getMessageZh() != null ? ex.getMessageZh() : ex.getMessage();
                        return fail(checks, "RISK_LIMIT_BREACH", message, null, null, riskSnapshot);
                    } catch (RuntimeException ex) {
                        return fail(checks, "RISK_LIMIT_BREACH",
                                "风控校验失败：" + safeMessage(ex), null, null, riskSnapshot);
                    }
                    pass(checks, "RISK_LIMITS_OK", "既有风控限额校验通过");
                }
            } else {
                pass(checks, "RISK_LIMITS_OK", "跳过限额评估（标的未映射或杠杆超出范围）");
            }
        }

        // 6) 策略与订阅一致性（平仓只减仓不依赖执行配置）
        boolean skipSubscription = request.skipStrategyAndSubscription()
                || request.skipTaskDisabled()
                || isClose;
        if (!request.skipStrategyAndSubscription()) {
            Strategy strategy = locked != null
                    ? locked.strategy()
                    : (strategyId == null ? null : strategyRepository.findById(strategyId).orElse(null));
            if (strategy == null
                    || strategy.isPlatform()
                    || !"ACTIVE".equalsIgnoreCase(strategy.getStatus())
                    || !Objects.equals(strategy.getUserId(), ownerUserId)
                    || !Objects.equals(strategy.getAssetClass(), account.getAssetClass())) {
                return fail(checks, "STRATEGY_MISMATCH", "策略不可用（非 ACTIVE、非属主或市场不一致）", null, null, riskSnapshot);
            }
            pass(checks, "STRATEGY_OK", "策略可用且与账户市场一致");

            if (!skipSubscription) {
                StrategySubscription subscription = locked != null
                        ? locked.subscription()
                        : (task == null || task.getSubscriptionId() == null
                                ? null
                                : subscriptionRepository.findById(task.getSubscriptionId()).orElse(null));
                if (!subscriptionMatches(subscription, task, account, allocationId, locked)) {
                    return fail(checks, "SUBSCRIPTION_MISMATCH",
                            "订阅未启用或执行配置与交易账户/资金桶不一致", null, null, riskSnapshot);
                }
                pass(checks, "SUBSCRIPTION_OK", "订阅与执行配置一致");
            }
        }

        // 7) 品种映射
        String instId = INSTRUMENT_MAP.get(instrumentId);
        if (instId == null) {
            return fail(checks, "INSTRUMENT_NOT_MAPPED",
                    "标的未映射到 Deepcoin 永续合约（仅支持 BINANCE:SWAP:BTC-USDT / ETH-USDT）", null, null, riskSnapshot);
        }
        pass(checks, "INSTRUMENT_MAPPED", "标的已映射为 " + instId);

        // 8) 交易所只读预检
        DeepcoinCredentials creds;
        try {
            creds = venue.creds();
        } catch (VenueReadFailure ex) {
            return fail(checks, "VENUE_READ_FAILED", ex.getMessageZh(), null, null, riskSnapshot);
        }

        SpecOutcome spec;
        try {
            spec = venue.spec(instId);
        } catch (VenueReadFailure ex) {
            return fail(checks, "VENUE_READ_FAILED", ex.getMessageZh(), null, null, riskSnapshot);
        }
        if (spec == null || !spec.readable()) {
            return fail(checks, "VENUE_READ_FAILED", "交易所合约规格读取失败", null, null, riskSnapshot);
        }
        if (!spec.valid()) {
            return fail(checks, "INSTRUMENT_SPEC_INVALID", spec.messageZh(), null, null, riskSnapshot);
        }
        pass(checks, "INSTRUMENT_SPEC_OK", "合约规格有效：" + instId);

        if (!eligibility && !leverageInRange) {
            return fail(checks, "LEVERAGE_OUT_OF_RANGE", "杠杆必须在 1–10 之间", null, null, riskSnapshot);
        }
        pass(checks, "LEVERAGE_RANGE_OK", eligibility ? "资格口径不校验订单杠杆数值" : "杠杆在 1–10 范围内");

        JsonNode leverageNode;
        try {
            leverageNode = venue.leverageInfo(creds, instId);
        } catch (VenueReadFailure ex) {
            return fail(checks, "VENUE_READ_FAILED", ex.getMessageZh(), null, null, riskSnapshot);
        }
        if (leverageNode == null || !leverageNode.isObject()) {
            return fail(checks, "VENUE_READ_FAILED", "交易所杠杆信息响应格式异常", null, null, riskSnapshot);
        }
        String mgnMode = rawField(leverageNode, "mgnMode");
        String mrgPosition = rawField(leverageNode, "mrgPosition");
        if (!"cross".equalsIgnoreCase(mgnMode) || !"merge".equalsIgnoreCase(mrgPosition)) {
            return fail(checks, "LEVERAGE_MISMATCH",
                    "交易所杠杆/持仓模式未回显 cross/merge（mgnMode=" + safeText(mgnMode)
                            + ", mrgPosition=" + safeText(mrgPosition) + "）", null, null, riskSnapshot);
        }
        if (!eligibility) {
            BigDecimal exchangeLever = parseDecimal(rawField(leverageNode, "lever"));
            if (exchangeLever == null
                    || exchangeLever.compareTo(BigDecimal.valueOf(leverageForCalc)) != 0) {
                return fail(checks, "LEVERAGE_MISMATCH",
                        "交易所当前杠杆 " + safeText(rawField(leverageNode, "lever"))
                                + " 与订单杠杆 " + leverageForCalc + " 不一致（不自动修改杠杆）", null, null, riskSnapshot);
            }
        }
        pass(checks, "LEVERAGE_OK", "交易所杠杆与持仓模式校验通过");

        String[] combo = ORDER_COMBO_MAP.get(direction + ":" + effect);
        if (combo == null
                || (!"MARKET".equals(orderType) && !"LIMIT".equals(orderType))
                || (!"LONG".equals(direction) && !"SHORT".equals(direction))) {
            return fail(checks, "ORDER_COMBO_UNSUPPORTED",
                    "不支持的买卖/开平/保证金模式组合（固定 tdMode=cross, mrgPosition=merge）", null, null, riskSnapshot);
        }
        String side = combo[0];
        String posSide = combo[1];
        pass(checks, "ORDER_COMBO_OK", "订单组合受支持：side=" + side + ", posSide=" + posSide);

        BigDecimal baseQty = request.baseQty();
        if (eligibility && baseQty == null) {
            baseQty = spec.minSz().multiply(spec.ctVal());
        }
        BigDecimal contracts = computeContracts(baseQty, spec, orderType);
        if (contracts == null) {
            return fail(checks, "SIZE_BELOW_MIN", "数量过小，换算后无法形成最小可下单张数", null, null, riskSnapshot);
        }
        if (contracts.stripTrailingZeros().scale() > 0) {
            return fail(checks, "INSTRUMENT_SPEC_INVALID", "换算张数不是整数", null, null, riskSnapshot);
        }
        if (contracts.compareTo(spec.minSz()) < 0) {
            return fail(checks, "SIZE_BELOW_MIN",
                    "换算张数 " + plain(contracts) + " 低于最小下单量 " + plain(spec.minSz()), null, null, riskSnapshot);
        }
        BigDecimal maxSize = "LIMIT".equals(orderType) ? spec.maxLmtSz() : spec.maxMktSz();
        if (contracts.compareTo(maxSize) > 0) {
            return fail(checks, "SIZE_ABOVE_MAX",
                    "换算张数 " + plain(contracts) + " 超过最大下单量 " + plain(maxSize), null, null, riskSnapshot);
        }
        pass(checks, "SIZE_OK", "换算张数 " + plain(contracts) + " 在允许范围内");

        PriceInfo priceInfo = resolvePrice(
                instrumentId, task == null ? null : task.getBarInterval(), context);
        if (priceInfo == null || priceInfo.close() == null || priceInfo.close().signum() <= 0) {
            return fail(checks, "PRICE_MISSING", "缺少行情标的最新收盘价", null, null, riskSnapshot);
        }
        BigDecimal limitPrice = null;
        if ("LIMIT".equals(orderType)) {
            limitPrice = request.limitPrice();
            if (limitPrice == null || limitPrice.signum() <= 0) {
                return fail(checks, "PRICE_MISSING", "限价单必须提供大于 0 的 limit_price", null, null, riskSnapshot);
            }
        }
        if (priceInfo.stale(Instant.now(clock))) {
            return fail(checks, "PRICE_STALE", "最新收盘价已过期（超过 max(3×交易周期, 5 分钟)）", null, null, riskSnapshot);
        }
        BigDecimal refPrice = priceInfo.close();
        pass(checks, "PRICE_OK", "参考价 " + plain(refPrice));

        BigDecimal ctVal = spec.ctVal();
        BigDecimal notional = contracts.multiply(ctVal).multiply(refPrice);
        BigDecimal initialMargin = notional.divide(
                BigDecimal.valueOf(leverageForCalc), MONEY_SCALE, RoundingMode.DOWN);
        BigDecimal feeBuffer = notional.multiply(new BigDecimal(FEE_BUFFER_RATE));
        BigDecimal safety = initialMargin.multiply(new BigDecimal(SAFETY_RATE));
        BigDecimal required = initialMargin.add(feeBuffer).add(safety);

        Map<String, Object> specMap = new LinkedHashMap<>();
        for (String key : SPEC_KEYS) {
            specMap.put(key, spec.raw().getOrDefault(key, ""));
        }
        String specJson = MAPPER.writeValueAsString(specMap);
        AdmissionSnapshot snapshot = new AdmissionSnapshot(
                instId,
                spec.raw().getOrDefault("ctVal", ""),
                spec.raw().getOrDefault("ctValCcy", ""),
                spec.raw().getOrDefault("lotSz", ""),
                spec.raw().getOrDefault("minSz", ""),
                spec.raw().getOrDefault("tickSz", ""),
                spec.raw().getOrDefault("maxMktSz", ""),
                spec.raw().getOrDefault("maxLmtSz", ""),
                plain(contracts),
                leverageForCalc,
                plain(refPrice),
                plain(initialMargin),
                plain(feeBuffer),
                plain(safety),
                plain(required));

        if (!isClose) {
            if (riskSnapshot == null) {
                try {
                    riskSnapshot = venue.riskSnapshot(task == null ? null : task.getBarInterval());
                } catch (VenueReadFailure ex) {
                    return fail(checks, "VENUE_READ_FAILED", ex.getMessageZh(),
                            snapshot, specJson, riskSnapshot);
                }
            }
            BigDecimal available = riskSnapshot.available();
            if (required.compareTo(available) > 0) {
                return fail(checks, "MARGIN_INSUFFICIENT",
                        "估算所需保证金 " + plain(required) + " 超过交易所可用余额 " + plain(available),
                        snapshot, specJson, riskSnapshot);
            }
            pass(checks, "MARGIN_OK", "估算所需保证金 " + plain(required) + " ≤ 可用余额 " + plain(available));

            BucketOutcome bucket = checkBucket(
                    account, task, allocationId, initialMargin, request.orderId(), locked);
            if (!bucket.ok()) {
                return fail(checks, "BUCKET_BUDGET_EXCEEDED", bucket.messageZh(), snapshot, specJson, riskSnapshot);
            }
            pass(checks, "BUCKET_BUDGET_OK", "资金桶预算充足");
        }

        // 9) 开仓的 D3 与来源不明校验 / 10) 平仓专属校验
        if (!isClose) {
            Long currentTaskId = task == null ? null : task.getId();
            if (hasOtherTradeOccupancy(account.getId(), instrumentId, instId, currentTaskId, locked)) {
                return fail(checks, "D3_TRADE_OCCUPIED",
                        "同账户同合约上已有其它交易的真实执行持仓或未终态意图",
                        snapshot, specJson, riskSnapshot);
            }
            pass(checks, "D3_OK", "同合约无其它交易占用");

            if (currentTaskId != null && hasUnknownPendingIntent(currentTaskId, locked)) {
                return fail(checks, "UNKNOWN_ORDER_PENDING",
                        "本交易存在待核对（SENDING/UNKNOWN/BOOKING_HELD/MANUAL_REVIEW）的真实执行意图",
                        snapshot, specJson, riskSnapshot);
            }
            pass(checks, "UNKNOWN_ORDERS_CLEAR", "本交易无待核对意图");

            JsonNode positionsNode;
            try {
                positionsNode = venue.positions(creds, instId);
            } catch (VenueReadFailure ex) {
                return fail(checks, "VENUE_READ_FAILED", ex.getMessageZh(), snapshot, specJson, riskSnapshot);
            }
            Map<String, BigDecimal> exchangeBySide;
            try {
                exchangeBySide = parsePositionContracts(positionsNode, instId);
            } catch (VenueReadFailure ex) {
                return fail(checks, "VENUE_READ_FAILED", ex.getMessageZh(), snapshot, specJson, riskSnapshot);
            }
            if (!positionsAttributedToTask(
                    exchangeBySide, account.getId(), instrumentId, currentTaskId, ctVal, locked)) {
                return fail(checks, "VENUE_POSITION_UNATTRIBUTED",
                        "交易所该合约存在无法归属本交易的持仓（方向/张数与本地归属不一致）",
                        snapshot, specJson, riskSnapshot);
            }
            pass(checks, "VENUE_POSITIONS_OK", "交易所持仓可完全归属本交易");

            JsonNode pendingNode;
            try {
                pendingNode = venue.pendingOrders(creds, instId);
            } catch (VenueReadFailure ex) {
                return fail(checks, "VENUE_READ_FAILED", ex.getMessageZh(), snapshot, specJson, riskSnapshot);
            }
            if (pendingNode == null || !pendingNode.isArray()) {
                return fail(checks, "VENUE_READ_FAILED", "交易所未成交订单响应格式异常",
                        snapshot, specJson, riskSnapshot);
            }
            if (!pendingOrdersAttributed(
                    pendingNode, connection.getId(), account.getId(), instId, locked)) {
                return fail(checks, "VENUE_ORDER_UNATTRIBUTED",
                        "交易所未成交订单存在不属于本连接本地意图的 clOrdId",
                        snapshot, specJson, riskSnapshot);
            }
            pass(checks, "VENUE_PENDING_ORDERS_OK", "交易所未成交订单均可归属本地意图");
        } else {
            Long currentTaskId = task == null ? null : task.getId();
            List<Position> local = currentTaskId == null
                    ? List.of()
                    : accountInstrumentPositions(locked, account.getId(), instrumentId)
                            .stream()
                            .filter(p -> Objects.equals(currentTaskId, p.getTradeTaskId()))
                            .filter(p -> p.getQuantity() != null && p.getQuantity().signum() > 0)
                            .filter(p -> direction == null
                                    || direction.equalsIgnoreCase(normalizeDirection(p.getDirection())))
                            .toList();
            BigDecimal localQty = local.stream()
                    .map(Position::getQuantity)
                    .reduce(BigDecimal.ZERO, BigDecimal::add);
            if (currentTaskId == null || local.isEmpty() || baseQty == null
                    || localQty.compareTo(baseQty) < 0) {
                return fail(checks, "POSITION_NOT_OWNED",
                        "本地没有本交易可平的持仓行（或数量不足）", snapshot, specJson, riskSnapshot);
            }
            pass(checks, "POSITION_OWNED", "本交易本地持仓可用");

            JsonNode positionsNode;
            try {
                positionsNode = venue.positions(creds, instId);
            } catch (VenueReadFailure ex) {
                return fail(checks, "VENUE_READ_FAILED", ex.getMessageZh(), snapshot, specJson, riskSnapshot);
            }
            Map<String, BigDecimal> exchangeBySide;
            try {
                exchangeBySide = parsePositionContracts(positionsNode, instId);
            } catch (VenueReadFailure ex) {
                return fail(checks, "VENUE_READ_FAILED", ex.getMessageZh(), snapshot, specJson, riskSnapshot);
            }
            BigDecimal exchangeContracts = exchangeBySide.getOrDefault(posSide, BigDecimal.ZERO);
            if (exchangeContracts.compareTo(contracts) < 0) {
                return fail(checks, "VENUE_POSITION_INSUFFICIENT",
                        "交易所对应 " + instId + "/" + posSide + " 持仓张数 " + plain(exchangeContracts)
                                + " 小于平仓张数 " + plain(contracts),
                        snapshot, specJson, riskSnapshot);
            }
            pass(checks, "VENUE_POSITION_SUFFICIENT", "交易所可平持仓充足");

            // 平仓同样需要为 F-26 短期授权提供交易所只读快照（gate.exchange）；
            // 风控限额检查仍按平仓豁免跳过。建单前钩子（orderId 为空）不读挂单，保持 R20
            // 只平仓路径的只读端点集合不变；内部准入（已有订单，orderId 非空）读取完整快照。
            if (riskSnapshot == null) {
                try {
                    riskSnapshot = venue.riskSnapshot(
                            task == null ? null : task.getBarInterval(),
                            request.orderId() != null);
                } catch (VenueReadFailure ex) {
                    return fail(checks, "VENUE_READ_FAILED", ex.getMessageZh(),
                            snapshot, specJson, riskSnapshot);
                }
            }
        }

        return new AdmissionResult(true, List.copyOf(checks), snapshot, specJson, riskSnapshot);
    }

    // ------------------------------------------------------------------
    // 平仓停用前校验（规格 §4.4）

    /** 交易所持仓证明：交易所在该合约的方向/张数与本交易本地持仓逐方向完全一致。 */
    public VenuePositionsVerification verifyClosePositions(TradeTask task, List<Position> positions) {
        if (task == null || positions == null || positions.isEmpty()) {
            return VenuePositionsVerification.verified();
        }
        RouteOutcome route = routeService.routeOf(task);
        if (!route.ok()) {
            return VenuePositionsVerification.failed(
                    "执行连接不可用：" + route.messageZh());
        }
        String instId = INSTRUMENT_MAP.get(task.getInstrumentId());
        if (instId == null) {
            return VenuePositionsVerification.failed("标的未映射到 Deepcoin 永续合约");
        }
        VenueAccess venue = new VenueAccess(route.connection(), null);
        SpecOutcome spec;
        Map<String, BigDecimal> exchangeBySide;
        try {
            DeepcoinCredentials creds = venue.creds();
            spec = venue.spec(instId);
            if (spec == null || !spec.readable()) {
                return VenuePositionsVerification.failed("交易所合约规格读取失败");
            }
            if (!spec.valid()) {
                return VenuePositionsVerification.failed("合约规格无效：" + spec.messageZh());
            }
            JsonNode positionsNode = venue.positions(creds, instId);
            exchangeBySide = parsePositionContracts(positionsNode, instId);
        } catch (VenueReadFailure ex) {
            return VenuePositionsVerification.failed("交易所持仓读取失败：" + ex.getMessageZh());
        }
        BigDecimal ctVal = spec.ctVal();
        Map<String, BigDecimal> localByDirection = new HashMap<>();
        for (Position position : positions) {
            if (position.getQuantity() == null || position.getQuantity().signum() <= 0) {
                continue;
            }
            String dir = normalizeDirection(position.getDirection());
            localByDirection.merge(dir, position.getQuantity(), BigDecimal::add);
        }
        Set<String> sides = new HashSet<>();
        sides.addAll(exchangeBySide.keySet());
        if (localByDirection.containsKey("LONG")) {
            sides.add("long");
        }
        if (localByDirection.containsKey("SHORT")) {
            sides.add("short");
        }
        for (String side : sides) {
            String direction = "long".equals(side) ? "LONG" : "SHORT";
            BigDecimal localQty = localByDirection.getOrDefault(direction, BigDecimal.ZERO);
            BigDecimal exchangeContracts = exchangeBySide.getOrDefault(side, BigDecimal.ZERO);
            BigDecimal exchangeBaseQty = exchangeContracts.multiply(ctVal);
            BigDecimal localBaseQty = localQty;
            if (localBaseQty.compareTo(exchangeBaseQty) != 0) {
                return VenuePositionsVerification.failed(
                        "交易所 " + instId + "/" + side + " 持仓 " + plain(exchangeContracts)
                                + " 张（" + plain(exchangeBaseQty) + "）与本地 "
                                + direction + " 持仓 " + plain(localBaseQty) + " 不一致");
            }
        }
        return VenuePositionsVerification.verified();
    }

    // ------------------------------------------------------------------
    // 内部检查

    private boolean subscriptionMatches(
            StrategySubscription subscription,
            TradeTask task,
            Account account,
            Long allocationId,
            AdmissionEvalContext.LockedInputs locked) {
        if (subscription == null || !"ACTIVE".equalsIgnoreCase(subscription.getStatus())) {
            return false;
        }
        Map<String, Object> execution = subscription.getExecutionJson();
        if (execution == null) {
            return false;
        }
        String accountPublicId = account.getPublicId() == null ? "" : account.getPublicId().toString();
        Object execAccount = execution.get("accountPublicId");
        if (execAccount == null || !accountPublicId.equalsIgnoreCase(String.valueOf(execAccount).trim())) {
            return false;
        }
        if (task == null) {
            return true;
        }
        Long taskAllocationId = allocationId != null ? allocationId : task.getAllocationId();
        Object execAllocation = execution.get("allocationPublicId");
        if (taskAllocationId != null) {
            StrategyAllocation allocation = locked != null
                    ? locked.allocationsById().get(taskAllocationId)
                    : allocationRepository.findById(taskAllocationId).orElse(null);
            if (allocation == null) {
                return false;
            }
            return execAllocation != null
                    && allocation.getPublicId().toString()
                            .equalsIgnoreCase(String.valueOf(execAllocation).trim());
        }
        return execAllocation == null || String.valueOf(execAllocation).isBlank();
    }

    private boolean hasOtherTradeOccupancy(
            Long accountId,
            String marketInstrumentId,
            String instId,
            Long currentTaskId,
            AdmissionEvalContext.LockedInputs locked) {
        List<OrderSubmitIntent> intents;
        if (locked != null) {
            intents = locked.lockedIntents().stream()
                    .filter(i -> Objects.equals(accountId, i.getAccountId())
                            && Objects.equals(instId, i.getInstId()))
                    .toList();
        } else {
            intents = intentRepository.findByAccountIdAndInstId(accountId, instId);
        }
        for (OrderSubmitIntent intent : intents) {
            if (TERMINAL_STATES.contains(intent.getState())) {
                continue;
            }
            if (currentTaskId == null || !Objects.equals(currentTaskId, intent.getTradeTaskId())) {
                return true;
            }
        }
        List<Position> positions =
                accountInstrumentPositions(locked, accountId, marketInstrumentId).stream()
                        .filter(p -> p.getQuantity() != null && p.getQuantity().signum() > 0)
                        .filter(p -> p.getTradeTaskId() != null)
                        .filter(p -> currentTaskId == null
                                || !Objects.equals(currentTaskId, p.getTradeTaskId()))
                        .toList();
        if (positions.isEmpty()) {
            return false;
        }
        Set<Long> taskIds = positions.stream()
                .map(Position::getTradeTaskId)
                .collect(Collectors.toSet());
        for (TradeTask other : taskRepository.findAllById(taskIds)) {
            if (TradeTask.EXECUTION_CHANNEL_REAL.equals(other.getExecutionChannel())) {
                return true;
            }
        }
        return false;
    }

    private boolean hasUnknownPendingIntent(
            Long taskId, AdmissionEvalContext.LockedInputs locked) {
        List<OrderSubmitIntent> intents;
        if (locked != null) {
            intents = locked.lockedIntents().stream()
                    .filter(i -> Objects.equals(taskId, i.getTradeTaskId()))
                    .toList();
        } else {
            intents = intentRepository.findByTradeTaskId(taskId);
        }
        for (OrderSubmitIntent intent : intents) {
            if (UNKNOWN_PENDING_STATES.contains(intent.getState())) {
                return true;
            }
        }
        return false;
    }

    private boolean hasUnknownPendingIntent(Long taskId) {
        for (OrderSubmitIntent intent : intentRepository.findByTradeTaskId(taskId)) {
            if (UNKNOWN_PENDING_STATES.contains(intent.getState())) {
                return true;
            }
        }
        return false;
    }

    private boolean positionsAttributedToTask(
            Map<String, BigDecimal> exchangeBySide,
            Long accountId,
            String marketInstrumentId,
            Long currentTaskId,
            BigDecimal ctVal,
            AdmissionEvalContext.LockedInputs locked) {
        boolean hasExchangePosition = exchangeBySide.values().stream()
                .anyMatch(v -> v != null && v.signum() > 0);
        if (!hasExchangePosition) {
            return true;
        }
        if (currentTaskId == null) {
            return false;
        }
        Map<String, BigDecimal> localByDirection = new HashMap<>();
        for (Position position : accountInstrumentPositions(locked, accountId, marketInstrumentId)) {
            if (!Objects.equals(currentTaskId, position.getTradeTaskId())
                    || position.getQuantity() == null
                    || position.getQuantity().signum() <= 0) {
                continue;
            }
            localByDirection.merge(
                    normalizeDirection(position.getDirection()),
                    position.getQuantity(),
                    BigDecimal::add);
        }
        for (Map.Entry<String, BigDecimal> entry : exchangeBySide.entrySet()) {
            if (entry.getValue() == null || entry.getValue().signum() == 0) {
                continue;
            }
            String direction = "long".equals(entry.getKey()) ? "LONG" : "SHORT";
            BigDecimal localQty = localByDirection.get(direction);
            BigDecimal exchangeBaseQty = entry.getValue().multiply(ctVal);
            if (localQty == null || localQty.compareTo(exchangeBaseQty) != 0) {
                return false;
            }
        }
        return true;
    }

    private boolean pendingOrdersAttributed(
            JsonNode pendingNode,
            Long connectionId,
            Long accountId,
            String instId,
            AdmissionEvalContext.LockedInputs locked) {
        for (JsonNode row : pendingNode) {
            if (row == null || !row.isObject()) {
                return false;
            }
            String clOrdId = rawField(row, "clOrdId");
            if (clOrdId.isBlank()) {
                return false;
            }
            OrderSubmitIntent intent;
            if (locked != null) {
                String wanted = clOrdId.trim();
                intent = locked.lockedIntents().stream()
                        .filter(candidate -> wanted.equals(candidate.getClientOrderId()))
                        .findFirst()
                        .orElse(null);
            } else {
                intent = intentRepository.findByClientOrderId(clOrdId.trim()).orElse(null);
            }
            if (intent == null
                    || !Objects.equals(intent.getConnectionId(), connectionId)
                    || !Objects.equals(intent.getAccountId(), accountId)
                    || !Objects.equals(intent.getInstId(), instId)) {
                return false;
            }
        }
        return true;
    }

    private BucketOutcome checkBucket(
            Account account,
            TradeTask task,
            Long allocationId,
            BigDecimal initialMargin,
            Long excludeOrderId,
            AdmissionEvalContext.LockedInputs locked) {
        Long bucketId = allocationId;
        StrategyAllocation bucketRow = null;
        BigDecimal bucketAmount;
        if (bucketId != null) {
            StrategyAllocation bucket = locked != null
                    ? locked.allocationsById().get(bucketId)
                    : allocationRepository.findById(bucketId).orElse(null);
            if (bucket == null) {
                return BucketOutcome.failed("本地资金桶不存在（allocationId=" + bucketId + "）");
            }
            if (StrategyAllocation.STATUS_CLOSED.equals(bucket.getStatus())) {
                return BucketOutcome.failed("本地资金桶已关闭");
            }
            bucketRow = bucket;
            bucketAmount = bucket.getAllocatedAmount();
        } else if (task != null) {
            StrategyAllocation existing;
            if (locked != null) {
                existing = locked.fallbackBucket();
            } else {
                existing = task.getStrategyId() == null
                        ? null
                        : allocationRepository
                                .findByAccountIdAndStrategyId(account.getId(), task.getStrategyId())
                                .orElse(null);
            }
            if (existing != null) {
                if (StrategyAllocation.STATUS_CLOSED.equals(existing.getStatus())) {
                    return BucketOutcome.failed("本地资金桶已关闭");
                }
                bucketId = existing.getId();
                bucketRow = existing;
                bucketAmount = existing.getAllocatedAmount();
            } else {
                bucketAmount = task.getAmount();
            }
        } else {
            // 账户级资格预估没有资金桶/金额输入：不做桶预算判断
            return BucketOutcome.passed();
        }
        if (bucketAmount == null) {
            bucketAmount = BigDecimal.ZERO;
        }
        BigDecimal used = BigDecimal.ZERO;
        if (bucketRow != null) {
            used = locked != null
                    ? bucketUsedMarginLocked(locked, bucketRow, excludeOrderId)
                    : bucketUsedMarginUnlocked(bucketRow, excludeOrderId);
        }
        if (used.add(initialMargin).compareTo(bucketAmount) > 0) {
            return BucketOutcome.failed(
                    "资金桶预算不足：已占用 " + plain(used) + " + 本次 " + plain(initialMargin)
                            + " > 桶金额 " + plain(bucketAmount));
        }
        return BucketOutcome.passed();
    }

    /**
     * F-34 未锁路径桶已占用保证金：显式 allocation_id = bucketId，或 allocation_id 为空且
     * task 归属于该桶；只统计 trade_task_id 非空行。
     */
    private BigDecimal bucketUsedMarginUnlocked(
            StrategyAllocation bucketRow, Long excludeOrderId) {
        BigDecimal used = BigDecimal.ZERO;
        if (bucketRow == null) {
            return used;
        }
        Long bucketId = bucketRow.getId();
        Long bucketAccountId = bucketRow.getAccountId();
        Long bucketStrategyId = bucketRow.getStrategyId();
        List<Position> bucketPositions = positionRepository.findByBucketAttribution(
                bucketId, bucketAccountId, bucketStrategyId);
        List<OrderSubmitIntent> bucketIntents = intentRepository.findOpenBudgetIntentsByBucket(
                bucketId, bucketAccountId, bucketStrategyId);
        Set<Long> taskIds = new HashSet<>();
        for (Position position : bucketPositions) {
            if (position.getTradeTaskId() != null) {
                taskIds.add(position.getTradeTaskId());
            }
        }
        for (OrderSubmitIntent intent : bucketIntents) {
            if (intent.getTradeTaskId() != null) {
                taskIds.add(intent.getTradeTaskId());
            }
        }
        Map<Long, TradeTask> tasksById = taskIds.isEmpty()
                ? Map.of()
                : taskRepository.findAllById(taskIds).stream()
                        .collect(Collectors.toMap(TradeTask::getId, t -> t));
        for (Position position : bucketPositions) {
            if (!positionBelongsToBucket(position, bucketRow, tasksById)) {
                continue;
            }
            TradeTask owner = tasksById.get(position.getTradeTaskId());
            if (owner != null
                    && TradeTask.EXECUTION_CHANNEL_REAL.equals(owner.getExecutionChannel())
                    && position.getMargin() != null) {
                used = used.add(position.getMargin());
            }
        }
        for (OrderSubmitIntent intent : bucketIntents) {
            if (excludeOrderId != null && excludeOrderId.equals(intent.getOrderId())) {
                continue;
            }
            if (!intentBelongsToBucket(intent, bucketRow, tasksById)) {
                continue;
            }
            if (intent.getEstMargin() != null) {
                used = used.add(intent.getEstMargin());
            }
        }
        return used;
    }

    /**
     * 桶已占用保证金（F-29/C.1 + F-34）：与 checkBucket 同一口径，但只读锁定行：
     * 桶内 REAL 交易持仓的 {@code position.margin} 之和 + 桶内非终态 OPEN 意图（排除本意图）
     * 的 {@code est_margin}。持仓/意图归属包含显式 allocation_id = bucketId，以及
     * allocation_id 为空且其 task 归属于该桶（同 account 且 task.allocationId = bucketId，
     * 或 task.allocationId 为空且 task.strategyId = bucket.strategyId）；只统计 trade_task_id
     * 非空行。阶段 B 重评与许可证 gate 落库共用，阶段 A 仍走仓储查询。
     */
    public BigDecimal bucketUsedMarginLocked(
            AdmissionEvalContext.LockedInputs locked,
            StrategyAllocation bucketRow,
            Long excludeOrderId) {
        BigDecimal used = BigDecimal.ZERO;
        if (locked == null || bucketRow == null) {
            return used;
        }
        Set<Long> taskIds = new HashSet<>();
        for (Position position : locked.positions()) {
            if (position != null && position.getTradeTaskId() != null) {
                taskIds.add(position.getTradeTaskId());
            }
        }
        for (OrderSubmitIntent intent : locked.lockedIntents()) {
            if (intent != null && intent.getTradeTaskId() != null) {
                taskIds.add(intent.getTradeTaskId());
            }
        }
        Map<Long, TradeTask> tasksById = new HashMap<>();
        if (locked.task() != null && taskIds.contains(locked.task().getId())) {
            tasksById.put(locked.task().getId(), locked.task());
        }
        Set<Long> remainingIds = taskIds.stream()
                .filter(id -> !tasksById.containsKey(id))
                .collect(Collectors.toSet());
        if (!remainingIds.isEmpty()) {
            for (TradeTask other : taskRepository.findAllById(remainingIds)) {
                tasksById.put(other.getId(), other);
            }
        }
        for (Position position : locked.positions()) {
            if (position == null || !positionBelongsToBucket(position, bucketRow, tasksById)) {
                continue;
            }
            TradeTask owner = tasksById.get(position.getTradeTaskId());
            if (owner != null
                    && TradeTask.EXECUTION_CHANNEL_REAL.equals(owner.getExecutionChannel())
                    && position.getMargin() != null) {
                used = used.add(position.getMargin());
            }
        }
        for (OrderSubmitIntent intent : locked.lockedIntents()) {
            if (intent == null || !intentBelongsToBucket(intent, bucketRow, tasksById)) {
                continue;
            }
            if (excludeOrderId != null && excludeOrderId.equals(intent.getOrderId())) {
                continue;
            }
            if (TERMINAL_STATES.contains(intent.getState())) {
                continue;
            }
            if (!"OPEN".equalsIgnoreCase(intent.getPositionEffect())) {
                continue;
            }
            if (intent.getEstMargin() != null) {
                used = used.add(intent.getEstMargin());
            }
        }
        return used;
    }

    /** 任务是否归属于资金桶 B（F-34 统一判定）。 */
    private static boolean taskResolvesToBucket(TradeTask task, StrategyAllocation bucket) {
        if (task == null || bucket == null) {
            return false;
        }
        if (!Objects.equals(task.getAccountId(), bucket.getAccountId())) {
            return false;
        }
        if (Objects.equals(task.getAllocationId(), bucket.getId())) {
            return true;
        }
        return task.getAllocationId() == null
                && Objects.equals(task.getStrategyId(), bucket.getStrategyId());
    }

    private static boolean positionBelongsToBucket(
            Position position, StrategyAllocation bucket, Map<Long, TradeTask> tasksById) {
        if (position == null || bucket == null || position.getTradeTaskId() == null) {
            return false;
        }
        if (Objects.equals(position.getAllocationId(), bucket.getId())) {
            return true;
        }
        if (position.getAllocationId() != null) {
            return false;
        }
        return taskResolvesToBucket(tasksById.get(position.getTradeTaskId()), bucket);
    }

    private static boolean intentBelongsToBucket(
            OrderSubmitIntent intent, StrategyAllocation bucket, Map<Long, TradeTask> tasksById) {
        if (intent == null || bucket == null || intent.getTradeTaskId() == null) {
            return false;
        }
        if (Objects.equals(intent.getAllocationId(), bucket.getId())) {
            return true;
        }
        if (intent.getAllocationId() != null) {
            return false;
        }
        return taskResolvesToBucket(tasksById.get(intent.getTradeTaskId()), bucket);
    }

    private PriceInfo resolvePrice(
            String instrumentId, String taskInterval, AdmissionEvalContext context) {
        if (instrumentId == null || instrumentId.isBlank()) {
            return null;
        }
        Candle candle = null;
        if (taskInterval != null && !taskInterval.isBlank()) {
            candle = candleRepository
                    .findFirstByInstrumentIdAndBarIntervalOrderByOpenTimeDesc(instrumentId, taskInterval)
                    .orElse(null);
        }
        if (candle == null) {
            candle = candleRepository
                    .findLatestCloseByInstrumentIdAndBarIntervalIn(instrumentId)
                    .orElse(null);
        }
        if (candle == null) {
            return null;
        }
        PriceInfo info = PriceInfo.of(candle, taskInterval);
        if (context != null) {
            context.recordPrice(info);
        }
        return info;
    }

    private static BigDecimal computeContracts(BigDecimal baseQty, SpecOutcome spec, String orderType) {
        if (baseQty == null || baseQty.signum() <= 0) {
            return null;
        }
        BigDecimal ctVal = spec.ctVal();
        BigDecimal lotSz = spec.lotSz();
        if (ctVal == null || ctVal.signum() <= 0 || lotSz == null || lotSz.signum() <= 0) {
            return null;
        }
        BigDecimal lotUnit = ctVal.multiply(lotSz);
        BigDecimal lots;
        try {
            lots = baseQty.divide(lotUnit, 0, RoundingMode.FLOOR);
        } catch (ArithmeticException ex) {
            return null;
        }
        return lots.multiply(lotSz);
    }

    private Map<String, BigDecimal> parsePositionContracts(JsonNode positionsNode, String instId) {
        if (positionsNode == null || !positionsNode.isArray()) {
            throw new VenueReadFailure("交易所持仓响应格式异常");
        }
        Map<String, BigDecimal> bySide = new HashMap<>();
        for (JsonNode row : positionsNode) {
            if (row == null || !row.isObject()) {
                throw new VenueReadFailure("交易所持仓响应格式异常");
            }
            String rowInstId = rawField(row, "instId");
            if (!rowInstId.isBlank() && !instId.equals(rowInstId.trim())) {
                continue;
            }
            String posText = rawField(row, "pos");
            BigDecimal pos = parseDecimal(posText);
            if (pos == null) {
                throw new VenueReadFailure("交易所持仓数量格式异常");
            }
            if (pos.signum() == 0) {
                continue;
            }
            String sideRaw = rawField(row, "posSide");
            String side = sideRaw.trim().toLowerCase(Locale.ROOT);
            if (!"long".equals(side) && !"short".equals(side)) {
                throw new VenueReadFailure("交易所持仓方向格式异常");
            }
            bySide.merge(side, pos.abs(), BigDecimal::add);
        }
        return bySide;
    }

    private SpecOutcome readSpec(JsonNode data, String instId) {
        if (data == null || !data.isArray()) {
            throw new VenueReadFailure("交易所合约规格响应格式异常");
        }
        JsonNode matched = null;
        for (JsonNode row : data) {
            if (row != null && row.isObject() && instId.equals(rawField(row, "instId").trim())) {
                matched = row;
                break;
            }
        }
        if (matched == null) {
            return SpecOutcome.invalid("未找到合约 " + instId + " 的规格");
        }
        Map<String, String> raw = new LinkedHashMap<>();
        for (String key : SPEC_KEYS) {
            raw.put(key, rawField(matched, key));
        }
        BigDecimal ctVal = parseDecimal(raw.get("ctVal"));
        BigDecimal lotSz = parseDecimal(raw.get("lotSz"));
        BigDecimal minSz = parseDecimal(raw.get("minSz"));
        BigDecimal tickSz = parseDecimal(raw.get("tickSz"));
        BigDecimal maxMktSz = parseDecimal(raw.get("maxMktSz"));
        BigDecimal maxLmtSz = parseDecimal(raw.get("maxLmtSz"));
        if (!positive(ctVal) || !positive(lotSz) || !positive(minSz) || !positive(tickSz)
                || !positive(maxMktSz) || !positive(maxLmtSz)) {
            return SpecOutcome.invalid("合约规格数值缺失或非正数");
        }
        if (!"live".equalsIgnoreCase(raw.get("state").trim())) {
            return SpecOutcome.invalid("合约状态不是 live（" + safeText(raw.get("state")) + "）");
        }
        if (!"USDT".equals(raw.get("quoteCcy").trim())) {
            return SpecOutcome.invalid("合约计价币种不是 USDT");
        }
        String ctType = raw.get("ctType").trim();
        if (!ctType.isEmpty() && !"linear".equalsIgnoreCase(ctType)) {
            return SpecOutcome.invalid("合约类型不是 linear");
        }
        String leverRaw = raw.get("lever").trim();
        if (!leverRaw.isEmpty()) {
            BigDecimal lever = parseDecimal(leverRaw);
            if (!positive(lever)) {
                return SpecOutcome.invalid("合约最大杠杆非法");
            }
        }
        return SpecOutcome.valid(raw, ctVal, lotSz, minSz, tickSz, maxMktSz, maxLmtSz);
    }

    /** 锁定上下文或仓储读取的「账户 × 标的」持仓行；阶段 B 从锁定并集中按账户+标的过滤。 */
    private List<Position> accountInstrumentPositions(
            AdmissionEvalContext.LockedInputs locked, Long accountId, String instrumentId) {
        if (accountId == null || instrumentId == null) {
            return List.of();
        }
        if (locked != null) {
            return locked.positions().stream()
                    .filter(p -> Objects.equals(accountId, p.getAccountId())
                            && Objects.equals(instrumentId, p.getInstrumentId()))
                    .toList();
        }
        return positionRepository.findAllByAccountIdAndInstrumentId(accountId, instrumentId);
    }

    /** 从阶段 A 录制的未成交单响应提取 clOrdId（issue 合并锁定本地意图用）。 */
    public static List<String> pendingOrderClientIds(JsonNode pendingNode) {
        if (pendingNode == null || !pendingNode.isArray()) {
            return List.of();
        }
        List<String> ids = new ArrayList<>();
        for (JsonNode row : pendingNode) {
            if (row == null || !row.isObject()) {
                continue;
            }
            String clOrdId = rawField(row, "clOrdId");
            if (!clOrdId.isBlank()) {
                ids.add(clOrdId.trim());
            }
        }
        return ids;
    }

    private static OrderRiskEvaluation asRiskEvaluation(OrderRiskEvaluator.EvaluationResult result) {
        return new OrderRiskEvaluation(
                result.allowed(),
                false,
                result.tier() == null ? null : result.tier().name(),
                null,
                null,
                null,
                null,
                null,
                null,
                result.checks().stream()
                        .map(c -> new OrderRiskEvaluation.Check(
                                c.code(), c.pass(), c.blocking(), c.detail()))
                        .toList(),
                result.suggestions());
    }

    private static boolean positive(BigDecimal value) {
        return value != null && value.signum() > 0;
    }

    private static BigDecimal parseDecimal(String raw) {
        if (raw == null || raw.isBlank()) {
            return null;
        }
        try {
            return new BigDecimal(raw.trim());
        } catch (NumberFormatException ex) {
            return null;
        }
    }

    private static String rawField(JsonNode node, String field) {
        if (node == null || !node.isObject()) {
            return "";
        }
        JsonNode value = node.path(field);
        if (value.isMissingNode() || value.isNull()) {
            return "";
        }
        String text = value.asString("");
        return text == null ? "" : text.trim();
    }

    private static String normalizeDirection(String raw) {
        return raw != null && "SHORT".equalsIgnoreCase(raw.trim()) ? "SHORT" : "LONG";
    }

    private static String upper(String raw) {
        return raw == null ? null : raw.trim().toUpperCase(Locale.ROOT);
    }

    private static String trim(String raw) {
        return raw == null ? null : raw.trim();
    }

    private static String safeText(String raw) {
        return raw == null ? "" : raw;
    }

    private static String safeMessage(RuntimeException ex) {
        String message = ex.getMessage();
        if (message == null || message.isBlank()) {
            return ex.getClass().getSimpleName();
        }
        return message.length() > 200 ? message.substring(0, 200) : message;
    }

    private static String plain(BigDecimal value) {
        return value == null ? "0" : value.stripTrailingZeros().toPlainString();
    }

    private static AdmissionResult fail(List<AdmissionCheck> checks, String code, String messageZh) {
        return fail(checks, code, messageZh, null, null, null);
    }

    private static AdmissionResult fail(
            List<AdmissionCheck> checks,
            String code,
            String messageZh,
            AdmissionSnapshot snapshot,
            String specJson) {
        return fail(checks, code, messageZh, snapshot, specJson, null);
    }

    private static AdmissionResult fail(
            List<AdmissionCheck> checks,
            String code,
            String messageZh,
            AdmissionSnapshot snapshot,
            String specJson,
            RealRiskSnapshot riskSnapshot) {
        List<AdmissionCheck> all = new ArrayList<>(checks);
        all.add(new AdmissionCheck(code, false, messageZh));
        return new AdmissionResult(false, List.copyOf(all), snapshot, specJson, riskSnapshot);
    }

    /** F-23：交易所只读风控基准 → 风控评估输入（全部交易所名义放 UNCLASSIFIED，标的暴露按行情标的）。 */
    private static RiskBasis riskBasisOf(RealRiskSnapshot risk) {
        BigDecimal total = BigDecimal.ZERO;
        if (risk.totalPositionNotional() != null) {
            total = total.add(risk.totalPositionNotional());
        }
        if (risk.totalPendingNotional() != null) {
            total = total.add(risk.totalPendingNotional());
        }
        Map<Layer, BigDecimal> usedByLayer = new EnumMap<>(Layer.class);
        usedByLayer.put(Layer.UNCLASSIFIED, total);
        Map<String, BigDecimal> usedByInstrument = risk.usedByInstrument() == null
                ? Map.of()
                : risk.usedByInstrument();
        return new RiskBasis(risk.equity(), usedByLayer, usedByInstrument);
    }

    private static void pass(List<AdmissionCheck> checks, String code, String messageZh) {
        checks.add(new AdmissionCheck(code, true, messageZh));
    }

    // ------------------------------------------------------------------
    // 辅助记录 / 类型

    /** 交易所持仓校验结果（停用并平仓前的证明）。 */
    public record VenuePositionsVerification(boolean ok, String code, String messageZh) {
        public static VenuePositionsVerification verified() {
            return new VenuePositionsVerification(true, null, null);
        }

        public static VenuePositionsVerification failed(String messageZh) {
            return new VenuePositionsVerification(false, "VENUE_POSITION_MISMATCH", messageZh);
        }
    }

    private record BucketOutcome(boolean ok, String messageZh) {
        static BucketOutcome passed() {
            return new BucketOutcome(true, null);
        }

        static BucketOutcome failed(String messageZh) {
            return new BucketOutcome(false, messageZh);
        }
    }

    private record SpecOutcome(
            boolean readable,
            boolean valid,
            String messageZh,
            Map<String, String> raw,
            BigDecimal ctVal,
            BigDecimal lotSz,
            BigDecimal minSz,
            BigDecimal tickSz,
            BigDecimal maxMktSz,
            BigDecimal maxLmtSz) {
        static SpecOutcome valid(
                Map<String, String> raw,
                BigDecimal ctVal,
                BigDecimal lotSz,
                BigDecimal minSz,
                BigDecimal tickSz,
                BigDecimal maxMktSz,
                BigDecimal maxLmtSz) {
            return new SpecOutcome(true, true, null, raw, ctVal, lotSz, minSz, tickSz, maxMktSz, maxLmtSz);
        }

        static SpecOutcome invalid(String messageZh) {
            return new SpecOutcome(true, false, messageZh, Map.of(), null, null, null, null, null, null);
        }
    }

    private static final class VenueReadFailure extends RuntimeException {
        private final String messageZh;

        VenueReadFailure(String messageZh) {
            super(messageZh);
            this.messageZh = messageZh;
        }

        String getMessageZh() {
            return messageZh;
        }
    }

    /** 一次准入评估内的只读交易所访问：凭据只在调用栈内存在，规格结果缓存复用。 */
    private final class VenueAccess {

        private final Connection connection;
        private final AdmissionEvalContext context;
        private final boolean replay;
        private final boolean recording;
        private DeepcoinCredentials credentials;
        private boolean credentialsLoaded;
        private String credentialFailure;
        private final Map<String, SpecOutcome> specCache = new HashMap<>();
        private boolean riskSnapshotLoaded;
        private boolean riskSnapshotIncludesPending;
        private RealRiskSnapshot cachedRiskSnapshot;
        private String riskSnapshotFailure;

        private VenueAccess(Connection connection, AdmissionEvalContext context) {
            this.connection = connection;
            this.context = context;
            this.replay = context != null && context.replayMode();
            this.recording = context != null && !context.replayMode();
        }

        DeepcoinCredentials creds() {
            if (replay) {
                Object recorded = context.recordedVenueFact("creds", null);
                if (recorded instanceof DeepcoinCredentials value) {
                    return value;
                }
                throw new VenueReadFailure("执行连接凭据不可用（阶段 A 未录制）");
            }
            if (!credentialsLoaded) {
                credentialsLoaded = true;
                credentialFailure = null;
                Secret secret = secretRepository.findByConnectionId(connection.getId()).orElse(null);
                if (secret == null) {
                    credentialFailure = "执行连接缺少加密凭据";
                } else {
                    try {
                        String apiKey = secretCrypto.open(secret.getApiKeyEnc());
                        String apiSecret = secretCrypto.open(secret.getApiSecretEnc());
                        String passphrase = secret.getPassphraseEnc() == null
                                ? null
                                : secretCrypto.open(secret.getPassphraseEnc());
                        if (apiKey == null || apiKey.isBlank()
                                || apiSecret == null || apiSecret.isBlank()
                                || passphrase == null || passphrase.isBlank()) {
                            credentialFailure = "执行连接凭据不完整";
                        } else {
                            credentials = new DeepcoinCredentials(apiKey, apiSecret, passphrase);
                        }
                    } catch (RuntimeException ex) {
                        credentialFailure = "执行连接凭据无法解密";
                    }
                }
            }
            if (credentials == null) {
                throw new VenueReadFailure(
                        credentialFailure == null ? "执行连接凭据不可用" : credentialFailure);
            }
            if (recording) {
                context.recordVenueFact("creds", null, credentials);
            }
            return credentials;
        }

        SpecOutcome spec(String instId) {
            if (replay) {
                Object recorded = context.recordedVenueFact("spec", instId);
                if (recorded instanceof SpecOutcome value) {
                    return value;
                }
                throw new VenueReadFailure("交易所合约规格读取失败（阶段 A 未录制）");
            }
            SpecOutcome cached = specCache.get(instId);
            if (cached != null) {
                return cached;
            }
            SpecOutcome loaded;
            try {
                JsonNode data = deepcoinClient.getInstruments("SWAP", instId);
                loaded = readSpec(data, instId);
            } catch (VenueReadFailure ex) {
                throw ex;
            } catch (RuntimeException ex) {
                throw new VenueReadFailure("交易所合约规格查询失败");
            }
            if (loaded == null) {
                throw new VenueReadFailure("交易所合约规格查询失败");
            }
            specCache.put(instId, loaded);
            if (recording) {
                context.recordVenueFact("spec", instId, loaded);
            }
            return loaded;
        }

        JsonNode leverageInfo(DeepcoinCredentials creds, String instId) {
            if (replay) {
                Object recorded = context.recordedVenueFact("leverageInfo", instId);
                if (recorded instanceof JsonNode value) {
                    return value;
                }
                throw new VenueReadFailure("交易所杠杆信息读取失败（阶段 A 未录制）");
            }
            JsonNode loaded;
            try {
                loaded = signed(() -> deepcoinClient.getLeverageInfo(creds, instId, "cross", "merge"));
            } catch (VenueReadFailure ex) {
                throw ex;
            }
            if (recording) {
                context.recordVenueFact("leverageInfo", instId, loaded);
            }
            return loaded;
        }

        /**
         * F-23：交易所只读风控基准（余额权益/可用 + 全部持仓/挂单名义暴露）。
         * 一次准入评估内缓存结果或失败原因；任何字段缺失/非法都 fail-closed。
         */
        RealRiskSnapshot riskSnapshot(String taskInterval) {
            return riskSnapshot(taskInterval, true);
        }

        RealRiskSnapshot riskSnapshot(String taskInterval, boolean includePendingOrders) {
            if (replay) {
                Object recorded = context.recordedVenueFact(
                        "riskSnapshot", String.valueOf(includePendingOrders));
                if (recorded instanceof RealRiskSnapshot value) {
                    return value;
                }
                throw new VenueReadFailure("交易所风控快照读取失败（阶段 A 未录制）");
            }
            if (!riskSnapshotLoaded
                    || (includePendingOrders && !riskSnapshotIncludesPending)) {
                riskSnapshotLoaded = true;
                riskSnapshotIncludesPending = includePendingOrders;
                try {
                    cachedRiskSnapshot = loadRiskSnapshot(taskInterval, includePendingOrders);
                    riskSnapshotFailure = null;
                    if (recording) {
                        context.recordVenueFact(
                                "riskSnapshot",
                                String.valueOf(includePendingOrders),
                                cachedRiskSnapshot);
                    }
                } catch (VenueReadFailure ex) {
                    riskSnapshotFailure = ex.getMessageZh();
                } catch (RuntimeException ex) {
                    riskSnapshotFailure = "交易所风控快照读取失败";
                }
            }
            if (cachedRiskSnapshot == null) {
                throw new VenueReadFailure(
                        riskSnapshotFailure == null ? "交易所风控快照读取失败" : riskSnapshotFailure);
            }
            return cachedRiskSnapshot;
        }

        private RealRiskSnapshot loadRiskSnapshot(String taskInterval, boolean includePendingOrders) {
            DeepcoinCredentials creds = creds();
            JsonNode balancesNode = signed(() -> deepcoinClient.getBalances(creds, "SWAP", "USDT"));
            if (balancesNode == null || !balancesNode.isArray()) {
                throw new VenueReadFailure("交易所余额响应格式异常");
            }
            JsonNode usdtRow = null;
            int usdtRows = 0;
            for (JsonNode row : balancesNode) {
                if (row == null || !row.isObject()) {
                    throw new VenueReadFailure("交易所余额响应格式异常");
                }
                if ("USDT".equalsIgnoreCase(rawField(row, "ccy"))) {
                    usdtRow = row;
                    usdtRows++;
                }
            }
            if (usdtRows != 1) {
                throw new VenueReadFailure(
                        usdtRows == 0 ? "交易所余额响应缺少 USDT 行" : "交易所余额响应包含多条 USDT 行");
            }
            BigDecimal equity = parseDecimal(rawField(usdtRow, "equity"));
            BigDecimal available = parseDecimal(rawField(usdtRow, "availBal"));
            if (equity == null || equity.signum() <= 0) {
                throw new VenueReadFailure("交易所权益缺失、非法或不为正");
            }
            if (available == null || available.signum() < 0) {
                throw new VenueReadFailure("交易所可用余额缺失或非法");
            }

            Map<String, BigDecimal> usedByInstrument = new LinkedHashMap<>();
            List<RealRiskSnapshot.ExchangePosition> positions = new ArrayList<>();
            BigDecimal totalPositionNotional = BigDecimal.ZERO;
            JsonNode positionsNode = signed(() -> deepcoinClient.getPositions(creds, "SWAP", null));
            if (positionsNode == null || !positionsNode.isArray()) {
                throw new VenueReadFailure("交易所持仓响应格式异常");
            }
            for (JsonNode row : positionsNode) {
                if (row == null || !row.isObject()) {
                    throw new VenueReadFailure("交易所持仓响应格式异常");
                }
                String rowInstId = rawField(row, "instId");
                if (rowInstId.isBlank()) {
                    throw new VenueReadFailure("交易所持仓缺少 instId");
                }
                BigDecimal pos = parseDecimal(rawField(row, "pos"));
                if (pos == null) {
                    throw new VenueReadFailure("交易所持仓数量格式异常");
                }
                String rowSide = rawField(row, "posSide").toLowerCase(Locale.ROOT);
                if (!"long".equals(rowSide) && !"short".equals(rowSide)) {
                    throw new VenueReadFailure("交易所持仓方向格式异常");
                }
                BigDecimal contracts = pos.abs();
                if (contracts.signum() == 0) {
                    continue; // 零仓行不入快照（与 Python 发单前口径一致）
                }
                BigDecimal notional = positionNotional(row, rowInstId, contracts, taskInterval);
                positions.add(new RealRiskSnapshot.ExchangePosition(rowInstId, rowSide, contracts, notional));
                totalPositionNotional = totalPositionNotional.add(notional);
                usedByInstrument.merge(marketKeyOf(rowInstId), notional, BigDecimal::add);
            }

            List<RealRiskSnapshot.ExchangePendingOrder> pendingOrders = new ArrayList<>();
            BigDecimal totalPendingNotional = BigDecimal.ZERO;
            if (includePendingOrders) {
                JsonNode pendingNode = signed(() -> deepcoinClient.listPendingOrders(creds, null));
                if (pendingNode == null || !pendingNode.isArray()) {
                    throw new VenueReadFailure("交易所未成交订单响应格式异常");
                }
                for (JsonNode row : pendingNode) {
                    if (row == null || !row.isObject()) {
                        throw new VenueReadFailure("交易所未成交订单响应格式异常");
                    }
                    String rowInstId = rawField(row, "instId");
                    if (rowInstId.isBlank()) {
                        throw new VenueReadFailure("交易所未成交订单缺少 instId");
                    }
                    String clOrdId = rawField(row, "clOrdId");
                    if (clOrdId.isBlank()) {
                        throw new VenueReadFailure("交易所未成交订单缺少 clOrdId");
                    }
                    BigDecimal sz = parseDecimal(rawField(row, "sz"));
                    if (sz == null || sz.signum() <= 0) {
                        throw new VenueReadFailure("交易所未成交订单数量缺失或非法");
                    }
                    SpecOutcome pendingSpec = spec(rowInstId);
                    if (pendingSpec == null || !pendingSpec.valid() || !positive(pendingSpec.ctVal())) {
                        throw new VenueReadFailure("交易所未成交订单名义无法计算：合约规格不可用（" + rowInstId + "）");
                    }
                    BigDecimal px = parseDecimal(rawField(row, "px"));
                    if (px == null || px.signum() <= 0) {
                        px = markPriceFor(rowInstId, taskInterval);
                    }
                    BigDecimal notional = sz.multiply(pendingSpec.ctVal()).multiply(px);
                    if (notional.signum() == 0) {
                        continue; // 零名义挂单行不入快照
                    }
                    pendingOrders.add(new RealRiskSnapshot.ExchangePendingOrder(rowInstId, clOrdId, notional));
                    totalPendingNotional = totalPendingNotional.add(notional);
                    usedByInstrument.merge(marketKeyOf(rowInstId), notional, BigDecimal::add);
                }
            }

            return new RealRiskSnapshot(
                    equity,
                    available,
                    totalPositionNotional,
                    totalPendingNotional,
                    Map.copyOf(usedByInstrument),
                    List.copyOf(positions),
                    List.copyOf(pendingOrders));
        }

        private BigDecimal positionNotional(
                JsonNode row, String instId, BigDecimal contracts, String taskInterval) {
            String marginRaw = rawField(row, "useMargin");
            String leverRaw = rawField(row, "lever");
            BigDecimal useMargin = null;
            BigDecimal lever = null;
            if (!marginRaw.isBlank()) {
                useMargin = parseDecimal(marginRaw);
                if (useMargin == null || useMargin.signum() < 0) {
                    throw new VenueReadFailure("交易所持仓保证金格式异常");
                }
            }
            if (!leverRaw.isBlank()) {
                lever = parseDecimal(leverRaw);
                if (lever == null || lever.signum() <= 0) {
                    throw new VenueReadFailure("交易所持仓杠杆格式异常");
                }
            }
            if (useMargin != null && lever != null) {
                BigDecimal product = useMargin.multiply(lever);
                if (product.signum() > 0 || contracts.signum() == 0) {
                    return product;
                }
            }
            if (contracts.signum() == 0) {
                return BigDecimal.ZERO;
            }
            SpecOutcome contractSpec = spec(instId);
            if (contractSpec == null || !contractSpec.valid() || !positive(contractSpec.ctVal())) {
                throw new VenueReadFailure("交易所持仓名义无法计算：合约规格不可用（" + instId + "）");
            }
            return contracts.multiply(contractSpec.ctVal()).multiply(markPriceFor(instId, taskInterval));
        }

        private BigDecimal markPriceFor(String instId, String taskInterval) {
            String marketId = REVERSE_INSTRUMENT_MAP.getOrDefault(instId, instId);
            PriceInfo info = resolvePrice(marketId, taskInterval, context);
            if (info == null || info.close() == null || info.close().signum() <= 0) {
                throw new VenueReadFailure("交易所风控快照缺少行情价格（" + instId + "）");
            }
            return info.close();
        }

        private String marketKeyOf(String instId) {
            return REVERSE_INSTRUMENT_MAP.getOrDefault(instId, instId);
        }

        JsonNode positions(DeepcoinCredentials creds, String instId) {
            if (replay) {
                Object recorded = context.recordedVenueFact("positions", instId);
                if (recorded instanceof JsonNode value) {
                    return value;
                }
                throw new VenueReadFailure("交易所持仓读取失败（阶段 A 未录制）");
            }
            JsonNode loaded = signed(() -> deepcoinClient.getPositions(creds, "SWAP", instId));
            if (recording) {
                context.recordVenueFact("positions", instId, loaded);
            }
            return loaded;
        }

        JsonNode pendingOrders(DeepcoinCredentials creds, String instId) {
            if (replay) {
                Object recorded = context.recordedVenueFact("pendingOrders", instId);
                if (recorded instanceof JsonNode value) {
                    return value;
                }
                throw new VenueReadFailure("交易所未成交订单读取失败（阶段 A 未录制）");
            }
            JsonNode loaded = signed(() -> deepcoinClient.listPendingOrders(creds, instId));
            if (recording) {
                context.recordVenueFact("pendingOrders", instId, loaded);
            }
            return loaded;
        }

        private JsonNode signed(Supplier<JsonNode> call) {
            try {
                return call.get();
            } catch (DeepcoinException ex) {
                throw new VenueReadFailure("交易所只读查询被拒绝（code=" + ex.getCode() + "）");
            } catch (DeepcoinUnavailableException ex) {
                throw new VenueReadFailure("交易所只读查询失败（网络不可用或响应异常）");
            } catch (IllegalArgumentException ex) {
                throw new VenueReadFailure("交易所只读查询参数无效");
            } catch (RuntimeException ex) {
                throw new VenueReadFailure("交易所只读查询失败");
            }
        }
    }
}
