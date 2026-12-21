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

    public static PermitIssueResult success(String token, Instant expiresAt, String gateJson) {
        return new PermitIssueResult(true, token, expiresAt, gateJson, null, null);
    }

    public static PermitIssueResult failed(String code, String messageZh) {
        return new PermitIssueResult(false, null, null, null, code, messageZh);
    }
}
