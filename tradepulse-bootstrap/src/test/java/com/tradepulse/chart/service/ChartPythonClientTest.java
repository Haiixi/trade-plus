package com.tradepulse.chart.service;

import static org.assertj.core.api.Assertions.assertThat;

import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.time.Duration;
import java.time.Instant;
import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.Random;

import org.junit.jupiter.api.BeforeAll;
import org.junit.jupiter.api.Test;

import com.tradepulse.chart.service.ChartPythonClient;
import com.tradepulse.chart.service.ChartPythonClient.ComputeOutcome;
import com.tradepulse.chart.service.ChartPythonClient.ComputeRequest;
import com.tradepulse.chart.service.ChartPythonClient.ValidateOutcome;

import tools.jackson.databind.JsonNode;
import tools.jackson.databind.json.JsonMapper;

/** ChartPythonClient 单测：白名单环境、参考策略校验/计算、超时与用户错误通道。 */
class ChartPythonClientTest {

    private static final JsonMapper JSON = JsonMapper.builder().build();

    /** 与 IndicatorRuntimeClient.resolvePythonPath 相同的候选序（测试 JVM 的 user.dir = 模块目录）。 */
    private static String referenceSource;

    @BeforeAll
    static void loadReferenceSource() throws Exception {
        Path[] candidates =
                new Path[] {
                    Path.of("runtime", "python", "tradepulse_runtime", "chart_scripts",
                            "supertrend_special_patterns.py"),
                    Path.of("..", "runtime", "python", "tradepulse_runtime", "chart_scripts",
                            "supertrend_special_patterns.py"),
                    Path.of("..", "..", "runtime", "python", "tradepulse_runtime", "chart_scripts",
                            "supertrend_special_patterns.py")
                };
        for (Path candidate : candidates) {
            if (Files.exists(candidate)) {
                referenceSource = Files.readString(candidate, StandardCharsets.UTF_8);
                return;
            }
        }
        throw new IllegalStateException("reference chart script not found");
    }

    private ChartPythonClient client() {
        return new ChartPythonClient(JsonMapper.builder().build(), 30);
    }

    // ------------------------------------------------------------------

    @Test
    void workerEnvironment_dropsSecretsAndAddsPythonVars() {
        Map<String, String> base = new LinkedHashMap<>();
        base.put("PATH", "/usr/bin:/bin");
        base.put("TEMP", "C:\\tmp");
        base.put("PG_DSN", "postgresql://user:secret@127.0.0.1:5432/db");
        base.put("TRADEPULSE_RUNTIME_TOKEN", "tok");
        base.put("TRADEPULSE_PYTHON_PATH", "/elsewhere");
        base.put("SPRING_DATASOURCE_PASSWORD", "secret");
        base.put("LANG", "en_US.UTF-8");

        Map<String, String> env = client().workerEnvironment(base);

        assertThat(env).containsEntry("PATH", "/usr/bin:/bin");
        assertThat(env).containsEntry("TEMP", "C:\\tmp");
        assertThat(env).containsEntry("LANG", "en_US.UTF-8");
        assertThat(env).containsKey("PYTHONPATH");
        assertThat(env.get("PYTHONPATH")).endsWith("runtime" + java.io.File.separator + "python");
        assertThat(env).containsEntry("PYTHONIOENCODING", "utf-8");
        assertThat(env).containsEntry("PYTHONUTF8", "1");
        assertThat(env).containsEntry("PYTHONDONTWRITEBYTECODE", "1");
        // PG_DSN 与所有 TRADEPULSE_* 一律不下发
        for (String key : env.keySet()) {
            String upper = key.toUpperCase();
            assertThat(upper.startsWith("PG_")).as("key %s", key).isFalse();
            assertThat(upper.startsWith("TRADEPULSE_")).as("key %s", key).isFalse();
            assertThat(upper).as("key %s", key).doesNotContain("DATASOURCE");
        }
    }

