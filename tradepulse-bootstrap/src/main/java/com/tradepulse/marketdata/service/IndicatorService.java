package com.tradepulse.marketdata.service;

import java.math.BigDecimal;
import java.sql.Timestamp;
import java.time.Instant;
import java.util.ArrayList;
import java.util.EnumSet;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.Set;

import org.springframework.http.HttpStatus;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;

import com.tradepulse.marketdata.domain.Candle;
import com.tradepulse.marketdata.dto.response.IndicatorPointResponse;
import com.tradepulse.marketdata.dto.response.IndicatorSeriesResponse;
import com.tradepulse.marketdata.dto.response.IndicatorsResponse;
import com.tradepulse.marketdata.indicator.BollCalculator;
import com.tradepulse.marketdata.indicator.EmaCalculator;
import com.tradepulse.marketdata.indicator.IndicatorBar;
import com.tradepulse.marketdata.indicator.IndicatorParams;
import com.tradepulse.marketdata.indicator.IndicatorType;
import com.tradepulse.marketdata.indicator.KdjCalculator;
import com.tradepulse.marketdata.indicator.MaCalculator;
import com.tradepulse.marketdata.indicator.MacdCalculator;
import com.tradepulse.marketdata.indicator.RsiCalculator;
import com.tradepulse.marketdata.repo.IndicatorSeriesRepository;
import com.tradepulse.marketdata.repo.InstrumentRepository;
import com.tradepulse.marketdata.support.Intervals;
import com.tradepulse.marketdata.support.MoneyFormats;
import com.tradepulse.web.ApiException;
import com.tradepulse.web.ErrorCode;

import lombok.RequiredArgsConstructor;
import tools.jackson.databind.json.JsonMapper;

@Service
@RequiredArgsConstructor
public class IndicatorService {

    private static final String SOURCE_COMPUTED = "COMPUTED";

    /**
     * Extra bars loaded before {@code limit} so MA/BOLL/MACD/KDJ/RSI have warmup room. GET never
     * materializes full history into {@code indicator_series} (that path was multi-second).
     */
    static final int REQUEST_WARMUP_BARS = 250;

    private final CandleService candleService;
    private final IndicatorSeriesRepository indicatorSeriesRepository;
    private final InstrumentRepository instrumentRepository;
    private final JdbcTemplate jdbcTemplate;
    private final JsonMapper jsonMapper;

    @Transactional(readOnly = true)
    public IndicatorsResponse getOrCompute(
            String instrumentId,
            String interval,
            Set<IndicatorType> indicators,
            Instant from,
            Instant to,
            Integer limit) {
        return getOrCompute(instrumentId, interval, indicators, from, to, limit, null);
    }

