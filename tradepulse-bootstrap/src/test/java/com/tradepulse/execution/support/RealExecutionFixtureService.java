package com.tradepulse.execution.support;

import java.math.BigDecimal;
import java.time.Instant;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.UUID;
import java.util.concurrent.atomic.AtomicLong;

import org.springframework.boot.test.context.TestConfiguration;

import com.tradepulse.auth.domain.User;
import com.tradepulse.auth.domain.UserRole;
import com.tradepulse.auth.domain.UserStatus;
import com.tradepulse.auth.repo.UserRepository;
import com.tradepulse.auth.security.AuthUserPrincipal;
import com.tradepulse.auth.security.JwtService;
import com.tradepulse.exchange.crypto.SecretCrypto;
import com.tradepulse.exchange.domain.Connection;
import com.tradepulse.exchange.domain.Secret;
import com.tradepulse.exchange.repo.ConnectionRepository;
import com.tradepulse.exchange.repo.SecretRepository;
import com.tradepulse.execution.domain.OrderSubmitIntent;
import com.tradepulse.execution.repo.OrderSubmitIntentRepository;
import com.tradepulse.marketdata.domain.AssetClass;
import com.tradepulse.marketdata.domain.Candle;
import com.tradepulse.marketdata.domain.Instrument;
import com.tradepulse.marketdata.repo.CandleRepository;
import com.tradepulse.marketdata.repo.InstrumentRepository;
import com.tradepulse.paper.domain.Account;
import com.tradepulse.paper.domain.Order;
import com.tradepulse.paper.domain.Position;
import com.tradepulse.paper.repo.AccountRepository;
import com.tradepulse.paper.repo.OrderRepository;
import com.tradepulse.paper.repo.PositionRepository;
import com.tradepulse.position.domain.RiskState;
import com.tradepulse.position.domain.StrategyAllocation;
import com.tradepulse.position.repo.RiskStateRepository;
import com.tradepulse.position.repo.StrategyAllocationRepository;
import com.tradepulse.position.service.ExecutionModeService;
import com.tradepulse.strategy.domain.Strategy;
import com.tradepulse.strategy.repo.StrategyRepository;
import com.tradepulse.subscription.domain.StrategySubscription;
import com.tradepulse.subscription.repo.StrategySubscriptionRepository;
import com.tradepulse.trade.domain.TradeTask;
import com.tradepulse.trade.domain.TradeTaskLog;
import com.tradepulse.trade.repo.TradeTaskLogRepository;
import com.tradepulse.trade.repo.TradeTaskRepository;

import lombok.RequiredArgsConstructor;

/** R20 真实执行测试夹具（测试源码专用，仅由显式 @Import 引入）。 */
@TestConfiguration
@RequiredArgsConstructor
public class RealExecutionFixtureService {

    public static final String BTC = "BINANCE:SWAP:BTC-USDT";
    public static final String ETH = "BINANCE:SWAP:ETH-USDT";
    public static final String DEEPCOIN_BTC = "BTC-USDT-SWAP";
    public static final String DEEPCOIN_ETH = "ETH-USDT-SWAP";

    private static final AtomicLong SEQ = new AtomicLong();

    private final UserRepository userRepository;
    private final AccountRepository accountRepository;
    private final StrategyRepository strategyRepository;
    private final StrategySubscriptionRepository subscriptionRepository;
    private final StrategyAllocationRepository allocationRepository;
    private final ConnectionRepository connectionRepository;
    private final SecretRepository secretRepository;
    private final SecretCrypto secretCrypto;
    private final InstrumentRepository instrumentRepository;
    private final CandleRepository candleRepository;
    private final TradeTaskRepository tradeTaskRepository;
    private final TradeTaskLogRepository tradeTaskLogRepository;
    private final PositionRepository positionRepository;
    private final OrderRepository orderRepository;
    private final OrderSubmitIntentRepository intentRepository;
    private final RiskStateRepository riskStateRepository;
    private final ExecutionModeService executionModeService;
    private final JwtService jwtService;