    @Test
    void validate_referenceStudy_returnsMetaWithSeriesFillsAndCapabilities() {
        ValidateOutcome outcome = client().validate(referenceSource);
        assertThat(outcome.isOk()).as("message=%s", outcome.message()).isTrue();
        JsonNode meta = outcome.meta();
        assertThat(meta.path("kind").asString()).isEqualTo("strategy");
        assertThat(meta.path("warmup").asInt()).isEqualTo(120);
        assertThat(meta.path("overlay").asBoolean()).isTrue();

        List<String> seriesIds = new ArrayList<>();
        meta.path("series").forEach(s -> seriesIds.add(s.path("id").asString()));
        assertThat(seriesIds).containsExactly("bull", "bear", "hl2");

        List<String> fillIds = new ArrayList<>();
        meta.path("fills").forEach(f -> fillIds.add(f.path("id").asString()));
        assertThat(fillIds).containsExactly("bullFill", "bearFill");

        List<String> caps = new ArrayList<>();
        meta.path("requiredCapabilities").forEach(c -> caps.add(c.asString()));
        assertThat(caps).contains("fillBetween", "marker", "segments", "line");
    }

    @Test
    void compute_freshOver600Bars_foldsStateAndEmitsSeriesAndEvents() {
        ChartPythonClient client = client();
        ComputeOutcome outcome =
                client.compute(new ComputeRequest(referenceSource, Map.of("factor", 6.0), null, 0, 0, bars(600)));
        assertThat(outcome.isOk()).as("message=%s", outcome.message()).isTrue();
        assertThat(outcome.consumedCount()).isEqualTo(600);
        assertThat(outcome.lastOpenTime()).isEqualTo(bars(600).get(599).get("openTime"));

        Map<String, List<ChartPythonClient.Point>> series = outcome.series();
        assertThat(series).containsKeys("bull", "bear", "hl2");
        for (List<ChartPythonClient.Point> points : series.values()) {
            assertThat(points).hasSize(600);
        }
        assertThat(series.get("bull")).anyMatch(p -> p.v() == null);
        assertThat(series.get("bear")).anyMatch(p -> p.v() == null);
        assertThat(series.get("hl2")).noneMatch(p -> p.v() == null);

        List<ChartPythonClient.Event> events = outcome.events();
        assertThat(events).isNotEmpty();
        for (ChartPythonClient.Event event : events) {
            assertThat(event.observedAt()).isEqualTo(event.confirmedAt());
            Instant anchor = Instant.parse(event.anchorTime());
            assertThat(Instant.parse(event.observedAt())).isEqualTo(anchor.plus(Duration.ofMinutes(5)));
            assertThat(event.state()).isEqualTo("confirmed");
        }
    }

    @Test
    void compute_recordObjectHistory_returnsPerBarVersionsForReplay() {
        String source =
                "META = {\n"
                        + "    \"schemaVersion\": 2,\n"
                        + "    \"kind\": \"indicator\",\n"
                        + "    \"name\": \"ob\",\n"
                        + "    \"overlay\": True,\n"
                        + "    \"warmup\": 0,\n"
                        + "    \"params\": [],\n"
                        + "    \"series\": [{\"id\": \"a\", \"kind\": \"line\", \"visible\": True}],\n"
                        + "    \"capabilities\": [\"objects\"],\n"
                        + "}\n"
                        + "\n"
                        + "def init(params):\n"
                        + "    return {}\n"
                        + "\n"
                        + "def step(ctx, state):\n"
                        + "    bar = ctx[\"bar\"]\n"
                        + "    return {\"state\": state, \"ops\": [\n"
                        + "        {\"op\": \"point\", \"layer\": \"a\", \"value\": float(bar[\"close\"]),\n"
                        + "         \"segment\": None},\n"
                        + "        {\"op\": \"object\", \"object\": {\n"
                        + "            \"id\": \"bos:test\", \"type\": \"bos\", \"label\": \"BOS\",\n"
                        + "            \"anchorTime\": bar[\"openTime\"], \"confirmTime\": bar[\"closeTime\"],\n"
                        + "            \"price\": {\"value\": float(bar[\"high\"])}, \"status\": \"confirmed\",\n"
                        + "        }},\n"
                        + "    ]}\n";
        List<Map<String, String>> bars = bars(5);
        ComputeOutcome outcome =
                client().compute(
                        new ComputeRequest(source, Map.of(), null, 0, 0, bars, true));
        assertThat(outcome.isOk()).as("message=%s", outcome.message()).isTrue();
        assertThat(outcome.objects()).hasSize(1);
        assertThat(outcome.objectHistory())
                .as("one version per bar when geometry changes")
                .hasSize(5);
        assertThat(outcome.objectHistory().get(0))
                .containsEntry("id", "bos:test")
                .containsEntry("at", bars.get(0).get("openTime"));
        assertThat(outcome.objectHistory().get(4))
                .containsEntry("at", bars.get(4).get("openTime"));
    }

