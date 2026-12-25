package com.tradepulse.chart;

import java.io.IOException;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.ArrayList;
import java.util.List;
import java.util.regex.Pattern;
import java.util.stream.Stream;

import org.junit.jupiter.api.Test;

import static org.assertj.core.api.Assertions.assertThat;

/**
 * 静态隔离守卫（无 Spring）：图表实现按构造就不具备交易能力与凭据。
 *
 * <ul>
 *   <li>chart 主代码包：不 import/引用任何交易包（strategy/subscription/paper/exchange/book/
 *       backtest/agent/mcp），不出现交易仓储/通知发布器/JDBC 事务设施，无 @Transactional 写路径；</li>
 *   <li>接入图表的两份 marketdata/ws 既有文件：只引用 ChartIncrementService / ChartWsDispatcher，
 *       不引用交易包；</li>
 *   <li>ChartPythonClient：worker 环境走白名单源码常量，源码不出现 PG_DSN；</li>
 *   <li>Python 图表宿主与参考脚本：不 import 网络/数据库/交易执行模块（与 Python 静态测试镜像）。</li>
 * </ul>
 */
class ChartPackageIsolationTest {

    private static final Pattern FORBIDDEN_TRADING_PACKAGE_IMPORT = Pattern.compile(
            "import\\s+com\\.tradepulse\\.(strategy|subscription|paper|exchange|book|backtest|agent|mcp)\\.");
    private static final Pattern FORBIDDEN_TRADING_PACKAGE_FQN = Pattern.compile(
            "com\\.tradepulse\\.(strategy|subscription|paper|exchange|book|backtest|agent|mcp)\\.");
    private static final List<String> FORBIDDEN_TOKENS = List.of(
            "SignalRepository",
            "OrderRepository",
            "FillRepository",
            "PositionRepository",
            "NotifyPublisher",
            "JdbcTemplate",
            "DataSource",
            "EntityManager",
            "@Transactional");
    /** Python 图表宿主/参考脚本禁止 import 的顶层模块（镜像 runtime/python 静态测试）。 */
    private static final List<String> FORBIDDEN_PYTHON_MODULES = List.of(
            "psycopg",
            "socket",
            "httpx",
            "websockets",
            "urllib",
            "strategy_runner",
            "execution_engine");
    private static final Pattern PYTHON_IMPORT = Pattern.compile("^\\s*import\\s+([A-Za-z_][\\w.]*)");
    private static final Pattern PYTHON_FROM = Pattern.compile("^\\s*from\\s+([A-Za-z_][\\w.]*)\\s+import");

    // ------------------------------------------------------------------

    @Test
    void chartMainPackage_hasNoTradingCapabilityOrCredentials() throws IOException {
        List<Path> files = javaFilesUnder(modulePath("src", "main", "java", "com", "tradepulse", "chart"));
        assertThat(files).as("chart 主代码包必须存在且被扫描到").hasSizeGreaterThan(10);

        List<String> violations = new ArrayList<>();
        for (Path file : files) {
            String code = stripComments(Files.readString(file, StandardCharsets.UTF_8));
            String rel = modulePath("src", "main", "java").relativize(file).toString();
            if (FORBIDDEN_TRADING_PACKAGE_IMPORT.matcher(code).find()) {
                violations.add(rel + ": forbidden trading package import");
            }
            if (FORBIDDEN_TRADING_PACKAGE_FQN.matcher(code).find()) {
                violations.add(rel + ": forbidden trading package fully-qualified reference");
            }
            for (String token : FORBIDDEN_TOKENS) {
                if (code.contains(token)) {
                    violations.add(rel + ": forbidden token " + token);
                }
            }
        }
        assertThat(violations).as("chart 包交易能力/凭据静态违规").isEmpty();
    }

    @Test
    void wiredMarketdataWsFiles_referenceOnlyChartEntryPoints() throws IOException {
        Path wsDir = modulePath("src", "main", "java", "com", "tradepulse", "marketdata", "ws");
        Path listener = wsDir.resolve("CandleNotifyListener.java");
        Path handler = wsDir.resolve("MarketdataWsHandler.java");
        assertThat(listener).exists();
        assertThat(handler).exists();

        String listenerCode = Files.readString(listener, StandardCharsets.UTF_8);
        assertThat(listenerCode).as("candle 通知监听必须接图表增量服务")
                .contains("ChartIncrementService");
        String handlerCode = Files.readString(handler, StandardCharsets.UTF_8);
        assertThat(handlerCode).as("行情 WS 入口必须接图表分发器")
                .contains("ChartWsDispatcher");

        for (String name : List.of("CandleNotifyListener.java", "MarketdataWsHandler.java")) {
            String code = Files.readString(wsDir.resolve(name), StandardCharsets.UTF_8);
            assertThat(FORBIDDEN_TRADING_PACKAGE_IMPORT.matcher(code).find())
                    .as("%s 不得 import 交易包", name).isFalse();
            assertThat(FORBIDDEN_TRADING_PACKAGE_FQN.matcher(code).find())
                    .as("%s 不得全限定引用交易包", name).isFalse();
        }
    }

    @Test
    void chartPythonClient_keepsEnvAllowlistAndNeverReadsPgDsn() throws IOException {
        Path client = modulePath("src", "main", "java", "com", "tradepulse", "chart", "service",
                "ChartPythonClient.java");
        assertThat(client).exists();
        String source = Files.readString(client, StandardCharsets.UTF_8);
        assertThat(source).as("worker 环境必须走白名单常量").contains("ENV_ALLOWLIST_UPPER");
        // 去注释后扫描：javadoc 中的说明文字不算「读取」
        assertThat(stripComments(source)).as("ChartPythonClient 代码不得引用 PG_DSN")
                .doesNotContain("PG_DSN");
    }

