package com.tradepulse.protection.service;

/** 保护动作执行命令（REST 人工动作与内部自动兜底共用处理器）。 */
public record ActionCommand(
        Long taskId,
        Long protectionId,
        String action,
        String actor,
        String reason,
        String idempotencyKey,
        ClosePreflightPrep preflightPrep,
        boolean acknowledgeUnknownLegs) {
}
