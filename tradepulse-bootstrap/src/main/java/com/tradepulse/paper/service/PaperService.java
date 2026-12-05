package com.tradepulse.paper.service;

import java.math.BigDecimal;
import java.math.RoundingMode;
import java.time.Instant;
import java.util.ArrayDeque;
import java.util.Deque;
import java.util.HashMap;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.UUID;

import org.springframework.beans.factory.annotation.Value;
import org.springframework.http.HttpStatus;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;

import com.tradepulse.auth.security.AuthUserPrincipal;
import com.tradepulse.exchange.domain.Connection;
import com.tradepulse.exchange.repo.ConnectionRepository;
import com.tradepulse.marketdata.domain.AssetClass;
import com.tradepulse.marketdata.domain.Instrument;
import com.tradepulse.marketdata.repo.InstrumentRepository;
import com.tradepulse.paper.domain.Account;
import com.tradepulse.paper.domain.Order;
import com.tradepulse.paper.domain.Position;
import com.tradepulse.paper.domain.RiskRule;
import com.tradepulse.paper.dto.request.CreateAccountRequest;
import com.tradepulse.paper.dto.request.CreateOrderRequest;
import com.tradepulse.paper.dto.request.UpdateAccountRequest;
import com.tradepulse.paper.dto.request.UpdateRiskRuleRequest;
import com.tradepulse.paper.dto.response.AccountDetailResponse;
import com.tradepulse.paper.dto.response.AccountListResponse;
import com.tradepulse.paper.dto.response.AccountStatsResponse;
import com.tradepulse.paper.dto.response.AccountSummaryResponse;
import com.tradepulse.paper.dto.response.OrderListResponse;
import com.tradepulse.paper.dto.response.OrderResponse;
import com.tradepulse.paper.dto.response.PositionResponse;
import com.tradepulse.paper.dto.response.RiskRuleResponse;
import com.tradepulse.paper.repo.AccountRepository;
import com.tradepulse.paper.repo.FillRepository;
import com.tradepulse.paper.repo.OrderRepository;
import com.tradepulse.paper.repo.PositionRepository;
import com.tradepulse.paper.repo.RiskRuleRepository;
import com.tradepulse.paper.support.OrderOpeningGate;
import com.tradepulse.paper.support.OrderRiskEvaluation;
import com.tradepulse.paper.support.OrderRiskEvaluationRequest;
import com.tradepulse.paper.support.OrderRiskGate;
import com.tradepulse.paper.support.PaperNotifyPublisher;
import com.tradepulse.strategy.domain.Strategy;
import com.tradepulse.strategy.repo.StrategyRepository;
import com.tradepulse.web.ApiException;
import com.tradepulse.web.ErrorCode;

import lombok.RequiredArgsConstructor;

@Service
@RequiredArgsConstructor
public class PaperService {

    private static final String MODE_PAPER = "PAPER";
    private static final String MODE_LIVE = "LIVE";
    private static final String STATUS_NEW = "NEW";
    private static final String STATUS_CANCELLED = "CANCELLED";
    private static final String SIDE_BUY = "BUY";
    private static final String SIDE_SELL = "SELL";
    private static final String ORDER_TYPE_MARKET = "MARKET";
    private static final String ORDER_TYPE_LIMIT = "LIMIT";
    private static final String VENUE_BINANCE = "BINANCE";
    private static final String NETWORK_TESTNET = "TESTNET";
    private static final String NETWORK_MAINNET = "MAINNET";
    private static final String CONNECTION_ACTIVE = "ACTIVE";

    private final AccountRepository accountRepository;
    private final PositionRepository positionRepository;
    private final OrderRepository orderRepository;
    private final FillRepository fillRepository;
    private final InstrumentRepository instrumentRepository;
    private final StrategyRepository strategyRepository;
    private final ConnectionRepository connectionRepository;
    private final RiskRuleRepository riskRuleRepository;
    private final PaperNotifyPublisher notifyPublisher;
    private final OrderOpeningGate orderOpeningGate;
    private final OrderRiskGate orderRiskGate;

    @Value("${tradepulse.exchange.allow-mainnet:false}")
    private boolean allowMainnet;

