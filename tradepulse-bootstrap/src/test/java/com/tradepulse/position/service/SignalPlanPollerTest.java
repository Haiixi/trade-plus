package com.tradepulse.position.service;

import static org.assertj.core.api.Assertions.assertThat;

import java.math.BigDecimal;
import java.time.Instant;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.UUID;

import org.junit.jupiter.api.AfterAll;
import org.junit.jupiter.api.BeforeAll;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.TestInstance;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.test.util.ReflectionTestUtils;
import org.springframework.transaction.support.TransactionTemplate;

import com.tradepulse.book.domain.Book;
import com.tradepulse.book.repo.BookRepository;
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
import com.tradepulse.position.domain.ExecutionMode;
import com.tradepulse.position.domain.ExecutionTaskCursor;
import com.tradepulse.position.domain.PositionPlan;
import com.tradepulse.position.domain.ShadowOrder;
import com.tradepulse.position.domain.StrategyAllocation;
import com.tradepulse.position.repo.ExecutionModeRepository;
import com.tradepulse.position.repo.ExecutionTaskCursorRepository;
import com.tradepulse.position.repo.PositionPlanRepository;
import com.tradepulse.position.repo.ShadowOrderRepository;
import com.tradepulse.auth.domain.User;
import com.tradepulse.auth.domain.UserRole;
import com.tradepulse.auth.domain.UserStatus;
import com.tradepulse.auth.repo.UserRepository;
import com.tradepulse.strategy.domain.Signal;
import com.tradepulse.strategy.domain.Strategy;
import com.tradepulse.strategy.repo.SignalRepository;
import com.tradepulse.strategy.repo.StrategyRepository;
import com.tradepulse.strategy.support.ExecutionConfigFactory;
import com.tradepulse.subscription.domain.StrategySubscription;
import com.tradepulse.subscription.repo.StrategySubscriptionRepository;
import com.tradepulse.trade.domain.TradeTask;
import com.tradepulse.trade.repo.TradeTaskRepository;
import com.tradepulse.zone.domain.Zone;
import com.tradepulse.zone.repo.ZoneRepository;

/**
 * 信号 → 计划 → 执行模式派发（需求 §15.3 D6/D7/Q7）。
 * 测试上下文里轮询器默认关闭（见 test resources），这里直接调 {@link #poller#pollOnce()}。
 */
@SpringBootTest
@TestInstance(TestInstance.Lifecycle.PER_CLASS)
class SignalPlanPollerTest {

    /**
     * 独占用户（不复用共享种子用户）：本类直连 repository 造的策略 / 订阅 / 信号（含无版本行的策略）
     * 只归属该用户，@BeforeAll / @AfterAll 前后清理，不污染共享库、不影响其它测试类。
     */
    private static final String CLASS_EMAIL = "signal-plan-poller@test.local";

    @Autowired
    private SignalPlanPoller poller;

    @Autowired
    private UserRepository userRepository;

    @Autowired
    private TransactionTemplate transactionTemplate;

    @Autowired
    private jakarta.persistence.EntityManager entityManager;

    @Autowired
    private AccountRepository accountRepository;

    @Autowired
    private InstrumentRepository instrumentRepository;

    @Autowired
    private CandleRepository candleRepository;

    @Autowired
    private StrategyRepository strategyRepository;

    @Autowired
    private SignalRepository signalRepository;

    @Autowired
    private StrategySubscriptionRepository subscriptionRepository;

    @Autowired
    private BookRepository bookRepository;

    @Autowired
    private PositionPlanRepository planRepository;

    @Autowired
    private ShadowOrderRepository shadowOrderRepository;

    @Autowired
    private ExecutionModeRepository executionModeRepository;

    @Autowired
    private OrderRepository orderRepository;

    @Autowired
    private com.tradepulse.paper.repo.PositionRepository positionRepository;

    @Autowired
    private com.tradepulse.position.repo.StrategyAllocationRepository allocationRepository;

    @Autowired
    private ExecutionTaskCursorRepository cursorRepository;

    @Autowired
    private ZoneRepository zoneRepository;

    @Autowired
    private com.tradepulse.marketdata.repo.InstrumentTradingFilterRepository tradingFilterRepository;

    @Autowired
    private TradeTaskRepository tradeTaskRepository;

    @Autowired
    private tools.jackson.databind.json.JsonMapper jsonMapper;

    // —— 场景 1：PAPER 订阅 + 账户无模式行（MANUAL）→ 一份 DRAFT 计划 + 一条 MANUAL 影子；幂等 ——

    @Test
    void paperSubscriptionWithoutModeRowCreatesDraftPlanAndManualShadowIdempotently() {
        Long userId = seedUserId();
        Account account = newAccount(userId);
        String instrumentId = ensureCryptoInstrument("SPP");
        Strategy strategy = newStrategy(userId, instrumentId, "1d");
        StrategySubscription subscription = newSubscription(
                strategy, userId, instrumentId, "1d", paperExecution(account));
        Candle bar = seedBar(instrumentId, "1d", 100);
        // 游标先行置于当前最大信号 id：模拟已部署系统，避免本测试首轮触发游标初始化而跳过新信号
        freshCursorAtHead();
        Signal signal = newSignal(strategy.getId(), subscription.getId(), instrumentId, "1d",
                "BUY", bar.getOpenTime(), Map.of("stop", "90", "target", "130"));

        poller.pollOnce();

        List<PositionPlan> plans = plansOfSignal(signal.getId());
        assertThat(plans).hasSize(1);
        PositionPlan plan = plans.get(0);
        assertThat(plan.getStatus()).isEqualTo(PositionPlan.Status.DRAFT.name());
        assertThat(plan.getOrigin()).isEqualTo(PositionPlan.Origin.SIGNAL.name());
        assertThat(plan.getExecutionMode()).isEqualTo("PAPER");
        assertThat(plan.getSignalId()).isEqualTo(signal.getId());
        assertThat(plan.getStrategyId()).isEqualTo(strategy.getId());
        assertThat(plan.getSubscriptionId()).isEqualTo(subscription.getId());
        assertThat(plan.getInput()).isNotBlank();
        assertThat(plan.getComputed()).isNotBlank();
        assertThat(plan.getVerdict()).isNotBlank();
        assertThat(plan.getInput()).contains("\"period\": \"SWING\"");

        List<ShadowOrder> shadows = shadowsOfSignal(signal.getId());
        assertThat(shadows).hasSize(1);
        ShadowOrder shadow = shadows.get(0);
        assertThat(shadow.getReason()).isEqualTo(ShadowOrder.Reason.MANUAL.name());
        assertThat(shadow.getStatus()).isEqualTo(ShadowOrder.Status.OPEN.name());
        assertThat(shadow.getPlanId()).isEqualTo(plan.getId());
        assertThat(shadow.getQuantity()).isNotNull();
        assertThat(shadow.getNotional()).isNotNull();

        // 幂等：再跑一轮仍是同一份计划与影子
        poller.pollOnce();
        assertThat(plansOfSignal(signal.getId())).hasSize(1);
        assertThat(shadowsOfSignal(signal.getId())).hasSize(1);
    }

    // —— 场景 1b：信号引用区域 → 计划落库 zone_id / stop_source=ZONE，止损取区域外沿 ——

    @Test
    void zoneSignalPlanKeepsZoneReferenceAndZoneStopSource() {
        Long userId = seedUserId();
        Account account = newAccount(userId);
        String instrumentId = ensureCryptoInstrument("SPZ");
        Strategy strategy = newStrategy(userId, instrumentId, "1d");
        StrategySubscription subscription = newSubscription(
                strategy, userId, instrumentId, "1d", paperExecution(account));
        Candle bar = seedBar(instrumentId, "1d", 100);
        freshCursorAtHead();
        UUID zonePublicId = UUID.randomUUID();
        newZone(zonePublicId, instrumentId, "1d", "BULL", "ACTIVE");
        Map<String, Object> payload = new LinkedHashMap<>();
        payload.put("stop", "94.5");
        payload.put("target", "113.75");
        payload.put("zone_id", zonePublicId.toString());
        payload.put("zoneTop", "98");
        payload.put("zoneBottom", "95");
        payload.put("atr", "2");
        Signal signal = newSignal(strategy.getId(), subscription.getId(), instrumentId, "1d",
                "BUY", bar.getOpenTime(), payload);

        poller.pollOnce();

        List<PositionPlan> plans = plansOfSignal(signal.getId());
        assertThat(plans).hasSize(1);
        PositionPlan plan = plans.get(0);
        assertThat(plan.getStopMode()).isEqualTo("ZONE");
        assertThat(plan.getStopSource()).isEqualTo("ZONE");
        assertThat(plan.getZonePublicId()).isEqualTo(zonePublicId);
        assertThat(plan.getInput()).contains("\"zoneTop\": \"98.0\"");
        assertThat(plan.getInput()).contains("\"zoneBottom\": \"95.0\"");
        assertThat(plan.getInput()).contains("\"stopSource\": \"ZONE\"");
        // ATR 2 / 区域高 3 → buffer=max(0.5,0.3)=0.5；LONG 止损 = 95 - 0.5。
        assertThat(plan.getInput()).contains("\"stop\": \"94.5\"");
    }

    // —— 场景 1c：区域已失效 → PLAN_REJECTED 影子，原因码 ZONE_INVALIDATED ——

