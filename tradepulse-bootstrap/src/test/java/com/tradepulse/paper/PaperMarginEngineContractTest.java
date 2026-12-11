package com.tradepulse.paper;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.fail;

import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.nio.file.Paths;
import java.util.ArrayList;
import java.util.List;
import java.util.concurrent.TimeUnit;

import org.flywaydb.core.Flyway;
import org.junit.jupiter.api.Assumptions;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.TestInstance;
import org.testcontainers.DockerClientFactory;
import org.testcontainers.junit.jupiter.Container;
import org.testcontainers.junit.jupiter.Testcontainers;
import org.testcontainers.postgresql.PostgreSQLContainer;
import org.testcontainers.utility.DockerImageName;

/**
 * 模拟盘做空与杠杆（需求 A12）第 1 轮的契约测试：证明 Python 撮合引擎的 SQL
 * 与 Flyway 迁移出来的表结构对得上。
 *
 * <p>用 Testcontainers 起临时 PostgreSQL，用 Flyway Java API 把
 * {@code classpath:db/migration} 迁到最新（顺带验证 V58/V59 能在全新库干净执行），
 * 再把 {@code PG_DSN} 指过去，以 {@code runtime/python} 为工作目录运行
 * {@code tests/test_execution_margin_integration.py}。不起 Spring 上下文。
 */
@Testcontainers
@TestInstance(TestInstance.Lifecycle.PER_CLASS)
class PaperMarginEngineContractTest {

    private static final DockerImageName POSTGRES_IMAGE =
            DockerImageName.parse("postgres:16-alpine");

    @Container
    private static final PostgreSQLContainer POSTGRES =
            new PostgreSQLContainer(POSTGRES_IMAGE)
                    .withDatabaseName("tradepulse")
                    .withUsername("test")
                    .withPassword("test");

    @Test
    void pythonMarginIntegrationTestsRunAgainstMigratedSchema() throws Exception {
        Assumptions.assumeTrue(
                DockerClientFactory.instance().isDockerAvailable(),
                "Docker unavailable — Python/PostgreSQL contract test skipped");
        assertThat(POSTGRES.isRunning()).isTrue();

        Flyway flyway = Flyway.configure()
                .dataSource(POSTGRES.getJdbcUrl(), POSTGRES.getUsername(), POSTGRES.getPassword())
                .locations("classpath:db/migration")
                .load();
        assertThat(flyway.migrate().migrationsExecuted).isPositive();

        Path repoRoot = locateRepoRoot();
        Path python = repoRoot.resolve("runtime/python/.venv/bin/python");
        Assumptions.assumeTrue(
                Files.isExecutable(python),
                "runtime/python/.venv/bin/python not found — Python contract test skipped");

        String pgDsn = "postgresql://"
                + POSTGRES.getUsername()
                + ":"
                + POSTGRES.getPassword()
                + "@"
                + POSTGRES.getHost()
                + ":"
                + POSTGRES.getMappedPort(PostgreSQLContainer.POSTGRESQL_PORT)
                + "/"
                + POSTGRES.getDatabaseName();

        // 子进程输出直接落盘：pytest 失败时输出可能超过管道缓冲区（约 64K），
        // 若父进程要等退出后才读管道，子进程会阻塞在写 stdout 上直到超时。
        Path outputFile = Files.createTempFile("paper-margin-pytest-", ".log");
        Process process = null;
        try {
            ProcessBuilder builder = new ProcessBuilder(
                    python.toString(),
                    "-m",
                    "pytest",
                    "-q",
                    "-p",
                    "no:cacheprovider",
                    "-m",
                    "integration",
                    "tests/test_execution_margin_integration.py");
            builder.directory(repoRoot.resolve("runtime/python").toFile());
            builder.environment().put("PG_DSN", pgDsn);
            builder.redirectErrorStream(true);
            builder.redirectOutput(outputFile.toFile());

            process = builder.start();
            boolean finished = process.waitFor(10, TimeUnit.MINUTES);
            String output = Files.readString(outputFile, StandardCharsets.UTF_8);
            if (!finished) {
                process.destroyForcibly();
                fail("Python margin integration tests timed out (10 min):\n" + output);
            }

            if (process.exitValue() != 0) {
                fail("Python margin integration tests failed (exit " + process.exitValue() + "):\n" + output);
            }

            String summary = lastNonBlankLine(output);
            assertThat(summary)
                    .as("pytest summary must show at least one executed test:\n" + output)
                    .doesNotContain("no tests ran");
            assertThat(summary)
                    .as("all Python margin integration tests were skipped:\n" + output)
                    .contains("passed");
            assertThat(output)
                    .as("Python margin integration tests must not be skipped")
                    .doesNotContain("skipped");
        } finally {
            if (process != null && process.isAlive()) {
                process.destroyForcibly();
            }
            Files.deleteIfExists(outputFile);
        }
    }

    /** Walk up from the Surefire working directory (the module) to the repo root. */
    private static Path locateRepoRoot() {
        Path current = Paths.get(System.getProperty("user.dir")).toAbsolutePath();
        while (current != null) {
            if (Files.isDirectory(current.resolve("runtime/python"))
                    && Files.isDirectory(current.resolve("tradepulse-bootstrap"))) {
                return current;
            }
            current = current.getParent();
        }
        throw new IllegalStateException("repository root not found from " + System.getProperty("user.dir"));
    }

    private static String lastNonBlankLine(String output) {
        List<String> lines = new ArrayList<>();
        for (String line : output.split("\\R")) {
            if (!line.isBlank()) {
                lines.add(line.strip());
            }
        }
        return lines.isEmpty() ? "" : lines.get(lines.size() - 1);
    }
}