    public record Fixture(
            User user,
            AuthUserPrincipal principal,
            Account account,
            Strategy strategy,
            StrategyAllocation allocation,
            StrategySubscription subscription,
            Connection connection,
            TradeTask task,
            String token) {
    }

    public void ensureInstrument(String instrumentId) {
        if (instrumentRepository.findByInstrumentId(instrumentId).isPresent()) {
            return;
        }
        Instant now = Instant.now();
        String[] parts = instrumentId.split(":");
        String symbol = parts.length > 2 ? parts[2] : instrumentId;
        String base = symbol.contains("-") ? symbol.substring(0, symbol.indexOf('-')) : symbol;
        instrumentRepository.saveAndFlush(new Instrument(
                instrumentId, AssetClass.CRYPTO, "BINANCE", symbol,
                "R20 fixture " + symbol, base, "USDT", "SWAP", "ACTIVE", now, now));
    }

    public User newUser() {
        Instant now = Instant.now();
        String email = "r20-" + System.nanoTime() + "-" + SEQ.incrementAndGet() + "@tradepulse.local";
        User user = new User(
                UUID.randomUUID(), email, "not-used", UserRole.USER, UserStatus.ACTIVE, 0, now, now);
        return userRepository.saveAndFlush(user);
    }

    public AuthUserPrincipal principalOf(User user) {
        return new AuthUserPrincipal(user.getPublicId(), user.getId(), user.getRole(), user.getTokenVersion());
    }

    public String tokenOf(User user) {
        return jwtService.createAccessToken(
                user.getPublicId(), user.getEmail(), user.getRole().name(), user.getTokenVersion());
    }

    public Account newLiveAccount(User user, String cash) {
        Instant now = Instant.now();
        Account account = new Account(
                UUID.randomUUID(), user.getId(), "LIVE", "CRYPTO", "USDT",
                new BigDecimal(cash), "r20-live-" + System.nanoTime(), now);
        account.setCategory(Account.CATEGORY_CRYPTO);
        account.setStatus(Account.STATUS_ACTIVE);
        account.setVenue("DEEPCOIN");
        account.setBalanceSource(Account.BALANCE_SOURCE_MANUAL);
        account.setUpdatedAt(now);
        return accountRepository.saveAndFlush(account);
    }

    public Connection newConnection(
            User user, Account account, String venue, String network, String status) {
        return newConnection(user, account, venue, network, status, DeepcoinTestServer.KEY,
                DeepcoinTestServer.SECRET, DeepcoinTestServer.PASSPHRASE);
    }

    public void updateCredentials(Connection connection, String apiKey, String apiSecret, String passphrase) {
        Secret secret = secretRepository.findByConnectionId(connection.getId()).orElseThrow();
        secret.setApiKeyEnc(secretCrypto.seal(apiKey));
        secret.setApiSecretEnc(secretCrypto.seal(apiSecret));
        secret.setPassphraseEnc(secretCrypto.seal(passphrase));
        secretRepository.saveAndFlush(secret);
    }

    public Connection newConnection(
            User user,
            Account account,
            String venue,
            String network,
            String status,
            String apiKey,
            String apiSecret,
            String passphrase) {
        Instant now = Instant.now();
        Connection connection = new Connection(
                UUID.randomUUID(), user.getId(), venue, network,
                "r20-conn-" + System.nanoTime(), "SWAP_READ,SWAP_TRADE", status,
                null, null, now);
        connection.setAccountId(account == null ? null : account.getId());
        connection = connectionRepository.saveAndFlush(connection);
        secretRepository.saveAndFlush(new Secret(
                connection.getId(),
                secretCrypto.seal(apiKey),
                secretCrypto.seal(apiSecret),
                secretCrypto.seal(passphrase)));
        return connection;
    }

