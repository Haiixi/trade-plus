package com.tradepulse.chart.service;

import static org.assertj.core.api.Assertions.assertThat;

import java.io.IOException;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.Set;
import java.util.concurrent.CompletableFuture;
import java.util.concurrent.TimeUnit;

import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.io.TempDir;

import tools.jackson.databind.JsonNode;
import tools.jackson.databind.json.JsonMapper;

/**
 * 评审 R4 / AC-02 探针（真实进程，不止断言 Map）：用受控子 JVM 直接调用生产
 * {@code IndicatorRuntimeClient}（HTTP 关闭）与 {@code ChartPythonClient}，本地计算入口经
 * TRADEPULSE_PYTHON_PATH 指向临时目录里的假 tradepulse_runtime 包——探针只把「哪些环境键
 * 存在」写成布尔值。子 JVM 环境仅含启动所需平台项 + 全部合成标志，因此：
 *
 * <ul>
 *   <li>隔离后：两个 worker 的进程环境对每个合成标志都应为 false；</li>
 *   <li>阳性对照：同一解释器与同一假模块走「继承环境的 ProcessBuilder」（隔离前行为）
 *       应为 true，证明探针能检出；</li>
 *   <li>配置通用 Runtime（baseUrl 非空）时：HTTP 请求的方法/路径/头/体不携带任何标志值；
 *       异常状态与不可达两种回退到本地后仍隔离；</li>
 *   <li>计算可终止：永不退出的假模块在进程超时后被强制结束（以假模块写入的 pid 验证死亡），
 *       客户端随后仍可用。</li>
 * </ul>
 *
 * 全程只输出键是否存在，不读取、不打印任何真实凭据值；标志值全部为合成假串。
 */
class ChartComputeWorkerIsolationProbeTest {

    /** 合成标志（值全部是假串）；探针与断言只判断键是否存在。 */
    private static final List<String> CANARY_KEYS = List.of(
            "PG_DSN",
            "SPRING_DATASOURCE_PASSWORD",
            "PGPASSWORD",
            "TRADEPULSE_LIVE_TRADING",
            "TRADEPULSE_REVIEW_CANARY");

    private static final Map<String, String> SYNTHETIC_CANARIES = Map.of(
            "PG_DSN", "postgresql://synthetic:synthetic@127.0.0.1:1/synthetic",
            "SPRING_DATASOURCE_PASSWORD", "synthetic-not-a-real-password",
            "PGPASSWORD", "synthetic-not-a-real-password",
            "TRADEPULSE_LIVE_TRADING", "true",
            "TRADEPULSE_REVIEW_CANARY", "synthetic-canary");

    private static final JsonMapper MAPPER = JsonMapper.builder().build();

    /** 子 JVM 里 worker 允许拿到的平台基础项（无凭据含义）。 */
    private static final Set<String> CHILD_BASE_ENV_KEYS_UPPER = Set.of(
            "PATH", "SYSTEMROOT", "SYSTEMDRIVE", "WINDIR", "COMSPEC", "PATHEXT",
            "TEMP", "TMP", "HOME", "HOMEDRIVE", "HOMEPATH", "LANG", "LC_ALL");

    @TempDir
    Path tempDir;

    // ------------------------------------------------------------------

    @Test
    void bothWorkers_runIsolated_andPositiveControlDetectsTheFlags() throws Exception {
        Path reportDir = newReportDir("probe");
        ChildResult result = runChildJvm("probe", reportDir);
        assertThat(result.exitCode())
                .as("child exit=%s stderr=%s", result.exitCode(), result.stderr())
                .isZero();

        assertThat(childOutcomeOk(reportDir, "indicator-local-outcome.json"))
                .as("v1 本地 worker 必须计算成功").isTrue();
        assertThat(childOutcomeOk(reportDir, "chart-local-outcome.json"))
                .as("v2 策略 worker 必须计算成功").isTrue();
        assertThat(childOutcomeOk(reportDir, "positive-control-outcome.json"))
                .as("阳性对照必须执行成功").isTrue();

        // 隔离后：两个 worker 的进程环境对全部合成标志都为 false
        assertThatAllKeys(reportDir.resolve("indicator-local.json"), "indicator worker (v1 local)", false);
        assertThatAllKeys(reportDir.resolve("chart-local.json"), "chart worker (v2)", false);
        // 阳性对照（继承环境）：全部为 true，证明探针能检出这些键
        assertThatAllKeys(reportDir.resolve("positive-control.json"), "positive control", true);
    }

