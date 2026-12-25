package com.tradepulse.position.service;

import static org.assertj.core.api.Assertions.assertThat;

import java.math.BigDecimal;
import java.time.Clock;
import java.time.Instant;
import java.time.ZoneOffset;
import java.util.List;
import java.util.Map;
import java.util.UUID;

import org.junit.jupiter.api.AfterAll;
import org.junit.jupiter.api.BeforeAll;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.TestInstance;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.transaction.support.TransactionTemplate;

import com.tradepulse.auth.domain.User;
import com.tradepulse.auth.domain.UserRole;
import com.tradepulse.auth.domain.UserStatus;
import com.tradepulse.auth.repo.UserRepository;
import com.tradepulse.auth.security.AuthUserPrincipal;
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
import com.tradepulse.paper.repo.PositionRepository;
import com.tradepulse.position.domain.ExecutionTaskCursor;
import com.tradepulse.position.domain.PositionPlan;
import com.tradepulse.position.domain.ShadowOrder;
import com.tradepulse.position.repo.ExecutionTaskCursorRepository;
import com.tradepulse.position.repo.PositionPlanRepository;
import com.tradepulse.position.repo.ShadowOrderRepository;
import com.tradepulse.strategy.domain.Signal;
import com.tradepulse.strategy.domain.Strategy;
import com.tradepulse.strategy.repo.SignalRepository;
import com.tradepulse.strategy.repo.StrategyRepository;
import com.tradepulse.trade.domain.TradeTask;
import com.tradepulse.trade.dto.request.CreateTradeTaskRequest;
import com.tradepulse.trade.dto.request.EnableTradeTaskRequest;
import com.tradepulse.trade.dto.response.EnableTradeTaskResponse;
import com.tradepulse.trade.repo.TradeTaskLogRepository;
import com.tradepulse.trade.repo.TradeTaskRepository;
import com.tradepulse.trade.service.TradeTaskService;

import jakarta.persistence.EntityManager;

/**
 * R2-1 / AC-3：初次开启后的自动下单边界（P0）。
 *
 * <p>回归背景：隔离库里交易任务开启后，runner 补算历史行情写出的信号触发了真实 PAPER 成交——
 * 年龄检查用信号写库时间（补写永远是「刚刚」）且没有「交易生效时间」约束，开启前收盘的 bar
 * 也会建计划 / 下单 / 触发 B22 反向平仓。
 *
 * <p>本类用 {@link TradeTaskService#enable} 真实开启交易（订阅、资金桶、执行模式、ENABLED 日志
 * 与生产一致），断言：
 * <ol>
 *   <li>开启前已收盘的 bar（按收盘时点仍新鲜）不建计划 / 不记影子 / 不下单，游标照常前进；</li>
 *   <li>开启后收盘但已陈旧、刚补写的信号同样跳过；</li>
 *   <li>开启后新鲜收盘的信号照常建计划并自动执行，计划 / 订单带交易归因；</li>
 *   <li>开启前收盘的反向信号不触发 B22 反向平仓，开启后新鲜的反向信号照常平仓；</li>
 *   <li>{@link SignalPlanPoller#barClosedAt} 纯函数口径（含 1M / 1y 的 UTC 日历推算）；</li>
 *   <li>注入固定时钟后：开启后补算的 1M 旧 bar 零计划 / 零影子 / 零订单，31 天月的新鲜信号可通过。</li>
 * </ol>
 *
 * <p>用「把 ENABLED 日志 created_at 回拨」代替 sleep，测试不依赖真实等待。
 */
@SpringBootTest
@TestInstance(TestInstance.Lifecycle.PER_CLASS)
class SignalPlanPollerTradeBoundaryTest {

    /** 独占用户（不复用共享种子用户）：本类直连 repository 造的策略 / 订阅 / 信号只归属该用户。 */
    private static final String CLASS_EMAIL = "signal-plan-trade-boundary@test.local";
    private static final String DEFAULT_BAR_INTERVAL = "5m";