    @Transactional
    public AccountDetailResponse createAccount(
            AuthUserPrincipal principal, CreateAccountRequest request) {
        AssetClass assetClass = parseAssetClass(request.assetClass());
        BigDecimal cash = parsePositiveDecimal(request.cash(), "cash");
        String currency = assetClass == AssetClass.CN_STOCK ? "CNY" : "USDT";
        String name = normalizeName(request.name());
        Instant now = Instant.now();

        Account account =
                new Account(
                        UUID.randomUUID(),
                        principal.getUserId(),
                        MODE_PAPER,
                        assetClass.name(),
                        currency,
                        cash,
                        name,
                        now);
        accountRepository.save(account);
        riskRuleRepository.save(new RiskRule(account.getId(), now));
        return toDetailResponse(account, List.of());
    }

    @Transactional
    public AccountDetailResponse updateAccount(
            AuthUserPrincipal principal, String publicId, UpdateAccountRequest request) {
        Account account = requireOwnedAccount(principal, publicId);
        account.setName(normalizeName(request.name()));
        List<PositionResponse> positions =
                positionRepository.findByAccountIdOrderByInstrumentIdAsc(account.getId()).stream()
                        .map(this::toPositionResponse)
                        .toList();
        return toDetailResponse(account, positions);
    }

    @Transactional
    public void deleteAccount(AuthUserPrincipal principal, String publicId) {
        Account account = requireOwnedAccount(principal, publicId);
        if (positionRepository.existsByAccountIdAndQuantityNot(account.getId(), BigDecimal.ZERO)) {
            throw new ApiException(
                    ErrorCode.CONFLICT,
                    HttpStatus.CONFLICT,
                    "Account has open positions");
        }
        if (orderRepository.existsByAccountIdAndStatus(account.getId(), STATUS_NEW)) {
            throw new ApiException(
                    ErrorCode.CONFLICT,
                    HttpStatus.CONFLICT,
                    "Account has NEW orders; cancel them first");
        }
        List<Order> orders = orderRepository.findByAccountIdOrderByCreatedAtDesc(account.getId());
        if (!orders.isEmpty()) {
            List<Long> orderIds = orders.stream().map(Order::getId).toList();
            fillRepository.deleteByOrderIdIn(orderIds);
            orderRepository.deleteByAccountId(account.getId());
        }
        accountRepository.delete(account);
    }

    @Transactional(readOnly = true)
    public AccountListResponse listAccounts(AuthUserPrincipal principal) {
        List<AccountSummaryResponse> items =
                accountRepository.findByUserIdOrderByCreatedAtDesc(principal.getUserId()).stream()
                        .map(this::toSummaryResponse)
                        .toList();
        return new AccountListResponse(items);
    }

    @Transactional(readOnly = true)
    public AccountDetailResponse getAccount(AuthUserPrincipal principal, String publicId) {
        Account account = requireOwnedAccount(principal, publicId);
        List<PositionResponse> positions =
                positionRepository.findByAccountIdOrderByInstrumentIdAsc(account.getId()).stream()
                        .map(this::toPositionResponse)
                        .toList();
        return toDetailResponse(account, positions);
    }

    @Transactional
    public OrderResponse createOrder(AuthUserPrincipal principal, CreateOrderRequest request) {
        return doCreateOrder(
                principal, request, null, null, null, OrderRiskEvaluationRequest.SOURCE_DIRECT);
    }

    /**
     * 计划执行入口（source = PLAN）：把计划的 stop / leverage / period 作为风控上下文传入，
     * 避免计划单被缺省口径误拒；对外 API 请求结构不变。
     */
    @Transactional
    public OrderResponse createOrder(
            AuthUserPrincipal principal,
            CreateOrderRequest request,
            BigDecimal planStop,
            Integer planLeverage,
            String planPeriod) {
        return doCreateOrder(
                principal, request, planStop, planLeverage, planPeriod,
                OrderRiskEvaluationRequest.SOURCE_PLAN);
    }

