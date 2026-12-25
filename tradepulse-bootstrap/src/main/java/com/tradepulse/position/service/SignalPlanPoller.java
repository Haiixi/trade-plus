package com.tradepulse.position.service;

import java.math.BigDecimal;
import java.math.RoundingMode;
import java.time.Clock;
import java.time.Duration;
import java.time.Instant;
import java.util.ArrayList;
import java.util.Collections;
import java.util.EnumMap;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.Objects;
import java.util.Optional;
import java.util.UUID;

import org.springframework.beans.factory.annotation.Value;
import org.springframework.data.domain.PageRequest;
import org.springframework.dao.DataIntegrityViolationException;
import org.springframework.scheduling.annotation.Scheduled;
import org.springframework.stereotype.Component;
import org.springframework.transaction.support.TransactionTemplate;

import com.tradepulse.auth.domain.User;
import com.tradepulse.auth.repo.UserRepository;
import com.tradepulse.auth.security.AuthUserPrincipal;
import com.tradepulse.book.domain.Book;
import com.tradepulse.book.repo.BookRepository;
import com.tradepulse.chart.support.ChartBarClock;
import com.tradepulse.execution.AdmissionResult;
import com.tradepulse.execution.RealExecutionAdmissionService;
import com.tradepulse.marketdata.domain.Candle;
import com.tradepulse.marketdata.repo.CandleRepository;
import com.tradepulse.paper.domain.Account;
import com.tradepulse.paper.domain.Position;
import com.tradepulse.paper.repo.AccountRepository;
import com.tradepulse.paper.repo.PositionRepository;
import com.tradepulse.paper.service.PaperPositionService;
import com.tradepulse.permission.domain.PermissionPayload;
import com.tradepulse.permission.service.PermissionGate;
import com.tradepulse.permission.service.PermissionStateService;
import com.tradepulse.position.domain.AllocationCalculator;
import com.tradepulse.position.domain.AllocationConfig;
import com.tradepulse.position.domain.AllocationSnapshot;
import com.tradepulse.position.domain.Calculation;
import com.tradepulse.position.domain.Decimals;
import com.tradepulse.position.domain.ExecutionTaskCursor;
import com.tradepulse.alert.domain.AlertLevel;
import com.tradepulse.alert.service.AlertEventService;
import com.tradepulse.position.domain.Layer;
import com.tradepulse.position.domain.Period;
import com.tradepulse.position.domain.RiskLimits;
import com.tradepulse.position.domain.RiskTier;
import com.tradepulse.position.domain.PositionPlan;
import com.tradepulse.position.domain.Side;
import com.tradepulse.position.domain.ShadowOrder;
import com.tradepulse.position.domain.ShadowSettlement;
import com.tradepulse.position.dto.request.CalculatePositionPlanRequest;
import com.tradepulse.position.dto.request.SavePlanRequest;
import com.tradepulse.position.dto.response.PlanViews;
import com.tradepulse.position.repo.ExecutionTaskCursorRepository;
import com.tradepulse.position.domain.StrategyAllocation;
import com.tradepulse.position.repo.PositionPlanRepository;
import com.tradepulse.position.repo.StrategyAllocationRepository;
import com.tradepulse.position.repo.ShadowOrderRepository;
import com.tradepulse.strategy.domain.Signal;
import com.tradepulse.strategy.domain.Strategy;
import com.tradepulse.strategy.repo.SignalRepository;
import com.tradepulse.strategy.repo.StrategyRepository;
import com.tradepulse.subscription.domain.StrategySubscription;
import com.tradepulse.subscription.repo.StrategySubscriptionRepository;
import com.tradepulse.zone.domain.Zone;
import com.tradepulse.zone.repo.ZoneRepository;

import io.micrometer.core.instrument.MeterRegistry;
import lombok.RequiredArgsConstructor;
import lombok.extern.slf4j.Slf4j;
import tools.jackson.databind.json.JsonMapper;

/**
 * 信号计划轮询器（需求 §15.3 D6/D7/Q7）：按 id 游标增量扫描 {@code signals}，
 * 对可执行的信号生成仓位计划（DRAFT）并按执行模式派发：
 *
 * <ul>
 *   <li>执行上下文为 PAPER（订阅 execution_json / 融合组合）→ 建计划（风险预算 / 分仓 / 限额），
 *   随后按执行模式派发：AUTO / AUTO_LIMITED → 预检自动下单（每个计划只尝试一次）；
 *   MANUAL → 计划停在 DRAFT 等人工确认，并记一条影子订单（假设仓位统计）；</li>
 *   <li>执行上下文为 LIVE → 本批不建计划（计划链路只能下 PAPER 单），只记影子订单；</li>
 *   <li>OFF / 上下文缺失 / 非 BUY-SELL / 信号过旧 → 跳过，只推进游标。</li>
 * </ul>
 *
 * <p>安全关键：游标行不存在时初始化为<b>当前最大信号 id</b>——上线首轮绝不回放历史信号。
 * 每个信号独立事务，单个失败只记日志；影子订单只做记录与假设盈亏统计，
 * 不写任何 orders / positions / accounts 数据。
 */
@Component
@RequiredArgsConstructor
@Slf4j
public class SignalPlanPoller {

    static final String CURSOR_NAME = "signals_plan.last_id";
    private static final int BATCH = 100;
    private static final int SWEEP_BATCH = 100;
    /** ATR(14) 至少需要 15 根 K 线；回看窗口上限。 */
    private static final int ATR_WINDOW = 60;
    private static final int ATR_MIN_BARS = 15;
    private static final int ATR_LENGTH = 14;

    private final SignalRepository signalRepository;
    private final StrategyRepository strategyRepository;
    private final StrategySubscriptionRepository subscriptionRepository;
    private final BookRepository bookRepository;
    private final AccountRepository accountRepository;
    private final AccountValuationService valuationService;
    private final PositionAllocationService allocationService;
    private final RiskLimitService riskLimitService;
    private final AlertEventService alertEventService;
    private final StrategyAllocationRepository allocationRepository;
    private final PositionPlanService planService;
    private final TradePlanOpeningGuard openingGuard;
    private final PositionPlanRepository planRepository;
    private final ExecutionModeService executionModeService;
    private final CandleRepository candleRepository;
    private final ShadowOrderRepository shadowOrderRepository;
    private final ExecutionTaskCursorRepository cursorRepository;
    private final ZoneRepository zoneRepository;
    private final PermissionStateService permissionStateService;
    private final PermissionGate permissionGate;
    private final PositionRepository positionRepository;
    private final PaperPositionService paperPositionService;
    private final UserRepository userRepository;
    private final com.tradepulse.trade.repo.TradeTaskRepository tradeTaskRepository;
    private final com.tradepulse.trade.repo.TradeTaskLogRepository tradeTaskLogRepository;
    private final RealExecutionAdmissionService realExecutionAdmissionService;
    private final TransactionTemplate transactionTemplate;
    private final JsonMapper jsonMapper;
    private final MeterRegistry meterRegistry;

    /** 开关（主配置默认 true；测试上下文关闭，需要时直接调用 {@link #pollOnce()}）。 */
    @Value("${tradepulse.execution.signal-plan-enabled:true}")
    private boolean enabled = true;

    /** 信号最大回看年龄（秒）：按 bar 收盘时点计——更旧的信号按过期价格下单没有意义，只推进游标。 */
    @Value("${tradepulse.execution.signal-plan-max-age-seconds:300}")
    private long maxAgeSeconds = 300;

    /** 信号计划 DRAFT 保留时长（分钟）：超时未确认自动置为 EXPIRED（只作用于 SIGNAL 来源）。 */
    @Value("${tradepulse.execution.signal-plan-ttl-minutes:1440}")
    private long ttlMinutes = 1440;

    /** 影子订单最大持有 K 线数：超过后按最后一根收盘价结算。 */
    @Value("${tradepulse.execution.shadow-max-bars:200}")
    private int shadowMaxBars = 200;

    /** 影子结算节流间隔（毫秒）：OPEN 影子按行情结算的扫描周期下限（0 = 每轮都结算，测试用）。 */
    @Value("${tradepulse.execution.shadow-settle-interval-millis:60000}")
    private long shadowSettleIntervalMillis = 60000;

    /** 上次结算时间戳（内存态，单实例部署；进程重启后首轮会补一次结算）。 */
    private volatile long lastSettleAtMillis = 0L;

    /** 轮询时钟：生产 UTC 系统时钟；测试注入固定时钟以覆盖「开启后补算已收盘旧 bar」的时间边界。 */
    private Clock clock = Clock.systemUTC();

    /** 测试注入时钟（包级可见）：只影响 {@link #pollOnce()} 的当前时间判定。 */
    void useClock(Clock clock) {
        this.clock = clock == null ? Clock.systemUTC() : clock;
    }

    @Scheduled(fixedDelayString = "${tradepulse.execution.signal-plan-poll-millis:5000}")
    public void poll() {
        if (!enabled) {
            return;
        }
        try {
            pollOnce();
        } catch (RuntimeException ex) {
            log.warn("信号计划轮询失败：{}", ex.getMessage());
        }
    }

    /** 单轮处理：游标 → 信号 → 补派发 → TTL 过期 → 影子结算。公开供测试直接调用。 */
    public void pollOnce() {
        initCursorIfNeeded();
        long lastId = currentCursorId();
        List<Signal> signals = signalRepository.findByIdGreaterThanOrderByIdAsc(
                lastId, PageRequest.of(0, BATCH));
        long newest = lastId;
        Instant now = clock.instant();
        for (Signal signal : signals) {
            try {
                CreatedPlan created = handleSignal(signal, now);
                if (created != null) {
                    dispatch(created);
                }
            } catch (DataIntegrityViolationException dup) {
                // 同一信号已有计划 / 影子（多实例并发或重跑）：唯一索引兜底，视为已处理
                log.debug("信号 #{} 已有计划或影子，跳过：{}", signal.getId(), dup.getMessage());
            } catch (RuntimeException ex) {
                log.warn("信号 #{} 生成计划失败：{}", signal.getId(), ex.getMessage());
            }
            newest = Math.max(newest, signal.getId());
        }
        if (!signals.isEmpty()) {
            advanceCursor(newest);
        }
        dispatchPendingPlans(now);
        expireStaleSignalDrafts(now);
        settleAndReplaceShadowOrders();
    }

    // —— 游标（独立事务） ——

    /** 游标行不存在时初始化为当前最大信号 id：上线首轮绝不回放历史信号。 */
    private void initCursorIfNeeded() {
        transactionTemplate.executeWithoutResult(status -> {
            if (cursorRepository.findById(CURSOR_NAME).isEmpty()) {
                long maxId = signalRepository.findFirstByOrderByIdDesc()
                        .map(Signal::getId)
                        .orElse(0L);
                cursorRepository.save(ExecutionTaskCursor.of(CURSOR_NAME, maxId));
            }
        });
    }

