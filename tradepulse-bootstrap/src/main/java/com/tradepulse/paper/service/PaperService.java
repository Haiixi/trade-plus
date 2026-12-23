package com.tradepulse.paper.service;

import java.math.BigDecimal;
import java.math.RoundingMode;
import java.time.Instant;
import java.util.ArrayList;
import java.util.LinkedHashSet;
import java.util.List;
import java.util.Locale;
import java.util.Objects;
import java.util.TreeSet;
import java.util.UUID;

import org.springframework.beans.factory.annotation.Value;
import org.springframework.http.HttpStatus;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;

import com.tradepulse.account.support.AccountAuthStatus;
import com.tradepulse.auth.security.AuthUserPrincipal;
import com.tradepulse.book.domain.Book;
import com.tradepulse.book.repo.BookRepository;
import com.tradepulse.exchange.domain.Connection;
import com.tradepulse.exchange.repo.ConnectionRepository;
import com.tradepulse.exchange.service.ExchangeConnectionService;
import com.tradepulse.execution.AdmissionCheck;
import com.tradepulse.execution.AdmissionEvalContext;
import com.tradepulse.execution.AdmissionRequest;
import com.tradepulse.execution.AdmissionResult;
import com.tradepulse.execution.AdmissionSnapshot;
import com.tradepulse.execution.ExecutionBucketGate;
import com.tradepulse.execution.ExecutionBucketKeyResolver;
import com.tradepulse.execution.RealExecutionAdmissionService;
import com.tradepulse.execution.RealExecutionLockedInputsLoader;
import com.tradepulse.execution.RealExecutionPreflightService;
import com.tradepulse.execution.domain.OrderSubmitIntent;
import com.tradepulse.execution.repo.OrderSubmitIntentRepository;
import com.tradepulse.marketdata.domain.AssetClass;
import com.tradepulse.marketdata.domain.Instrument;
import com.tradepulse.marketdata.repo.InstrumentRepository;
import com.tradepulse.paper.domain.Account;
import com.tradepulse.paper.domain.Order;
import com.tradepulse.paper.domain.PaperAudit;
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
import com.tradepulse.position.domain.ClosedTradeCalculator;
import com.tradepulse.position.repo.StrategyAllocationRepository;
import com.tradepulse.position.service.AccountValuationService;
import com.tradepulse.protection.repo.PositionProtectionRepository;
import com.tradepulse.protection.service.PositionProtectionCloseSupport;
import com.tradepulse.strategy.domain.Strategy;
import com.tradepulse.strategy.repo.StrategyRepository;
import com.tradepulse.strategy.support.ExecutionConfigFactory;
import com.tradepulse.subscription.domain.StrategySubscription;
import com.tradepulse.subscription.repo.StrategySubscriptionRepository;
import com.tradepulse.trade.domain.TradeTask;
import com.tradepulse.trade.repo.TradeTaskRepository;
import com.tradepulse.trade.service.TradeTaskLock;
import com.tradepulse.web.ApiException;
import com.tradepulse.web.ErrorCode;