    private OrderResponse doCreateOrder(
            AuthUserPrincipal principal,
            CreateOrderRequest request,
            BigDecimal planStop,
            Integer planLeverage,
            String planPeriod,
            String riskSource) {
        UUID accountPublicId = parseUuid(request.accountPublicId(), "accountPublicId");
        Account account =
                accountRepository
                        .findByPublicId(accountPublicId)
                        .orElseThrow(
                                () ->
                                        new ApiException(
                                                ErrorCode.NOT_FOUND,
                                                HttpStatus.NOT_FOUND,
                                                "Account not found"));

        if (!account.getUserId().equals(principal.getUserId())) {
            throw new ApiException(
                    ErrorCode.FORBIDDEN, HttpStatus.FORBIDDEN, "Account access denied");
        }

        String clientOrderId =
                request.clientOrderId() == null || request.clientOrderId().isBlank()
                        ? UUID.randomUUID().toString()
                        : request.clientOrderId().trim();

        var existing = orderRepository.findByClientOrderId(clientOrderId);
        if (existing.isPresent()) {
            Order order = existing.get();
            if (!order.getAccountId().equals(account.getId())) {
                throw new ApiException(
                        ErrorCode.CONFLICT,
                        HttpStatus.CONFLICT,
                        "clientOrderId already used");
            }
            return toOrderResponse(order, account.getPublicId());
        }

        Instrument instrument =
                instrumentRepository
                        .findByInstrumentId(request.instrumentId())
                        .orElseThrow(
                                () ->
                                        new ApiException(
                                                ErrorCode.NOT_FOUND,
                                                HttpStatus.NOT_FOUND,
                                                "Instrument not found"));

        if (!instrument.getAssetClass().name().equals(account.getAssetClass())) {
            throw new ApiException(
                    ErrorCode.VALIDATION_ERROR,
                    HttpStatus.BAD_REQUEST,
                    "instrument assetClass must match account");
        }

        String side = parseSide(request.side());
        BigDecimal quantity = parsePositiveDecimal(request.quantity(), "quantity");
        String orderType = parseOrderType(request.orderType());
        String mode = parseMode(request.mode());
        BigDecimal limitPrice = null;
        BigDecimal price;
        if (ORDER_TYPE_LIMIT.equals(orderType)) {
            if (MODE_LIVE.equals(mode)) {
                throw new ApiException(
                        ErrorCode.VALIDATION_ERROR,
                        HttpStatus.BAD_REQUEST,
                        "LIMIT_LIVE_NOT_ENABLED");
            }
            limitPrice = parsePositiveDecimal(request.limitPrice(), "limitPrice");
            price =
                    request.price() == null || request.price().isBlank()
                            ? limitPrice
                            : parsePositiveDecimal(request.price(), "price");
        } else {
            price = parsePositiveDecimal(request.price(), "price");
        }
        // 熔断 / 冷静期闸门：PAPER 与 LIVE 都要过；开仓被拦时拒绝下单
        String blockReason =
                orderOpeningGate.blockReason(
                        account.getId(), instrument.getInstrumentId(), side, quantity);
        if (blockReason != null) {
            throw new ApiException(
                    ErrorCode.RISK_LIMIT_BREACH, HttpStatus.UNPROCESSABLE_ENTITY, blockReason);
        }

        // 限额矩阵（与 /api/v1/risk/precheck 同一检查实现）：仅开仓单评估，减仓放行；
        // 被拒时评估入口已用独立事务写入 allowed=false 快照，本事务回滚不影响留痕。
        // PAPER 与 LIVE 都适用；LIVE 分支原有的 legacy enforceRiskLimits 保留不变。
        OrderRiskEvaluation evaluation = orderRiskGate.evaluate(new OrderRiskEvaluationRequest(
                account.getId(),
                instrument.getInstrumentId(),
                side,
                quantity.toPlainString(),
                price.toPlainString(),
                planStop == null ? null : planStop.toPlainString(),
                planLeverage,
                planPeriod,
                riskSource));
        if (!evaluation.allowed()) {
            throw new ApiException(
                    ErrorCode.RISK_LIMIT_BREACH,
                    HttpStatus.UNPROCESSABLE_ENTITY,
                    evaluation.blockedMessage());
        }

        Connection liveConnection = null;
        if (MODE_LIVE.equals(mode)) {
            requireLiveSpotInstrument(instrument.getInstrumentId());
            liveConnection = requireLiveConnection(principal, account, request.connectionPublicId());
            enforceRiskLimits(account, instrument.getInstrumentId(), side, quantity, price);
        }

        Instant now = Instant.now();
        Order order =
                new Order(
                        UUID.randomUUID(),
                        account.getId(),
                        instrument.getInstrumentId(),
                        side,
                        quantity,
                        price,
                        STATUS_NEW,
                        mode,
                        clientOrderId,
                        now,
                        now);
        order.setOrderType(orderType);
        order.setLimitPrice(limitPrice);
        if (liveConnection != null) {
            order.setConnectionId(liveConnection.getId());
            order.setVenue(normalizeLiveVenue(liveConnection.getVenue()));
        }
        orderRepository.save(order);
        notifyPublisher.publishOrderCreated(order.getPublicId());
        return toOrderResponse(order, account.getPublicId());
    }