    @Autowired
    private SignalPlanPoller poller;

    @Autowired
    private TradeTaskService tradeTaskService;

    @Autowired
    private UserRepository userRepository;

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
    private PositionPlanRepository planRepository;

    @Autowired
    private ShadowOrderRepository shadowOrderRepository;

    @Autowired
    private PositionRepository positionRepository;

    @Autowired
    private OrderRepository orderRepository;

    @Autowired
    private ExecutionTaskCursorRepository cursorRepository;

    @Autowired
    private TradeTaskRepository tradeTaskRepository;

    @Autowired
    private TradeTaskLogRepository tradeTaskLogRepository;

    @Autowired
    private BookRepository bookRepository;

    @Autowired
    private TransactionTemplate transactionTemplate;

    @Autowired
    private jakarta.persistence.EntityManager entityManager;

    // —— 场景 1：开启前已收盘、按收盘时点仍新鲜的 bar → 不建计划 / 影子 / 订单，游标越过 ——

    @Test
    void barClosedBeforeEnableIsSkippedEvenIfStillFreshAndCursorAdvances() {
        Fixture fixture = newEnabledTask("TB1");
        // 收盘 = E − 60 秒：按「bar 收盘时点」仍新鲜（60 < 300），但早于交易生效时间
        Instant barTime = fixture.enabledAt().minusSeconds(360);
        seedBar(fixture.instrumentId(), barTime, 100);
        freshCursorAtHead();
        Signal signal = newSignal(fixture.task(), "BUY", barTime,
                Map.of("stop", "93", "target", "121"));

        poller.pollOnce();

        assertThat(plansOfSignal(signal.getId())).isEmpty();
        assertThat(shadowsOfSignal(signal.getId())).isEmpty();
        assertThat(ordersOfAccount(fixture.account().getId())).isEmpty();
        assertThat(cursorId()).isGreaterThanOrEqualTo(signal.getId());

        // 游标已越过：再跑一轮不会重试
        poller.pollOnce();
        assertThat(plansOfSignal(signal.getId())).isEmpty();
        assertThat(shadowsOfSignal(signal.getId())).isEmpty();
        assertThat(ordersOfAccount(fixture.account().getId())).isEmpty();
    }

    // —— 场景 2：开启后收盘但已陈旧、刚补写（写库时间 = now）→ 跳过 ——

    @Test
    void staleBarWrittenJustNowIsSkipped() {
        Fixture fixture = newEnabledTask("TB2");
        // 生效时间回拨 1 小时：bar 收盘（now − 400 秒）晚于 E，但距今超过 300 秒
        backdateEnabledLog(fixture.task().getId(), Instant.now().minusSeconds(3600));
        Instant barTime = Instant.now().minusSeconds(700);
        seedBar(fixture.instrumentId(), barTime, 100);
        freshCursorAtHead();
        Signal signal = newSignal(fixture.task(), "BUY", barTime,
                Map.of("stop", "93", "target", "121"));

        poller.pollOnce();

        assertThat(plansOfSignal(signal.getId())).isEmpty();
        assertThat(shadowsOfSignal(signal.getId())).isEmpty();
        assertThat(ordersOfAccount(fixture.account().getId())).isEmpty();
        assertThat(cursorId()).isGreaterThanOrEqualTo(signal.getId());
    }

    // —— 场景 3：开启后新鲜收盘 → 建计划并自动执行，计划 / 订单带交易归因 ——

