package com.tradepulse.marketdata.adapter;

import java.math.BigDecimal;
import java.time.Instant;
import java.time.LocalDateTime;
import java.time.ZoneId;
import java.time.format.DateTimeFormatter;
import java.time.format.DateTimeParseException;
import java.util.ArrayList;
import java.util.List;
import java.util.regex.Matcher;
import java.util.regex.Pattern;

import org.springframework.beans.factory.annotation.Qualifier;
import org.springframework.http.HttpStatus;
import org.springframework.stereotype.Component;
import org.springframework.web.client.RestClient;
import org.springframework.web.client.RestClientException;

import tools.jackson.databind.JsonNode;
import tools.jackson.databind.json.JsonMapper;
import com.tradepulse.marketdata.support.CnSyncIntervals;
import com.tradepulse.web.ApiException;
import com.tradepulse.web.ErrorCode;

/** Fetches A-share intraday OHLCV from Sina JSONP K-line API. */
@Component
public class SinaCnKlineAdapter {

    private static final ZoneId SHANGHAI = ZoneId.of("Asia/Shanghai");
    private static final DateTimeFormatter DAY =
            DateTimeFormatter.ofPattern("yyyy-MM-dd HH:mm:ss");
    private static final Pattern JSONP =
            Pattern.compile("\\(\\[(.*)\\]\\);?\\s*$", Pattern.DOTALL);

    private final RestClient sinaKlineRestClient;
    private final JsonMapper jsonMapper;

    public SinaCnKlineAdapter(
            @Qualifier("sinaKlineRestClient") RestClient sinaKlineRestClient,
            JsonMapper jsonMapper) {
        this.sinaKlineRestClient = sinaKlineRestClient;
        this.jsonMapper = jsonMapper;
    }

    public List<FetchedCandle> fetchCandles(String providerCode, String interval, int limit) {
        String scale = CnSyncIntervals.toSinaScale(interval);
        int safeLimit = Math.min(Math.max(limit, 1), 1023);
        String path =
                "/cn/api/jsonp_v2.php/var%20_KLC_"
                        + providerCode
                        + "=/CN_MarketData.getKLineData";
        String body;
        try {
            body =
                    sinaKlineRestClient
                            .get()
                            .uri(
                                    uriBuilder ->
                                            uriBuilder
                                                    .path(path)
                                                    .queryParam("symbol", providerCode)
                                                    .queryParam("scale", scale)
                                                    .queryParam("ma", "no")
                                                    .queryParam("datalen", safeLimit)
                                                    .build())
                            .retrieve()
                            .body(String.class);
        } catch (RestClientException ex) {
            throw new ApiException(
                    ErrorCode.UPSTREAM_ERROR,
                    HttpStatus.BAD_GATEWAY,
                    "Sina K-line request failed: " + ex.getMessage());
        }
        if (body == null || body.isBlank()) {
            return List.of();
        }
        return parseJsonp(body);
    }

    public List<FetchedCandle> parseJsonp(String payload) {
        Matcher matcher = JSONP.matcher(payload.trim());
        if (!matcher.find()) {
            throw new ApiException(
                    ErrorCode.UPSTREAM_ERROR,
                    HttpStatus.BAD_GATEWAY,
                    "unexpected Sina K-line response");
        }
        JsonNode array;
        try {
            array = jsonMapper.readTree("[" + matcher.group(1) + "]");
        } catch (Exception ex) {
            throw new ApiException(
                    ErrorCode.UPSTREAM_ERROR,
                    HttpStatus.BAD_GATEWAY,
                    "Sina K-line JSON parse failed");
        }
        if (!array.isArray()) {
            return List.of();
        }
        List<FetchedCandle> candles = new ArrayList<>(array.size());
        for (JsonNode row : array) {
            FetchedCandle candle = parseRow(row);
            if (candle != null) {
                candles.add(candle);
            }
        }
        return candles;
    }

    private static FetchedCandle parseRow(JsonNode row) {
        if (row == null || !row.isObject()) {
            return null;
        }
        String day = text(row, "day");
        if (day == null) {
            return null;
        }
        Instant openTime;
        try {
            openTime = LocalDateTime.parse(day, DAY).atZone(SHANGHAI).toInstant();
        } catch (DateTimeParseException ex) {
            return null;
        }
        BigDecimal open = decimal(row, "open");
        BigDecimal high = decimal(row, "high");
        BigDecimal low = decimal(row, "low");
        BigDecimal close = decimal(row, "close");
        BigDecimal volume = decimal(row, "volume");
        if (open == null || high == null || low == null || close == null || volume == null) {
            return null;
        }
        return new FetchedCandle(openTime, open, high, low, close, volume);
    }

    private static String text(JsonNode row, String field) {
        JsonNode n = row.get(field);
        if (n == null || n.isNull()) {
            return null;
        }
        String v = n.asText();
        return v == null || v.isBlank() ? null : v;
    }

    private static BigDecimal decimal(JsonNode row, String field) {
        String v = text(row, field);
        if (v == null) {
            return null;
        }
        try {
            return new BigDecimal(v);
        } catch (NumberFormatException ex) {
            return null;
        }
    }

    /** Map {@code 600000.SH} → {@code sh600000}. */
    public static String providerCode(String symbol) {
        if (symbol == null || symbol.length() < 8) {
            throw new ApiException(
                    ErrorCode.VALIDATION_ERROR, HttpStatus.BAD_REQUEST, "unsupported CN symbol");
        }
        int dot = symbol.indexOf('.');
        if (dot != 6) {
            throw new ApiException(
                    ErrorCode.VALIDATION_ERROR, HttpStatus.BAD_REQUEST, "unsupported CN symbol");
        }
        String code = symbol.substring(0, 6);
        String market = symbol.substring(dot + 1).toUpperCase();
        if (!code.chars().allMatch(Character::isDigit)) {
            throw new ApiException(
                    ErrorCode.VALIDATION_ERROR, HttpStatus.BAD_REQUEST, "unsupported CN symbol");
        }
        String prefix =
                switch (market) {
                    case "SH" -> "sh";
                    case "SZ" -> "sz";
                    case "BJ" -> "bj";
                    default -> null;
                };
        if (prefix == null) {
            throw new ApiException(
                    ErrorCode.VALIDATION_ERROR, HttpStatus.BAD_REQUEST, "unsupported CN market");
        }
        return prefix + code;
    }
}
