package com.tradepulse.position.service;

import static org.assertj.core.api.Assertions.assertThat;
import static org.mockito.ArgumentMatchers.any;
import static org.mockito.Mockito.doAnswer;

import java.math.BigDecimal;
import java.time.Instant;
import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.UUID;

import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.test.context.bean.override.mockito.MockitoSpyBean;

import com.tradepulse.auth.domain.User;
import com.tradepulse.auth.domain.UserRole;
import com.tradepulse.auth.domain.UserStatus;
import com.tradepulse.auth.repo.UserRepository;
import com.tradepulse.auth.security.AuthUserPrincipal;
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
import com.tradepulse.paper.service.PaperPositionService;
import com.tradepulse.position.domain.ExecutionTaskCursor;
import com.tradepulse.position.domain.PositionPlan;
import com.tradepulse.position.domain.StrategyAllocation;
import com.tradepulse.position.repo.ExecutionTaskCursorRepository;
import com.tradepulse.position.repo.PositionPlanRepository;
import com.tradepulse.position.repo.StrategyAllocationRepository;
import com.tradepulse.strategy.domain.Signal;
import com.tradepulse.strategy.domain.Strategy;
import com.tradepulse.strategy.repo.SignalRepository;
import com.tradepulse.strategy.repo.StrategyRepository;
import com.tradepulse.strategy.support.ExecutionConfigFactory;
import com.tradepulse.subscription.domain.StrategySubscription;
import com.tradepulse.subscription.repo.StrategySubscriptionRepository;
import com.tradepulse.trade.domain.TradeTask;
import com.tradepulse.trade.repo.TradeTaskRepository;
import com.tradepulse.trade.service.TradeTaskService;

/**
 * V66 D3 归因时机回归：预平、计划只平仓、计划开仓、停用并平仓四条路径在第一次
 * {@code orderRepository.save(...)} 时订单就已经带好 allocation_id 与 trade_task_id，
 * 不依赖调用方事后补写。
 */
@SpringBootTest
class PositionOwnershipAttributionTimingTest {

    @Autowired private UserRepository userRepository;
    @Autowired private AccountRepository accountRepository;
    @Autowired private InstrumentRepository instrumentRepository;
    @Autowired private CandleRepository candleRepository;
    @Autowired private StrategyRepository strategyRepository;
    @Autowired private StrategySubscriptionRepository subscriptionRepository;
    @Autowired private TradeTaskRepository tradeTaskRepository;
    @Autowired private StrategyAllocationRepository allocationRepository;
    @Autowired private PositionRepository positionRepository;
    @Autowired private PositionPlanRepository planRepository;
    @Autowired private SignalRepository signalRepository;
    @Autowired private ExecutionTaskCursorRepository cursorRepository;
    @Autowired private PaperPositionService paperPositionService;
    @Autowired private PositionPlanService planService;
    @Autowired private TradeTaskService tradeTaskService;
    @Autowired private SignalPlanPoller poller;
    @Autowired private OrderTokenStore orderTokenStore;

    @MockitoSpyBean private OrderRepository orderRepository;

    @Autowired private jakarta.persistence.EntityManager entityManager;

    private final List<String> firstSaveAttribution = new ArrayList<>();

    @BeforeEach
    void captureFirstSaves() {
        firstSaveAttribution.clear();
        doAnswer(invocation -> {
            Order order = invocation.getArgument(0);
            // 只记录首次插入（id 为空）的订单在 save 调用瞬间已有的归属字段
            if (order.getId() == null) {
                firstSaveAttribution.add(order.getStatus()
                        + "|" + order.getSide()
                        + "|" + order.getPositionEffect()
                        + "|" + order.getAllocationId()
                        + "|" + order.getTradeTaskId());
                entityManager.persist(order);
                return order;
            }
            return entityManager.merge(order);
        }).when(orderRepository).save(any(Order.class));
    }

    private record Fixture(
            User user,
            AuthUserPrincipal principal,
            Account account,
            String instrumentId,
            Strategy strategy,
            StrategySubscription subscription,
            TradeTask task,
            StrategyAllocation bucket) {
    }

