package com.tradepulse.indicator.service;

import java.io.IOException;
import java.io.InputStream;
import java.io.OutputStream;
import java.net.URI;
import java.net.http.HttpClient;
import java.net.http.HttpRequest;
import java.net.http.HttpResponse;
import java.nio.charset.StandardCharsets;
import java.time.Duration;
import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.Optional;
import java.util.concurrent.TimeUnit;

import org.springframework.beans.factory.annotation.Value;
import org.springframework.stereotype.Component;

import com.tradepulse.config.PythonWorkerEnvironments;
import com.tradepulse.config.TradePulseProperties;
import com.tradepulse.indicator.dto.response.CustomIndicatorSeriesResponse.Point;

import tools.jackson.databind.JsonNode;
import tools.jackson.databind.json.JsonMapper;

/**
 * Java → Python Runtime 通道：自定义指标校验与计算。两级策略与 DialectTranspileClient 一致
 * —— FastAPI HTTP 优先，不可达时子进程 stdin/stdout 兜底。本地子进程分支与 v2 图表策略
 * worker（ChartPythonClient）共用同一份环境白名单（{@link PythonWorkerEnvironments}）：
 * 先清空再灌白名单，数据库口令与交易命名空间变量永不进入 worker 进程；超时未退出的
 * worker 会被强制结束并按不可用返回。
 */
@Component
public class IndicatorRuntimeClient {

    private static final Duration HTTP_TIMEOUT = Duration.ofSeconds(20);

    private final TradePulseProperties properties;
    private final long processTimeoutSeconds;
    private final JsonMapper jsonMapper = JsonMapper.builder().build();
    private final HttpClient httpClient =
            HttpClient.newBuilder().connectTimeout(HTTP_TIMEOUT).build();

    public IndicatorRuntimeClient(
            TradePulseProperties properties,
            @Value("${tradepulse.indicator-runtime.process-timeout-seconds:30}")
                    long processTimeoutSeconds) {
        this.properties = properties;
        this.processTimeoutSeconds = processTimeoutSeconds;
    }

    public ValidateOutcome validate(String sourceText) {
        Optional<ValidateOutcome> http = tryHttpValidate(sourceText);
        if (http.isPresent()) {
            return http.get();
        }
        return processValidate(sourceText);
    }

    /**
     * 方言指标源码 → 自定义指标 Python 源码（不落库；产物已过沙箱试跑）。
     *
     * @return 转译结果：ok=true 时 sourceText/warnings/meta 有效
     */
    public TranspileOutcome transpile(String dialect, String sourceText) {
        Optional<TranspileOutcome> http = tryHttpTranspile(dialect, sourceText);
        if (http.isPresent()) {
            return http.get();
        }
        return processTranspile(dialect, sourceText);
    }

    /**
     * @return 计算出的点列表；失败时 error 非空、points 为 null（区别于合法的空列表）。
     */
    /**
     * 同一次收盘通知会把同一条 v1 指标的计算扇出到多个会话（AC-11）。
     * 源码、参数、序列键与窗口内每根 bar 的值完全一致时，复用最近几秒的结果：
     * 只缓存成功结果，键里带全部输入，因此数据修订（值变化）一定 miss。
     */
    private final Map<String, CachedCompute> computeCache =
            new java.util.LinkedHashMap<>(16, 0.75f, true) {
                @Override
                protected boolean removeEldestEntry(Map.Entry<String, CachedCompute> eldest) {
                    return size() > 32;
                }
            };

    private record CachedCompute(ComputeOutcome outcome, long atMillis) {}

    private static final long COMPUTE_CACHE_TTL_MILLIS = 5000;