    public Strategy newStrategy(User user, String instrumentId) {
        Instant now = Instant.now();
        Strategy strategy = new Strategy(
                UUID.randomUUID(), user.getId(), "r20-strategy-" + System.nanoTime(), "CRYPTO",
                instrumentId, "1h", "ACTIVE", 0, null, now, now);
        strategy.setExecutionJson(Map.of("mode", "OFF"));
        return strategyRepository.saveAndFlush(strategy);
    }

    public void prepareFreshCandle(String instrumentId, String interval, BigDecimal close) {
        Instant openTime = Instant.now().minusSeconds(60);
        prepareCandle(instrumentId, interval, openTime, close);
    }

    public void prepareCandle(
            String instrumentId, String interval, Instant openTime, BigDecimal close) {
        clearCandles(instrumentId);
        Instant now = Instant.now();
        candleRepository.saveAndFlush(new Candle(
                instrumentId, "BINANCE", interval, openTime,
                close, close.add(BigDecimal.ONE), close.subtract(BigDecimal.ONE), close,
                new BigDecimal("100"), "TEST", now, now));
    }

    public void clearCandles(String instrumentId) {
        for (String interval : List.of("5m", "15m", "1h", "4h", "1d")) {
            List<Candle> rows = candleRepository
                    .findByInstrumentIdAndBarIntervalOrderByOpenTimeAsc(instrumentId, interval);
            if (!rows.isEmpty()) {
                candleRepository.deleteAll(rows);
            }
        }
        candleRepository.flush();
    }

    /**
     * 创建一笔 REAL 交易及完整依赖：LIVE 账户、策略、资金桶、连接（含测试凭据）、订阅、任务。
     * enabled=true 时订阅为 ACTIVE 且执行配置与任务一致；enabled=false 时订阅 PAUSED/OFF，
     * 用于验证 enable 准入与启用编排。
     */
    public Fixture newRealFixture(
            String instrumentId,
            String cash,
            String taskAmount,
            boolean enabled,
            boolean createAllocation) {
        ensureInstrument(instrumentId);
        User user = newUser();
        Account account = newLiveAccount(user, cash);
        Strategy strategy = newStrategy(user, instrumentId);
        Connection connection = newConnection(user, account, "DEEPCOIN", "MAINNET", "ACTIVE");
        StrategyAllocation allocation = null;
        if (createAllocation) {
            allocation = allocationRepository.saveAndFlush(StrategyAllocation.of(
                    user.getId(), account.getId(), strategy.getId(), new BigDecimal(taskAmount), null));
        }
        Instant now = Instant.now();
        Map<String, Object> execution = new LinkedHashMap<>();
        if (enabled) {
            execution.put("mode", "LIVE");
            execution.put("accountPublicId", account.getPublicId().toString());
            if (allocation != null) {
                execution.put("allocationPublicId", allocation.getPublicId().toString());
            }
        } else {
            execution.put("mode", "OFF");
        }
        StrategySubscription subscription = subscriptionRepository.saveAndFlush(
                new StrategySubscription(
                        UUID.randomUUID(), strategy.getId(), user.getId(), instrumentId, "1h",
                        enabled ? "ACTIVE" : "PAUSED", execution, now, now));
        TradeTask task = TradeTask.of(
                UUID.randomUUID(), user.getId(), "r20-task-" + System.nanoTime(),
                account.getId(), strategy.getId(), subscription.getId(), instrumentId, "1h",
                new BigDecimal(taskAmount), TradeTask.MODE_AUTO, TradeTask.ORIGIN_MANUAL);
        task.setExecutionChannel(TradeTask.EXECUTION_CHANNEL_REAL);
        task.setExecutionConnectionId(connection.getId());
        task.setAllocationId(allocation == null ? null : allocation.getId());
        task.setSharedBucket(allocation != null);
        task.setEnabled(enabled);
        task = tradeTaskRepository.saveAndFlush(task);
        if (enabled) {
            tradeTaskLogRepository.saveAndFlush(TradeTaskLog.of(
                    task.getId(), user.getId(), TradeTaskLog.EVENT_ENABLED, "r20 fixture enabled"));
            executionModeService.upsert(
                    account, strategy.getId(), instrumentId, "AUTO", null, null, true);
        }
        AuthUserPrincipal principal = principalOf(user);
        return new Fixture(
                user, principal, account, strategy, allocation, subscription, connection, task,
                tokenOf(user));
    }

