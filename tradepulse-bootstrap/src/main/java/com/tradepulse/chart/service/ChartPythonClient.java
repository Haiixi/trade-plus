package com.tradepulse.chart.service;

import java.io.IOException;
import java.io.InputStream;
import java.io.OutputStream;
import java.nio.charset.StandardCharsets;
import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.Set;
import java.util.concurrent.CompletableFuture;
import java.util.concurrent.ExecutionException;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.TimeoutException;

import org.springframework.beans.factory.annotation.Value;
import org.springframework.stereotype.Component;

import com.tradepulse.config.PythonWorkerEnvironments;

import tools.jackson.databind.JsonNode;
import tools.jackson.databind.json.JsonMapper;

/**
 * Java → Python 图表计算通道（schemaVersion=2）：每请求拉起一个
 * {@code python3 -X utf8 -m tradepulse_runtime.chart_compute} worker，stdin 传一个
 * JSON 请求，stdout 收一个 JSON 行。与 v1 {@code IndicatorRuntimeClient} 的两级通道
 * 不同——图表 worker 只有子进程通道（无 FastAPI 端点）；环境白名单与 v1 既有指标
 * worker 共用单一来源 {@link PythonWorkerEnvironments}，数据库口令与交易命名空间
 * 变量（PG*、TRADEPULSE_*）一律不下发（worker 永远看不到交易/数据库配置）。
 */
@Component
public class ChartPythonClient {

    /** worker 环境白名单：单一来源在 {@link PythonWorkerEnvironments}，此处仅保留引用。 */
    private static final Set<String> ENV_ALLOWLIST_UPPER = PythonWorkerEnvironments.ENV_ALLOWLIST_UPPER;

    private static final int MAX_STDOUT_BYTES = 32 * 1024 * 1024;
    private static final String DEFAULT_INTERPRETER = "python3";

    private final JsonMapper jsonMapper;
    private final int workerTimeoutSeconds;

    public ChartPythonClient(
            JsonMapper jsonMapper,
            @Value("${tradepulse.chart-studies.worker-timeout-seconds:30}") int workerTimeoutSeconds) {
        this.jsonMapper = jsonMapper;
        this.workerTimeoutSeconds = workerTimeoutSeconds;
    }

    // ------------------------------------------------------------------
    // Public API

    public ValidateOutcome validate(String sourceText) {
        RunResult result = run(Map.of("mode", "validate", "sourceText", sourceText));
        if (result.error() != null) {
            return result.upstream()
                    ? ValidateOutcome.unavailable(result.error())
                    : ValidateOutcome.failed(result.error());
        }
        try {
            JsonNode node = jsonMapper.readTree(result.stdout());
            if (!"OK".equalsIgnoreCase(node.path("status").asString(""))) {
                String error = node.path("error").asString(null);
                return ValidateOutcome.failed(
                        error == null || error.isBlank() ? "chart study validation failed" : error);
            }
            return ValidateOutcome.ok(node.get("meta"));
        } catch (Exception ex) {
            return ValidateOutcome.unavailable("chart worker produced invalid output: " + ex.getMessage());
        }
    }

    /**
     * 未收盘 bar 预览（AC-10）：从上次收盘的检查点出发只算这一根，结果带 `committed=false`。
     * 复用 compute 的解析路径，但走 `mode=preview`，绝不写回会话状态。
     */
    public Map<String, Object> preview(Map<String, Object> payloadFields) {
        Map<String, Object> payload = new LinkedHashMap<>(payloadFields);
        payload.put("mode", "preview");
        RunResult result = run(payload);
        if (result.error() != null) {
            throw new IllegalStateException(result.error());
        }
        try {
            JsonNode node = jsonMapper.readTree(result.stdout());
            Map<String, Object> out = new LinkedHashMap<>();
            out.put("committed", node.path("committed").asBoolean(false));
            out.put("phase", node.path("phase").asString("preview"));
            out.put("events", node.path("events"));
            out.put("series", node.path("series"));
            out.put("objects", node.path("objects"));
            out.put("varip", node.path("varip"));
            out.put("state", node.path("state"));
            return out;
        } catch (Exception ex) {
            throw new IllegalStateException("chart worker produced invalid preview output: " + ex.getMessage(), ex);
        }
    }