    public ComputeOutcome compute(
            String sourceText,
            List<Map<String, String>> bars,
            Map<String, Object> params,
            List<String> seriesKeys,
            Integer limit) {
        String cacheKey = computeCacheKey(sourceText, bars, params, seriesKeys, limit);
        ComputeOutcome cached = takeCached(cacheKey);
        if (cached != null) {
            return cached;
        }
        Optional<ComputeOutcome> http = tryHttpCompute(sourceText, bars, params, seriesKeys, limit);
        ComputeOutcome outcome = http.isPresent()
                ? http.get()
                : processCompute(sourceText, bars, params, seriesKeys, limit);
        // 只在有结果时缓存（错误不缓存，避免把一次上游抖动放大成 5 秒）
        if (outcome.error() == null && outcome.points() != null) {
            putCached(cacheKey, outcome);
        }
        return outcome;
    }

    /**
     * 缓存键：不序列化整段 JSON（2,000 根的 Jackson 序列化本身就要 100+ms，比缓存省的还多），
     * 改为对源码/参数/序列键与每根 bar 的字段做流式内容哈希——仍然覆盖全部输入，
     * 任何一根 bar 的值变化都会改键。
     */
    private String computeCacheKey(
            String sourceText,
            List<Map<String, String>> bars,
            Map<String, Object> params,
            List<String> seriesKeys,
            Integer limit) {
        long hash = 0xcbf29ce484222325L;
        hash = mix(hash, sourceText == null ? 0 : sourceText.hashCode());
        hash = mix(hash, params == null ? 0 : params.hashCode());
        hash = mix(hash, seriesKeys == null ? 0 : seriesKeys.hashCode());
        hash = mix(hash, limit == null ? 0 : limit.longValue());
        hash = mix(hash, bars == null ? 0 : bars.size());
        if (bars != null) {
            for (Map<String, String> bar : bars) {
                for (String field : BAR_FIELDS) {
                    String value = bar.get(field);
                    hash = mix(hash, value == null ? 0 : value.hashCode());
                }
            }
        }
        return Long.toHexString(hash);
    }

    private static final String[] BAR_FIELDS = {"openTime", "closeTime", "open", "high", "low", "close", "volume"};

    private static long mix(long hash, long value) {
        hash ^= value;
        return hash * 0x100000001b3L;
    }

    private ComputeOutcome takeCached(String cacheKey) {
        if (cacheKey == null) {
            return null;
        }
        long now = System.currentTimeMillis();
        synchronized (computeCache) {
            CachedCompute cached = computeCache.get(cacheKey);
            if (cached == null) {
                return null;
            }
            if (now - cached.atMillis() > COMPUTE_CACHE_TTL_MILLIS) {
                computeCache.remove(cacheKey);
                return null;
            }
            return cached.outcome();
        }
    }

    private void putCached(String cacheKey, ComputeOutcome outcome) {
        if (cacheKey == null) {
            return;
        }
        synchronized (computeCache) {
            computeCache.put(cacheKey, new CachedCompute(outcome, System.currentTimeMillis()));
        }
    }

    // ------------------------------------------------------------------
    // HTTP channel

    private Optional<ValidateOutcome> tryHttpValidate(String sourceText) {
        String base = properties.pythonRuntime().baseUrl();
        if (base == null || base.isBlank()) {
            return Optional.empty();
        }
        try {
            JsonNode body = postJson(trimSlash(base) + "/v1/indicators/validate",
                    Map.of("sourceText", sourceText, "contractVersion", "1"));
            return Optional.of(parseValidate(body));
        } catch (Exception ex) {
            return Optional.empty();
        }
    }

    private Optional<ComputeOutcome> tryHttpCompute(
            String sourceText,
            List<Map<String, String>> bars,
            Map<String, Object> params,
            List<String> seriesKeys,
            Integer limit) {
        String base = properties.pythonRuntime().baseUrl();
        if (base == null || base.isBlank()) {
            return Optional.empty();
        }
        Map<String, Object> body = new LinkedHashMap<>();
        body.put("sourceText", sourceText);
        body.put("bars", bars);
        body.put("params", params);
        body.put("seriesKeys", seriesKeys);
        if (limit != null) {
            body.put("limit", limit);
        }
        body.put("contractVersion", "1");
        try {
            JsonNode node = postJson(trimSlash(base) + "/v1/indicators/compute", body);
            return Optional.of(ComputeOutcome.ok(parsePoints(node.get("points"))));
        } catch (RuntimeRequestException ex) {
            return Optional.of(ComputeOutcome.userError(ex.getMessage()));
        } catch (Exception ex) {
            return Optional.empty();
        }
    }