    @Test
    void invalidatedZoneSignalRecordsStructuredRejection() {
        Long userId = seedUserId();
        Account account = newAccount(userId);
        String instrumentId = ensureCryptoInstrument("SSZ");
        Strategy strategy = newStrategy(userId, instrumentId, "1d");
        StrategySubscription subscription = newSubscription(
                strategy, userId, instrumentId, "1d", paperExecution(account));
        Candle bar = seedBar(instrumentId, "1d", 100);
        freshCursorAtHead();
        UUID zonePublicId = UUID.randomUUID();
        newZone(zonePublicId, instrumentId, "1d", "BULL", "INVALIDATED");
        Map<String, Object> payload = new LinkedHashMap<>();
        payload.put("stop", "94.5");
        payload.put("target", "113.75");
        payload.put("zone_id", zonePublicId.toString());
        payload.put("zoneTop", "98");
        payload.put("zoneBottom", "95");
        Signal signal = newSignal(strategy.getId(), subscription.getId(), instrumentId, "1d",
                "BUY", bar.getOpenTime(), payload);

        poller.pollOnce();

        assertThat(plansOfSignal(signal.getId())).isEmpty();
        List<ShadowOrder> shadows = shadowsOfSignal(signal.getId());
        assertThat(shadows).hasSize(1);
        assertThat(shadows.get(0).getReason()).isEqualTo(ShadowOrder.Reason.PLAN_REJECTED.name());
        assertThat(shadows.get(0).getReasonDetail()).contains("ZONE_INVALIDATED");
    }

    // —— 场景 1d：MTF 冲突 → PLAN_REJECTED 影子，原因码 MTF_CONFLICT ——

    @Test
    void mtfConflictSignalRecordsStructuredRejection() {
        Long userId = seedUserId();
        Account account = newAccount(userId);
        String instrumentId = ensureCryptoInstrument("SSM");
        Strategy strategy = newStrategy(userId, instrumentId, "1d");
        StrategySubscription subscription = newSubscription(
                strategy, userId, instrumentId, "1d", paperExecution(account));
        Candle bar = seedBar(instrumentId, "1d", 100);
        freshCursorAtHead();
        Map<String, Object> payload = new LinkedHashMap<>();
        payload.put("stop", "90");
        payload.put("target", "130");
        payload.put("trend_state", Map.of("exec", "BULL", "htf", "BEAR"));
        Signal signal = newSignal(strategy.getId(), subscription.getId(), instrumentId, "1d",
                "BUY", bar.getOpenTime(), payload);

        poller.pollOnce();

        assertThat(plansOfSignal(signal.getId())).isEmpty();
        List<ShadowOrder> shadows = shadowsOfSignal(signal.getId());
        assertThat(shadows).hasSize(1);
        assertThat(shadows.get(0).getReason()).isEqualTo(ShadowOrder.Reason.PLAN_REJECTED.name());
        assertThat(shadows.get(0).getReasonDetail()).contains("MTF_CONFLICT");
    }

    // —— 场景 1e：单订阅每日 3 条上限 → 第 4 条只记 PLAN_REJECTED 影子 ——

    @Test
    void dailySignalCapRejectsFourthSignalWithShadow() {
        Long userId = seedUserId();
        Account account = newAccount(userId);
        String instrumentId = ensureCryptoInstrument("DS1");
        Strategy strategy = newStrategy(userId, instrumentId, "1m");
        StrategySubscription subscription = newSubscription(
                strategy, userId, instrumentId, "1m", paperExecution(account));
        Instant base = Instant.now().truncatedTo(java.time.temporal.ChronoUnit.DAYS);
        // 夹具修正（R2-1）：新鲜度改为按 bar 收盘时点判，bar 必须刚收盘（收盘 ≈ now）才能通过；
        // 每天 00:00 起 4 根 1m bar 的收盘都在 04:00 前，会整体陈旧。改为「当前分钟往前 3 分钟」的
        // 连续 4 根，既保持同一自然日的「日上限」语义，又让 4 根 bar 的收盘都落在 now 附近。
        Instant lastMinute = Instant.now().truncatedTo(java.time.temporal.ChronoUnit.MINUTES);
        base = lastMinute.minusSeconds(180);
        if (base.isBefore(Instant.now().truncatedTo(java.time.temporal.ChronoUnit.DAYS))) {
            // 跨日边界（UTC 00:00–00:04 运行）：退回当日 00:00，保证 4 根 bar 仍属同一自然日
            base = Instant.now().truncatedTo(java.time.temporal.ChronoUnit.DAYS);
        }
        freshCursorAtHead();
        List<Signal> signals = new java.util.ArrayList<>();
        for (int i = 0; i < 4; i++) {
            Instant barTime = base.plusSeconds(60L * i);
            seedBarAt(instrumentId, "1m", 100, barTime);
            signals.add(newSignal(strategy.getId(), subscription.getId(), instrumentId, "1m",
                    "BUY", barTime, Map.of("stop", "90", "target", "130")));
        }

        poller.pollOnce();

        long plans = planRepository.findAll().stream()
                .filter(plan -> subscription.getId().equals(plan.getSubscriptionId()))
                .count();
        assertThat(plans).isEqualTo(3);
        assertThat(plansOfSignal(signals.get(3).getId())).isEmpty();
        List<ShadowOrder> shadows = shadowsOfSignal(signals.get(3).getId());
        assertThat(shadows).hasSize(1);
        assertThat(shadows.get(0).getReason()).isEqualTo(ShadowOrder.Reason.PLAN_REJECTED.name());
        assertThat(shadows.get(0).getReasonDetail()).contains("DAILY_SIGNAL_LIMIT");
    }

    // —— 场景 2：账户模式 AUTO → 计划 EXECUTED；订单 auto_executed + strategy_id；无影子 ——

    @Test
    void autoAccountExecutesSignalPlanWithStrategyAttributionAndNoShadow() {
        Long userId = seedUserId();
        Account account = newAccount(userId);
        String instrumentId = ensureCryptoInstrument("SPA");
        saveMode(account, null, null, ExecutionMode.Mode.AUTO, null);
        Strategy strategy = newStrategy(userId, instrumentId, "1d");
        StrategySubscription subscription = newSubscription(
                strategy, userId, instrumentId, "1d", paperExecution(account));
        Candle bar = seedBar(instrumentId, "1d", 100);
        // 游标先行置于当前最大信号 id：模拟已部署系统，避免本测试首轮触发游标初始化而跳过新信号
        freshCursorAtHead();
        // 止损距离 20（SWING 风险 3% → 名义 ≈1500 < 卫星层 30% 额度 3000），避免分仓硬顶拦截
        Signal signal = newSignal(strategy.getId(), subscription.getId(), instrumentId, "1d",
                "BUY", bar.getOpenTime(), Map.of("stop", "80", "target", "130"));

        poller.pollOnce();

        List<PositionPlan> plans = plansOfSignal(signal.getId());
        assertThat(plans).hasSize(1);
        PositionPlan plan = plans.get(0);
        assertThat(plan.getStatus()).isEqualTo(PositionPlan.Status.EXECUTED.name());
        assertThat(plan.getAutoAttemptedAt()).isNotNull();
        assertThat(plan.getOrderPublicId()).isNotNull();
        Order order = orderRepository.findByPublicId(plan.getOrderPublicId()).orElseThrow();
        assertThat(order.isAutoExecuted()).isTrue();
        assertThat(order.getStrategyId()).isEqualTo(strategy.getId());
        assertThat(shadowsOfSignal(signal.getId())).isEmpty();
    }

    // —— 场景 2b：B22 反向平仓覆盖多个非默认资金桶 → 每笔平仓单落在各自桶 ——

    @Test
    void closeOppositeLongKeepsEachBucketOnItsCloseOrder() {
        Long userId = seedUserId();
        Account account = newAccount(userId);
        String instrumentId = ensureCryptoInstrument("SPC");
        Strategy strategy = newStrategy(userId, instrumentId, "1d");
        StrategySubscription subscription = newSubscription(
                strategy, userId, instrumentId, "1d", paperExecution(account));
        Candle bar = seedBar(instrumentId, "1d", 100);
        freshCursorAtHead();

        // 同一标的两行多头分属两个非默认资金桶（卖出信号的反向旧仓）；桶按「账户 × 策略」唯一，
        // 第二个桶挂到另一条策略上（平仓链路只按账户 + 桶定位，不关心桶归属的策略）
        Strategy otherStrategy = newStrategy(userId, instrumentId, "1d");
        StrategyAllocation firstBucket = allocationRepository.save(StrategyAllocation.of(
                userId, account.getId(), strategy.getId(), new BigDecimal("5000"), null));
        StrategyAllocation secondBucket = allocationRepository.save(StrategyAllocation.of(
                userId, account.getId(), otherStrategy.getId(), new BigDecimal("5000"), null));
        Position firstRow = new Position(
                account.getId(), instrumentId, new BigDecimal("2"), new BigDecimal("100"), null);
        firstRow.setDirection("LONG");
        firstRow.setAllocationId(firstBucket.getId());
        positionRepository.save(firstRow);
        Position secondRow = new Position(
                account.getId(), instrumentId, new BigDecimal("3"), new BigDecimal("100"), null);
        secondRow.setDirection("LONG");
        secondRow.setAllocationId(secondBucket.getId());
        positionRepository.save(secondRow);

        Signal signal = newSignal(strategy.getId(), subscription.getId(), instrumentId, "1d",
                "SELL", bar.getOpenTime(), Map.of("stop", "110", "target", "70"));

        poller.pollOnce();

        // B22 每行各发一笔平仓单：SELL / LONG / CLOSE，且 allocationId 等于被平持仓所在桶
        List<Order> closes = orderRepository.findByAccountIdAndInstrumentIdAndDirectionAndStatus(
                account.getId(), instrumentId, "LONG", "NEW");
        assertThat(closes).hasSize(2);
        assertThat(closes).allSatisfy(order -> {
            assertThat(order.getSide()).isEqualTo("SELL");
            assertThat(order.getDirection()).isEqualTo("LONG");
            assertThat(order.getPositionEffect()).isEqualTo("CLOSE");
        });
        assertThat(closes).extracting(Order::getAllocationId)
                .containsExactlyInAnyOrder(firstBucket.getId(), secondBucket.getId());
    }