    /**
     * 同一次收盘通知会把同一份计算扇出到多个会话（AC-11）。请求内容完全一样时
     * （源码、参数、起始状态、窗口内每根 bar 的值都进了 key）直接复用最近几秒的结果，
     * 避免「10 个会话各算一遍」。只缓存成功结果，且命中时深拷贝 state，杜绝跨会话共享可变状态。
     */
    private final Map<String, CachedCompute> computeCache = new LinkedHashMap<>(16, 0.75f, true) {
        @Override
        protected boolean removeEldestEntry(Map.Entry<String, CachedCompute> eldest) {
            return size() > 32;
        }
    };

    private record CachedCompute(ComputeOutcome.Success outcome, long atMillis) {}

    private static final long COMPUTE_CACHE_TTL_MILLIS = 5000;
    /** 单飞表：相同 cacheKey 的并发计算只跑一次（AC-11）。 */
    private final java.util.concurrent.ConcurrentHashMap<String, java.util.concurrent.CompletableFuture<RunResult>> inFlightCompute =
            new java.util.concurrent.ConcurrentHashMap<>();

    public ComputeOutcome compute(ComputeRequest request) {
        Map<String, Object> payload = new LinkedHashMap<>();
        payload.put("mode", "compute");
        payload.put("sourceText", request.sourceText());
        payload.put("params", request.params());
        payload.put("startState", request.startState());
        payload.put("consumedCount", request.consumedCount());
        payload.put("stepFrom", request.stepFrom());
        payload.put("bars", request.bars());
        payload.put("recordObjectHistory", request.recordObjectHistory());
        if (request.objectRegistry() != null) {
            payload.put("objectRegistry", request.objectRegistry());
        }
        String cacheKey = cacheKey(payload);
        ComputeOutcome cached = takeCached(cacheKey);
        if (cached != null) {
            return cached;
        }
        // 单飞（AC-11）：同一次收盘通知会把**完全相同**的 payload 扇出到多个会话，
        // 并发各自起子进程既浪费又拉长尾延迟；这里让相同 cacheKey 的并发请求只跑一次，
        // 其余等待同一结果（失败同样共享，超时由 worker 的硬超时兜底）。
        java.util.concurrent.CompletableFuture<RunResult> inflight = inFlightCompute.get(cacheKey);
        if (inflight != null) {
            try {
                RunResult shared = inflight.get(workerTimeoutSeconds + 10L, java.util.concurrent.TimeUnit.SECONDS);
                return toOutcome(shared);
            } catch (Exception ex) {
                return ComputeOutcome.unavailable("chart worker join failed: " + ex.getClass().getSimpleName());
            }
        }
        java.util.concurrent.CompletableFuture<RunResult> mine = new java.util.concurrent.CompletableFuture<>();
        inflight = inFlightCompute.putIfAbsent(cacheKey, mine);
        if (inflight != null) {
            try {
                RunResult shared = inflight.get(workerTimeoutSeconds + 10L, java.util.concurrent.TimeUnit.SECONDS);
                return toOutcome(shared);
            } catch (Exception ex) {
                return ComputeOutcome.unavailable("chart worker join failed: " + ex.getClass().getSimpleName());
            }
        }
        RunResult result = null;
        try {
            result = run(payload);
        } finally {
            // 等待者要拿到真实结果（不能 complete(null)），失败/超时由 worker 自身兜底
            mine.complete(result);
            inFlightCompute.remove(cacheKey, mine);
        }
        return toOutcome(result, cacheKey);
    }

    /** RunResult → ComputeOutcome（单飞与普通路径共用）。 */
    private ComputeOutcome toOutcome(RunResult result) {
        return toOutcome(result, null);
    }

    private ComputeOutcome toOutcome(RunResult result, String cacheKey) {
        if (result == null) {
            return ComputeOutcome.unavailable("chart worker returned no result");
        }
        if (result.error() != null) {
            return result.upstream()
                    ? ComputeOutcome.unavailable(result.error())
                    : ComputeOutcome.userError(result.error());
        }
        try {
            JsonNode node = jsonMapper.readTree(result.stdout());
            ComputeOutcome.Success success = (ComputeOutcome.Success) ComputeOutcome.ok(
                    node.get("state"),
                    node.path("consumedCount").asInt(0),
                    node.path("lastOpenTime").asString(null),
                    parseSeries(node.get("series")),
                    parseEvents(node.get("events")),
                    parseObjects(node.get("objects")),
                    parseObjects(node.get("objectHistory")),
                    parseCandleColors(node.get("candleColors")));
            if (cacheKey != null) {
                putCached(cacheKey, success);
            }
            return success;
        } catch (Exception ex) {
            return ComputeOutcome.unavailable("chart worker produced invalid output: " + ex.getMessage());
        }
    }