    public Position seedPosition(
            Fixture fixture,
            String direction,
            String quantity,
            String avgPrice,
            int leverage,
            String margin) {
        Position position = new Position(
                fixture.account().getId(), fixture.task().getInstrumentId(),
                new BigDecimal(quantity), new BigDecimal(avgPrice), null);
        position.setDirection(direction);
        position.setLeverage(leverage);
        position.setMargin(new BigDecimal(margin));
        position.setAllocationId(fixture.task().getAllocationId());
        position.setTradeTaskId(fixture.task().getId());
        return positionRepository.saveAndFlush(position);
    }

    public RiskState seedRiskState(Fixture fixture, boolean killed, Instant cooldownUntil) {
        RiskState state = RiskState.initial(fixture.account().getId());
        if (killed) {
            state.setKillTriggeredAt(Instant.now());
            state.setKillReason("test kill");
        }
        state.setCooldownUntil(cooldownUntil);
        return riskStateRepository.saveAndFlush(state);
    }

    public static String newClientOrderId() {
        return "TP" + UUID.randomUUID().toString().replace("-", "").substring(0, 18).toUpperCase();
    }

    /** 直接落库一笔 REAL 订单与意图（用于 disable/内部接口/提交意图列表测试）。 */
    public OrderSubmitIntent seedOrderAndIntent(
            Fixture fixture,
            String intentState,
            String direction,
            String positionEffect,
            String orderType,
            BigDecimal quantity,
            BigDecimal price,
            BigDecimal estMargin) {
        Instant now = Instant.now();
        Order order = new Order(
                UUID.randomUUID(), fixture.account().getId(), fixture.task().getInstrumentId(),
                "LONG".equals(direction) && "OPEN".equals(positionEffect)
                        || "SHORT".equals(direction) && "CLOSE".equals(positionEffect)
                        ? "BUY" : "SELL",
                quantity, price, "NEW", "LIVE",
                "ord-" + UUID.randomUUID(), now, now);
        order.setOrderType(orderType);
        order.setLimitPrice("LIMIT".equals(orderType) ? price : null);
        order.setTradeTaskId(fixture.task().getId());
        order.setAllocationId(fixture.task().getAllocationId());
        order.setConnectionId(fixture.connection().getId());
        order.setVenue("DEEPCOIN");
        order.setDirection(direction);
        order.setPositionEffect(positionEffect);
        order.setLeverage(5);
        order.setStrategyId(fixture.strategy().getId());
        order = orderRepository.saveAndFlush(order);

        String cid = newClientOrderId();
        boolean eth = fixture.task().getInstrumentId().endsWith("ETH-USDT");
        String instId = eth ? "ETH-USDT-SWAP" : "BTC-USDT-SWAP";
        BigDecimal ctVal = eth ? new BigDecimal("0.1") : new BigDecimal("0.001");
        BigDecimal contracts = quantity.divide(ctVal, 0, java.math.RoundingMode.FLOOR);
        if (contracts.signum() <= 0) {
            contracts = BigDecimal.ONE;
        }
        OrderSubmitIntent intent = new OrderSubmitIntent(
                order.getId(), cid, fixture.account().getId(), fixture.task().getId(),
                fixture.task().getAllocationId(), fixture.connection().getId(), "DEEPCOIN",
                instId,
                fixture.task().getInstrumentId(), direction, positionEffect, orderType,
                order.getLeverage(), contracts, ctVal, quantity,
                "LIMIT".equals(orderType) ? price : null,
                "{\"ctVal\":\"" + ctVal.toPlainString() + "\"}");
        intent.setState(intentState);
        intent.setRefPrice(price);
        intent.setEstMargin(estMargin == null ? BigDecimal.ZERO : estMargin);
        intent.setRawLastResponse("{\"secretInternal\":true}");
        return intentRepository.saveAndFlush(intent);
    }

