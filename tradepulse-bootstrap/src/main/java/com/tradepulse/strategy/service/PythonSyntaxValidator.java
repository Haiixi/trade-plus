package com.tradepulse.strategy.service;

import java.io.IOException;
import java.io.InputStream;
import java.io.OutputStream;
import java.nio.charset.StandardCharsets;
import java.util.Optional;
import java.util.concurrent.TimeUnit;

import org.springframework.stereotype.Component;

@Component
public class PythonSyntaxValidator {

    private static final int STDERR_MAX_LEN = 500;
    private static final long TIMEOUT_SECONDS = 10;

    /**
     * @return empty if syntax is OK; otherwise a truncated stderr summary
     */
    public Optional<String> validate(String sourceText) {
        ProcessBuilder pb =
                new ProcessBuilder(
                        "python3", "-c", "import ast,sys; ast.parse(sys.stdin.read())");
        pb.redirectErrorStream(false);
        try {
            Process process = pb.start();
            try (OutputStream stdin = process.getOutputStream()) {
                stdin.write(sourceText.getBytes(StandardCharsets.UTF_8));
            }
            boolean finished = process.waitFor(TIMEOUT_SECONDS, TimeUnit.SECONDS);
            if (!finished) {
                process.destroyForcibly();
                return Optional.of("python3 ast.parse timed out");
            }
            if (process.exitValue() == 0) {
                return Optional.empty();
            }
            String stderr = readFully(process.getErrorStream());
            if (stderr.isBlank()) {
                stderr = readFully(process.getInputStream());
            }
            if (stderr.isBlank()) {
                stderr = "python3 ast.parse failed with exit " + process.exitValue();
            }
            return Optional.of(truncate(stderr.trim()));
        } catch (IOException | InterruptedException ex) {
            if (ex instanceof InterruptedException) {
                Thread.currentThread().interrupt();
            }
            return Optional.of(truncate("python3 ast.parse unavailable: " + ex.getMessage()));
        }
    }

    private static String readFully(InputStream in) throws IOException {
        return new String(in.readAllBytes(), StandardCharsets.UTF_8);
    }

    private static String truncate(String value) {
        if (value.length() <= STDERR_MAX_LEN) {
            return value;
        }
        return value.substring(0, STDERR_MAX_LEN);
    }
}