    public record ChartTranspileOutcome(boolean ok, String error, String sourceText, boolean upstream) {
        static ChartTranspileOutcome failed(String error) {
            return new ChartTranspileOutcome(false, error, null, false);
        }

        static ChartTranspileOutcome unavailable(String error) {
            return new ChartTranspileOutcome(false, error, null, true);
        }
    }

    /**
     * Pine v5 策略原稿 → 图表策略脚本（AC-06）。纯静态转译，只走 HTTP 通道：
     * 转译器在 Runtime 里，Java 侧不重复实现；不可达按基础设施故障返回。
     */
    public ChartTranspileOutcome transpileChartStrategy(String sourceText) {
        String base = properties.pythonRuntime().baseUrl();
        if (base == null || base.isBlank()) {
            return ChartTranspileOutcome.unavailable("python runtime is not configured");
        }
        try {
            JsonNode node = postJson(trimSlash(base) + "/v1/chart-strategy/transpile",
                    Map.of("sourceText", sourceText, "contractVersion", "1"));
            String status = node.path("status").asString("");
            if ("OK".equals(status)) {
                String generated = node.path("sourceText").asString("");
                if (generated.isBlank()) {
                    return ChartTranspileOutcome.failed("transpiler returned no sourceText");
                }
                return new ChartTranspileOutcome(true, null, generated, false);
            }
            String error = node.path("error").asString("strategy transpilation failed");
            return ChartTranspileOutcome.failed(error);
        } catch (RuntimeRequestException ex) {
            return ChartTranspileOutcome.failed(ex.getMessage());
        } catch (Exception ex) {
            return ChartTranspileOutcome.unavailable("chart strategy transpiler unavailable");
        }
    }

    private JsonNode postJson(String url, Map<String, Object> body) throws Exception {
        HttpRequest.Builder builder =
                HttpRequest.newBuilder(URI.create(url))
                        .timeout(HTTP_TIMEOUT)
                        .header("Content-Type", "application/json");
        String token = System.getenv("TRADEPULSE_RUNTIME_TOKEN");
        if (token != null && !token.isBlank()) {
            builder.header("X-Runtime-Token", token);
        }
        HttpRequest request =
                builder.POST(HttpRequest.BodyPublishers.ofString(
                        jsonMapper.writeValueAsString(body)))
                        .build();
        HttpResponse<String> response =
                httpClient.send(request, HttpResponse.BodyHandlers.ofString());
        if (response.statusCode() >= 200 && response.statusCode() < 300) {
            return jsonMapper.readTree(response.body());
        }
        if (response.statusCode() == 400) {
            throw new RuntimeRequestException(extractMessage(response.body()));
        }
        // reached but unexpected — fall through to process channel
        throw new RuntimeUnavailableException();
    }

    // ------------------------------------------------------------------
    // Subprocess channel (python3 -m tradepulse_runtime.indicator_compute)

    private Optional<TranspileOutcome> tryHttpTranspile(String dialect, String sourceText) {
        String base = properties.pythonRuntime().baseUrl();
        if (base == null || base.isBlank()) {
            return Optional.empty();
        }
        try {
            JsonNode node = postJson(
                    trimSlash(base) + "/v1/indicators/transpile",
                    Map.of("sourceText", sourceText, "dialect", dialect, "contractVersion", "1"));
            return Optional.of(parseTranspile(node));
        } catch (Exception ex) {
            return Optional.empty();
        }
    }

    private TranspileOutcome processTranspile(String dialect, String sourceText) {
        Map<String, Object> payload =
                Map.of("mode", "transpile", "sourceText", sourceText, "dialect", dialect);
        ProcessResult result = runProcess(payload);
        if (result.error() != null) {
            return TranspileOutcome.failed(result.error());
        }
        try {
            return parseTranspile(jsonMapper.readTree(result.stdout()));
        } catch (Exception ex) {
            return TranspileOutcome.failed("indicator runtime unavailable: " + ex.getMessage());
        }
    }