    /**
     * 指标计算入口（需求 #8）：{@code paramsJson} 为可选的 JSON 参数表
     * （例如 {@code {"MA":{"fast":7,"mid":25,"slow":99},"BOLL":{"period":20,"mult":2.5}}}）。
     * 未传/空白 → 与旧逻辑完全一致（默认常量参数）；传入 → 校验范围、动态扩大 warmup、
     * paramsHash 反映实际参数值。
     */
    @Transactional(readOnly = true)
    public IndicatorsResponse getOrCompute(
            String instrumentId,
            String interval,
            Set<IndicatorType> indicators,
            Instant from,
            Instant to,
            Integer limit,
            String paramsJson) {
        Intervals.requireSupported(interval);
        if (!instrumentRepository.existsByInstrumentId(instrumentId)) {
            throw new ApiException(ErrorCode.NOT_FOUND, HttpStatus.NOT_FOUND, "Instrument not found")
                    .withMessageZh("品种不存在");
        }
        if (indicators == null || indicators.isEmpty()) {
            throw new ApiException(
                    ErrorCode.VALIDATION_ERROR,
                    HttpStatus.BAD_REQUEST,
                    "indicators must not be empty")
                    .withMessageZh("indicators 不能为空");
        }

        Map<IndicatorType, Map<String, Object>> effectiveParams = parseParams(paramsJson);
        int safeLimit = limit == null ? 300 : Math.min(Math.max(limit, 1), 2000);
        // 动态 warmup：用户传入参数时按最大所需周期扩容（+250 基础余量），封顶 20000
        int warmupBars = REQUEST_WARMUP_BARS;
        for (IndicatorType type : indicators) {
            if (effectiveParams.containsKey(type)) {
                warmupBars = Math.max(warmupBars, warmupPeriod(type, effectiveParams.get(type)) + REQUEST_WARMUP_BARS);
            }
        }
        int barLimit = Math.min(safeLimit + warmupBars, 20_000);
        List<Candle> candles =
                candleService.loadBarsForCompute(instrumentId, interval, from, to, barLimit);

        Instant responseAsOf =
                candles.stream()
                        .map(Candle::getAsOf)
                        .max(Instant::compareTo)
                        .orElse(null);

        List<IndicatorBar> bars = candles.stream().map(this::toBar).toList();
        Map<String, IndicatorSeriesResponse> series = new LinkedHashMap<>();
        for (IndicatorType type : indicators) {
            Map<String, Object> typeParams = effectiveParams.get(type);
            String paramsHash = typeParams == null
                    ? IndicatorParams.paramsHash(type)
                    : paramsHashFor(type, typeParams);
            List<IndicatorPointResponse> points =
                    trimTail(computePoints(type, bars, typeParams), safeLimit);
            series.put(type.name(), new IndicatorSeriesResponse(paramsHash, points));
        }

        return new IndicatorsResponse(instrumentId, interval, responseAsOf, series);
    }

    /**
     * Force-recompute indicator series for one instrument × interval (full history persist).
     * Used by async recompute jobs — not the analysis-page GET path.
     */
    @Transactional
    public void recompute(String instrumentId, String interval, Set<IndicatorType> indicators) {
        Intervals.requireSupported(interval);
        if (!instrumentRepository.existsByInstrumentId(instrumentId)) {
            throw new ApiException(ErrorCode.NOT_FOUND, HttpStatus.NOT_FOUND, "Instrument not found")
                    .withMessageZh("品种不存在");
        }
        if (indicators == null || indicators.isEmpty()) {
            throw new ApiException(
                    ErrorCode.VALIDATION_ERROR,
                    HttpStatus.BAD_REQUEST,
                    "indicators must not be empty")
                    .withMessageZh("indicators 不能为空");
        }
        for (IndicatorType type : indicators) {
            recomputeSeries(instrumentId, interval, type, IndicatorParams.paramsHash(type));
        }
    }

    private void recomputeSeries(
            String instrumentId, String interval, IndicatorType type, String paramsHash) {
        List<Candle> candles = candleService.loadBarsForCompute(instrumentId, interval);
        indicatorSeriesRepository.deleteByInstrumentIdAndBarIntervalAndIndicatorAndParamsHash(
                instrumentId, interval, type.name(), paramsHash);
        if (candles.isEmpty()) {
            return;
        }

        // Defensive: aggregated/native bars must be unique by open_time for the unique key.
        List<IndicatorBar> bars = dedupeBarsByOpenTime(candles.stream().map(this::toBar).toList());
        Instant asOf =
                candles.stream()
                        .map(Candle::getAsOf)
                        .max(Instant::compareTo)
                        .orElse(candles.get(candles.size() - 1).getAsOf());

        bulkInsert(
                instrumentId,
                interval,
                type,
                paramsHash,
                computePoints(type, bars),
                asOf,
                Instant.now());
    }

