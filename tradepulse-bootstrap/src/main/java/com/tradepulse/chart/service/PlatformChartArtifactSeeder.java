package com.tradepulse.chart.service;

import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.security.NoSuchAlgorithmException;
import java.time.Instant;
import java.util.List;
import java.util.UUID;

import org.springframework.boot.ApplicationArguments;
import org.springframework.boot.ApplicationRunner;
import org.springframework.stereotype.Component;

import com.tradepulse.chart.domain.ChartArtifact;
import com.tradepulse.chart.repo.ChartArtifactRepository;
import com.tradepulse.config.PlatformScriptLoader;

import lombok.RequiredArgsConstructor;
import lombok.extern.slf4j.Slf4j;
import tools.jackson.databind.JsonNode;

/**
 * 平台内置图表产物幂等 seed（需求 #3/#4）：应用启动时把 SMC 指标脚本与超级趋势特殊形态
 * 策略脚本 upsert 成 {@code is_platform=true, user_id=NULL} 的图表产物，所有登录用户都能
 * 在行情图上直接挂载（{@code sourceRef.kind=artifact}）。
 *
 * <p>幂等规则：按 {@code builtin_key} 查既有行，源码 SHA-256 摘要相同 → 跳过（不重复跑
 * Python）；摘要变化或不存在 → 先走 {@link ChartPythonClient#validate} 取完整 META，再新建
 * 或更新。校验失败 / worker 不可用时只告警并跳过，绝不阻断应用启动。
 *
 * <p>交易隔离：本类（chart 包）只依赖 chart/config 包与 chart 仓储，无 @Transactional、
 * 无 JDBC 设施、无交易包引用（{@code ChartPackageIsolationTest} 守卫）。
 */
@Slf4j
@Component
@RequiredArgsConstructor
public class PlatformChartArtifactSeeder implements ApplicationRunner {

    static final String SMC_BUILTIN_KEY = "SMC";
    static final String SUPERTREND_BUILTIN_KEY = "SUPERTREND_SPECIAL_PATTERNS";

    private static final record PlatformScript(
            String builtinKey, String kind, String scriptName) {}

    private static final List<PlatformScript> PLATFORM_SCRIPTS = List.of(
            new PlatformScript(SMC_BUILTIN_KEY, "INDICATOR", "smc_structure.py"),
            new PlatformScript(SUPERTREND_BUILTIN_KEY, "STRATEGY", "supertrend_special_patterns.py"));

    private final ChartArtifactRepository artifactRepository;
    private final ChartPythonClient chartPythonClient;
    private final PlatformScriptLoader scriptLoader;

    @Override
    public void run(ApplicationArguments args) {
        for (PlatformScript script : PLATFORM_SCRIPTS) {
            try {
                seed(script);
            } catch (Exception ex) {
                // 平台产物 seed 失败不阻断启动：日志告警，图表功能照常（私有产物不受影响）
                log.warn(
                        "platform chart artifact seed skipped: builtinKey={} reason={}",
                        script.builtinKey(),
                        ex.getMessage());
            }
        }
    }

    private void seed(PlatformScript script) throws Exception {
        String source = scriptLoader.load(script.scriptName());
        String digest = sha256Hex(source);
        ChartArtifact existing = artifactRepository.findByBuiltinKey(script.builtinKey()).orElse(null);
        if (existing != null && digest.equals(existing.getSourceDigest())) {
            log.debug("platform chart artifact up-to-date: {}", script.builtinKey());
            return;
        }
        ChartPythonClient.ValidateOutcome outcome = chartPythonClient.validate(source);
        if (outcome.isUnavailable()) {
            log.warn(
                    "platform chart artifact seed skipped (python worker unavailable): builtinKey={} reason={}",
                    script.builtinKey(),
                    outcome.message());
            return;
        }
        if (outcome.isFailed()) {
            log.warn(
                    "platform chart artifact seed skipped (validation failed): builtinKey={} reason={}",
                    script.builtinKey(),
                    outcome.message());
            return;
        }
        JsonNode meta = outcome.meta();
        if (existing == null) {
            ChartArtifact artifact =
                    new ChartArtifact(
                            UUID.randomUUID(),
                            script.builtinKey(),
                            script.kind(),
                            meta.path("name").asString(script.builtinKey()),
                            "PYTHON",
                            source,
                            digest,
                            meta.path("overlay").asBoolean(false),
                            meta.path("warmup").asInt(0),
                            meta,
                            Instant.now());
            artifactRepository.save(artifact);
            log.info("platform chart artifact created: builtinKey={}", script.builtinKey());
        } else {
            existing.setKind(script.kind());
            existing.setName(meta.path("name").asString(existing.getName()));
            existing.setSourceText(source);
            existing.setSourceDigest(digest);
            existing.setOverlay(meta.path("overlay").asBoolean(false));
            existing.setWarmup(meta.path("warmup").asInt(0));
            existing.setMeta(meta);
            artifactRepository.save(existing);
            log.info("platform chart artifact updated: builtinKey={}", script.builtinKey());
        }
    }

    static String sha256Hex(String text) {
        try {
            MessageDigest md = MessageDigest.getInstance("SHA-256");
            return java.util.HexFormat.of().formatHex(
                    md.digest(text.getBytes(StandardCharsets.UTF_8)));
        } catch (NoSuchAlgorithmException ex) {
            throw new IllegalStateException("SHA-256 unavailable", ex);
        }
    }
}