    // —— 场景 2c（V66 D3）：反向预平只平本交易份额 ——

    @Test
    void closeOppositeLongOnlyClosesOwnTradeShare() {
        Long userId = seedUserId();
        Account account = newAccount(userId);
        String instrumentId = ensureCryptoInstrument("SPD");
        Strategy strategy = newStrategy(userId, instrumentId, "1d");
        StrategySubscription subscription = newSubscription(
                strategy, userId, instrumentId, "1d", paperExecution(account));
        TradeTask taskA = saveTradeTask(userId, account, strategy, subscription, instrumentId);
        Strategy otherStrategy = newStrategy(userId, instrumentId, "1d");
        StrategySubscription otherSubscription = newSubscription(
                otherStrategy, userId, instrumentId, "1d", ExecutionConfigFactory.defaultOff());
        TradeTask taskB = saveTradeTask(userId, account, otherStrategy, otherSubscription, instrumentId);
        StrategyAllocation bucket = allocationRepository.save(StrategyAllocation.of(
                userId, account.getId(), strategy.getId(), new BigDecimal("5000"), null));
        Candle bar = seedBar(instrumentId, "1d", 100);
        freshCursorAtHead();

        Position rowA = new Position(
                account.getId(), instrumentId, new BigDecimal("2"), new BigDecimal("100"), null);
        rowA.setDirection("LONG");
        rowA.setAllocationId(bucket.getId());
        rowA.setTradeTaskId(taskA.getId());
        rowA = positionRepository.save(rowA);
        Position rowB = new Position(
                account.getId(), instrumentId, new BigDecimal("5"), new BigDecimal("100"), null);
        rowB.setDirection("LONG");
        rowB.setAllocationId(bucket.getId());
        rowB.setTradeTaskId(taskB.getId());
        rowB = positionRepository.save(rowB);

        Signal signal = newSignal(strategy.getId(), subscription.getId(), instrumentId, "1d",
                "SELL", bar.getOpenTime(), Map.of("stop", "110", "target", "70"));

        poller.pollOnce();

        List<Order> closes = orderRepository.findByAccountIdAndInstrumentIdAndDirectionAndStatus(
                account.getId(), instrumentId, "LONG", "NEW");
        assertThat(closes).hasSize(1);
        Order close = closes.get(0);
        assertThat(close.getSide()).isEqualTo("SELL");
        assertThat(close.getDirection()).isEqualTo("LONG");
        assertThat(close.getPositionEffect()).isEqualTo("CLOSE");
        assertThat(close.getQuantity()).isEqualByComparingTo("2");
        assertThat(close.getAllocationId()).isEqualTo(bucket.getId());
        assertThat(close.getTradeTaskId()).isEqualTo(taskA.getId());
        assertThat(orderRepository.findByTradeTaskId(taskB.getId())).isEmpty();
        // 预平不成交：两行持仓数量不变（B 未被碰）
        assertThat(positionRepository.findById(rowA.getId()).orElseThrow().getQuantity())
                .isEqualByComparingTo("2");
        assertThat(positionRepository.findById(rowB.getId()).orElseThrow().getQuantity())
                .isEqualByComparingTo("5");
    }

    @Test
    void closeOppositeLongWithoutOwnShareLeavesOtherTradeAndUnownedRows() {
        Long userId = seedUserId();
        Account account = newAccount(userId);
        String instrumentId = ensureCryptoInstrument("SPE");
        Strategy strategy = newStrategy(userId, instrumentId, "1d");
        StrategySubscription subscription = newSubscription(
                strategy, userId, instrumentId, "1d", paperExecution(account));
        TradeTask taskA = saveTradeTask(userId, account, strategy, subscription, instrumentId);
        Strategy otherStrategy = newStrategy(userId, instrumentId, "1d");
        StrategySubscription otherSubscription = newSubscription(
                otherStrategy, userId, instrumentId, "1d", ExecutionConfigFactory.defaultOff());
        TradeTask taskB = saveTradeTask(userId, account, otherStrategy, otherSubscription, instrumentId);
        StrategyAllocation bucket = allocationRepository.save(StrategyAllocation.of(
                userId, account.getId(), strategy.getId(), new BigDecimal("5000"), null));
        Candle bar = seedBar(instrumentId, "1d", 100);
        freshCursorAtHead();

        Position rowB = new Position(
                account.getId(), instrumentId, new BigDecimal("5"), new BigDecimal("100"), null);
        rowB.setDirection("LONG");
        rowB.setAllocationId(bucket.getId());
        rowB.setTradeTaskId(taskB.getId());
        rowB = positionRepository.save(rowB);
        Position unowned = new Position(
                account.getId(), instrumentId, new BigDecimal("3"), new BigDecimal("100"), null);
        unowned.setDirection("LONG");
        unowned.setAllocationId(bucket.getId());
        unowned = positionRepository.save(unowned);

        Signal signal = newSignal(strategy.getId(), subscription.getId(), instrumentId, "1d",
                "SELL", bar.getOpenTime(), Map.of("stop", "110", "target", "70"));

        poller.pollOnce();

        // A 没有反向份额：不产生任何平仓单，B 行与无归属行不变；计划按原有规则生成
        assertThat(orderRepository.findByAccountIdAndInstrumentIdAndDirectionAndStatus(
                account.getId(), instrumentId, "LONG", "NEW")).isEmpty();
        assertThat(orderRepository.findByTradeTaskId(taskA.getId())).isEmpty();
        assertThat(positionRepository.findById(rowB.getId()).orElseThrow().getQuantity())
                .isEqualByComparingTo("5");
        assertThat(positionRepository.findById(unowned.getId()).orElseThrow().getQuantity())
                .isEqualByComparingTo("3");
        assertThat(plansOfSignal(signal.getId())).hasSize(1);
    }

    @Test
    void closeOppositeLongDoesNotDuplicateOwnPendingCloseOrder() {
        Long userId = seedUserId();
        Account account = newAccount(userId);
        String instrumentId = ensureCryptoInstrument("SPF");
        Strategy strategy = newStrategy(userId, instrumentId, "1d");
        StrategySubscription subscription = newSubscription(
                strategy, userId, instrumentId, "1d", paperExecution(account));
        TradeTask taskA = saveTradeTask(userId, account, strategy, subscription, instrumentId);
        StrategyAllocation bucket = allocationRepository.save(StrategyAllocation.of(
                userId, account.getId(), strategy.getId(), new BigDecimal("5000"), null));
        Candle bar = seedBar(instrumentId, "1d", 100);
        freshCursorAtHead();

        Position rowA = new Position(
                account.getId(), instrumentId, new BigDecimal("2"), new BigDecimal("100"), null);
        rowA.setDirection("LONG");
        rowA.setAllocationId(bucket.getId());
        rowA.setTradeTaskId(taskA.getId());
        rowA = positionRepository.save(rowA);
        Order pending = new Order(
                UUID.randomUUID(), account.getId(), instrumentId, "SELL",
                new BigDecimal("2"), new BigDecimal("100"), "NEW", "PAPER",
                "own-pending-close-" + UUID.randomUUID(), Instant.now(), Instant.now());
        pending.setDirection("LONG");
        pending.setPositionEffect("CLOSE");
        pending.setAllocationId(bucket.getId());
        pending.setTradeTaskId(taskA.getId());
        orderRepository.save(pending);

        Signal signal = newSignal(strategy.getId(), subscription.getId(), instrumentId, "1d",
                "SELL", bar.getOpenTime(), Map.of("stop", "110", "target", "70"));

        poller.pollOnce();

        // 本交易自己的待成交平仓单已存在：不重复下单
        assertThat(orderRepository.findByAccountIdAndInstrumentIdAndDirectionAndStatus(
                account.getId(), instrumentId, "LONG", "NEW")).hasSize(1);
        assertThat(positionRepository.findById(rowA.getId()).orElseThrow().getQuantity())
                .isEqualByComparingTo("2");
    }

    // —— 场景 3：订阅 mode = OFF → 无计划、无影子 ——

    @Test
    void offSubscriptionCreatesNothing() {
        Long userId = seedUserId();
        Account account = newAccount(userId);
        String instrumentId = ensureCryptoInstrument("SPO");
        Strategy strategy = newStrategy(userId, instrumentId, "1d");
        newSubscription(strategy, userId, instrumentId, "1d", ExecutionConfigFactory.defaultOff());
        Candle bar = seedBar(instrumentId, "1d", 100);
        // 游标先行置于当前最大信号 id：模拟已部署系统，避免本测试首轮触发游标初始化而跳过新信号
        freshCursorAtHead();
        Signal signal = newSignal(strategy.getId(), null, instrumentId, "1d",
                "BUY", bar.getOpenTime(), Map.of("stop", "90", "target", "130"));

        poller.pollOnce();

        assertThat(plansOfSignal(signal.getId())).isEmpty();
        assertThat(shadowsOfSignal(signal.getId())).isEmpty();
        assertThat(cursorRepository.findById(SignalPlanPoller.CURSOR_NAME).orElseThrow().getLastId())
                .isGreaterThanOrEqualTo(signal.getId());
    }

