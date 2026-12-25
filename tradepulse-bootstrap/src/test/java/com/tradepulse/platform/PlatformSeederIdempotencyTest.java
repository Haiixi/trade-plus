package com.tradepulse.platform;

import static org.assertj.core.api.Assertions.assertThat;

import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.jdbc.core.JdbcTemplate;

import com.tradepulse.chart.service.PlatformChartArtifactSeeder;
import com.tradepulse.indicator.service.PlatformIndicatorSeeder;
import com.tradepulse.strategy.service.PlatformStrategySeeder;

/**
 * seeder 幂等回归（R4 / D10）：上下文启动已跑过一轮 seed 之后，在测试里把三个平台 seeder
 * 再各执行一遍，断言每个 builtin_key 仍只有一行（重复执行不重复插入）。
 * 既有行源码一致时 seeder 走「跳过/原地更新」分支，不依赖 Python worker。
 */
@SpringBootTest
class PlatformSeederIdempotencyTest {

    @Autowired
    private PlatformStrategySeeder strategySeeder;

    @Autowired
    private PlatformIndicatorSeeder indicatorSeeder;

    @Autowired
    private PlatformChartArtifactSeeder chartArtifactSeeder;

    @Autowired
    private JdbcTemplate jdbcTemplate;

    @Test
    void rerunningSeeders_keepsOneRowPerBuiltinKey() {
        strategySeeder.run(null);
        indicatorSeeder.run(null);
        chartArtifactSeeder.run(null);

        Long strategies = jdbcTemplate.queryForObject(
                "SELECT COUNT(*) FROM strategies WHERE builtin_key = ?",
                Long.class,
                PlatformStrategySeeder.SUPERTREND_BUILTIN_KEY);
        assertThat(strategies).as("平台策略按 builtin_key 必须只有一行").isEqualTo(1);

        Long indicators = jdbcTemplate.queryForObject(
                "SELECT COUNT(*) FROM custom_indicators WHERE builtin_key = ?",
                Long.class,
                PlatformIndicatorSeeder.SMC_BUILTIN_KEY);
        assertThat(indicators).as("平台指标按 builtin_key 必须只有一行").isEqualTo(1);

        Long artifacts = jdbcTemplate.queryForObject(
                "SELECT COUNT(*) FROM chart_artifacts WHERE builtin_key IN (?, ?)",
                Long.class,
                "SMC",
                "SUPERTREND_SPECIAL_PATTERNS");
        assertThat(artifacts).as("平台图表产物按 builtin_key 必须各只有一行（共 2 行）").isEqualTo(2);

        // 策略 seeder 幂等规则：保持单版本，不产生版本漂移
        Long versions = jdbcTemplate.queryForObject(
                """
                SELECT COUNT(*) FROM strategy_versions v
                JOIN strategies s ON s.id = v.strategy_id
                WHERE s.builtin_key = ?
                """,
                Long.class,
                PlatformStrategySeeder.SUPERTREND_BUILTIN_KEY);
        assertThat(versions).as("平台策略版本必须保持 1").isEqualTo(1);
    }
}