    @Test
    void freshBarAfterEnableCreatesAndAutoExecutesPlanWithTradeAttribution() {
        Fixture fixture = newEnabledTask("TB3");
        // 生效时间回拨 150 秒：让「now − 30 秒收盘」严格晚于 E
        backdateEnabledLog(fixture.task().getId(), Instant.now().minusSeconds(150));
        Instant barTime = Instant.now().minusSeconds(330);
        seedBar(fixture.instrumentId(), barTime, 100);
        freshCursorAtHead();
        Signal signal = newSignal(fixture.task(), "BUY", barTime,
                Map.of("stop", "93", "target", "121"));

        poller.pollOnce();

        List<PositionPlan> plans = plansOfSignal(signal.getId());
        assertThat(plans).hasSize(1);
        PositionPlan plan = plans.get(0);
        assertThat(plan.getStatus()).isEqualTo(PositionPlan.Status.EXECUTED.name());
        assertThat(plan.getTradeTaskId()).isEqualTo(fixture.task().getId());
        assertThat(plan.getAutoAttemptedAt()).isNotNull();
        assertThat(plan.getOrderPublicId()).isNotNull();

        Order order = orderRepository.findByPublicId(plan.getOrderPublicId()).orElseThrow();
        assertThat(order.getTradeTaskId()).isEqualTo(fixture.task().getId());
        assertThat(order.getAllocationId()).isEqualTo(fixture.task().getAllocationId());
        assertThat(order.isAutoExecuted()).isTrue();
        assertThat(shadowsOfSignal(signal.getId())).isEmpty();
    }

    // —— 场景 4：反向副作用只对「开启后收盘」的信号生效 ——

    @Test
    void reversalCloseOnlyRunsForBarsClosedAfterTaskEnabled() {
        Fixture fixture = newEnabledTask("TB4");
        // 该交易资金桶下的 LONG 持仓（SELL 信号的反向旧仓）
        Position longPosition = new Position(
                fixture.account().getId(), fixture.instrumentId(),
                new BigDecimal("2"), new BigDecimal("100"), fixture.strategy().getId());
        longPosition.setDirection("LONG");
        longPosition.setAllocationId(fixture.task().getAllocationId());
        longPosition.setTradeTaskId(fixture.task().getId());
        longPosition = positionRepository.save(longPosition);

        // 1) 开启前收盘的 SELL 信号：不得触发 B22 反向平仓
        Instant beforeEnableBar = fixture.enabledAt().minusSeconds(360);
        seedBar(fixture.instrumentId(), beforeEnableBar, 100);
        freshCursorAtHead();
        Signal oldSignal = newSignal(fixture.task(), "SELL", beforeEnableBar,
                Map.of("stop", "107", "target", "79"));

        poller.pollOnce();

        assertThat(positionRepository.findById(longPosition.getId()).orElseThrow().getQuantity())
                .isEqualByComparingTo("2");
        assertThat(ordersOfAccount(fixture.account().getId())).isEmpty();
        assertThat(plansOfSignal(oldSignal.getId())).isEmpty();
        assertThat(shadowsOfSignal(oldSignal.getId())).isEmpty();

        // 2) 开启后新鲜收盘的 SELL 信号：既有 B22 反向处理路径照常平掉旧仓
        backdateEnabledLog(fixture.task().getId(), Instant.now().minusSeconds(1800));
        Instant freshBar = Instant.now().minusSeconds(330);
        seedBar(fixture.instrumentId(), freshBar, 100);
        Signal freshSignal = newSignal(fixture.task(), "SELL", freshBar,
                Map.of("stop", "107", "target", "79"));

        poller.pollOnce();

        List<Order> closes = orderRepository
                .findByAccountIdAndInstrumentIdAndDirectionAndStatus(
                        fixture.account().getId(), fixture.instrumentId(), "LONG", "NEW");
        assertThat(closes).hasSize(1);
        Order close = closes.get(0);
        assertThat(close.getSide()).isEqualTo("SELL");
        assertThat(close.getDirection()).isEqualTo("LONG");
        assertThat(close.getPositionEffect()).isEqualTo("CLOSE");
        assertThat(close.getQuantity()).isEqualByComparingTo("2");
        assertThat(close.getAllocationId()).isEqualTo(fixture.task().getAllocationId());
        // NEW 平仓单尚未成交：持仓数量不变
        assertThat(positionRepository.findById(longPosition.getId()).orElseThrow().getQuantity())
                .isEqualByComparingTo("2");
        // 反向信号计划只平不开：计划已存在但标记为人工确认
        List<PositionPlan> reversalPlans = plansOfSignal(freshSignal.getId());
        assertThat(reversalPlans).hasSize(1);
        assertThat(reversalPlans.get(0).getAutoAttemptedAt()).isNotNull();
    }