    private static TranspileOutcome parseTranspile(JsonNode node) {
        String status = node.path("status").asString("");
        if (!"OK".equalsIgnoreCase(status)) {
            return TranspileOutcome.failed(node.path("error").asString("transpile failed"));
        }
        return new TranspileOutcome(
                true,
                null,
                node.path("sourceText").asString(""),
                parseStringList(node.path("warnings")));
    }

    private static List<String> parseStringList(JsonNode array) {
        List<String> out = new ArrayList<>();
        if (array != null && array.isArray()) {
            for (JsonNode item : array) {
                out.add(item.asString(""));
            }
        }
        return out;
    }

    private ValidateOutcome processValidate(String sourceText) {
        Map<String, Object> payload =
                Map.of("mode", "validate", "sourceText", sourceText);
        ProcessResult result = runProcess(payload);
        if (result.error() != null) {
            return ValidateOutcome.failed(result.error());
        }
        try {
            return parseValidate(jsonMapper.readTree(result.stdout()));
        } catch (Exception ex) {
            return ValidateOutcome.failed("indicator runtime unavailable: " + ex.getMessage());
        }
    }

    private ComputeOutcome processCompute(
            String sourceText,
            List<Map<String, String>> bars,
            Map<String, Object> params,
            List<String> seriesKeys,
            Integer limit) {
        Map<String, Object> payload = new LinkedHashMap<>();
        payload.put("mode", "compute");
        payload.put("sourceText", sourceText);
        payload.put("bars", bars);
        payload.put("params", params);
        payload.put("seriesKeys", seriesKeys);
        if (limit != null) {
            payload.put("limit", limit);
        }
        ProcessResult result = runProcess(payload);
        if (result.error() != null) {
            return result.upstream()
                    ? ComputeOutcome.upstreamError(result.error())
                    : ComputeOutcome.userError(result.error());
        }
        try {
            JsonNode node = jsonMapper.readTree(result.stdout());
            return ComputeOutcome.ok(parsePoints(node.get("points")));
        } catch (Exception ex) {
            return ComputeOutcome.upstreamError("indicator runtime unavailable: " + ex.getMessage());
        }
    }

    /** 只读策略源 → 图表信号（AC-05）：在可终止的 worker 进程里跑 on_bar，返回 side 序列与事件。 */
    public StrategySignalsOutcome computeStrategySignals(
            String sourceText, List<Map<String, String>> bars, Map<String, Object> params, int warmup) {
        Map<String, Object> payload = new LinkedHashMap<>();
        payload.put("mode", "strategy_signals");
        payload.put("sourceText", sourceText);
        payload.put("bars", bars);
        payload.put("params", params == null ? Map.of() : params);
        payload.put("warmup", warmup);
        ProcessResult result = runProcess(payload);
        if (result.error() != null) {
            return new StrategySignalsOutcome(null, null, result.error(), result.upstream());
        }
        try {
            JsonNode node = jsonMapper.readTree(result.stdout());
            List<Map<String, Object>> points = new ArrayList<>();
            for (JsonNode point : node.path("points")) {
                Map<String, Object> row = new LinkedHashMap<>();
                row.put("openTime", point.path("openTime").asString(""));
                Map<String, Object> values = new LinkedHashMap<>();
                values.put("side", point.path("values").path("side").asInt(0));
                row.put("values", values);
                points.add(row);
            }
            List<Map<String, Object>> events = new ArrayList<>();
            for (JsonNode event : node.path("events")) {
                Map<String, Object> row = new LinkedHashMap<>();
                row.put("kind", event.path("kind").asString(""));
                row.put("anchorTime", event.path("anchorTime").asString(""));
                events.add(row);
            }
            return new StrategySignalsOutcome(points, events, null, false);
        } catch (Exception ex) {
            return new StrategySignalsOutcome(
                    null, null, "indicator runtime unavailable: " + ex.getMessage(), true);
        }
    }

