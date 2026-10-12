package com.tradepulse.indicator.service;

import java.io.IOException;
import java.io.InputStream;
import java.io.OutputStream;
import java.net.URI;
import java.net.http.HttpClient;
import java.net.http.HttpRequest;
import java.net.http.HttpResponse;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.time.Duration;
import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.Optional;
import java.util.concurrent.TimeUnit;

import org.springframework.stereotype.Component;

import com.tradepulse.config.TradePulseProperties;
import com.tradepulse.indicator.dto.response.CustomIndicatorSeriesResponse.Point;

import tools.jackson.databind.JsonNode;
import tools.jackson.databind.json.JsonMapper;

/**
 * Java → Python Runtime 通道：自定义指标校验与计算。两级策略与 DialectTranspileClient 一致
 * —— FastAPI HTTP 优先，不可达时子进程 stdin/stdout 兜底。
 */
@Component
public class IndicatorRuntimeClient {

    private static final Duration HTTP_TIMEOUT = Duration.ofSeconds(20);
    private static final long PROCESS_TIMEOUT_SECONDS = 30;

    private final TradePulseProperties properties;
    private final JsonMapper jsonMapper = JsonMapper.builder().build();
    private final HttpClient httpClient =
            HttpClient.newBuilder().connectTimeout(HTTP_TIMEOUT).build();

    public IndicatorRuntimeClient(TradePulseProperties properties) {
        this.properties = properties;
    }

    public ValidateOutcome validate(String sourceText) {
        Optional<ValidateOutcome> http = tryHttpValidate(sourceText);
        if (http.isPresent()) {
            return http.get();
        }
        return processValidate(sourceText);
    }

    /**
     * @return 计算出的点列表；失败时 error 非空、points 为 null（区别于合法的空列表）。
     */
    public ComputeOutcome compute(
            String sourceText,
            List<Map<String, String>> bars,
            Map<String, Object> params,
            List<String> seriesKeys,
            Integer limit) {
        Optional<ComputeOutcome> http = tryHttpCompute(sourceText, bars, params, seriesKeys, limit);
        if (http.isPresent()) {
            return http.get();
        }
        return processCompute(sourceText, bars, params, seriesKeys, limit);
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
            return Optional.of(ComputeOutcome.failed(ex.getMessage()));
        } catch (Exception ex) {
            return Optional.empty();
        }
    }

    private JsonNode postJson(String url, Map<String, Object> body) throws Exception {
        HttpRequest request =
                HttpRequest.newBuilder(URI.create(url))
                        .timeout(HTTP_TIMEOUT)
                        .header("Content-Type", "application/json")
                        .POST(HttpRequest.BodyPublishers.ofString(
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
            return ComputeOutcome.failed(result.error());
        }
        try {
            JsonNode node = jsonMapper.readTree(result.stdout());
            return ComputeOutcome.ok(parsePoints(node.get("points")));
        } catch (Exception ex) {
            return ComputeOutcome.failed("indicator runtime unavailable: " + ex.getMessage());
        }
    }

    private ProcessResult runProcess(Map<String, Object> payload) {
        Path pythonPath = resolvePythonPath();
        ProcessBuilder pb =
                new ProcessBuilder("python3", "-m", "tradepulse_runtime.indicator_compute");
        pb.redirectErrorStream(false);
        if (pythonPath != null) {
            pb.environment().put("PYTHONPATH", pythonPath.toAbsolutePath().toString());
        }
        try {
            Process process = pb.start();
            try (OutputStream stdin = process.getOutputStream()) {
                stdin.write(
                        jsonMapper.writeValueAsString(payload).getBytes(StandardCharsets.UTF_8));
            }
            boolean finished = process.waitFor(PROCESS_TIMEOUT_SECONDS, TimeUnit.SECONDS);
            if (!finished) {
                process.destroyForcibly();
                return new ProcessResult(null, "indicator process timed out");
            }
            String stdout = readFully(process.getInputStream());
            String stderr = readFully(process.getErrorStream());
            if (process.exitValue() == 0) {
                return new ProcessResult(stdout, null);
            }
            return new ProcessResult(null, extractMessage(stderr.isBlank() ? stdout : stderr));
        } catch (IOException | InterruptedException ex) {
            if (ex instanceof InterruptedException) {
                Thread.currentThread().interrupt();
            }
            return new ProcessResult(null, "indicator runtime unavailable: " + ex.getMessage());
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
            if (node.get("detail") != null) {
                return node.get("detail").asString();
            }
        } catch (Exception ignored) {
            // fall through
        }
        String trimmed = body.trim();
        return trimmed.length() > 500 ? trimmed.substring(0, 500) : trimmed;
    }

    private static Path resolvePythonPath() {
        String env = System.getenv("TRADEPULSE_PYTHON_PATH");
        if (env != null && !env.isBlank() && Files.isDirectory(Path.of(env))) {
            return Path.of(env);
        }
        Path[] candidates =
                new Path[] {
                    Path.of("runtime", "python"),
                    Path.of("..", "runtime", "python"),
                    Path.of("..", "..", "runtime", "python")
                };
        for (Path p : candidates) {
            if (Files.isDirectory(p.resolve("tradepulse_runtime"))) {
                return p.toAbsolutePath().normalize();
            }
        }
        return null;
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

    private record ProcessResult(String stdout, String error) {}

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

    public record ComputeOutcome(List<Point> points, String error) {
        static ComputeOutcome ok(List<Point> points) {
            return new ComputeOutcome(points, null);
        }

        static ComputeOutcome failed(String error) {
            return new ComputeOutcome(null, error);
        }
    }
}
