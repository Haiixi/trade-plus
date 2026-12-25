package com.tradepulse.chart.service;

import java.io.OutputStream;
import java.net.InetAddress;
import java.net.InetSocketAddress;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.concurrent.atomic.AtomicInteger;

import com.sun.net.httpserver.HttpServer;

import com.tradepulse.chart.service.ChartPythonClient.ComputeRequest;
import com.tradepulse.config.PythonWorkerEnvironments;
import com.tradepulse.config.TradePulseProperties;
import com.tradepulse.indicator.service.IndicatorRuntimeClient;

import tools.jackson.databind.json.JsonMapper;

/**
 * 环境隔离探针（仅测试使用）：在受控子 JVM 里直接调用生产的
 * {@link IndicatorRuntimeClient}（HTTP 关闭 → 本地子进程通道）与 {@link ChartPythonClient}，
 * 本地计算入口经 TRADEPULSE_PYTHON_PATH 指向的假 tradepulse_runtime 包（可信探针——只把
 * 「哪些环境键存在」写成布尔值并输出最小合法响应）。结果按约定写到 reportDir 下的文件，
 * 由父 JVM 断言。本类绝不读取或打印任何环境变量的取值，只输出键是否存在。
 *
 * <p>用法：{@code java ChartWorkerEnvProbeMain <probe|http|timeout> <reportDir>}。
 * 子 JVM 的环境由父测试注入（平台基础项 + 合成标志 + TRADEPULSE_PYTHON_PATH）。
 */
final class ChartWorkerEnvProbeMain {

    private static final JsonMapper MAPPER = JsonMapper.builder().build();

    /** 探针用的最小 v1 指标源码：假模块忽略内容，仅需可序列化。 */
    private static final String PROBE_SOURCE = "PROBE";

    private ChartWorkerEnvProbeMain() {}

    public static void main(String[] args) {
        String mode = args.length > 0 ? args[0] : "";
        String reportDir = args.length > 1 ? args[1] : ".";
        try {
            switch (mode) {
                case "probe" -> runProbe(reportDir);
                case "http" -> runHttp(reportDir);
                case "timeout" -> runTimeout(reportDir);
                default -> throw new IllegalArgumentException("unknown mode: " + mode);
            }
        } catch (Throwable t) {
            // 失败信息只含异常类名与消息（无环境取值），供父 JVM 诊断。
            try {
                Files.writeString(
                        Path.of(reportDir, "child-error.txt"),
                        t.getClass().getName() + ": " + t.getMessage(),
                        StandardCharsets.UTF_8);
            } catch (Exception ignored) {
                // 报告写不进去时以非零退出码暴露失败
            }
            System.exit(1);
        }
    }

    // ------------------------------------------------------------------
    // mode=probe：v1 本地 worker + v2 策略 worker + 阳性对照