    private Fixture fixture(String prefix, String mode) {
        Instant now = Instant.now();
        User user = userRepository.save(new User(
                UUID.randomUUID(), "timing-" + UUID.randomUUID() + "@test.local",
                "$2a$10$timingfixturehash000000000000000000000000000000000000",
                UserRole.USER, UserStatus.ACTIVE, 0, now, now));
        AuthUserPrincipal principal = new AuthUserPrincipal(
                user.getPublicId(), user.getId(), user.getRole(), user.getTokenVersion());
        Account account = accountRepository.save(new Account(
                UUID.randomUUID(), user.getId(), "PAPER", "CRYPTO", "USDT",
                new BigDecimal("100000"), "timing-" + prefix, now));
        String instrumentId = "BINANCE:SPOT:" + prefix
                + UUID.randomUUID().toString().substring(0, 6).toUpperCase();
        instrumentRepository.save(new Instrument(
                instrumentId, AssetClass.CRYPTO, "BINANCE", prefix + "USDT",
                "时机测试", prefix, "USDT", "SPOT", "ACTIVE", now, now));
        Strategy strategy = new Strategy(
                UUID.randomUUID(), user.getId(), "timing-strategy-" + UUID.randomUUID(), "CRYPTO",
                instrumentId, "1d", "ACTIVE", 0, null, now, now);
        strategy.setExecutionJson(ExecutionConfigFactory.defaultOff());
        strategy = strategyRepository.save(strategy);
        StrategyAllocation bucket = allocationRepository.save(StrategyAllocation.of(
                user.getId(), account.getId(), strategy.getId(), new BigDecimal("50000"), null));
        Map<String, Object> execution = new LinkedHashMap<>();
        execution.put("mode", mode);
        execution.put("accountPublicId", account.getPublicId().toString());
        execution.put("allocationPublicId", bucket.getPublicId().toString());
        execution.put("qty", "1");
        StrategySubscription subscription = subscriptionRepository.save(new StrategySubscription(
                UUID.randomUUID(), strategy.getId(), user.getId(), instrumentId, "1d",
                "ACTIVE", execution, now, now));
        TradeTask task = TradeTask.of(
                UUID.randomUUID(), user.getId(), "timing-task-" + prefix,
                account.getId(), strategy.getId(), subscription.getId(), instrumentId, "1d",
                new BigDecimal("50000"), TradeTask.MODE_AUTO, TradeTask.ORIGIN_MANUAL);
        task.setAllocationId(bucket.getId());
        task.setEnabled(true);
        task = tradeTaskRepository.save(task);
        // 1d bar 的收盘时点在未来，确保不被新鲜度 / 生效时间前置过滤
        BigDecimal close = new BigDecimal("100");
        Instant barOpen = now.minusSeconds(3600).truncatedTo(java.time.temporal.ChronoUnit.MINUTES);
        candleRepository.save(new Candle(
                instrumentId, "BINANCE", "1d", barOpen,
                close, close.add(BigDecimal.ONE), close.subtract(BigDecimal.ONE), close,
                new BigDecimal("100"), "TEST", now, now));
        return new Fixture(user, principal, account, instrumentId, strategy, subscription, task, bucket);
    }

    private Position saveShare(Fixture f, String qty, String direction) {
        Position position = new Position(
                f.account().getId(), f.instrumentId(), new BigDecimal(qty), new BigDecimal("100"), null);
        position.setDirection(direction);
        position.setAllocationId(f.bucket().getId());
        position.setTradeTaskId(f.task().getId());
        return positionRepository.save(position);
    }

    private Signal signal(Fixture f, String side) {
        long maxId = signalRepository.findFirstByOrderByIdDesc().map(Signal::getId).orElse(0L);
        ExecutionTaskCursor cursor = cursorRepository.findById(SignalPlanPoller.CURSOR_NAME)
                .orElseGet(() -> ExecutionTaskCursor.of(SignalPlanPoller.CURSOR_NAME, 0L));
        cursor.advance(maxId);
        cursorRepository.save(cursor);
        Instant barOpen = Instant.now().minusSeconds(3600)
                .truncatedTo(java.time.temporal.ChronoUnit.MINUTES);
        return signalRepository.save(new Signal(
                f.strategy().getId(), null, f.subscription().getId(), f.instrumentId(),
                "1d", side, new BigDecimal("1"), barOpen,
                Map.of("stop", side.equals("SELL") ? "110" : "90", "target",
                        side.equals("SELL") ? "70" : "130", "max_stop_pct", "0.5"),
                "timing-test", Instant.now()));
    }

