package com.tradepulse.indicator.service;

import java.time.Instant;
import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.UUID;

import org.springframework.http.HttpStatus;
import org.springframework.stereotype.Service;

import com.tradepulse.auth.security.AuthUserPrincipal;
import com.tradepulse.indicator.domain.CustomIndicator;
import com.tradepulse.indicator.dto.request.CreateCustomIndicatorRequest;
import com.tradepulse.indicator.dto.request.UpdateCustomIndicatorRequest;
import com.tradepulse.indicator.dto.response.CustomIndicatorResponse;
import com.tradepulse.indicator.dto.response.CustomIndicatorSeriesResponse;
import com.tradepulse.indicator.dto.response.CustomIndicatorSeriesResponse.Point;
import com.tradepulse.indicator.repo.CustomIndicatorRepository;
import com.tradepulse.indicator.service.IndicatorRuntimeClient.ComputeOutcome;
import com.tradepulse.indicator.service.IndicatorRuntimeClient.ValidateOutcome;
import com.tradepulse.indicator.support.CustomIndicatorSeriesCache;
import com.tradepulse.indicator.support.CustomIndicatorSeriesCache.CacheKey;
import com.tradepulse.indicator.support.CustomIndicatorSeriesCache.CachedSeries;
import com.tradepulse.indicator.support.PineScriptGuard;
import com.tradepulse.marketdata.domain.Candle;
import com.tradepulse.marketdata.repo.InstrumentRepository;
import com.tradepulse.marketdata.service.CandleService;
import com.tradepulse.marketdata.support.Intervals;
import com.tradepulse.web.ApiException;
import com.tradepulse.web.ErrorCode;

import lombok.RequiredArgsConstructor;

@Service
@RequiredArgsConstructor
public class CustomIndicatorService {

    private static final String STATUS_ACTIVE = "ACTIVE";
    private static final String STATUS_ERROR = "ERROR";
    private static final int DEFAULT_LIMIT = 300;
    private static final int MAX_LIMIT = 2000;
    private static final int MAX_BAR_LOAD = 20_000;
    private static final int MAX_SOURCE_BYTES = 256 * 1024;

    private final CustomIndicatorRepository repository;
    private final IndicatorRuntimeClient runtimeClient;
    private final CandleService candleService;
    private final InstrumentRepository instrumentRepository;
    private final CustomIndicatorSeriesCache seriesCache;

    // 注意：create/update/series 均不做 @Transactional —— 校验/取 bars 会调外部 Python
    // Runtime（最坏数十秒），包进事务会占满连接池（对齐 StrategyService 的
    // transactionTemplate 模式：外部调用在事务外，repository.save 自带事务）。

    public CustomIndicatorResponse create(
            AuthUserPrincipal principal, CreateCustomIndicatorRequest request) {
        String name = requireName(request.name());
        String description = request.description() == null ? "" : request.description().trim();
        String sourceText = requireSource(request.sourceText());
        ValidateOutcome outcome = runtimeClient.validate(sourceText);

        Instant now = Instant.now();
        CustomIndicator entity =
                new CustomIndicator(
                        UUID.randomUUID(),
                        principal.getUserId(),
                        name,
                        description,
                        outcome.overlay(),
                        outcome.warmup(),
                        outcome.params(),
                        outcome.series(),
                        sourceText,
                        outcome.ok() ? STATUS_ACTIVE : STATUS_ERROR,
                        outcome.ok() ? null : outcome.error(),
                        "PRIVATE",
                        now,
                        now);
        return toResponse(repository.save(entity));
    }

    public List<CustomIndicatorResponse> list(AuthUserPrincipal principal) {
        // 用户自定义指标在前（新→旧），平台内置指标在后
        return repository
                .findByUserIdOrPlatformTrueOrderByPlatformAscUpdatedAtDesc(principal.getUserId())
                .stream()
                .map(CustomIndicatorService::toResponse)
                .toList();
    }

    public CustomIndicatorResponse get(AuthUserPrincipal principal, UUID publicId) {
        return toResponse(requireReadable(principal.getUserId(), publicId));
    }

