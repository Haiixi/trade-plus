package com.tradepulse.exchange.deepcoin;

/**
 * Deepcoin 业务错误：响应信封可解析且 {@code code != "0"}。
 * 消息只包含错误码、交易所消息与 HTTP 状态，不包含请求头、签名或密钥。
 */
public class DeepcoinException extends RuntimeException {

    private final String code;
    private final String msg;
    private final int httpStatus;

    public DeepcoinException(String code, String msg, int httpStatus) {
        super("Deepcoin business error code=" + code + " msg=" + (msg == null ? "" : msg)
                + " httpStatus=" + httpStatus);
        this.code = code;
        this.msg = msg;
        this.httpStatus = httpStatus;
    }

    public String getCode() {
        return code;
    }

    public String getMsg() {
        return msg;
    }

    public int getHttpStatus() {
        return httpStatus;
    }
}