    private static void runProbe(String reportDir) throws Exception {
        Path report = Path.of(reportDir);
        // 1) v1 既有指标 worker：HTTP 关闭 → 本地子进程，白名单环境
        IndicatorRuntimeClient client = localClient();
        var outcome = client.compute(
                PROBE_SOURCE,
                bars(12),
                Map.of(
                        "__probe_channel", "indicator-local",
                        "__probe_report", report.resolve("indicator-local.json").toString()),
                List.of("sma"),
                10);
        writeOutcome(report.resolve("indicator-local-outcome.json"),
                outcome.error() == null, outcome.error());

        // 2) v2 策略 worker：ChartPythonClient（同样只经白名单环境）
        ChartPythonClient chartClient = new ChartPythonClient(MAPPER, 30);
        var chartOutcome = chartClient.compute(new ComputeRequest(
                PROBE_SOURCE,
                Map.of(
                        "__probe_channel", "chart-local",
                        "__probe_report", report.resolve("chart-local.json").toString()),
                null,
                0,
                0,
                bars(2)));
        writeOutcome(report.resolve("chart-local-outcome.json"),
                chartOutcome.isOk(), chartOutcome.message());

        // 3) 阳性对照：与隔离前一致的启动方式（继承父 JVM 环境，只补 PYTHONPATH）——
        //    同一解释器、同一假模块；能检出标志才算探针可信。
        Path probeDir = PythonWorkerEnvironments.resolvePythonPath();
        ProcessBuilder pb = new ProcessBuilder("python3", "-m", "tradepulse_runtime.indicator_compute");
        pb.redirectErrorStream(false);
        pb.environment().put("PYTHONPATH", probeDir.toAbsolutePath().toString());
        Map<String, Object> payload = new LinkedHashMap<>();
        payload.put("mode", "compute");
        payload.put("sourceText", PROBE_SOURCE);
        payload.put("bars", bars(2));
        payload.put("params", Map.of(
                "__probe_channel", "positive-control",
                "__probe_report", report.resolve("positive-control.json").toString()));
        payload.put("seriesKeys", List.of("sma"));
        payload.put("limit", 10);
        Process process = pb.start();
        try (OutputStream stdin = process.getOutputStream()) {
            stdin.write(MAPPER.writeValueAsBytes(payload));
        }
        String stdout = new String(process.getInputStream().readAllBytes(), StandardCharsets.UTF_8);
        String stderr = new String(process.getErrorStream().readAllBytes(), StandardCharsets.UTF_8);
        boolean finished = process.waitFor(60, java.util.concurrent.TimeUnit.SECONDS);
        boolean ok = finished && process.exitValue() == 0 && stdout.contains("\"status\"");
        writeOutcome(report.resolve("positive-control-outcome.json"), ok,
                ok ? null : "positive control failed (stdout=" + stdout.length() + " bytes)");
    }

    // ------------------------------------------------------------------
    // mode=http：配置通用 Runtime 时的 HTTP 通道 + 两种回退

    private static void runHttp(String reportDir) throws Exception {
        Path report = Path.of(reportDir);
        List<Map<String, Object>> captured = new ArrayList<>();
        AtomicInteger counter = new AtomicInteger();
        HttpServer server = HttpServer.create(
                new InetSocketAddress(InetAddress.getLoopbackAddress(), 0), 0);
        server.createContext("/v1/indicators/compute", exchange -> {
            int call = counter.incrementAndGet();
            String body = new String(exchange.getRequestBody().readAllBytes(), StandardCharsets.UTF_8);
            Map<String, Object> record = new LinkedHashMap<>();
            record.put("method", exchange.getRequestMethod());
            record.put("path", exchange.getRequestURI().getPath());
            record.put("headers", exchange.getRequestHeaders());
            record.put("body", body);
            captured.add(record);
            byte[] resp;
            int status;
            if (call == 2) {
                // 第二次调用：异常状态 → 触发本地回退
                status = 500;
                resp = "{\"message\":\"synthetic failure\"}".getBytes(StandardCharsets.UTF_8);
            } else {
                status = 200;
                resp = "{\"points\": []}".getBytes(StandardCharsets.UTF_8);
            }
            exchange.getResponseHeaders().set("Content-Type", "application/json");
            exchange.sendResponseHeaders(status, resp.length);
            exchange.getResponseBody().write(resp);
            exchange.close();
        });
        server.start();
        int port = server.getAddress().getPort();
        TradePulseProperties props = new TradePulseProperties(
                null,
                new TradePulseProperties.PythonRuntime("http://127.0.0.1:" + port),
                null, null, null, null, null, null);
        IndicatorRuntimeClient client = new IndicatorRuntimeClient(props, 30);

        // 1) HTTP 通道：成功响应
        var viaHttp = client.compute(
                PROBE_SOURCE, bars(12), probeParams(report, "http-ok"), List.of("sma"), 10);
        // 2) HTTP 500 → 回退本地 worker（隔离探针写 http-fallback-500.json）
        var fallback500 = client.compute(
                PROBE_SOURCE, bars(12), probeParams(report, "http-fallback-500"), List.of("sma"), 10);
        // 3) HTTP 不可达（服务已停）→ 回退本地 worker（隔离探针写 http-fallback-dead.json）
        server.stop(0);
        var fallbackDead = client.compute(
                PROBE_SOURCE, bars(12), probeParams(report, "http-fallback-dead"), List.of("sma"), 10);

        Map<String, Object> summary = new LinkedHashMap<>();
        summary.put("httpRequestsCaptured", captured.size());
        summary.put("httpOk_ok", viaHttp.error() == null);
        summary.put("fallback500_ok", fallback500.error() == null);
        summary.put("fallback500_upstream", fallback500.upstream());
        summary.put("fallbackDead_ok", fallbackDead.error() == null);
        summary.put("fallbackDead_upstream", fallbackDead.upstream());
        Files.write(report.resolve("http-summary.json"), MAPPER.writeValueAsBytes(summary));
        Files.write(report.resolve("http-requests.json"), MAPPER.writeValueAsBytes(captured));
    }

