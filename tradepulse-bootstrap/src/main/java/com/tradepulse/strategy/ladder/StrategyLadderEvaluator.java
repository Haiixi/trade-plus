package com.tradepulse.strategy.ladder;

import java.math.BigDecimal;
import java.math.MathContext;
import java.time.Instant;
import java.time.ZoneOffset;
import java.time.format.DateTimeFormatter;
import java.util.ArrayList;
import java.util.List;

import org.springframework.beans.factory.annotation.Value;
import org.springframework.scheduling.annotation.Scheduled;
import org.springframework.stereotype.Service;
import org.springframework.transaction.support.TransactionTemplate;

import com.tradepulse.alert.domain.AlertLevel;
import com.tradepulse.alert.service.AlertEventService;
import com.tradepulse.strategy.domain.Strategy;
import com.tradepulse.strategy.repo.StrategyRepository;

import lombok.RequiredArgsConstructor;
import lombok.extern.slf4j.Slf4j;

/**
 * 阶梯定时晋级 / 降级（需求 §6.2）：对每个 L1–L3 的策略逐个处理——
 * 单策略一个事务、单独 try / catch，一个出错不影响其它；先判降级（任一触发即降一档），
 * 未触发降级再判晋级（全部满足才升）。
 *
 * <p>告警在状态事务提交之后发送：迁移事务只写状态行与事件行并返回「待发告警」描述，
 * {@code AlertEventService.publish}（@Transactional REQUIRED）若放在事务内，落库失败会把
 * 外层事务标记 rollback-only，导致迁移本身丢失——因此发布统一放在事务提交后，失败只记日志。
 * 状态迁移只在迁移发生时发一次告警，不对持续存在的条件反复发。
 *
 * <p>晋升条件⑤（滑点 / 手续费占毛利比例 &lt; 30%）当前无滑点与手续费数据来源，不执行；
 * 滑点降级（&gt; 0.3%）同理。
 */
@Service
@RequiredArgsConstructor
@Slf4j
public class StrategyLadderEvaluator {

    private static final DateTimeFormatter EVENT_KEY_MINUTE =
            DateTimeFormatter.ofPattern("yyyyMMdd'T'HHmm").withZone(ZoneOffset.UTC);

    public static final String EVENT_TYPE_PROMOTED = "LADDER_PROMOTED";
    public static final String EVENT_TYPE_DEMOTED = "LADDER_DEMOTED";

    private final StrategyLadderStateRepository stateRepository;
    private final StrategyLadderStateService stateService;
    private final StrategyLadderStatsService statsService;
    private final StrategyRepository strategyRepository;
    private final AlertEventService alertEventService;
    private final TransactionTemplate transactionTemplate;

    /** 连续被阶梯限额拦截多少次自动降级。 */
    @Value("${tradepulse.ladder.max-consecutive-blocks:3}")
    private int maxConsecutiveBlocks;

    /** 晋级所需最短阶段自然日数。 */
    @Value("${tradepulse.ladder.min-stage-days:28}")
    private int minStageDays;

    /** 待发告警描述：迁移事务的产物，事务提交成功后由 {@link #publish} 投递。 */
    record TransitionAlert(
            Long userId, String eventType, AlertLevel level,
            String title, String body, String payload, String eventKey) {
    }

    @Scheduled(fixedDelayString = "${tradepulse.ladder.evaluate-millis:600000}")
    public void evaluate() {
        List<Long> strategyIds = stateRepository
                .findByLevelIn(List.of(
                        LadderLevel.L1.name(), LadderLevel.L2.name(), LadderLevel.L3.name()))
                .stream()
                .map(StrategyLadderState::getStrategyId)
                .toList();
        for (Long strategyId : strategyIds) {
            TransitionAlert pending;
            try {
                pending = transactionTemplate.execute(ignored -> processOne(strategyId));
            } catch (RuntimeException ex) {
                log.warn("阶梯定时评估失败（跳过该策略）：strategyId={} {}", strategyId, ex.getMessage());
                continue;
            }
            // 事务已提交才发告警；发布失败只记日志，不回滚迁移
            publish(pending);
        }
    }

    /** 单策略事务单元：重读状态（定时快照可能过期）、先降级后晋级；返回待发告警（无迁移为 null）。 */
    TransitionAlert processOne(Long strategyId) {
        // L1–L3 状态行必然存在（本轮就是按等级查出的）；直接在本事务内读，避免跨事务的游离实体
        StrategyLadderState state = stateRepository.findById(strategyId).orElse(null);
        if (state == null || !state.levelEnum().liveAllowed()) {
            return null;
        }
        LadderLevel level = state.levelEnum();
        StrategyLadderStatsService.LadderStats stats =
                statsService.stats(strategyId, state.getEnteredAt());

        String demoteReason = demoteReason(state, level, stats);
        if (demoteReason != null) {
            return demote(strategyId, state, level, demoteReason);
        }
        return promote(strategyId, state, level, stats);
    }