    /**
     * Single JDBC batch insert instead of per-entity JPA persists: recompute writes thousands of
     * rows per instrument × interval and IDENTITY generation disables Hibernate insert batching.
     */
    private void bulkInsert(
            String instrumentId,
            String interval,
            IndicatorType type,
            String paramsHash,
            List<IndicatorPointResponse> points,
            Instant asOf,
            Instant createdAt) {
        if (points.isEmpty()) {
            return;
        }
        String sql =
                "INSERT INTO indicator_series (instrument_id, interval, indicator, params_hash,"
                        + " open_time, values_json, source, as_of, created_at)"
                        + " VALUES (?, ?, ?, ?, ?, ?::jsonb, ?, ?, ?)";
        List<Object[]> rows = new ArrayList<>(points.size());
        for (IndicatorPointResponse point : points) {
            rows.add(
                    new Object[] {
                        instrumentId,
                        interval,
                        type.name(),
                        paramsHash,
                        Timestamp.from(point.openTime()),
                        jsonMapper.writeValueAsString(point.values()),
                        SOURCE_COMPUTED,
                        Timestamp.from(asOf),
                        Timestamp.from(createdAt)
                    });
        }
        jdbcTemplate.batchUpdate(
                sql,
                rows,
                500,
                (ps, row) -> {
                    for (int i = 0; i < row.length; i++) {
                        ps.setObject(i + 1, row[i]);
                    }
                });
    }

    private static List<IndicatorBar> dedupeBarsByOpenTime(List<IndicatorBar> bars) {
        Map<Instant, IndicatorBar> byTime = new LinkedHashMap<>();
        for (IndicatorBar bar : bars) {
            byTime.put(bar.openTime(), bar);
        }
        return List.copyOf(byTime.values());
    }

    /** {@code typeParams == null} → 默认常量参数（原逻辑）；否则走参数化重载。 */
    private List<IndicatorPointResponse> computePoints(
            IndicatorType type, List<IndicatorBar> bars, Map<String, Object> typeParams) {
        if (typeParams == null) {
            return computePoints(type, bars);
        }
        return switch (type) {
            case MA -> MaCalculator.compute(
                            bars,
                            intParam(typeParams, "fast"),
                            intParam(typeParams, "mid"),
                            intParam(typeParams, "slow"))
                    .stream().map(p -> point(p.openTime(), p.values())).toList();
            case EMA -> EmaCalculator.compute(
                            bars,
                            intParam(typeParams, "fast"),
                            intParam(typeParams, "mid"),
                            intParam(typeParams, "slow"))
                    .stream().map(p -> point(p.openTime(), p.values())).toList();
            case BOLL -> BollCalculator.compute(bars, intParam(typeParams, "period"), doubleParam(typeParams, "mult"))
                    .stream().map(p -> point(p.openTime(), p.values())).toList();
            case MACD -> MacdCalculator.compute(
                            bars,
                            intParam(typeParams, "fast"),
                            intParam(typeParams, "slow"),
                            intParam(typeParams, "signal"))
                    .stream().map(p -> point(p.openTime(), p.values())).toList();
            case KDJ -> KdjCalculator.compute(
                            bars,
                            intParam(typeParams, "period"),
                            intParam(typeParams, "kSmooth"),
                            intParam(typeParams, "dSmooth"))
                    .stream().map(p -> point(p.openTime(), p.values())).toList();
            case RSI -> RsiCalculator.compute(bars, intParam(typeParams, "period"))
                    .stream().map(p -> point(p.openTime(), p.values())).toList();
        };
    }

    private List<IndicatorPointResponse> computePoints(IndicatorType type, List<IndicatorBar> bars) {
        return switch (type) {
            case MA -> MaCalculator.compute(bars).stream()
                    .map(p -> point(p.openTime(), p.values()))
                    .toList();
            case EMA -> EmaCalculator.compute(bars).stream()
                    .map(p -> point(p.openTime(), p.values()))
                    .toList();
            case BOLL -> BollCalculator.compute(bars).stream()
                    .map(p -> point(p.openTime(), p.values()))
                    .toList();
            case MACD -> MacdCalculator.compute(bars).stream()
                    .map(p -> point(p.openTime(), p.values()))
                    .toList();
            case KDJ -> KdjCalculator.compute(bars).stream()
                    .map(p -> point(p.openTime(), p.values()))
                    .toList();
            case RSI -> RsiCalculator.compute(bars).stream()
                    .map(p -> point(p.openTime(), p.values()))
                    .toList();
        };
    }

