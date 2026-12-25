package com.tradepulse.config;

import org.springframework.boot.context.properties.ConfigurationProperties;

/**
 * Deepcoin 执行场所配置（R20，AC-5）：默认值为生产基址、真实提交开关关闭、读超时 5000ms。
 * 真实提交总开关只由部署配置（环境变量）控制，任何请求体/用户输入都不能改变它。
 */
@ConfigurationProperties(prefix = "tradepulse.deepcoin")
public record DeepcoinProperties(String baseUrl, Boolean realSubmitArmed, Integer readTimeoutMs) {

    public DeepcoinProperties {
        if (baseUrl == null || baseUrl.isBlank()) {
            baseUrl = "https://api.deepcoin.com";
        }
        if (realSubmitArmed == null) {
            realSubmitArmed = false;
        }
        if (readTimeoutMs == null || readTimeoutMs <= 0) {
            readTimeoutMs = 5000;
        }
    }

    /** 部署级真实提交武装开关；默认关闭。 */
    public boolean armed() {
        return Boolean.TRUE.equals(realSubmitArmed);
    }
}
