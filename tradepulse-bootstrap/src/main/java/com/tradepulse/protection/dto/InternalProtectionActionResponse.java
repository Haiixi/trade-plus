package com.tradepulse.protection.dto;

/**
 * 内部保护动作响应（R29 C2）：在既有 5 字段上新增 retryable。
 * 仅 APPLIED 动作会被幂等回放；回放时 retryable 恒为 false。
 */
public record InternalProtectionActionResponse(
        boolean applied,
        String code,
        boolean retryable,
        String statusBefore,
        String statusAfter,
        String orderPublicId) {
}
