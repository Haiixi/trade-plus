package com.tradepulse.config;

import java.io.IOException;
import java.io.InputStream;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.List;

import org.springframework.core.io.ClassPathResource;
import org.springframework.stereotype.Component;

import lombok.extern.slf4j.Slf4j;

/**
 * 平台内置脚本加载器（零交易包依赖）：优先读仓库工作区的
 * {@code runtime/python/tradepulse_runtime/chart_scripts/<name>}（源码即真源，开发/源码部署
 * 下改脚本无需重新打包），找不到时回退到打包进 jar 的
 * {@code classpath:platform-scripts/<name>}（镜像副本，容器部署兜底）。
 *
 * <p>镜像副本由单测保证与 runtime 原稿逐字节一致；两处都没有时抛 {@link IOException}。
 */
@Slf4j
@Component
public class PlatformScriptLoader {

    /** runtime 原稿的仓库相对候选目录（模块内运行 / 仓库根运行两种 cwd）。 */
    private static final List<String> RUNTIME_DIR_CANDIDATES = List.of(
            "runtime/python/tradepulse_runtime/chart_scripts",
            "../runtime/python/tradepulse_runtime/chart_scripts");

    private static final String CLASSPATH_DIR = "platform-scripts/";

    /**
     * 读取平台脚本全文（UTF-8）：runtime 原稿优先，jar 内镜像副本兜底。
     *
     * @param scriptName 脚本文件名（例如 {@code smc_structure.py}）
     */
    public String load(String scriptName) throws IOException {
        if (scriptName == null || scriptName.isBlank() || scriptName.contains("..") || scriptName.contains("/")) {
            throw new IOException("invalid platform script name: " + scriptName);
        }
        for (String dir : RUNTIME_DIR_CANDIDATES) {
            Path candidate = Path.of(dir, scriptName);
            if (Files.isRegularFile(candidate)) {
                String source = Files.readString(candidate, StandardCharsets.UTF_8);
                log.debug("platform script loaded from runtime source: {} ({})", scriptName, candidate);
                return source;
            }
        }
        ClassPathResource resource = new ClassPathResource(CLASSPATH_DIR + scriptName);
        try (InputStream in = resource.getInputStream()) {
            String source = new String(in.readAllBytes(), StandardCharsets.UTF_8);
            log.debug("platform script loaded from classpath copy: {}", scriptName);
            return source;
        }
    }
}