    /**
     * F-34：同一账户 + 同一策略下创建另一标的的 REAL 交易（如 BTC 回退桶下再建 ETH 任务），
     * 用于验证同桶跨合约共享占额。allocationId 可为空（走同账户同策略回退桶）。
     */
    public TradeTask newTaskSameAccountStrategy(
            Fixture fixture, String instrumentId, Long allocationId, String amount) {
        ensureInstrument(instrumentId);
        Instant now = Instant.now();
        Map<String, Object> execution = new LinkedHashMap<>();
        execution.put("mode", "LIVE");
        execution.put("accountPublicId", fixture.account().getPublicId().toString());
        if (allocationId != null) {
            allocationRepository.findById(allocationId).ifPresent(allocation ->
                    execution.put("allocationPublicId", allocation.getPublicId().toString()));
        }
        StrategySubscription subscription = subscriptionRepository.saveAndFlush(
                new StrategySubscription(
                        UUID.randomUUID(), fixture.strategy().getId(), fixture.user().getId(),
                        instrumentId, "1h", "ACTIVE", execution, now, now));
        TradeTask task = TradeTask.of(
                UUID.randomUUID(), fixture.user().getId(), "r20-same-strategy-" + System.nanoTime(),
                fixture.account().getId(), fixture.strategy().getId(), subscription.getId(),
                instrumentId, "1h", new BigDecimal(amount),
                TradeTask.MODE_AUTO, TradeTask.ORIGIN_MANUAL);
        task.setExecutionChannel(TradeTask.EXECUTION_CHANNEL_REAL);
        task.setExecutionConnectionId(fixture.connection().getId());
        task.setAllocationId(allocationId);
        task.setSharedBucket(allocationId != null);
        task.setEnabled(true);
        return tradeTaskRepository.saveAndFlush(task);
    }

    /** F-34：同一账户下创建新策略 + 新资金桶的 REAL 交易（用于验证其它桶不误伤）。 */
    public TradeTask newTaskWithNewStrategyAndBucket(
            Fixture fixture, String instrumentId, String bucketAmount, String taskAmount) {
        ensureInstrument(instrumentId);
        Strategy strategy = newStrategy(fixture.user(), instrumentId);
        StrategyAllocation allocation = allocationRepository.saveAndFlush(StrategyAllocation.of(
                fixture.user().getId(), fixture.account().getId(), strategy.getId(),
                new BigDecimal(bucketAmount), null));
        Instant now = Instant.now();
        Map<String, Object> execution = new LinkedHashMap<>();
        execution.put("mode", "LIVE");
        execution.put("accountPublicId", fixture.account().getPublicId().toString());
        execution.put("allocationPublicId", allocation.getPublicId().toString());
        StrategySubscription subscription = subscriptionRepository.saveAndFlush(
                new StrategySubscription(
                        UUID.randomUUID(), strategy.getId(), fixture.user().getId(),
                        instrumentId, "1h", "ACTIVE", execution, now, now));
        TradeTask task = TradeTask.of(
                UUID.randomUUID(), fixture.user().getId(), "r20-other-bucket-" + System.nanoTime(),
                fixture.account().getId(), strategy.getId(), subscription.getId(),
                instrumentId, "1h", new BigDecimal(taskAmount),
                TradeTask.MODE_AUTO, TradeTask.ORIGIN_MANUAL);
        task.setExecutionChannel(TradeTask.EXECUTION_CHANNEL_REAL);
        task.setExecutionConnectionId(fixture.connection().getId());
        task.setAllocationId(allocation.getId());
        task.setSharedBucket(true);
        task.setEnabled(true);
        return tradeTaskRepository.saveAndFlush(task);
    }

