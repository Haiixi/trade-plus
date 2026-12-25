package com.tradepulse.config;

import java.io.IOException;
import java.io.InputStream;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.List;

import org.junit.jupiter.api.Test;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatThrownBy;

/**
 * 平台脚本镜像副本一致性（需求 #3/#4）：classpath:platform-scripts/ 下的两份脚本必须与
 * runtime/python/tradepulse_runtime/chart_scripts/ 原稿逐字节一致（UTF-8 文本比对）。
 * 原稿变更后必须同步副本，否则容器部署会静默回退到旧源码。
 */
class PlatformScriptSyncTest {

    private static final List<String> SCRIPTS = List.of(
            "smc_structure.py", "supertrend_special_patterns.py");

    private final PlatformScriptLoader loader = new PlatformScriptLoader();

    @Test
    void classpathCopies_matchRuntimeSourcesByteForByte() throws IOException {
        for (String script : SCRIPTS) {
            String runtime = Files.readString(runtimePath(script), StandardCharsets.UTF_8);
            String classpathCopy = readClasspathCopy(script);
            assertThat(classpathCopy)
                    .as("platform-scripts/%s 必须与 runtime/python/tradepulse_runtime/chart_scripts/%s 一致",
                            script, script)
                    .isEqualTo(runtime);
        }
    }

    @Test
    void loader_prefersRuntimeSource_andRejectsBadNames() throws IOException {
        String runtime = Files.readString(runtimePath("smc_structure.py"), StandardCharsets.UTF_8);
        // 开发/源码部署（cwd = 模块或仓库根）：优先 runtime 原稿
        assertThat(loader.load("smc_structure.py")).isEqualTo(runtime);
        // 名字校验：拒绝路径穿越与子目录
        assertThatThrownBy(() -> loader.load("../platform-scripts/smc_structure.py"))
                .isInstanceOf(IOException.class);
        assertThatThrownBy(() -> loader.load("sub/smc_structure.py")).isInstanceOf(IOException.class);
    }

    private static String readClasspathCopy(String script) throws IOException {
        try (InputStream in = PlatformScriptSyncTest.class.getResourceAsStream("/platform-scripts/" + script)) {
            assertThat(in).as("classpath:platform-scripts/%s 必须存在", script).isNotNull();
            return new String(in.readAllBytes(), StandardCharsets.UTF_8);
        }
    }

    private static Path runtimePath(String script) {
        for (Path candidate : new Path[] {
                Path.of("runtime", "python", "tradepulse_runtime", "chart_scripts", script),
                Path.of("..", "runtime", "python", "tradepulse_runtime", "chart_scripts", script)}) {
            if (Files.exists(candidate)) {
                return candidate;
            }
        }
        throw new IllegalStateException("runtime script not found: " + script);
    }
}
