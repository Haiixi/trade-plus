package com.tradepulse.indicator.service;

import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.security.NoSuchAlgorithmException;
import java.time.Instant;
import java.util.ArrayList;
import java.util.List;
import java.util.Map;
import java.util.UUID;

import org.springframework.boot.ApplicationArguments;
import org.springframework.boot.ApplicationRunner;
import org.springframework.stereotype.Component;

import com.tradepulse.chart.service.ChartPythonClient;
import com.tradepulse.config.PlatformScriptLoader;
import com.tradepulse.indicator.domain.CustomIndicator;
import com.tradepulse.indicator.repo.CustomIndicatorRepository;

import lombok.RequiredArgsConstructor;
import lombok.extern.slf4j.Slf4j;
import tools.jackson.databind.JsonNode;
import tools.jackson.databind.json.JsonMapper;

/**
 * 平台指标库幂等 seed（需求 #4）：应用启动时把 SMC 指标源码（{@code smc_structure.py}）保存为
 * {@code custom_indicators} 内的平台行——{@code builtin_key="SMC"}、{@code is_platform=true}、
 * {@code user_id=NULL}、{@code visibility=PUBLIC}、{@code schema_version=2}，所有登录用户可读、
 * 可算、可挂图表，但只读（update/delete 返回 403）。
 *
 * <p>幂等规则与平台图表产物 seed 一致：源码摘要相同 → 跳过；变化或不存在 → 先经
 * {@link ChartPythonClient#validate} 取与图表产物同源的完整 META（params_schema 与 chart_meta
 * 均派生自它），再新建或更新。校验失败 / worker 不可用只告警跳过，不阻断启动。
 */
@Slf4j
@Component
@RequiredArgsConstructor
public class PlatformIndicatorSeeder implements ApplicationRunner {

    public static final String SMC_BUILTIN_KEY = "SMC";
    static final String SMC_SCRIPT = "smc_structure.py";
    static final String SMC_NAME = "SMC 结构 · Smart Money Concepts";
    static final String SMC_DESCRIPTION =
            "Smart Money Concepts (BOS/CHoCH, Order Blocks, FVG, EQH/EQL, MTF Levels, "
                    + "Premium/Discount Zones)";
    /** 目录声明的 series（与 SMC 主输出对应；完整 series 声明在 chartMeta.params/series）。 */
    static final List<Map<String, Object>> SMC_SERIES = List.of(
            Map.of("key", "swingHigh", "type", "line", "color", "#E84A54"),
            Map.of("key", "swingLow", "type", "line", "color", "#00B883"));
    static final int SMC_SCHEMA_VERSION = 2;

    private final CustomIndicatorRepository repository;
    private final ChartPythonClient chartPythonClient;
    private final PlatformScriptLoader scriptLoader;
    private final JsonMapper jsonMapper;

    @Override
    public void run(ApplicationArguments args) {
        try {
            seed();
        } catch (Exception ex) {
            log.warn("platform indicator seed skipped: builtinKey={} reason={}", SMC_BUILTIN_KEY, ex.getMessage());
        }
    }

    private void seed() throws Exception {
        String source = scriptLoader.load(SMC_SCRIPT);
        String digest = sha256Hex(source);
        CustomIndicator existing = repository.findByBuiltinKey(SMC_BUILTIN_KEY).orElse(null);
        if (existing != null && digest.equals(sha256Hex(existing.getSourceText()))) {
            log.debug("platform indicator up-to-date: {}", SMC_BUILTIN_KEY);
            return;
        }
        ChartPythonClient.ValidateOutcome outcome = chartPythonClient.validate(source);
        if (outcome.isUnavailable()) {
            log.warn(
                    "platform indicator seed skipped (python worker unavailable): reason={}",
                    outcome.message());
            return;
        }
        if (outcome.isFailed()) {
            log.warn("platform indicator seed skipped (validation failed): reason={}", outcome.message());
            return;
        }
        JsonNode meta = outcome.meta();
        List<Map<String, Object>> paramsSchema = paramsListOf(meta);
        boolean overlay = meta.path("overlay").asBoolean(true);
        int warmup = meta.path("warmup").asInt(60);
        if (existing == null) {
            CustomIndicator indicator =
                    new CustomIndicator(
                            UUID.randomUUID(),
                            SMC_BUILTIN_KEY,
                            SMC_NAME,
                            SMC_DESCRIPTION,
                            overlay,
                            warmup,
                            paramsSchema,
                            SMC_SERIES,
                            source,
                            "ACTIVE",
                            "PUBLIC",
                            SMC_SCHEMA_VERSION,
                            meta,
                            Instant.now(),
                            Instant.now());
            repository.save(indicator);
            log.info("platform indicator created: builtinKey={}", SMC_BUILTIN_KEY);
        } else {
            existing.setName(SMC_NAME);
            existing.setDescription(SMC_DESCRIPTION);
            existing.setOverlay(overlay);
            existing.setWarmup(warmup);
            existing.setParamsSchema(paramsSchema);
            existing.setSeries(SMC_SERIES);
            existing.setSourceText(source);
            existing.setStatus("ACTIVE");
            existing.setLastError(null);
            existing.setVisibility("PUBLIC");
            existing.setSchemaVersion(SMC_SCHEMA_VERSION);
            existing.setChartMeta(meta);
            existing.setUpdatedAt(Instant.now());
            repository.save(existing);
            log.info("platform indicator updated: builtinKey={}", SMC_BUILTIN_KEY);
        }
    }

    /** META.params → List&lt;Map&lt;String,Object&gt;&gt;（自定义指标 params_schema 的既有形态）。 */
    private List<Map<String, Object>> paramsListOf(JsonNode meta) {
        List<Map<String, Object>> params = new ArrayList<>();
        JsonNode array = meta.path("params");
        for (int i = 0; i < (array.isArray() ? array.size() : 0); i++) {
            @SuppressWarnings("unchecked")
            Map<String, Object> row = (Map<String, Object>) jsonMapper.convertValue(array.get(i), Map.class);
            params.add(row);
        }
        return params;
    }

    static String sha256Hex(String text) {
        try {
            MessageDigest md = MessageDigest.getInstance("SHA-256");
            return java.util.HexFormat.of().formatHex(md.digest(text.getBytes(StandardCharsets.UTF_8)));
        } catch (NoSuchAlgorithmException ex) {
            throw new IllegalStateException("SHA-256 unavailable", ex);
        }
    }
}
