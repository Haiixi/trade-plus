package com.tradepulse.strategy.ladder;

import java.math.BigDecimal;
import java.util.List;
import java.util.UUID;

import org.springframework.beans.factory.annotation.Value;
import org.springframework.http.HttpStatus;
import org.springframework.stereotype.Service;

import com.tradepulse.strategy.domain.Strategy;
import com.tradepulse.strategy.ladder.dto.LadderConfirmRequest;
import com.tradepulse.strategy.ladder.dto.StrategyLadderResponse;
import com.tradepulse.strategy.repo.StrategyRepository;
import com.tradepulse.web.ApiException;
import com.tradepulse.web.ErrorCode;

import lombok.RequiredArgsConstructor;

/**
 * 阶梯查询与人工确认（需求 §6.2）：挂在 /api/v1/strategies/{publicId}/ladder。
 *
 * <p>属主校验按任务口径：非属主 / 平台内置策略 / 不存在一律 404（不暴露存在性）。
 * GET 在状态行缺失时按 L0 惰性创建（REQUIRES_NEW，见 {@link StrategyLadderStateService}）。
 */
@Service
@RequiredArgsConstructor
public class StrategyLadderService {

    private static final int EVENT_LIMIT = 20;

    private final StrategyRepository strategyRepository;
    private final StrategyLadderStateService stateService;
    private final StrategyLadderStatsService statsService;

    /** 晋级所需最短阶段自然日数（与定时评估共用同一配置）。 */
    @Value("${tradepulse.ladder.min-stage-days:28}")
    private int minStageDays;

    public StrategyLadderResponse ladder(Long userId, String publicIdRaw) {
        Strategy strategy = requireOwnedStrategy(userId, publicIdRaw);
        StrategyLadderState state = stateService.stateOf(strategy.getId());
        return toResponse(state);
    }

    public StrategyLadderResponse confirm(Long userId, String publicIdRaw, LadderConfirmRequest request) {
        Strategy strategy = requireOwnedStrategy(userId, publicIdRaw);
        if (request == null || !request.acknowledged()) {
            throw new ApiException(
                    ErrorCode.VALIDATION_ERROR,
                    HttpStatus.BAD_REQUEST,
                    "进入 L1 前必须勾选风险确认（acknowledgedRisk=true）");
        }
        StrategyLadderState current = stateService.stateOf(strategy.getId());
        LadderLevel level = current.levelEnum();
        if (level != LadderLevel.L0 && level != LadderLevel.HALTED) {
            throw new ApiException(
                    ErrorCode.CONFLICT,
                    HttpStatus.CONFLICT,
                    "策略已在阶梯中（当前 " + level.name() + "）");
        }
        StrategyLadderState state = stateService.confirmEnterL1(
                strategy.getId(), userId, "人工确认进入 L1");
        return toResponse(state);
    }

    private StrategyLadderResponse toResponse(StrategyLadderState state) {
        LadderLevel level = state.levelEnum();
        StrategyLadderStatsService.LadderStats stats =
                statsService.stats(state.getStrategyId(), state.getEnteredAt());

        Long requiredTrades;
        Integer requiredDays;
        boolean promotable;
        List<String> unmet;
        if (level == LadderLevel.L0 || level == LadderLevel.HALTED) {
            // L0 / HALTED：progress 为现状，目标按「进入 L1 后」的 L1 → L2 晋级要求填
            requiredTrades = LadderLevel.L1.getRequiredTrades();
            requiredDays = minStageDays;
            promotable = false;
            unmet = List.of("需人工确认风险后进入 L1，之后才开始自动晋级评估");
        } else if (level == LadderLevel.L3) {
            requiredTrades = null;
            requiredDays = null;
            promotable = false;
            unmet = List.of();
        } else {
            requiredTrades = level.getRequiredTrades();
            requiredDays = minStageDays;
            unmet = StrategyLadderConditions.unmetPromotionReasons(
                    level, stats, state.getAttempts(), state.getBlocks(), minStageDays);
            promotable = unmet.isEmpty();
        }

        BigDecimal rejectionRate = state.getAttempts() > 0
                ? BigDecimal.valueOf(state.getBlocks())
                        .multiply(BigDecimal.valueOf(100))
                        .divide(BigDecimal.valueOf(state.getAttempts()), java.math.MathContext.DECIMAL64)
                : BigDecimal.ZERO;

        List<StrategyLadderResponse.LadderEventView> events = stateService
                .recentEvents(state.getStrategyId(), EVENT_LIMIT)
                .stream()
                .map(event -> new StrategyLadderResponse.LadderEventView(
                        event.getFromLevel(), event.getToLevel(), event.getReason(), event.getCreatedAt()))
                .toList();

        return new StrategyLadderResponse(
                level.name(),
                state.getEnteredAt(),
                state.getAttempts(),
                state.getBlocks(),
                state.getConsecutiveDemotions(),
                state.getConfirmedBy(),
                state.getConfirmedAt(),
                state.getNote(),
                new StrategyLadderResponse.LadderLimits(
                        level.getOrderNotionalPct(),
                        level.getOrdersPerDay(),
                        level.getExposurePct(),
                        level.getDailyLossPct()),
                new StrategyLadderResponse.LadderProgress(
                        stats.closedTrades(),
                        requiredTrades,
                        stats.stageDays(),
                        requiredDays,
                        stats.meanReturn().multiply(BigDecimal.valueOf(100)),
                        stats.tStat(),
                        stats.sharpe(),
                        stats.drawdownPct(),
                        rejectionRate,
                        stats.consecutiveLosses(),
                        stats.todayRealizedPnl(),
                        promotable,
                        unmet),
                events);
    }

    /** 阶梯是属主操作：不存在 / 平台内置 / 非属主一律 404（按任务口径，不返回 403）。 */
    private Strategy requireOwnedStrategy(Long userId, String publicIdRaw) {
        UUID publicId;
        try {
            publicId = UUID.fromString(publicIdRaw);
        } catch (IllegalArgumentException ex) {
            throw new ApiException(ErrorCode.NOT_FOUND, HttpStatus.NOT_FOUND, "Strategy not found")
                    .withMessageZh("策略不存在");
        }
        Strategy strategy = strategyRepository
                .findByPublicId(publicId)
                .orElseThrow(
                        () -> new ApiException(
                                ErrorCode.NOT_FOUND, HttpStatus.NOT_FOUND, "Strategy not found")
                                .withMessageZh("策略不存在"));
        if (strategy.isPlatform() || strategy.getUserId() == null
                || !strategy.getUserId().equals(userId)) {
            throw new ApiException(ErrorCode.NOT_FOUND, HttpStatus.NOT_FOUND, "Strategy not found")
                    .withMessageZh("策略不存在");
        }
        return strategy;
    }
}