    @Transactional(readOnly = true)
    public OrderListResponse listOrders(AuthUserPrincipal principal, String accountPublicId) {
        if (accountPublicId == null || accountPublicId.isBlank()) {
            throw new ApiException(
                    ErrorCode.VALIDATION_ERROR,
                    HttpStatus.BAD_REQUEST,
                    "accountPublicId is required");
        }
        Account account = requireOwnedAccount(principal, accountPublicId);
        List<OrderResponse> items =
                orderRepository.findByAccountIdOrderByCreatedAtDesc(account.getId()).stream()
                        .map(o -> toOrderResponse(o, account.getPublicId()))
                        .toList();
        return new OrderListResponse(items);
    }

    @Transactional(readOnly = true)
    public AccountStatsResponse accountStats(AuthUserPrincipal principal, String publicId) {
        Account account = requireOwnedAccount(principal, publicId);
        List<Order> filled =
                orderRepository.findByAccountIdAndStatusOrderByCreatedAtAscIdAsc(
                        account.getId(), "FILLED");
        return computeStats(filled, account.getPublicId());
    }

    /**
     * FIFO 配对：BUY 入队、SELL 依序平仓。每笔产生实际平仓的 SELL 计一笔 closed trade，该笔已实现
     * 盈亏为正记一次胜。纯函数便于单测。
     */
    static AccountStatsResponse computeStats(List<Order> filledOrdersAsc, UUID accountPublicId) {
        Map<String, Deque<BigDecimal[]>> lotsByInstrument = new HashMap<>();
        BigDecimal realizedPnl = BigDecimal.ZERO;
        int closedTrades = 0;
        int winCount = 0;
        for (Order order : filledOrdersAsc) {
            Deque<BigDecimal[]> lots =
                    lotsByInstrument.computeIfAbsent(order.getInstrumentId(), k -> new ArrayDeque<>());
            if ("BUY".equals(order.getSide())) {
                lots.addLast(new BigDecimal[] {order.getQuantity(), order.getPrice()});
            } else if ("SELL".equals(order.getSide())) {
                BigDecimal remaining = order.getQuantity();
                BigDecimal sellPnl = BigDecimal.ZERO;
                boolean closedAny = false;
                while (remaining.signum() > 0 && !lots.isEmpty()) {
                    BigDecimal[] lot = lots.peekFirst();
                    BigDecimal matched = lot[0].min(remaining);
                    sellPnl = sellPnl.add(order.getPrice().subtract(lot[1]).multiply(matched));
                    lot[0] = lot[0].subtract(matched);
                    remaining = remaining.subtract(matched);
                    if (lot[0].signum() == 0) {
                        lots.removeFirst();
                    }
                    closedAny = true;
                }
                if (closedAny) {
                    closedTrades++;
                    if (sellPnl.signum() > 0) {
                        winCount++;
                    }
                    realizedPnl = realizedPnl.add(sellPnl);
                }
            }
        }
        String winRate = null;
        if (closedTrades > 0) {
            winRate =
                    BigDecimal.valueOf(winCount)
                            .divide(BigDecimal.valueOf(closedTrades), 4, RoundingMode.HALF_UP)
                            .stripTrailingZeros()
                            .toPlainString();
        }
        return new AccountStatsResponse(
                accountPublicId,
                winRate,
                winCount,
                closedTrades,
                // 价格/数量 scale 叠加会产生超长小数尾巴，stripTrailingZeros 后再取 plain string
                realizedPnl.stripTrailingZeros().toPlainString());
    }

