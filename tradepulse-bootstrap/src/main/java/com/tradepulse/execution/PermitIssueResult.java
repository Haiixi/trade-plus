package com.tradepulse.execution;

import java.time.Instant;

/** F-26 短期授权签发结果：成功携带 token/expiresAt/gate JSON，失败携带稳定原因码。 */
public record PermitIssueResult(
        boolean ok,
        String token,
        Instant expiresAt,
        String gateJson,
        String code,
        String messageZh) {

    /** 签发阶段行锁等待超时/死锁（可重试，不拒绝订单）。 */
    public static final String CODE_ISSUE_BUSY = "ADMISSION_ISSUE_BUSY";
    public static final String MESSAGE_ISSUE_BUSY = "短期授权签发遇到行锁冲突，请重试";

    public static PermitIssueResult success(String token, Instant expiresAt, String gateJson) {
        return new PermitIssueResult(true, token, expiresAt, gateJson, null, null);
    }

    public static PermitIssueResult failed(String code, String messageZh) {
        return new PermitIssueResult(false, null, null, null, code, messageZh);
    }

    public static PermitIssueResult busy() {
        return failed(CODE_ISSUE_BUSY, MESSAGE_ISSUE_BUSY);
    }
}
