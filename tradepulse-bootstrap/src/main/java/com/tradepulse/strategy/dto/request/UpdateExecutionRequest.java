package com.tradepulse.strategy.dto.request;

import jakarta.validation.constraints.NotBlank;

public record UpdateExecutionRequest(
        @NotBlank String mode, String accountPublicId, String qty, String connectionPublicId,
        String allocationPublicId, String maxNotional) {
    /** 兼容构造：不含订阅级子额度。 */
    public UpdateExecutionRequest(
            String mode, String accountPublicId, String qty, String connectionPublicId,
            String allocationPublicId) {
        this(mode, accountPublicId, qty, connectionPublicId, allocationPublicId, null);
    }
}
