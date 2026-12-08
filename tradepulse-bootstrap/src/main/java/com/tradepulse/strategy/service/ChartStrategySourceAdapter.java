package com.tradepulse.strategy.service;

import java.util.UUID;

import org.springframework.http.HttpStatus;
import org.springframework.stereotype.Component;

import com.tradepulse.chart.api.ChartApiException;
import com.tradepulse.chart.service.ChartStrategySourcePort;
import com.tradepulse.strategy.domain.Strategy;
import com.tradepulse.strategy.domain.StrategyVersion;
import com.tradepulse.strategy.repo.StrategyRepository;
import com.tradepulse.strategy.repo.StrategyVersionRepository;

/**
 * 图表只读策略源端口的实现（AC-05）：把「策略 + 固定版本号」解析成原文。
 *
 * <p>放在交易侧而不是图表侧，是为了让图表包保持「不引用交易包」的隔离约束
 * （{@code ChartPackageIsolationTest}）；本类只读两个 repository，不触发任何交易能力。
 */
@Component
public class ChartStrategySourceAdapter implements ChartStrategySourcePort {

    private final StrategyRepository strategyRepository;
    private final StrategyVersionRepository strategyVersionRepository;

    public ChartStrategySourceAdapter(
            StrategyRepository strategyRepository, StrategyVersionRepository strategyVersionRepository) {
        this.strategyRepository = strategyRepository;
        this.strategyVersionRepository = strategyVersionRepository;
    }

    @Override
    public StrategySource readSource(Long userId, UUID strategyPublicId, int versionNo) {
        // 用户自己的策略优先；查不到再回退平台内置策略（只读模板同样可挂行情图）
        Strategy strategy = strategyRepository
                .findByPublicIdAndUserId(strategyPublicId, userId)
                .or(() -> strategyRepository.findByPublicIdAndPlatformTrue(strategyPublicId))
                .orElseThrow(() -> new ChartApiException(
                        "NOT_FOUND", HttpStatus.NOT_FOUND, "Strategy not found")
                        .withMessageZh("策略不存在"));
        StrategyVersion version = strategyVersionRepository
                .findByStrategyIdAndVersionNo(strategy.getId(), versionNo)
                .orElseThrow(() -> new ChartApiException(
                        "NOT_FOUND", HttpStatus.NOT_FOUND, "Strategy version " + versionNo + " not found")
                        .withMessageZh("策略版本 " + versionNo + " 不存在"));
        String source = version.getSourceText();
        if (source == null || source.isBlank()) {
            throw new ChartApiException(
                    "ARTIFACT_UNAVAILABLE",
                    HttpStatus.UNPROCESSABLE_ENTITY,
                    "Strategy version " + versionNo + " has no source text")
                    .withMessageZh("策略版本 " + versionNo + " 没有策略源文本");
        }
        return new StrategySource(strategy.getPublicId(), version.getVersionNo(), source);
    }
}