    // —— 场景 4：融合信号 + executionEnabled 组合 → 计划带 bookId ——

    @Test
    void bookSignalCreatesPlanWithBookAttribution() {
        Long userId = seedUserId();
        Account account = newAccount(userId);
        String instrumentId = ensureCryptoInstrument("SPB");
        Book book = newBook(userId, account);
        Candle bar = seedBar(instrumentId, "1d", 100);
        // 游标先行置于当前最大信号 id：模拟已部署系统，避免本测试首轮触发游标初始化而跳过新信号
        freshCursorAtHead();
        Signal signal = newSignal(null, instrumentId, "1d", "SELL", bar.getOpenTime(),
                Map.of("stop", "110", "target", "80"), book.getId());

        poller.pollOnce();

        List<PositionPlan> plans = plansOfSignal(signal.getId());
        assertThat(plans).hasSize(1);
        PositionPlan plan = plans.get(0);
        assertThat(plan.getBookId()).isEqualTo(book.getId());
        assertThat(plan.getStrategyId()).isNull();
        assertThat(plan.getSubscriptionId()).isNull();
        assertThat(plan.getInput()).contains("\"side\": \"SHORT\"");
        // 融合信号无执行模式行 → MANUAL：计划停 DRAFT 并记影子
        assertThat(plan.getStatus()).isEqualTo(PositionPlan.Status.DRAFT.name());
        assertThat(shadowsOfSignal(signal.getId())).hasSize(1);
    }

    // —— 场景 5：LIVE 上下文 → 只有 LIVE_NOT_SUPPORTED 影子，无计划 ——

    @Test
    void liveContextRecordsShadowOnlyWithoutPlan() {
        Long userId = seedUserId();
        Account account = newAccount(userId);
        String instrumentId = ensureCryptoInstrument("SPL");
        Strategy strategy = newStrategy(userId, instrumentId, "1d");
        Map<String, Object> live = new LinkedHashMap<>(paperExecution(account));
        live.put("mode", "LIVE");
        live.put("connectionPublicId", UUID.randomUUID().toString());
        newSubscription(strategy, userId, instrumentId, "1d", live);
        Candle bar = seedBar(instrumentId, "1d", 100);
        // 游标先行置于当前最大信号 id：模拟已部署系统，避免本测试首轮触发游标初始化而跳过新信号
        freshCursorAtHead();
        Signal signal = newSignal(strategy.getId(), null, instrumentId, "1d",
                "BUY", bar.getOpenTime(), Map.of("stop", "90", "target", "130"));

        poller.pollOnce();

        assertThat(plansOfSignal(signal.getId())).isEmpty();
        List<ShadowOrder> shadows = shadowsOfSignal(signal.getId());
        assertThat(shadows).hasSize(1);
        assertThat(shadows.get(0).getReason())
                .isEqualTo(ShadowOrder.Reason.LIVE_NOT_SUPPORTED.name());
        assertThat(shadows.get(0).getEntryPrice().compareTo(bar.getClose())).isZero();
    }

    // —— 场景 6：信号 bar 收盘早于 max-age（补写时间不重置有效期）→ 跳过 ——

    @Test
    void staleSignalIsSkipped() {
        Long userId = seedUserId();
        Account account = newAccount(userId);
        String instrumentId = ensureCryptoInstrument("SPS");
        Strategy strategy = newStrategy(userId, instrumentId, "1d");
        newSubscription(strategy, userId, instrumentId, "1d", paperExecution(account));
        // 夹具修正（R2-1）：新鲜度改按 bar 收盘时点判。补写信号写库时间仍是 now，
        // 但该 1d bar 的收盘时点（open + 1d）已是 10 分钟前 → 按新口径应判陈旧。
        Instant barTime = Instant.now().minusSeconds(86400 + 600)
                .truncatedTo(java.time.temporal.ChronoUnit.MINUTES);
        Candle bar = seedBarAt(instrumentId, "1d", 100, barTime);
        // 游标先行置于当前最大信号 id：模拟已部署系统，避免本测试首轮触发游标初始化而跳过新信号
        freshCursorAtHead();
        Signal signal = newSignal(strategy.getId(), null, instrumentId, "1d",
                "BUY", bar.getOpenTime(), Map.of("stop", "90", "target", "130"));

        poller.pollOnce();

        assertThat(plansOfSignal(signal.getId())).isEmpty();
        assertThat(shadowsOfSignal(signal.getId())).isEmpty();
    }

    // —— 场景 7：游标首次初始化 → 不回放历史信号 ——

    @Test
    void firstPollInitializesCursorToMaxSignalIdWithoutReplay() {
        Long userId = seedUserId();
        String instrumentId = ensureCryptoInstrument("SPC");
        Strategy strategy = newStrategy(userId, instrumentId, "1d");
        Candle bar = seedBar(instrumentId, "1d", 100);
        // 库里「已有」的历史信号（无订阅、execution OFF，纵使被扫到也不会产生计划）
        Signal historical = newSignal(strategy.getId(), null, instrumentId, "1d",
                "BUY", bar.getOpenTime(), Map.of("stop", "90"));
        historical.setCreatedAt(Instant.now().minusSeconds(10L * 24 * 3600));
        signalRepository.save(historical);

        cursorRepository.deleteAll();
        poller.pollOnce();

        ExecutionTaskCursor cursor = cursorRepository.findById(SignalPlanPoller.CURSOR_NAME).orElseThrow();
        assertThat(cursor.getLastId()).isEqualTo(historical.getId());
        assertThat(plansOfSignal(historical.getId())).isEmpty();
        assertThat(shadowsOfSignal(historical.getId())).isEmpty();
    }

    // —— 场景 8：DRAFT 超过 TTL → EXPIRED；手动计划不受影响 ——

    @Test
    void staleSignalDraftExpiresButManualPlanSurvives() {
        Long userId = seedUserId();
        Account account = newAccount(userId);
        String instrumentId = ensureCryptoInstrument("SPT");
        Strategy strategy = newStrategy(userId, instrumentId, "1d");
        StrategySubscription subscription = newSubscription(
                strategy, userId, instrumentId, "1d", paperExecution(account));
        Candle bar = seedBar(instrumentId, "1d", 100);
        // 游标先行置于当前最大信号 id：模拟已部署系统，避免本测试首轮触发游标初始化而跳过新信号
        freshCursorAtHead();
        Signal signal = newSignal(strategy.getId(), subscription.getId(), instrumentId, "1d",
                "BUY", bar.getOpenTime(), Map.of("stop", "90", "target", "130"));

        poller.pollOnce();
        PositionPlan plan = plansOfSignal(signal.getId()).get(0);
        // 信号计划 createdAt 拨到 TTL（默认 1440 分钟）之前
        plan.setCreatedAt(Instant.now().minusSeconds(1440L * 60 + 120));
        planRepository.save(plan);
        // 手动计划同样老旧：不应被信号 TTL 扫描波及
        PositionPlan manual = PositionPlan.draft(
                userId, account.getId(), instrumentId, "PRICE",
                "{\"instrumentId\":\"" + instrumentId + "\",\"side\":\"LONG\",\"period\":\"INTRADAY\"}",
                "{\"qty\":\"1\"}", "{\"allowed\":true}");
        manual.setCreatedAt(Instant.now().minusSeconds(1440L * 60 + 120));
        manual = planRepository.save(manual);

        poller.pollOnce();

        PositionPlan reloaded = planRepository.findById(plan.getId()).orElseThrow();
        assertThat(reloaded.getStatus()).isEqualTo(PositionPlan.Status.EXPIRED.name());
        assertThat(reloaded.getExecutionNote()).contains("信号计划超时未确认，已自动过期");
        assertThat(planRepository.findById(manual.getId()).orElseThrow().getStatus())
                .isEqualTo(PositionPlan.Status.DRAFT.name());
    }

    // —— 场景 9：取不到入场 K 线 → 不建计划、不抛异常、游标推进 ——

    @Test
    void missingEntryCandleSkipsSignalAndAdvancesCursor() {
        Long userId = seedUserId();
        Account account = newAccount(userId);
        String instrumentId = ensureCryptoInstrument("SPM");
        Strategy strategy = newStrategy(userId, instrumentId, "1d");
        StrategySubscription subscription = newSubscription(
                strategy, userId, instrumentId, "1d", paperExecution(account));
        // 游标先行置于当前最大信号 id：模拟已部署系统，避免本测试首轮触发游标初始化而跳过新信号
        freshCursorAtHead();
        Signal signal = newSignal(strategy.getId(), subscription.getId(), instrumentId, "1d",
                "BUY", Instant.now(), Map.of("stop", "90", "target", "130"));

        poller.pollOnce();

        assertThat(plansOfSignal(signal.getId())).isEmpty();
        assertThat(shadowsOfSignal(signal.getId())).isEmpty();
        assertThat(cursorRepository.findById(SignalPlanPoller.CURSOR_NAME).orElseThrow().getLastId())
                .isGreaterThanOrEqualTo(signal.getId());
    }

