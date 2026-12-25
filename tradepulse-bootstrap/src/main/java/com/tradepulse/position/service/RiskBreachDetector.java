package com.tradepulse.position.service;

import java.math.BigDecimal;
import java.time.Duration;
import java.time.Instant;
import java.time.ZoneOffset;
import java.time.format.DateTimeFormatter;
import java.util.ArrayList;
import java.util.List;

import org.springframework.beans.factory.annotation.Value;
import org.springframework.stereotype.Service;

import com.tradepulse.alert.domain.AlertLevel;
import com.tradepulse.alert.service.AlertEventService;
import com.tradepulse.paper.domain.Account;
import com.tradepulse.paper.repo.OrderRepository;
import com.tradepulse.position.domain.CheckResult;
import com.tradepulse.position.domain.ClosedTradeCalculator;
import com.tradepulse.position.domain.Decimals;
import com.tradepulse.position.domain.RiskLimits;
import com.tradepulse.position.domain.RiskState;
import com.tradepulse.position.domain.RiskTier;

import lombok.extern.slf4j.Slf4j;

/**
 * 三项账户级限额的违规检测与自动触发（需求：日亏损 → 熔断；最大回撤 → 熔断 + 只允许平仓；
 * 连亏 → 强制冷静期）。评估入口与后续的定时监控共用这里的唯一逻辑。
 *
 * <p>动作语义：
 * <ul>
 *   <li>日亏损 / 回撤：<b>严格超过</b>上限（等于不触发）→
 *   {@link RiskStateService#trigger(Long, String, boolean)}（不发事件），统一发
 *   {@code DRAWDOWN_ALERT}（CRITICAL，eventKey 按账户 + 检查码 + UTC 小时桶）；</li>
 *   <li>连亏：笔数 ≥ 上限，且最近一笔亏损 + 冷静时长晚于当前时间、当前冷静期没覆盖到那么晚
 *   → {@link RiskStateService#cooldown}。冷静期从最近一笔亏损起算而不是当前时间：
 *   若那笔亏损发生在几小时前、冷静期实际已过，就不再补罚。</li>
 * </ul>
 *
 * <p>状态写入经 {@link RiskStateService} 的独立事务落库，评估被拒回滚也不影响风控动作。
 */
@Service
@Slf4j
public class RiskBreachDetector {

    public static final String DAILY_LOSS_LIMIT = "DAILY_LOSS_LIMIT";
    public static final String DRAWDOWN_LIMIT = "DRAWDOWN_LIMIT";
    public static final String CONSECUTIVE_LOSSES = "CONSECUTIVE_LOSSES";
    public static final String DRAWDOWN_ALERT = "DRAWDOWN_ALERT";

    private static final DateTimeFormatter HOUR_FORMAT =
            DateTimeFormatter.ofPattern("yyyyMMddHH").withZone(ZoneOffset.UTC);

    private final OrderRepository orderRepository;
    private final RiskStateService stateService;
    private final AlertEventService alertEventService;
    private final long cooldownMinutes;

    public RiskBreachDetector(
            OrderRepository orderRepository,
            RiskStateService stateService,
            AlertEventService alertEventService,
            @Value("${tradepulse.risk.cooldown-minutes:240}") long cooldownMinutes) {
        this.orderRepository = orderRepository;
        this.stateService = stateService;
        this.alertEventService = alertEventService;
        this.cooldownMinutes = cooldownMinutes;
    }

    /** 连亏强制冷静时长：{@code tradepulse.risk.cooldown-minutes}，默认 240 分钟。 */
    public Duration cooldownDuration() {
        return Duration.ofMinutes(cooldownMinutes);
    }

