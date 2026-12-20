package com.tradepulse.execution;

import java.math.BigDecimal;
import java.math.RoundingMode;
import java.time.Instant;
import java.util.ArrayList;
import java.util.Comparator;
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
import com.tradepulse.position.domain.RiskState;
import com.tradepulse.position.domain.StrategyAllocation;
import com.tradepulse.position.repo.RiskStateRepository;
import com.tradepulse.position.repo.StrategyAllocationRepository;
import com.tradepulse.position.service.OrderRiskEvaluator;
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

    /** 开平映射：方向/开平 → {side, posSide}；不在表内一律 ORDER_COMBO_UNSUPPORTED。 */
    public static final Map<String, String[]> ORDER_COMBO_MAP = Map.of(
            "LONG:OPEN", new String[] {"buy", "long"},
            "LONG:CLOSE", new String[] {"sell", "long"},
            "SHORT:OPEN", new String[] {"sell", "short"},
            "SHORT:CLOSE", new String[] {"buy", "short"});

    private static final String FEE_BUFFER_RATE = "0.001";
    private static final String SAFETY_RATE = "0.05";
    private static final int MONEY_SCALE = 18;
    private static final long FIVE_MINUTES_MILLIS = 5L * 60_000L;
    private static final Set<String> TERMINAL_STATES =
            Set.of("FILLED", "CANCELED", "REJECTED");
    private static final Set<String> UNKNOWN_PENDING_STATES =
            Set.of("SENDING", "UNKNOWN", "BOOKING_HELD");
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

    /** 通用准入核心。 */
    public AdmissionResult evaluate(AdmissionRequest request) {
        List<AdmissionCheck> checks = new ArrayList<>();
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
            task = taskRepository.findById(request.taskId()).orElse(null);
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

        // 3) 路由
        RouteOutcome route = task != null
                ? routeService.routeOf(task)
                : routeService.routeOfConnectionId(request.connectionId(), ownerUserId, accountId);
        if (!route.ok()) {
            return fail(checks, route.code(), route.messageZh());
        }
        Connection connection = route.connection();
        pass(checks, "ROUTE_CONNECTION_OK", "执行连接可用");

        // 4) 账户状态
        Account account = accountId == null ? null : accountRepository.findById(accountId).orElse(null);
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
        VenueAccess venue = new VenueAccess(connection);

        // 5) 既有风控：熔断/冷静期只拦开仓；平仓只减仓不受限
        if (!isClose) {
            RiskState riskState = riskStateRepository.findById(account.getId()).orElse(null);
            if (riskState != null && riskState.killed()) {
                return fail(checks, "RISK_KILL_SWITCH", "账户处于熔断状态：只允许减仓");
            }
            if (riskState != null && riskState.getCooldownUntil() != null
                    && riskState.getCooldownUntil().isAfter(Instant.now())) {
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
                PriceInfo priceInfo = resolvePrice(instrumentId, task == null ? null : task.getBarInterval());
                if (priceInfo != null && priceInfo.close() != null && priceInfo.close().signum() > 0) {
                    riskEntry = priceInfo.close();
                } else if (request.limitPrice() != null && request.limitPrice().signum() > 0) {
                    riskEntry = request.limitPrice();
                }
                if (riskQty != null && riskQty.signum() > 0 && riskEntry != null && riskEntry.signum() > 0) {
                    try {
                        OrderRiskEvaluator.EvaluationResult result = orderRiskEvaluator.evaluateCore(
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
                                allocationId);
                        if (!result.allowed()) {
                            String blocked = asRiskEvaluation(result).blockedMessage();
                            return fail(checks, "RISK_LIMIT_BREACH", blocked);
                        }
                    } catch (ApiException ex) {
                        String message = ex.getMessageZh() != null ? ex.getMessageZh() : ex.getMessage();
                        return fail(checks, "RISK_LIMIT_BREACH", message);
                    } catch (RuntimeException ex) {
                        return fail(checks, "RISK_LIMIT_BREACH", "风控校验失败：" + safeMessage(ex));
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
            Strategy strategy = strategyId == null
                    ? null
                    : strategyRepository.findById(strategyId).orElse(null);
            if (strategy == null
                    || strategy.isPlatform()
                    || !"ACTIVE".equalsIgnoreCase(strategy.getStatus())
                    || !Objects.equals(strategy.getUserId(), ownerUserId)
                    || !Objects.equals(strategy.getAssetClass(), account.getAssetClass())) {
                return fail(checks, "STRATEGY_MISMATCH", "策略不可用（非 ACTIVE、非属主或市场不一致）");
            }
            pass(checks, "STRATEGY_OK", "策略可用且与账户市场一致");

            if (!skipSubscription) {
                StrategySubscription subscription = task == null || task.getSubscriptionId() == null
                        ? null
                        : subscriptionRepository.findById(task.getSubscriptionId()).orElse(null);
                if (!subscriptionMatches(subscription, task, account, allocationId)) {
                    return fail(checks, "SUBSCRIPTION_MISMATCH",
                            "订阅未启用或执行配置与交易账户/资金桶不一致");
                }
                pass(checks, "SUBSCRIPTION_OK", "订阅与执行配置一致");
            }
        }

        // 7) 品种映射
        String instId = INSTRUMENT_MAP.get(instrumentId);
        if (instId == null) {
            return fail(checks, "INSTRUMENT_NOT_MAPPED",
                    "标的未映射到 Deepcoin 永续合约（仅支持 BINANCE:SWAP:BTC-USDT / ETH-USDT）");
        }
        pass(checks, "INSTRUMENT_MAPPED", "标的已映射为 " + instId);

        // 8) 交易所只读预检
        DeepcoinCredentials creds;
        try {
            creds = venue.creds();
        } catch (VenueReadFailure ex) {
            return fail(checks, "VENUE_READ_FAILED", ex.getMessageZh());
        }

        SpecOutcome spec;
        try {
            spec = venue.spec(instId);
        } catch (VenueReadFailure ex) {
            return fail(checks, "VENUE_READ_FAILED", ex.getMessageZh());
        }
        if (spec == null || !spec.readable()) {
            return fail(checks, "VENUE_READ_FAILED", "交易所合约规格读取失败");
        }
        if (!spec.valid()) {
            return fail(checks, "INSTRUMENT_SPEC_INVALID", spec.messageZh());
        }
        pass(checks, "INSTRUMENT_SPEC_OK", "合约规格有效：" + instId);

        if (!eligibility && !leverageInRange) {
            return fail(checks, "LEVERAGE_OUT_OF_RANGE", "杠杆必须在 1–10 之间");
        }
        pass(checks, "LEVERAGE_RANGE_OK", eligibility ? "资格口径不校验订单杠杆数值" : "杠杆在 1–10 范围内");

        JsonNode leverageNode;
        try {
            leverageNode = venue.leverageInfo(creds, instId);
        } catch (VenueReadFailure ex) {
            return fail(checks, "VENUE_READ_FAILED", ex.getMessageZh());
        }
        if (leverageNode == null || !leverageNode.isObject()) {
            return fail(checks, "VENUE_READ_FAILED", "交易所杠杆信息响应格式异常");
        }
        String mgnMode = rawField(leverageNode, "mgnMode");
        String mrgPosition = rawField(leverageNode, "mrgPosition");
        if (!"cross".equalsIgnoreCase(mgnMode) || !"merge".equalsIgnoreCase(mrgPosition)) {
            return fail(checks, "LEVERAGE_MISMATCH",
                    "交易所杠杆/持仓模式未回显 cross/merge（mgnMode=" + safeText(mgnMode)
                            + ", mrgPosition=" + safeText(mrgPosition) + "）");
        }
        if (!eligibility) {
            BigDecimal exchangeLever = parseDecimal(rawField(leverageNode, "lever"));
            if (exchangeLever == null
                    || exchangeLever.compareTo(BigDecimal.valueOf(leverageForCalc)) != 0) {
                return fail(checks, "LEVERAGE_MISMATCH",
                        "交易所当前杠杆 " + safeText(rawField(leverageNode, "lever"))
                                + " 与订单杠杆 " + leverageForCalc + " 不一致（不自动修改杠杆）");
            }
        }
        pass(checks, "LEVERAGE_OK", "交易所杠杆与持仓模式校验通过");

        String[] combo = ORDER_COMBO_MAP.get(direction + ":" + effect);
        if (combo == null
                || (!"MARKET".equals(orderType) && !"LIMIT".equals(orderType))
                || (!"LONG".equals(direction) && !"SHORT".equals(direction))) {
            return fail(checks, "ORDER_COMBO_UNSUPPORTED",
                    "不支持的买卖/开平/保证金模式组合（固定 tdMode=cross, mrgPosition=merge）");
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
            return fail(checks, "SIZE_BELOW_MIN", "数量过小，换算后无法形成最小可下单张数");
        }
        if (contracts.stripTrailingZeros().scale() > 0) {
            return fail(checks, "INSTRUMENT_SPEC_INVALID", "换算张数不是整数");
        }
        if (contracts.compareTo(spec.minSz()) < 0) {
            return fail(checks, "SIZE_BELOW_MIN",
                    "换算张数 " + plain(contracts) + " 低于最小下单量 " + plain(spec.minSz()));
        }
        BigDecimal maxSize = "LIMIT".equals(orderType) ? spec.maxLmtSz() : spec.maxMktSz();
        if (contracts.compareTo(maxSize) > 0) {
            return fail(checks, "SIZE_ABOVE_MAX",
                    "换算张数 " + plain(contracts) + " 超过最大下单量 " + plain(maxSize));
        }
        pass(checks, "SIZE_OK", "换算张数 " + plain(contracts) + " 在允许范围内");

        PriceInfo priceInfo = resolvePrice(instrumentId, task == null ? null : task.getBarInterval());
        if (priceInfo == null || priceInfo.close() == null || priceInfo.close().signum() <= 0) {
            return fail(checks, "PRICE_MISSING", "缺少行情标的最新收盘价");
        }
        BigDecimal limitPrice = null;
        if ("LIMIT".equals(orderType)) {
            limitPrice = request.limitPrice();
            if (limitPrice == null || limitPrice.signum() <= 0) {
                return fail(checks, "PRICE_MISSING", "限价单必须提供大于 0 的 limit_price");
            }
        }
        if (priceInfo.stale(Instant.now())) {
            return fail(checks, "PRICE_STALE", "最新收盘价已过期（超过 max(3×交易周期, 5 分钟)）");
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
            BigDecimal available;
            try {
                available = venue.availableUsdt(creds);
            } catch (VenueReadFailure ex) {
                return fail(checks, "VENUE_READ_FAILED", ex.getMessageZh(), snapshot, specJson);
            }
            if (required.compareTo(available) > 0) {
                return fail(checks, "MARGIN_INSUFFICIENT",
                        "估算所需保证金 " + plain(required) + " 超过交易所可用余额 " + plain(available),
                        snapshot, specJson);
            }
            pass(checks, "MARGIN_OK", "估算所需保证金 " + plain(required) + " ≤ 可用余额 " + plain(available));

            BucketOutcome bucket = checkBucket(
                    account, task, allocationId, initialMargin, request.orderId());
            if (!bucket.ok()) {
                return fail(checks, "BUCKET_BUDGET_EXCEEDED", bucket.messageZh(), snapshot, specJson);
            }
            pass(checks, "BUCKET_BUDGET_OK", "资金桶预算充足");
        }

        // 9) 开仓的 D3 与来源不明校验 / 10) 平仓专属校验
        if (!isClose) {
            Long currentTaskId = task == null ? null : task.getId();
            if (hasOtherTradeOccupancy(account.getId(), instrumentId, instId, currentTaskId)) {
                return fail(checks, "D3_TRADE_OCCUPIED",
                        "同账户同合约上已有其它交易的真实执行持仓或未终态意图",
                        snapshot, specJson);
            }
            pass(checks, "D3_OK", "同合约无其它交易占用");

            if (currentTaskId != null && hasUnknownPendingIntent(currentTaskId)) {
                return fail(checks, "UNKNOWN_ORDER_PENDING",
                        "本交易存在待核对（SENDING/UNKNOWN/BOOKING_HELD）的真实执行意图",
                        snapshot, specJson);
            }
            pass(checks, "UNKNOWN_ORDERS_CLEAR", "本交易无待核对意图");

            JsonNode positionsNode;
            try {
                positionsNode = venue.positions(creds, instId);
            } catch (VenueReadFailure ex) {
                return fail(checks, "VENUE_READ_FAILED", ex.getMessageZh(), snapshot, specJson);
            }
            Map<String, BigDecimal> exchangeBySide;
            try {
                exchangeBySide = parsePositionContracts(positionsNode, instId);
            } catch (VenueReadFailure ex) {
                return fail(checks, "VENUE_READ_FAILED", ex.getMessageZh(), snapshot, specJson);
            }
            if (!positionsAttributedToTask(
                    exchangeBySide, account.getId(), instrumentId, currentTaskId, ctVal)) {
                return fail(checks, "VENUE_POSITION_UNATTRIBUTED",
                        "交易所该合约存在无法归属本交易的持仓（方向/张数与本地归属不一致）",
                        snapshot, specJson);
            }
            pass(checks, "VENUE_POSITIONS_OK", "交易所持仓可完全归属本交易");

            JsonNode pendingNode;
            try {
                pendingNode = venue.pendingOrders(creds, instId);
            } catch (VenueReadFailure ex) {
                return fail(checks, "VENUE_READ_FAILED", ex.getMessageZh(), snapshot, specJson);
            }
            if (pendingNode == null || !pendingNode.isArray()) {
                return fail(checks, "VENUE_READ_FAILED", "交易所未成交订单响应格式异常",
                        snapshot, specJson);
            }
            if (!pendingOrdersAttributed(pendingNode, connection.getId(), account.getId(), instId)) {
                return fail(checks, "VENUE_ORDER_UNATTRIBUTED",
                        "交易所未成交订单存在不属于本连接本地意图的 clOrdId",
                        snapshot, specJson);
            }
            pass(checks, "VENUE_PENDING_ORDERS_OK", "交易所未成交订单均可归属本地意图");
        } else {
            Long currentTaskId = task == null ? null : task.getId();
            List<Position> local = currentTaskId == null
                    ? List.of()
                    : positionRepository.findAllByAccountIdAndInstrumentId(account.getId(), instrumentId)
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
                        "本地没有本交易可平的持仓行（或数量不足）", snapshot, specJson);
            }
            pass(checks, "POSITION_OWNED", "本交易本地持仓可用");

            JsonNode positionsNode;
            try {
                positionsNode = venue.positions(creds, instId);
            } catch (VenueReadFailure ex) {
                return fail(checks, "VENUE_READ_FAILED", ex.getMessageZh(), snapshot, specJson);
            }
            Map<String, BigDecimal> exchangeBySide;
            try {
                exchangeBySide = parsePositionContracts(positionsNode, instId);
            } catch (VenueReadFailure ex) {
                return fail(checks, "VENUE_READ_FAILED", ex.getMessageZh(), snapshot, specJson);
            }
            BigDecimal exchangeContracts = exchangeBySide.getOrDefault(posSide, BigDecimal.ZERO);
            if (exchangeContracts.compareTo(contracts) < 0) {
                return fail(checks, "VENUE_POSITION_INSUFFICIENT",
                        "交易所对应 " + instId + "/" + posSide + " 持仓张数 " + plain(exchangeContracts)
                                + " 小于平仓张数 " + plain(contracts),
                        snapshot, specJson);
            }
            pass(checks, "VENUE_POSITION_SUFFICIENT", "交易所可平持仓充足");
        }

        return new AdmissionResult(true, List.copyOf(checks), snapshot, specJson);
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
        VenueAccess venue = new VenueAccess(route.connection());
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
            Long allocationId) {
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
            StrategyAllocation allocation = allocationRepository.findById(taskAllocationId).orElse(null);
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
            Long accountId, String marketInstrumentId, String instId, Long currentTaskId) {
        for (OrderSubmitIntent intent : intentRepository.findByAccountIdAndInstId(accountId, instId)) {
            if (TERMINAL_STATES.contains(intent.getState())) {
                continue;
            }
            if (currentTaskId == null || !Objects.equals(currentTaskId, intent.getTradeTaskId())) {
                return true;
            }
        }
        List<Position> positions =
                positionRepository.findAllByAccountIdAndInstrumentId(accountId, marketInstrumentId).stream()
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
            BigDecimal ctVal) {
        boolean hasExchangePosition = exchangeBySide.values().stream()
                .anyMatch(v -> v != null && v.signum() > 0);
        if (!hasExchangePosition) {
            return true;
        }
        if (currentTaskId == null) {
            return false;
        }
        Map<String, BigDecimal> localByDirection = new HashMap<>();
        for (Position position : positionRepository
                .findAllByAccountIdAndInstrumentId(accountId, marketInstrumentId)) {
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
            JsonNode pendingNode, Long connectionId, Long accountId, String instId) {
        for (JsonNode row : pendingNode) {
            if (row == null || !row.isObject()) {
                return false;
            }
            String clOrdId = rawField(row, "clOrdId");
            if (clOrdId.isBlank()) {
                return false;
            }
            OrderSubmitIntent intent = intentRepository.findByClientOrderId(clOrdId.trim()).orElse(null);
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
            Long excludeOrderId) {
        Long bucketId = allocationId;
        BigDecimal bucketAmount;
        if (bucketId != null) {
            StrategyAllocation bucket = allocationRepository.findById(bucketId).orElse(null);
            if (bucket == null) {
                return BucketOutcome.failed("本地资金桶不存在（allocationId=" + bucketId + "）");
            }
            if (StrategyAllocation.STATUS_CLOSED.equals(bucket.getStatus())) {
                return BucketOutcome.failed("本地资金桶已关闭");
            }
            bucketAmount = bucket.getAllocatedAmount();
        } else if (task != null) {
            StrategyAllocation existing = task.getStrategyId() == null
                    ? null
                    : allocationRepository
                            .findByAccountIdAndStrategyId(account.getId(), task.getStrategyId())
                            .orElse(null);
            if (existing != null) {
                if (StrategyAllocation.STATUS_CLOSED.equals(existing.getStatus())) {
                    return BucketOutcome.failed("本地资金桶已关闭");
                }
                bucketId = existing.getId();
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
        if (bucketId != null) {
            List<Position> bucketPositions = positionRepository.findByAllocationId(bucketId);
            Set<Long> taskIds = bucketPositions.stream()
                    .map(Position::getTradeTaskId)
                    .filter(Objects::nonNull)
                    .collect(Collectors.toSet());
            Map<Long, TradeTask> tasksById = taskIds.isEmpty()
                    ? Map.of()
                    : taskRepository.findAllById(taskIds).stream()
                            .collect(Collectors.toMap(TradeTask::getId, t -> t));
            for (Position position : bucketPositions) {
                TradeTask owner = tasksById.get(position.getTradeTaskId());
                if (owner != null
                        && TradeTask.EXECUTION_CHANNEL_REAL.equals(owner.getExecutionChannel())
                        && position.getMargin() != null) {
                    used = used.add(position.getMargin());
                }
            }
            for (OrderSubmitIntent intent : intentRepository.findByAllocationId(bucketId)) {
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
        }
        if (used.add(initialMargin).compareTo(bucketAmount) > 0) {
            return BucketOutcome.failed(
                    "资金桶预算不足：已占用 " + plain(used) + " + 本次 " + plain(initialMargin)
                            + " > 桶金额 " + plain(bucketAmount));
        }
        return BucketOutcome.passed();
    }

    private PriceInfo resolvePrice(String instrumentId, String taskInterval) {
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
        String thresholdInterval = taskInterval != null && !taskInterval.isBlank()
                ? taskInterval
                : candle.getBarInterval();
        long intervalMillis = intervalMillis(thresholdInterval);
        long allowedAge = Math.max(3L * intervalMillis, FIVE_MINUTES_MILLIS);
        return new PriceInfo(candle.getClose(), candle.getOpenTime(), allowedAge);
    }

    private static long intervalMillis(String interval) {
        if (interval == null) {
            return 0L;
        }
        return switch (interval.trim()) {
            case "1m" -> 60_000L;
            case "5m" -> 5L * 60_000L;
            case "15m" -> 15L * 60_000L;
            case "30m" -> 30L * 60_000L;
            case "1h" -> 60L * 60_000L;
            case "4h" -> 4L * 60L * 60_000L;
            case "1d" -> 24L * 60L * 60_000L;
            case "1w" -> 7L * 24L * 60L * 60_000L;
            case "1M" -> 30L * 24L * 60L * 60_000L;
            case "1y" -> 365L * 24L * 60L * 60_000L;
            default -> 0L;
        };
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
        return fail(checks, code, messageZh, null, null);
    }

    private static AdmissionResult fail(
            List<AdmissionCheck> checks,
            String code,
            String messageZh,
            AdmissionSnapshot snapshot,
            String specJson) {
        List<AdmissionCheck> all = new ArrayList<>(checks);
        all.add(new AdmissionCheck(code, false, messageZh));
        return new AdmissionResult(false, List.copyOf(all), snapshot, specJson);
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

    private record PriceInfo(BigDecimal close, Instant openTime, long allowedAgeMillis) {
        boolean stale(Instant now) {
            if (openTime == null) {
                return true;
            }
            return now.isAfter(openTime.plusMillis(allowedAgeMillis));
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
        private DeepcoinCredentials credentials;
        private boolean credentialsLoaded;
        private String credentialFailure;
        private boolean specLoaded;
        private SpecOutcome cachedSpec;

        private VenueAccess(Connection connection) {
            this.connection = connection;
        }

        DeepcoinCredentials creds() {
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
            return credentials;
        }

        SpecOutcome spec(String instId) {
            if (!specLoaded) {
                specLoaded = true;
                try {
                    JsonNode data = deepcoinClient.getInstruments("SWAP", instId);
                    cachedSpec = readSpec(data, instId);
                } catch (VenueReadFailure ex) {
                    throw ex;
                } catch (RuntimeException ex) {
                    throw new VenueReadFailure("交易所合约规格查询失败");
                }
            }
            if (cachedSpec == null) {
                throw new VenueReadFailure("交易所合约规格查询失败");
            }
            return cachedSpec;
        }

        JsonNode leverageInfo(DeepcoinCredentials creds, String instId) {
            try {
                return signed(() -> deepcoinClient.getLeverageInfo(creds, instId, "cross", "merge"));
            } catch (VenueReadFailure ex) {
                throw ex;
            }
        }

        BigDecimal availableUsdt(DeepcoinCredentials creds) {
            JsonNode data = signed(() -> deepcoinClient.getBalances(creds, "SWAP", "USDT"));
            if (data == null || !data.isArray()) {
                throw new VenueReadFailure("交易所余额响应格式异常");
            }
            for (JsonNode row : data) {
                if (row == null || !row.isObject()) {
                    throw new VenueReadFailure("交易所余额响应格式异常");
                }
                if ("USDT".equalsIgnoreCase(rawField(row, "ccy"))) {
                    BigDecimal avail = parseDecimal(rawField(row, "availBal"));
                    if (avail == null) {
                        throw new VenueReadFailure("交易所可用余额格式异常");
                    }
                    return avail;
                }
            }
            return BigDecimal.ZERO;
        }

        JsonNode positions(DeepcoinCredentials creds, String instId) {
            return signed(() -> deepcoinClient.getPositions(creds, "SWAP", instId));
        }

        JsonNode pendingOrders(DeepcoinCredentials creds, String instId) {
            return signed(() -> deepcoinClient.listPendingOrders(creds, instId));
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
