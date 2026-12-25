package com.tradepulse.chart.service;

import static org.assertj.core.api.Assertions.assertThat;
import static org.junit.jupiter.api.Assumptions.assumeTrue;

import java.io.OutputStream;
import java.nio.charset.StandardCharsets;
import java.nio.file.Path;
import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.concurrent.CompletableFuture;
import java.util.concurrent.TimeUnit;

import org.junit.jupiter.api.Test;

import com.tradepulse.config.PythonWorkerEnvironments;
import com.tradepulse.config.TradePulseProperties;
import com.tradepulse.indicator.service.IndicatorRuntimeClient;
import com.tradepulse.indicator.service.IndicatorRuntimeClient.ComputeOutcome;

import tools.jackson.databind.JsonNode;
import tools.jackson.databind.json.JsonMapper;

/**
 * v1 数值契约（评审 R4 / AC-02 配套）：既有指标 worker 环境隔离后，同一 v1 指标源码与
 * 同一组 bar 的本地计算输出必须与隔离前逐值相同。「隔离前」基线用与旧实现完全一致的
 * 启动方式复现——ProcessBuilder 继承父进程环境、只补 PYTHONPATH（旧 runProcess 的行为），
 * 再走同一个生产模块计算；被比较的一侧是走生产 {@code IndicatorRuntimeClient}（白名单
 * 环境）的结果。两侧用相同方式解析出 (openTime, values) 逐点比对。
 */
class ChartV1IndicatorNumericContractTest {

    private static final JsonMapper MAPPER = JsonMapper.builder().build();

    /** 与 CustomIndicatorApiTest 相同的 v1 SMA 源码（真实模块会校验并执行它）。 */
    private static final String SMA_SOURCE = """
            META = {
                "overlay": False,
                "warmup": 10,
                "params": [{"key": "n", "type": "int", "default": 5, "min": 2, "max": 50}],
                "series": [{"key": "sma", "type": "line", "color": "#f0b90b"}],
            }

            def compute(ctx):
                bars = ctx["bars"]
                n = int(ctx["params"]["n"])
                out = []
                for i in range(len(bars)):
                    if i + 1 < n:
                        continue
                    window = [float(b["close"]) for b in bars[i + 1 - n : i + 1]]
                    out.append({"openTime": bars[i]["openTime"], "values": {"sma": sum(window) / n}})
                return out
            """;

    private static final List<String> SERIES_KEYS = List.of("sma");
    private static final Map<String, Object> PARAMS = Map.of("n", 5);
    private static final int LIMIT = 10;

    @Test
    void isolatedLocalCompute_matchesPreIsolationBaselineValueByValue() throws Exception {
        List<Map<String, String>> bars = bars(40);

        // 隔离后：生产 IndicatorRuntimeClient（HTTP 关闭 → 本地子进程，白名单环境）
        TradePulseProperties props = new TradePulseProperties(
                null, new TradePulseProperties.PythonRuntime(null), null, null, null, null, null, null);
        ComputeOutcome isolated =
                new IndicatorRuntimeClient(props, 30).compute(SMA_SOURCE, bars, PARAMS, SERIES_KEYS, LIMIT);
        assertThat(isolated.error()).as("隔离后的本地计算必须成功").isNull();
        assertThat(isolated.points()).as("隔离后的输出不得为空").isNotEmpty();

        // 隔离前基线：继承环境 + 只设 PYTHONPATH（旧 runProcess 的启动方式），同一模块同一输入
        List<PointSnapshot> baseline = runPreIsolationReplica(SMA_SOURCE, bars, PARAMS, SERIES_KEYS, LIMIT);
        assertThat(baseline).as("基线输出不得为空").isNotEmpty();

        // 逐值相同：点数、openTime 序列、每点的每个序列值（字符串精确相等，两侧同法解析）
        assertThat(isolated.points())
                .as("隔离前后输出必须逐值相同")
                .hasSameSizeAs(baseline);
        for (int i = 0; i < isolated.points().size(); i++) {
            var point = isolated.points().get(i);
            var expected = baseline.get(i);
            assertThat(point.openTime()).as("点 %d openTime", i).isEqualTo(expected.openTime());
            assertThat(point.values())
                    .as("点 %d values（openTime=%s）", i, point.openTime())
                    .isEqualTo(expected.values());
        }

        // 确定性锚点：40 根 closes=10..49、n=5、limit=10 → 末点 = mean(45..49) = 47.0
        var last = isolated.points().get(isolated.points().size() - 1);
        assertThat(last.openTime()).isEqualTo(bars.get(bars.size() - 1).get("openTime"));
        assertThat(last.values().get("sma")).isEqualTo("47.0");
        assertThat(isolated.points().size()).isEqualTo(LIMIT);
    }

