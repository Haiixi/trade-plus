package com.tradepulse.config;

import java.nio.file.Files;
import java.nio.file.Path;
import java.util.LinkedHashMap;
import java.util.Locale;
import java.util.Map;
import java.util.Set;

/**
 * 图表两条 Python 计算通道共用的 worker 环境白名单（单一来源）：
 *
 * <ul>
 *   <li>v2 策略 worker：chart 包 {@code ChartPythonClient}；</li>
 *   <li>v1 既有指标 worker：indicator 包 {@code IndicatorRuntimeClient} 的本地子进程分支。</li>
 * </ul>
 *
 * 放在 config 包是因为 chart 与 indicator 都允许依赖 config（反向不成立）。两侧都从这里取
 * 白名单与 PYTHONPATH 候选，避免两份名单各自漂移。worker 进程只保留运行解释器所需的平台
 * 项，其余一律丢弃——数据库连接串、口令与交易命名空间变量（PG*、DATASOURCE 口令、
 * TRADEPULSE_*）永远不会进入任何图表计算 worker。
 */
public final class PythonWorkerEnvironments {

    /** worker 允许继承的环境变量白名单（其余全部丢弃；键按大写比较，保留原始拼写）。 */
    public static final Set<String> ENV_ALLOWLIST_UPPER =
            Set.of("PATH", "SYSTEMROOT", "WINDIR", "TEMP", "TMP", "COMSPEC", "PATHEXT", "HOME", "LANG", "LC_ALL");

    private PythonWorkerEnvironments() {}

    /** 按当前 JVM 真实环境过滤出 worker 环境。 */
    public static Map<String, String> workerEnvironment() {
        return workerEnvironment(System.getenv());
    }

    /**
     * 从给定基础环境过滤出 worker 环境：只保留白名单键（保留原始键拼写），其余
     * （数据库连接串、口令、交易命名空间变量等）一律丢弃；另补 PYTHONPATH 与
     * Python UTF-8 运行所需变量。
     */
    public static Map<String, String> workerEnvironment(Map<String, String> baseEnv) {
        Map<String, String> env = new LinkedHashMap<>();
        for (Map.Entry<String, String> entry : baseEnv.entrySet()) {
            if (ENV_ALLOWLIST_UPPER.contains(entry.getKey().toUpperCase(Locale.ROOT))) {
                env.put(entry.getKey(), entry.getValue());
            }
        }
        Path pythonPath = resolvePythonPath();
        if (pythonPath != null) {
            env.put("PYTHONPATH", pythonPath.toAbsolutePath().toString());
        }
        env.put("PYTHONIOENCODING", "utf-8");
        env.put("PYTHONUTF8", "1");
        env.put("PYTHONDONTWRITEBYTECODE", "1");
        return env;
    }

    /** TRADEPULSE_PYTHON_PATH 或相对仓根的 runtime/python；找不到返回 null。 */
    public static Path resolvePythonPath() {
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
}