    private long currentCursorId() {
        return cursorRepository.findById(CURSOR_NAME)
                .map(ExecutionTaskCursor::getLastId)
                .orElse(0L);
    }

    private void advanceCursor(long id) {
        transactionTemplate.executeWithoutResult(status -> {
            cursorRepository.findById(CURSOR_NAME).ifPresent(cursor -> {
                cursor.advance(id);
                cursorRepository.save(cursor);
            });
        });
    }

    // —— 单个信号 → 计划（独立事务） ——

    /** 建好的计划摘要：计划事务提交后用于派发。 */
    record CreatedPlan(
            Long planId, String planPublicId, Long userId, Long accountId,
            Long strategyId, String instrumentId, Long signalId) {
    }

    /**
     * 单个信号处理：幂等预检 → 年龄 → 方向 → 执行上下文 → 入场 K 线 →
     * LIVE 记影子（独立事务）/ PAPER 建计划（独立事务，失败回滚后另起独立事务记 PLAN_REJECTED 影子）。
     * 返回待派发的计划；null = 本信号按规则跳过（游标照常推进）。
     * {@link DataIntegrityViolationException}（并发重复）原样上抛，由 pollOnce 视为已处理。
     */
    private CreatedPlan handleSignal(Signal signal, Instant now) {
        if (planRepository.existsBySignalId(signal.getId())
                || shadowOrderRepository.findBySignalId(signal.getId()).isPresent()) {
            return null;
        }
        // 新鲜度按 bar 收盘时点判：runner 补算历史行情时写库时间永远是「刚刚」，
        // 用 createdAt 判会让开启前收盘的旧 bar 通过（P0 自动下单边界）
        Instant barClosedAt = barClosedAt(signal);
        if (barClosedAt.isBefore(now.minusSeconds(maxAgeSeconds))) {
            log.info("信号 #{} 跳过自动交易 SIGNAL_STALE: bar 收盘 {} 距今 {} 秒 > {}",
                    signal.getId(), barClosedAt,
                    Duration.between(barClosedAt, now).toSeconds(), maxAgeSeconds);
            return null;
        }
        Side side = parseSide(signal.getSide());
        if (side == null) {
            return null;
        }
        PermissionPayload permission = PermissionPayload.from(signal.getPayload());
        ExecutionContext ctx = resolveContext(signal);
        if (ctx == null) {
            return null;
        }
        // 交易生效时间边界：开启前已收盘的 bar 不得建计划 / 记影子 / 反向平仓（补写时间不重置有效期）
        Instant taskEffectiveAt = resolveTaskEffectiveAt(ctx.tradeTaskId());
        if (taskEffectiveAt != null && barClosedAt.isBefore(taskEffectiveAt)) {
            log.info("信号 #{} 跳过自动交易 SIGNAL_BEFORE_TASK_ENABLED: bar 收盘 {} 早于交易 {} 生效时间 {}",
                    signal.getId(), barClosedAt, ctx.tradeTaskId(), taskEffectiveAt);
            return null;
        }
        // B30：先落权限状态（含变化提醒），即使后续因缺少 K 线跳过也能观测
        if (permission != null) {
            permissionStateService.observe(ctx.userId(), signal, permission);
        }
        Candle entryCandle = candleAt(signal.getInstrumentId(), signal.getBarInterval(), signal.getBarTime());
        if (entryCandle == null) {
            log.debug("信号 #{} 缺少入场 K 线（{} @{}），跳过",
                    signal.getId(), signal.getInstrumentId(), signal.getBarTime());
            return null;
        }
        BigDecimal entry = entryCandle.getClose();
        // B31：MTF_PERMISSION 权限闸门（旧信号 permission == null 放行）
        PermissionGate.Decision permissionDecision = permissionGate.evaluate(permission, side);
        if (!permissionDecision.allowed()) {
            String reason = permissionDecision.code() + ": " + permissionDecision.reason();
            log.info("信号 #{} 权限拦截：{}", signal.getId(), reason);
            permissionStateService.publishDirectionVetoed(ctx.userId(), signal, reason);
            savePlanRejectedShadow(signal, ctx, side, entry, reason);
            return null;
        }
        String structuredRejection = structuredRejection(signal, side);
        if (structuredRejection != null) {
            log.info("信号 #{} 结构化拒单：{}", signal.getId(), structuredRejection);
            if (structuredRejection.startsWith("MTF_CONFLICT")) {
                publishMtfConflict(ctx.userId(), signal, structuredRejection);
            }
            savePlanRejectedShadow(signal, ctx, side, entry, structuredRejection);
            return null;
        }
        String cooldownRejection = reversalCooldownRejection(signal, ctx, side);
        if (cooldownRejection != null) {
            log.info("信号 #{} 冷却期拒单：{}", signal.getId(), cooldownRejection);
            savePlanRejectedShadow(signal, ctx, side, entry, cooldownRejection);
            return null;
        }
        boolean paperChannel = ctx.mode() == ExecutionChannel.PAPER;
        boolean realExecution = isRealExecution(ctx);
        ReversalOutcome reversal = ReversalOutcome.NONE;
        if (paperChannel) {
            // B22 + R35-2：反向信号 P0 默认「只平不开」——先平掉本交易反向旧仓，再判断每日开仓上限；
            // 权限闸门 / 结构化 / 冷却期仍在此前（不改顺序）。上限只作用于其后的开新仓部分。
            reversal = closeOppositeLong(ctx, signal, side);
            if (reversal == ReversalOutcome.FAILED) {
                String reason = "REVERSAL_CLOSE_FAILED: 反向旧仓平仓失败，已跳过开新仓";
                savePlanRejectedShadow(signal, ctx, side, entry, reason);
                return null;
            }
        }
        String capRejection = dailySignalCapRejection(signal, ctx);
        if (capRejection != null) {
            log.info("信号 #{} 超每日上限：{}", signal.getId(), capRejection);
            savePlanRejectedShadow(signal, ctx, side, entry, capRejection);
            return null;
        }
        if (!paperChannel) {
            if (realExecution) {
                // R20：LIVE 上下文且交易为 REAL 时不再写 LIVE_NOT_SUPPORTED 影子；计划生成前先跑资格口径准入，
                // 失败只落 PLAN_REJECTED 影子（原因 REAL_ADMISSION:<code>），不建计划不建订单。
                AdmissionResult admission = realExecutionAdmissionService.evaluatePlan(
                        ctx.tradeTaskId(), side.name());
                if (!admission.allowed()) {
                    String code = admission.firstFailedCode();
                    String reason = "REAL_ADMISSION:" + (code == null ? "UNKNOWN" : code);
                    log.info("信号 #{} 真实执行准入未通过：{}", signal.getId(), reason);
                    savePlanRejectedShadow(signal, ctx, side, entry, reason);
                    return null;
                }
            }
            if (ctx.mode() == ExecutionChannel.LIVE && !realExecution) {
                // LIVE 影子：与 PAPER 同一套规则推导止损 / 止盈（quantity / notional 仍为空，本批不建计划）；
                // 推导不出止损（无 payload 且 K 线不足）时留空，靠 MAX_HOLDING 到期结算
                StopTarget derived = deriveStopTarget(signal, side, entry);
                BigDecimal stop = derived == null ? null : derived.stop();
                BigDecimal target = derived == null ? null : derived.target();
                transactionTemplate.executeWithoutResult(status -> {
                    ShadowOrder shadow = ShadowOrder.open(
                            ctx.userId(), ctx.accountId(), ctx.strategyId(), ctx.bookId(),
                            signal.getId(), null, signal.getInstrumentId(), signal.getBarInterval(),
                            periodForInterval(signal.getBarInterval()).name(), side, entry,
                            stop, target, null, null,
                            ShadowOrder.Reason.LIVE_NOT_SUPPORTED, null);
                    shadow.setTradeTaskId(ctx.tradeTaskId());
                    shadowOrderRepository.save(shadow);
                });
                return null;
            }
            // REAL 交易保持既有闸门顺序（每日上限 / 准入在前，反向平仓在后）；本轮不改 REAL 行为。
            if (realExecution) {
                reversal = closeOppositeLong(ctx, signal, side);
                if (reversal == ReversalOutcome.FAILED) {
                    String reason = "REVERSAL_CLOSE_FAILED: 反向旧仓平仓失败，已跳过开新仓";
                    savePlanRejectedShadow(signal, ctx, side, entry, reason);
                    return null;
                }
            }
        }
        boolean reversalManual = reversal == ReversalOutcome.CLOSED;
        try {
            return transactionTemplate.execute(
                    status -> createPlanForSignal(
                            signal, ctx, side, entryCandle, permission, reversalManual));
        } catch (PlanCalculationRejected rejected) {
            log.info("信号 #{} 计划计算未通过：{}", signal.getId(), rejected.getMessage());
            savePlanRejectedShadow(signal, ctx, side, entry, rejected.getMessage());
            return null;
        } catch (DataIntegrityViolationException dup) {
            // 并发重复：唯一索引兜底，交由 pollOnce 视为已处理，不记 PLAN_REJECTED
            throw dup;
        } catch (RuntimeException ex) {
            log.warn("信号 #{} 生成计划失败：{}", signal.getId(), ex.getMessage());
            savePlanRejectedShadow(signal, ctx, side, entry, ex.getMessage());
            return null;
        }
    }

    /** B22 反向处理结果：没有反向仓 / 已平旧仓 / 平仓失败。 */
    enum ReversalOutcome {
        NONE, CLOSED, FAILED
    }

    /**
     * B22 / V66 D3：只检测本交易（{@code ctx.tradeTaskId()}）在同账户同标的的反向自有持仓
     * （多空都处理：卖出信号平多头，买入信号平空头；按交易归属匹配，不限资金桶）。
     * 同桶其他交易的份额与归属未定（trade_task_id 为 NULL）的存量行都不算、也不得被平。
     * 反向信号到达时先按市价逐份额平掉本交易旧仓；新仓计划由调用方标记为人工确认。
     */
    private ReversalOutcome closeOppositeLong(ExecutionContext ctx, Signal signal, Side side) {
        List<Position> positions = positionRepository
                .findAllByAccountIdAndInstrumentId(ctx.accountId(), signal.getInstrumentId());
        String targetDirection = side == Side.SHORT ? "LONG" : "SHORT";
        List<Position> opposite = positions.stream()
                .filter(position -> Objects.equals(ctx.tradeTaskId(), position.getTradeTaskId()))
                .filter(position -> targetDirection.equalsIgnoreCase(position.getDirection()))
                .filter(position -> position.getQuantity() != null && position.getQuantity().signum() > 0)
                .toList();
        if (opposite.isEmpty()) {
            return ReversalOutcome.NONE;
        }
        User user = userRepository.findById(ctx.userId()).orElse(null);
        if (user == null) {
            return ReversalOutcome.FAILED;
        }
        AuthUserPrincipal principal = new AuthUserPrincipal(
                user.getPublicId(), user.getId(), user.getRole(), user.getTokenVersion());
        try {
            for (Position position : opposite) {
                paperPositionService.closePositionShare(
                        principal, ctx.accountPublicId().toString(), position, null);
            }
            log.info("信号 #{} 反向：已平掉 {} 的 {} 持仓",
                    signal.getId(), signal.getInstrumentId(), targetDirection);
            return ReversalOutcome.CLOSED;
        } catch (RuntimeException ex) {
            log.warn("信号 #{} 反向平仓失败：{}", signal.getId(), ex.getMessage());
            return ReversalOutcome.FAILED;
        }
    }

