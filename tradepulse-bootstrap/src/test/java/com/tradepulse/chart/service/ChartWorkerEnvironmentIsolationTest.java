package com.tradepulse.chart.service;

import static org.assertj.core.api.Assertions.assertThat;

import java.util.LinkedHashMap;
import java.util.Map;

import org.junit.jupiter.api.Test;

import tools.jackson.databind.json.JsonMapper;

/**
 * AC-02 补充守卫：图表计算 worker 的真实进程环境（按 {@link ChartPythonClient#workerEnvironment()}
 * 的实际 JVM 环境过滤结果）不得携带数据库/交易配置。白名单键集合的形状断言已在
 * {@code ChartPythonClientTest} 覆盖，这里针对「测试 JVM 的真实环境」断言过滤结果。
 */
class ChartWorkerEnvironmentIsolationTest {

    @Test
    void realProcessEnvironment_dropsDatabaseAndTradingConfigForWorker() {
        Map<String, String> env = new ChartPythonClient(JsonMapper.builder().build(), 30)
                .workerEnvironment();

        assertThat(env).doesNotContainKey("PG_DSN");
        for (String key : env.keySet()) {
            String upper = key.toUpperCase(java.util.Locale.ROOT);
            assertThat(upper.startsWith("PG_")).as("worker env key %s", key).isFalse();
            assertThat(upper.startsWith("TRADEPULSE_")).as("worker env key %s", key).isFalse();
            assertThat(upper).as("worker env key %s", key).doesNotContain("DATASOURCE");
            assertThat(upper).as("worker env key %s", key).doesNotContain("PASSWORD");
            assertThat(upper).as("worker env key %s", key).doesNotContain("SECRET");
        }
    }

    @Test
    void syntheticEnv_withEverySecretShape_isStrippedDownToAllowlist() {
        Map<String, String> base = new LinkedHashMap<>();
        base.put("PATH", "/usr/bin");
        base.put("PGPASSWORD", "whatever");
        base.put("PG_DSN", "postgresql://u:p@h/db");
        base.put("TRADEPULSE_LIVE_TRADING", "true");
        base.put("TRADEPULSE_RUNTIME_TOKEN", "tok");
        base.put("SPRING_DATASOURCE_PASSWORD", "p");

        Map<String, String> env = new ChartPythonClient(JsonMapper.builder().build(), 30)
                .workerEnvironment(base);

        assertThat(env).containsOnlyKeys("PATH", "PYTHONPATH", "PYTHONIOENCODING", "PYTHONUTF8",
                "PYTHONDONTWRITEBYTECODE");
    }
}