    // —— 场景 10：AUTO 但被拒 → 只尝试一次（auto_attempted_at 落库，重跑不重复） ——

    @Test
    void rejectedAutoExecutionIsAttemptedExactlyOnce() {
        Long userId = seedUserId();
        Account account = newAccount(userId);
        String instrumentId = ensureCryptoInstrument("SPR");
        // AUTO_LIMITED 单笔名义上限 1：必然被拒（触发 RISK_LIMIT_BREACH）
        saveMode(account, null, null, ExecutionMode.Mode.AUTO_LIMITED, new BigDecimal("1"));
        Strategy strategy = newStrategy(userId, instrumentId, "1d");
        StrategySubscription subscription = newSubscription(
                strategy, userId, instrumentId, "1d", paperExecution(account));
        Candle bar = seedBar(instrumentId, "1d", 100);
        // 游标先行置于当前最大信号 id：模拟已部署系统，避免本测试首轮触发游标初始化而跳过新信号
        freshCursorAtHead();
        Signal signal = newSignal(strategy.getId(), subscription.getId(), instrumentId, "1d",
                "BUY", bar.getOpenTime(), Map.of("stop", "90", "target", "130"));

        poller.pollOnce();

        PositionPlan plan = plansOfSignal(signal.getId()).get(0);
        assertThat(plan.getStatus()).isEqualTo(PositionPlan.Status.DRAFT.name());
        assertThat(plan.getAutoAttemptedAt()).isNotNull();
        List<ShadowOrder> shadows = shadowsOfSignal(signal.getId());
        assertThat(shadows).hasSize(1);
        assertThat(shadows.get(0).getReason()).isEqualTo(ShadowOrder.Reason.AUTO_REJECTED.name());
        assertThat(shadows.get(0).getReasonDetail()).isNotBlank();
        // A8：被拒原因也要写上计划本身（计划保持 DRAFT 可人工处理）
        assertThat(planRepository.findById(plan.getId()).orElseThrow().getExecutionNote())
                .startsWith("自动执行被拒：");

        // 再跑一轮：不重试（无第二条影子，auto_attempted_at 不变）
        poller.pollOnce();
        assertThat(shadowsOfSignal(signal.getId())).hasSize(1);
        assertThat(planRepository.findById(plan.getId()).orElseThrow().getAutoAttemptedAt())
                .isEqualTo(plan.getAutoAttemptedAt());
    }

    // —— A02：自动建单的计划费用按账户费率（PAPER，MANUAL 计划也落库计算） ——

    @Test
    void signalPlanFeesUseAccountFeeRate() {
        Long userId = seedUserId();
        Account account = newAccountWithFeeRate(userId, "0.001");
        String instrumentId = ensureCryptoInstrument("SPF");
        Strategy strategy = newStrategy(userId, instrumentId, "1d");
        StrategySubscription subscription = newSubscription(
                strategy, userId, instrumentId, "1d", paperExecution(account));
        Candle bar = seedBar(instrumentId, "1d", 100);
        freshCursorAtHead();
        Signal signal = newSignal(strategy.getId(), subscription.getId(), instrumentId, "1d",
                "BUY", bar.getOpenTime(), Map.of("stop", "90", "target", "130"));

        poller.pollOnce();

        PositionPlan plan = plansOfSignal(signal.getId()).get(0);
        // 输入 JSON 回显实际使用的费率；computed 的费用按该费率计算：
        // 风险 2% = 200 / 止损距离 10 = 20 手；有止盈时 fees =(入场名义 2000 + 离场名义 2600) × 0.001 = 4.6
        assertThat(plan.getInput()).contains("\"feeRate\": \"0.001\"");
        Map<?, ?> computed = jsonMap(plan.getComputed());
        assertThat(new BigDecimal(String.valueOf(computed.get("fees")))).isEqualByComparingTo("4.6");
    }

    // —— A08：自动建单的计划数量按规则行步长取整 ——

    @Test
    void signalPlanQtyRoundsByTradingFilterStep() {
        Long userId = seedUserId();
        Account account = newAccount(userId);
        String instrumentId = ensureCryptoInstrument("SFT");
        tradingFilterRepository.save(new com.tradepulse.marketdata.domain.InstrumentTradingFilter(
                instrumentId, new BigDecimal("1"), new BigDecimal("1"), null,
                "BINANCE_EXCHANGE_INFO", Instant.now()));
        Strategy strategy = newStrategy(userId, instrumentId, "1d");
        StrategySubscription subscription = newSubscription(
                strategy, userId, instrumentId, "1d", paperExecution(account));
        Candle bar = seedBar(instrumentId, "1d", 100);
        freshCursorAtHead();
        // 自动建单的单笔风险取「SWING 3%」与账户生效上限（LOW 档 2%）的较小值：
        // 200 / 止损距离 30 = 6.66666666，规则行步长 1 → 向下取整 6
        Signal signal = newSignal(strategy.getId(), subscription.getId(), instrumentId, "1d",
                "BUY", bar.getOpenTime(), Map.of("stop", "70", "target", "160"));

        poller.pollOnce();

        PositionPlan plan = plansOfSignal(signal.getId()).get(0);
        Map<?, ?> computed = jsonMap(plan.getComputed());
        assertThat(new BigDecimal(String.valueOf(computed.get("qty")))).isEqualByComparingTo("6");
        // 规则行 minQty 1 生效：检查存在且通过
        assertThat(plan.getVerdict()).contains("MIN_QTY");
    }

    // —— 辅助 ——

    private Map<?, ?> jsonMap(String json) {
        return jsonMapper.readValue(json, Map.class);
    }

    @BeforeAll
    void setUpClassUser() {
        cleanupClassUser();
        Instant now = Instant.now();
        userRepository.save(new User(
                UUID.randomUUID(), CLASS_EMAIL,
                "$2a$10$signalplanpollerclassuserfixturehash0000000000000000000",
                UserRole.USER, UserStatus.ACTIVE, 0, now, now));
    }

    @AfterAll
    void tearDownClassUser() {
        cleanupClassUser();
    }

    /**
     * 按依赖顺序清理本类独占用户的数据（可重复运行）：账户（连带 CASCADE 计划 / 持仓 / 资金桶 /
     * 风控）→ 信号 → 订阅 / 版本 / 策略 → 用户。均包在一个事务里。
     *
     * <p>账户先于策略删除：策略级联删除 strategy_allocations，而持仓 / 订单 / 计划对资金桶的
     * 外键没有级联，先删策略会被这些行挡住。
     */
    private void cleanupClassUser() {
        // 第一个事务清账户从属数据与策略 / 信号；用户行放第二个事务删——
        // 实体间没有映射关联，同一事务里 Hibernate 可能先发 DELETE users 而 FK 报错
        transactionTemplate.executeWithoutResult(status -> {
            userRepository.findByEmailIgnoreCase(CLASS_EMAIL).ifPresent(user -> {
                List<Long> accountIds = accountRepository.findByUserIdOrderByCreatedAtDesc(user.getId())
                        .stream().map(Account::getId).toList();
                if (!accountIds.isEmpty()) {
                    // 与 PaperService.deleteAccount 同口径但顺序显式化：先停用绑定账户的组合执行
                    // （否则删账户时 SET NULL 触发 chk_strategy_books_execution_account），
                    // 再按 fills → orders → accounts 用立即执行的批量 JPQL 删除（orders.account_id 无级联；
                    // 计划 / 持仓 / 资金桶 / 风控随账户 DB 级 CASCADE），避免逐实体删除的 flush 顺序不确定
                    accountRepository.findByUserIdOrderByCreatedAtDesc(user.getId()).forEach(account -> {
                        bookRepository.findByAccountId(account.getId()).forEach(book -> {
                            book.setExecutionEnabled(false);
                            book.setUpdatedAt(Instant.now());
                        });
                    });
                    entityManager.createQuery(
                                    "DELETE FROM Fill f WHERE f.orderId IN "
                                            + "(SELECT o.id FROM Order o WHERE o.accountId IN :ids)")
                            .setParameter("ids", accountIds).executeUpdate();
                    entityManager.createQuery("DELETE FROM Order o WHERE o.accountId IN :ids")
                            .setParameter("ids", accountIds).executeUpdate();
                    entityManager.createQuery("DELETE FROM Account a WHERE a.id IN :ids")
                            .setParameter("ids", accountIds).executeUpdate();
                    // 本类为融合信号用例建过组合（strategy_books.user_id 无级联）：账户解绑后删除
                    entityManager.createQuery("DELETE FROM Book b WHERE b.userId = :uid")
                            .setParameter("uid", user.getId()).executeUpdate();
                }
                strategyRepository.findByUserIdOrderByUpdatedAtDesc(user.getId()).forEach(strategy -> {
                    signalRepository.deleteByStrategyId(strategy.getId());
                    strategyRepository.delete(strategy);
                });
            });
        });
        transactionTemplate.executeWithoutResult(status ->
                userRepository.findByEmailIgnoreCase(CLASS_EMAIL).ifPresent(userRepository::delete));
    }

    private Long seedUserId() {
        return userRepository.findByEmailIgnoreCase(CLASS_EMAIL).orElseThrow().getId();
    }

