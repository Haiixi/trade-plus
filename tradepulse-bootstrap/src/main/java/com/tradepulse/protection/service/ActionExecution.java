package com.tradepulse.protection.service;

import java.util.UUID;

import com.tradepulse.web.ApiException;

/**
 * 保护动作执行结果（事务提交后由 facade 转换为 REST/内部响应）。
 * {@code rejection}: 业务状态冲突（REST 409 固定错误码）；{@code failure}: 兜底平仓链路异常（REST 透传）。
 * {@code retryable}: 可重试冲突（内部接口返回 200 + retryable=true，且不落任何持久化记录）。
 */
public record ActionExecution(
        Long protectionId,
        String action,
        String outcome,
        boolean applied,
        boolean retryable,
        String code,
        String statusBefore,
        String statusAfter,
        UUID orderPublicId,
        ApiException rejection,
        ApiException failure) {
}
