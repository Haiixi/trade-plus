package com.tradepulse.marketdata.adapter;

import java.math.BigDecimal;
import java.time.Instant;
import java.time.LocalDateTime;
import java.time.ZoneId;
import java.time.format.DateTimeFormatter;
import java.time.format.DateTimeParseException;
import java.util.ArrayList;
import java.util.List;

import org.springframework.beans.factory.annotation.Qualifier;
import org.springframework.http.HttpStatus;
import org.springframework.stereotype.Component;
import org.springframework.web.client.RestClient;
import org.springframework.web.client.RestClientException;

import com.tradepulse.marketdata.support.CnSyncIntervals;
import com.tradepulse.marketdata.support.CnSymbolCodes;
import com.tradepulse.web.ApiException;
import com.tradepulse.web.ErrorCode;

import tools.jackson.databind.JsonNode;
import tools.jackson.databind.json.JsonMapper;

/**
 * A-share intraday OHLCV from East Money push2his (more stable than Sina JSONP).
 *
 * <p>Volume is published in lots (手); we convert to shares (×100) to align with Sina/vendor daily.
 */
@Component
public class EastMoneyCnKlineAdapter {

    private static final ZoneId SHANGHAI = ZoneId.of("Asia/Shanghai");
    private static final DateTimeFormatter DAY =
            DateTimeFormatter.ofPattern("yyyy-MM-dd HH:mm");
    private static final BigDecimal LOT = new BigDecimal("100");

    private final RestClient eastMoneyKlineRestClient;
    private final JsonMapper jsonMapper;

    public EastMoneyCnKlineAdapter(
            @Qualifier("eastMoneyKlineRestClient") RestClient eastMoneyKlineRestClient,
            JsonMapper jsonMapper) {
        this.eastMoneyKlineRestClient = eastMoneyKlineRestClient;
        this.jsonMapper = jsonMapper;
    }

    public List<FetchedCandle> fetchCandles(String symbol, String interval, int limit) {
        String secId = CnSymbolCodes.eastMoneySecId(symbol);
        String klt = toKlt(interval);
        int safeLimit = Math.min(Math.max(limit, 1), 1023);
        String body;
        try {
            body =
                    eastMoneyKlineRestClient
                            .get()
                            .uri(
                                    uriBuilder ->
                                            uriBuilder
                                                    .path("/api/qt/stock/kline/get")
                                                    .queryParam("secid", secId)
                                                    .queryParam("fields1", "f1,f2,f3,f4,f5,f6")
                                                    .queryParam(
                                                            "fields2",
                                                            "f51,f52,f53,f54,f55,f56,f57")
                                                    .queryParam("klt", klt)
                                                    .queryParam("fqt", "1")
                                                    .queryParam("end", "20500101")
                                                    .queryParam("lmt", safeLimit)
                                                    .build())
                            .retrieve()
                            .body(String.class);
        } catch (RestClientException ex) {
            throw new ApiException(
                    ErrorCode.UPSTREAM_ERROR,
                    HttpStatus.BAD_GATEWAY,
                    "East Money K-line request failed: " + ex.getMessage())
                    .withMessageZh("东方财富 K 线请求失败：" + ex.getMessage());
        }
        if (body == null || body.isBlank()) {
            return List.of();
        }
        return parseBody(body);
    }

    public List<FetchedCandle> parseBody(String payload) {
        JsonNode root;
        try {
            root = jsonMapper.readTree(payload);
        } catch (Exception ex) {
            throw new ApiException(
                    ErrorCode.UPSTREAM_ERROR,
                    HttpStatus.BAD_GATEWAY,
                    "East Money K-line JSON parse failed")
                    .withMessageZh("东方财富 K 线数据解析失败");
        }
        if (root.path("rc").asInt(-1) != 0) {
            throw new ApiException(
                    ErrorCode.UPSTREAM_ERROR,
                    HttpStatus.BAD_GATEWAY,
                    "East Money K-line rc=" + root.path("rc").asString())
                    .withMessageZh("东方财富 K 线接口返回错误码 rc=" + root.path("rc").asString());
        }
        JsonNode klines = root.path("data").path("klines");
        if (!klines.isArray()) {
            return List.of();
        }
        List<FetchedCandle> candles = new ArrayList<>(klines.size());
        for (JsonNode node : klines) {
            FetchedCandle candle = parseLine(node.asString());
            if (candle != null) {
                candles.add(candle);
            }
        }
        return candles;
    }

    private static FetchedCandle parseLine(String line) {
        if (line == null || line.isBlank()) {
            return null;
        }
        String[] parts = line.split(",");
        // time,open,close,high,low,volume,amount
        if (parts.length < 6) {
            return null;
        }
        Instant openTime;
        try {
            openTime = LocalDateTime.parse(parts[0].trim(), DAY).atZone(SHANGHAI).toInstant();
        } catch (DateTimeParseException ex) {
            return null;
        }
        BigDecimal open = decimal(parts[1]);
        BigDecimal close = decimal(parts[2]);
        BigDecimal high = decimal(parts[3]);
        BigDecimal low = decimal(parts[4]);
        BigDecimal volumeLots = decimal(parts[5]);
        if (open == null || close == null || high == null || low == null || volumeLots == null) {
            return null;
        }
        return new FetchedCandle(openTime, open, high, low, close, volumeLots.multiply(LOT));
    }

    private static String toKlt(String interval) {
        return switch (CnSyncIntervals.requireSyncSupported(interval)) {
            case "5m" -> "5";
            case "15m" -> "15";
            case "1h" -> "60";
            default -> throw new IllegalStateException("unreachable");
        };
    }

    private static BigDecimal decimal(String raw) {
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