    /** 把游标推进到当前最大信号 id（行不存在则创建）：模拟「已部署系统」的轮询起点。 */
    private void freshCursorAtHead() {
        long maxId = signalRepository.findFirstByOrderByIdDesc()
                .map(Signal::getId)
                .orElse(0L);
        ExecutionTaskCursor cursor = cursorRepository.findById(SignalPlanPoller.CURSOR_NAME)
                .orElseGet(() -> ExecutionTaskCursor.of(SignalPlanPoller.CURSOR_NAME, 0L));
        cursor.advance(maxId);
        cursorRepository.save(cursor);
    }

    private Account newAccount(Long userId) {
        return newAccount(userId, "PAPER", "10000");
    }

    private Account newAccount(Long userId, String mode, String cash) {
        // V50 一致性约束：实盘账户必须是币圈账户且已选交易所
        Account account = new Account(
                UUID.randomUUID(), userId, mode, "CRYPTO", "USDT",
                new BigDecimal(cash), "signal-plan-it-" + UUID.randomUUID(), Instant.now());
        if ("LIVE".equals(mode)) {
            account.setCategory(Account.CATEGORY_CRYPTO);
            account.setVenue("BINANCE");
        }
        return accountRepository.save(account);
    }

    /** 带账户手续费率的模拟账户（A02）。 */
    private Account newAccountWithFeeRate(Long userId, String feeRate) {
        Account account = newAccount(userId);
        account.setFeeRate(new BigDecimal(feeRate));
        return accountRepository.save(account);
    }

    private String ensureCryptoInstrument(String prefix) {
        String instrumentId = "BINANCE:SPOT:" + prefix + UUID.randomUUID().toString().substring(0, 6).toUpperCase();
        Instant now = Instant.now();
        instrumentRepository.save(new Instrument(
                instrumentId, AssetClass.CRYPTO, "BINANCE", prefix + "USDT",
                "信号计划测试", prefix, "USDT", "SPOT", "ACTIVE", now, now));
        return instrumentId;
    }

    private Strategy newStrategy(Long userId, String instrumentId, String interval) {
        Strategy strategy = new Strategy(
                UUID.randomUUID(), userId, "signal-plan-it-" + UUID.randomUUID(), "CRYPTO",
                instrumentId, interval, "ACTIVE", 0, null, Instant.now(), Instant.now());
        strategy.setExecutionJson(ExecutionConfigFactory.defaultOff());
        return strategyRepository.save(strategy);
    }

    private TradeTask saveTradeTask(
            Long userId,
            Account account,
            Strategy strategy,
            StrategySubscription subscription,
            String instrumentId) {
        TradeTask task = TradeTask.of(
                UUID.randomUUID(), userId, "task-" + UUID.randomUUID(), account.getId(),
                strategy.getId(), subscription.getId(), instrumentId, "1d",
                new BigDecimal("5000"), TradeTask.MODE_AUTO, TradeTask.ORIGIN_MANUAL);
        return tradeTaskRepository.save(task);
    }

    private StrategySubscription newSubscription(
            Strategy strategy, Long userId, String instrumentId, String interval,
            Map<String, Object> execution) {
        return subscriptionRepository.save(new StrategySubscription(
                UUID.randomUUID(), strategy.getId(), userId, instrumentId, interval,
                "ACTIVE", execution, Instant.now(), Instant.now()));
    }

    private Map<String, Object> paperExecution(Account account) {
        Map<String, Object> execution = new LinkedHashMap<>();
        execution.put("mode", "PAPER");
        execution.put("accountPublicId", account.getPublicId().toString());
        execution.put("qty", "1");
        return execution;
    }

    private Book newBook(Long userId, Account account) {
        Book book = new Book(
                UUID.randomUUID(), userId, "signal-plan-book-" + UUID.randomUUID(),
                "CRYPTO", "PRIORITY", Instant.now(), Instant.now());
        book.setExecutionEnabled(true);
        book.setAccountId(account.getId());
        book.setExecutionMode("PAPER");
        return bookRepository.save(book);
    }

    /** 入场 K 线：openTime 取整点前一小时的整分，避免毫秒尾数导致匹配失败。 */
    private Candle seedBar(String instrumentId, String interval, long close) {
        Instant barTime = Instant.now().minusSeconds(3600).truncatedTo(java.time.temporal.ChronoUnit.MINUTES);
        return seedBarAt(instrumentId, interval, close, barTime);
    }

    private Candle seedBarAt(String instrumentId, String interval, long close, Instant barTime) {
        BigDecimal closePrice = BigDecimal.valueOf(close);
        return candleRepository.save(new Candle(
                instrumentId, "BINANCE", interval, barTime,
                closePrice, closePrice.add(BigDecimal.ONE), closePrice.subtract(BigDecimal.ONE), closePrice,
                new BigDecimal("100"), "TEST", Instant.now(), Instant.now()));
    }

    private Signal newSignal(Long strategyId, Long subscriptionId, String instrumentId,
                             String interval, String side, Instant barTime, Map<String, Object> payload) {
        return signalRepository.save(new Signal(
                strategyId, null, subscriptionId, instrumentId, interval, side,
                new BigDecimal("1"), barTime, withDefaultMaxStopPct(payload), "signal-plan-test",
                Instant.now()));
    }

    private Zone newZone(UUID publicId, String instrumentId, String interval,
                         String direction, String status) {
        Zone zone = Zone.create(publicId, instrumentId, interval);
        zone.setZoneType("ORDER_BLOCK");
        zone.setDirection(direction);
        zone.setTop(new BigDecimal("98"));
        zone.setBottom(new BigDecimal("95"));
        Instant anchor = Instant.now().minusSeconds(7200).truncatedTo(java.time.temporal.ChronoUnit.MINUTES);
        zone.setAnchorTime(anchor);
        zone.setConfirmedAt(anchor.plusSeconds(3600));
        zone.setStatus(status);
        zone.setSource("SMC");
        zone.setStrength(new BigDecimal("0.8"));
        return zoneRepository.save(zone);
    }

    private Signal newSignal(Long strategyId, String instrumentId, String interval, String side,
                             Instant barTime, Map<String, Object> payload, Long bookId) {
        return signalRepository.save(new Signal(
                strategyId, bookId, null, instrumentId, interval, side,
                new BigDecimal("1"), barTime, withDefaultMaxStopPct(payload), "signal-plan-test",
                Instant.now()));
    }

    /**
     * B15 的缺省上限是 8%，而本类的夹具止损距离是 10%–30%：这些用例测的不是止损上限，
     * 不显式放宽就会被 STOP_TOO_WIDE 全部拒掉。专门测 B15 的用例自己传小上限覆盖这里。
     */
    private static Map<String, Object> withDefaultMaxStopPct(Map<String, Object> payload) {
        Map<String, Object> copied = new LinkedHashMap<>(payload);
        copied.putIfAbsent("max_stop_pct", "0.5");
        return copied;
    }

    private ExecutionMode saveMode(Account account, Long strategyId, String instrumentId,
                                   ExecutionMode.Mode modeEnum, BigDecimal maxNotionalPerOrder) {
        ExecutionMode entity = ExecutionMode.of(account.getId(), strategyId, instrumentId);
        entity.setMode(modeEnum.name());
        entity.setAcknowledgedRisk(true);
        if (maxNotionalPerOrder != null) {
            entity.setMaxNotionalPerOrder(maxNotionalPerOrder);
        }
        return executionModeRepository.save(entity);
    }

    private List<PositionPlan> plansOfSignal(Long signalId) {
        return planRepository.findAll().stream()
                .filter(plan -> signalId.equals(plan.getSignalId()))
                .toList();
    }

    private List<ShadowOrder> shadowsOfSignal(Long signalId) {
        return shadowOrderRepository.findBySignalId(signalId).map(List::of).orElse(List.of());
    }

    private List<ShadowOrder> shadowsOfPlan(Long planId) {
        return shadowOrderRepository.findAll().stream()
                .filter(shadow -> planId.equals(shadow.getPlanId()))
                .toList();
    }

    private ManualPlan manualPlan(Long userId, Account account, String instrumentId,
                                  String period, String qty, String notional) {
        String input = "{\"instrumentId\":\"" + instrumentId + "\",\"equity\":\"10000\","
                + "\"leverage\":2,\"side\":\"LONG\",\"stopMode\":\"PRICE\",\"entry\":\"100\","
                + "\"stop\":\"80\",\"target\":\"130\",\"period\":\"" + period + "\",\"riskLevel\":\"MEDIUM\"}";
        String computed = "{\"qty\":\"" + qty + "\",\"notional\":\"" + notional + "\"}";
        return new ManualPlan(PositionPlan.draft(
                userId, account.getId(), instrumentId, "PRICE", input, computed,
                "{\"allowed\":true,\"checks\":[],\"suggestions\":[]}"));
    }

    private record ManualPlan(PositionPlan plan) {
    }

    /** 入场后的触发 K 线：low 触及多头止损 90，high/close 不触及止盈 130。 */
    private Candle seedStopHitBar(String instrumentId, String interval, Instant entryBarTime) {
        return candleRepository.save(new Candle(
                instrumentId, "BINANCE", interval, entryBarTime.plusSeconds(3600),
                new BigDecimal("96"), new BigDecimal("97"), new BigDecimal("85"), new BigDecimal("92"),
                new BigDecimal("100"), "TEST", Instant.now(), Instant.now()));
    }

    // —— A1(a)：带计划的影子（计划停在 DRAFT）也按行情结算 ——