    /** 计划计算未通过（保存异常 / 无法确定止损）的信号级异常：携带可展示的原因。 */
    private static final class PlanCalculationRejected extends RuntimeException {
        private PlanCalculationRejected(String message) {
            super(message);
        }
    }

    /**
     * B23：单订阅每日计划上限 3 条。第 4 条起只记 PLAN_REJECTED 影子（不建计划、不下单）。
     * 用计划创建时间归属自然日，轮询器近实时处理，等价于信号日。
     */
    private String dailySignalCapRejection(Signal signal, ExecutionContext ctx) {
        if (ctx.subscriptionId() == null) {
            return null;
        }
        java.time.Instant from = signal.getBarTime()
                .atZone(java.time.ZoneOffset.UTC)
                .toLocalDate()
                .atStartOfDay(java.time.ZoneOffset.UTC)
                .toInstant();
        java.time.Instant to = from.plus(1, java.time.temporal.ChronoUnit.DAYS);
        long count = planRepository
                .countBySubscriptionIdAndCreatedAtBetweenExcludingDraftReversal(
                        ctx.subscriptionId(), from, to);
        if (count >= 3) {
            return "DAILY_SIGNAL_LIMIT: " + count + "/3";
        }
        return null;
    }

    /**
     * B25 执行层冷却：止损离场后 3 根 K 线内不反向开仓。
     * 用影子单的 STOP 结算时刻与信号 bar 时间之间的 K 线根数判断（不依赖持仓是否真实存在）。
     */
    private String reversalCooldownRejection(Signal signal, ExecutionContext ctx, Side side) {
        ShadowOrder lastStop = shadowOrderRepository
                .findFirstByAccountIdAndInstrumentIdAndCloseReasonOrderByClosedAtDesc(
                        ctx.accountId(), signal.getInstrumentId(), ShadowOrder.CloseReason.STOP.name())
                .orElse(null);
        if (lastStop == null || lastStop.getClosedAt() == null || lastStop.sideEnum() == side) {
            return null;
        }
        List<Candle> bars = candleRepository
                .findByInstrumentIdAndBarIntervalAndOpenTimeAfterOrderByOpenTimeAsc(
                        signal.getInstrumentId(), signal.getBarInterval(), lastStop.getClosedAt(),
                        PageRequest.of(0, 3));
        long completed = bars.stream()
                .filter(bar -> bar.getOpenTime().isBefore(signal.getBarTime()))
                .count();
        if (completed < 3) {
            return "COOLDOWN_3_BARS: 止损后仅 " + completed + "/3 根，暂停反向开仓";
        }
        return null;
    }

    /** B26：MTF 冲突默认不交易，同时发提醒（API 侧已有拒单影子，缺的是提醒）。 */
    private void publishMtfConflict(Long userId, Signal signal, String reason) {
        if (userId == null) {
            return;
        }
        try {
            Map<String, Object> payload = new java.util.LinkedHashMap<>();
            payload.put("signalId", signal.getId());
            payload.put("strategyId", signal.getStrategyId());
            payload.put("instrumentId", signal.getInstrumentId());
            payload.put("interval", signal.getBarInterval());
            payload.put("reason", reason);
            alertEventService.publish(
                    userId,
                    "MTF_CONFLICT",
                    AlertLevel.WARN,
                    "多周期冲突",
                    "信号 #" + signal.getId() + " 未交易：" + reason,
                    jsonMapper.writeValueAsString(payload),
                    "mtf-conflict:" + signal.getId());
        } catch (RuntimeException ex) {
            log.warn("信号 #{} 的 MTF 冲突提醒发布失败：{}", signal.getId(), ex.getMessage());
        }
    }

    /**
     * B21 结构化拒单：先校验区域引用是否仍可用，再校验 MTF 一致性。
     * 返回 null = 通过；否则返回带原因码的 detail（写入 PLAN_REJECTED 影子）。
     */
    private String structuredRejection(Signal signal, Side side) {
        Map<String, Object> payload = signal.getPayload() == null ? Map.of() : signal.getPayload();
        String zoneId = text(payload.get("zone_id"), null);
        if (zoneId != null) {
            UUID publicId;
            try {
                publicId = UUID.fromString(zoneId);
            } catch (IllegalArgumentException ex) {
                return "ZONE_INVALIDATED: zone_id 非法";
            }
            Zone zone = zoneRepository.findByPublicId(publicId).orElse(null);
            if (zone == null) {
                return "ZONE_INVALIDATED: 区域不存在";
            }
            if (!"ACTIVE".equals(zone.getStatus()) && !"MITIGATED".equals(zone.getStatus())) {
                return "ZONE_INVALIDATED: 状态 " + zone.getStatus();
            }
            String expectedDirection = side == Side.LONG ? "BULL" : "BEAR";
            if (!expectedDirection.equals(zone.getDirection())) {
                return "ZONE_INVALIDATED: 方向 " + zone.getDirection();
            }
        }
        Object trendState = payload.get("trend_state");
        if (trendState instanceof Map<?, ?> state) {
            Object exec = state.get("exec");
            Object htf = state.get("htf");
            if (exec != null && htf != null
                    && !String.valueOf(exec).equalsIgnoreCase(String.valueOf(htf))) {
                return "MTF_CONFLICT: exec=" + exec + " htf=" + htf;
            }
        }
        String trendExec = text(payload.get("trend_exec"), null);
        String trendHtf = text(payload.get("trend_htf"), null);
        if (trendExec != null && trendHtf != null && !trendExec.equalsIgnoreCase(trendHtf)) {
            return "MTF_CONFLICT: exec=" + trendExec + " htf=" + trendHtf;
        }
        return null;
    }

    /**
     * 计划计算未通过 → 记 PLAN_REJECTED 影子。必须在建计划的事务回滚<b>之后</b>用独立事务写：
     * planService.save 的异常已把外层事务标为 rollback-only，复用同一事务会被连带回滚。
     */
    private void savePlanRejectedShadow(Signal signal, ExecutionContext ctx, Side side,
                                        BigDecimal entry, String reason) {
        meterRegistry.counter(
                        "tradepulse.signal.plan",
                        "outcome", "rejected",
                        "reason", reasonCode(reason))
                .increment();
        transactionTemplate.executeWithoutResult(status -> {
            StopTarget derived = deriveStopTarget(signal, side, entry);
            ShadowOrder shadow = ShadowOrder.open(
                    ctx.userId(), ctx.accountId(), ctx.strategyId(), ctx.bookId(),
                    signal.getId(), null, signal.getInstrumentId(), signal.getBarInterval(),
                    periodForInterval(signal.getBarInterval()).name(), side, entry,
                    derived == null ? null : derived.stop(),
                    derived == null ? null : derived.target(),
                    null, null,
                    ShadowOrder.Reason.PLAN_REJECTED,
                    abbreviate(reason, 255));
            shadow.setTradeTaskId(ctx.tradeTaskId());
            shadowOrderRepository.save(shadow);
        });
    }

    /** 执行上下文档位：OFF 已在解析阶段过滤，这里只剩 PAPER / LIVE。 */
    enum ExecutionChannel {
        PAPER, LIVE
    }

    /** 信号 → 执行上下文：融合组合（bookId）优先，其次订阅 / 遗留策略 execution_json。 */
    record ExecutionContext(
            Long userId, Long accountId, UUID accountPublicId,
            ExecutionChannel mode, Long strategyId, Long subscriptionId, Long bookId,
            Long tradeTaskId) {

        /** 兼容构造：无交易归因（融合组合 / 遗留策略路径）。 */
        ExecutionContext(
                Long userId, Long accountId, UUID accountPublicId,
                ExecutionChannel mode, Long strategyId, Long subscriptionId, Long bookId) {
            this(userId, accountId, accountPublicId, mode, strategyId, subscriptionId, bookId, null);
        }
    }

    /** LIVE 上下文且交易显式声明 REAL：走计划链路（资格口径准入 + 建计划 + 派发），不再写 LIVE_NOT_SUPPORTED。 */
    private boolean isRealExecution(ExecutionContext ctx) {
        if (ctx.mode() != ExecutionChannel.LIVE || ctx.tradeTaskId() == null) {
            return false;
        }
        return tradeTaskRepository.findById(ctx.tradeTaskId())
                .map(task -> com.tradepulse.trade.domain.TradeTask.EXECUTION_CHANNEL_REAL
                        .equals(task.getExecutionChannel()))
                .orElse(false);
    }

    private ExecutionContext resolveContext(Signal signal) {
        if (signal.getBookId() != null) {
            Book book = bookRepository.findById(signal.getBookId()).orElse(null);
            if (book == null || !book.isExecutionEnabled() || book.getAccountId() == null) {
                return null;
            }
            Account account = accountRepository.findById(book.getAccountId()).orElse(null);
            if (account == null) {
                return null;
            }
            return new ExecutionContext(
                    book.getUserId(), account.getId(), account.getPublicId(),
                    channelOf(account, "LIVE".equalsIgnoreCase(book.getExecutionMode())
                            ? ExecutionChannel.LIVE
                            : ExecutionChannel.PAPER),
                    null, null, book.getId());
        }
        if (signal.getStrategyId() == null) {
            return null;
        }
        StrategySubscription subscription = null;
        if (signal.getSubscriptionId() != null) {
            subscription = subscriptionRepository.findById(signal.getSubscriptionId())
                    .filter(sub -> "ACTIVE".equalsIgnoreCase(sub.getStatus()))
                    .orElse(null);
        }
        if (subscription == null) {
            subscription = subscriptionRepository
                    .findFirstByStrategyIdAndInstrumentIdAndBarInterval(
                            signal.getStrategyId(), signal.getInstrumentId(), signal.getBarInterval())
                    .filter(sub -> "ACTIVE".equalsIgnoreCase(sub.getStatus()))
                    .orElse(null);
        }
        if (subscription != null) {
            ExecutionContext ctx = fromExecutionJson(
                    subscription.getExecutionJson(), subscription.getUserId(),
                    signal.getStrategyId(), subscription.getId(), null);
            // 交易归因（V51）：订阅 ↔ 交易一一对应，能确定交易时带上 tradeTaskId；
            // 交易未开启 / 已暂停由 dispatch 的交易守卫拦截（不自动执行）
            if (ctx != null) {
                Long tradeTaskId = tradeTaskRepository.findBySubscriptionId(subscription.getId())
                        .map(com.tradepulse.trade.domain.TradeTask::getId)
                        .orElse(null);
                return new ExecutionContext(
                        ctx.userId(), ctx.accountId(), ctx.accountPublicId(),
                        ctx.mode(), ctx.strategyId(), ctx.subscriptionId(), ctx.bookId(),
                        tradeTaskId);
            }
            return null;
        }
        // 无订阅时回退遗留 strategies.execution_json（Python 旧链路同口径）
        Strategy strategy = strategyRepository.findById(signal.getStrategyId()).orElse(null);
        if (strategy == null || strategy.getUserId() == null) {
            return null;
        }
        return fromExecutionJson(strategy.getExecutionJson(), strategy.getUserId(),
                signal.getStrategyId(), null, null);
    }