    @Transactional
    public OrderResponse cancelOrder(AuthUserPrincipal principal, String publicId) {
        UUID orderPublicId = parseUuid(publicId, "publicId");
        Order order =
                orderRepository
                        .findByPublicId(orderPublicId)
                        .orElseThrow(
                                () ->
                                        new ApiException(
                                                ErrorCode.NOT_FOUND,
                                                HttpStatus.NOT_FOUND,
                                                "Order not found"));

        Account account =
                accountRepository
                        .findById(order.getAccountId())
                        .orElseThrow(
                                () ->
                                        new ApiException(
                                                ErrorCode.NOT_FOUND,
                                                HttpStatus.NOT_FOUND,
                                                "Account not found"));

        if (!account.getUserId().equals(principal.getUserId())) {
            throw new ApiException(
                    ErrorCode.FORBIDDEN, HttpStatus.FORBIDDEN, "Order access denied");
        }

        if (!STATUS_NEW.equals(order.getStatus())) {
            throw new ApiException(
                    ErrorCode.CONFLICT,
                    HttpStatus.CONFLICT,
                    "Only NEW orders can be cancelled");
        }

        order.setStatus(STATUS_CANCELLED);
        order.setUpdatedAt(Instant.now());
        return toOrderResponse(order, account.getPublicId());
    }

    private Account requireOwnedAccount(AuthUserPrincipal principal, String publicId) {
        UUID id = parseUuid(publicId, "publicId");
        return accountRepository
                .findByPublicIdAndUserId(id, principal.getUserId())
                .orElseThrow(
                        () ->
                                new ApiException(
                                        ErrorCode.NOT_FOUND,
                                        HttpStatus.NOT_FOUND,
                                        "Account not found"));
    }

    private AccountSummaryResponse toSummaryResponse(Account account) {
        return new AccountSummaryResponse(
                account.getPublicId(),
                account.getName() == null ? "" : account.getName(),
                account.getMode(),
                account.getAssetClass(),
                account.getCurrency(),
                decimalString(account.getCash()),
                account.getCreatedAt());
    }

    @Transactional
    public RiskRuleResponse updateRiskRule(
            AuthUserPrincipal principal, String publicId, UpdateRiskRuleRequest request) {
        Account account = requireOwnedAccount(principal, publicId);
        RiskRule rule =
                riskRuleRepository
                        .findByAccountId(account.getId())
                        .orElseGet(() -> new RiskRule(account.getId(), Instant.now()));
        if (request.maxOrderValue() != null) {
            rule.setMaxOrderValue(parseOptionalPositive(request.maxOrderValue(), "maxOrderValue"));
        }
        if (request.maxPositionValuePerInstrument() != null) {
            rule.setMaxPositionValuePerInstrument(
                    parseOptionalPositive(
                            request.maxPositionValuePerInstrument(),
                            "maxPositionValuePerInstrument"));
        }
        if (request.maxTotalPositionValue() != null) {
            rule.setMaxTotalPositionValue(
                    parseOptionalPositive(
                            request.maxTotalPositionValue(), "maxTotalPositionValue"));
        }
        if (request.maxOrdersPerMinute() != null) {
            if (request.maxOrdersPerMinute() < 1 || request.maxOrdersPerMinute() > 1000) {
                throw new ApiException(
                        ErrorCode.VALIDATION_ERROR,
                        HttpStatus.BAD_REQUEST,
                        "maxOrdersPerMinute must be 1..1000");
            }
            rule.setMaxOrdersPerMinute(request.maxOrdersPerMinute());
        }
        rule.setUpdatedAt(Instant.now());
        riskRuleRepository.save(rule);
        return toRiskResponse(rule);
    }