    // —— 场景 5：barClosedAt 纯函数（周期 → 收盘时点；未知周期回退写库时间） ——

    @Test
    void barClosedAtAddsIntervalDuration() {
        Instant open = Instant.parse("2026-12-01T00:00:00Z");
        Instant created = Instant.parse("2026-12-10T08:00:00Z");

        assertThat(SignalPlanPoller.barClosedAt(signalOf("5m", open, created)))
                .isEqualTo(open.plusSeconds(300));
        assertThat(SignalPlanPoller.barClosedAt(signalOf("1h", open, created)))
                .isEqualTo(open.plusSeconds(3600));
        assertThat(SignalPlanPoller.barClosedAt(signalOf("1d", open, created)))
                .isEqualTo(open.plusSeconds(86400));
    }

    @Test
    void barClosedAtFallsBackToCreatedAtWhenIntervalUnknownOrBarTimeMissing() {
        Instant created = Instant.parse("2026-12-10T08:00:00Z");

        assertThat(SignalPlanPoller.barClosedAt(
                signalOf("7m", Instant.parse("2026-12-01T00:00:00Z"), created)))
                .isEqualTo(created);
        assertThat(SignalPlanPoller.barClosedAt(signalOf("5m", null, created)))
                .isEqualTo(created);
    }

    // —— 场景 6：1M / 1y 收盘时点走 UTC 日历（R3-1 / F-01） ——

    /** 纯函数日历表：评审实测的月线 / 年线收盘边界（旧实现按 30 / 365 天固定时长导致偏移）。 */
    @Test
    void barClosedAtUsesUtcCalendarForMonthAndYear() {
        Instant created = Instant.parse("2026-12-10T08:00:00Z");

        assertThat(SignalPlanPoller.barClosedAt(
                signalOf("5m", Instant.parse("2026-12-01T00:00:00Z"), created)))
                .isEqualTo(Instant.parse("2026-12-01T00:05:00Z"));
        // 28 天月：旧实现 30 天会算到 03-03（+2 天）
        assertThat(SignalPlanPoller.barClosedAt(
                signalOf("1M", Instant.parse("2026-02-01T00:00:00Z"), created)))
                .isEqualTo(Instant.parse("2026-03-01T00:00:00Z"));
        // 31 天月：旧实现 30 天会算到 01-31（−1 天）
        assertThat(SignalPlanPoller.barClosedAt(
                signalOf("1M", Instant.parse("2026-01-01T00:00:00Z"), created)))
                .isEqualTo(Instant.parse("2026-02-01T00:00:00Z"));
        // 闰年 2 月（29 天）
        assertThat(SignalPlanPoller.barClosedAt(
                signalOf("1M", Instant.parse("2024-02-01T00:00:00Z"), created)))
                .isEqualTo(Instant.parse("2024-03-01T00:00:00Z"));
        // 跨年
        assertThat(SignalPlanPoller.barClosedAt(
                signalOf("1M", Instant.parse("2026-12-01T00:00:00Z"), created)))
                .isEqualTo(Instant.parse("2027-01-01T00:00:00Z"));
        // 闰年 366 天：旧实现 365 天会算到 2024-12-31（−1 天）
        assertThat(SignalPlanPoller.barClosedAt(
                signalOf("1y", Instant.parse("2024-01-01T00:00:00Z"), created)))
                .isEqualTo(Instant.parse("2025-01-01T00:00:00Z"));
        // 未知周期回退写库时间
        assertThat(SignalPlanPoller.barClosedAt(
                signalOf("2M", Instant.parse("2026-01-01T00:00:00Z"), created)))
                .isEqualTo(created);
    }

    // —— 场景 7：开启后补算已收盘的 1M 旧 bar → 零计划 / 零影子 / 零订单（评审原例） ——