    /** 账户不是 PAPER 模式时一律按 LIVE 通道处理（只记影子，不建计划），与 execution_json 声明无关。 */
    private static ExecutionChannel channelOf(Account account, ExecutionChannel declared) {
        return "PAPER".equalsIgnoreCase(account.getMode()) ? declared : ExecutionChannel.LIVE;
    }

    /**
     * 交易生效时间：最近一次 ENABLED / RESUMED 日志时间；没有开启日志（如导入的存量交易）
     * 回退交易创建时间。无交易归因（融合组合 / 遗留策略路径）返回 null = 不约束。
     * 所有开启路径（手动开启、resumeByReason、定时开启）都经 TradeTaskService.doEnable 写这两类日志。
     */
    private Instant resolveTaskEffectiveAt(Long tradeTaskId) {
        if (tradeTaskId == null) {
            return null;
        }
        return tradeTaskLogRepository.findLatestEnabledAt(tradeTaskId)
                .orElseGet(() -> tradeTaskRepository.findById(tradeTaskId)
                        .map(com.tradepulse.trade.domain.TradeTask::getCreatedAt)
                        .orElse(null));
    }

    private ExecutionContext fromExecutionJson(
            Map<String, Object> execution, Long userId, Long strategyId,
            Long subscriptionId, Long bookId) {
        String mode = text(execution == null ? null : execution.get("mode"), "OFF").toUpperCase();
        if ("OFF".equals(mode)) {
            return null;
        }
        UUID accountPublicId = parseUuid(text(execution.get("accountPublicId"), null));
        if (accountPublicId == null) {
            return null;
        }
        Account account = accountRepository.findByPublicIdAndUserId(accountPublicId, userId).orElse(null);
        if (account == null) {
            return null;
        }
        return new ExecutionContext(
                userId, account.getId(), accountPublicId,
                channelOf(account, "LIVE".equals(mode) ? ExecutionChannel.LIVE : ExecutionChannel.PAPER),
                strategyId, subscriptionId, bookId);
    }

    /**
     * PAPER 上下文 → 计算 + 保存 DRAFT 计划 + 信号归因回填（同一事务）。
     * 计算输入不合法（含无法确定止损）抛 {@link PlanCalculationRejected}；
     * planService.save 的异常原样上抛——两者都由 handleSignal 落 PLAN_REJECTED 影子。
     */
    /** 订阅执行配置里的「子额度」（USDT 名义上限）；未配置返回 null。 */
    private BigDecimal resolveMaxNotional(Signal signal) {
        if (signal.getSubscriptionId() == null) {
            return null;
        }
        var subscription = subscriptionRepository.findById(signal.getSubscriptionId()).orElse(null);
        if (subscription == null || subscription.getExecutionJson() == null) {
            return null;
        }
        Object raw = subscription.getExecutionJson().get("maxNotional");
        if (raw == null || String.valueOf(raw).isBlank()) {
            return null;
        }
        try {
            return new BigDecimal(String.valueOf(raw).trim());
        } catch (NumberFormatException ex) {
            return null;
        }
    }

    /** 从订阅执行配置解析策略资金桶；未绑定/不可用时返回 null（回退账户级，兼容旧数据）。 */
    private StrategyAllocation resolveAllocation(Signal signal, ExecutionContext ctx, Account account) {
        if (signal.getSubscriptionId() == null) {
            return null;
        }
        var subscription = subscriptionRepository.findById(signal.getSubscriptionId()).orElse(null);
        if (subscription == null || subscription.getExecutionJson() == null) {
            return null;
        }
        Object raw = subscription.getExecutionJson().get("allocationPublicId");
        if (raw == null || String.valueOf(raw).isBlank()) {
            return null;
        }
        try {
            var allocation = allocationRepository
                    .findByPublicIdAndUserId(java.util.UUID.fromString(String.valueOf(raw).trim()), ctx.userId())
                    .orElse(null);
            if (allocation == null
                    || !allocation.active()
                    || !allocation.getAccountId().equals(account.getId())
                    || (ctx.strategyId() != null && !allocation.getStrategyId().equals(ctx.strategyId()))) {
                return null;
            }
            return allocation;
        } catch (IllegalArgumentException ex) {
            return null;
        }
    }

    private CreatedPlan createPlanForSignal(
            Signal signal, ExecutionContext ctx, Side side, Candle entryCandle,
            PermissionPayload permission, boolean reversalManual) {
        Account account = accountRepository.findById(ctx.accountId()).orElse(null);
        if (account == null) {
            return null;
        }
        StopTarget derived = deriveStopTarget(signal, side, entryCandle.getClose());
        if (derived == null) {
            throw new PlanCalculationRejected("无法确定止损价：信号未带止损且 K 线不足");
        }
        // B15：止损距离超过策略可接受上限时放弃信号（payload.max_stop_pct，缺省 8%）。
        Map<String, Object> payload = signal.getPayload() == null ? Map.of() : signal.getPayload();
        BigDecimal maxStopPct = decimalOf(payload.get("max_stop_pct"));
        if (maxStopPct == null || maxStopPct.signum() <= 0) {
            maxStopPct = new BigDecimal("0.08");
        }
        BigDecimal entry = entryCandle.getClose();
        BigDecimal stopPct = entry.subtract(derived.stop()).abs()
                .divide(entry, 8, java.math.RoundingMode.HALF_UP);
        if (stopPct.compareTo(maxStopPct) > 0) {
            throw new PlanCalculationRejected(
                    "STOP_TOO_WIDE: 止损距离 " + stopPct.stripTrailingZeros().toPlainString()
                            + " > 上限 " + maxStopPct.stripTrailingZeros().toPlainString());
        }
        StrategyAllocation allocation = resolveAllocation(signal, ctx, account);
        // 交易设了单笔风险比例（risk_pct）时，planRisk 再与它取较小值（V51）
        com.tradepulse.trade.domain.TradeTask tradeTask = ctx.tradeTaskId() == null
                ? null
                : tradeTaskRepository.findById(ctx.tradeTaskId()).orElse(null);
        BigDecimal tradeRiskCap = tradeTask == null ? null : tradeTask.getRiskPct();
        BigDecimal subscriptionMaxNotional = resolveMaxNotional(signal);
        // R35-1：PAPER 渠道（非反向待人工确认草稿）在计划阶段按有效单笔最大名义收敛；
        // REAL 渠道本轮保持现状（仍走既有准入、整单拒绝）。
        boolean applyConvergence = ctx.mode() == ExecutionChannel.PAPER && !reversalManual;
        PlanBuild build = buildPlanRequest(signal, ctx, side, entryCandle, account, derived, allocation,
                tradeTask, subscriptionMaxNotional, tradeRiskCap, permission, applyConvergence);
        CalculatePositionPlanRequest request = build.request();
        ConvergenceInfo convergence = null;
        if (applyConvergence && build.effectiveMaxNotional() != null) {
            Calculation before = planService.computeForPoller(request, account);
            BigDecimal beforeNotional = before.result().notional();
            if (beforeNotional.compareTo(build.effectiveMaxNotional()) > 0
                    && build.equity() != null && build.equity().signum() > 0
                    && build.entry() != null && build.entry().signum() > 0
                    && build.stopDistance() != null && build.stopDistance().signum() > 0) {
                // 有效单笔最大名义 → 隐含风险百分比（向下取整 8 位，只缩小不放大），
                // 复用 PositionSizer 的 8 位 / qtyStep 向下取整，计划内校验基于收敛后的数量。
                BigDecimal capRiskPct = build.effectiveMaxNotional()
                        .multiply(build.stopDistance())
                        .multiply(Decimals.HUNDRED)
                        .divide(build.equity().multiply(build.entry()), 8, RoundingMode.DOWN);
                // R36-1：收敛起点不高于基线口径（订阅折算后再乘 sizeMultiplier 的结果），只缩小不放大；
                // 若仍因取整略超上限，循环按 1e-8 递减直至满足 effectiveMaxNotional。
                Calculation after = null;
                CalculatePositionPlanRequest convergedRequest = null;
                BigDecimal effectiveRiskPct = capRiskPct.min(build.planRiskPct());
                for (int guard = 0; guard < 16; guard++) {
                    convergedRequest = newPlanRequest(signal, ctx, side, entryCandle, derived,
                            build.equity(), build.config(), build.period(), effectiveRiskPct);
                    after = planService.computeForPoller(convergedRequest, account);
                    if (after.result().notional().compareTo(build.effectiveMaxNotional()) <= 0
                            || effectiveRiskPct.signum() <= 0) {
                        break;
                    }
                    effectiveRiskPct = effectiveRiskPct
                            .subtract(new BigDecimal("0.00000001")).max(BigDecimal.ZERO);
                }
                convergence = new ConvergenceInfo(
                        before.result().qty(), after.result().qty(),
                        beforeNotional, after.result().notional(),
                        before.result().riskPct(), after.result().riskPct(),
                        build);
                String rejection = convergenceRejection(convergence, after);
                if (rejection != null) {
                    throw new PlanCalculationRejected(rejection);
                }
                request = convergedRequest;
            }
        }
        String note = signal.getBookId() != null
                ? "信号自动生成：组合 #" + signal.getBookId() + " @" + signal.getBarTime()
                : "信号自动生成：策略 #" + signal.getStrategyId() + " @" + signal.getBarTime();
        PlanViews.Plan saved = planService.save(ctx.userId(), new SavePlanRequest(request, note));
        PositionPlan plan = planRepository
                .findByPublicIdAndUserId(UUID.fromString(saved.publicId()), ctx.userId())
                .orElseThrow();
        plan.setOrigin(PositionPlan.Origin.SIGNAL.name());
        plan.setSignalId(signal.getId());
        plan.setStrategyId(ctx.strategyId());
        plan.setSubscriptionId(ctx.subscriptionId());
        plan.setBookId(ctx.bookId());
        plan.setTradeTaskId(ctx.tradeTaskId());
        if (allocation != null) {
            plan.setAllocationId(allocation.getId());
        }
        plan.setExecutionMode(ctx.mode() == ExecutionChannel.LIVE ? "LIVE" : "PAPER");
        plan.setPermissionState(permission == null ? null : permission.state());
        plan.setPermissionSizeMultiplier(permission == null ? null : permission.sizeMultiplier());
        if (convergence != null) {
            // R35-1：收敛事实写入 computed 结构化字段（只追加 convergence 键，不改既有键与顶层 converged 语义）
            Map<String, Object> computed = new LinkedHashMap<>();
            jsonMap(plan.getComputed()).forEach((key, value) ->
                    computed.put(String.valueOf(key), value));
            computed.put("convergence", convergence.toMap());
            plan.setComputed(jsonMapper.writeValueAsString(computed));
            String convergenceNote = convergence.note();
            plan.setExecutionNote(convergenceNote);
            if (ctx.tradeTaskId() != null) {
                tradeTaskLogRepository.save(com.tradepulse.trade.domain.TradeTaskLog.of(
                        ctx.tradeTaskId(), ctx.userId(),
                        com.tradepulse.trade.domain.TradeTaskLog.EVENT_PLAN_CONVERGED,
                        convergenceNote));
            }
        }
        if (reversalManual) {
            // P0 只平不开：计划已生成但不自动执行，等人工确认后再开新仓。
            // R36-2 / F-104：仅 PAPER 反向等待确认草稿置结构化标记；REAL 反向草稿保持基线不置标记，
            // 继续计入每日上限（REAL 闸门顺序不变）。
            plan.setAutoAttemptedAt(Instant.now());
            if (ctx.mode() == ExecutionChannel.PAPER) {
                plan.setReversalPendingConfirmation(true);
            }
            plan.setExecutionNote("反向信号：已平旧仓，等待人工确认开新仓（P0 只平不开）");
        }
        plan.touch();
        planRepository.save(plan);
        meterRegistry.counter("tradepulse.signal.plan", "outcome", "created").increment();
        return new CreatedPlan(
                plan.getId(), plan.getPublicId().toString(), ctx.userId(), ctx.accountId(),
                ctx.strategyId(), plan.getInstrumentId(), signal.getId());
    }