    private void enforceRiskLimits(
            Account account,
            String instrumentId,
            String side,
            BigDecimal quantity,
            BigDecimal price) {
        RiskRule rule =
                riskRuleRepository
                        .findByAccountId(account.getId())
                        .orElseGet(() -> new RiskRule(account.getId(), Instant.now()));
        BigDecimal notional = quantity.multiply(price);
        if (rule.getMaxOrderValue() != null && notional.compareTo(rule.getMaxOrderValue()) > 0) {
            throw new ApiException(
                    ErrorCode.VALIDATION_ERROR,
                    HttpStatus.BAD_REQUEST,
                    "RISK_MAX_ORDER_VALUE");
        }
        int maxPerMin =
                rule.getMaxOrdersPerMinute() == null ? 10 : rule.getMaxOrdersPerMinute();
        long recent =
                orderRepository.countByAccountIdAndCreatedAtAfter(
                        account.getId(), Instant.now().minusSeconds(60));
        if (recent >= maxPerMin) {
            throw new ApiException(
                    ErrorCode.VALIDATION_ERROR,
                    HttpStatus.BAD_REQUEST,
                    "RISK_MAX_ORDERS_PER_MINUTE");
        }
        if (rule.getMaxPositionValuePerInstrument() != null && SIDE_BUY.equals(side)) {
            BigDecimal posQty =
                    positionRepository
                            .findByAccountIdAndInstrumentId(account.getId(), instrumentId)
                            .map(Position::getQuantity)
                            .orElse(BigDecimal.ZERO);
            BigDecimal projected = posQty.add(quantity).multiply(price).abs();
            if (projected.compareTo(rule.getMaxPositionValuePerInstrument()) > 0) {
                throw new ApiException(
                        ErrorCode.VALIDATION_ERROR,
                        HttpStatus.BAD_REQUEST,
                        "RISK_MAX_POSITION_VALUE_PER_INSTRUMENT");
            }
        }
        if (rule.getMaxTotalPositionValue() != null && SIDE_BUY.equals(side)) {
            BigDecimal total =
                    positionRepository.findByAccountIdOrderByInstrumentIdAsc(account.getId()).stream()
                            .map(
                                    p ->
                                            p.getQuantity()
                                                    .abs()
                                                    .multiply(
                                                            p.getAvgPrice() == null
                                                                    ? BigDecimal.ZERO
                                                                    : p.getAvgPrice()))
                            .reduce(BigDecimal.ZERO, BigDecimal::add)
                            .add(notional);
            if (total.compareTo(rule.getMaxTotalPositionValue()) > 0) {
                throw new ApiException(
                        ErrorCode.VALIDATION_ERROR,
                        HttpStatus.BAD_REQUEST,
                        "RISK_MAX_TOTAL_POSITION_VALUE");
            }
        }
    }

    private static BigDecimal parseOptionalPositive(String raw, String field) {
        if (raw == null || raw.isBlank()) {
            return null;
        }
        return parsePositiveDecimal(raw, field);
    }

    private AccountDetailResponse toDetailResponse(
            Account account, List<PositionResponse> positions) {
        RiskRule rule =
                riskRuleRepository
                        .findByAccountId(account.getId())
                        .orElseGet(() -> new RiskRule(account.getId(), Instant.now()));
        return new AccountDetailResponse(
                account.getPublicId(),
                account.getName() == null ? "" : account.getName(),
                account.getMode(),
                account.getAssetClass(),
                account.getCurrency(),
                decimalString(account.getCash()),
                positions,
                account.getCreatedAt(),
                toRiskResponse(rule));
    }

    private static RiskRuleResponse toRiskResponse(RiskRule rule) {
        return new RiskRuleResponse(
                decimalString(rule.getMaxOrderValue()),
                decimalString(rule.getMaxPositionValuePerInstrument()),
                decimalString(rule.getMaxTotalPositionValue()),
                rule.getMaxOrdersPerMinute() == null ? 10 : rule.getMaxOrdersPerMinute());
    }

    private PositionResponse toPositionResponse(Position position) {
        return new PositionResponse(
                position.getInstrumentId(),
                decimalString(position.getQuantity()),
                decimalString(position.getAvgPrice()));
    }