    /** 降级原因（任一命中即降一档）；无命中返回 null。 */
    private String demoteReason(StrategyLadderState state, LadderLevel level,
                                StrategyLadderStatsService.LadderStats stats) {
        List<String> reasons = new ArrayList<>();
        if (stats.consecutiveLosses() >= level.getConsecutiveLossLimit()) {
            reasons.add("连亏 " + stats.consecutiveLosses() + " 笔，达到降级阈值 "
                    + level.getConsecutiveLossLimit() + " 笔");
        }
        BigDecimal dailyLossPct = lossPct(stats.todayRealizedPnl(), stats.equity());
        if (dailyLossPct != null && dailyLossPct.compareTo(level.getDailyLossPct()) > 0) {
            reasons.add("今日亏损 " + StrategyLadderConditions.pctText(dailyLossPct)
                    + "% 超过上限 " + level.getDailyLossPct().toPlainString() + "%");
        }
        if (level.getDrawdownDemotePct() != null && stats.drawdownPct() != null
                && stats.drawdownPct().compareTo(level.getDrawdownDemotePct()) > 0) {
            reasons.add("回撤 " + StrategyLadderConditions.pctText(stats.drawdownPct())
                    + "% 超过降级阈值 " + level.getDrawdownDemotePct().toPlainString() + "%");
        }
        if (state.getConsecutiveBlocks() >= maxConsecutiveBlocks) {
            reasons.add("连续 " + state.getConsecutiveBlocks()
                    + " 次实盘下单被阶梯限额拦截");
        }
        return reasons.isEmpty() ? null : String.join("；", reasons);
    }

    private TransitionAlert demote(Long strategyId, StrategyLadderState state, LadderLevel level, String reason) {
        Instant now = Instant.now();
        int demotions = state.getConsecutiveDemotions() + 1;
        LadderLevel target = level.previousLevel();
        if (demotions >= 2) {
            target = LadderLevel.HALTED;
            demotions = 0;
        }
        state.transitionTo(target, now, reason);
        state.setConsecutiveDemotions(demotions);
        state.setLastDemotedAt(now);
        stateRepository.save(state);
        stateService.recordEvent(strategyId, level, target, reason, now);
        return buildAlert(
                strategyId, EVENT_TYPE_DEMOTED,
                target == LadderLevel.HALTED ? AlertLevel.CRITICAL : AlertLevel.WARN,
                reason, level, target, now);
    }

    private TransitionAlert promote(Long strategyId, StrategyLadderState state, LadderLevel level,
                                    StrategyLadderStatsService.LadderStats stats) {
        LadderLevel target = level.nextLevel();
        if (target == null) {
            return null;
        }
        List<String> unmet = StrategyLadderConditions.unmetPromotionReasons(
                level, stats, state.getAttempts(), state.getBlocks(), minStageDays);
        if (!unmet.isEmpty()) {
            return null;
        }
        String reason = "自动晋升 " + level.name() + " → " + target.name()
                + "：实盘样本 " + stats.closedTrades() + " 笔、阶段 " + stats.stageDays() + " 天、"
                + "均值收益 " + StrategyLadderConditions.pctText(stats.meanReturn().multiply(BigDecimal.valueOf(100)))
                + "%、t=" + StrategyLadderConditions.pctText(stats.tStat())
                + "、回撤 " + StrategyLadderConditions.pctText(stats.drawdownPct()) + "%"
                + (level.getRequiredSharpe() == null
                        ? "" : "、年化夏普 " + StrategyLadderConditions.pctText(stats.sharpe()))
                + " 均达标";
        Instant now = Instant.now();
        state.transitionTo(target, now, reason);
        state.setConsecutiveDemotions(0);
        stateRepository.save(state);
        stateService.recordEvent(strategyId, level, target, reason, now);
        return buildAlert(strategyId, EVENT_TYPE_PROMOTED, AlertLevel.INFO, reason, level, target, now);
    }

    /**
     * 组装待发告警（在迁移事务内构造，不触网）：晋级正文用「晋级后限额」、降级用「降级后限额」；
     * 平台内置策略（无属主）不发。eventKey 精确到分钟，同一次迁移只发一次。
     */
    private TransitionAlert buildAlert(
            Long strategyId, String eventType, AlertLevel level, String reason,
            LadderLevel from, LadderLevel to, Instant now) {
        Strategy strategy = strategyRepository.findById(strategyId).orElse(null);
        if (strategy == null || strategy.getUserId() == null) {
            return null;
        }
        String transitionWord = EVENT_TYPE_PROMOTED.equals(eventType) ? "晋级" : "降级";
        String title = "策略阶梯" + transitionWord + "：" + strategy.getName()
                + " " + from.name() + " → " + to.name();
        String body = reason + "；" + transitionWord + "后限额：" + to.limitsDetail();
        return new TransitionAlert(
                strategy.getUserId(),
                eventType,
                level,
                title,
                body,
                "{\"strategyId\":" + strategyId
                        + ",\"fromLevel\":\"" + from.name()
                        + "\",\"toLevel\":\"" + to.name() + "\"}",
                "ladder:" + strategyId + ":" + to.name() + ":" + EVENT_KEY_MINUTE.format(now));
    }

    /** 事务提交后投递告警；任何失败只记日志，不影响已提交的迁移。 */
    private void publish(TransitionAlert alert) {
        if (alert == null) {
            return;
        }
        try {
            alertEventService.publish(
                    alert.userId(),
                    alert.eventType(),
                    alert.level(),
                    alert.title(),
                    alert.body(),
                    alert.payload(),
                    alert.eventKey());
        } catch (RuntimeException ex) {
            log.warn("阶梯迁移告警发送失败（不影响状态写入）：{}", ex.getMessage());
        }
    }

    private static BigDecimal lossPct(BigDecimal pnl, BigDecimal equity) {
        if (pnl == null || pnl.signum() >= 0 || equity == null || equity.signum() <= 0) {
            return null;
        }
        return pnl.negate().divide(equity, MathContext.DECIMAL64).multiply(BigDecimal.valueOf(100));
    }
}
