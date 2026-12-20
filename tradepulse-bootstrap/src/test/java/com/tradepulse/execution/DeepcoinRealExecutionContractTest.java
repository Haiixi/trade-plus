package com.tradepulse.execution;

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
 * R20 跨语言契约测试：起临时 PostgreSQL，用 Flyway Java API 把 {@code classpath:db/migration}
 * 迁到最新（V1..V68 全新库干净执行），把 {@code PG_DSN} 指向该库，运行 Python
 * {@code tests/test_real_execution_integration.py}（回环假 Deepcoin/假 Java 准入，不访问外网）。
 * 镜像 {@link com.tradepulse.paper.PaperMarginEngineContractTest}；不起 Spring 上下文。
 */
@Testcontainers
@TestInstance(TestInstance.Lifecycle.PER_CLASS)
class DeepcoinRealExecutionContractTest {

    private static final DockerImageName POSTGRES_IMAGE =
            DockerImageName.parse("postgres:16-alpine");

    private static final String PYTHON_TEST_FILE = "tests/test_real_execution_integration.py";

    @Container
    private static final PostgreSQLContainer POSTGRES =
            new PostgreSQLContainer(POSTGRES_IMAGE)
                    .withDatabaseName("tradepulse")
                    .withUsername("test")
                    .withPassword("test");

    @Test
    void pythonRealExecutionIntegrationTestsRunAgainstMigratedSchema() throws Exception {
        Assumptions.assumeTrue(
                DockerClientFactory.instance().isDockerAvailable(),
                "Docker unavailable — Python/PostgreSQL real-execution contract test skipped");
        assertThat(POSTGRES.isRunning()).isTrue();

        Flyway flyway = Flyway.configure()
                .dataSource(POSTGRES.getJdbcUrl(), POSTGRES.getUsername(), POSTGRES.getPassword())
                .locations("classpath:db/migration")
                .load();
        assertThat(flyway.migrate().migrationsExecuted).isPositive();

        Path repoRoot = locateRepoRoot();
        String override = System.getenv("PAPER_ENGINE_PYTHON");
        Path python = override == null || override.isBlank()
                ? repoRoot.resolve("runtime/python/.venv/bin/python")
                : Paths.get(override.trim());
        Assumptions.assumeTrue(
                Files.isExecutable(python),
                python + " not found or not executable — Python real-execution contract test skipped");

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

        Path outputFile = Files.createTempFile("deepcoin-real-execution-pytest-", ".log");
        Process process = null;
        try {
            List<String> command = new ArrayList<>(List.of(
                    python.toString(),
                    "-m",
                    "pytest",
                    "-q",
                    "-p",
                    "no:cacheprovider",
                    "-m",
                    "integration",
                    PYTHON_TEST_FILE));
            ProcessBuilder builder = new ProcessBuilder(command);
            builder.directory(repoRoot.resolve("runtime/python").toFile());
            builder.environment().put("PG_DSN", pgDsn);
            builder.redirectErrorStream(true);
            builder.redirectOutput(outputFile.toFile());

            process = builder.start();
            boolean finished = process.waitFor(10, TimeUnit.MINUTES);
            String output = Files.readString(outputFile, StandardCharsets.UTF_8);
            if (!finished) {
                process.destroyForcibly();
                fail("Python real-execution integration tests timed out (10 min):\n" + output);
            }
            if (process.exitValue() != 0) {
                fail("Python real-execution integration tests failed (exit "
                        + process.exitValue() + "):\n" + output);
            }
            String summary = lastNonBlankLine(output);
            System.out.println("[pytest real-execution] " + summary);
            assertThat(summary)
                    .as("pytest summary must show at least one executed test:\n" + output)
                    .doesNotContain("no tests ran");
            assertThat(summary)
                    .as("all Python real-execution integration tests were skipped:\n" + output)
                    .contains("passed");
            assertThat(output)
                    .as("Python real-execution integration tests must not be skipped")
                    .doesNotContain("skipped");
        } finally {
            if (process != null && process.isAlive()) {
                process.destroyForcibly();
            }
            Files.deleteIfExists(outputFile);
        }
    }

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