    private OrderResponse toOrderResponse(Order order, UUID accountPublicId) {
        UUID strategyPublicId =
                order.getStrategyId() == null
                        ? null
                        : strategyRepository
                                .findById(order.getStrategyId())
                                .map(Strategy::getPublicId)
                                .orElse(null);
        UUID connectionPublicId =
                order.getConnectionId() == null
                        ? null
                        : connectionRepository
                                .findById(order.getConnectionId())
                                .map(Connection::getPublicId)
                                .orElse(null);
        return new OrderResponse(
                order.getPublicId(),
                accountPublicId,
                order.getInstrumentId(),
                order.getSide(),
                decimalString(order.getQuantity()),
                decimalString(order.getPrice()),
                order.getOrderType() == null ? ORDER_TYPE_MARKET : order.getOrderType(),
                decimalString(order.getLimitPrice()),
                order.getStatus(),
                order.getMode(),
                order.getClientOrderId(),
                order.getRejectReason(),
                strategyPublicId,
                order.getCreatedAt(),
                order.getUpdatedAt(),
                order.getVenueOrderId(),
                connectionPublicId);
    }

    /** LIVE broker is spot MARKET only (BINANCE:SPOT:… / OKX:SPOT:…). */
    static void requireLiveSpotInstrument(String instrumentId) {
        if (instrumentId == null || instrumentId.isBlank()) {
            throw new ApiException(
                    ErrorCode.VALIDATION_ERROR,
                    HttpStatus.BAD_REQUEST,
                    "LIVE_SPOT_ONLY");
        }
        String[] parts = instrumentId.trim().split(":");
        if (parts.length != 3 || !"SPOT".equalsIgnoreCase(parts[1])) {
            throw new ApiException(
                    ErrorCode.VALIDATION_ERROR,
                    HttpStatus.BAD_REQUEST,
                    "LIVE_SPOT_ONLY: instrument must be VENUE:SPOT:SYMBOL");
        }
    }

    private Connection requireLiveConnection(
            AuthUserPrincipal principal, Account account, String connectionPublicIdRaw) {
        if (!AssetClass.CRYPTO.name().equals(account.getAssetClass())) {
            throw new ApiException(
                    ErrorCode.VALIDATION_ERROR,
                    HttpStatus.BAD_REQUEST,
                    "LIVE orders require a CRYPTO account");
        }
        if (connectionPublicIdRaw == null || connectionPublicIdRaw.isBlank()) {
            throw new ApiException(
                    ErrorCode.VALIDATION_ERROR,
                    HttpStatus.BAD_REQUEST,
                    "connectionPublicId is required for LIVE mode");
        }
        UUID connectionPublicId = parseUuid(connectionPublicIdRaw, "connectionPublicId");
        Connection connection =
                connectionRepository
                        .findByPublicId(connectionPublicId)
                        .orElseThrow(
                                () ->
                                        new ApiException(
                                                ErrorCode.VALIDATION_ERROR,
                                                HttpStatus.BAD_REQUEST,
                                                "Exchange connection not found"));
        if (!connection.getUserId().equals(principal.getUserId())) {
            throw new ApiException(
                    ErrorCode.FORBIDDEN,
                    HttpStatus.FORBIDDEN,
                    "Exchange connection access denied");
        }
        if (!CONNECTION_ACTIVE.equalsIgnoreCase(connection.getStatus())) {
            throw new ApiException(
                    ErrorCode.VALIDATION_ERROR,
                    HttpStatus.BAD_REQUEST,
                    "Exchange connection must be ACTIVE");
        }
        if (!isLiveCryptoVenue(connection.getVenue())) {
            throw new ApiException(
                    ErrorCode.VALIDATION_ERROR,
                    HttpStatus.BAD_REQUEST,
                    "LIVE currently supports BINANCE or OKX");
        }
        String network = connection.getNetwork() == null ? "" : connection.getNetwork().toUpperCase(Locale.ROOT);
        if (NETWORK_MAINNET.equals(network) && !allowMainnet) {
            throw new ApiException(
                    ErrorCode.VALIDATION_ERROR,
                    HttpStatus.BAD_REQUEST,
                    "MAINNET is not allowed");
        }
        if (!NETWORK_TESTNET.equals(network)
                && !(NETWORK_MAINNET.equals(network) && allowMainnet)) {
            throw new ApiException(
                    ErrorCode.VALIDATION_ERROR,
                    HttpStatus.BAD_REQUEST,
                    "LIVE connection network must be TESTNET");
        }
        return connection;
    }

    private static boolean isLiveCryptoVenue(String venue) {
        if (venue == null || venue.isBlank()) {
            return false;
        }
        String upper = venue.toUpperCase(Locale.ROOT);
        return VENUE_BINANCE.equals(upper) || upper.startsWith("OKX");
    }