    @Test
    void reversePreCloseSavesOrderWithOwnershipImmediately() {
        Fixture f = fixture("PRE", "PAPER");
        saveShare(f, "2", "LONG");
        signal(f, "SELL");

        poller.pollOnce();

        assertThat(firstSaveAttribution).hasSize(1);
        assertThat(firstSaveAttribution.get(0))
                .isEqualTo("NEW|SELL|CLOSE|" + f.bucket().getId() + "|" + f.task().getId());
    }

    @Test
    void planCloseOnlySavesOrderWithOwnershipImmediately() {
        Fixture f = fixture("CLO", "PAPER");
        Position share = saveShare(f, "2", "LONG");
        PositionPlan plan = PositionPlan.draft(
                f.user().getId(), f.account().getId(), f.instrumentId(), "PRICE",
                planInput("SHORT", "100", "110", "70"),
                "{\"qty\":\"5\",\"notional\":\"500\"}",
                "{\"allowed\":true,\"checks\":[],\"suggestions\":[]}");
        plan.setTradeTaskId(f.task().getId());
        plan.setAllocationId(f.bucket().getId());
        plan.moveTo(PositionPlan.Status.APPROVED);
        plan.setApprovedBy(f.user().getId());
        plan.setApprovedAt(Instant.now());
        plan.setExpiresAt(Instant.now().plusSeconds(3600));
        plan = planRepository.save(plan);
        String token = orderTokenStore.issue(
                f.user().getId(), f.account().getId(), f.instrumentId(), "SHORT",
                new BigDecimal("5"), new BigDecimal("100"));

        planService.execute(f.principal(), plan.getPublicId().toString(), token);

        assertThat(firstSaveAttribution).hasSize(1);
        assertThat(firstSaveAttribution.get(0))
                .isEqualTo("NEW|SELL|CLOSE|" + f.bucket().getId() + "|" + f.task().getId());
        assertThat(share.getId()).isNotNull();
    }

    @Test
    void planOpenSavesOrderWithOwnershipImmediately() {
        Fixture f = fixture("OPE", "PAPER");
        PositionPlan plan = PositionPlan.draft(
                f.user().getId(), f.account().getId(), f.instrumentId(), "PRICE",
                planInput("LONG", "100", "90", "130"),
                "{\"qty\":\"1\",\"notional\":\"100\"}",
                "{\"allowed\":true,\"checks\":[],\"suggestions\":[]}");
        plan.setTradeTaskId(f.task().getId());
        plan.setAllocationId(f.bucket().getId());
        plan.moveTo(PositionPlan.Status.APPROVED);
        plan.setApprovedBy(f.user().getId());
        plan.setApprovedAt(Instant.now());
        plan.setExpiresAt(Instant.now().plusSeconds(3600));
        plan = planRepository.save(plan);
        String token = orderTokenStore.issue(
                f.user().getId(), f.account().getId(), f.instrumentId(), "LONG",
                new BigDecimal("1"), new BigDecimal("100"));

        planService.execute(f.principal(), plan.getPublicId().toString(), token);

        assertThat(firstSaveAttribution).hasSize(1);
        assertThat(firstSaveAttribution.get(0))
                .isEqualTo("NEW|BUY|OPEN|" + f.bucket().getId() + "|" + f.task().getId());
    }

    @Test
    void disableCloseSavesOrderWithOwnershipImmediately() {
        Fixture f = fixture("DIS", "PAPER");
        saveShare(f, "3", "LONG");

        tradeTaskService.disable(f.principal(), f.task().getPublicId().toString(), true);

        // 停用时可能先保存被撤销的 NEW 单（这里没有），再保存平仓单
        String closeSave = firstSaveAttribution.stream()
                .filter(s -> s.contains("|SELL|CLOSE|"))
                .findFirst()
                .orElseThrow(() -> new AssertionError("未捕获平仓单首次保存: " + firstSaveAttribution));
        assertThat(closeSave)
                .isEqualTo("NEW|SELL|CLOSE|" + f.bucket().getId() + "|" + f.task().getId());
    }

    private static String planInput(String side, String entry, String stop, String target) {
        return "{\"instrumentId\":\"BINANCE:SPOT:TIM\",\"equity\":\"100000\","
                + "\"leverage\":1,\"side\":\"" + side + "\",\"stopMode\":\"PRICE\","
                + "\"entry\":\"" + entry + "\",\"stop\":\"" + stop + "\",\"target\":\"" + target + "\","
                + "\"period\":\"INTRADAY\",\"riskLevel\":\"MEDIUM\"}";
    }
}