import jakarta.persistence.EntityManager;
import jakarta.persistence.EntityNotFoundException;
import jakarta.persistence.PersistenceContext;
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
    private static final String DIRECTION_LONG = "LONG";
    private static final String DIRECTION_SHORT = "SHORT";
    private static final String EFFECT_OPEN = "OPEN";
    private static final String EFFECT_CLOSE = "CLOSE";
    private static final String ORDER_SOURCE_MANUAL = "MANUAL";
    private static final String ORDER_SOURCE_PLAN = "PLAN";
    /** 保证金预检的中间精度（与引擎一致：18 位小数、向下取整）。 */
    private static final int MARGIN_SCALE = 18;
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
    private final BookRepository bookRepository;
    private final StrategySubscriptionRepository subscriptionRepository;
    private final PaperNotifyPublisher notifyPublisher;
    private final OrderOpeningGate orderOpeningGate;
    private final OrderRiskGate orderRiskGate;
    private final PaperPositionViewService positionViewService;
    private final PaperAuditService auditService;
    private final ExchangeConnectionService exchangeConnectionService;
    private final AccountValuationService valuationService;
    private final StrategyAllocationRepository allocationRepository;
    private final TradeTaskRepository tradeTaskRepository;
    private final RealExecutionAdmissionService realExecutionAdmissionService;
    private final OrderSubmitIntentRepository orderSubmitIntentRepository;
    private final ExecutionBucketGate bucketGate;
    private final ExecutionBucketKeyResolver bucketKeyResolver;
    private final RealExecutionPreflightService preflightService;
    private final RealExecutionLockedInputsLoader lockedInputsLoader;
    private final PositionProtectionRepository positionProtectionRepository;
    private final TradeTaskLock tradeTaskLock;
    private final PositionProtectionCloseSupport closeSupport;

    @PersistenceContext
    private EntityManager entityManager;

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
        List<PositionResponse> positions = positionViewService.enhancedPositions(account);
        return toDetailResponse(account, positions);
    }

    /** 兼容旧签名：不带 force 的删除（有持仓时 409）。 */
    @Transactional
    public void deleteAccount(AuthUserPrincipal principal, String publicId) {
        deleteAccount(principal, publicId, false);
    }

    /**
     * 删除模拟账户：先停用绑定该账户的组合执行、把引用该账户的订阅与遗留策略执行配置重置为
     * OFF，再走现有删除流程（订单/成交行删除，持仓由库级 CASCADE 处理）。
     *
     * <p>需求 §16.6：force = true 时跳过「仍有持仓」检查、连同持仓删除账户——仅测试账户可用，
     * 且对每条持仓写 POSITION_FORCE_DELETE 审计、再写一条 ACCOUNT_FORCE_DELETE 审计
     * （审计独立于账户存活，删除后仍可回溯）；NEW 订单检查不跳过。不结算现金。
     */
    @Transactional
    public void deleteAccount(AuthUserPrincipal principal, String publicId, boolean force) {
        Account account = requireOwnedAccount(principal, publicId);
        // F-34：账户级联删除持仓/资金桶会移除桶占用贡献，先取全部相关规范桶门，
        // 门后清除持久化上下文并重读最新账户状态与桶键集合。
        List<ExecutionBucketGate.BucketKey> gateKeys =
                bucketKeyResolver.resolveAccountKeys(account.getId());
        if (gateKeys.isEmpty()) {
            // F-42：零桶账户也必须取账户门（删除账户会移除账户现金/分配口径）。
            bucketGate.lockAccount(account.getId());
        } else {
            bucketGate.lockAll(gateKeys);
        }
        entityManager.flush();
        entityManager.clear();
        account = requireOwnedAccount(principal, publicId);
        List<ExecutionBucketGate.BucketKey> freshKeys =
                bucketKeyResolver.resolveAccountKeys(account.getId());
        if (!new TreeSet<>(gateKeys).containsAll(freshKeys)) {
            throw new ApiException(
                    ErrorCode.CONFLICT,
                    HttpStatus.CONFLICT,
                    "ACCOUNT_BUCKET_CHANGED")
                    .withMessageZh("账户资金桶归属在等待期间发生变化，请重试");
        }
        // R29 F-61/C7：存在真实交易保护与审计记录时拒绝硬删（只能归档），不删任何行。
        if (positionProtectionRepository.existsByAccountId(account.getId())) {
            throw new ApiException(
                            ErrorCode.CONFLICT,
                            HttpStatus.CONFLICT,
                            "PROTECTION_HISTORY_PRESENT")
                    .withMessageZh("存在真实交易的保护与审计记录，只能归档不能删除");
        }
        // 需求 §4.6：冻结中的账户不能删除
        if (Account.STATUS_FROZEN.equals(account.getStatus())) {
            throw new ApiException(
                    ErrorCode.CONFLICT,
                    HttpStatus.CONFLICT,
                    "Account is frozen; unfreeze it before deleting")
                    .withMessageZh("账户已冻结，请先解冻后再删除");
        }
        // 交易管理（V51）：账户下有开启中的交易时不能删除——开启中的交易被静默级联删除不可接受；
        // force（测试账户强制删除）保持现状，随账户删除的归档交易由级联处理
        if (!force && !tradeTaskRepository.findByAccountIdAndEnabledTrue(account.getId()).isEmpty()) {
            throw new ApiException(
                    ErrorCode.CONFLICT,
                    HttpStatus.CONFLICT,
                    "Account has enabled trade tasks; close them first")
                    .withMessageZh("该账户下还有开启中的交易，请先在交易管理中关闭后再删除");
        }
        boolean hasOpenPositions =
                positionRepository.existsByAccountIdAndQuantityNot(account.getId(), BigDecimal.ZERO);
        if (hasOpenPositions && !force) {
            long openCount = positionRepository.countByAccountIdAndQuantityNot(account.getId(), BigDecimal.ZERO);
            throw new ApiException(
                    ErrorCode.CONFLICT,
                    HttpStatus.CONFLICT,
                    "Account has open positions; close them first")
                    .withMessageZh("账户仍有持仓（" + openCount
                            + " 条）：请在持仓列表逐个「平仓」后再删除；测试账户可以勾选「连同持仓一起删除」");
        }
        if (force && !account.isTestAccount()) {
            throw new ApiException(
                    ErrorCode.FORBIDDEN,
                    HttpStatus.FORBIDDEN,
                    "Only test accounts can force delete account with positions")
                    .withMessageZh("只有测试账户可以连同持仓一起删除账户。请先把账户标记为测试账户，或先逐个「平仓」");
        }
        if (orderRepository.existsByAccountIdAndStatus(account.getId(), STATUS_NEW)) {
            throw new ApiException(
                    ErrorCode.CONFLICT,
                    HttpStatus.CONFLICT,
                    "Account has NEW orders; cancel them first")
                    .withMessageZh("账户有 NEW 状态的订单，请先取消");
        }
        if (force) {
            List<Position> positions =
                    positionRepository.findByAccountIdOrderByInstrumentIdAsc(account.getId());
            for (Position position : positions) {
                auditService.recordPositionForceDelete(account, position);
            }
            auditService.recordAccountForceDelete(
                    account, positions.size(), orderRepository.countByAccountId(account.getId()));
        }
        // 组合：库级 SET NULL 会触发 chk_strategy_books_execution_account
        // （enabled 要求 account 非空）违例导致删除 500，删除前先停用执行
        for (Book book : bookRepository.findByAccountId(account.getId())) {
            book.setExecutionEnabled(false);
            book.setUpdatedAt(Instant.now());
        }
        // 订阅/遗留策略 execution_json 的 PAPER 账户软引用：重置为 OFF，不静默失效、不留悬空引用
        String accountPublicId = account.getPublicId().toString();
        for (Long subscriptionId : subscriptionRepository.findIdsByExecutionAccountPublicId(accountPublicId)) {
            StrategySubscription subscription = subscriptionRepository.findById(subscriptionId).orElse(null);
            if (subscription == null) {
                continue;
            }
            subscription.setExecutionJson(ExecutionConfigFactory.defaultOff());
            subscription.setUpdatedAt(Instant.now());
        }
        for (Long strategyId : strategyRepository.findIdsByLegacyExecutionAccountPublicId(accountPublicId)) {
            Strategy legacyStrategy = strategyRepository.findById(strategyId).orElse(null);
            if (legacyStrategy == null) {
                continue;
            }
            legacyStrategy.setExecutionJson(ExecutionConfigFactory.defaultOff());
            legacyStrategy.setUpdatedAt(Instant.now());
        }
        List<Order> orders = orderRepository.findByAccountIdOrderByCreatedAtDesc(account.getId());
        if (!orders.isEmpty()) {
            List<Long> orderIds = orders.stream().map(Order::getId).toList();
            fillRepository.deleteByOrderIdIn(orderIds);
            orderRepository.deleteByAccountId(account.getId());
        }
        // 实盘账户绑定的交易所连接一并清理（V50，需求 §4.2「绑定的授权一并清除」）：
        // 停用引用该连接的组合执行、复位订阅/遗留策略 execution_json、清订单
        // connection_id、删密文与连接本体（复用连接删除的主体逻辑）
        connectionRepository.findByAccountId(account.getId())
                .ifPresent(exchangeConnectionService::deleteConnection);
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
        List<PositionResponse> positions = positionViewService.enhancedPositions(account);
        return toDetailResponse(account, positions);
    }

    /**
     * 标记 / 取消测试账户（需求 §16.6）：非本人 403；写审计 TEST_ACCOUNT_MARK /
     * TEST_ACCOUNT_UNMARK；返回增强后的账户详情。
     */
    @Transactional
    public AccountDetailResponse markTestAccount(
            AuthUserPrincipal principal, String publicId, boolean testAccount) {
        Account account = requireOwnedAccountStrict(principal, publicId);
        account.setTestAccount(testAccount);
        auditService.record(
                account,
                testAccount
                        ? PaperAudit.ACTION_TEST_ACCOUNT_MARK
                        : PaperAudit.ACTION_TEST_ACCOUNT_UNMARK,
                testAccount ? "标记为测试账户" : "取消测试账户标记");
        List<PositionResponse> positions = positionViewService.enhancedPositions(account);
        return toDetailResponse(account, positions);
    }

    @Transactional
    public OrderResponse createOrder(AuthUserPrincipal principal, CreateOrderRequest request) {
        return doCreateOrder(
                principal, request, null, null, null, null,
                OrderRiskEvaluationRequest.SOURCE_DIRECT, false, null, null, null, null);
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
        return createOrder(principal, request, planStop, planLeverage, planPeriod, false);
    }

    /**
     * 计划执行入口（带自动执行标记，需求 §6.1 第 4 条）：只有 auto-execute（AUTO / AUTO_LIMITED）
     * 链路传 {@code autoExecuted = true}；人工确认执行沿用两参重载，保持 FALSE。
     */
    @Transactional
    public OrderResponse createOrder(
            AuthUserPrincipal principal,
            CreateOrderRequest request,
            BigDecimal planStop,
            Integer planLeverage,
            String planPeriod,
            boolean autoExecuted) {
        return createOrder(principal, request, planStop, planLeverage, planPeriod, null, autoExecuted);
    }

    /**
     * 计划执行入口（带策略归因，V43）：信号计划把 {@code planStrategyId} 落到
     * {@code orders.strategy_id}，供策略额度阶梯统计归因；手动计划传 NULL，直接下单不受影响。
     */
    @Transactional
    public OrderResponse createOrder(
            AuthUserPrincipal principal,
            CreateOrderRequest request,
            BigDecimal planStop,
            Integer planLeverage,
            String planPeriod,
            Long planStrategyId,
            boolean autoExecuted) {
        return createOrder(principal, request, planStop, planLeverage, planPeriod, planStrategyId,
                autoExecuted, null);
    }

    /** 计划执行入口（带资金桶）：预检与下单按桶权益/桶额度评估。 */
    @Transactional
    public OrderResponse createOrder(
            AuthUserPrincipal principal,
            CreateOrderRequest request,
            BigDecimal planStop,
            Integer planLeverage,
            String planPeriod,
            Long planStrategyId,
            boolean autoExecuted,
            Long allocationId) {
        return createOrder(principal, request, planStop, planLeverage, planPeriod, planStrategyId,
                autoExecuted, allocationId, null);
    }

    /**
     * 计划执行入口（带资金桶与交易归属，V66 D3）：订单在首次落库前即带好
     * {@code allocation_id} 与 {@code trade_task_id}，不再由调用方事后补写。
     */
    @Transactional
    public OrderResponse createOrder(
            AuthUserPrincipal principal,
            CreateOrderRequest request,
            BigDecimal planStop,
            Integer planLeverage,
            String planPeriod,
            Long planStrategyId,
            boolean autoExecuted,
            Long allocationId,
            Long tradeTaskId) {
        return createOrder(
                principal, request, planStop, planLeverage, planPeriod, planStrategyId,
                autoExecuted, allocationId, tradeTaskId, null);
    }

    /**
     * 计划执行入口（F-41，带已录制预检）：调用方在取得账户/桶门之前已完成真实执行只读预检，
     * 门内只回放录制事实、不再发起外部 HTTP；非真实执行传 null，行为与原入口一致。
     */
    @Transactional
    public OrderResponse createOrder(
            AuthUserPrincipal principal,
            CreateOrderRequest request,
            BigDecimal planStop,
            Integer planLeverage,
            String planPeriod,
            Long planStrategyId,
            boolean autoExecuted,
            Long allocationId,
            Long tradeTaskId,
            RealExecutionPreflightService.RealExecutionPreflight suppliedPreflight) {
        return doCreateOrder(
                principal, request, planStop, planLeverage, planPeriod, planStrategyId,
                OrderRiskEvaluationRequest.SOURCE_PLAN, autoExecuted, allocationId, tradeTaskId,
                null, suppliedPreflight);
    }

    /**
     * F-41：计划开仓真实执行取门前只读预检入口（不写库、不取门、不锁行）。
     *
     * <p>仅真实执行任务（REAL）需要调用；内部按与 {@link #createRealOrder} 完全一致的订单字段
     * 构造预检 Order（来源 PLAN、MARKET、OPEN）并在 {@link RealExecutionPreflightService} 的
     * 独立 REQUIRES_NEW 事务中录制交易所事实。取得的上下文须在取门后通过带
     * {@code suppliedPreflight} 的 createOrder 入口传入，由 createRealOrder 在门内 replay，
     * 不得再次发起 HTTP。
     */
    public RealExecutionPreflightService.RealExecutionPreflight preflightPlanOrder(
            Long accountId,
            String instrumentId,
            String side,
            String direction,
            BigDecimal quantity,
            BigDecimal price,
            int leverage,
            boolean autoExecuted,
            Long planStrategyId,
            Long allocationId,
            Long tradeTaskId,
            Long connectionId,
            String clientOrderId) {
        Order preflightOrder = buildRealOrder(
                UUID.randomUUID(),
                accountId,
                instrumentId,
                side,
                quantity,
                price,
                ORDER_TYPE_MARKET,
                null,
                autoExecuted,
                planStrategyId,
                OrderRiskEvaluationRequest.SOURCE_PLAN,
                new OrderIntent(direction, EFFECT_OPEN, leverage, true),
                allocationId,
                tradeTaskId,
                connectionId,
                clientOrderId,
                Instant.now());
        return preflightService.preflightOrder(tradeTaskId, preflightOrder);
    }

    /**
     * 人工平仓 / 内部按份额平仓入口（V66 D3）：目标份额行已由调用方解析并校验；
     * {@code targetPositionId} 用于锁定目标行，订单在首次落库前带上该行的资金桶、交易归属与杠杆，
     * 避免同桶存在多笔交易份额时再次按「账户 + 标的 + 方向 + 桶」误选或报多行冲突。
     */
    @Transactional
    public OrderResponse createCloseOrder(
            AuthUserPrincipal principal, CreateOrderRequest request, Long targetPositionId) {
        return doCreateOrder(
                principal, request, null, null, null, null,
                OrderRiskEvaluationRequest.SOURCE_DIRECT, false, null, null, targetPositionId, null);
    }

    /** 内部入口（F-34）：调用方已在同事务取门并预检录制，直接复用预检上下文，不再在门内发起 HTTP。 */
    @Transactional
    OrderResponse createCloseOrderWithPreflight(
            AuthUserPrincipal principal,
            CreateOrderRequest request,
            Long targetPositionId,
            RealExecutionPreflightService.RealExecutionPreflight preflight) {
        return doCreateOrder(
                principal, request, null, null, null, null,
                OrderRiskEvaluationRequest.SOURCE_DIRECT, false, null, null, targetPositionId, preflight);
    }

    /**
     * 解析平仓 / 强制删除的目标份额行（V66 D3）：指定 positionId 时校验归属与匹配关系；
     * 未指定时只在候选唯一时返回，多候选 409 要求显式指定持仓，无候选 404。
     */
    @Transactional(readOnly = true)
    public Position requireCloseTarget(
            Long accountId, String instrumentId, String direction, Long allocationId, Long positionId) {
        Position target = resolveCloseTarget(accountId, instrumentId, direction, allocationId, positionId, false);
        if (target == null) {
            throw new ApiException(
                    ErrorCode.NOT_FOUND,
                    HttpStatus.NOT_FOUND,
                    "Position not found for this account and instrument")
                    .withMessageZh("该账户没有这个标的的持仓");
        }
        return target;
    }

    private OrderResponse doCreateOrder(
            AuthUserPrincipal principal,
            CreateOrderRequest request,
            BigDecimal planStop,
            Integer planLeverage,
            String planPeriod,
            Long planStrategyId,
            String riskSource,
            boolean autoExecuted,
            Long allocationId,
            Long tradeTaskId,
            Long targetPositionId,
            RealExecutionPreflightService.RealExecutionPreflight suppliedPreflight) {
        UUID accountPublicId = parseUuid(request.accountPublicId(), "accountPublicId");
        Account account =
                accountRepository
                        .findByPublicId(accountPublicId)
                        .orElseThrow(
                                () ->
                                        new ApiException(
                                                ErrorCode.NOT_FOUND,
                                                HttpStatus.NOT_FOUND,
                                                "Account not found")
                                                .withMessageZh("账户不存在"));

        if (!account.getUserId().equals(principal.getUserId())) {
            throw new ApiException(
                    ErrorCode.FORBIDDEN, HttpStatus.FORBIDDEN, "Account access denied")
                    .withMessageZh("无权访问该账户");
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
                        "clientOrderId already used")
                        .withMessageZh("clientOrderId 已被使用");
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
                                                "Instrument not found")
                                                .withMessageZh("标的不存在"));

        if (!instrument.getAssetClass().name().equals(account.getAssetClass())) {
            throw new ApiException(
                    ErrorCode.VALIDATION_ERROR,
                    HttpStatus.BAD_REQUEST,
                    "instrument assetClass must match account")
                    .withMessageZh("标的的 assetClass 必须与账户一致");
        }

        String side = parseSide(request.side());
        BigDecimal quantity = parsePositiveDecimal(request.quantity(), "quantity");
        String orderType = parseOrderType(request.orderType());
        // REAL 交易（按 order.tradeTaskId 识别）：订单强制 LIVE + Deepcoin 路由，绕过旧版 LIVE 现货限制；
        // 非 REAL 订单继续走原有校验与落库路径（逐字不变）
        TradeTask hintedTask = resolveHintedTask(tradeTaskId, targetPositionId);
        boolean realOrder = isRealTask(hintedTask);
        String requestedMode = parseMode(request.mode());
        String mode = realOrder ? MODE_LIVE : requestedMode;
        // 需求 §4.3：实盘账户只能下实盘单，模拟交易请用模拟账户（模拟/自有账户行为不变）
        if (MODE_LIVE.equals(account.getMode()) && MODE_PAPER.equals(mode)) {
            throw new ApiException(
                    ErrorCode.VALIDATION_ERROR,
                    HttpStatus.BAD_REQUEST,
                    "LIVE account accepts LIVE orders only")
                    .withMessageZh("实盘账户只能下实盘单；模拟交易请使用模拟账户");
        }
        BigDecimal limitPrice = null;
        BigDecimal price;
        if (ORDER_TYPE_LIMIT.equals(orderType)) {
            if (MODE_LIVE.equals(mode) && !realOrder) {
                throw new ApiException(
                        ErrorCode.VALIDATION_ERROR,
                        HttpStatus.BAD_REQUEST,
                        "LIMIT_LIVE_NOT_ENABLED")
                        .withMessageZh("暂不支持 LIVE 限价单");
            }
            limitPrice = parsePositiveDecimal(request.limitPrice(), "limitPrice");
            price =
                    request.price() == null || request.price().isBlank()
                            ? limitPrice
                            : parsePositiveDecimal(request.price(), "price");
        } else {
            price = parsePositiveDecimal(request.price(), "price");
        }
        // 订单语义（需求 A12）：方向 / 开平 / 杠杆三元组在 Java 层补齐后落库；
        // V66 D3：CLOSE 订单按目标份额行取杠杆（单候选自动定位，多候选 409，不任选一行）
        ResolvedIntent resolved = resolveOrderIntent(
                request, side, account, mode, instrument.getInstrumentId(), allocationId, targetPositionId,
                realOrder);
        OrderIntent intent = resolved.intent();
        Long effectiveAllocationId = allocationId;
        Long effectiveTradeTaskId = tradeTaskId;
        if (EFFECT_CLOSE.equals(intent.positionEffect()) && resolved.closeTarget() != null) {
            effectiveAllocationId = resolved.closeTarget().getAllocationId();
            effectiveTradeTaskId = resolved.closeTarget().getTradeTaskId();
        }
        TradeTask effectiveTask = effectiveTradeTaskId == null
                ? null
                : tradeTaskRepository.findById(effectiveTradeTaskId).orElse(null);
        if (isRealTask(effectiveTask) && !realOrder) {
            // 少数路径（未显式传 tradeTaskId / targetPositionId 的平仓）在解析目标份额后才发现归属 REAL 交易
            realOrder = true;
            mode = MODE_LIVE;
        }
        if (realOrder) {
            // F-34（第 25 轮）：真实单特化路径——先门后读、门后重评、同事务同门落单/意图。
            // 非 REAL 路径保持下面原有逻辑不变。
            return createRealOrder(
                    principal,
                    account.getId(),
                    account.getPublicId(),
                    instrument.getInstrumentId(),
                    side,
                    quantity,
                    price,
                    orderType,
                    limitPrice,
                    autoExecuted,
                    planStrategyId,
                    riskSource,
                    intent,
                    effectiveAllocationId,
                    effectiveTradeTaskId,
                    resolved.closeTarget() == null ? targetPositionId : resolved.closeTarget().getId(),
                    clientOrderId,
                    effectiveTask,
                    suppliedPreflight);
        }
        if (!realOrder) {
            // 熔断 / 冷静期闸门：PAPER 与 LIVE 都要过；开仓被拦时拒绝下单
            String blockReason =
                    orderOpeningGate.blockReason(
                            account.getId(),
                            instrument.getInstrumentId(),
                            side,
                            quantity,
                            intent.positionEffect(),
                            intent.direction());
            if (blockReason != null) {
                // blockReason 由 KillSwitchOrderOpeningGate 产生，内容本身就是中文
                throw new ApiException(
                        ErrorCode.RISK_LIMIT_BREACH, HttpStatus.UNPROCESSABLE_ENTITY, blockReason)
                        .withMessageZh(blockReason);
            }

            // 保证金预检（需求 A12）：只对直接下单且显式带新字段的开仓单做；旧式请求与计划单
            // 沿用引擎拒单流程。所需保证金 = 数量 × 价格 ÷ 杠杆（18 位小数、向下取整，与引擎一致）。
            if (intent.explicit()
                    && EFFECT_OPEN.equals(intent.positionEffect())
                    && !OrderRiskEvaluationRequest.SOURCE_PLAN.equals(riskSource)) {
                requireSufficientMargin(account, quantity, price, intent.leverage());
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
                    riskSource,
                    null,
                    null,
                    allocationId,
                    intent.positionEffect(),
                    intent.direction()));
            if (!evaluation.allowed()) {
                // blockedMessage 已是「检查中文名 + detail」的中文文案（需求 §16.0：不输出英文检查码），加前缀透传
                throw new ApiException(
                        ErrorCode.RISK_LIMIT_BREACH,
                        HttpStatus.UNPROCESSABLE_ENTITY,
                        evaluation.blockedMessage())
                        .withMessageZh("风控校验未通过：" + evaluation.blockedMessage());
            }
        }

        Connection liveConnection = null;
        if (MODE_LIVE.equals(mode) && !realOrder) {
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
        order.setAutoExecuted(autoExecuted);
        // V43：信号计划单的策略归因（手动计划 / 直接下单为 NULL，行为不变）
        order.setStrategyId(planStrategyId);
        // 需求 A12：完整三元组落库（新订单不再留空 positionEffect），来源区分手工 / 计划
        order.setDirection(intent.direction());
        order.setPositionEffect(intent.positionEffect());
        order.setLeverage(intent.leverage());
        order.setOrderSource(
                OrderRiskEvaluationRequest.SOURCE_PLAN.equals(riskSource)
                        ? ORDER_SOURCE_PLAN
                        : ORDER_SOURCE_MANUAL);
        // V66 D3：归属在首次落库前写全（预平 / 只平仓 / 开仓 / 停用并平仓同一口径）
        order.setAllocationId(effectiveAllocationId);
        order.setTradeTaskId(effectiveTradeTaskId);
        if (liveConnection != null) {
            order.setConnectionId(liveConnection.getId());
            order.setVenue(normalizeLiveVenue(liveConnection.getVenue()));
        }
        orderRepository.save(order);
        notifyPublisher.publishOrderCreated(order.getPublicId());
        return toOrderResponse(order, account.getPublicId());
    }

    /**
     * F-34（第 25 轮）：真实订单唯一落库路径。
     *
     * <p>顺序：无锁解析桶键 → 仅预检（录制交易所事实，无门/无行锁）→ 取得全部规范桶门 →
     * flush/clear → 门后重读任务/持仓并核对键未变化 → 固定锁序锁定门禁行（桶行普通读）→
     * 用最新事实 replay 重评 → 通过后同事务同门保存订单与 PENDING 意图。任何失败无副作用。
     */
    private OrderResponse createRealOrder(
            AuthUserPrincipal principal,
            Long accountId,
            UUID accountPublicId,
            String instrumentId,
            String side,
            BigDecimal quantity,
            BigDecimal price,
            String orderType,
            BigDecimal limitPrice,
            boolean autoExecuted,
            Long planStrategyId,
            String riskSource,
            OrderIntent intent,
            Long effectiveAllocationId,
            Long effectiveTradeTaskId,
            Long closeTargetPositionId,
            String clientOrderId,
            TradeTask initialTask,
            RealExecutionPreflightService.RealExecutionPreflight suppliedPreflight) {
        if (effectiveTradeTaskId == null) {
            throw realAdmissionFailure("TASK_CHANGED", "真实执行订单缺少交易归属");
        }
        long taskId = effectiveTradeTaskId;

        // 1) 门前仅解析参数/归属与规范桶键（无业务行锁、无写）。
        List<ExecutionBucketGate.BucketKey> gateKeys;
        try {
            ExecutionBucketKeyResolver.TaskScope taskScope = bucketKeyResolver.findTaskScope(taskId)
                    .orElseThrow(() -> new ExecutionBucketKeyResolver.KeyResolutionException(
                            "TASK_CHANGED", "交易不存在或已删除"));
            gateKeys = bucketKeyResolver.resolveKeys(
                    taskScope,
                    explicitAllocationIds(effectiveAllocationId, taskScope.allocationId()),
                    "BUCKET_BUDGET_EXCEEDED",
                    null);
        } catch (ExecutionBucketKeyResolver.KeyResolutionException ex) {
            throw realAdmissionFailure(ex.code(), ex.messageZh());
        }

        // 2) 外部交易所只读评估放到独立 REQUIRES_NEW 预检事务，录制 venue facts；成功不作为最终放行依据。
        RealExecutionPreflightService.RealExecutionPreflight preflight = suppliedPreflight;
        if (preflight == null) {
            Order preflightOrder = buildRealOrder(
                    UUID.randomUUID(),
                    accountId,
                    instrumentId,
                    side,
                    quantity,
                    price,
                    orderType,
                    limitPrice,
                    autoExecuted,
                    planStrategyId,
                    riskSource,
                    intent,
                    effectiveAllocationId,
                    taskId,
                    initialTask == null ? null : initialTask.getExecutionConnectionId(),
                    clientOrderId,
                    Instant.now());
            preflight = preflightService.preflightOrder(taskId, preflightOrder);
        }
        if (preflight == null || preflight.result() == null) {
            throw realAdmissionFailure("UNKNOWN", "真实执行准入预检失败");
        }
        if (!preflight.result().allowed()) {
            AdmissionCheck failed = preflight.result().firstFailedCheck();
            throw realAdmissionFailure(
                    failed == null ? "UNKNOWN" : failed.code(),
                    failed == null ? "真实执行准入未通过" : failed.messageZh());
        }

        // 3) 先门：必须在保存订单 / 锁任何业务行之前取得全部门键（全序去重）。
        bucketGate.lockAll(gateKeys);
        // 4) flush 保留调用方外层未提交修改，再 clear 丢弃门前一级缓存/旧实体。
        entityManager.flush();
        entityManager.clear();

        // 4.5) R30 F-66/F-67：真实平仓单创建与覆盖置位判定放在同一把任务行级锁内串行化
        // （锁序：桶门 → trade_tasks 行锁 → 业务行，与 disable / 保护动作执行器一致），
        // 使后到事务能读到先到事务已提交的在途平仓单。
        if (EFFECT_CLOSE.equals(intent.positionEffect())) {
            TradeTask lockTarget = tradeTaskRepository.findById(taskId).orElse(null);
            if (lockTarget == null) {
                throw realAdmissionFailure("TASK_CHANGED", "交易不存在或已删除");
            }
            try {
                tradeTaskLock.lock(lockTarget);
            } catch (EntityNotFoundException ex) {
                throw realAdmissionFailure("TASK_CHANGED", "交易不存在或已删除");
            }
        }

        // 5) 门后重新解析桶键与平仓目标归属，核对未变成未持门的键。
        ExecutionBucketKeyResolver.TaskScope freshTaskScope;
        try {
            freshTaskScope = bucketKeyResolver.findTaskScope(taskId)
                    .orElseThrow(() -> new ExecutionBucketKeyResolver.KeyResolutionException(
                            "TASK_CHANGED", "交易不存在或已删除"));
        } catch (ExecutionBucketKeyResolver.KeyResolutionException ex) {
            throw realAdmissionFailure(ex.code(), ex.messageZh());
        }
        Long freshOrderAllocationId = effectiveAllocationId;
        if (EFFECT_CLOSE.equals(intent.positionEffect()) && closeTargetPositionId != null) {
            Position target = positionRepository.findById(closeTargetPositionId).orElse(null);
            if (target == null
                    || !Objects.equals(accountId, target.getAccountId())
                    || target.getQuantity() == null
                    || target.getQuantity().signum() <= 0) {
                throw realAdmissionFailure("POSITION_NOT_OWNED", "平仓目标持仓不存在或已变化");
            }
            String targetDirection = target.getDirection() == null || target.getDirection().isBlank()
                    ? DIRECTION_LONG
                    : target.getDirection().trim().toUpperCase(Locale.ROOT);
            if (!intent.direction().equals(targetDirection)) {
                throw realAdmissionFailure("POSITION_NOT_OWNED", "平仓目标持仓方向已变化");
            }
            if (!Objects.equals(taskId, target.getTradeTaskId())) {
                throw realAdmissionFailure("TASK_CHANGED", "平仓目标交易归属在等待期间发生变化");
            }
            freshOrderAllocationId = target.getAllocationId();
        }
        List<ExecutionBucketGate.BucketKey> freshKeys;
        try {
            freshKeys = bucketKeyResolver.resolveKeys(
                    freshTaskScope,
                    explicitAllocationIds(freshOrderAllocationId, freshTaskScope.allocationId()),
                    "BUCKET_BUDGET_EXCEEDED",
                    null);
        } catch (ExecutionBucketKeyResolver.KeyResolutionException ex) {
            throw realAdmissionFailure(ex.code(), ex.messageZh());
        }
        if (!new TreeSet<>(gateKeys).containsAll(freshKeys)) {
            throw realAdmissionFailure("BUCKET_BUDGET_EXCEEDED", "资金桶归属在等待期间发生变化");
        }

        // 门后再次检查 clientOrderId 幂等（另一同 clientOrderId 请求可能先提交）。
        var existingAfterGate = orderRepository.findByClientOrderId(clientOrderId);
        if (existingAfterGate.isPresent()) {
            Order order = existingAfterGate.get();
            if (!order.getAccountId().equals(accountId)) {
                throw new ApiException(
                        ErrorCode.CONFLICT,
                        HttpStatus.CONFLICT,
                        "clientOrderId already used")
                        .withMessageZh("clientOrderId 已被使用");
            }
            return toOrderResponse(order, accountPublicId);
        }

        // 6) 固定锁序装载门禁行（task FOR SHARE → executionModeLock → 候选意图 FOR UPDATE → ...）。
        String mappedInstId = RealExecutionAdmissionService.INSTRUMENT_MAP.get(instrumentId);
        RealExecutionLockedInputsLoader.LoadedInputs loaded;
        try {
            RealExecutionLockedInputsLoader.IntentLockResult lock =
                    lockedInputsLoader.lockIntentRows(new RealExecutionLockedInputsLoader.LoadSpec(
                            RealExecutionLockedInputsLoader.Mode.PAPER_NEW,
                            taskId,
                            null,
                            null,
                            freshOrderAllocationId,
                            mappedInstId,
                            new LinkedHashSet<>(lockedInputsLoader.pendingOrderIntentIds(
                                    preflight.context(), mappedInstId)),
                            "BUCKET_BUDGET_EXCEEDED"));
            lockedInputsLoader.verifyOccupancyUnchanged(lock);
            lockedInputsLoader.verifyBucketIntentIdsUnchanged(lock, lock.bucketHintRow());
            loaded = lockedInputsLoader.loadRemainingRows(lock, "BUCKET_BUDGET_EXCEEDED");
            lockedInputsLoader.verifyBucketIntentIdsUnchanged(lock, loaded.lockedBucketRow());
        } catch (RealExecutionLockedInputsLoader.AdmissionLoadException ex) {
            throw realAdmissionFailure(ex.code(), ex.messageZh());
        }

        // 7) 用门后最新 DB 实体 + 预检录制的交易所事实做最终重评（无 HTTP、无旧 snapshot）。
        Order order = buildRealOrder(
                UUID.randomUUID(),
                accountId,
                instrumentId,
                side,
                quantity,
                price,
                orderType,
                limitPrice,
                autoExecuted,
                planStrategyId,
                riskSource,
                intent,
                freshOrderAllocationId,
                taskId,
                loaded.task().getExecutionConnectionId(),
                clientOrderId,
                Instant.now());
        AdmissionRequest admissionRequest =
                realExecutionAdmissionService.orderRequest(order, loaded.task());
        AdmissionEvalContext replayContext = preflight.context().replayWith(loaded.lockedInputs());
        AdmissionResult admissionResult = realExecutionAdmissionService.evaluate(
                admissionRequest, replayContext);
        if (!admissionResult.allowed()) {
            AdmissionCheck failed = admissionResult.firstFailedCheck();
            throw realAdmissionFailure(
                    failed == null ? "UNKNOWN" : failed.code(),
                    failed == null ? "真实执行准入未通过" : failed.messageZh());
        }

        // 8) 最终通过：订单与 PENDING 意图同事务同门落库，门持有到 commit。
        Order saved = orderRepository.saveAndFlush(order);
        createRealSubmitIntent(saved, loaded.task(), admissionResult);
        if (EFFECT_CLOSE.equals(intent.positionEffect())) {
            // R30 F-66：/orders 直接 CLOSE 全平也走统一置位判定（订单与意图已落库）。
            closeSupport.markProtectionCancelRequestedIfCovered(
                    taskId, instrumentId, intent.direction());
        }
        notifyPublisher.publishOrderCreated(saved.getPublicId());
        return toOrderResponse(saved, accountPublicId);
    }

    private Order buildRealOrder(
            UUID publicId,
            Long accountId,
            String instrumentId,
            String side,
            BigDecimal quantity,
            BigDecimal price,
            String orderType,
            BigDecimal limitPrice,
            boolean autoExecuted,
            Long planStrategyId,
            String riskSource,
            OrderIntent intent,
            Long allocationId,
            Long taskId,
            Long connectionId,
            String clientOrderId,
            Instant now) {
        Order order = new Order(
                publicId,
                accountId,
                instrumentId,
                side,
                quantity,
                price,
                STATUS_NEW,
                MODE_LIVE,
                clientOrderId,
                now,
                now);
        order.setOrderType(orderType);
        order.setLimitPrice(limitPrice);
        order.setAutoExecuted(autoExecuted);
        order.setStrategyId(planStrategyId);
        order.setDirection(intent.direction());
        order.setPositionEffect(intent.positionEffect());
        order.setLeverage(intent.leverage());
        order.setOrderSource(
                OrderRiskEvaluationRequest.SOURCE_PLAN.equals(riskSource)
                        ? ORDER_SOURCE_PLAN
                        : ORDER_SOURCE_MANUAL);
        order.setAllocationId(allocationId);
        order.setTradeTaskId(taskId);
        order.setConnectionId(connectionId);
        order.setVenue("DEEPCOIN");
        return order;
    }

    private static ApiException realAdmissionFailure(String code, String messageZh) {
        return new ApiException(
                        ErrorCode.VALIDATION_ERROR,
                        HttpStatus.UNPROCESSABLE_ENTITY,
                        "REAL_ADMISSION_FAILED: " + code)
                .withMessageZh(messageZh == null || messageZh.isBlank() ? "真实执行准入未通过" : messageZh);
    }

    private static List<Long> explicitAllocationIds(Long... ids) {
        List<Long> result = new ArrayList<>();
        if (ids != null) {
            for (Long id : ids) {
                if (id != null) {
                    result.add(id);
                }
            }
        }
        return result;
    }

    private TradeTask resolveHintedTask(Long tradeTaskId, Long targetPositionId) {
        Long taskId = tradeTaskId;
        if (taskId == null && targetPositionId != null) {
            Position target = positionRepository.findById(targetPositionId).orElse(null);
            taskId = target == null ? null : target.getTradeTaskId();
        }
        return taskId == null ? null : tradeTaskRepository.findById(taskId).orElse(null);
    }

    private static boolean isRealTask(TradeTask task) {
        return task != null && TradeTask.EXECUTION_CHANNEL_REAL.equals(task.getExecutionChannel());
    }

    private void createRealSubmitIntent(Order order, TradeTask task, AdmissionResult admissionResult) {
        if (task == null || admissionResult == null || admissionResult.snapshot() == null) {
            throw new IllegalStateException("REAL order missing task or admission snapshot");
        }
        if (orderSubmitIntentRepository.findByOrderId(order.getId()).isPresent()) {
            return;
        }
        // F-34（第 25 轮）：调用方已在保存订单前取得规范桶串行门并基于门后权威状态重评；
        // 订单与意图同事务同门落库，门持有到 commit；不再在意图前用桶行 FOR UPDATE 补锁。
        AdmissionSnapshot snapshot = admissionResult.snapshot();
        BigDecimal contracts = new BigDecimal(snapshot.contracts());
        BigDecimal contractValue = new BigDecimal(snapshot.ctVal());
        BigDecimal refPrice = new BigDecimal(snapshot.refPrice());
        BigDecimal estMargin = new BigDecimal(snapshot.initialMargin());
        String direction = order.getDirection() == null
                ? DIRECTION_LONG
                : order.getDirection().trim().toUpperCase(Locale.ROOT);
        String effect = order.getPositionEffect() == null
                ? EFFECT_OPEN
                : order.getPositionEffect().trim().toUpperCase(Locale.ROOT);
        String orderType = order.getOrderType() == null
                ? ORDER_TYPE_MARKET
                : order.getOrderType().trim().toUpperCase(Locale.ROOT);
        String clientOrderId = "TP" + padBase36(System.currentTimeMillis()) + padBase36(order.getId());
        OrderSubmitIntent intent = new OrderSubmitIntent(
                order.getId(),
                clientOrderId,
                order.getAccountId(),
                task.getId(),
                order.getAllocationId(),
                task.getExecutionConnectionId(),
                "DEEPCOIN",
                snapshot.instId(),
                order.getInstrumentId(),
                direction,
                effect,
                orderType,
                order.getLeverage() == null ? 1 : order.getLeverage(),
                contracts,
                contractValue,
                order.getQuantity(),
                ORDER_TYPE_LIMIT.equals(orderType) ? order.getLimitPrice() : null,
                admissionResult.specJson());
        intent.setRefPrice(refPrice);
        intent.setEstMargin(estMargin);
        orderSubmitIntentRepository.save(intent);
    }

    private static String padBase36(long value) {
        String encoded = Long.toString(value, 36).toUpperCase(Locale.ROOT);
        if (encoded.length() >= 9) {
            return encoded;
        }
        return "0".repeat(9 - encoded.length()) + encoded;
    }

    @Transactional(readOnly = true)
    public OrderListResponse listOrders(AuthUserPrincipal principal, String accountPublicId) {
        if (accountPublicId == null || accountPublicId.isBlank()) {
            throw new ApiException(
                    ErrorCode.VALIDATION_ERROR,
                    HttpStatus.BAD_REQUEST,
                    "accountPublicId is required")
                    .withMessageZh("必须提供 accountPublicId");
        }
        Account account = requireOwnedAccount(principal, accountPublicId);
        List<OrderResponse> items =
                orderRepository.findByAccountIdOrderByCreatedAtDesc(account.getId()).stream()
                        .map(o -> toOrderResponse(o, account.getPublicId()))
                        .toList();
        return new OrderListResponse(items);
    }

    /**
     * 订单 → 响应视图的公开转换（交易管理明细页复用，需求 §5.8）：策略 / 连接的
     * publicId 反查与私有 {@link #toOrderResponse} 同口径。
     */
    public OrderResponse orderResponseOf(Order order, UUID accountPublicId) {
        return toOrderResponse(order, accountPublicId);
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
     * FIFO 配对按「标的 + 方向」进行：多头 BUY 入队、SELL 依序平仓；空头相反，SELL 入队、BUY 依序平仓。
     * 每笔产生实际平仓的成交计一笔 closed trade，该笔已实现盈亏为正记一次胜。
     * 配对与盈亏口径统一收敛到 {@link ClosedTradeCalculator}（三项限额共用）。
     */
    static AccountStatsResponse computeStats(List<Order> filledOrdersAsc, UUID accountPublicId) {
        List<ClosedTradeCalculator.ClosedTrade> trades = ClosedTradeCalculator.calculate(filledOrdersAsc);
        int closedTrades = trades.size();
        int winCount = (int) trades.stream().filter(t -> t.pnl().signum() > 0).count();
        BigDecimal realizedPnl = trades.stream()
                .map(ClosedTradeCalculator.ClosedTrade::pnl)
                .reduce(BigDecimal.ZERO, BigDecimal::add);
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

    /**
     * 取消订单（F-43）：真实执行域先按订单/意图/任务的规范键取统一门（账户门 + 桶门），门后
     * 重读订单/意图/账户/归属并核对；意图必须仍为 PENDING 才允许经条件 CAS 本地撤销
     * （PENDING → CANCELED），订单经 NEW → CANCELLED 条件 CAS，任一失败整体回滚。模拟/非真实域
     * 订单不取门，直接条件 CAS，保证不覆盖并发推进的其它状态。门内不发起任何外部 HTTP。
     */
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
                                                "Order not found")
                                                .withMessageZh("订单不存在"));
        Account account =
                accountRepository
                        .findById(order.getAccountId())
                        .orElseThrow(
                                () ->
                                        new ApiException(
                                                ErrorCode.NOT_FOUND,
                                                HttpStatus.NOT_FOUND,
                                                "Account not found")
                                                .withMessageZh("账户不存在"));
        if (!account.getUserId().equals(principal.getUserId())) {
            throw orderAccessDenied();
        }

        Order initialOrder = order;
        Account initialAccount = account;
        OrderSubmitIntent initialIntent =
                orderSubmitIntentRepository.findByOrderId(initialOrder.getId()).orElse(null);
        boolean realDomain = initialIntent != null
                || (initialOrder.getTradeTaskId() != null
                        && !MODE_PAPER.equalsIgnoreCase(initialOrder.getMode()));
        if (!realDomain) {
            return cancelNonRealOrder(principal, initialOrder, orderPublicId);
        }

        // 1) 门前无锁解析订单/意图/交易的规范桶键。
        Long taskId = initialIntent != null && initialIntent.getTradeTaskId() != null
                ? initialIntent.getTradeTaskId()
                : initialOrder.getTradeTaskId();
        if (taskId == null) {
            throw cancelConflict("ORDER_BUCKET_CHANGED", "真实执行订单缺少交易归属，无法取消");
        }
        List<ExecutionBucketGate.BucketKey> gateKeys;
        try {
            ExecutionBucketKeyResolver.TaskScope taskScope = bucketKeyResolver.findTaskScope(taskId)
                    .orElseThrow(() -> new ExecutionBucketKeyResolver.KeyResolutionException(
                            "ORDER_BUCKET_CHANGED", "交易不存在或已删除"));
            if (!Objects.equals(initialOrder.getAccountId(), taskScope.accountId())) {
                throw new ExecutionBucketKeyResolver.KeyResolutionException(
                        "ORDER_BUCKET_CHANGED", "订单账户与交易归属不一致");
            }
            if (initialIntent != null
                    && !Objects.equals(initialIntent.getAccountId(), initialAccount.getId())) {
                throw new ExecutionBucketKeyResolver.KeyResolutionException(
                        "ORDER_BUCKET_CHANGED", "订单执行意图账户与订单不一致");
            }
            gateKeys = bucketKeyResolver.resolveKeys(
                    taskScope,
                    explicitAllocationIds(
                            initialOrder.getAllocationId(),
                            initialIntent == null ? null : initialIntent.getAllocationId(),
                            taskScope.allocationId()),
                    "ORDER_BUCKET_CHANGED",
                    "订单资金桶归属在等待期间发生变化，请重试");
        } catch (ExecutionBucketKeyResolver.KeyResolutionException ex) {
            throw cancelConflict(ex.code(), ex.messageZh());
        }

        // 2) 统一门（隐式先取账户门）→ flush/clear → 门后重读全部权威状态。
        bucketGate.lockAll(gateKeys);
        entityManager.flush();
        entityManager.clear();

        Order freshOrder = orderRepository.findByPublicId(orderPublicId)
                .orElseThrow(() -> cancelConflict("ORDER_CHANGED", "订单在等待期间已不存在，请重试"));
        if (!Objects.equals(initialOrder.getAccountId(), freshOrder.getAccountId())
                || !Objects.equals(initialOrder.getTradeTaskId(), freshOrder.getTradeTaskId())
                || !Objects.equals(initialOrder.getStrategyId(), freshOrder.getStrategyId())
                || !Objects.equals(initialOrder.getAllocationId(), freshOrder.getAllocationId())) {
            throw cancelConflict("ORDER_CHANGED", "订单归属在等待期间发生变化，请重试");
        }
        Account freshAccount = accountRepository.findById(freshOrder.getAccountId())
                .orElseThrow(
                        () ->
                                new ApiException(
                                        ErrorCode.NOT_FOUND,
                                        HttpStatus.NOT_FOUND,
                                        "Account not found")
                                        .withMessageZh("账户不存在"));
        if (!freshAccount.getUserId().equals(principal.getUserId())) {
            throw orderAccessDenied();
        }
        OrderSubmitIntent freshIntent =
                orderSubmitIntentRepository.findByOrderId(freshOrder.getId()).orElse(null);
        if ((initialIntent == null) != (freshIntent == null)) {
            throw cancelConflict("ORDER_CHANGED", "订单执行意图在等待期间发生变化，请重试");
        }
        if (initialIntent != null
                && (!Objects.equals(initialIntent.getId(), freshIntent.getId())
                        || !Objects.equals(initialIntent.getAccountId(), freshIntent.getAccountId())
                        || !Objects.equals(initialIntent.getTradeTaskId(), freshIntent.getTradeTaskId())
                        || !Objects.equals(initialIntent.getAllocationId(), freshIntent.getAllocationId()))) {
            throw cancelConflict("ORDER_CHANGED", "订单执行意图在等待期间发生变化，请重试");
        }
        Long freshTaskId = freshIntent != null && freshIntent.getTradeTaskId() != null
                ? freshIntent.getTradeTaskId()
                : freshOrder.getTradeTaskId();
        if (!Objects.equals(taskId, freshTaskId)) {
            throw cancelConflict("ORDER_CHANGED", "订单交易归属在等待期间发生变化，请重试");
        }
        List<ExecutionBucketGate.BucketKey> freshKeys;
        try {
            ExecutionBucketKeyResolver.TaskScope freshTaskScope = bucketKeyResolver.findTaskScope(taskId)
                    .orElseThrow(() -> new ExecutionBucketKeyResolver.KeyResolutionException(
                            "ORDER_BUCKET_CHANGED", "交易不存在或已删除"));
            if (!Objects.equals(freshOrder.getAccountId(), freshTaskScope.accountId())) {
                throw new ExecutionBucketKeyResolver.KeyResolutionException(
                        "ORDER_BUCKET_CHANGED", "订单账户与交易归属不一致");
            }
            freshKeys = bucketKeyResolver.resolveKeys(
                    freshTaskScope,
                    explicitAllocationIds(
                            freshOrder.getAllocationId(),
                            freshIntent == null ? null : freshIntent.getAllocationId(),
                            freshTaskScope.allocationId()),
                    "ORDER_BUCKET_CHANGED",
                    "订单资金桶归属在等待期间发生变化，请重试");
        } catch (ExecutionBucketKeyResolver.KeyResolutionException ex) {
            throw cancelConflict(ex.code(), ex.messageZh());
        }
        if (!new TreeSet<>(gateKeys).containsAll(freshKeys)) {
            throw cancelConflict("ORDER_BUCKET_CHANGED", "订单资金桶归属在等待期间发生变化，请重试");
        }

        // 3) 门后权威状态决策：订单必须仍 NEW；有意图时必须仍 PENDING。
        if (!STATUS_NEW.equals(freshOrder.getStatus())) {
            throw onlyNewOrderCancellable();
        }
        Instant now = Instant.now();
        if (freshIntent != null) {
            if (!OrderSubmitIntent.STATE_PENDING.equals(freshIntent.getState())) {
                throw cancelConflict(
                        "INTENT_NOT_CANCELLABLE",
                        "只有 PENDING 状态的真实执行意图可以取消，当前 " + freshIntent.getState());
            }
            if (orderSubmitIntentRepository.cancelPendingIntent(
                    freshIntent.getId(), now, "USER_CANCELLED") != 1) {
                throw cancelConflict("INTENT_NOT_CANCELLABLE", "真实执行意图状态已变化，无法取消");
            }
        }
        if (orderRepository.cancelNewOrder(freshOrder.getId(), now) != 1) {
            throw onlyNewOrderCancellable();
        }

        // 4) clear/重读后以数据库最新值返回响应。
        entityManager.flush();
        entityManager.clear();
        Order cancelledOrder = orderRepository.findByPublicId(orderPublicId)
                .orElseThrow(() -> cancelConflict("ORDER_CHANGED", "订单在等待期间已不存在，请重试"));
        Account cancelledAccount = accountRepository.findById(cancelledOrder.getAccountId())
                .orElseThrow(
                        () ->
                                new ApiException(
                                        ErrorCode.NOT_FOUND,
                                        HttpStatus.NOT_FOUND,
                                        "Account not found")
                                        .withMessageZh("账户不存在"));
        if (!cancelledAccount.getUserId().equals(principal.getUserId())) {
            throw orderAccessDenied();
        }
        return toOrderResponse(cancelledOrder, cancelledAccount.getPublicId());
    }

    /** 模拟 / 非真实域订单取消：不取门，仅条件 CAS 防脏写覆盖。 */
    private OrderResponse cancelNonRealOrder(
            AuthUserPrincipal principal, Order order, UUID orderPublicId) {
        Instant now = Instant.now();
        if (orderRepository.cancelNewOrder(order.getId(), now) != 1) {
            throw onlyNewOrderCancellable();
        }
        entityManager.flush();
        entityManager.clear();
        Order freshOrder = orderRepository.findByPublicId(orderPublicId)
                .orElseThrow(
                        () ->
                                new ApiException(
                                        ErrorCode.NOT_FOUND,
                                        HttpStatus.NOT_FOUND,
                                        "Order not found")
                                        .withMessageZh("订单不存在"));
        Account freshAccount = accountRepository.findById(freshOrder.getAccountId())
                .orElseThrow(
                        () ->
                                new ApiException(
                                        ErrorCode.NOT_FOUND,
                                        HttpStatus.NOT_FOUND,
                                        "Account not found")
                                        .withMessageZh("账户不存在"));
        if (!freshAccount.getUserId().equals(principal.getUserId())) {
            throw orderAccessDenied();
        }
        return toOrderResponse(freshOrder, freshAccount.getPublicId());
    }

    private static ApiException onlyNewOrderCancellable() {
        return new ApiException(
                ErrorCode.CONFLICT,
                HttpStatus.CONFLICT,
                "Only NEW orders can be cancelled")
                .withMessageZh("只有 NEW 状态的订单可以取消");
    }

    private static ApiException orderAccessDenied() {
        return new ApiException(
                ErrorCode.FORBIDDEN, HttpStatus.FORBIDDEN, "Order access denied")
                .withMessageZh("无权访问该订单");
    }

    private static ApiException cancelConflict(String code, String messageZh) {
        return new ApiException(ErrorCode.CONFLICT, HttpStatus.CONFLICT, code)
                .withMessageZh(messageZh);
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
                                        "Account not found")
                                        .withMessageZh("账户不存在"));
    }

    /** 新增接口用：账户不存在 404；非本人 403「无权访问该账户」（与下单同口径）。 */
    private Account requireOwnedAccountStrict(AuthUserPrincipal principal, String publicId) {
        UUID id = parseUuid(publicId, "publicId");
        Account account =
                accountRepository
                        .findByPublicId(id)
                        .orElseThrow(
                                () ->
                                        new ApiException(
                                                ErrorCode.NOT_FOUND,
                                                HttpStatus.NOT_FOUND,
                                                "Account not found")
                                                .withMessageZh("账户不存在"));
        if (!account.getUserId().equals(principal.getUserId())) {
            throw new ApiException(
                    ErrorCode.FORBIDDEN, HttpStatus.FORBIDDEN, "Account access denied")
                    .withMessageZh("无权访问该账户");
        }
        return account;
    }

    private AccountSummaryResponse toSummaryResponse(Account account) {
        Connection boundConnection = AccountAuthStatus.isLiveCrypto(account)
                ? connectionRepository.findByAccountId(account.getId()).orElse(null)
                : null;
        BigDecimal equity = valuationService.equityOf(account);
        BigDecimal allocated = allocationRepository.sumAllocatedByAccount(account.getId());
        BigDecimal available = account.getCash()
                .subtract(allocated == null ? BigDecimal.ZERO : allocated)
                .max(BigDecimal.ZERO);
        return new AccountSummaryResponse(
                account.getPublicId(),
                account.getName() == null ? "" : account.getName(),
                account.getMode(),
                account.getAssetClass(),
                account.getCurrency(),
                decimalString(account.getCash()),
                account.isTestAccount(),
                account.getCreatedAt(),
                account.getCategory(),
                account.getStatus(),
                account.getVenue(),
                account.getBalanceSource(),
                account.getNotes(),
                account.getFrozenAt(),
                account.getFrozenReason(),
                AccountAuthStatus.statusOf(account, boundConnection),
                boundConnection == null ? null : boundConnection.getLastVerifiedAt(),
                boundConnection == null ? null : boundConnection.getLastError(),
                account.getUpdatedAt(),
                decimalString(equity),
                decimalString(available),
                decimalString(account.getFeeRate()));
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
                        "maxOrdersPerMinute must be 1..1000")
                        .withMessageZh("maxOrdersPerMinute 必须在 1..1000 之间");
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
                    "RISK_MAX_ORDER_VALUE")
                    .withMessageZh("超出单笔下单金额限额");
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
                    "RISK_MAX_ORDERS_PER_MINUTE")
                    .withMessageZh("超出每分钟下单笔数限额");
        }
        if (rule.getMaxPositionValuePerInstrument() != null && SIDE_BUY.equals(side)) {
            // LIVE 仅现货多头：按默认桶的多头持仓合计换算（共享桶下可能有多行，不取单条）
            BigDecimal posQty =
                    positionRepository
                            .findAllByAccountIdAndInstrumentIdAndAllocationIdIsNullAndDirection(
                                    account.getId(), instrumentId, DIRECTION_LONG)
                            .stream()
                            .map(Position::getQuantity)
                            .filter(Objects::nonNull)
                            .reduce(BigDecimal.ZERO, BigDecimal::add);
            BigDecimal projected = posQty.add(quantity).multiply(price).abs();
            if (projected.compareTo(rule.getMaxPositionValuePerInstrument()) > 0) {
                throw new ApiException(
                        ErrorCode.VALIDATION_ERROR,
                        HttpStatus.BAD_REQUEST,
                        "RISK_MAX_POSITION_VALUE_PER_INSTRUMENT")
                        .withMessageZh("超出单个标的的持仓金额限额");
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
                        "RISK_MAX_TOTAL_POSITION_VALUE")
                        .withMessageZh("超出总持仓金额限额");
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
        Connection boundConnection = AccountAuthStatus.isLiveCrypto(account)
                ? connectionRepository.findByAccountId(account.getId()).orElse(null)
                : null;
        return new AccountDetailResponse(
                account.getPublicId(),
                account.getName() == null ? "" : account.getName(),
                account.getMode(),
                account.getAssetClass(),
                account.getCurrency(),
                decimalString(account.getCash()),
                account.isTestAccount(),
                positions,
                account.getCreatedAt(),
                toRiskResponse(rule),
                account.getCategory(),
                account.getStatus(),
                account.getVenue(),
                account.getBalanceSource(),
                account.getNotes(),
                account.getFrozenAt(),
                account.getFrozenReason(),
                AccountAuthStatus.statusOf(account, boundConnection),
                boundConnection == null ? null : boundConnection.getLastVerifiedAt(),
                boundConnection == null ? null : boundConnection.getLastError(),
                account.getUpdatedAt(),
                decimalString(account.getFeeRate()),
                // 需求 A12：前端只在 marginTrading = true 时显示方向与杠杆控件
                MODE_PAPER.equals(account.getMode())
                        && AssetClass.CRYPTO.name().equals(account.getAssetClass()));
    }

    private static RiskRuleResponse toRiskResponse(RiskRule rule) {
        return new RiskRuleResponse(
                decimalString(rule.getMaxOrderValue()),
                decimalString(rule.getMaxPositionValuePerInstrument()),
                decimalString(rule.getMaxTotalPositionValue()),
                rule.getMaxOrdersPerMinute() == null ? 10 : rule.getMaxOrdersPerMinute());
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
                order.isAutoExecuted(),
                order.getClientOrderId(),
                order.getRejectReason(),
                strategyPublicId,
                order.getCreatedAt(),
                order.getUpdatedAt(),
                order.getVenueOrderId(),
                connectionPublicId,
                null,
                order.getDirection() == null ? DIRECTION_LONG : order.getDirection(),
                order.getPositionEffect(),
                order.getLeverage() == null ? 1 : order.getLeverage(),
                decimalString(order.getMargin()),
                order.getOrderSource() == null ? ORDER_SOURCE_MANUAL : order.getOrderSource());
    }

    /** LIVE broker is spot MARKET only (BINANCE:SPOT:… / OKX:SPOT:…). */
    static void requireLiveSpotInstrument(String instrumentId) {
        if (instrumentId == null || instrumentId.isBlank()) {
            throw new ApiException(
                    ErrorCode.VALIDATION_ERROR,
                    HttpStatus.BAD_REQUEST,
                    "LIVE_SPOT_ONLY")
                    .withMessageZh("LIVE 下单仅支持现货标的");
        }
        String[] parts = instrumentId.trim().split(":");
        if (parts.length != 3 || !"SPOT".equalsIgnoreCase(parts[1])) {
            throw new ApiException(
                    ErrorCode.VALIDATION_ERROR,
                    HttpStatus.BAD_REQUEST,
                    "LIVE_SPOT_ONLY: instrument must be VENUE:SPOT:SYMBOL")
                    .withMessageZh("LIVE 下单仅支持现货：标的必须是 VENUE:SPOT:SYMBOL 格式");
        }
    }

    private Connection requireLiveConnection(
            AuthUserPrincipal principal, Account account, String connectionPublicIdRaw) {
        if (!AssetClass.CRYPTO.name().equals(account.getAssetClass())) {
            throw new ApiException(
                    ErrorCode.VALIDATION_ERROR,
                    HttpStatus.BAD_REQUEST,
                    "LIVE orders require a CRYPTO account")
                    .withMessageZh("LIVE 下单需要 CRYPTO 账户");
        }
        if (connectionPublicIdRaw == null || connectionPublicIdRaw.isBlank()) {
            throw new ApiException(
                    ErrorCode.VALIDATION_ERROR,
                    HttpStatus.BAD_REQUEST,
                    "connectionPublicId is required for LIVE mode")
                    .withMessageZh("LIVE 下单环境必须提供 connectionPublicId");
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
                                                "Exchange connection not found")
                                                .withMessageZh("交易所连接不存在"));
        if (!connection.getUserId().equals(principal.getUserId())) {
            throw new ApiException(
                    ErrorCode.FORBIDDEN,
                    HttpStatus.FORBIDDEN,
                    "Exchange connection access denied")
                    .withMessageZh("无权访问该交易所连接");
        }
        if (!CONNECTION_ACTIVE.equalsIgnoreCase(connection.getStatus())) {
            throw new ApiException(
                    ErrorCode.VALIDATION_ERROR,
                    HttpStatus.BAD_REQUEST,
                    "Exchange connection must be ACTIVE")
                    .withMessageZh("交易所连接必须为 ACTIVE");
        }
        if (!isLiveCryptoVenue(connection.getVenue())) {
            throw new ApiException(
                    ErrorCode.VALIDATION_ERROR,
                    HttpStatus.BAD_REQUEST,
                    "LIVE currently supports BINANCE or OKX")
                    .withMessageZh("LIVE 目前仅支持 BINANCE 或 OKX");
        }
        String network = connection.getNetwork() == null ? "" : connection.getNetwork().toUpperCase(Locale.ROOT);
        if (NETWORK_MAINNET.equals(network) && !allowMainnet) {
            throw new ApiException(
                    ErrorCode.VALIDATION_ERROR,
                    HttpStatus.BAD_REQUEST,
                    "MAINNET is not allowed")
                    .withMessageZh("不允许使用 MAINNET");
        }
        if (!NETWORK_TESTNET.equals(network)
                && !(NETWORK_MAINNET.equals(network) && allowMainnet)) {
            throw new ApiException(
                    ErrorCode.VALIDATION_ERROR,
                    HttpStatus.BAD_REQUEST,
                    "LIVE connection network must be TESTNET")
                    .withMessageZh("LIVE 连接的网络必须为 TESTNET");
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
                    "name must be <= 64 characters")
                    .withMessageZh("name 长度不能超过 64 个字符");
        }
        return name;
    }

    private static AssetClass parseAssetClass(String raw) {
        if (raw == null || raw.isBlank()) {
            throw new ApiException(
                    ErrorCode.VALIDATION_ERROR,
                    HttpStatus.BAD_REQUEST,
                    "assetClass is required")
                    .withMessageZh("必须提供 assetClass");
        }
        try {
            return AssetClass.valueOf(raw.trim().toUpperCase(Locale.ROOT));
        } catch (IllegalArgumentException ex) {
            throw new ApiException(
                    ErrorCode.VALIDATION_ERROR,
                    HttpStatus.BAD_REQUEST,
                    "assetClass must be CN_STOCK or CRYPTO")
                    .withMessageZh("assetClass 必须是 CN_STOCK 或 CRYPTO");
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
                    "orderType must be MARKET or LIMIT")
                    .withMessageZh("orderType 必须是 MARKET 或 LIMIT");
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
                    "mode must be PAPER or LIVE")
                    .withMessageZh("mode 必须是 PAPER 或 LIVE");
        }
        return mode;
    }

    private static String parseSide(String raw) {
        if (raw == null || raw.isBlank()) {
            throw new ApiException(
                    ErrorCode.VALIDATION_ERROR, HttpStatus.BAD_REQUEST, "side is required")
                    .withMessageZh("必须提供 side");
        }
        String side = raw.trim().toUpperCase(Locale.ROOT);
        if (!SIDE_BUY.equals(side) && !SIDE_SELL.equals(side)) {
            throw new ApiException(
                    ErrorCode.VALIDATION_ERROR,
                    HttpStatus.BAD_REQUEST,
                    "side must be BUY or SELL")
                    .withMessageZh("side 必须是 BUY 或 SELL");
        }
        return side;
    }

    /**
     * 订单语义三元组（需求 A12）：方向 / 开平 / 杠杆。
     *
     * @param explicit 请求是否显式带了任一新字段（决定是否做保证金预检）
     */
    private record OrderIntent(
            String direction, String positionEffect, Integer leverage, boolean explicit) {
    }

    /** 解析后的订单语义与（CLOSE 时的）目标份额行。 */
    private record ResolvedIntent(OrderIntent intent, Position closeTarget) {
    }

    /**
     * 平仓目标份额解析（V66 D3，人工平仓 / 强制删除与通用 CLOSE 下单共用）：
     * 指定 positionId 时校验属于本账户、数量 > 0（404）且方向 / 资金桶与请求一致（400）；
     * 未指定时按「账户、标的、方向、数量 > 0、可选资金桶」取候选，唯一才返回，
     * 多候选 409（中文提示显式指定 positionId），无候选在 allowEmpty 时返回 null 否则 404。
     */
    private Position resolveCloseTarget(
            Long accountId,
            String instrumentId,
            String direction,
            Long allocationId,
            Long positionId,
            boolean allowEmpty) {
        if (positionId != null) {
            Position target = positionRepository.findById(positionId).orElse(null);
            if (target == null
                    || !accountId.equals(target.getAccountId())
                    || target.getQuantity() == null
                    || target.getQuantity().signum() <= 0) {
                throw new ApiException(
                        ErrorCode.NOT_FOUND,
                        HttpStatus.NOT_FOUND,
                        "Position not found for this account")
                        .withMessageZh("该账户没有这个标的的持仓");
            }
            if (!instrumentId.equals(target.getInstrumentId())) {
                throw new ApiException(
                        ErrorCode.VALIDATION_ERROR,
                        HttpStatus.BAD_REQUEST,
                        "position does not match request instrument")
                        .withMessageZh("持仓与请求的标的不一致");
            }
            String targetDirection = target.getDirection() == null || target.getDirection().isBlank()
                    ? DIRECTION_LONG
                    : target.getDirection().trim().toUpperCase(Locale.ROOT);
            if (!direction.equals(targetDirection)) {
                throw new ApiException(
                        ErrorCode.VALIDATION_ERROR,
                        HttpStatus.BAD_REQUEST,
                        "position direction does not match request")
                        .withMessageZh("持仓方向与请求不一致");
            }
            if (allocationId != null && !Objects.equals(allocationId, target.getAllocationId())) {
                throw new ApiException(
                        ErrorCode.VALIDATION_ERROR,
                        HttpStatus.BAD_REQUEST,
                        "position allocation does not match request")
                        .withMessageZh("持仓不属于指定的资金桶");
            }
            return target;
        }
        List<Position> candidates = positionRepository
                .findByAccountIdAndInstrumentIdAndDirection(accountId, instrumentId, direction)
                .stream()
                .filter(p -> p.getQuantity() != null && p.getQuantity().signum() > 0)
                .filter(p -> allocationId == null || Objects.equals(allocationId, p.getAllocationId()))
                .toList();
        if (candidates.isEmpty()) {
            if (allowEmpty) {
                return null;
            }
            throw new ApiException(
                    ErrorCode.NOT_FOUND,
                    HttpStatus.NOT_FOUND,
                    "Position not found for this account and instrument")
                    .withMessageZh("该账户没有这个标的的持仓");
        }
        if (candidates.size() > 1) {
            throw new ApiException(
                    ErrorCode.CONFLICT,
                    HttpStatus.CONFLICT,
                    "Multiple positions for this instrument and direction; specify positionId")
                    .withMessageZh("该标的该方向存在多笔持仓（分属不同交易或归属未定），请指定持仓 positionId");
        }
        return candidates.get(0);
    }

    /**
     * 推断并校验订单方向 / 开平 / 杠杆（需求 A12，按设计文档的规划假设）：
     *
     * <ul>
     *   <li>都不传：BUY → LONG + OPEN，SELL → LONG + CLOSE（不会隐式开空）；</li>
     *   <li>只传 direction：side 是该方向的开仓方向 → OPEN，否则 CLOSE；</li>
     *   <li>只传 positionEffect：由 side 与开平唯一确定方向；</li>
     *   <li>都传：必须匹配合法组合（开多 / 平多 / 开空 / 平空）。</li>
     * </ul>
     */
    private ResolvedIntent resolveOrderIntent(
            CreateOrderRequest request,
            String side,
            Account account,
            String mode,
            String instrumentId,
            Long allocationId,
            Long targetPositionId,
            boolean realOrder) {
        String rawDirection = request.direction();
        String rawEffect = request.positionEffect();
        boolean hasDirection = rawDirection != null && !rawDirection.isBlank();
        boolean hasEffect = rawEffect != null && !rawEffect.isBlank();
        boolean explicit = hasDirection || hasEffect || request.leverage() != null;
        int leverage = parseLeverage(request.leverage());

        String direction;
        String positionEffect;
        if (!hasDirection && !hasEffect) {
            direction = DIRECTION_LONG;
            positionEffect = SIDE_BUY.equals(side) ? EFFECT_OPEN : EFFECT_CLOSE;
        } else if (hasDirection && !hasEffect) {
            direction = parseDirection(rawDirection);
            positionEffect = opensFor(direction, side) ? EFFECT_OPEN : EFFECT_CLOSE;
        } else if (!hasDirection) {
            positionEffect = parsePositionEffect(rawEffect);
            direction = directionFor(positionEffect, side);
        } else {
            direction = parseDirection(rawDirection);
            positionEffect = parsePositionEffect(rawEffect);
            if (!sideMatchesIntent(side, direction, positionEffect)) {
                throw new ApiException(
                        ErrorCode.VALIDATION_ERROR,
                        HttpStatus.BAD_REQUEST,
                        "side does not match direction")
                        .withMessageZh("方向与买卖方向不一致");
            }
        }

        // CLOSE 落库杠杆取目标份额行的杠杆（V66 D3）：指定/单一候选目标份额；定位不到才用请求值
        Position closeTarget = null;
        if (EFFECT_CLOSE.equals(positionEffect)) {
            closeTarget = resolveCloseTarget(
                    account.getId(), instrumentId, direction, allocationId, targetPositionId, true);
            if (closeTarget != null && closeTarget.getLeverage() != null) {
                leverage = closeTarget.getLeverage();
            }
        }

        // 按设计文档的规划假设：仅加密货币账户可开空与用杠杆，A 股保持现货（只能做多、1 倍）
        if ("CN_STOCK".equals(account.getAssetClass())
                && (DIRECTION_SHORT.equals(direction) || leverage > 1)) {
            throw new ApiException(
                    ErrorCode.VALIDATION_ERROR,
                    HttpStatus.BAD_REQUEST,
                    "CN_STOCK accounts do not support shorting and leverage must be 1")
                    .withMessageZh("A 股账户不支持做空，杠杆只能为 1");
        }
        // 实盘暂不支持做空与杠杆（本轮只做 PAPER）；REAL 交易由统一准入接管（Deepcoin 永续支持做空/杠杆）
        if (MODE_LIVE.equals(mode) && !realOrder && (DIRECTION_SHORT.equals(direction) || leverage > 1)) {
            throw new ApiException(
                    ErrorCode.VALIDATION_ERROR,
                    HttpStatus.BAD_REQUEST,
                    "LIVE orders do not support shorting or leverage yet")
                    .withMessageZh("实盘暂不支持做空与杠杆");
        }
        return new ResolvedIntent(
                new OrderIntent(direction, positionEffect, leverage, explicit), closeTarget);
    }

    /** 保证金预检（需求 A12）：所需保证金 = 数量 × 价格 ÷ 杠杆，18 位小数向下取整（与引擎一致）。 */
    private static void requireSufficientMargin(
            Account account, BigDecimal quantity, BigDecimal price, int leverage) {
        BigDecimal notional = quantity.multiply(price);
        BigDecimal required = leverage == 1
                ? notional
                : notional.divide(BigDecimal.valueOf(leverage), MARGIN_SCALE, RoundingMode.DOWN);
        if (account.getCash().compareTo(required) < 0) {
            throw new ApiException(
                    ErrorCode.VALIDATION_ERROR,
                    HttpStatus.BAD_REQUEST,
                    "insufficient margin for opening order")
                    .withMessageZh("可用保证金不足");
        }
    }

    private static String parseDirection(String raw) {
        String direction = raw == null ? "" : raw.trim().toUpperCase(Locale.ROOT);
        if (!DIRECTION_LONG.equals(direction) && !DIRECTION_SHORT.equals(direction)) {
            throw new ApiException(
                    ErrorCode.VALIDATION_ERROR,
                    HttpStatus.BAD_REQUEST,
                    "direction must be LONG or SHORT")
                    .withMessageZh("持仓方向必须是 LONG 或 SHORT");
        }
        return direction;
    }

    private static String parsePositionEffect(String raw) {
        String effect = raw == null ? "" : raw.trim().toUpperCase(Locale.ROOT);
        if (!EFFECT_OPEN.equals(effect) && !EFFECT_CLOSE.equals(effect)) {
            throw new ApiException(
                    ErrorCode.VALIDATION_ERROR,
                    HttpStatus.BAD_REQUEST,
                    "positionEffect must be OPEN or CLOSE")
                    .withMessageZh("开平必须是 OPEN 或 CLOSE");
        }
        return effect;
    }

    private static int parseLeverage(Integer leverage) {
        if (leverage == null) {
            return 1;
        }
        if (leverage < 1 || leverage > 10) {
            throw new ApiException(
                    ErrorCode.VALIDATION_ERROR,
                    HttpStatus.BAD_REQUEST,
                    "leverage must be an integer between 1 and 10")
                    .withMessageZh("杠杆必须是 1 到 10 的整数");
        }
        return leverage;
    }

    /** side 是否是该方向的开仓方向：LONG + BUY、SHORT + SELL。 */
    private static boolean opensFor(String direction, String side) {
        return (DIRECTION_LONG.equals(direction) && SIDE_BUY.equals(side))
                || (DIRECTION_SHORT.equals(direction) && SIDE_SELL.equals(side));
    }

    /** 只传 positionEffect 时由 side 与开平唯一确定方向。 */
    private static String directionFor(String positionEffect, String side) {
        boolean open = EFFECT_OPEN.equals(positionEffect);
        if (SIDE_BUY.equals(side)) {
            return open ? DIRECTION_LONG : DIRECTION_SHORT;
        }
        return open ? DIRECTION_SHORT : DIRECTION_LONG;
    }

    /** 四组合法组合：开多 BUY/LONG/OPEN、平多 SELL/LONG/CLOSE、开空 SELL/SHORT/OPEN、平空 BUY/SHORT/CLOSE。 */
    private static boolean sideMatchesIntent(
            String side, String direction, String positionEffect) {
        if (EFFECT_OPEN.equals(positionEffect)) {
            return opensFor(direction, side);
        }
        return (DIRECTION_LONG.equals(direction) && SIDE_SELL.equals(side))
                || (DIRECTION_SHORT.equals(direction) && SIDE_BUY.equals(side));
    }

    private static BigDecimal parsePositiveDecimal(String raw, String field) {
        if (raw == null || raw.isBlank()) {
            throw new ApiException(
                    ErrorCode.VALIDATION_ERROR,
                    HttpStatus.BAD_REQUEST,
                    field + " is required")
                    .withMessageZh("必须提供 " + field);
        }
        try {
            BigDecimal value = new BigDecimal(raw.trim());
            if (value.compareTo(BigDecimal.ZERO) <= 0) {
                throw new ApiException(
                        ErrorCode.VALIDATION_ERROR,
                        HttpStatus.BAD_REQUEST,
                        field + " must be > 0")
                        .withMessageZh(field + " 必须 > 0");
            }
            return value;
        } catch (NumberFormatException ex) {
            throw new ApiException(
                    ErrorCode.VALIDATION_ERROR,
                    HttpStatus.BAD_REQUEST,
                    field + " must be a decimal string")
                    .withMessageZh(field + " 必须是十进制数字字符串");
        }
    }

    private static UUID parseUuid(String raw, String field) {
        try {
            return UUID.fromString(raw.trim());
        } catch (Exception ex) {
            throw new ApiException(
                    ErrorCode.VALIDATION_ERROR,
                    HttpStatus.BAD_REQUEST,
                    field + " must be a UUID")
                    .withMessageZh(field + " 必须是 UUID");
        }
    }

    private static String decimalString(BigDecimal value) {
        return value == null ? null : value.stripTrailingZeros().toPlainString();
    }
}
