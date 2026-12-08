package com.tradepulse.marketdata.adapter;

import java.math.BigDecimal;
import java.math.RoundingMode;
import java.time.LocalDate;
import java.time.LocalDateTime;
import java.time.ZoneId;
import java.time.format.DateTimeFormatter;
import java.time.format.DateTimeParseException;
import java.util.ArrayList;
import java.util.LinkedHashSet;
import java.util.List;
import java.util.Set;
import java.util.regex.Matcher;
import java.util.regex.Pattern;

import org.springframework.beans.factory.annotation.Qualifier;
import org.springframework.http.HttpStatus;
import org.springframework.stereotype.Component;
import org.springframework.web.client.RestClient;
import org.springframework.web.client.RestClientException;

import com.tradepulse.marketdata.adapter.EastMoneyCnTrendAdapter.FetchedTrend;
import com.tradepulse.marketdata.adapter.EastMoneyCnTrendAdapter.TrendPoint;
import com.tradepulse.marketdata.support.CnSymbolCodes;
import com.tradepulse.web.ApiException;
import com.tradepulse.web.ErrorCode;

import tools.jackson.databind.JsonNode;
import tools.jackson.databind.json.JsonMapper;

/**
 * Sina intraday trend (分时) fallback: 1-minute K-lines carry per-minute amount, so the
 * session 均价 is cumulative amount / cumulative volume, and the previous daily close
 * supplies preClose.
 */
@Component
public class SinaCnTrendAdapter {

    private static final ZoneId SHANGHAI = ZoneId.of("Asia/Shanghai");
    private static final DateTimeFormatter MINUTE = DateTimeFormatter.ofPattern("yyyy-MM-dd HH:mm:ss");
    private static final DateTimeFormatter DAY = DateTimeFormatter.ofPattern("yyyy-MM-dd");
    private static final Pattern JSONP = Pattern.compile("\\(\\[(.*)\\]\\);?\\s*$", Pattern.DOTALL);
    private static final int MAX_DAYS = 5;
    private static final int MINUTES_PER_DAY = 260;

    private final RestClient sinaKlineRestClient;
    private final JsonMapper jsonMapper;

    public SinaCnTrendAdapter(
            @Qualifier("sinaKlineRestClient") RestClient sinaKlineRestClient,
            JsonMapper jsonMapper) {
        this.sinaKlineRestClient = sinaKlineRestClient;
        this.jsonMapper = jsonMapper;
    }

    public FetchedTrend fetchTrend(String symbol, int ndays) {
        String providerCode = CnSymbolCodes.sinaProviderCode(symbol);
        int days = Math.min(Math.max(ndays, 1), MAX_DAYS);
        String minutes = fetchRaw(providerCode, 1, days * MINUTES_PER_DAY);
        String daily = fetchRaw(providerCode, 240, 2);
        return assemble(minutes, daily, days);
    }

    private String fetchRaw(String providerCode, int scale, int datalen) {
        String path = "/cn/api/jsonp_v2.php/var%20_TREND_" + providerCode + "=/CN_MarketData.getKLineData";
        try {
            return sinaKlineRestClient
                    .get()
                    .uri(
                            uriBuilder ->
                                    uriBuilder
                                            .path(path)
                                            .queryParam("symbol", providerCode)
                                            .queryParam("scale", scale)
                                            .queryParam("ma", "no")
                                            .queryParam("datalen", datalen)
                                            .build())
                    .retrieve()
                    .body(String.class);
        } catch (RestClientException ex) {
            throw new ApiException(
                    ErrorCode.UPSTREAM_ERROR,
                    HttpStatus.BAD_GATEWAY,
                    "Sina trend request failed: " + ex.getMessage())
                    .withMessageZh("新浪分时请求失败：" + ex.getMessage());
        }
    }