    /**
     * F-34：为任意 REAL 交易落库订单与意图（allocationId 可为空，用于 NULL allocation 归属场景）。
     */
    public OrderSubmitIntent seedOrderAndIntentForTask(
            Fixture fixture,
            TradeTask task,
            Long allocationId,
            String intentState,
            String direction,
            String positionEffect,
            BigDecimal quantity,
            BigDecimal price,
            BigDecimal estMargin) {
        Instant now = Instant.now();
        String instrumentId = task.getInstrumentId();
        String side = ("LONG".equals(direction) && "OPEN".equals(positionEffect))
                || ("SHORT".equals(direction) && "CLOSE".equals(positionEffect))
                ? "BUY" : "SELL";
        Order order = new Order(
                UUID.randomUUID(), fixture.account().getId(), instrumentId, side,
                quantity, price, "NEW", "LIVE", "ord-" + UUID.randomUUID(), now, now);
        order.setOrderType("MARKET");
        order.setTradeTaskId(task.getId());
        order.setAllocationId(allocationId);
        order.setConnectionId(fixture.connection().getId());
        order.setVenue("DEEPCOIN");
        order.setDirection(direction);
        order.setPositionEffect(positionEffect);
        order.setLeverage(5);
        order.setStrategyId(task.getStrategyId());
        order = orderRepository.saveAndFlush(order);

        boolean eth = instrumentId.endsWith("ETH-USDT");
        String instId = eth ? "ETH-USDT-SWAP" : "BTC-USDT-SWAP";
        BigDecimal ctVal = eth ? new BigDecimal("0.1") : new BigDecimal("0.001");
        BigDecimal contracts = quantity.divide(ctVal, 0, java.math.RoundingMode.FLOOR);
        if (contracts.signum() <= 0) {
            contracts = BigDecimal.ONE;
        }
        OrderSubmitIntent intent = new OrderSubmitIntent(
                order.getId(), newClientOrderId(), fixture.account().getId(), task.getId(),
                allocationId, fixture.connection().getId(), "DEEPCOIN", instId, instrumentId,
                direction, positionEffect, "MARKET", order.getLeverage(), contracts, ctVal,
                quantity, null, "{\"ctVal\":\"" + ctVal.toPlainString() + "\"}");
        intent.setState(intentState);
        intent.setRefPrice(price);
        intent.setEstMargin(estMargin == null ? BigDecimal.ZERO : estMargin);
        return intentRepository.saveAndFlush(intent);
    }

    /** R30 F-67：为同一 REAL 交易的测试夹具创建第二策略 + 第二资金桶（不同 allocation 行）。 */
    public StrategyAllocation newAllocationWithNewStrategy(Fixture fixture, String amount) {
        Strategy strategy = newStrategy(fixture.user(), fixture.task().getInstrumentId());
        return allocationRepository.saveAndFlush(StrategyAllocation.of(
                fixture.user().getId(), fixture.account().getId(), strategy.getId(),
                new BigDecimal(amount), null));
    }

    /** R30 F-78：为任意 REAL 交易落库订单与意图，并设置已成交张数（filledContracts>0）。 */
    public OrderSubmitIntent seedOrderAndIntentForTaskWithFilledContracts(
            Fixture fixture,
            TradeTask task,
            Long allocationId,
            String intentState,
            String direction,
            String positionEffect,
            BigDecimal quantity,
            BigDecimal price,
            BigDecimal estMargin,
            BigDecimal filledContracts) {
        OrderSubmitIntent intent = seedOrderAndIntentForTask(
                fixture, task, allocationId, intentState, direction, positionEffect,
                quantity, price, estMargin);
        if (filledContracts != null) {
            intent.setFilledContracts(filledContracts);
            intent = intentRepository.saveAndFlush(intent);
        }
        return intent;
    }

    /** F-34：为任意 REAL 交易落库持仓（allocationId 可为空，trade_task_id 必填）。 */
    public Position seedPositionForTask(
            Fixture fixture,
            TradeTask task,
            Long allocationId,
            String direction,
            String quantity,
            String avgPrice,
            int leverage,
            String margin) {
        Position position = new Position(
                fixture.account().getId(), task.getInstrumentId(),
                new BigDecimal(quantity), new BigDecimal(avgPrice), null);
        position.setDirection(direction);
        position.setLeverage(leverage);
        position.setMargin(new BigDecimal(margin));
        position.setAllocationId(allocationId);
        position.setTradeTaskId(task.getId());
        return positionRepository.saveAndFlush(position);
    }

