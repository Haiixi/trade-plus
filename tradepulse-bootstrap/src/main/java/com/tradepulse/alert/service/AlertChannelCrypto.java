package com.tradepulse.alert.service;

import org.springframework.stereotype.Component;

import com.tradepulse.exchange.crypto.SecretCrypto;

import lombok.RequiredArgsConstructor;

/**
 * 渠道配置加密（设计 §8）：webhook 地址 / appSecret 等入库即密文，只在投递与脱敏时解密。
 *
 * <p>存储格式为 {@code enc:v1:<SecretCrypto.seal 结果>}；不带前缀的视为存量明文，
 * {@link #openForUse} 原样返回，兼容尚未被启动迁移处理到的行。
 */
@Component
@RequiredArgsConstructor
public class AlertChannelCrypto {

    public static final String PREFIX = "enc:v1:";

    private final SecretCrypto secretCrypto;

    /** 明文配置加密为带前缀标记的密文。 */
    public String seal(String plainConfig) {
        return PREFIX + secretCrypto.seal(plainConfig);
    }

    /** 是否为已加密（带前缀标记）的存储内容。 */
    public boolean isSealed(String stored) {
        return stored != null && stored.startsWith(PREFIX);
    }

    /**
     * 解密供使用：带标记的解密后返回；存量明文原样返回。
     * 密文被篡改时抛 {@link SecretCrypto.CryptoException}。
     */
    public String openForUse(String stored) {
        if (!isSealed(stored)) {
            return stored;
        }
        return secretCrypto.open(stored.substring(PREFIX.length()));
    }
}
