package com.tradepulse.protection.service;

import com.tradepulse.web.ApiException;

/**
 * 兜底平仓链路在内层事务代理内抛出 {@link ApiException} 的专用包装异常（R28）。
 *
 * <p>内层 {@code PaperPositionService} 的 REQUIRED 事务抛异常会把共享事务标为
 * rollback-only；执行器必须把该异常抛出事务边界（让整体回滚），由非事务门面在回滚后
 * 以新的独立事务调用 {@link PositionProtectionActionExecutor#recordFallbackFailure} 落
 * FAILED 动作与 {@code fallback_failed} 事件，避免 UnexpectedRollbackException 丢记录。
 */
public class FallbackCloseFailedException extends RuntimeException {

    private final ApiException apiException;
    private final Long protectionId;
    private final String statusBefore;

    public FallbackCloseFailedException(
            ApiException apiException, Long protectionId, String statusBefore) {
        super(apiException == null ? "fallback close failed" : apiException.getMessage(), apiException);
        this.apiException = apiException;
        this.protectionId = protectionId;
        this.statusBefore = statusBefore;
    }

    public ApiException getApiException() {
        return apiException;
    }

    public Long getProtectionId() {
        return protectionId;
    }

    public String getStatusBefore() {
        return statusBefore;
    }
}