    private static IndicatorPointResponse point(Instant openTime, Map<String, BigDecimal> values) {
        Map<String, String> formatted = new LinkedHashMap<>();
        values.forEach((k, v) -> formatted.put(k, MoneyFormats.toPlain(v)));
        return new IndicatorPointResponse(openTime, formatted);
    }

    private static <T> List<T> trimTail(List<T> items, int limit) {
        if (items.size() <= limit) {
            return items;
        }
        return items.subList(items.size() - limit, items.size());
    }

    private IndicatorBar toBar(Candle candle) {
        return new IndicatorBar(
                candle.getOpenTime(),
                candle.getOpen(),
                candle.getHigh(),
                candle.getLow(),
                candle.getClose());
    }

    // ------------------------------------------------------------------
    // params 查询参数解析与校验（需求 #8）

    /** 各指标参数的取值范围（含缺省填充后的生效值校验）。 */
    private static final int P_MAX = 500;
    private static final int P_MIN_PERIOD = 2;
    private static final double BOLL_MULT_MIN = 0.1;
    private static final double BOLL_MULT_MAX = 10.0;
    private static final int KDJ_SMOOTH_MAX = 100;

    /**
     * 解析并校验可选 {@code params} JSON：{@code {"MA":{"fast":7,"mid":25,"slow":99},...}}。
     * 空白 → 空表（走默认常量参数）；缺省的参数键用默认值补齐；未知指标/未知键/非法 JSON/
     * 超出范围 → 400 VALIDATION_ERROR。
     */
    public Map<IndicatorType, Map<String, Object>> parseParams(String paramsJson) {
        if (paramsJson == null || paramsJson.isBlank()) {
            return Map.of();
        }
        Map<String, Object> raw;
        try {
            @SuppressWarnings("unchecked")
            Map<String, Object> parsed = jsonMapper.readValue(paramsJson, Map.class);
            raw = parsed;
        } catch (Exception ex) {
            throw new ApiException(
                    ErrorCode.VALIDATION_ERROR, HttpStatus.BAD_REQUEST, "params is not valid JSON")
                    .withMessageZh("params 不是合法的 JSON");
        }
        Map<IndicatorType, Map<String, Object>> out = new LinkedHashMap<>();
        for (Map.Entry<String, Object> entry : raw.entrySet()) {
            IndicatorType type = resolveIndicatorToken(entry.getKey());
            if (type == null) {
                throw paramError(
                        "indicator " + entry.getKey(),
                        "must be one of MA,EMA,BOLL,MACD,KDJ,RSI",
                        " 必须是 MA,EMA,BOLL,MACD,KDJ,RSI 之一");
            }
            if (!(entry.getValue() instanceof Map<?, ?> providedRaw) || providedRaw.isEmpty()) {
                throw paramError(entry.getKey(), "must be a non-empty object of param values", " 必须是非空的参数对象");
            }
            Map<String, Object> effective = effectiveParams(type, providedRaw);
            validateRanges(type, effective);
            out.put(type, effective);
        }
        return out;
    }

    /** 已声明键用提供值（或默认值）补齐；未声明的键一律 400。 */
    private Map<String, Object> effectiveParams(IndicatorType type, Map<?, ?> provided) {
        Map<String, Object> defaults = switch (type) {
            case MA, EMA -> Map.of(
                    "fast", (long) IndicatorParams.MA_FAST,
                    "mid", (long) IndicatorParams.MA_MID,
                    "slow", (long) IndicatorParams.MA_SLOW);
            case BOLL -> Map.of(
                    "period", (long) IndicatorParams.BOLL_PERIOD,
                    "mult", (double) IndicatorParams.BOLL_MULT);
            case MACD -> Map.of(
                    "fast", (long) IndicatorParams.MACD_FAST,
                    "slow", (long) IndicatorParams.MACD_SLOW,
                    "signal", (long) IndicatorParams.MACD_SIGNAL);
            case KDJ -> Map.of(
                    "period", (long) IndicatorParams.KDJ_PERIOD,
                    "kSmooth", (long) IndicatorParams.KDJ_SIGNAL,
                    "dSmooth", (long) IndicatorParams.KDJ_SIGNAL);
            case RSI -> Map.of("period", (long) IndicatorParams.RSI_PERIOD);
        };
        Map<String, Object> effective = new LinkedHashMap<>(defaults);
        for (Map.Entry<?, ?> entry : provided.entrySet()) {
            String key = String.valueOf(entry.getKey());
            if (!defaults.containsKey(key)) {
                throw paramError(key, "is not a declared param of " + type.name(), " 不是 " + type.name() + " 的已声明参数");
            }
            effective.put(key, numericValue(key, entry.getValue()));
        }
        return effective;
    }

