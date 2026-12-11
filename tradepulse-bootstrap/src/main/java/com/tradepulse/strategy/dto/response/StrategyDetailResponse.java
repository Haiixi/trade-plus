package com.tradepulse.strategy.dto.response;

import java.time.Instant;
import java.util.List;
import java.util.Map;
import java.util.UUID;

import com.tradepulse.strategy.domain.Strategy;
import com.tradepulse.strategy.domain.StrategyVersion;
import com.tradepulse.subscription.dto.response.SubscriptionSummaryResponse;

public record StrategyDetailResponse(
        UUID publicId,
        String name,
        String assetClass,
        String instrumentId,
        String interval,
        String status,
        int errorCount,
        String lastError,
        StrategyVersionDetailResponse latestVersion,
        ExecutionConfigResponse execution,
        List<SubscriptionSummaryResponse> subscriptions,
        Instant createdAt,
        Instant updatedAt,
        boolean isPlatform,
        String builtinKey,
        List<Map<String, Object>> params,
        /** 策略额度阶梯等级（L0/L1/L2/L3/HALTED）；无状态行或平台策略为 L0（需求 §6.2）。 */
        String ladderLevel,
        /** B34：策略角色。 */
        String strategyRole,
        /** B35：多周期策略组。 */
        String strategyGroup,
        /** B35：组内周期角色。 */
        String timeframeRole) {

    public static StrategyDetailResponse from(Strategy strategy, StrategyVersion latestVersion) {
        return from(strategy, latestVersion, List.of());
    }

    public static StrategyDetailResponse from(
            Strategy strategy,
            StrategyVersion latestVersion,
            List<SubscriptionSummaryResponse> subscriptions) {
        return from(strategy, latestVersion, subscriptions, List.of());
    }

    public static StrategyDetailResponse from(
            Strategy strategy,
            StrategyVersion latestVersion,
            List<SubscriptionSummaryResponse> subscriptions,
            List<Map<String, Object>> params) {
        return from(strategy, latestVersion, subscriptions, params, null);
    }

    public static StrategyDetailResponse from(
            Strategy strategy,
            StrategyVersion latestVersion,
            List<SubscriptionSummaryResponse> subscriptions,
            List<Map<String, Object>> params,
            String ladderLevel) {
        return new StrategyDetailResponse(
                strategy.getPublicId(),
                strategy.getName(),
                strategy.getAssetClass(),
                strategy.getInstrumentId(),
                strategy.getBarInterval(),
                strategy.getStatus(),
                strategy.getErrorCount(),
                strategy.getLastError(),
                StrategyVersionDetailResponse.from(latestVersion),
                ExecutionConfigResponse.fromJson(strategy.getExecutionJson()),
                subscriptions == null ? List.of() : List.copyOf(subscriptions),
                strategy.getCreatedAt(),
                strategy.getUpdatedAt(),
                strategy.isPlatform(),
                strategy.getBuiltinKey(),
                params == null ? List.of() : List.copyOf(params),
                ladderLevel == null ? "L0" : ladderLevel,
                strategy.getStrategyRole(),
                strategy.getStrategyGroup(),
                strategy.getTimeframeRole());
    }
}