    @Test
    void httpConfigured_requestCarriesNoFlagValues_andBothFallbacksStayIsolated() throws Exception {
        Path reportDir = newReportDir("http");
        ChildResult result = runChildJvm("http", reportDir);
        assertThat(result.exitCode())
                .as("child exit=%s stderr=%s", result.exitCode(), result.stderr())
                .isZero();

        JsonNode summary = readJson(reportDir.resolve("http-summary.json"));
        assertThat(summary.path("httpRequestsCaptured").asInt())
                .as("第 1、2 次调用必须走 HTTP 桩（第 3 次在停桩后走本地回退）").isEqualTo(2);
        assertThat(summary.path("httpOk_ok").asBoolean()).isTrue();
        assertThat(summary.path("fallback500_ok").asBoolean()).isTrue();
        assertThat(summary.path("fallback500_upstream").asBoolean()).isFalse();
        assertThat(summary.path("fallbackDead_ok").asBoolean()).isTrue();
        assertThat(summary.path("fallbackDead_upstream").asBoolean()).isFalse();

        // HTTP 请求的方法/路径/头/体不得携带任何合成标志的值
        JsonNode requests = readJson(reportDir.resolve("http-requests.json"));
        assertThat(requests.isArray()).isTrue();
        for (JsonNode request : requests) {
            String rendered = MAPPER.writeValueAsString(request);
            for (Map.Entry<String, String> canary : SYNTHETIC_CANARIES.entrySet()) {
                assertThat(rendered)
                        .as("HTTP 请求不得出现 %s 的值", canary.getKey())
                        .doesNotContain(canary.getValue());
            }
            assertThat(request.path("method").asString()).isEqualTo("POST");
            assertThat(request.path("path").asString()).isEqualTo("/v1/indicators/compute");
        }

        // 两种回退到本地后仍隔离：500 回退与不可达回退的探针都全 false
        assertThatAllKeys(reportDir.resolve("http-fallback-500.json"), "fallback after HTTP 500", false);
        assertThatAllKeys(reportDir.resolve("http-fallback-dead.json"), "fallback after unreachable", false);
    }

    @Test
    void hangingIndicatorWorker_timesOut_isForcefullyTerminated_andClientStaysUsable() throws Exception {
        Path reportDir = newReportDir("timeout");
        ChildResult result = runChildJvm("timeout", reportDir);
        assertThat(result.exitCode())
                .as("child exit=%s stderr=%s", result.exitCode(), result.stderr())
                .isZero();

        JsonNode summary = readJson(reportDir.resolve("timeout-summary.json"));
        assertThat(summary.path("timedOutAsUnavailable").asBoolean())
                .as("error=%s", summary.path("error").asString()).isTrue();
        assertThat(summary.path("pidTerminated").asBoolean())
                .as("永不退出的假模块进程必须在超时后被强制结束").isTrue();
        long elapsedMillis = summary.path("elapsedMillis").asLong();
        assertThat(elapsedMillis)
                .as("2s 进程超时应先于其它机制生效").isBetween(1_000L, 60_000L);
        assertThat(summary.path("afterTimeout_ok").asBoolean())
                .as("超时强杀后客户端必须仍可用").isTrue();

        // 超时后回归调用的隔离探针仍全 false
        assertThatAllKeys(reportDir.resolve("after-timeout.json"), "after-timeout call", false);
    }

    // ------------------------------------------------------------------
    // child JVM plumbing

    private Path newReportDir(String prefix) throws IOException {
        Path reportDir = tempDir.resolve(prefix + "-reports");
        Files.createDirectories(reportDir);
        return reportDir;
    }

