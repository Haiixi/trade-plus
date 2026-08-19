package com.tradepulse.strategy.service;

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
import java.util.Locale;
import java.util.Optional;
import java.util.Set;
import java.util.concurrent.TimeUnit;

import org.springframework.stereotype.Component;

import com.tradepulse.config.TradePulseProperties;

import tools.jackson.databind.JsonNode;
import tools.jackson.databind.json.JsonMapper;

@Component
public class DialectTranspileClient {

    private static final Set<String> SUPPORTED =
            Set.of("PYTHON", "PINE_LIKE", "PINE_SCRIPT", "AISCRIPT");
    private static final Duration HTTP_TIMEOUT = Duration.ofSeconds(15);
    private static final long PROCESS_TIMEOUT_SECONDS = 15;

    private final TradePulseProperties properties;
    private final JsonMapper jsonMapper = JsonMapper.builder().build();
    private final HttpClient httpClient =
            HttpClient.newBuilder().connectTimeout(HTTP_TIMEOUT).build();

    public DialectTranspileClient(TradePulseProperties properties) {
        this.properties = properties;
    }

    public boolean isSupported(String dialect) {
        return SUPPORTED.contains(dialect.trim().toUpperCase(Locale.ROOT));
    }

    /**
     * @return executable Python source, or empty with error message in the Optional's opposite —
     *     use {@link TranspileOutcome}.
     */
    public TranspileOutcome transpile(String dialect, String sourceText) {
        String d = dialect.trim().toUpperCase(Locale.ROOT);
        if (!SUPPORTED.contains(d)) {
            return TranspileOutcome.failed("unsupported dialect: " + dialect);
        }
        if ("PYTHON".equals(d)) {
            return TranspileOutcome.ok(sourceText);
        }
        Optional<TranspileOutcome> http = tryHttp(d, sourceText);
        if (http.isPresent()) {
            return http.get();
        }
        return tryProcess(d, sourceText);
    }

    private Optional<TranspileOutcome> tryHttp(String dialect, String sourceText) {
        String base = properties.pythonRuntime().baseUrl();
        if (base == null || base.isBlank()) {
            return Optional.empty();
        }
        try {
            String body =
                    jsonMapper.writeValueAsString(
                            java.util.Map.of(
                                    "dialect", dialect,
                                    "sourceText", sourceText,
                                    "contractVersion", "1"));
            HttpRequest request =
                    HttpRequest.newBuilder(URI.create(trimSlash(base) + "/v1/transpile"))
                            .timeout(HTTP_TIMEOUT)
                            .header("Content-Type", "application/json")
                            .POST(HttpRequest.BodyPublishers.ofString(body))
                            .build();
            HttpResponse<String> response =
                    httpClient.send(request, HttpResponse.BodyHandlers.ofString());
            if (response.statusCode() >= 200 && response.statusCode() < 300) {
                JsonNode node = jsonMapper.readTree(response.body());
                JsonNode exec = node.get("executableSource");
                if (exec == null || exec.isNull() || exec.asString().isBlank()) {
                    return Optional.of(TranspileOutcome.failed("transpile response missing executableSource"));
                }
                return Optional.of(TranspileOutcome.ok(exec.asString()));
            }
            if (response.statusCode() == 400) {
                return Optional.of(TranspileOutcome.failed(extractMessage(response.body())));
            }
            // connection reached but unexpected — fall through to process
            return Optional.empty();
        } catch (InterruptedException ex) {
            Thread.currentThread().interrupt();
            return Optional.empty();
        } catch (Exception ex) {
            return Optional.empty();
        }
    }

    private TranspileOutcome tryProcess(String dialect, String sourceText) {
        Path pythonPath = resolvePythonPath();
        ProcessBuilder pb =
                new ProcessBuilder("python3", "-m", "tradepulse_runtime.transpile");
        pb.redirectErrorStream(false);
        if (pythonPath != null) {
            pb.environment().put("PYTHONPATH", pythonPath.toAbsolutePath().toString());
        }
        try {
            Process process = pb.start();
            String payload =
                    jsonMapper.writeValueAsString(
                            java.util.Map.of(
                                    "dialect", dialect,
                                    "sourceText", sourceText,
                                    "contractVersion", "1"));
            try (OutputStream stdin = process.getOutputStream()) {
                stdin.write(payload.getBytes(StandardCharsets.UTF_8));
            }
            boolean finished = process.waitFor(PROCESS_TIMEOUT_SECONDS, TimeUnit.SECONDS);
            if (!finished) {
                process.destroyForcibly();
                return TranspileOutcome.failed("transpile process timed out");
            }
            String stdout = readFully(process.getInputStream());
            String stderr = readFully(process.getErrorStream());
            if (process.exitValue() == 0) {
                JsonNode node = jsonMapper.readTree(stdout);
                JsonNode exec = node.get("executableSource");
                if (exec == null || exec.asString().isBlank()) {
                    return TranspileOutcome.failed("transpile process missing executableSource");
                }
                return TranspileOutcome.ok(exec.asString());
            }
            return TranspileOutcome.failed(extractMessage(stderr.isBlank() ? stdout : stderr));
        } catch (IOException | InterruptedException ex) {
            if (ex instanceof InterruptedException) {
                Thread.currentThread().interrupt();
            }
            return TranspileOutcome.failed("transpile unavailable: " + ex.getMessage());
        }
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

    private String extractMessage(String body) {
        if (body == null || body.isBlank()) {
            return "transpile failed";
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

    private static String trimSlash(String base) {
        return base.endsWith("/") ? base.substring(0, base.length() - 1) : base;
    }

    private static String readFully(InputStream in) throws IOException {
        return new String(in.readAllBytes(), StandardCharsets.UTF_8);
    }

    public record TranspileOutcome(boolean ok, String executableSource, String error) {
        public static TranspileOutcome ok(String executableSource) {
            return new TranspileOutcome(true, executableSource, null);
        }

        public static TranspileOutcome failed(String error) {
            return new TranspileOutcome(false, null, error);
        }
    }
}