    /** 止损 / 止盈推导结果：atr 仅在 ATR 回退被采用时非空（一并带入计划输入）。 */
    record StopTarget(BigDecimal stop, BigDecimal target, BigDecimal atr) {
    }

    /**
     * 止损 / 止盈推导（PAPER 建计划与 LIVE 影子共用，避免规则漂移）：
     * 止损优先级 payload.stop（须在亏损一侧）→ payload 区间沿（LONG 下沿 / SHORT 上沿）→
     * ATR(14) × 周期档 ATR 区间中值回退；止盈：payload.target（盈利一侧）→ 止损距离 × 周期最小盈亏比。
     * 返回 null = 无法确定止损（信号未带止损 / 区间沿且 K 线不足 ATR 窗口）。
     *
     * <p>价格口径（2026-12-07）：先把入场价、止损价取整到 8 位小数，再从取整后的两者推止盈，
     * 且推导出的止盈按<b>远离入场价</b>的方向取整（做多向上 / 做空向下）——否则取整后重新计算的
     * 盈亏比有一半概率略低于周期下限、被 RR_MIN 拦截，信号计划被当成「计算被拒」记成影子单
     * （端到端自动下单时灵时不灵）。payload 自带且在盈利一侧的止盈保持原样（按四舍五入到 8 位）：
     * 它低于下限是信号本身的问题，照旧由 RR_MIN 拦截。ATR 只在需要回退时才查库（惰性求值）。
     */
    private StopTarget deriveStopTarget(Signal signal, Side side, BigDecimal entry) {
        Map<String, Object> payload = signal.getPayload() == null ? Map.of() : signal.getPayload();
        Object zoneTop = payload.get("zoneTop") != null ? payload.get("zoneTop") : payload.get("zone_top");
        Object zoneBottom = payload.get("zoneBottom") != null ? payload.get("zoneBottom") : payload.get("zone_bottom");
        return deriveStopTargetPure(
                side,
                entry,
                decimalOf(payload.get("stop")),
                decimalOf(zoneTop),
                decimalOf(zoneBottom),
                decimalOf(payload.get("target")),
                periodForInterval(signal.getBarInterval()),
                () -> atrAt(signal.getInstrumentId(), signal.getBarInterval(), signal.getBarTime()));
    }

    /**
     * 止损 / 止盈推导的纯计算（无 IO、包内可见便于单测）：ATR 通过 {@code atrProvider} 惰性提供
     * （只有 payload 止损与区间沿都不可用时才调用），确定性测试传固定值即可。
     * 返回 null = 无法确定止损（payload 止损 / 区间沿不可用且 ATR 为 null）。
     */
    static StopTarget deriveStopTargetPure(
            Side side,
            BigDecimal entryRaw,
            BigDecimal stopRaw,
            BigDecimal zoneTop,
            BigDecimal zoneBottom,
            BigDecimal targetRaw,
            Period period,
            java.util.function.Supplier<BigDecimal> atrProvider) {
        // 1) 入场价先取整到 8 位小数：后续校验（RR_MIN 等）都按取整后的价格判定
        BigDecimal entry = Decimals.of(entryRaw, Decimals.SCALE_PRICE);
        if (entry == null || entry.signum() <= 0) {
            return null;
        }

        BigDecimal atr = null;
        BigDecimal stop = stopRaw;
        if (stop == null || !onLossSide(side, entry, stop)) {
            stop = zoneStop(zoneTop, zoneBottom, side, entry);
        }
        if (stop == null) {
            atr = atrProvider.get();
            if (atr == null) {
                return null;
            }
            BigDecimal midMultiple = period.minAtrMultiple().add(period.maxAtrMultiple())
                    .divide(BigDecimal.valueOf(2), 2, RoundingMode.HALF_UP);
            stop = side == Side.LONG
                    ? entry.subtract(atr.multiply(midMultiple))
                    : entry.add(atr.multiply(midMultiple));
        }
        // 2) 止损价取整到 8 位小数
        stop = Decimals.of(stop, Decimals.SCALE_PRICE);

        BigDecimal target = targetRaw;
        if (target == null || !onProfitSide(side, entry, target)) {
            // 3) 从取整后的入场价与止损价推止盈，并按远离入场价的方向取整到 8 位小数：
            //    盈利距离只增不减，保证取整后盈亏比 ≥ 周期最小盈亏比
            BigDecimal stopDistance = side == Side.LONG
                    ? entry.subtract(stop)
                    : stop.subtract(entry);
            BigDecimal minRr = period.minRewardRisk();
            target = side == Side.LONG
                    ? entry.add(stopDistance.multiply(minRr)).setScale(Decimals.SCALE_PRICE, RoundingMode.UP)
                    : entry.subtract(stopDistance.multiply(minRr)).setScale(Decimals.SCALE_PRICE, RoundingMode.DOWN);
        }
        return new StopTarget(stop, target, atr);
    }


    /**
     * 计划计算输入：权益取账户估值（绑定策略资金桶时取桶金额，与自动执行预检 OrderRiskEvaluator 一致），
     * 杠杆 / 风险等级取分仓配置默认；止损 / 止盈用 deriveStopTarget 的结果。
     *
     * <p>R35-1：PAPER 渠道同时计算有效单笔最大名义（层级 / 总池剩余额度、交易 maxNotionalPerOrder、
     * 订阅 maxNotional 三者取小），由调用方据此收敛 planRisk；REAL / 反向草稿保留既有口径。
     */
    private PlanBuild buildPlanRequest(
            Signal signal, ExecutionContext ctx, Side side, Candle entryCandle,
            Account account, StopTarget derived, StrategyAllocation allocation,
            com.tradepulse.trade.domain.TradeTask tradeTask, BigDecimal subscriptionMaxNotional,
            BigDecimal tradeRiskCap, PermissionPayload permission, boolean applyConvergence) {
        BigDecimal entry = entryCandle.getClose();
        Period period = periodForInterval(signal.getBarInterval());
        AllocationConfig config = allocationService.configFor(account);

        // 绑定了策略资金桶时，按「桶预算」而不是账户总权益计算风险
        BigDecimal equity = allocation != null
                ? allocation.getAllocatedAmount()
                : valuationService.equityOf(account);
        RiskLimits limits = riskLimitService.effective(account.getUserId(), account.getId());
        // 计划风险取「周期档风险」与「账户生效单笔风险上限」的较小值：避免新账户
        // （默认 LOW 限额 2%）所有 INTRADAY 信号被 AUTO 预检永久拒绝。
        BigDecimal riskCap = limits.value(RiskLimits.MAX_RISK_PCT, RiskTier.LOW);
        BigDecimal planRisk = period.riskPct().min(riskCap);
        // 交易显式设置的单笔风险比例（trade_tasks.risk_pct）：再取较小值（V51）
        if (tradeRiskCap != null && tradeRiskCap.signum() > 0) {
            planRisk = planRisk.min(tradeRiskCap);
        }
        BigDecimal taskMaxNotional = tradeTask == null ? null : tradeTask.getMaxNotionalPerOrder();
        if (taskMaxNotional != null && taskMaxNotional.signum() <= 0) {
            taskMaxNotional = null;
        }
        // R36-3 / F-105：计划阶段与自动执行期使用同一权威上限——有交易归因时解析与自动执行相同的
        // 生效执行模式行（账户 > 策略 > 标的回退），与交易 maxNotionalPerOrder 取较小者（任一为空取另一）。
        // 无交易归因的遗留订阅计划保持既有口径（SignalPlanPollerTest 遗留 AUTO_LIMITED 场景不回归）。
        BigDecimal modeMaxNotional = tradeTask == null ? null
                : resolvedExecutionModeMaxNotional(account, ctx, signal);
        BigDecimal orderMaxNotional = minPositive(taskMaxNotional, modeMaxNotional);
        BigDecimal subMaxNotional = subscriptionMaxNotional != null
                && subscriptionMaxNotional.signum() > 0 ? subscriptionMaxNotional : null;

        // R36-1 / F-103：恢复基线顺序——订阅 maxNotional 先折算风险（不因 applyConvergence 跳过），
        // 再乘 B32 权限仓位乘数；之后的收敛只能在该结果之上继续缩小，不得放大。
        planRisk = applyMaxNotionalToRisk(planRisk, subMaxNotional, entry, derived.stop(), equity);
        // B32：权限建议仓位乘数（0.5 半仓 / 1 正常）；0 已在闸门拒绝，这里只处理 0..1。
        BigDecimal sizeMultiplier = permission == null ? BigDecimal.ONE : permission.sizeMultiplier();
        if (sizeMultiplier.signum() > 0 && sizeMultiplier.compareTo(BigDecimal.ONE) < 0) {
            planRisk = planRisk.multiply(sizeMultiplier);
        }

        BigDecimal layerCap = null;
        BigDecimal layerRemaining = null;
        BigDecimal totalRemaining = null;
        BigDecimal effectiveMaxNotional = null;
        List<String> capReasons = List.of();
        if (applyConvergence && equity != null && equity.signum() > 0) {
            // 已用名义口径与 OrderRiskEvaluator 一致：绑定资金桶时只计该桶（usedNotionalByAllocation），
            // 否则按账户各层估值口径 usedByLayer。
            Map<Layer, BigDecimal> used;
            if (allocation != null) {
                EnumMap<Layer, BigDecimal> scoped = new EnumMap<>(Layer.class);
                BigDecimal bucketUsed = positionRepository.usedNotionalByAllocation(allocation.getId());
                scoped.put(period.layer(), bucketUsed == null ? BigDecimal.ZERO : bucketUsed);
                used = scoped;
            } else {
                used = valuationService.usedByLayer(account);
            }
            AllocationSnapshot snapshot = AllocationCalculator.snapshot(equity, config, used);
            layerCap = snapshot.layerCapNotional().getOrDefault(period.layer(), BigDecimal.ZERO);
            layerRemaining = snapshot.layerRemainingNotional()
                    .getOrDefault(period.layer(), BigDecimal.ZERO);
            totalRemaining = snapshot.totalRemainingNotional();
            // AllocationCalculator.checkOpen 同时检查层级额度与总池 / 绝对硬顶：两者剩余取小
            BigDecimal quotaCap = layerRemaining.min(totalRemaining);
            String quotaReason = layerRemaining.compareTo(totalRemaining) <= 0
                    ? "LAYER_CAP" : "POSITION_CAP";
            List<BigDecimal> candidates = new ArrayList<>();
            List<String> candidateReasons = new ArrayList<>();
            candidates.add(quotaCap);
            candidateReasons.add(quotaReason);
            if (orderMaxNotional != null) {
                candidates.add(orderMaxNotional);
                candidateReasons.add("MAX_NOTIONAL_PER_ORDER");
            }
            if (subMaxNotional != null) {
                candidates.add(subMaxNotional);
                candidateReasons.add("SUBSCRIPTION_MAX_NOTIONAL");
            }
            effectiveMaxNotional = candidates.stream().min(BigDecimal::compareTo).orElse(null);
            List<String> reasons = new ArrayList<>();
            for (int i = 0; i < candidates.size(); i++) {
                if (candidates.get(i).compareTo(effectiveMaxNotional) == 0
                        && !reasons.contains(candidateReasons.get(i))) {
                    reasons.add(candidateReasons.get(i));
                }
            }
            capReasons = List.copyOf(reasons);
        }

        BigDecimal stopDistance = entry.subtract(derived.stop()).abs();
        CalculatePositionPlanRequest request = newPlanRequest(
                signal, ctx, side, entryCandle, derived, equity, config, period, planRisk);
        return new PlanBuild(request, planRisk, equity, entry, stopDistance, config, period,
                layerCap, layerRemaining, totalRemaining, taskMaxNotional, modeMaxNotional,
                orderMaxNotional, subMaxNotional, effectiveMaxNotional, capReasons);
    }