    /** 同一账户下创建第二笔 REAL 交易（不同策略/订阅），用于 D3 多交易占用/互不干扰测试。 */
    public TradeTask newSecondaryRealTask(Fixture fixture) {
        Strategy strategy = newStrategy(fixture.user(), fixture.task().getInstrumentId());
        Instant now = Instant.now();
        StrategySubscription subscription = subscriptionRepository.saveAndFlush(
                new StrategySubscription(
                        UUID.randomUUID(), strategy.getId(), fixture.user().getId(),
                        fixture.task().getInstrumentId(), "1h", "PAUSED", Map.of("mode", "OFF"),
                        now, now));
        TradeTask task = TradeTask.of(
                UUID.randomUUID(), fixture.user().getId(), "r20-second-" + System.nanoTime(),
                fixture.account().getId(), strategy.getId(), subscription.getId(),
                fixture.task().getInstrumentId(), "1h", new BigDecimal("1000"),
                TradeTask.MODE_AUTO, TradeTask.ORIGIN_MANUAL);
        task.setExecutionChannel(TradeTask.EXECUTION_CHANNEL_REAL);
        task.setExecutionConnectionId(fixture.connection().getId());
        task.setEnabled(true);
        return tradeTaskRepository.saveAndFlush(task);
    }

    public OrderSubmitIntent seedIntentForTask(
            Fixture fixture,
            TradeTask task,
            String intentState,
            String direction,
            String positionEffect,
            BigDecimal quantity,
            BigDecimal price) {
        Instant now = Instant.now();
        Order order = new Order(
                UUID.randomUUID(), fixture.account().getId(), task.getInstrumentId(), "BUY",
                quantity, price, "NEW", "LIVE", "ord-" + UUID.randomUUID(), now, now);
        order.setOrderType("MARKET");
        order.setTradeTaskId(task.getId());
        order.setAllocationId(task.getAllocationId());
        order.setConnectionId(fixture.connection().getId());
        order.setVenue("DEEPCOIN");
        order.setDirection(direction);
        order.setPositionEffect(positionEffect);
        order.setLeverage(5);
        order = orderRepository.saveAndFlush(order);
        BigDecimal ctVal = new BigDecimal("0.001");
        BigDecimal contracts = quantity.divide(ctVal, 0, java.math.RoundingMode.FLOOR);
        if (contracts.signum() <= 0) {
            contracts = BigDecimal.ONE;
        }
        OrderSubmitIntent intent = new OrderSubmitIntent(
                order.getId(), newClientOrderId(), fixture.account().getId(), task.getId(),
                task.getAllocationId(), fixture.connection().getId(), "DEEPCOIN",
                "BTC-USDT-SWAP", task.getInstrumentId(), direction, positionEffect, "MARKET",
                order.getLeverage(), contracts, ctVal, quantity, null,
                "{\"ctVal\":\"0.001\"}");
        intent.setState(intentState);
        intent.setRefPrice(price);
        intent.setEstMargin(BigDecimal.ZERO);
        return intentRepository.saveAndFlush(intent);
    }

    public Order seedNonRealOrder(Fixture fixture, String mode) {
        Instant now = Instant.now();
        Order order = new Order(
                UUID.randomUUID(), fixture.account().getId(), fixture.task().getInstrumentId(),
                "BUY", new BigDecimal("0.01"), new BigDecimal("100000"), "NEW", mode,
                "ord-" + UUID.randomUUID(), now, now);
        order.setDirection("LONG");
        order.setPositionEffect("OPEN");
        order.setOrderType("MARKET");
        order.setLeverage(1);
        return orderRepository.saveAndFlush(order);
    }
}