    /**
     * 计算三项指标、执行自动触发并返回三条 blocking 检查结果。
     *
     * @param account     账户
     * @param equity      当前权益（正数，入口已保证）
     * @param tier        生效风险等级（取对应档位上限与文案）
     * @param limits      生效限额
     * @param observation 权益跟踪结果（当日基线、峰值）
     * @param state       当前风控状态（连亏起点、冷静期）
     */
    public List<CheckResult> detect(
            Account account,
            BigDecimal equity,
            RiskTier tier,
            RiskLimits limits,
            AccountRiskTracker.Observation observation,
            RiskState state) {
        Instant now = Instant.now();
        List<CheckResult> checks = new ArrayList<>();

        // —— 日亏损 ——
        BigDecimal dailyLimit = limits.value(RiskLimits.DAILY_LOSS_PCT, tier);
        BigDecimal dayStart = observation == null ? null : observation.dayStartEquity();
        BigDecimal dailyLossPct = percentDrop(dayStart, equity);
        checks.add(dailyLossCheck(account, dailyLossPct, dailyLimit, tier));

        // —— 最大回撤 ——
        BigDecimal drawdownLimit = limits.value(RiskLimits.MAX_DRAWDOWN_PCT, tier);
        BigDecimal peak = observation == null ? null : observation.peakEquity();
        BigDecimal drawdownPct = percentDrop(peak, equity);
        checks.add(drawdownCheck(account, drawdownPct, drawdownLimit, tier));

        // —— 连亏 ——
        BigDecimal streakLimitRaw = limits.value(RiskLimits.MAX_CONSECUTIVE_LOSSES, tier);
        int streakLimit = streakLimitRaw == null ? -1 : streakLimitRaw.intValue();
        Streak streak = consecutiveLosses(account.getId(), state == null ? null : state.getStreakResetAt());
        checks.add(streakCheck(account, state, streak, streakLimit, tier, now));

        return List.copyOf(checks);
    }

    private CheckResult dailyLossCheck(
            Account account, BigDecimal lossPct, BigDecimal limit, RiskTier tier) {
        if (limit == null) {
            return CheckResult.ok(DAILY_LOSS_LIMIT, "未配置日亏损上限，跳过校验");
        }
        boolean breached = lossPct.compareTo(limit) > 0;
        if (!breached) {
            return CheckResult.ok(DAILY_LOSS_LIMIT,
                    "当日亏损 " + Decimals.pct(lossPct) + "% ≤ 上限 " + Decimals.pct(limit) + "%（" + tier.labelZh() + "）");
        }
        String reason = "日亏损 " + Decimals.pct(lossPct) + "% 超过上限 "
                + Decimals.pct(limit) + "%（" + tier.labelZh() + "）";
        RiskStateService.TriggerOutcome outcome = stateService.trigger(account.getId(), reason, false);
        // 只在本次调用使熔断「从无到有」时告警：熔断已存在时超限持续，不再重复发送
        if (outcome.fresh()) {
            publishDrawdownAlert(account, DAILY_LOSS_LIMIT, "日亏损超限",
                    reason + "；已触发熔断，只允许减仓（需人工 RESET）");
        }
        log.warn("账户 {} 触发日亏损熔断：{}", account.getId(), reason);
        return CheckResult.fail(DAILY_LOSS_LIMIT, true, reason + "，已触发熔断");
    }

    private CheckResult drawdownCheck(
            Account account, BigDecimal drawdownPct, BigDecimal limit, RiskTier tier) {
        if (limit == null) {
            return CheckResult.ok(DRAWDOWN_LIMIT, "未配置最大回撤上限，跳过校验");
        }
        boolean breached = drawdownPct.compareTo(limit) > 0;
        if (!breached) {
            return CheckResult.ok(DRAWDOWN_LIMIT,
                    "自权益峰值回撤 " + Decimals.pct(drawdownPct) + "% ≤ 上限 "
                            + Decimals.pct(limit) + "%（" + tier.labelZh() + "）");
        }
        String reason = "自权益峰值回撤 " + Decimals.pct(drawdownPct) + "% 超过上限 "
                + Decimals.pct(limit) + "%（" + tier.labelZh() + "）";
        RiskStateService.TriggerOutcome outcome = stateService.trigger(account.getId(), reason, false);
        // 只在首次触发（人工 RESET 之前的第一次）时告警，避免超限持续期间反复重发
        if (outcome.fresh()) {
            publishDrawdownAlert(account, DRAWDOWN_LIMIT, "最大回撤超限",
                    reason + "；已触发熔断（只允许平仓，需人工 RESET）");
        }
        log.warn("账户 {} 触发回撤熔断：{}", account.getId(), reason);
        return CheckResult.fail(DRAWDOWN_LIMIT, true, reason + "，已触发熔断（只允许平仓）");
    }