    /**
     * 2026-03-01 00:01 UTC 开启交易，runner 补出一根 2026-02-01 的月线信号（写库时间是「刚刚」）。
     * 月线实际在 03-01 00:00 收盘（早于开启）；旧实现按 30 天算出 03-03（+2 天、年龄为负），
     * 绕过新鲜度与生效时间校验建计划并记影子。注入固定时钟让该场景可测。
     */
    @Test
    void backfilledMonthBarClosedBeforeEnableIsRejectedWithInjectedClock() {
        Instant now = Instant.parse("2026-03-01T00:02:00Z");
        Fixture fixture = newEnabledTask("TB6", "1M");
        poller.useClock(Clock.fixed(now, ZoneOffset.UTC));
        try {
            backdateEnabledLog(fixture.task().getId(), Instant.parse("2026-03-01T00:01:00Z"));
            Instant barTime = Instant.parse("2026-02-01T00:00:00Z");
            seedBar(fixture.instrumentId(), "1M", barTime, 100);
            freshCursorAtHead();
            Signal signal = newSignal(fixture.task(), "BUY", barTime,
                    Map.of("stop", "93", "target", "121"));

            poller.pollOnce();

            assertThat(plansOfSignal(signal.getId())).isEmpty();
            assertThat(shadowsOfSignal(signal.getId())).isEmpty();
            assertThat(ordersOfAccount(fixture.account().getId())).isEmpty();
            assertThat(cursorId()).isGreaterThanOrEqualTo(signal.getId());

            // 游标已越过：再跑一轮仍不会补建
            poller.pollOnce();
            assertThat(plansOfSignal(signal.getId())).isEmpty();
            assertThat(shadowsOfSignal(signal.getId())).isEmpty();
            assertThat(ordersOfAccount(fixture.account().getId())).isEmpty();
        } finally {
            poller.useClock(Clock.systemUTC());
        }
    }

    // —— 场景 8：31 天月新鲜合法信号可通过 ——

    /**
     * 2026-04-01 00:02 UTC 轮询：2026-03-01 的月线在 04-01 00:00 收盘（31 天月）。
     * 旧实现按 30 天算到 03-31（年龄 24 小时）误判陈旧；日历口径应视为新鲜并通过。
     * 计划 createdAt 是真实时间（晚于注入时钟），只断言计划存在，不断言自动执行结果。
     */
    @Test
    void freshThirtyOneDayMonthBarCreatesPlanWithInjectedClock() {
        Instant now = Instant.parse("2026-04-01T00:02:00Z");
        Fixture fixture = newEnabledTask("TB7", "1M");
        poller.useClock(Clock.fixed(now, ZoneOffset.UTC));
        try {
            backdateEnabledLog(fixture.task().getId(), Instant.parse("2026-03-15T00:00:00Z"));
            Instant barTime = Instant.parse("2026-03-01T00:00:00Z");
            seedBar(fixture.instrumentId(), "1M", barTime, 100);
            freshCursorAtHead();
            Signal signal = newSignal(fixture.task(), "BUY", barTime,
                    Map.of("stop", "93", "target", "121"));

            poller.pollOnce();

            List<PositionPlan> plans = plansOfSignal(signal.getId());
            assertThat(plans).hasSize(1);
            PositionPlan plan = plans.get(0);
            assertThat(plan.getTradeTaskId()).isEqualTo(fixture.task().getId());
            assertThat(plan.getSignalId()).isEqualTo(signal.getId());
        } finally {
            poller.useClock(Clock.systemUTC());
        }
    }

    // —— 夹具 ——

    /** 一组真实开启的交易及其依赖（唯一账户 / 标的 / 策略 / 订阅）。 */
    private record Fixture(
            Account account, String instrumentId, Strategy strategy,
            TradeTask task, Instant enabledAt) {
    }

    /** 新建并真实开启一个 AUTO / PAPER 交易，返回 ENABLED 日志时间 E。 */
    private Fixture newEnabledTask(String prefix) {
        return newEnabledTask(prefix, DEFAULT_BAR_INTERVAL);
    }