    @Test
    void manualShadowSettlesByMarketWhilePlanStaysDraft() {
        Long userId = seedUserId();
        Account account = newAccount(userId);
        String instrumentId = ensureCryptoInstrument("SS1");
        Strategy strategy = newStrategy(userId, instrumentId, "1d");
        StrategySubscription subscription = newSubscription(
                strategy, userId, instrumentId, "1d", paperExecution(account));
        Candle bar = seedBar(instrumentId, "1d", 100);
        freshCursorAtHead();
        Signal signal = newSignal(strategy.getId(), subscription.getId(), instrumentId, "1d",
                "BUY", bar.getOpenTime(), Map.of("stop", "90", "target", "130"));

        poller.pollOnce();

        PositionPlan plan = plansOfSignal(signal.getId()).get(0);
        assertThat(plan.getStatus()).isEqualTo(PositionPlan.Status.DRAFT.name());
        ShadowOrder shadow = shadowsOfSignal(signal.getId()).get(0);
        assertThat(shadow.getStatus()).isEqualTo(ShadowOrder.Status.OPEN.name());

        // 后续 K 线触及止损 → 影子按行情结算（计划仍是 DRAFT，不影响影子）
        seedStopHitBar(instrumentId, "1d", bar.getOpenTime());
        poller.pollOnce();

        ShadowOrder settled = shadowOrderRepository.findById(shadow.getId()).orElseThrow();
        assertThat(settled.getStatus()).isEqualTo(ShadowOrder.Status.CLOSED.name());
        assertThat(settled.getCloseReason()).isEqualTo(ShadowOrder.CloseReason.STOP.name());
        assertThat(settled.getPnl()).isNotNull();
        assertThat(settled.getPnl().signum()).isNegative();
        assertThat(settled.getReturnPct().signum()).isNegative();
        assertThat(planRepository.findById(plan.getId()).orElseThrow().getStatus())
                .isEqualTo(PositionPlan.Status.DRAFT.name());
    }

    // —— A1(b)：影子未触发前关联计划被人工执行 → REPLACED，不计盈亏 ——

    @Test
    void shadowReplacedWhenLinkedPlanManuallyExecuted() {
        Long userId = seedUserId();
        Account account = newAccount(userId);
        String instrumentId = ensureCryptoInstrument("SS2");
        Strategy strategy = newStrategy(userId, instrumentId, "1d");
        StrategySubscription subscription = newSubscription(
                strategy, userId, instrumentId, "1d", paperExecution(account));
        Candle bar = seedBar(instrumentId, "1d", 100);
        freshCursorAtHead();
        Signal signal = newSignal(strategy.getId(), subscription.getId(), instrumentId, "1d",
                "BUY", bar.getOpenTime(), Map.of("stop", "90", "target", "130"));

        poller.pollOnce();
        ShadowOrder shadow = shadowsOfSignal(signal.getId()).get(0);
        assertThat(shadow.getStatus()).isEqualTo(ShadowOrder.Status.OPEN.name());

        // 模拟人工确认执行：关联计划进入 EXECUTED
        PositionPlan plan = plansOfSignal(signal.getId()).get(0);
        plan.moveTo(PositionPlan.Status.EXECUTED);
        planRepository.save(plan);

        poller.pollOnce();

        ShadowOrder replaced = shadowOrderRepository.findById(shadow.getId()).orElseThrow();
        assertThat(replaced.getStatus()).isEqualTo(ShadowOrder.Status.REPLACED.name());
        assertThat(replaced.getCloseReason()).isEqualTo(ShadowOrder.CloseReason.PLAN_EXECUTED.name());
        assertThat(replaced.getPnl()).isNull();
    }

    // —— A3：LIVE 影子带止损 / 止盈，并按行情结算 ——

    @Test
    void liveShadowCarriesDerivedStopTargetAndSettles() {
        Long userId = seedUserId();
        Account account = newAccount(userId);
        String instrumentId = ensureCryptoInstrument("SS3");
        Strategy strategy = newStrategy(userId, instrumentId, "1d");
        Map<String, Object> live = new LinkedHashMap<>(paperExecution(account));
        live.put("mode", "LIVE");
        live.put("connectionPublicId", UUID.randomUUID().toString());
        newSubscription(strategy, userId, instrumentId, "1d", live);
        Candle bar = seedBar(instrumentId, "1d", 100);
        freshCursorAtHead();
        Signal signal = newSignal(strategy.getId(), null, instrumentId, "1d",
                "BUY", bar.getOpenTime(), Map.of("stop", "90", "target", "130"));

        poller.pollOnce();

        ShadowOrder shadow = shadowsOfSignal(signal.getId()).get(0);
        assertThat(shadow.getReason()).isEqualTo(ShadowOrder.Reason.LIVE_NOT_SUPPORTED.name());
        assertThat(shadow.getStopPrice().compareTo(new BigDecimal("90"))).isZero();
        assertThat(shadow.getTargetPrice().compareTo(new BigDecimal("130"))).isZero();

        seedStopHitBar(instrumentId, "1d", bar.getOpenTime());
        poller.pollOnce();

        ShadowOrder settled = shadowOrderRepository.findById(shadow.getId()).orElseThrow();
        assertThat(settled.getStatus()).isEqualTo(ShadowOrder.Status.CLOSED.name());
        assertThat(settled.getCloseReason()).isEqualTo(ShadowOrder.CloseReason.STOP.name());
    }

    // —— A4(a)：计划计算失败（权益非正）→ PLAN_REJECTED 影子，独立事务落库 ——

    @Test
    void planCalculationFailureRecordsPlanRejectedShadow() {
        Long userId = seedUserId();
        Account account = newAccount(userId, "PAPER", "-100");
        String instrumentId = ensureCryptoInstrument("SS4");
        Strategy strategy = newStrategy(userId, instrumentId, "1d");
        StrategySubscription subscription = newSubscription(
                strategy, userId, instrumentId, "1d", paperExecution(account));
        Candle bar = seedBar(instrumentId, "1d", 100);
        freshCursorAtHead();
        Signal signal = newSignal(strategy.getId(), subscription.getId(), instrumentId, "1d",
                "BUY", bar.getOpenTime(), Map.of("stop", "90", "target", "130"));

        poller.pollOnce();

        assertThat(plansOfSignal(signal.getId())).isEmpty();
        List<ShadowOrder> shadows = shadowsOfSignal(signal.getId());
        assertThat(shadows).hasSize(1);
        assertThat(shadows.get(0).getReason()).isEqualTo(ShadowOrder.Reason.PLAN_REJECTED.name());
        assertThat(shadows.get(0).getReasonDetail()).isNotBlank();

        // 第二轮：不重复
        poller.pollOnce();
        assertThat(shadowsOfSignal(signal.getId())).hasSize(1);
    }

    // —— A4(b)：无止损且 K 线不足 → PLAN_REJECTED，detail 说明原因 ——

    @Test
    void missingStopWithInsufficientBarsRecordsPlanRejected() {
        Long userId = seedUserId();
        Account account = newAccount(userId);
        String instrumentId = ensureCryptoInstrument("SS5");
        Strategy strategy = newStrategy(userId, instrumentId, "1d");
        StrategySubscription subscription = newSubscription(
                strategy, userId, instrumentId, "1d", paperExecution(account));
        Candle bar = seedBar(instrumentId, "1d", 100);
        freshCursorAtHead();
        Signal signal = newSignal(strategy.getId(), subscription.getId(), instrumentId, "1d",
                "BUY", bar.getOpenTime(), Map.of());

        poller.pollOnce();

        assertThat(plansOfSignal(signal.getId())).isEmpty();
        List<ShadowOrder> shadows = shadowsOfSignal(signal.getId());
        assertThat(shadows).hasSize(1);
        assertThat(shadows.get(0).getReason()).isEqualTo(ShadowOrder.Reason.PLAN_REJECTED.name());
        assertThat(shadows.get(0).getReasonDetail()).contains("无法确定止损价");
    }

    // —— B15：止损距离超过 payload.max_stop_pct（缺省 8%）→ PLAN_REJECTED，原因码 STOP_TOO_WIDE ——

    @Test
    void stopWiderThanMaxStopPctRecordsPlanRejected() {
        Long userId = seedUserId();
        Account account = newAccount(userId);
        String instrumentId = ensureCryptoInstrument("SS7");
        Strategy strategy = newStrategy(userId, instrumentId, "1d");
        StrategySubscription subscription = newSubscription(
                strategy, userId, instrumentId, "1d", paperExecution(account));
        Candle bar = seedBar(instrumentId, "1d", 100);
        freshCursorAtHead();
        // 入场 100、止损 90：距离 10% > 显式上限 5%
        Signal signal = newSignal(strategy.getId(), subscription.getId(), instrumentId, "1d",
                "BUY", bar.getOpenTime(),
                Map.of("stop", "90", "target", "130", "max_stop_pct", "0.05"));

        poller.pollOnce();

        assertThat(plansOfSignal(signal.getId())).isEmpty();
        List<ShadowOrder> shadows = shadowsOfSignal(signal.getId());
        assertThat(shadows).hasSize(1);
        assertThat(shadows.get(0).getReason()).isEqualTo(ShadowOrder.Reason.PLAN_REJECTED.name());
        assertThat(shadows.get(0).getReasonDetail()).contains("STOP_TOO_WIDE");
    }