    /** Pure assembly for tests: minutes JSONP + daily JSONP -> trend with cumulative 均价. */
    public FetchedTrend assemble(String minutesJsonp, String dailyJsonp, int ndays) {
        List<JsonNode> minutes = parseJsonp(minutesJsonp);
        if (minutes.isEmpty()) {
            return new FetchedTrend(null, List.of());
        }
        Set<LocalDate> dates = new LinkedHashSet<>();
        for (JsonNode row : minutes) {
            LocalDate date = parseDate(text(row, "day"));
            if (date != null) {
                dates.add(date);
            }
        }
        // Keep only the latest ndays sessions; Sina returns whole sessions back in time.
        List<LocalDate> keep = dates.stream().skip(Math.max(0, dates.size() - ndays)).toList();

        BigDecimal preClose = resolvePreClose(parseJsonp(dailyJsonp), keep.isEmpty() ? null : keep.get(0));
        List<TrendPoint> points = new ArrayList<>(minutes.size());
        LocalDate currentDate = null;
        BigDecimal cumAmount = BigDecimal.ZERO;
        BigDecimal cumVolume = BigDecimal.ZERO;
        for (JsonNode row : minutes) {
            String day = text(row, "day");
            if (day == null) {
                continue;
            }
            LocalDateTime time;
            try {
                time = LocalDateTime.parse(day, MINUTE);
            } catch (DateTimeParseException ex) {
                continue;
            }
            if (!keep.contains(time.toLocalDate())) {
                continue;
            }
            BigDecimal close = decimal(row, "close");
            BigDecimal volume = decimal(row, "volume");
            BigDecimal amount = decimal(row, "amount");
            if (close == null || volume == null) {
                continue;
            }
            if (amount == null) {
                amount = BigDecimal.ZERO;
            }
            if (!time.toLocalDate().equals(currentDate)) {
                currentDate = time.toLocalDate();
                cumAmount = BigDecimal.ZERO;
                cumVolume = BigDecimal.ZERO;
            }
            cumAmount = cumAmount.add(amount);
            cumVolume = cumVolume.add(volume);
            BigDecimal avg =
                    cumVolume.signum() > 0
                            ? cumAmount.divide(cumVolume, 3, RoundingMode.HALF_UP)
                            : null;
            points.add(new TrendPoint(time.atZone(SHANGHAI).toInstant(), close, avg, volume));
        }
        return new FetchedTrend(preClose, points);
    }

    private static BigDecimal resolvePreClose(List<JsonNode> daily, LocalDate firstTrendDate) {
        BigDecimal fallback = null;
        for (JsonNode row : daily) {
            LocalDate date = parseDate(text(row, "day"));
            BigDecimal close = decimal(row, "close");
            if (close == null) {
                continue;
            }
            if (firstTrendDate == null || (date != null && date.isBefore(firstTrendDate))) {
                return close;
            }
            fallback = close;
        }
        return fallback;
    }

    private List<JsonNode> parseJsonp(String payload) {
        if (payload == null || payload.isBlank()) {
            return List.of();
        }
        Matcher matcher = JSONP.matcher(payload.trim());
        if (!matcher.find()) {
            throw new ApiException(
                    ErrorCode.UPSTREAM_ERROR,
                    HttpStatus.BAD_GATEWAY,
                    "unexpected Sina trend response")
                    .withMessageZh("新浪分时响应格式异常");
        }
        JsonNode array;
        try {
            array = jsonMapper.readTree("[" + matcher.group(1) + "]");
        } catch (Exception ex) {
            throw new ApiException(
                    ErrorCode.UPSTREAM_ERROR,
                    HttpStatus.BAD_GATEWAY,
                    "Sina trend JSON parse failed")
                    .withMessageZh("新浪分时数据解析失败");
        }
        if (!array.isArray()) {
            return List.of();
        }
        List<JsonNode> rows = new ArrayList<>(array.size());
        for (JsonNode row : array) {
            if (row != null && row.isObject()) {
                rows.add(row);
            }
        }
        return rows;
    }

    private static LocalDate parseDate(String day) {
        if (day == null) {
            return null;
        }
        try {
            return LocalDate.parse(day.substring(0, Math.min(10, day.length())), DAY);
        } catch (DateTimeParseException | IndexOutOfBoundsException ex) {
            return null;
        }
    }

    private static String text(JsonNode row, String field) {
        JsonNode node = row.get(field);
        return node == null || node.isNull() ? null : node.asString();
    }

    private static BigDecimal decimal(JsonNode row, String field) {
        String raw = text(row, field);
        if (raw == null || raw.isBlank()) {
            return null;
        }
        try {
            return new BigDecimal(raw.trim());
        } catch (NumberFormatException ex) {
            return null;
        }
    }
}
