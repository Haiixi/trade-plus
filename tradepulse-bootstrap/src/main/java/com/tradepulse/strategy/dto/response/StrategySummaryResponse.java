package com.tradepulse.strategy.dto.response;

import java.time.Instant;
import java.util.UUID;

import com.tradepulse.strategy.domain.Strategy;
import com.tradepulse.strategy.domain.StrategyVersion;

public record StrategySummaryResponse(
        UUID publicId,
        String name,
        String assetClass,
        String instrumentId,
        String interval,
        String status,
        int errorCount,
        String lastError,
        StrategyVersionSummaryResponse latestVersion,
        Instant createdAt,
        Instant updatedAt,
        boolean isPlatform,
        String builtinKey,
        /** 策略额度阶梯等级（L0/L1/L2/L3/HALTED）；无状态行或平台策略为 L0（需求 §6.2）。 */
        String ladderLevel,
        /** B34：策略角色。 */
        String strategyRole,
        /** B35：多周期策略组。 */
        String strategyGroup,
        /** B35：组内周期角色。 */
        String timeframeRole) {

    public static StrategySummaryResponse from(Strategy strategy, StrategyVersion latestVersion) {
        return from(strategy, latestVersion, null);
    }

    public static StrategySummaryResponse from(
            Strategy strategy, StrategyVersion latestVersion, String ladderLevel) {
        return new StrategySummaryResponse(
                strategy.getPublicId(),
                strategy.getName(),
                strategy.getAssetClass(),
                strategy.getInstrumentId(),
                strategy.getBarInterval(),
                strategy.getStatus(),
                strategy.getErrorCount(),
                strategy.getLastError(),
                StrategyVersionSummaryResponse.from(latestVersion),
                strategy.getCreatedAt(),
                strategy.getUpdatedAt(),
                strategy.isPlatform(),
                strategy.getBuiltinKey(),
                ladderLevel == null ? "L0" : ladderLevel,
                strategy.getStrategyRole(),
                strategy.getStrategyGroup(),
                strategy.getTimeframeRole());
    }
}
