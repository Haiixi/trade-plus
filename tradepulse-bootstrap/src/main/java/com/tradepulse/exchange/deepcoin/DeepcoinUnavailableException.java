package com.tradepulse.exchange.deepcoin;

/**
 * Deepcoin 不可用：超时、连接失败、5xx 或响应不是合法 JSON 信封。
 * 失败时调用方不得把连接标为 ACTIVE，也不得把业务失败与网络故障混为一谈。
 */
public class DeepcoinUnavailableException extends RuntimeException {

    public DeepcoinUnavailableException(String message) {
        super(message);
    }

    public DeepcoinUnavailableException(String message, Throwable cause) {
        super(message, cause);
    }
}