    public CustomIndicatorResponse update(
            AuthUserPrincipal principal, UUID publicId, UpdateCustomIndicatorRequest request) {
        CustomIndicator entity = requireWritable(principal.getUserId(), publicId);
        if (request.name() != null) {
            entity.setName(requireName(request.name()));
        }
        if (request.description() != null) {
            entity.setDescription(request.description().trim());
        }
        if (request.sourceText() != null) {
            String sourceText = requireSource(request.sourceText());
            ValidateOutcome outcome = runtimeClient.validate(sourceText);
            entity.setSourceText(sourceText);
            entity.setOverlay(outcome.overlay());
            entity.setWarmup(outcome.warmup());
            entity.setParamsSchema(outcome.params());
            entity.setSeries(outcome.series());
            entity.setStatus(outcome.ok() ? STATUS_ACTIVE : STATUS_ERROR);
            entity.setLastError(outcome.ok() ? null : outcome.error());
        }
        entity.setUpdatedAt(Instant.now());
        return toResponse(repository.save(entity));
    }

    public void delete(AuthUserPrincipal principal, UUID publicId) {
        CustomIndicator entity = requireWritable(principal.getUserId(), publicId);
        repository.delete(entity);
    }

    /** 编辑器试跑（不落库），透传 Python 校验结果。 */
    public Map<String, Object> validateOnly(String sourceText) {
        ValidateOutcome outcome = runtimeClient.validate(requireSource(sourceText));
        Map<String, Object> response = new LinkedHashMap<>();
        response.put("status", outcome.ok() ? "OK" : "FAILED");
        response.put("error", outcome.error());
        if (outcome.ok()) {
            Map<String, Object> meta = new LinkedHashMap<>();
            meta.put("overlay", outcome.overlay());
            meta.put("warmup", outcome.warmup());
            meta.put("params", outcome.params());
            meta.put("series", outcome.series());
            response.put("meta", meta);
        }
        return response;
    }

    public CustomIndicatorSeriesResponse series(
            AuthUserPrincipal principal,
            UUID publicId,
            String instrumentId,
            String interval,
            Integer limit,
            Map<String, String> paramOverrides) {
        CustomIndicator entity = requireReadable(principal.getUserId(), publicId);
        if (!STATUS_ACTIVE.equals(entity.getStatus())) {
            throw new ApiException(
                    ErrorCode.CONFLICT,
                    HttpStatus.CONFLICT,
                    "indicator is in ERROR state: " + entity.getLastError())
                    .withMessageZh("指标处于 ERROR 状态：" + entity.getLastError());
        }
        Intervals.requireSupported(interval);
        if (!instrumentRepository.existsByInstrumentId(instrumentId)) {
            throw new ApiException(ErrorCode.NOT_FOUND, HttpStatus.NOT_FOUND, "Instrument not found")
                    .withMessageZh("标的不存在");
        }

        int safeLimit = limit == null ? DEFAULT_LIMIT : Math.min(Math.max(limit, 1), MAX_LIMIT);
        Map<String, Object> params = resolveParams(entity, paramOverrides);

        // 新鲜度锚点：最新源 K 线未变 + 源码/参数相同 → 直接回放缓存，跳过取数与 Python 计算
        Instant anchor =
                candleService.latestSourceOpenTime(instrumentId, interval).orElse(null);
        CacheKey cacheKey =
                anchor == null
                        ? null
                        : new CacheKey(
                                entity.getPublicId(),
                                sourceDigest(entity),
                                instrumentId,
                                interval,
                                safeLimit,
                                paramsKey(params),
                                anchor);
        if (cacheKey != null) {
            var cached = seriesCache.get(cacheKey);
            if (cached.isPresent()) {
                return toSeriesResponse(entity, instrumentId, interval, cached.get());
            }
        }

        List<String> seriesKeys =
                entity.getSeries().stream().map(s -> String.valueOf(s.get("key"))).toList();

        int barLimit = Math.min(safeLimit + entity.getWarmup(), MAX_BAR_LOAD);
        List<Candle> candles =
                candleService.loadBarsForCompute(instrumentId, interval, null, null, barLimit);
        if (candles.isEmpty()) {
            return toSeriesResponse(entity, instrumentId, interval, null);
        }

        ComputeOutcome outcome =
                runtimeClient.compute(
                        entity.getSourceText(),
                        toBars(candles),
                        params,
                        seriesKeys,
                        safeLimit);
        if (outcome.error() != null) {
            if (outcome.upstream()) {
                // Runtime 不可达/超时 —— 基础设施故障，区别于用户代码错误
                throw new ApiException(
                        ErrorCode.UPSTREAM_ERROR,
                        HttpStatus.BAD_GATEWAY,
                        outcome.error())
                        .withMessageZh("指标计算服务出错：" + outcome.error());
            }
            throw new ApiException(
                    ErrorCode.VALIDATION_ERROR, HttpStatus.BAD_REQUEST, outcome.error())
                    .withMessageZh("指标计算出错：" + outcome.error());
        }

        Instant asOf =
                candles.stream().map(Candle::getAsOf).max(Instant::compareTo).orElse(null);
        CachedSeries computed = new CachedSeries(asOf, outcome.points());
        if (cacheKey != null) {
            seriesCache.put(cacheKey, computed);
        }
        return toSeriesResponse(entity, instrumentId, interval, computed);
    }