    /** R36-3：解析与自动执行期 `PositionPlanService.autoExecute` 相同的生效执行模式行上限。 */
    private BigDecimal resolvedExecutionModeMaxNotional(
            Account account, ExecutionContext ctx, Signal signal) {
        var mode = executionModeService.resolve(account.getId(), ctx.strategyId(), signal.getInstrumentId());
        BigDecimal value = mode == null ? null : mode.getMaxNotionalPerOrder();
        return value != null && value.signum() > 0 ? value : null;
    }

    private static BigDecimal minPositive(BigDecimal first, BigDecimal second) {
        if (first == null) {
            return second;
        }
        if (second == null) {
            return first;
        }
        return first.min(second);
    }

    /** 旧口径：把订阅执行配置的 maxNotional 折算成风险百分比并与当前 planRisk 取小。 */
    private static BigDecimal applyMaxNotionalToRisk(
            BigDecimal planRisk, BigDecimal maxNotional, BigDecimal entry, BigDecimal stop,
            BigDecimal equity) {
        if (maxNotional != null && maxNotional.signum() > 0 && stop != null
                && entry != null && entry.signum() > 0
                && equity != null && equity.signum() > 0) {
            BigDecimal stopPct = entry.subtract(stop).abs()
                    .divide(entry, 8, java.math.RoundingMode.HALF_UP);
            if (stopPct.signum() > 0) {
                BigDecimal capped = maxNotional.multiply(stopPct)
                        .divide(equity, 8, java.math.RoundingMode.HALF_UP)
                        .multiply(Decimals.HUNDRED);
                if (capped.compareTo(planRisk) < 0) {
                    return capped;
                }
            }
        }
        return planRisk;
    }

    /** 按给定 planRisk 组装仓位计算请求（字段映射与既有口径完全一致）。 */
    private CalculatePositionPlanRequest newPlanRequest(
            Signal signal, ExecutionContext ctx, Side side, Candle entryCandle, StopTarget derived,
            BigDecimal equity, AllocationConfig config, Period period, BigDecimal planRisk) {
        BigDecimal entry = entryCandle.getClose();
        Map<String, Object> payload = signal.getPayload() == null ? Map.of() : signal.getPayload();
        String zonePublicId = text(payload.get("zone_id"), null);
        String zoneTop = text(payload.get("zoneTop"), text(payload.get("zone_top"), null));
        String zoneBottom = text(payload.get("zoneBottom"), text(payload.get("zone_bottom"), null));
        boolean zoneStop = zoneTop != null && zoneBottom != null;
        // 区域计划必须复用信号自身的 ATR：payload.stop 有效时 deriveStopTarget 不会惰性查 ATR，
        // 若计划侧 ATR 为空会退化成 10% 区域高度，导致计划止损与信号止损不一致。
        BigDecimal planAtr = derived.atr() == null ? decimalOf(payload.get("atr")) : derived.atr();
        String tickSize = text(payload.get("tickSize"), text(payload.get("tick_size"), null));
        String stopSource = zoneStop ? "ZONE" : (derived.atr() == null ? "MANUAL" : "ATR");
        return new CalculatePositionPlanRequest(
                ctx.accountPublicId().toString(),
                signal.getInstrumentId(),
                Decimals.money(equity),
                config.leverage(),
                side.name(),
                zoneStop ? "ZONE" : "PRICE",
                Decimals.price(entry),
                Decimals.price(derived.stop()),
                zonePublicId,
                zoneTop,
                zoneBottom,
                planAtr == null ? null : Decimals.price(planAtr),
                tickSize,
                Decimals.price(derived.target()),
                period.name(),
                config.riskTier().name(),
                null,
                null,
                null,
                null,
                null,
                null,
                planRisk.stripTrailingZeros().toPlainString(),
                stopSource);
    }

    /** R35-1 计划构建上下文：基础请求 + 有效单笔最大名义的权益 / 额度快照。 */
    private record PlanBuild(
            CalculatePositionPlanRequest request,
            BigDecimal planRiskPct,
            BigDecimal equity,
            BigDecimal entry,
            BigDecimal stopDistance,
            AllocationConfig config,
            Period period,
            BigDecimal layerCap,
            BigDecimal layerRemaining,
            BigDecimal totalRemaining,
            BigDecimal taskMaxNotional,
            BigDecimal modeMaxNotional,
            BigDecimal orderMaxNotional,
            BigDecimal subscriptionMaxNotional,
            BigDecimal effectiveMaxNotional,
            List<String> capReasons) {
    }

    /** R35-1 收敛事实：收敛前后数量 / 名义 / 风险占比，写入 computed.convergence 与执行说明。 */
    private record ConvergenceInfo(
            BigDecimal beforeQty,
            BigDecimal afterQty,
            BigDecimal beforeNotional,
            BigDecimal afterNotional,
            BigDecimal beforeRiskPct,
            BigDecimal afterRiskPct,
            PlanBuild build) {

        Map<String, Object> toMap() {
            Map<String, Object> map = new LinkedHashMap<>();
            map.put("converged", true);
            map.put("reason", String.join("+", build.capReasons()));
            map.put("reasons", build.capReasons());
            map.put("layer", build.period().layer().name());
            map.put("layerCap", Decimals.money(build.layerCap()));
            map.put("layerRemaining", Decimals.money(build.layerRemaining()));
            map.put("totalRemaining", Decimals.money(build.totalRemaining()));
            map.put("effectiveMaxNotional", Decimals.money(build.effectiveMaxNotional()));
            if (build.taskMaxNotional() != null) {
                map.put("tradeMaxNotionalPerOrder", Decimals.money(build.taskMaxNotional()));
            }
            if (build.modeMaxNotional() != null) {
                map.put("executionModeMaxNotionalPerOrder", Decimals.money(build.modeMaxNotional()));
            }
            if (build.orderMaxNotional() != null) {
                map.put("effectiveMaxNotionalPerOrder", Decimals.money(build.orderMaxNotional()));
            }
            if (build.subscriptionMaxNotional() != null) {
                map.put("subscriptionMaxNotional", Decimals.money(build.subscriptionMaxNotional()));
            }
            map.put("beforeQty", Decimals.qty(beforeQty));
            map.put("afterQty", Decimals.qty(afterQty));
            map.put("beforeNotional", Decimals.money(beforeNotional));
            map.put("afterNotional", Decimals.money(afterNotional));
            map.put("beforeRiskPct", Decimals.pct(beforeRiskPct));
            map.put("afterRiskPct", Decimals.pct(afterRiskPct));
            return map;
        }

        String note() {
            return "计划阶段按有效单笔名义上限收敛：层级 " + build.period().layer().name()
                    + " 剩余额度 " + money2(build.layerRemaining())
                    + "，有效单笔上限 " + money2(build.effectiveMaxNotional())
                    + "（" + String.join("+", build.capReasons()) + "）；收敛前名义 "
                    + money2(beforeNotional) + "（数量 " + Decimals.qtyText(beforeQty)
                    + "，风险 " + Decimals.pct(beforeRiskPct) + "%）→ 收敛后名义 "
                    + money2(afterNotional) + "（数量 " + Decimals.qtyText(afterQty)
                    + "，风险 " + Decimals.pct(afterRiskPct) + "%）";
        }
    }

