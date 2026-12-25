package com.tradepulse.strategy;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatCode;
import static org.mockito.ArgumentMatchers.any;
import static org.mockito.ArgumentMatchers.anyString;
import static org.mockito.Mockito.mock;
import static org.mockito.Mockito.verify;
import static org.mockito.Mockito.when;

import java.util.Optional;

import org.junit.jupiter.api.Test;
import org.springframework.transaction.PlatformTransactionManager;
import org.springframework.transaction.support.TransactionTemplate;

import com.tradepulse.config.PlatformScriptLoader;
import com.tradepulse.strategy.domain.Strategy;
import com.tradepulse.strategy.repo.StrategyRepository;
import com.tradepulse.strategy.repo.StrategyVersionRepository;
import com.tradepulse.strategy.service.PlatformStrategySeeder;

/**
 * 平台策略种子容错：单个种子落库失败只告警，不阻断应用启动，后面的种子仍继续执行。
 */
class PlatformStrategySeederTest {

    private final StrategyRepository strategyRepository = mock(StrategyRepository.class);
    private final StrategyVersionRepository strategyVersionRepository = mock(StrategyVersionRepository.class);
    private final PlatformScriptLoader scriptLoader = mock(PlatformScriptLoader.class);
    private final PlatformTransactionManager transactionManager = mock(PlatformTransactionManager.class);
    private final PlatformStrategySeeder seeder = new PlatformStrategySeeder(
            strategyRepository, strategyVersionRepository, scriptLoader,
            new TransactionTemplate(transactionManager));

    @Test
    void singleSeedFailureDoesNotStopSubsequentSeeds() throws Exception {
        when(transactionManager.getTransaction(any())).thenReturn(mock(org.springframework.transaction.TransactionStatus.class));
        when(scriptLoader.load(anyString())).thenReturn("# platform script");
        // 纯趋势基线（第三个种子）落库失败；其余种子返回不存在 → 走新建分支
        when(strategyRepository.findByBuiltinKey(anyString())).thenAnswer(invocation -> {
            String key = invocation.getArgument(0);
            if (PlatformStrategySeeder.PURE_TREND_BUILTIN_KEY.equals(key)) {
                throw new IllegalStateException("seed exploded");
            }
            return Optional.empty();
        });
        when(strategyRepository.save(any(Strategy.class)))
                .thenAnswer(invocation -> invocation.getArgument(0));

        assertThatCode(() -> seeder.run(null)).doesNotThrowAnyException();

        // 失败之后的后三个种子仍然执行（都被查询过）
        verify(strategyRepository).findByBuiltinKey(PlatformStrategySeeder.PURE_SMC_BUILTIN_KEY);
        verify(strategyRepository).findByBuiltinKey(PlatformStrategySeeder.TREND_SMC_MTF_BUILTIN_KEY);
        verify(strategyRepository).findByBuiltinKey(PlatformStrategySeeder.TREND_SMC_HTF_BUILTIN_KEY);
        verify(strategyRepository).findByBuiltinKey(PlatformStrategySeeder.TREND_SMC_V2_BUILTIN_KEY);
        // 失败之前的种子也执行了
        verify(strategyRepository).findByBuiltinKey(PlatformStrategySeeder.SUPERTREND_BUILTIN_KEY);
        verify(strategyRepository).findByBuiltinKey(PlatformStrategySeeder.TREND_SMC_BUILTIN_KEY);
        assertThat(PlatformStrategySeeder.paramsFor(PlatformStrategySeeder.PURE_SMC_BUILTIN_KEY)).isEmpty();
        assertThat(PlatformStrategySeeder.paramsFor(PlatformStrategySeeder.TREND_SMC_V2_BUILTIN_KEY))
                .isNotEmpty()
                .extracting(row -> row.get("key"))
                .contains("requireSweep", "requireIdm", "requireConfirmation", "requireZoneProximity");
    }
}