    private static CustomIndicatorSeriesResponse toSeriesResponse(
            CustomIndicator entity,
            String instrumentId,
            String interval,
            CachedSeries cached) {
        return new CustomIndicatorSeriesResponse(
                instrumentId,
                interval,
                cached == null ? null : cached.asOf(),
                new CustomIndicatorSeriesResponse.IndicatorRef(
                        entity.getPublicId().toString(), entity.getName(), entity.isOverlay()),
                entity.getSeries(),
                cached == null ? List.of() : cached.points());
    }

    /** 源码 SHA-256（指标被编辑后摘要变化，缓存键自然失效）。 */
    private static String sourceDigest(CustomIndicator entity) {
        try {
            byte[] hash =
                    java.security.MessageDigest.getInstance("SHA-256")
                            .digest(entity.getSourceText().getBytes(java.nio.charset.StandardCharsets.UTF_8));
            return java.util.HexFormat.of().formatHex(hash);
        } catch (java.security.NoSuchAlgorithmException ex) {
            throw new IllegalStateException("SHA-256 unavailable", ex);
        }
    }

    private static String paramsKey(Map<String, Object> params) {
        StringBuilder sb = new StringBuilder();
        params.entrySet().stream()
                .sorted(Map.Entry.comparingByKey())
                .forEach(e -> sb.append(e.getKey()).append('=').append(e.getValue()).append('&'));
        return sb.toString();
    }

    // ------------------------------------------------------------------

    private Map<String, Object> resolveParams(
            CustomIndicator entity, Map<String, String> overrides) {
        Map<String, Object> params = new LinkedHashMap<>();
        for (Map<String, Object> spec : entity.getParamsSchema()) {
            String key = String.valueOf(spec.get("key"));
            String type = String.valueOf(spec.getOrDefault("type", "float"));
            double value = toParamValue(spec, overrides.get(key));
            if (!Double.isFinite(value)) {
                throw paramError(key, overrides.get(key), "is not a finite number", "不是有限数值");
            }
            if ("int".equals(type) && value != Math.floor(value)) {
                throw paramError(key, overrides.get(key), "must be an integer", "必须是整数");
            }
            if (spec.get("min") instanceof Number min && value < min.doubleValue()) {
                throw paramError(key, value, "below min " + min, "小于最小值 " + min);
            }
            if (spec.get("max") instanceof Number max && value > max.doubleValue()) {
                throw paramError(key, value, "above max " + max, "大于最大值 " + max);
            }
            params.put(key, "int".equals(type) ? (long) value : value);
        }
        return params;
    }

    private static double toParamValue(Map<String, Object> spec, String raw) {
        if (raw == null || raw.isBlank()) {
            return ((Number) spec.getOrDefault("default", 0)).doubleValue();
        }
        try {
            return Double.parseDouble(raw.trim());
        } catch (NumberFormatException ex) {
            throw paramError(spec.get("key"), raw, "is not a number", "不是数字");
        }
    }

