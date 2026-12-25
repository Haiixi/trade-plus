package com.tradepulse.exchange.deepcoin;

/**
 * Deepcoin 三项凭据的一次性载体：只在调用栈内存在，禁止出现在日志、异常消息或 toString 中。
 */
public record DeepcoinCredentials(String apiKey, String apiSecret, String passphrase) {

    @Override
    public String toString() {
        return "DeepcoinCredentials[REDACTED]";
    }
}