    private static String normalizeLiveVenue(String venue) {
        if (venue != null && venue.toUpperCase(Locale.ROOT).startsWith("OKX")) {
            return "OKX";
        }
        return venue;
    }

    private static String normalizeName(String raw) {
        if (raw == null) {
            return "";
        }
        String name = raw.trim();
        if (name.length() > 64) {
            throw new ApiException(
                    ErrorCode.VALIDATION_ERROR,
                    HttpStatus.BAD_REQUEST,
                    "name must be <= 64 characters");
        }
        return name;
    }

    private static AssetClass parseAssetClass(String raw) {
        if (raw == null || raw.isBlank()) {
            throw new ApiException(
                    ErrorCode.VALIDATION_ERROR,
                    HttpStatus.BAD_REQUEST,
                    "assetClass is required");
        }
        try {
            return AssetClass.valueOf(raw.trim().toUpperCase(Locale.ROOT));
        } catch (IllegalArgumentException ex) {
            throw new ApiException(
                    ErrorCode.VALIDATION_ERROR,
                    HttpStatus.BAD_REQUEST,
                    "assetClass must be CN_STOCK or CRYPTO");
        }
    }

    private static String parseOrderType(String raw) {
        if (raw == null || raw.isBlank()) {
            return ORDER_TYPE_MARKET;
        }
        String orderType = raw.trim().toUpperCase(Locale.ROOT);
        if (!ORDER_TYPE_MARKET.equals(orderType) && !ORDER_TYPE_LIMIT.equals(orderType)) {
            throw new ApiException(
                    ErrorCode.VALIDATION_ERROR,
                    HttpStatus.BAD_REQUEST,
                    "orderType must be MARKET or LIMIT");
        }
        return orderType;
    }

    private static String parseMode(String raw) {
        if (raw == null || raw.isBlank()) {
            return MODE_PAPER;
        }
        String mode = raw.trim().toUpperCase(Locale.ROOT);
        if (!MODE_PAPER.equals(mode) && !MODE_LIVE.equals(mode)) {
            throw new ApiException(
                    ErrorCode.VALIDATION_ERROR,
                    HttpStatus.BAD_REQUEST,
                    "mode must be PAPER or LIVE");
        }
        return mode;
    }

    private static String parseSide(String raw) {
        if (raw == null || raw.isBlank()) {
            throw new ApiException(
                    ErrorCode.VALIDATION_ERROR, HttpStatus.BAD_REQUEST, "side is required");
        }
        String side = raw.trim().toUpperCase(Locale.ROOT);
        if (!SIDE_BUY.equals(side) && !SIDE_SELL.equals(side)) {
            throw new ApiException(
                    ErrorCode.VALIDATION_ERROR,
                    HttpStatus.BAD_REQUEST,
                    "side must be BUY or SELL");
        }
        return side;
    }

    private static BigDecimal parsePositiveDecimal(String raw, String field) {
        if (raw == null || raw.isBlank()) {
            throw new ApiException(
                    ErrorCode.VALIDATION_ERROR,
                    HttpStatus.BAD_REQUEST,
                    field + " is required");
        }
        try {
            BigDecimal value = new BigDecimal(raw.trim());
            if (value.compareTo(BigDecimal.ZERO) <= 0) {
                throw new ApiException(
                        ErrorCode.VALIDATION_ERROR,
                        HttpStatus.BAD_REQUEST,
                        field + " must be > 0");
            }
            return value;
        } catch (NumberFormatException ex) {
            throw new ApiException(
                    ErrorCode.VALIDATION_ERROR,
                    HttpStatus.BAD_REQUEST,
                    field + " must be a decimal string");
        }
    }

    private static UUID parseUuid(String raw, String field) {
        try {
            return UUID.fromString(raw.trim());
        } catch (Exception ex) {
            throw new ApiException(
                    ErrorCode.VALIDATION_ERROR,
                    HttpStatus.BAD_REQUEST,
                    field + " must be a UUID");
        }
    }

    private static String decimalString(BigDecimal value) {
        return value == null ? null : value.stripTrailingZeros().toPlainString();
    }
}