    /**
     * 日亏损 / 回撤告警统一为 {@code DRAWDOWN_ALERT}（CRITICAL）：
     * eventKey {@code drawdown:{accountId}:{检查码}:{yyyyMMddHH}}（UTC 小时桶），
     * 由 {@link RiskStateService.TriggerOutcome#fresh()} 保证只在熔断首次触发时发送。
     * 发送失败只记日志，不影响熔断动作与检测流程。
     */
    private void publishDrawdownAlert(Account account, String code, String title, String body) {
        try {
            String hour = HOUR_FORMAT.format(Instant.now());
            alertEventService.publish(
                    account.getUserId(),
                    DRAWDOWN_ALERT,
                    AlertLevel.CRITICAL,
                    title,
                    body,
                    "{\"accountId\":" + account.getId() + "}",
                    "drawdown:" + account.getId() + ":" + code + ":" + hour);
        } catch (RuntimeException ex) {
            log.warn("账户 {} 风控限额告警发送失败：{}", account.getId(), ex.getMessage());
        }
    }

    private CheckResult streakCheck(
            Account account, RiskState state, Streak streak, int limit, RiskTier tier, Instant now) {
        if (limit <= 0) {
            return CheckResult.ok(CONSECUTIVE_LOSSES, "未配置连亏上限，跳过校验");
        }
        if (streak.count() < limit) {
            return CheckResult.ok(CONSECUTIVE_LOSSES,
                    "连亏 " + streak.count() + " 笔，上限 " + limit + " 笔（" + tier.labelZh() + "）");
        }
        Instant cooldownEnd = streak.lastLossAt().plus(cooldownDuration());
        String reached = "连亏 " + streak.count() + " 笔，达到上限 " + limit + " 笔（" + tier.labelZh() + "）";
        Instant current = state == null ? null : state.getCooldownUntil();
        if (!now.isBefore(cooldownEnd)) {
            // 最近一笔亏损的冷静期实际已过：不再补罚，由后续亏损重新起算
            return CheckResult.ok(CONSECUTIVE_LOSSES,
                    reached + "；冷静期已于 " + cooldownEnd + " 结束");
        }
        if (current != null && !current.isBefore(cooldownEnd)) {
            // 同一笔亏损已触发过冷静期且覆盖到位：本单由 COOLDOWN 检查拦截，这里放行但带出连亏笔数
            return CheckResult.ok(CONSECUTIVE_LOSSES,
                    reached + "；冷静期至 " + current + "，开新仓由冷静期拦截");
        }
        String reason = reached + "，强制冷静期至 " + cooldownEnd;
        stateService.cooldown(account.getId(), cooldownEnd, reason);
        log.warn("账户 {} 触发连亏冷静期：{}", account.getId(), reason);
        return CheckResult.fail(CONSECUTIVE_LOSSES, true, reached + "，已触发冷静期至 " + cooldownEnd);
    }

    /** 连亏统计：只统计 {@code streakResetAt} 之后的平仓，从最新往前数连续 {@code pnl < 0} 的条数；0 盈亏打断。 */
    private Streak consecutiveLosses(Long accountId, Instant streakResetAt) {
        List<ClosedTradeCalculator.ClosedTrade> trades = ClosedTradeCalculator.calculate(
                orderRepository.findByAccountIdAndStatusOrderByIdAsc(accountId, "FILLED"));
        int count = 0;
        Instant lastLossAt = null;
        for (int i = trades.size() - 1; i >= 0; i--) {
            ClosedTradeCalculator.ClosedTrade trade = trades.get(i);
            if (streakResetAt != null && !trade.closedAt().isAfter(streakResetAt)) {
                break;
            }
            if (trade.pnl().signum() >= 0) {
                break;
            }
            count++;
            lastLossAt = trade.closedAt();
        }
        return new Streak(count, lastLossAt);
    }

    /** 连亏笔数与最近一笔亏损的时间（lastLossAt 为 null 表示当前没有连亏）。 */
    private record Streak(int count, Instant lastLossAt) {
    }

    /** 亏损占比：max(0, (基线 − 当前) / 基线 × 100)；基线缺失或非正时按 0 处理（不触发）。 */
    private static BigDecimal percentDrop(BigDecimal baseline, BigDecimal current) {
        if (baseline == null || baseline.signum() <= 0) {
            return BigDecimal.ZERO;
        }
        BigDecimal drop = baseline.subtract(current)
                .divide(baseline, Decimals.MC)
                .multiply(Decimals.HUNDRED);
        return drop.signum() > 0 ? drop : BigDecimal.ZERO;
    }
}