    /** 评审 R4 / AC-02：v1 既有指标 worker 与 v2 策略 worker 共用单一来源白名单，且不再继承环境。 */
    @Test
    void computeWorkerClients_shareSingleEnvAllowlistSource_andV1WorkerStopsInheritingEnv() throws IOException {
        Path chartClient = modulePath("src", "main", "java", "com", "tradepulse", "chart", "service",
                "ChartPythonClient.java");
        Path indicatorClient = modulePath("src", "main", "java", "com", "tradepulse", "indicator",
                "service", "IndicatorRuntimeClient.java");
        Path shared = modulePath("src", "main", "java", "com", "tradepulse", "config",
                "PythonWorkerEnvironments.java");
        assertThat(chartClient).exists();
        assertThat(indicatorClient).exists();
        assertThat(shared).exists();

        String chartCode = stripComments(Files.readString(chartClient, StandardCharsets.UTF_8));
        String indicatorCode = stripComments(Files.readString(indicatorClient, StandardCharsets.UTF_8));
        String sharedCode = stripComments(Files.readString(shared, StandardCharsets.UTF_8));

        // 单一来源：白名单定义只在 PythonWorkerEnvironments，两侧客户端都引用它。
        assertThat(sharedCode).as("白名单单一来源必须持有 ENV_ALLOWLIST_UPPER").contains("ENV_ALLOWLIST_UPPER");
        assertThat(chartCode).as("ChartPythonClient 必须引用共享白名单").contains("PythonWorkerEnvironments");
        assertThat(indicatorCode).as("IndicatorRuntimeClient 必须引用共享白名单").contains("PythonWorkerEnvironments");

        // v1 本地子进程分支：先清空再灌白名单，不再继承父进程环境。
        assertThat(indicatorCode).as("既有指标 worker 启动前必须 env.clear()").contains("env.clear()");
        assertThat(indicatorCode).as("既有指标 worker 代码不得引用 PG_DSN").doesNotContain("PG_DSN");
        assertThat(sharedCode).as("共享白名单代码不得引用 PG_DSN").doesNotContain("PG_DSN");
    }

    @Test
    void pythonChartHostAndReferenceScript_importNoNetworkingOrTradingModules() throws IOException {
        List<Path> files = List.of(
                resolveRuntime("runtime", "python", "tradepulse_runtime", "chart_compute.py"),
                resolveRuntime("runtime", "python", "tradepulse_runtime", "chart_scripts",
                        "supertrend_special_patterns.py"));
        assertThat(files).allMatch(Files::exists);

        for (Path file : files) {
            List<String> lines = Files.readAllLines(file, StandardCharsets.UTF_8);
            List<String> violations = new ArrayList<>();
            for (int i = 0; i < lines.size(); i++) {
                String line = lines.get(i);
                String top = topLevelModule(line);
                if (top == null) {
                    continue;
                }
                if (FORBIDDEN_PYTHON_MODULES.contains(top)) {
                    violations.add(file.getFileName() + ":" + (i + 1) + " imports " + top);
                }
            }
            assertThat(violations).as("Python 图表文件禁止 import 网络/交易模块").isEmpty();
        }
    }

    // ------------------------------------------------------------------
    // helpers

    /** 测试 JVM 的 user.dir = 模块目录（surefire），候选序兼容模块内/仓库根两种运行方式。 */
    private static Path modulePath(String... segments) {
        for (Path candidate : new Path[] {
                Path.of("", segments),
                Path.of("tradepulse-bootstrap", segments)}) {
            if (Files.exists(candidate)) {
                return candidate;
            }
        }
        throw new IllegalStateException("module path not found: " + Path.of("", segments));
    }

    private static Path resolveRuntime(String... segments) {
        for (Path candidate : new Path[] {
                Path.of("", segments),
                Path.of("..", segments)}) {
            if (Files.exists(candidate)) {
                return candidate;
            }
        }
        throw new IllegalStateException("runtime file not found: " + Path.of("", segments));
    }

    private static List<Path> javaFilesUnder(Path root) throws IOException {
        assertThat(Files.isDirectory(root)).isTrue();
        try (Stream<Path> stream = Files.walk(root)) {
            return stream
                    .filter(p -> p.toString().endsWith(".java"))
                    .sorted()
                    .toList();
        }
    }

    /** 去掉单行与块注释（字符串保留；仅用于静态守卫的保守近似）。 */
    private static String stripComments(String source) {
        StringBuilder out = new StringBuilder(source.length());
        boolean inLineComment = false;
        boolean inBlockComment = false;
        for (int i = 0; i < source.length(); i++) {
            char c = source.charAt(i);
            char next = i + 1 < source.length() ? source.charAt(i + 1) : '\0';
            if (inLineComment) {
                if (c == '\n') {
                    inLineComment = false;
                    out.append(c);
                }
                continue;
            }
            if (inBlockComment) {
                if (c == '*' && next == '/') {
                    inBlockComment = false;
                    i++;
                }
                continue;
            }
            if (c == '/' && next == '/') {
                inLineComment = true;
                i++;
                continue;
            }
            if (c == '/' && next == '*') {
                inBlockComment = true;
                i++;
                continue;
            }
            out.append(c);
        }
        return out.toString();
    }

    private static String topLevelModule(String line) {
        var importMatch = PYTHON_IMPORT.matcher(line);
        if (importMatch.find()) {
            return importMatch.group(1).split("\\.")[0];
        }
        var fromMatch = PYTHON_FROM.matcher(line);
        if (fromMatch.find()) {
            return fromMatch.group(1).split("\\.")[0];
        }
        return null;
    }
}