    /**
     * 缓存键：流式内容哈希而非整段 JSON 序列化（2,000 根的 Jackson 序列化要 100+ms）。
     * 源码、参数、起始状态、步进位置与每根 bar 的字段都参与，任何输入变化都会改键。
     */
    @SuppressWarnings("unchecked")
    private String cacheKey(Map<String, Object> payload) {
        long hash = 0xcbf29ce484222325L;
        Object sourceText = payload.get("sourceText");
        hash = mix(hash, sourceText == null ? 0 : sourceText.hashCode());
        Object params = payload.get("params");
        hash = mix(hash, params == null ? 0 : params.hashCode());
        Object startState = payload.get("startState");
        hash = mix(hash, startState == null ? 0 : startState.toString().hashCode());
        Object consumed = payload.get("consumedCount");
        hash = mix(hash, consumed == null ? 0 : ((Number) consumed).longValue());
        Object stepFrom = payload.get("stepFrom");
        hash = mix(hash, stepFrom == null ? 0 : ((Number) stepFrom).longValue());
        hash = mix(hash, Boolean.TRUE.equals(payload.get("recordObjectHistory")) ? 1 : 0);
        Object bars = payload.get("bars");
        if (bars instanceof java.util.List<?> list) {
            hash = mix(hash, list.size());
            for (Object entry : list) {
                if (entry instanceof Map<?, ?> bar) {
                    for (String field : BAR_FIELDS) {
                        Object value = bar.get(field);
                        hash = mix(hash, value == null ? 0 : value.hashCode());
                    }
                }
            }
        }
        Object registry = payload.get("objectRegistry");
        if (registry instanceof java.util.List<?> list) {
            hash = mix(hash, list.size());
            for (Object entry : list) {
                hash = mix(hash, entry == null ? 0 : entry.hashCode());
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
            ComputeOutcome.Success outcome = cached.outcome();
            // 命中也要给调用方一份独立 state：会话会把它当检查点长期持有
            return ComputeOutcome.ok(
                    outcome.state() == null ? null : outcome.state().deepCopy(),
                    outcome.consumedCount(),
                    outcome.lastOpenTime(),
                    outcome.series(),
                    outcome.events(),
                    outcome.objects(),
                    outcome.objectHistory(),
                    outcome.candleColors());
        }
    }

    private void putCached(String cacheKey, ComputeOutcome.Success outcome) {
        if (cacheKey == null) {
            return;
        }
        synchronized (computeCache) {
            computeCache.put(cacheKey, new CachedCompute(outcome, System.currentTimeMillis()));
        }
    }

    private static String sha256Hex(String text) {
        try {
            java.security.MessageDigest digest = java.security.MessageDigest.getInstance("SHA-256");
            byte[] hash = digest.digest(text.getBytes(java.nio.charset.StandardCharsets.UTF_8));
            StringBuilder sb = new StringBuilder(hash.length * 2);
            for (byte b : hash) {
                sb.append(String.format("%02x", b));
            }
            return sb.toString();
        } catch (Exception ex) {
            return null;
        }
    }

    // ------------------------------------------------------------------
    // Worker environment（包内可见，供单测断言白名单）

    Map<String, String> workerEnvironment() {
        return workerEnvironment(System.getenv());
    }

    Map<String, String> workerEnvironment(Map<String, String> baseEnv) {
        return PythonWorkerEnvironments.workerEnvironment(baseEnv);
    }

    // ------------------------------------------------------------------
    // Subprocess plumbing

    private record RunResult(String stdout, String error, boolean upstream) {
        static RunResult ok(String stdout) {
            return new RunResult(stdout, null, false);
        }

        static RunResult userError(String error) {
            return new RunResult(null, error, false);
        }

        static RunResult upstream(String error) {
            return new RunResult(null, error, true);
        }
    }

    private RunResult run(Map<String, Object> payload) {
        ProcessBuilder pb =
                new ProcessBuilder(interpreter(), "-X", "utf8", "-m", "tradepulse_runtime.chart_compute");
        pb.redirectErrorStream(false);
        Map<String, String> env = pb.environment();
        env.clear();
        env.putAll(workerEnvironment());
        Process process;
        try {
            process = pb.start();
        } catch (IOException ex) {
            return RunResult.upstream("chart worker failed to start: " + ex.getMessage());
        }
        String stdout;
        String stderr;
        try {
            try (OutputStream stdin = process.getOutputStream()) {
                stdin.write(jsonMapper.writeValueAsBytes(payload));
            }
            // 并发排干 stdout/stderr 再 waitFor：输出超过管道缓冲（~64KB）时子进程会阻塞在
            // write 上，先 waitFor 会死锁到超时（对齐 IndicatorRuntimeClient.runProcess 的做法）。
            CompletableFuture<String> stdoutFuture =
                    CompletableFuture.supplyAsync(() -> readFullyQuietly(process.getInputStream()));
            CompletableFuture<String> stderrFuture =
                    CompletableFuture.supplyAsync(() -> readFullyQuietly(process.getErrorStream()));
            boolean finished = process.waitFor(workerTimeoutSeconds, TimeUnit.SECONDS);
            if (!finished) {
                process.destroyForcibly();
                process.waitFor(10, TimeUnit.SECONDS);
                return RunResult.upstream("chart study worker timed out after " + workerTimeoutSeconds + "s");
            }
            stdout = stdoutFuture.get(60, TimeUnit.SECONDS);
            stderr = stderrFuture.get(60, TimeUnit.SECONDS);
        } catch (InterruptedException ex) {
            Thread.currentThread().interrupt();
            process.destroyForcibly();
            return RunResult.upstream("chart worker interrupted");
        } catch (IOException | ExecutionException | TimeoutException ex) {
            process.destroyForcibly();
            return RunResult.upstream("chart worker failed: " + ex.getMessage());
        }
        if (stdout.getBytes(StandardCharsets.UTF_8).length > MAX_STDOUT_BYTES) {
            return RunResult.upstream("chart worker output exceeds the 32MB cap");
        }
        int exit = process.exitValue();
        if (exit == 0) {
            return RunResult.ok(stdout);
        }
        // exit 1 = 用户/校验错误（stderr JSON {"message":...}）；exit 2 = 宿主坏载荷；
        // 其余（崩溃/信号/非 JSON stderr）一律按不可用处理，绝不透出 traceback。
        if (exit == 1) {
            String message = extractStderrMessage(stderr);
            return RunResult.userError(message != null ? message : "chart worker failed (exit 1)");
        }
        String detail = extractStderrMessage(stderr);
        return RunResult.upstream(
                detail != null
                        ? "chart worker rejected the request: " + detail
                        : "chart worker failed: WorkerExit(" + exit + ")");
    }

    private static String interpreter() {
        String env = System.getenv("TRADEPULSE_PYTHON_BIN");
        return env == null || env.isBlank() ? DEFAULT_INTERPRETER : env.trim();
    }

    /** stderr 上的 {"message": "..."}；非 JSON 返回 null（不透出原始 stderr）。 */
    private String extractStderrMessage(String stderr) {
        if (stderr == null || stderr.isBlank()) {
            return null;
        }
        try {
            JsonNode node = jsonMapper.readTree(stderr);
            JsonNode message = node.get("message");
            if (message != null && !message.isNull()) {
                return message.asString();
            }
        } catch (Exception ignored) {
            return null;
        }
        return null;
    }

    private static String readFullyQuietly(InputStream in) {
        try {
            return new String(in.readAllBytes(), StandardCharsets.UTF_8);
        } catch (IOException ex) {
            return "";
        }
    }

    // ------------------------------------------------------------------
    // Response parsing

    private Map<String, List<Point>> parseSeries(JsonNode seriesNode) {
        Map<String, List<Point>> series = new LinkedHashMap<>();
        if (seriesNode != null && seriesNode.isObject()) {
            for (Map.Entry<String, JsonNode> entry : seriesNode.properties()) {
                List<Point> points = new ArrayList<>();
                JsonNode array = entry.getValue();
                if (array != null && array.isArray()) {
                    for (JsonNode item : array) {
                        points.add(new Point(
                                item.path("t").asString(""),
                                asNullableString(item.get("v")),
                                asNullableString(item.get("segmentId"))));
                    }
                }
                series.put(entry.getKey(), points);
            }
        }
        return series;
    }

    /** 逐 bar 着色：openTime → #RRGGBB；保持插入序便于快照稳定。 */
    private Map<String, String> parseCandleColors(JsonNode colorsNode) {
        Map<String, String> colors = new LinkedHashMap<>();
        if (colorsNode != null && colorsNode.isObject()) {
            for (Map.Entry<String, JsonNode> entry : colorsNode.properties()) {
                String value = entry.getValue().asString("");
                if (!value.isEmpty()) {
                    colors.put(entry.getKey(), value);
                }
            }
        }
        return colors;
    }

    /** objects：原样透传（宿主 Python 已做严格校验），保持键序便于 JSON 快照稳定。 */
    @SuppressWarnings("unchecked")
    private List<Map<String, Object>> parseObjects(JsonNode objectsNode) {
        List<Map<String, Object>> objects = new ArrayList<>();
        if (objectsNode != null && objectsNode.isArray()) {
            for (JsonNode item : objectsNode) {
                objects.add(jsonMapper.convertValue(item, Map.class));
            }
        }
        return objects;
    }

    private List<Event> parseEvents(JsonNode eventsNode) {
        List<Event> events = new ArrayList<>();
        if (eventsNode != null && eventsNode.isArray()) {
            for (JsonNode item : eventsNode) {
                events.add(new Event(
                        item.path("id").asString(""),
                        item.path("kind").asString(""),
                        item.path("order").asInt(0),
                        item.path("anchorTime").asString(""),
                        item.path("observedAt").asString(""),
                        item.path("confirmedAt").asString(""),
                        item.path("state").asString("confirmed"),
                        asObjectMap(item.get("marker"))));
            }
        }
        return events;
    }

    private static String asNullableString(JsonNode node) {
        return node == null || node.isNull() ? null : node.asString();
    }

    /** 保持自然 JSON 类型（bool/int/float/string；null → null），文档顺序稳定。 */
    private static Map<String, Object> asObjectMap(JsonNode node) {
        if (node == null || node.isNull() || !node.isObject()) {
            return null;
        }
        Map<String, Object> out = new LinkedHashMap<>();
        for (Map.Entry<String, JsonNode> entry : node.properties()) {
            JsonNode value = entry.getValue();
            Object converted;
            if (value == null || value.isNull()) {
                converted = null;
            } else if (value.isBoolean()) {
                converted = value.asBoolean();
            } else if (value.isNumber()) {
                converted = value.canConvertToLong() ? (Object) value.asLong() : (Object) value.asDouble();
            } else {
                converted = value.asString();
            }
            out.put(entry.getKey(), converted);
        }
        return out;
    }

    // ------------------------------------------------------------------
    // Types

    /** validate 结果：ok 带可入库的 META；failed 为用户错误；unavailable 为基础设施故障。 */
    public sealed interface ValidateOutcome {
        JsonNode meta();

        String message();

        default boolean isOk() {
            return this instanceof Ok;
        }

        default boolean isFailed() {
            return this instanceof Failed;
        }

        default boolean isUnavailable() {
            return this instanceof Unavailable;
        }

        record Ok(JsonNode meta) implements ValidateOutcome {
            @Override
            public String message() {
                return null;
            }
        }

        record Failed(String message) implements ValidateOutcome {
            @Override
            public JsonNode meta() {
                return null;
            }
        }

        record Unavailable(String message) implements ValidateOutcome {
            @Override
            public JsonNode meta() {
                return null;
            }
        }

        static Ok ok(JsonNode meta) {
            return new Ok(meta);
        }

        static Failed failed(String message) {
            return new Failed(message);
        }

        static Unavailable unavailable(String message) {
            return new Unavailable(message);
        }
    }

    public record ComputeRequest(
            String sourceText,
            Map<String, Object> params,
            JsonNode startState,
            int consumedCount,
            int stepFrom,
            List<Map<String, String>> bars,
            /** 会话已累积的对象（按 id）；增量调用要传回，null 表示新会话。 */
            List<Map<String, Object>> objectRegistry,
            /** 历史回放：额外返回对象版本历史，供客户端按游标还原几何。 */
            boolean recordObjectHistory) {

        public ComputeRequest(
                String sourceText,
                Map<String, Object> params,
                JsonNode startState,
                int consumedCount,
                int stepFrom,
                List<Map<String, String>> bars) {
            this(sourceText, params, startState, consumedCount, stepFrom, bars, null, false);
        }

        public ComputeRequest(
                String sourceText,
                Map<String, Object> params,
                JsonNode startState,
                int consumedCount,
                int stepFrom,
                List<Map<String, String>> bars,
                List<Map<String, Object>> objectRegistry) {
            this(sourceText, params, startState, consumedCount, stepFrom, bars, objectRegistry, false);
        }

        public ComputeRequest(
                String sourceText,
                Map<String, Object> params,
                JsonNode startState,
                int consumedCount,
                int stepFrom,
                List<Map<String, String>> bars,
                boolean recordObjectHistory) {
            this(sourceText, params, startState, consumedCount, stepFrom, bars, null, recordObjectHistory);
        }
    }

    /** 图表序列点：v/segmentId 透传 Python 产生的字符串（或 null），宿主不做任何数值再格式化。 */
    public record Point(String t, String v, String segmentId) {}

    public record Event(
            String id,
            String kind,
            int order,
            String anchorTime,
            String observedAt,
            String confirmedAt,
            String state,
            Map<String, Object> marker) {}

    /** compute 结果：ok 带状态检查点与覆盖全部步进 bar 的序列/事件；错误区分用户错误与不可用。 */
    public sealed interface ComputeOutcome {
        JsonNode state();

        Integer consumedCount();

        String lastOpenTime();

        Map<String, List<Point>> series();

        List<Event> events();

        /** SMC/分析对象（AC-08/AC-09）：原样透传 Python 产生的对象载荷。 */
        default List<Map<String, Object>> objects() {
            return List.of();
        }

        /** 对象版本历史（历史回放）：每条带 `at`（生效 bar 的 openTime）。 */
        default List<Map<String, Object>> objectHistory() {
            return List.of();
        }

        /** 逐 bar 着色（AC-09）：openTime → #RRGGBB。 */
        default Map<String, String> candleColors() {
            return Map.of();
        }

        String message();

        default boolean isOk() {
            return this instanceof Success;
        }

        default boolean isUserError() {
            return this instanceof UserError;
        }

        default boolean isUnavailable() {
            return this instanceof Unavailable;
        }

        record Success(
                JsonNode state,
                Integer consumedCount,
                String lastOpenTime,
                Map<String, List<Point>> series,
                List<Event> events,
                List<Map<String, Object>> objects,
                List<Map<String, Object>> objectHistory,
                Map<String, String> candleColors) implements ComputeOutcome {
            @Override
            public String message() {
                return null;
            }
        }

        record UserError(String message) implements ComputeOutcome {
            @Override
            public JsonNode state() {
                return null;
            }

            @Override
            public Integer consumedCount() {
                return null;
            }

            @Override
            public String lastOpenTime() {
                return null;
            }

            @Override
            public Map<String, List<Point>> series() {
                return Map.of();
            }

            @Override
            public List<Event> events() {
                return List.of();
            }
        }

        record Unavailable(String message) implements ComputeOutcome {
            @Override
            public JsonNode state() {
                return null;
            }

            @Override
            public Integer consumedCount() {
                return null;
            }

            @Override
            public String lastOpenTime() {
                return null;
            }

            @Override
            public Map<String, List<Point>> series() {
                return Map.of();
            }

            @Override
            public List<Event> events() {
                return List.of();
            }
        }

        static Success ok(
                JsonNode state,
                Integer consumedCount,
                String lastOpenTime,
                Map<String, List<Point>> series,
                List<Event> events,
                List<Map<String, Object>> objects,
                List<Map<String, Object>> objectHistory,
                Map<String, String> candleColors) {
            return new Success(
                    state,
                    consumedCount,
                    lastOpenTime,
                    series,
                    events,
                    objects,
                    objectHistory,
                    candleColors);
        }

        static UserError userError(String message) {
            return new UserError(message);
        }

        static Unavailable unavailable(String message) {
            return new Unavailable(message);
        }
    }
}
