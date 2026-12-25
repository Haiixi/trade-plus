package com.tradepulse.chart.service;

import java.util.UUID;

/**
 * 图表侧读取「策略固定版本原文」的窄接口（AC-05）。
 *
 * <p>图表包不允许引用交易包（{@code com.tradepulse.strategy.*}，见
 * {@code ChartPackageIsolationTest}），所以这里只声明一个只读端口：图表提到的是
 * 「某个策略的某个固定版本」，由交易侧提供一个只读适配器实现，图表拿到的只是源码文本
 * 与版本号——没有任何下单、订阅或写策略的能力。
 */
public interface ChartStrategySourcePort {

    /** 固定版本的只读快照：原文 + 版本号（图表回显与 digest 用）。 */
    record StrategySource(UUID strategyPublicId, int versionNo, String sourceText) {}

    /**
     * 读取该用户某个策略的固定版本原文。
     *
     * @throws com.tradepulse.chart.api.ChartApiException 策略不存在/不属于该用户/版本不存在
     */
    StrategySource readSource(Long userId, UUID strategyPublicId, int versionNo);
}