    private ChildResult runChildJvm(String mode, Path reportDir) throws Exception {
        Path probeDir = tempDir.resolve("probe-python");
        writeFakeRuntimePackage(probeDir);

        List<String> command = new ArrayList<>();
        String javaCommand = ProcessHandle.current().info().command()
                .orElseThrow(() -> new IllegalStateException("cannot resolve java executable"));
        command.add(javaCommand);
        command.add("-Dfile.encoding=UTF-8");
        command.add("-cp");
        command.add(System.getProperty("java.class.path"));
        command.add(ChartWorkerEnvProbeMain.class.getName());
        command.add(mode);
        command.add(reportDir.toAbsolutePath().toString());

        ProcessBuilder pb = new ProcessBuilder(command);
        pb.redirectErrorStream(false);
        Map<String, String> env = pb.environment();
        env.clear();
        // 子 JVM 环境只含：平台基础项 + TRADEPULSE_PYTHON_PATH（指向假包）+ 全部合成标志
        for (Map.Entry<String, String> entry : System.getenv().entrySet()) {
            if (CHILD_BASE_ENV_KEYS_UPPER.contains(entry.getKey().toUpperCase(Locale.ROOT))) {
                env.put(entry.getKey(), entry.getValue());
            }
        }
        env.put("TRADEPULSE_PYTHON_PATH", probeDir.toAbsolutePath().toString());
        env.putAll(SYNTHETIC_CANARIES);

        Process process = pb.start();
        CompletableFuture<String> stdout = CompletableFuture.supplyAsync(
                () -> readFully(process));
        CompletableFuture<String> stderr = CompletableFuture.supplyAsync(
                () -> readErr(process));
        boolean finished = process.waitFor(240, TimeUnit.SECONDS);
        if (!finished) {
            process.destroyForcibly();
            throw new AssertionError("child JVM did not finish within 240s");
        }
        ChildResult result = new ChildResult(
                process.exitValue(),
                stdout.get(30, TimeUnit.SECONDS),
                stderr.get(30, TimeUnit.SECONDS));
        copyReportsForEvidence(mode, reportDir);
        return result;
    }

    /**
     * 仅测试的证据钩子：设置 -Dchart.worker.probe.evidenceDir=&lt;目录&gt; 时，把探针报告
     * （只含键是否存在的布尔值）复制到该目录供批次证据留存；默认不设置时不复制任何文件。
     */
    private static void copyReportsForEvidence(String mode, Path reportDir) {
        String evidenceDirProperty = System.getProperty("chart.worker.probe.evidenceDir");
        if (evidenceDirProperty == null || evidenceDirProperty.isBlank()) {
            return;
        }
        try {
            Path target = Path.of(evidenceDirProperty).resolve(mode);
            Files.createDirectories(target);
            try (var files = Files.list(reportDir)) {
                for (Path file : files.toList()) {
                    Files.copy(
                            file,
                            target.resolve(file.getFileName().toString()),
                            java.nio.file.StandardCopyOption.REPLACE_EXISTING);
                }
            }
        } catch (IOException ex) {
            // 证据复制失败不影响探针断言本身
        }
    }

    /**
     * 假 tradepulse_runtime 包（仅测试）：两个模块都把「哪些环境键存在」写成布尔值到
     * params 指定的报告文件，并输出最小合法响应；indicator_compute 另支持挂起模式
     * （写 pid 后永不退出）用于终止性测试。
     */
    private static void writeFakeRuntimePackage(Path probeDir) throws IOException {
        Path pkg = probeDir.resolve("tradepulse_runtime");
        Files.createDirectories(pkg);
        Files.writeString(pkg.resolve("__init__.py"), "", StandardCharsets.UTF_8);
        Files.writeString(pkg.resolve("indicator_compute.py"), INDICATOR_PROBE_PY, StandardCharsets.UTF_8);
        Files.writeString(pkg.resolve("chart_compute.py"), CHART_PROBE_PY, StandardCharsets.UTF_8);
    }

    private static final String CANARY_KEYS_PY =
            "CANARY_KEYS = [\n"
                    + "    \"PG_DSN\",\n"
                    + "    \"SPRING_DATASOURCE_PASSWORD\",\n"
                    + "    \"PGPASSWORD\",\n"
                    + "    \"TRADEPULSE_LIVE_TRADING\",\n"
                    + "    \"TRADEPULSE_REVIEW_CANARY\",\n"
                    + "]\n";

