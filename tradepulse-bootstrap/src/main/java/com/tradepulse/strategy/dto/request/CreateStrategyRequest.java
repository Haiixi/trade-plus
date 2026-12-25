package com.tradepulse.strategy.dto.request;

import jakarta.validation.constraints.NotBlank;
import jakarta.validation.constraints.Size;

public record CreateStrategyRequest(
        @NotBlank @Size(max = 128) String name,
        @NotBlank String assetClass,
        @NotBlank @Size(max = 32) String dialect,
        @NotBlank @Size(max = 262144) String sourceText,
        /** B34：TREND / STRUCTURE / TREND_STRUCTURE；可选。 */
        @Size(max = 24) String strategyRole,
        /** B35：同一策略组（执行/MTF/HTF）；可选。 */
        @Size(max = 64) String strategyGroup,
        /** B35：组内周期角色 EXECUTION / MTF / HTF；可选。 */
        @Size(max = 16) String timeframeRole) {

    /** 兼容旧调用方（MCP / 测试）的四参数构造。 */
    public CreateStrategyRequest(
            String name, String assetClass, String dialect, String sourceText) {
        this(name, assetClass, dialect, sourceText, null, null, null);
    }
}