    /** 指定周期新建并真实开启一个 AUTO / PAPER 交易（1M / 1y 等日历周期边界用）。 */
    private Fixture newEnabledTask(String prefix, String interval) {
        Long userId = seedUserId();
        User user = userRepository.findById(userId).orElseThrow();
        AuthUserPrincipal principal = new AuthUserPrincipal(
                user.getPublicId(), user.getId(), user.getRole(), user.getTokenVersion());
        Account account = newAccount(userId);
        String instrumentId = ensureCryptoInstrument(prefix);
        // 开启校验要求该标的该周期已有 K 线（与真实开启同口径）：必须先种 K 线再 enable
        seedBar(instrumentId, interval, Instant.now().minusSeconds(3 * 86400), 100);
        Strategy strategy = newStrategy(userId, instrumentId, interval);

        var view = tradeTaskService.create(principal, new CreateTradeTaskRequest(
                account.getPublicId().toString(), strategy.getPublicId().toString(),
                instrumentId, interval, "5000", "AUTO",
                null, null, null, null, null, null, null, null, null));
        TradeTask task = tradeTaskRepository.findByPublicId(view.publicId()).orElseThrow();
        EnableTradeTaskResponse enabled = tradeTaskService.enable(
                principal, view.publicId().toString(), new EnableTradeTaskRequest(null));
        assertThat(enabled.ok()).as("交易开启应成功：%s", enabled.failures()).isTrue();
        // 开启会写入资金桶（task.allocationId），重新读一遍拿到开启后的最新值
        task = tradeTaskRepository.findByPublicId(view.publicId()).orElseThrow();
        Instant enabledAt = tradeTaskLogRepository.findLatestEnabledAt(task.getId())
                .orElseThrow(() -> new AssertionError("交易开启后缺少 ENABLED 日志"));
        return new Fixture(account, instrumentId, strategy, task, enabledAt);
    }

    @BeforeAll
    void setUpClassUser() {
        cleanupClassUser();
        Instant now = Instant.now();
        userRepository.save(new User(
                UUID.randomUUID(), CLASS_EMAIL,
                "$2a$10$signalplantradeboundaryfixturehash000000000000000000",
                UserRole.USER, UserStatus.ACTIVE, 0, now, now));
    }

    @AfterAll
    void tearDownClassUser() {
        cleanupClassUser();
    }