    /** 只读策略信号结果：points 与 events 至少有一个非空；error 非空表示失败。 */
    public record StrategySignalsOutcome(
            List<Map<String, Object>> points,
            List<Map<String, Object>> events,
            String error,
            boolean upstream) {}
    private ProcessResult runProcess(Map<String, Object> payload) {
        // worker 环境与 v2 图表策略 worker（ChartPythonClient）同一白名单、同一单一来源：
        // 先清空再灌白名单，不再继承父进程环境——数据库连接串/口令与交易命名空间变量
        // （PG*、DATASOURCE 口令、TRADEPULSE_*）永不进入既有指标 worker（评审 R4 / AC-02）。
        ProcessBuilder pb =
                new ProcessBuilder("python3", "-m", "tradepulse_runtime.indicator_compute");
        pb.redirectErrorStream(false);
        Map<String, String> env = pb.environment();
        env.clear();
        env.putAll(PythonWorkerEnvironments.workerEnvironment());
        try {
            Process process = pb.start();
            try (OutputStream stdin = process.getOutputStream()) {
                stdin.write(
                        jsonMapper.writeValueAsString(payload).getBytes(StandardCharsets.UTF_8));
            }
            // 并发排干 stdout/stderr 再 waitFor：输出超过管道缓冲（~64KB）时子进程会阻塞在
            // write 上，先 waitFor 会死锁到超时（评审 P1）；同时也让永不退出的 worker 能在
            // 超时后被强制结束，而不是卡在同步 readFully 上（评审 R4：计算可终止）。
            java.util.concurrent.Future<String> stdoutFuture =
                    java.util.concurrent.CompletableFuture.supplyAsync(
                            () -> {
                                try {
                                    return readFully(process.getInputStream());
                                } catch (IOException ex) {
                                    return "";
                                }
                            });
            java.util.concurrent.Future<String> stderrFuture =
                    java.util.concurrent.CompletableFuture.supplyAsync(
                            () -> {
                                try {
                                    return readFully(process.getErrorStream());
                                } catch (IOException ex) {
                                    return "";
                                }
                            });
            boolean finished = process.waitFor(processTimeoutSeconds, TimeUnit.SECONDS);
            if (!finished) {
                process.destroyForcibly();
                process.waitFor(10, TimeUnit.SECONDS);
                return new ProcessResult(null, "indicator process timed out", true);
            }
            String stdout = stdoutFuture.get(processTimeoutSeconds, TimeUnit.SECONDS);
            String stderr = stderrFuture.get(processTimeoutSeconds, TimeUnit.SECONDS);
            if (process.exitValue() == 0) {
                return new ProcessResult(stdout, null, false);
            }
            return new ProcessResult(
                    null, extractMessage(stderr.isBlank() ? stdout : stderr), false);
        } catch (IOException | InterruptedException | java.util.concurrent.ExecutionException
                | java.util.concurrent.TimeoutException ex) {
            if (ex instanceof InterruptedException) {
                Thread.currentThread().interrupt();
            }
            return new ProcessResult(null, "indicator runtime unavailable: " + ex.getMessage(), true);
        }
    }

    // ------------------------------------------------------------------
    // Parsing helpers

    private ValidateOutcome parseValidate(JsonNode node) {
        String status = node.path("status").asString("");
        if (!"OK".equalsIgnoreCase(status)) {
            String error = node.path("error").asString(null);
            return ValidateOutcome.failed(
                    error == null || error.isBlank() ? "indicator validation failed" : error);
        }
        JsonNode meta = node.path("meta");
        return ValidateOutcome.ok(
                meta.path("overlay").asBoolean(false),
                meta.path("warmup").asInt(250),
                parseObjectList(meta.path("params")),
                parseObjectList(meta.path("series")));
    }

    private static List<Map<String, Object>> parseObjectList(JsonNode array) {
        List<Map<String, Object>> out = new ArrayList<>();
        if (array != null && array.isArray()) {
            for (JsonNode item : array) {
                Map<String, Object> map = new LinkedHashMap<>();
                for (Map.Entry<String, JsonNode> entry : item.properties()) {
                    map.put(entry.getKey(), toJavaValue(entry.getValue()));
                }
                out.add(map);
            }
        }
        return out;
    }