    // ------------------------------------------------------------------
    // mode=timeout：永不退出的假模块必须被强制结束

    private static void runTimeout(String reportDir) throws Exception {
        Path report = Path.of(reportDir);
        // 进程超时设为 2s（生产默认 30s，测试用构造参数收紧）
        IndicatorRuntimeClient client = localClient(2);
        Path pidFile = report.resolve("hang.pid");
        Map<String, Object> hangParams = Map.of(
                "__probe_hang", true,
                "__probe_pid_file", pidFile.toString(),
                "__probe_report", report.resolve("timeout-report.json").toString());
        long start = System.nanoTime();
        var outcome = client.compute(PROBE_SOURCE, bars(2), hangParams, List.of("sma"), 10);
        long elapsedMillis = (System.nanoTime() - start) / 1_000_000;

        boolean timedOut = outcome.error() != null
                && outcome.upstream()
                && outcome.error().contains("timed out");

        // 真实进程终止证据：假模块写入自身 pid，超时后该 pid 必须不再存活。
        boolean pidTerminated = false;
        String pid = Files.readString(pidFile, StandardCharsets.UTF_8).trim();
        for (int i = 0; i < 100 && !pidTerminated; i++) {
            pidTerminated = ProcessHandle.of(Long.parseLong(pid)).map(h -> !h.isAlive()).orElse(true);
            if (!pidTerminated) {
                Thread.sleep(100);
            }
        }

        // 超时后客户端仍可用，且回归调用的隔离探针仍全 false。
        var after = client.compute(
                PROBE_SOURCE, bars(2), probeParams(report, "after-timeout"), List.of("sma"), 10);

        Map<String, Object> summary = new LinkedHashMap<>();
        summary.put("timedOutAsUnavailable", timedOut);
        summary.put("error", outcome.error());
        summary.put("elapsedMillis", elapsedMillis);
        summary.put("pidTerminated", pidTerminated);
        summary.put("afterTimeout_ok", after.error() == null);
        Files.write(report.resolve("timeout-summary.json"), MAPPER.writeValueAsBytes(summary));
    }

    // ------------------------------------------------------------------
    // helpers

    private static IndicatorRuntimeClient localClient() {
        return localClient(30);
    }

    private static IndicatorRuntimeClient localClient(long processTimeoutSeconds) {
        // baseUrl=null → HTTP 通道关闭，强制本地子进程分支
        TradePulseProperties props = new TradePulseProperties(
                null, new TradePulseProperties.PythonRuntime(null), null, null, null, null, null, null);
        return new IndicatorRuntimeClient(props, processTimeoutSeconds);
    }

    private static Map<String, Object> probeParams(Path report, String channel) {
        return Map.of(
                "__probe_channel", channel,
                "__probe_report", report.resolve(channel + ".json").toString());
    }

    private static void writeOutcome(Path file, boolean ok, String error) throws Exception {
        Map<String, Object> outcome = new LinkedHashMap<>();
        outcome.put("ok", ok);
        outcome.put("error", error);
        Files.write(file, MAPPER.writeValueAsBytes(outcome));
    }

    private static List<Map<String, String>> bars(int count) {
        List<Map<String, String>> bars = new ArrayList<>();
        for (int i = 0; i < count; i++) {
            Map<String, String> bar = new LinkedHashMap<>();
            bar.put("openTime", "2026-09-01T00:0" + (i % 6) + ":00Z");
            bar.put("closeTime", "2026-09-01T00:0" + (i % 6) + ":59Z");
            bar.put("open", "100");
            bar.put("high", "101");
            bar.put("low", "99");
            bar.put("close", "100");
            bar.put("volume", "1000");
            bars.add(bar);
        }
        return bars;
    }
}