    // ------------------------------------------------------------------
    // 隔离前基线：与旧 runProcess 相同的启动方式（继承环境，只补 PYTHONPATH）

    private List<PointSnapshot> runPreIsolationReplica(
            String sourceText,
            List<Map<String, String>> bars,
            Map<String, Object> params,
            List<String> seriesKeys,
            Integer limit) throws Exception {
        // 找不到生产模块时明确跳过（与 ChartPythonClientTest 的候选序一致的共享解析）
        Path pythonPath = PythonWorkerEnvironments.resolvePythonPath();
        assumeTrue(pythonPath != null, "runtime/python tradepulse_runtime not found");

        ProcessBuilder pb =
                new ProcessBuilder("python3", "-m", "tradepulse_runtime.indicator_compute");
        pb.redirectErrorStream(false);
        // 与旧实现一致：其余环境变量原样继承，仅设置 PYTHONPATH
        pb.environment().put("PYTHONPATH", pythonPath.toAbsolutePath().toString());

        Map<String, Object> payload = new LinkedHashMap<>();
        payload.put("mode", "compute");
        payload.put("sourceText", sourceText);
        payload.put("bars", bars);
        payload.put("params", params);
        payload.put("seriesKeys", seriesKeys);
        payload.put("limit", limit);

        Process process = pb.start();
        try (OutputStream stdin = process.getOutputStream()) {
            stdin.write(MAPPER.writeValueAsBytes(payload));
        }
        CompletableFuture<String> stdout = CompletableFuture.supplyAsync(() -> {
            try {
                return new String(process.getInputStream().readAllBytes(), StandardCharsets.UTF_8);
            } catch (Exception ex) {
                return "";
            }
        });
        CompletableFuture<String> stderr = CompletableFuture.supplyAsync(() -> {
            try {
                return new String(process.getErrorStream().readAllBytes(), StandardCharsets.UTF_8);
            } catch (Exception ex) {
                return "";
            }
        });
        boolean finished = process.waitFor(120, TimeUnit.SECONDS);
        String std = stdout.get(30, TimeUnit.SECONDS);
        String err = stderr.get(30, TimeUnit.SECONDS);
        assertThat(finished).as("基线子进程超时 stderr=%s", err).isTrue();
        assertThat(process.exitValue()).as("基线子进程退出码 stderr=%s", err).isZero();

        // 与 IndicatorRuntimeClient.parsePoints 相同的解析方式（asString 规范化）
        JsonNode points = MAPPER.readTree(std).get("points");
        List<PointSnapshot> result = new ArrayList<>();
        if (points != null && points.isArray()) {
            for (JsonNode item : points) {
                Map<String, String> values = new LinkedHashMap<>();
                for (Map.Entry<String, JsonNode> entry : item.path("values").properties()) {
                    values.put(entry.getKey(), entry.getValue().asString(""));
                }
                result.add(new PointSnapshot(item.path("openTime").asString(""), values));
            }
        }
        return result;
    }

    // ------------------------------------------------------------------

    /** closes = 10..49 的确定性日线 bar（与 CustomIndicatorApiTest 的种子同形）。 */
    private static List<Map<String, String>> bars(int count) {
        List<Map<String, String>> bars = new ArrayList<>(count);
        for (int i = 0; i < count; i++) {
            String close = String.valueOf(10 + i);
            String openTime = "2026-07-" + String.format("%02d", 1 + i) + "T00:00:00Z";
            Map<String, String> bar = new LinkedHashMap<>();
            bar.put("openTime", openTime);
            bar.put("closeTime", "2026-07-" + String.format("%02d", 1 + i) + "T23:59:59Z");
            bar.put("open", close);
            bar.put("high", close);
            bar.put("low", close);
            bar.put("close", close);
            bar.put("volume", "1000");
            bars.add(bar);
        }
        return bars;
    }

    private record PointSnapshot(String openTime, Map<String, String> values) {}
}