    private static ApiException paramError(
            Object key, Object value, String reason, String reasonZh) {
        return new ApiException(
                ErrorCode.VALIDATION_ERROR,
                HttpStatus.BAD_REQUEST,
                "invalid indicator param " + key + "=" + value + " (" + reason + ")")
                .withMessageZh("无效的指标参数 " + key + "=" + value + "（" + reasonZh + "）");
    }

    private static List<Map<String, String>> toBars(List<Candle> candles) {
        List<Map<String, String>> bars = new ArrayList<>(candles.size());
        for (Candle candle : candles) {
            Map<String, String> bar = new LinkedHashMap<>();
            bar.put("openTime", candle.getOpenTime().toString());
            bar.put("open", candle.getOpen().toPlainString());
            bar.put("high", candle.getHigh().toPlainString());
            bar.put("low", candle.getLow().toPlainString());
            bar.put("close", candle.getClose().toPlainString());
            bar.put("volume", candle.getVolume().toPlainString());
            bars.add(bar);
        }
        return bars;
    }

    /** 读路径（get/series）：用户自定义指标或平台内置指标都可读。 */
    private CustomIndicator requireReadable(Long userId, UUID publicId) {
        return repository
                .findByUserIdAndPublicId(userId, publicId)
                .or(() -> repository.findByPublicIdAndPlatformTrue(publicId))
                .orElseThrow(
                        () ->
                                new ApiException(
                                        ErrorCode.NOT_FOUND, HttpStatus.NOT_FOUND,
                                        "Indicator not found")
                                        .withMessageZh("指标不存在"));
    }

    /** 写路径（update/delete）：平台内置指标只读，明确 403。 */
    private CustomIndicator requireWritable(Long userId, UUID publicId) {
        CustomIndicator owned =
                repository.findByUserIdAndPublicId(userId, publicId).orElse(null);
        if (owned != null) {
            return owned;
        }
        if (repository.findByPublicIdAndPlatformTrue(publicId).isPresent()) {
            throw new ApiException(
                    ErrorCode.FORBIDDEN,
                    HttpStatus.FORBIDDEN,
                    "Platform built-in indicator is read-only")
                    .withMessageZh("平台内置指标只读");
        }
        throw new ApiException(ErrorCode.NOT_FOUND, HttpStatus.NOT_FOUND, "Indicator not found")
                .withMessageZh("指标不存在");
    }

    private static String requireName(String raw) {
        if (raw == null || raw.isBlank()) {
            throw new ApiException(
                    ErrorCode.VALIDATION_ERROR, HttpStatus.BAD_REQUEST, "name must not be blank")
                    .withMessageZh("name 不能为空");
        }
        return raw.trim();
    }

    private static String requireSource(String raw) {
        if (raw == null || raw.isBlank()) {
            throw new ApiException(
                    ErrorCode.VALIDATION_ERROR,
                    HttpStatus.BAD_REQUEST,
                    "sourceText must not be blank")
                    .withMessageZh("必须提供 sourceText");
        }
        if (raw.getBytes(java.nio.charset.StandardCharsets.UTF_8).length > MAX_SOURCE_BYTES) {
            throw new ApiException(
                    ErrorCode.VALIDATION_ERROR,
                    HttpStatus.BAD_REQUEST,
                    "sourceText exceeds 256KB limit")
                    .withMessageZh("sourceText 超过 256KB 上限");
        }
        // Pine 误贴守卫：先于 Python 校验拦截（Python 侧只会给出生涩的语法报错）
        PineScriptGuard.requireNotPine(raw);
        return raw;
    }

    private static CustomIndicatorResponse toResponse(CustomIndicator entity) {
        return new CustomIndicatorResponse(
                entity.getPublicId(),
                entity.getName(),
                entity.getDescription(),
                entity.isOverlay(),
                entity.getWarmup(),
                entity.getParamsSchema(),
                entity.getSeries(),
                entity.getStatus(),
                entity.getLastError(),
                entity.getSourceText(),
                entity.getCreatedAt(),
                entity.getUpdatedAt(),
                entity.isPlatform(),
                entity.getBuiltinKey(),
                entity.getSchemaVersion());
    }
}