    /**
     * 按依赖顺序清理本类独占用户的数据（可重复运行）：账户（连带 CASCADE 计划 / 持仓 / 资金桶 /
     * 风控 / 交易与日志）→ 信号 → 订阅 / 策略 → 用户。与 SignalPlanPollerTest 同口径。
     */
    private void cleanupClassUser() {
        transactionTemplate.executeWithoutResult(status -> {
            userRepository.findByEmailIgnoreCase(CLASS_EMAIL).ifPresent(user -> {
                List<Long> accountIds = accountRepository.findByUserIdOrderByCreatedAtDesc(user.getId())
                        .stream().map(Account::getId).toList();
                if (!accountIds.isEmpty()) {
                    accountRepository.findByUserIdOrderByCreatedAtDesc(user.getId()).forEach(account ->
                            bookRepository.findByAccountId(account.getId()).forEach(book -> {
                                book.setExecutionEnabled(false);
                                book.setUpdatedAt(Instant.now());
                            }));
                    entityManager.createQuery(
                                    "DELETE FROM Fill f WHERE f.orderId IN "
                                            + "(SELECT o.id FROM Order o WHERE o.accountId IN :ids)")
                            .setParameter("ids", accountIds).executeUpdate();
                    entityManager.createQuery("DELETE FROM Order o WHERE o.accountId IN :ids")
                            .setParameter("ids", accountIds).executeUpdate();
                    entityManager.createQuery("DELETE FROM Account a WHERE a.id IN :ids")
                            .setParameter("ids", accountIds).executeUpdate();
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

    /** 把交易最近一次 ENABLED 日志回拨到指定时刻（事务内原生 SQL，等价于「开启发生在过去」）。 */
    private void backdateEnabledLog(Long taskId, Instant at) {
        transactionTemplate.executeWithoutResult(status -> entityManager
                .createNativeQuery("update trade_task_logs set created_at = :t "
                        + "where trade_task_id = :id and event = 'ENABLED'")
                .setParameter("t", java.sql.Timestamp.from(at))
                .setParameter("id", taskId)
                .executeUpdate());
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

    private long cursorId() {
        return cursorRepository.findById(SignalPlanPoller.CURSOR_NAME)
                .map(ExecutionTaskCursor::getLastId)
                .orElse(0L);
    }

    private Account newAccount(Long userId) {
        Account account = new Account(
                UUID.randomUUID(), userId, "PAPER", "CRYPTO", "USDT",
                new BigDecimal("10000"), "trade-boundary-it-" + UUID.randomUUID(), Instant.now());
        account.setCategory(Account.CATEGORY_CRYPTO);
        return accountRepository.save(account);
    }

    private String ensureCryptoInstrument(String prefix) {
        String instrumentId = "BINANCE:SPOT:" + prefix + UUID.randomUUID().toString().substring(0, 6).toUpperCase();
        Instant now = Instant.now();
        instrumentRepository.save(new Instrument(
                instrumentId, AssetClass.CRYPTO, "BINANCE", prefix + "USDT",
                "交易边界测试", prefix, "USDT", "SPOT", "ACTIVE", now, now));
        return instrumentId;
    }

    private Strategy newStrategy(Long userId, String instrumentId) {
        return newStrategy(userId, instrumentId, DEFAULT_BAR_INTERVAL);
    }

    private Strategy newStrategy(Long userId, String instrumentId, String interval) {
        Strategy strategy = new Strategy(
                UUID.randomUUID(), userId, "trade-boundary-it-" + UUID.randomUUID(), "CRYPTO",
                instrumentId, interval, "ACTIVE", 0, null, Instant.now(), Instant.now());
        strategy.setExecutionJson(com.tradepulse.strategy.support.ExecutionConfigFactory.defaultOff());
        return strategyRepository.save(strategy);
    }

    private Candle seedBar(String instrumentId, Instant barTime, long close) {
        return seedBar(instrumentId, DEFAULT_BAR_INTERVAL, barTime, close);
    }

    private Candle seedBar(String instrumentId, String interval, Instant barTime, long close) {
        BigDecimal closePrice = BigDecimal.valueOf(close);
        return candleRepository.save(new Candle(
                instrumentId, "BINANCE", interval, barTime,
                closePrice, closePrice.add(BigDecimal.ONE), closePrice.subtract(BigDecimal.ONE), closePrice,
                new BigDecimal("100"), "TEST", Instant.now(), Instant.now()));
    }

    private Signal newSignal(TradeTask task, String side, Instant barTime, Map<String, Object> payload) {
        return signalRepository.save(new Signal(
                task.getStrategyId(), null, task.getSubscriptionId(), task.getInstrumentId(),
                task.getBarInterval(), side, new BigDecimal("1"), barTime, payload,
                "trade-boundary-test", Instant.now()));
    }

    private static Signal signalOf(String interval, Instant barTime, Instant createdAt) {
        return new Signal(null, null, null, "TEST:UNIT", interval, "BUY",
                BigDecimal.ONE, barTime, Map.of(), "unit-test", createdAt);
    }

    private List<PositionPlan> plansOfSignal(Long signalId) {
        return planRepository.findAll().stream()
                .filter(plan -> signalId.equals(plan.getSignalId()))
                .toList();
    }

    private List<ShadowOrder> shadowsOfSignal(Long signalId) {
        return shadowOrderRepository.findBySignalId(signalId).map(List::of).orElse(List.of());
    }

    private List<Order> ordersOfAccount(Long accountId) {
        return orderRepository.findByAccountIdOrderByCreatedAtDesc(accountId);
    }
}