    /**
     * R35-1 收敛后仍不满足最小量 / 最小名义或触发非额度类阻断检查时的可操作拒绝原因；
     * 返回 null = 收敛后的计划可通过。拒绝原因写明额度上限、收敛前后名义、失败检查与可行调整。
     */
    private static String convergenceRejection(ConvergenceInfo info, Calculation after) {
        BigDecimal qty = after.result().qty();
        boolean zero = qty == null || qty.signum() <= 0
                || after.result().notional() == null || after.result().notional().signum() <= 0;
        // R36-1：#3 显式后置校验——收敛后名义必须 ≤ 有效单笔上限，边缘取整也不得留下超限计划。
        boolean overLimit = after.result().notional() != null
                && info.build().effectiveMaxNotional() != null
                && after.result().notional().compareTo(info.build().effectiveMaxNotional()) > 0;
        if (!zero && !overLimit && after.verdict().allowed()) {
            return null;
        }
        List<String> failures = new ArrayList<>();
        if (zero) {
            failures.add("QTY_ZERO 收敛后数量为 0");
        }
        if (overLimit) {
            failures.add("LIMIT_NOT_MET 收敛后名义 " + money2(after.result().notional())
                    + " 仍超过有效单笔上限 " + money2(info.build().effectiveMaxNotional()));
        }
        if (!after.verdict().allowed()) {
            after.verdict().checks().stream()
                    .filter(check -> !check.pass() && check.blocking())
                    .limit(2)
                    .forEach(check -> failures.add(check.code() + " " + check.detail()));
        }
        PlanBuild build = info.build();
        return String.join("+", build.capReasons()) + ": 有效单笔名义上限 "
                + money2(build.effectiveMaxNotional())
                + "（层级 " + build.period().layer().name() + " 剩余额度 "
                + money2(build.layerRemaining()) + "）；收敛前名义 "
                + money2(info.beforeNotional()) + " → 收敛后名义 "
                + money2(info.afterNotional()) + "（数量 " + Decimals.qtyText(info.afterQty()) + "）"
                + (failures.isEmpty() ? "" : "；" + String.join("；", failures))
                + "；建议降低交易 riskPct 或让策略携带更宽止损";
    }

    // —— 派发（计划事务提交后） ——

    /**
     * 按执行模式派发：MANUAL → 信号计划记影子（计划停 DRAFT；手动计划无信号可关联，不动）；
     * POSITION 档 → 在调用 autoExecute 之前直接判断（避免消耗 autoExecute 内部的连续被拒计数），
     * 信号计划记影子、手动计划写 execution_note；AUTO / AUTO_LIMITED → 先落 auto_attempted_at
     * （独立事务提交），再独立事务调用 autoExecute——每个计划只尝试一次；被拒时把原因写上计划的
     * execution_note（A8，计划保持 DRAFT 可人工处理），信号计划另记 AUTO_REJECTED 影子。
     */
    private void dispatch(CreatedPlan created) {
        PositionPlan plan = planRepository.findById(created.planId()).orElse(null);
        if (plan == null || plan.statusEnum() != PositionPlan.Status.DRAFT) {
            return;
        }
        // B22：反向信号计划已标记 auto_attempted_at，必须人工确认，不再自动派发。
        if (plan.getAutoAttemptedAt() != null) {
            return;
        }
        // 需求 §4.3：账户冻结 = 停止该账户的一切新开仓与自动交易——放在解析执行模式
        // 之前，不自动执行；计划保持 DRAFT 留人工处理，信号计划另记 MANUAL 影子
        Account account = accountRepository.findById(created.accountId()).orElse(null);
        if (account != null && Account.STATUS_FROZEN.equals(account.getStatus())) {
            markExecutionNote(created.planId(), "账户已冻结，未自动执行");
            saveShadowForPlan(plan, ShadowOrder.Reason.MANUAL, "账户已冻结，未自动执行");
            return;
        }
        // 交易守卫（V51 / R12-1）：计划带交易归因，或计划没有归因但订阅此后已导入交易（冻结前生成的存量信号计划，
        // 按订阅认领同用户同账户的当前交易）时，交易不存在、未开启或已暂停都不自动执行；
        // 计划保持 DRAFT 留人工处理，信号计划另记 MANUAL 影子（影子归到认领到的交易）
        Optional<com.tradepulse.trade.domain.TradeTask> currentTask = openingGuard.currentTradeTask(plan);
        boolean attributed = plan.getTradeTaskId() != null || currentTask.isPresent();
        if (attributed && (currentTask.isEmpty() || !currentTask.get().isEnabled()
                || currentTask.get().getSuspendedReason() != null)) {
            markExecutionNote(created.planId(), "交易未开启或已暂停，未自动执行");
            saveShadowForPlan(plan, ShadowOrder.Reason.MANUAL, "交易未开启或已暂停，未自动执行",
                    currentTask.map(com.tradepulse.trade.domain.TradeTask::getId).orElse(null));
            return;
        }
        var mode = executionModeService.resolve(
                created.accountId(), created.strategyId(), created.instrumentId());
        switch (mode.modeEnum()) {
            case MANUAL -> saveShadowForPlan(plan, ShadowOrder.Reason.MANUAL, null);
            case AUTO, AUTO_LIMITED -> {
                if (!allowsAuto(text(jsonMap(plan.getInput()).get("period"), "INTRADAY"))) {
                    if (plan.getSignalId() != null) {
                        saveShadowForPlan(plan, ShadowOrder.Reason.POSITION_PERIOD, null);
                    } else {
                        markExecutionNote(created.planId(), "长线档计划不自动执行，请人工确认");
                    }
                    return;
                }
                markAutoAttempted(plan);
                try {
                    planService.autoExecute(created.userId(), created.planPublicId());
                } catch (RuntimeException ex) {
                    log.info("计划 {} 自动执行被拒：{}", created.planPublicId(), ex.getMessage());
                    markExecutionNote(created.planId(), "自动执行被拒：" + abbreviate(ex.getMessage(), 200));
                    saveShadowForPlan(plan, ShadowOrder.Reason.AUTO_REJECTED, abbreviate(ex.getMessage(), 255));
                    // 让用户能在提醒中心看到「为什么没下单」（告警失败不影响计划状态）。
                    try {
                        Map<String, Object> alertPayload = new java.util.LinkedHashMap<>();
                        alertPayload.put("planPublicId", created.planPublicId());
                        if (plan.getTradeTaskId() != null) {
                            alertPayload.put("tradeTaskId", plan.getTradeTaskId());
                        }
                        alertEventService.publish(
                                created.userId(),
                                "ORDER_REJECTED",
                                AlertLevel.WARN,
                                "自动执行被拒",
                                "计划 " + created.planPublicId() + "：" + abbreviate(ex.getMessage(), 200),
                                jsonMapper.writeValueAsString(alertPayload),
                                "plan:" + created.planPublicId());
                    } catch (RuntimeException alertEx) {
                        log.warn("计划 {} 的拒绝告警发布失败：{}", created.planPublicId(), alertEx.getMessage());
                    }
                }
            }
        }
    }

    /** 独立事务把说明写上计划的 execution_note（拒绝原因 / 长线档提示；计划保持 DRAFT）。 */
    private void markExecutionNote(Long planId, String note) {
        transactionTemplate.executeWithoutResult(status -> {
            PositionPlan fresh = planRepository.findById(planId).orElse(null);
            if (fresh != null) {
                fresh.setExecutionNote(note);
                fresh.touch();
                planRepository.save(fresh);
            }
        });
    }

    /** 把 auto_attempted_at 置为当前时间并单独提交（先于 autoExecute，保证只尝试一次）。 */
    private void markAutoAttempted(PositionPlan plan) {
        transactionTemplate.executeWithoutResult(status -> {
            PositionPlan fresh = planRepository.findById(plan.getId()).orElse(null);
            if (fresh != null) {
                fresh.setAutoAttemptedAt(Instant.now());
                fresh.touch();
                planRepository.save(fresh);
            }
        });
    }

    /**
     * 补派发（D6「定时扫描 AUTO / AUTO_LIMITED 账户计划并执行」）：扫描<b>全部来源</b>的
     * DRAFT 且未尝试过自动执行的计划，每轮重判执行模式：
     * <ul>
     *   <li>只看最近 max-age 内创建的计划——上线时库里已有的历史 DRAFT 计划一律不动（安全线）；</li>
     *   <li>已记过影子的信号计划（MANUAL / LIVE / 被拒等）不再重复派发；</li>
     *   <li>MANUAL 模式不动作（等人工审批；手动计划无信号，不记影子）；</li>
     *   <li>AUTO / AUTO_LIMITED 与信号计划同规则，只尝试一次。</li>
     * </ul>
     */
    private void dispatchPendingPlans(Instant now) {
        // 年龄过滤下沉到查询：最近 max-age 内创建的 DRAFT 计划，翻页结果集有界（历史行不占页）
        List<PositionPlan> pending = planRepository
                .findByStatusAndAutoAttemptedAtIsNullAndCreatedAtAfterOrderByIdAsc(
                        PositionPlan.Status.DRAFT.name(), now.minusSeconds(maxAgeSeconds),
                        PageRequest.of(0, SWEEP_BATCH));
        for (PositionPlan plan : pending) {
            if (plan.getSignalId() != null
                    && shadowOrderRepository.findBySignalId(plan.getSignalId()).isPresent()) {
                continue;
            }
            try {
                dispatch(new CreatedPlan(
                        plan.getId(), plan.getPublicId().toString(), plan.getUserId(),
                        plan.getAccountId(), plan.getStrategyId(), plan.getInstrumentId(),
                        plan.getSignalId()));
            } catch (RuntimeException ex) {
                log.warn("计划 {} 补派发失败：{}", plan.getPublicId(), ex.getMessage());
            }
        }
    }

    /** 信号计划 DRAFT TTL：超过保留时长未确认 → EXPIRED（手动计划不受影响）。 */
    private void expireStaleSignalDrafts(Instant now) {
        Instant cutoff = now.minusSeconds(ttlMinutes * 60);
        List<PositionPlan> stale = planRepository.findByOriginAndStatusAndCreatedAtBefore(
                PositionPlan.Origin.SIGNAL.name(), PositionPlan.Status.DRAFT.name(),
                cutoff, PageRequest.of(0, SWEEP_BATCH));
        if (stale.isEmpty()) {
            return;
        }
        transactionTemplate.executeWithoutResult(status -> {
            for (PositionPlan plan : stale) {
                plan.setExecutionNote("信号计划超时未确认，已自动过期");
                plan.moveTo(PositionPlan.Status.EXPIRED);
                planRepository.save(plan);
            }
        });
        log.info("信号计划 TTL 过期：{} 个 DRAFT 计划已置为 EXPIRED", stale.size());
    }

    // —— 影子订单（替换与结算） ——

    /** 影子替换 + 结算：受 shadow-settle-interval-millis 节流（0 = 每轮都跑；单实例内存时间戳）。 */
    private void settleAndReplaceShadowOrders() {
        long nowMillis = System.currentTimeMillis();
        if (shadowSettleIntervalMillis > 0
                && nowMillis - lastSettleAtMillis < shadowSettleIntervalMillis) {
            return;
        }
        lastSettleAtMillis = nowMillis;
        List<ShadowOrder> open = shadowOrderRepository.findByStatus(ShadowOrder.Status.OPEN.name());
        for (ShadowOrder shadow : open) {
            try {
                transactionTemplate.executeWithoutResult(status -> settleOrReplace(shadow.getId()));
            } catch (RuntimeException ex) {
                log.warn("影子订单 {} 结算失败：{}", shadow.getPublicId(), ex.getMessage());
            }
        }
    }