    // —— B15：未带上限时按缺省 8%，距离在范围内照常建计划 ——

    @Test
    void stopWithinDefaultMaxStopPctCreatesPlan() {
        Long userId = seedUserId();
        Account account = newAccount(userId);
        String instrumentId = ensureCryptoInstrument("SS8");
        Strategy strategy = newStrategy(userId, instrumentId, "1d");
        StrategySubscription subscription = newSubscription(
                strategy, userId, instrumentId, "1d", paperExecution(account));
        Candle bar = seedBar(instrumentId, "1d", 100);
        freshCursorAtHead();
        // 入场 100、止损 95：距离 5%，在缺省上限 8% 之内。
        // 这里直接落库、不走 newSignal 辅助方法，避免夹具注入的 max_stop_pct 覆盖缺省值。
        Signal signal = signalRepository.save(new Signal(
                strategy.getId(), null, subscription.getId(), instrumentId, "1d", "BUY",
                new BigDecimal("1"), bar.getOpenTime(),
                Map.of("stop", "95", "target", "110"), "signal-plan-test", Instant.now()));

        poller.pollOnce();

        assertThat(plansOfSignal(signal.getId())).hasSize(1);
    }

    // —— A5：结算受 shadow-settle-interval-millis 节流 ——

    @Test
    void settlementRespectsThrottleInterval() {
        Long userId = seedUserId();
        Account account = newAccount(userId);
        String instrumentId = ensureCryptoInstrument("SS6");
        Strategy strategy = newStrategy(userId, instrumentId, "1d");
        StrategySubscription subscription = newSubscription(
                strategy, userId, instrumentId, "1d", paperExecution(account));
        Candle bar = seedBar(instrumentId, "1d", 100);
        freshCursorAtHead();
        Signal signal = newSignal(strategy.getId(), subscription.getId(), instrumentId, "1d",
                "BUY", bar.getOpenTime(), Map.of("stop", "90", "target", "130"));

        poller.pollOnce();
        ShadowOrder shadow = shadowsOfSignal(signal.getId()).get(0);
        seedStopHitBar(instrumentId, "1d", bar.getOpenTime());

        Long originalInterval = (Long) ReflectionTestUtils.getField(poller, "shadowSettleIntervalMillis");
        try {
            // 间隔 > 0 且刚结算过：第二轮不结算
            ReflectionTestUtils.setField(poller, "shadowSettleIntervalMillis", 60_000L);
            ReflectionTestUtils.setField(poller, "lastSettleAtMillis", System.currentTimeMillis());
            poller.pollOnce();
            assertThat(shadowOrderRepository.findById(shadow.getId()).orElseThrow().getStatus())
                    .isEqualTo(ShadowOrder.Status.OPEN.name());

            // 间隔窗口过后：恢复结算
            ReflectionTestUtils.setField(poller, "lastSettleAtMillis", 0L);
            poller.pollOnce();
            assertThat(shadowOrderRepository.findById(shadow.getId()).orElseThrow().getStatus())
                    .isEqualTo(ShadowOrder.Status.CLOSED.name());
        } finally {
            // 恢复测试上下文默认（properties 设 0 = 每轮结算），避免影响其它测试
            ReflectionTestUtils.setField(poller, "shadowSettleIntervalMillis", originalInterval);
        }
    }

    // —— A6：账户 mode 不是 PAPER → 一律按 LIVE 通道（只记影子） ——

    @Test
    void liveModeAccountGetsShadowOnlyDespitePaperSubscription() {
        Long userId = seedUserId();
        Account liveAccount = newAccount(userId, "LIVE", "10000");
        String instrumentId = ensureCryptoInstrument("SS7");
        Strategy strategy = newStrategy(userId, instrumentId, "1d");
        StrategySubscription subscription = newSubscription(
                strategy, userId, instrumentId, "1d", paperExecution(liveAccount));
        Candle bar = seedBar(instrumentId, "1d", 100);
        freshCursorAtHead();
        Signal signal = newSignal(strategy.getId(), subscription.getId(), instrumentId, "1d",
                "BUY", bar.getOpenTime(), Map.of("stop", "90", "target", "130"));

        poller.pollOnce();

        assertThat(plansOfSignal(signal.getId())).isEmpty();
        List<ShadowOrder> shadows = shadowsOfSignal(signal.getId());
        assertThat(shadows).hasSize(1);
        assertThat(shadows.get(0).getReason()).isEqualTo(ShadowOrder.Reason.LIVE_NOT_SUPPORTED.name());
    }

    // —— A7(a)：手动 DRAFT 计划 + 账户 AUTO → 补派发自动执行 ——

    @Test
    void autoAccountAutoExecutesFreshManualPlan() {
        Long userId = seedUserId();
        Account account = newAccount(userId);
        String instrumentId = ensureCryptoInstrument("SS8");
        saveMode(account, null, null, ExecutionMode.Mode.AUTO, null);
        ManualPlan manual = manualPlan(userId, account, instrumentId, "SWING", "10", "1000");
        PositionPlan plan = planRepository.save(manual.plan());

        poller.pollOnce();

        PositionPlan reloaded = planRepository.findById(plan.getId()).orElseThrow();
        assertThat(reloaded.getStatus()).isEqualTo(PositionPlan.Status.EXECUTED.name());
        assertThat(reloaded.getAutoAttemptedAt()).isNotNull();
        Order order = orderRepository.findByPublicId(reloaded.getOrderPublicId()).orElseThrow();
        assertThat(order.isAutoExecuted()).isTrue();
        // 手动计划无信号：不产生任何影子
        assertThat(shadowsOfPlan(plan.getId())).isEmpty();
    }

    // —— A7(b)：手动 DRAFT + 账户 MANUAL → 不动、无影子 ——

    @Test
    void manualPlanUnderManualAccountIsUntouched() {
        Long userId = seedUserId();
        Account account = newAccount(userId);
        String instrumentId = ensureCryptoInstrument("SS9");
        ManualPlan manual = manualPlan(userId, account, instrumentId, "SWING", "10", "1000");
        PositionPlan plan = planRepository.save(manual.plan());

        poller.pollOnce();

        PositionPlan reloaded = planRepository.findById(plan.getId()).orElseThrow();
        assertThat(reloaded.getStatus()).isEqualTo(PositionPlan.Status.DRAFT.name());
        assertThat(reloaded.getAutoAttemptedAt()).isNull();
        assertThat(shadowsOfPlan(plan.getId())).isEmpty();
    }

    // —— A7(c)：300 秒以前创建的手动计划不被补派发（上线历史 DRAFT 安全线） ——

    @Test
    void oldManualPlanIsNotSwept() {
        Long userId = seedUserId();
        Account account = newAccount(userId);
        String instrumentId = ensureCryptoInstrument("SSA");
        saveMode(account, null, null, ExecutionMode.Mode.AUTO, null);
        ManualPlan manual = manualPlan(userId, account, instrumentId, "SWING", "10", "1000");
        PositionPlan plan = planRepository.save(manual.plan());
        plan.setCreatedAt(Instant.now().minusSeconds(400));
        planRepository.save(plan);

        poller.pollOnce();

        PositionPlan reloaded = planRepository.findById(plan.getId()).orElseThrow();
        assertThat(reloaded.getStatus()).isEqualTo(PositionPlan.Status.DRAFT.name());
        assertThat(reloaded.getAutoAttemptedAt()).isNull();
    }

    // —— A7 补充：POSITION 档手动计划不自动执行，写 execution_note ——

    @Test
    void positionPeriodManualPlanGetsNoteInsteadOfExecution() {
        Long userId = seedUserId();
        Account account = newAccount(userId);
        String instrumentId = ensureCryptoInstrument("SSB");
        saveMode(account, null, null, ExecutionMode.Mode.AUTO, null);
        ManualPlan manual = manualPlan(userId, account, instrumentId, "POSITION", "10", "1000");
        PositionPlan plan = planRepository.save(manual.plan());

        poller.pollOnce();

        PositionPlan reloaded = planRepository.findById(plan.getId()).orElseThrow();
        assertThat(reloaded.getStatus()).isEqualTo(PositionPlan.Status.DRAFT.name());
        assertThat(reloaded.getAutoAttemptedAt()).isNull();
        assertThat(reloaded.getExecutionNote())
                .isEqualTo("长线档计划不自动执行，请人工确认");
        assertThat(shadowsOfPlan(plan.getId())).isEmpty();
    }

    // —— A8：手动计划自动执行被拒 → execution_note 可见 ——

    @Test
    void manualPlanRejectionVisibleInExecutionNote() {
        Long userId = seedUserId();
        Account account = newAccount(userId);
        String instrumentId = ensureCryptoInstrument("SSC");
        saveMode(account, null, null, ExecutionMode.Mode.AUTO_LIMITED, new BigDecimal("1"));
        ManualPlan manual = manualPlan(userId, account, instrumentId, "SWING", "10", "1000");
        PositionPlan plan = planRepository.save(manual.plan());

        poller.pollOnce();

        PositionPlan reloaded = planRepository.findById(plan.getId()).orElseThrow();
        assertThat(reloaded.getStatus()).isEqualTo(PositionPlan.Status.DRAFT.name());
        assertThat(reloaded.getExecutionNote()).startsWith("自动执行被拒：");
        assertThat(reloaded.getAutoAttemptedAt()).isNotNull();
        assertThat(shadowsOfPlan(plan.getId())).isEmpty();
    }
}