    /** 保持 int/float/boolean/string 的自然 JSON 类型（int 存 long，float 存 double）。 */
    private static Object toJavaValue(JsonNode node) {
        if (node.isBoolean()) {
            return node.asBoolean();
        }
        if (node.isNumber()) {
            return node.canConvertToLong() ? (Object) node.asLong() : (Object) node.asDouble();
        }
        return node.asString("");
    }

    private List<Point> parsePoints(JsonNode array) {
        List<Point> points = new ArrayList<>();
        if (array != null && array.isArray()) {
            for (JsonNode item : array) {
                Map<String, String> values = new LinkedHashMap<>();
                for (Map.Entry<String, JsonNode> entry : item.path("values").properties()) {
                    values.put(entry.getKey(), entry.getValue().asString(""));
                }
                points.add(new Point(item.path("openTime").asString(""), values));
            }
        }
        return points;
    }

    private String extractMessage(String body) {
        if (body == null || body.isBlank()) {
            return "indicator runtime failed";
        }
        try {
            JsonNode node = jsonMapper.readTree(body);
            if (node.get("message") != null) {
                return node.get("message").asString();
            }
            JsonNode detail = node.get("detail");
            if (detail != null) {
                // FastAPI 422 的 detail 是数组 —— 退回整体字符串避免空消息
                String text = detail.asString("");
                if (text.isBlank() && detail.isArray()) {
                    text = detail.toString();
                }
                if (!text.isBlank()) {
                    return text.length() > 500 ? text.substring(0, 500) : text;
                }
            }
        } catch (Exception ignored) {
            // 非 JSON stderr：不透传服务器路径等信息，固定文案
            return "indicator runtime failed (unexpected stderr)";
        }
        return "indicator runtime failed (unexpected stderr)";
    }

    private static String trimSlash(String base) {
        return base.endsWith("/") ? base.substring(0, base.length() - 1) : base;
    }

    private static String readFully(InputStream in) throws IOException {
        return new String(in.readAllBytes(), StandardCharsets.UTF_8);
    }

    /** Marker so HTTP 400 surfaces a user-facing message instead of falling to subprocess. */
    private static final class RuntimeRequestException extends RuntimeException {
        private RuntimeRequestException(String message) {
            super(message);
        }
    }

    /** Marker for "reached but unexpected status" — triggers subprocess fallback. */
    private static final class RuntimeUnavailableException extends RuntimeException {
        private RuntimeUnavailableException() {
            super();
        }
    }

    private record ProcessResult(String stdout, String error, boolean upstream) {}

    public record ValidateOutcome(
            boolean ok,
            String error,
            boolean overlay,
            int warmup,
            List<Map<String, Object>> params,
            List<Map<String, Object>> series) {

        static ValidateOutcome ok(
                boolean overlay,
                int warmup,
                List<Map<String, Object>> params,
                List<Map<String, Object>> series) {
            return new ValidateOutcome(true, null, overlay, warmup, params, series);
        }

        static ValidateOutcome failed(String error) {
            return new ValidateOutcome(false, error, false, 250, List.of(), List.of());
        }
    }

    /** upstream=true 表示 Runtime 基础设施故障（不可达/超时），上层映射 502 而非 400。 */
    public record ComputeOutcome(List<Point> points, String error, boolean upstream) {
        static ComputeOutcome ok(List<Point> points) {
            return new ComputeOutcome(points, null, false);
        }

        static ComputeOutcome userError(String error) {
            return new ComputeOutcome(null, error, false);
        }

        static ComputeOutcome upstreamError(String error) {
            return new ComputeOutcome(null, error, true);
        }
    }

    /** 转译结果：ok=true 时 sourceText 为生成的自定义指标源码。 */
    public record TranspileOutcome(
            boolean ok, String error, String sourceText, List<String> warnings) {

        static TranspileOutcome failed(String error) {
            return new TranspileOutcome(false, error, null, List.of());
        }
    }
}