    /**
     * 单条影子（独立事务）：关联计划已执行 → REPLACED（真实仓位取代假设仓位，不计盈亏）；
     * 计划未执行（DRAFT / EXPIRED / REJECTED）或无计划 → 一律按入场后 K 线继续结算假设仓位。
     */
    private void settleOrReplace(Long shadowId) {
        ShadowOrder shadow = shadowOrderRepository.findById(shadowId).orElse(null);
        if (shadow == null || shadow.statusEnum() != ShadowOrder.Status.OPEN) {
            return;
        }
        if (shadow.getPlanId() != null && planRepository.findById(shadow.getPlanId())
                .map(plan -> plan.statusEnum() == PositionPlan.Status.EXECUTED)
                .orElse(false)) {
            shadow.setStatus(ShadowOrder.Status.REPLACED.name());
            shadow.setCloseReason(ShadowOrder.CloseReason.PLAN_EXECUTED.name());
            shadow.setClosedAt(Instant.now());
            shadowOrderRepository.save(shadow);
            return;
        }
        Signal signal = signalRepository.findById(shadow.getSignalId()).orElse(null);
        if (signal == null) {
            return;
        }
        List<Candle> bars = candleRepository
                .findByInstrumentIdAndBarIntervalAndOpenTimeAfterOrderByOpenTimeAsc(
                        shadow.getInstrumentId(), shadow.getBarInterval(), signal.getBarTime(),
                        PageRequest.of(0, Math.max(shadowMaxBars, 1)));
        Side side = shadow.sideEnum();
        int held = 0;
        for (Candle bar : bars) {
            ShadowSettlement.Outcome outcome = ShadowSettlement.applyBar(
                    side, shadow.getEntryPrice(), shadow.getStopPrice(), shadow.getTargetPrice(),
                    shadow.getQuantity(), held, shadowMaxBars,
                    new ShadowSettlement.Bar(bar.getHigh(), bar.getLow(), bar.getClose()));
            if (outcome == null) {
                held++;
                continue;
            }
            shadow.setStatus(ShadowOrder.Status.CLOSED.name());
            shadow.setCloseReason(outcome.closeReason());
            shadow.setClosePrice(outcome.closePrice());
            shadow.setPnl(outcome.pnl());
            shadow.setReturnPct(outcome.returnPct());
            // 结算时点取触发 K 线的开盘时间（近似该根内成交；K 线无收盘时刻字段）
            shadow.setClosedAt(bar.getOpenTime());
            shadowOrderRepository.save(shadow);
            return;
        }
    }

    /** 计划上下文的影子：数量 / 名义取自计划 computed，价格取自计划 input；同一信号只记一条。 */
    private void saveShadowForPlan(PositionPlan plan, ShadowOrder.Reason reason, String detail) {
        saveShadowForPlan(plan, reason, detail, plan.getTradeTaskId());
    }

    /** 同上；tradeTaskId 指定这条影子归到哪笔交易（计划没有归因但已按订阅认领到交易时传入）。 */
    private void saveShadowForPlan(PositionPlan plan, ShadowOrder.Reason reason, String detail, Long tradeTaskId) {
        if (plan.getSignalId() == null
                || shadowOrderRepository.findBySignalId(plan.getSignalId()).isPresent()) {
            return;
        }
        String barInterval = signalRepository.findById(plan.getSignalId())
                .map(Signal::getBarInterval)
                .orElse(null);
        if (barInterval == null || barInterval.isBlank()) {
            log.warn("信号计划 {} 缺少信号周期，无法记录影子订单", plan.getPublicId());
            return;
        }
        Map<?, ?> input = jsonMap(plan.getInput());
        Map<?, ?> computed = jsonMap(plan.getComputed());
        Side side = "SHORT".equalsIgnoreCase(text(input.get("side"), "LONG")) ? Side.SHORT : Side.LONG;
        ShadowOrder shadow = ShadowOrder.open(
                plan.getUserId(), plan.getAccountId(), plan.getStrategyId(), plan.getBookId(),
                plan.getSignalId(), plan.getId(), plan.getInstrumentId(), barInterval,
                text(input.get("period"), Period.INTRADAY.name()),
                side,
                decimalOf(input.get("entry")),
                decimalOf(input.get("stop")),
                decimalOf(input.get("target")),
                decimalOf(computed.get("qty")),
                decimalOf(computed.get("notional")),
                reason,
                detail);
        shadow.setTradeTaskId(tradeTaskId);
        shadowOrderRepository.save(shadow);
    }

    // —— 工具 ——

    /** barInterval → 周期档；与前端 apps/web/src/features/markets/positionZone.ts 的
     * periodForInterval 保持一致（1m/5m/15m → SCALP；30m/1h → INTRADAY；4h/1d → SWING；其余 POSITION）。 */
    static Period periodForInterval(String barInterval) {
        return switch (barInterval == null ? "" : barInterval) {
            case "1m", "5m", "15m" -> Period.SCALP;
            case "30m", "1h" -> Period.INTRADAY;
            case "4h", "1d" -> Period.SWING;
            default -> Period.POSITION;
        };
    }

    /** 入场那根 K 线（按 open_time 精确匹配；多 venue 时任取一行——影子为统计口径）。 */
    private Candle candleAt(String instrumentId, String barInterval, Instant barTime) {
        List<Candle> candles = candleRepository
                .findByInstrumentIdAndBarIntervalAndOpenTimeBetweenOrderByOpenTimeAsc(
                        instrumentId, barInterval, barTime, barTime);
        return candles.isEmpty() ? null : candles.get(0);
    }

    /**
     * bar 收盘时点 = 信号 bar 的 open_time + 周期时长（与图表一致：1M 用 plusMonths、1y 用 plusYears，
     * 其余周期固定时长，统一走 {@link ChartBarClock#closeTime}）。
     * 新鲜度 / 交易生效时间都按这个时刻判定——runner 补算历史行情时写库时间永远是「刚刚」，
     * 用 createdAt 判会让陈旧 K 线通过。周期未知或 bar_time 为空时回退 createdAt（旧行为）。
     */
    static Instant barClosedAt(Signal signal) {
        Instant created = signal.getCreatedAt();
        Instant barTime = signal.getBarTime();
        if (barTime == null) {
            return created;
        }
        try {
            // null 周期归一成空串：closeTime 对未知周期抛 IllegalArgumentException，由下面统一回退
            String interval = signal.getBarInterval() == null ? "" : signal.getBarInterval();
            return ChartBarClock.closeTime(barTime, interval);
        } catch (IllegalArgumentException unsupported) {
            return created;
        }
    }

    /** 截至信号 K 线（含）往前 ATR_WINDOW 根的 ATR(14)（窗口内最后 ATR_LENGTH 根真实波幅均值）。 */
    private BigDecimal atrAt(String instrumentId, String barInterval, Instant barTime) {
        List<Candle> bars = candleRepository
                .findByInstrumentIdAndBarIntervalAndOpenTimeBeforeOrderByOpenTimeDesc(
                        instrumentId, barInterval, barTime.plusMillis(1), PageRequest.of(0, ATR_WINDOW));
        if (bars.size() < ATR_MIN_BARS) {
            return null;
        }
        Collections.reverse(bars);
        BigDecimal sum = BigDecimal.ZERO;
        int count = 0;
        for (int i = bars.size() - ATR_LENGTH + 1; i < bars.size(); i++) {
            Candle bar = bars.get(i);
            Candle prev = bars.get(i - 1);
            BigDecimal tr = bar.getHigh().subtract(bar.getLow())
                    .max(bar.getHigh().subtract(prev.getClose()).abs())
                    .max(bar.getLow().subtract(prev.getClose()).abs());
            sum = sum.add(tr);
            count++;
        }
        return count == 0 ? null : sum.divide(BigDecimal.valueOf(count), 8, RoundingMode.HALF_UP);
    }

    /** 区间沿止损：LONG 取下沿、SHORT 取上沿（须在亏损一侧）。 */
    private static BigDecimal zoneStop(BigDecimal zoneTop, BigDecimal zoneBottom, Side side, BigDecimal entry) {
        if (zoneTop == null || zoneBottom == null) {
            return null;
        }
        BigDecimal candidate = side == Side.LONG ? zoneBottom : zoneTop;
        return onLossSide(side, entry, candidate) ? candidate : null;
    }

    private static boolean onLossSide(Side side, BigDecimal entry, BigDecimal stop) {
        return side == Side.LONG ? stop.compareTo(entry) < 0 : stop.compareTo(entry) > 0;
    }

    private static boolean onProfitSide(Side side, BigDecimal entry, BigDecimal target) {
        return side == Side.LONG ? target.compareTo(entry) > 0 : target.compareTo(entry) < 0;
    }

    private static boolean allowsAuto(String period) {
        try {
            return Period.valueOf(period).allowsAuto();
        } catch (IllegalArgumentException ex) {
            return false;
        }
    }

    private static Side parseSide(String raw) {
        if ("BUY".equalsIgnoreCase(raw)) {
            return Side.LONG;
        }
        if ("SELL".equalsIgnoreCase(raw)) {
            return Side.SHORT;
        }
        return null;
    }

    private Map<?, ?> jsonMap(String json) {
        try {
            return jsonMapper.readValue(json, Map.class);
        } catch (RuntimeException ex) {
            return Map.of();
        }
    }

    /** 说明文案里的金额固定 2 位小数（如 240.00），避免 Decimals.money 去尾零后变成 240.0。 */
    private static String money2(BigDecimal value) {
        return value == null ? null : value.setScale(2, RoundingMode.HALF_UP).toPlainString();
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

    private static String text(Object raw, String fallback) {
        return raw == null || String.valueOf(raw).isBlank() ? fallback : String.valueOf(raw).trim();
    }

    private static UUID parseUuid(String raw) {
        if (raw == null) {
            return null;
        }
        try {
            return UUID.fromString(raw);
        } catch (IllegalArgumentException ex) {
            return null;
        }
    }

    /** 压平空白并截断到 maxChars（影子 reason_detail 255 / 计划 execution_note 200）。 */
    /** 拒单原因 → 低基数指标标签（只取冒号前的结构码）。 */
    private static String reasonCode(String reason) {
        if (reason == null || reason.isBlank()) {
            return "UNKNOWN";
        }
        int colon = reason.indexOf(':');
        String code = colon > 0 ? reason.substring(0, colon) : reason;
        return code.length() > 64 ? code.substring(0, 64) : code;
    }

    private static String abbreviate(String raw, int maxChars) {
        if (raw == null) {
            return null;
        }
        String flat = raw.replaceAll("\\s+", " ").trim();
        return flat.length() <= maxChars ? flat : flat.substring(0, maxChars);
    }
}