    @Test
    void compute_runawayStep_timesOutAsUnavailable_andClientStaysUsable() {
        ChartPythonClient client = new ChartPythonClient(JsonMapper.builder().build(), 2);
        String looping =
                "META = {\n"
                        + "    \"schemaVersion\": 2,\n"
                        + "    \"kind\": \"indicator\",\n"
                        + "    \"name\": \"loop\",\n"
                        + "    \"overlay\": False,\n"
                        + "    \"warmup\": 0,\n"
                        + "    \"params\": [],\n"
                        + "    \"series\": [{\"id\": \"a\", \"kind\": \"line\", \"visible\": True}],\n"
                        + "}\n"
                        + "\n"
                        + "def init(params):\n"
                        + "    return {}\n"
                        + "\n"
                        + "def step(ctx, state):\n"
                        + "    while True:\n"
                        + "        pass\n";
        long start = System.nanoTime();
        ComputeOutcome outcome =
                client.compute(new ComputeRequest(looping, Map.of(), null, 0, 0, bars(5)));
        long elapsedMillis = (System.nanoTime() - start) / 1_000_000;
        assertThat(outcome.isUnavailable()).as("message=%s", outcome.message()).isTrue();
        // 2s 的 worker 超时先于 Python 内置 10s dry-run 超时生效
        assertThat(elapsedMillis).isBetween(1_000L, 20_000L);

        // 超时杀进程后，下一次调用仍然成功（无泄漏/串扰）
        ValidateOutcome next = client.validate(referenceSource);
        assertThat(next.isOk()).as("message=%s", next.message()).isTrue();
    }

    @Test
    void compute_userErrorSource_carriesPythonMessage() {
        String broken =
                "META = {\n"
                        + "    \"schemaVersion\": 2,\n"
                        + "    \"kind\": \"indicator\",\n"
                        + "    \"name\": \"boom\",\n"
                        + "    \"overlay\": False,\n"
                        + "    \"warmup\": 0,\n"
                        + "    \"params\": [],\n"
                        + "    \"series\": [{\"id\": \"a\", \"kind\": \"line\", \"visible\": True}],\n"
                        + "}\n"
                        + "\n"
                        + "def init(params):\n"
                        + "    return {}\n"
                        + "\n"
                        + "def step(ctx, state):\n"
                        + "    raise ValueError(\"boom\")\n";
        ComputeOutcome outcome =
                client().compute(new ComputeRequest(broken, Map.of(), null, 0, 0, bars(5)));
        assertThat(outcome.isUserError()).as("message=%s", outcome.message()).isTrue();
        assertThat(outcome.message()).contains("boom");
    }

    // ------------------------------------------------------------------

    /** 5 分钟 bar，带趋势摆动与噪声（足够触发超级趋势翻转与事件）。 */
    private static List<Map<String, String>> bars(int count) {
        Random random = new Random(42);
        Instant base = Instant.parse("2026-09-01T00:00:00Z");
        List<Map<String, String>> bars = new ArrayList<>(count);
        double price = 100.0;
        for (int i = 0; i < count; i++) {
            double target = 100 + 35 * Math.sin(i * Math.PI / 30.0);
            double open = price;
            price = Math.max(1.0, price + (target - price) * 0.35 + (random.nextDouble() - 0.5) * 6);
            double close = price;
            double high = Math.max(open, close) + random.nextDouble() * 2.0;
            double low = Math.min(open, close) - random.nextDouble() * 2.0;
            Instant openTime = base.plusSeconds(i * 300L);
            Map<String, String> bar = new LinkedHashMap<>();
            bar.put("openTime", format(openTime));
            bar.put("closeTime", format(openTime.plusSeconds(300)));
            bar.put("open", fmt(open));
            bar.put("high", fmt(high));
            bar.put("low", fmt(low));
            bar.put("close", fmt(close));
            bar.put("volume", fmt(1000 + random.nextDouble() * 500));
            bars.add(bar);
        }
        return bars;
    }

    private static String format(Instant instant) {
        return java.time.format.DateTimeFormatter.ofPattern("yyyy-MM-dd'T'HH:mm:ss'Z'")
                .withZone(java.time.ZoneOffset.UTC)
                .format(instant);
    }

    private static String fmt(double value) {
        return java.math.BigDecimal.valueOf(value).toPlainString();
    }
}