    private static void validateRanges(IndicatorType type, Map<String, Object> params) {
        switch (type) {
            case MA, EMA -> {
                requireIntRange(params, "fast", 1, P_MAX);
                requireIntRange(params, "mid", 1, P_MAX);
                requireIntRange(params, "slow", 1, P_MAX);
            }
            case BOLL -> {
                requireIntRange(params, "period", P_MIN_PERIOD, P_MAX);
                requireDoubleRange(params, "mult", BOLL_MULT_MIN, BOLL_MULT_MAX);
            }
            case MACD -> {
                requireIntRange(params, "fast", 1, P_MAX);
                requireIntRange(params, "slow", 1, P_MAX);
                requireIntRange(params, "signal", 1, P_MAX);
                if (intParam(params, "fast") >= intParam(params, "slow")) {
                    throw paramError("fast", "must be < slow", " 必须小于 slow");
                }
            }
            case KDJ -> {
                requireIntRange(params, "period", P_MIN_PERIOD, P_MAX);
                requireIntRange(params, "kSmooth", 1, KDJ_SMOOTH_MAX);
                requireIntRange(params, "dSmooth", 1, KDJ_SMOOTH_MAX);
            }
            case RSI -> requireIntRange(params, "period", P_MIN_PERIOD, P_MAX);
        }
    }

    /** 该指标取数窗口需要的最大周期（动态 warmup 依据；MACD 计入 signal 平滑）。 */
    private static int warmupPeriod(IndicatorType type, Map<String, Object> params) {
        return switch (type) {
            case MA, EMA -> Math.max(intParam(params, "fast"), Math.max(intParam(params, "mid"), intParam(params, "slow")));
            case BOLL -> intParam(params, "period");
            case MACD -> Math.max(intParam(params, "fast"), intParam(params, "slow")) + intParam(params, "signal") - 1;
            case KDJ -> intParam(params, "period");
            case RSI -> intParam(params, "period");
        };
    }

    /** paramsHash 反映实际参数值（例如 MA_7_25_99 / BOLL_20_2.5）；格式与默认常量一致。 */
    private static String paramsHashFor(IndicatorType type, Map<String, Object> params) {
        return switch (type) {
            case MA -> "MA_" + intParam(params, "fast") + "_" + intParam(params, "mid") + "_" + intParam(params, "slow");
            case EMA -> "EMA_" + intParam(params, "fast") + "_" + intParam(params, "mid") + "_" + intParam(params, "slow");
            case BOLL -> "BOLL_" + intParam(params, "period") + "_" + formatMult(doubleParam(params, "mult"));
            case MACD -> "MACD_" + intParam(params, "fast") + "_" + intParam(params, "slow") + "_" + intParam(params, "signal");
            case KDJ -> "KDJ_" + intParam(params, "period") + "_" + intParam(params, "kSmooth") + "_" + intParam(params, "dSmooth");
            case RSI -> "RSI_" + intParam(params, "period");
        };
    }

    private static String formatMult(double mult) {
        return BigDecimal.valueOf(mult).stripTrailingZeros().toPlainString();
    }

    private static Object numericValue(String key, Object raw) {
        if (raw instanceof Number number) {
            double value = number.doubleValue();
            if (!Double.isFinite(value)) {
                throw paramError(key, "is not a finite number", " 不是有限数值");
            }
            return value;
        }
        if (raw instanceof String text) {
            try {
                return Double.parseDouble(text.trim());
            } catch (NumberFormatException ex) {
                throw paramError(key, "is not a number", " 不是数字");
            }
        }
        throw paramError(key, "must be a number", " 必须是数字");
    }

