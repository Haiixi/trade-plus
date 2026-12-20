package com.tradepulse.trade.dto.request;

import jakarta.validation.constraints.NotBlank;

/**
 * 新建交易（需求 §5.3）：账户 + 策略 + 标的 + 周期 + 金额；执行方式缺省 AUTO。
 * 金额与时间用字符串传输；保存不产生任何下单、不改动现有运行配置。
 */
public record CreateTradeTaskRequest(
        @NotBlank String accountPublicId,
        @NotBlank String strategyPublicId,
        @NotBlank String instrumentId,
        @NotBlank String interval,
        @NotBlank String amount,
        String executionMode,
        String riskPct,
        String maxNotionalPerOrder,
        Integer maxAutoOrdersPerDay,
        String name,
        String notes,
        String scheduledStartAt,
        String expiresAt,
        String executionChannel,
        String executionConnectionPublicId) {
}