    private static final String INDICATOR_PROBE_PY = ""
            + "import json\n"
            + "import os\n"
            + "import sys\n"
            + "import time\n"
            + "\n"
            + CANARY_KEYS_PY
            + "\n"
            + "def main():\n"
            + "    raw = sys.stdin.read()\n"
            + "    try:\n"
            + "        payload = json.loads(raw) if raw else {}\n"
            + "    except Exception:\n"
            + "        payload = {}\n"
            + "    params = payload.get(\"params\") or {}\n"
            + "    if params.get(\"__probe_hang\"):\n"
            + "        pid_file = params.get(\"__probe_pid_file\")\n"
            + "        if pid_file:\n"
            + "            with open(pid_file, \"w\", encoding=\"utf-8\") as f:\n"
            + "                f.write(str(os.getpid()))\n"
            + "        while True:\n"
            + "            time.sleep(0.2)\n"
            + "    report = params.get(\"__probe_report\")\n"
            + "    if report:\n"
            + "        presence = {key: (key in os.environ) for key in CANARY_KEYS}\n"
            + "        with open(report, \"w\", encoding=\"utf-8\") as f:\n"
            + "            json.dump({\n"
            + "                \"channel\": params.get(\"__probe_channel\", \"unknown\"),\n"
            + "                \"envKeysPresent\": presence,\n"
            + "            }, f)\n"
            + "    sys.stdout.write(json.dumps({\"status\": \"OK\", \"points\": []}))\n"
            + "    sys.stdout.flush()\n"
            + "\n"
            + "if __name__ == \"__main__\":\n"
            + "    main()\n";

    private static final String CHART_PROBE_PY = ""
            + "import json\n"
            + "import os\n"
            + "import sys\n"
            + "\n"
            + CANARY_KEYS_PY
            + "\n"
            + "def main():\n"
            + "    raw = sys.stdin.read()\n"
            + "    try:\n"
            + "        payload = json.loads(raw) if raw else {}\n"
            + "    except Exception:\n"
            + "        payload = {}\n"
            + "    params = payload.get(\"params\") or {}\n"
            + "    report = params.get(\"__probe_report\")\n"
            + "    if report:\n"
            + "        presence = {key: (key in os.environ) for key in CANARY_KEYS}\n"
            + "        with open(report, \"w\", encoding=\"utf-8\") as f:\n"
            + "            json.dump({\n"
            + "                \"channel\": params.get(\"__probe_channel\", \"unknown\"),\n"
            + "                \"envKeysPresent\": presence,\n"
            + "            }, f)\n"
            + "    if payload.get(\"mode\") == \"validate\":\n"
            + "        sys.stdout.write(json.dumps({\"status\": \"OK\", \"meta\": {}}))\n"
            + "    else:\n"
            + "        sys.stdout.write(json.dumps({\n"
            + "            \"state\": {},\n"
            + "            \"consumedCount\": 0,\n"
            + "            \"lastOpenTime\": None,\n"
            + "            \"series\": {},\n"
            + "            \"events\": [],\n"
            + "        }))\n"
            + "    sys.stdout.flush()\n"
            + "\n"
            + "if __name__ == \"__main__\":\n"
            + "    main()\n";

    // ------------------------------------------------------------------
    // report parsing helpers

    private JsonNode readJson(Path file) throws IOException {
        return MAPPER.readTree(Files.readString(file, StandardCharsets.UTF_8));
    }

    private boolean childOutcomeOk(Path reportDir, String file) throws IOException {
        return readJson(reportDir.resolve(file)).path("ok").asBoolean(false);
    }

    /** 读取探针报告，断言每个合成标志的「是否存在」等于 expected（并输出逐键明细）。 */
    private void assertThatAllKeys(Path reportFile, String description, boolean expected)
            throws IOException {
        JsonNode node = readJson(reportFile);
        assertThat(node.path("channel").asString())
                .as("探针通道（%s）", description).isNotEqualTo("unknown");
        JsonNode presence = node.path("envKeysPresent");
        for (String key : CANARY_KEYS) {
            JsonNode flag = presence.get(key);
            assertThat(flag == null || flag.isNull())
                    .as("探针必须报告 %s（%s）", key, description).isFalse();
            assertThat(flag.asBoolean(false))
                    .as("%s 在 %s 的 worker 进程环境中是否存在", key, description)
                    .isEqualTo(expected);
        }
    }

    private record ChildResult(int exitCode, String stdout, String stderr) {}

    private static String readFully(Process process) {
        try {
            return new String(process.getInputStream().readAllBytes(), StandardCharsets.UTF_8);
        } catch (IOException ex) {
            return "";
        }
    }

    private static String readErr(Process process) {
        try {
            return new String(process.getErrorStream().readAllBytes(), StandardCharsets.UTF_8);
        } catch (IOException ex) {
            return "";
        }
    }
}