    private static void requireIntRange(Map<String, Object> params, String key, int min, int max) {
        double value = doubleParam(params, key);
        if (value != Math.floor(value)) {
            throw paramError(key, "must be an integer", " 必须是整数");
        }
        if (value < min || value > max) {
            throw paramError(key, "must be within " + min + ".." + max, " 必须在 " + min + ".." + max + " 范围内");
        }
    }

    private static void requireDoubleRange(Map<String, Object> params, String key, double min, double max) {
        double value = doubleParam(params, key);
        if (value < min || value > max) {
            throw paramError(key, "must be within " + min + ".." + max, " 必须在 " + min + ".." + max + " 范围内");
        }
    }

    static int intParam(Map<String, Object> params, String key) {
        return (int) Math.round(doubleParam(params, key));
    }

    static double doubleParam(Map<String, Object> params, String key) {
        Object value = params.get(key);
        if (value instanceof Number number) {
            return number.doubleValue();
        }
        if (value instanceof String text) {
            return Double.parseDouble(text.trim());
        }
        throw new IllegalStateException("missing numeric param: " + key);
    }

    private static ApiException paramError(String key, String reason, String reasonZh) {
        return new ApiException(
                ErrorCode.VALIDATION_ERROR,
                HttpStatus.BAD_REQUEST,
                "invalid params: " + key + " " + reason)
                .withMessageZh("参数不合法：" + key + reasonZh);
    }

    public static Set<IndicatorType> parseIndicators(String csv) {
        if (csv == null || csv.isBlank()) {
            throw new ApiException(
                    ErrorCode.VALIDATION_ERROR,
                    HttpStatus.BAD_REQUEST,
                    "indicators must not be empty")
                    .withMessageZh("indicators 不能为空");
        }
        Set<IndicatorType> types = EnumSet.noneOf(IndicatorType.class);
        for (String part : csv.split(",")) {
            String token = part.trim();
            if (token.isEmpty()) {
                continue;
            }
            IndicatorType resolved = resolveIndicatorToken(token);
            if (resolved == null) {
                throw new ApiException(
                        ErrorCode.VALIDATION_ERROR,
                        HttpStatus.BAD_REQUEST,
                        "Unknown indicator: "
                                + token
                                + " (supported: MA,EMA,BOLL,MACD,KDJ,RSI; aliases SMA/MA5→MA,"
                                + " BB/BOLLINGER→BOLL)")
                        .withMessageZh(
                                "未知指标："
                                        + token
                                        + "（支持 MA,EMA,BOLL,MACD,KDJ,RSI；别名 SMA/MA5→MA，"
                                        + "BB/BOLLINGER→BOLL）");
            }
            types.add(resolved);
        }
        if (types.isEmpty()) {
            throw new ApiException(
                    ErrorCode.VALIDATION_ERROR,
                    HttpStatus.BAD_REQUEST,
                    "indicators must not be empty")
                    .withMessageZh("indicators 不能为空");
        }
        return types;
    }

    /** Canonical names plus common LLM aliases (SMA/MA5 → MA, EMA is a distinct series). */
    static IndicatorType resolveIndicatorToken(String raw) {
        if (raw == null || raw.isBlank()) {
            return null;
        }
        String token = raw.trim().toUpperCase();
        return switch (token) {
            case "MA", "SMA", "MA5", "MA10", "MA20" -> IndicatorType.MA;
            case "EMA" -> IndicatorType.EMA;
            case "BOLL", "BB", "BOLLINGER", "BOLLINGERBANDS", "BOLLINGER_BANDS" -> IndicatorType.BOLL;
            case "MACD" -> IndicatorType.MACD;
            case "KDJ", "STOCH", "STOCHASTIC" -> IndicatorType.KDJ;
            case "RSI", "RELATIVESTRENGTH", "RELATIVE_STRENGTH" -> IndicatorType.RSI;
            default -> {
                try {
                    yield IndicatorType.valueOf(token);
                } catch (IllegalArgumentException ex) {
                    yield null;
                }
            }
        };
    }
}
