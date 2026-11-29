package com.tradepulse.position.domain;

/** 单条校验结果：可解释、可审计。 */
public record CheckResult(String code, boolean pass, boolean blocking, String detail) {

    public static CheckResult ok(String code, String detail) {
        return new CheckResult(code, true, true, detail);
    }

    public static CheckResult pass(String code, String detail) {
        return new CheckResult(code, true, false, detail);
    }

    public static CheckResult fail(String code, boolean blocking, String detail) {
        return new CheckResult(code, false, blocking, detail);
    }

    public static CheckResult warn(String code, boolean pass, String detail) {
        return new CheckResult(code, pass, false, detail);
    }
}
