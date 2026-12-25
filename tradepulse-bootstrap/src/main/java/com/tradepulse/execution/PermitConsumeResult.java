package com.tradepulse.execution;

/** F-26 短期授权消费结果：成功仅 allowed=true；失败携带稳定原因码与中文说明。 */
public record PermitConsumeResult(boolean allowed, String code, String messageZh) {

    public static final String CODE_CONSUME_BUSY = "ADMISSION_CONSUME_BUSY";
    public static final String MESSAGE_CONSUME_BUSY = "门禁行锁忙，请稍后重试";

    public static PermitConsumeResult success() {
        return new PermitConsumeResult(true, null, null);
    }

    public static PermitConsumeResult busy() {
        return failed(CODE_CONSUME_BUSY, MESSAGE_CONSUME_BUSY);
    }

    public static PermitConsumeResult failed(String code, String messageZh) {
        return new PermitConsumeResult(false, code, messageZh);
    }
}
