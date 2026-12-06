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

import com.tradepulse.marketdata.support.CnSymbolCodes;
import com.tradepulse.web.ApiException;
import com.tradepulse.web.ErrorCode;

import tools.jackson.databind.JsonNode;
import tools.jackson.databind.json.JsonMapper;

/** East Money intraday trend (分时) for the latest session. */
@Component
public class EastMoneyCnTrendAdapter {

    private static final ZoneId SHANGHAI = ZoneId.of("Asia/Shanghai");
    private static final DateTimeFormatter DAY =
            DateTimeFormatter.ofPattern("yyyy-MM-dd HH:mm");
    private static final BigDecimal LOT = new BigDecimal("100");

    private final RestClient eastMoneyKlineRestClient;
    private final JsonMapper jsonMapper;

    public EastMoneyCnTrendAdapter(
            @Qualifier("eastMoneyKlineRestClient") RestClient eastMoneyKlineRestClient,
            JsonMapper jsonMapper) {
        this.eastMoneyKlineRestClient = eastMoneyKlineRestClient;
        this.jsonMapper = jsonMapper;
    }

    public FetchedTrend fetchTrend(String symbol, int ndays) {
        String secId = CnSymbolCodes.eastMoneySecId(symbol);
        int days = Math.min(Math.max(ndays, 1), 5);
        String body;
        try {
            body =
                    eastMoneyKlineRestClient
                            .get()
                            .uri(
                                    uriBuilder ->
                                            uriBuilder
                                                    .path("/api/qt/stock/trends2/get")
                                                    .queryParam("secid", secId)
                                                    .queryParam(
                                                            "fields1",
                                                            "f1,f2,f3,f4,f5,f6,f7,f8,f9,f10,f11,f12,f13")
                                                    .queryParam(
                                                            "fields2",
                                                            "f51,f52,f53,f54,f55,f56,f57,f58")
                                                    .queryParam("iscr", "0")
                                                    .queryParam("ndays", days)
                                                    .build())
                            .retrieve()
                            .body(String.class);
        } catch (RestClientException ex) {
            throw new ApiException(
                    ErrorCode.UPSTREAM_ERROR,
                    HttpStatus.BAD_GATEWAY,
                    "East Money trend request failed: " + ex.getMessage())
                    .withMessageZh("东方财富分时请求失败：" + ex.getMessage());
        }
        if (body == null || body.isBlank()) {
            return FetchedTrend.empty();
        }
        return parseBody(body);
    }

    public FetchedTrend parseBody(String payload) {
        JsonNode root;
        try {
            root = jsonMapper.readTree(payload);
        } catch (Exception ex) {
            throw new ApiException(
                    ErrorCode.UPSTREAM_ERROR,
                    HttpStatus.BAD_GATEWAY,
                    "East Money trend JSON parse failed")
                    .withMessageZh("东方财富分时数据解析失败");
        }
        if (root.path("rc").asInt(-1) != 0) {
            throw new ApiException(
                    ErrorCode.UPSTREAM_ERROR,
                    HttpStatus.BAD_GATEWAY,
                    "East Money trend rc=" + root.path("rc").asString())
                    .withMessageZh("东方财富分时接口返回错误码 rc=" + root.path("rc").asString());
        }
        JsonNode data = root.path("data");
        BigDecimal preClose = decimal(data.path("preClose").asString(null));
        if (preClose == null) {
            preClose = decimal(data.path("prePrice").asString(null));
        }
        JsonNode trends = data.path("trends");
        if (!trends.isArray()) {
            return new FetchedTrend(preClose, List.of());
        }
        List<TrendPoint> points = new ArrayList<>(trends.size());
        for (JsonNode node : trends) {
            TrendPoint point = parseLine(node.asString());
            if (point != null) {
                points.add(point);
            }
        }
        return new FetchedTrend(preClose, points);
    }

    private static TrendPoint parseLine(String line) {
        if (line == null || line.isBlank()) {
            return null;
        }
        // time,open,close,high,low,volume,amount,avg
        String[] parts = line.split(",");
        if (parts.length < 6) {
            return null;
        }
        Instant time;
        try {
            time = LocalDateTime.parse(parts[0].trim(), DAY).atZone(SHANGHAI).toInstant();
        } catch (DateTimeParseException ex) {
            return null;
        }
        BigDecimal price = decimal(parts[2]);
        BigDecimal volumeLots = decimal(parts[5]);
        BigDecimal avg = parts.length >= 8 ? decimal(parts[7]) : null;
        if (price == null || volumeLots == null) {
            return null;
        }
        return new TrendPoint(time, price, avg, volumeLots.multiply(LOT));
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

    public record TrendPoint(Instant time, BigDecimal price, BigDecimal avgPrice, BigDecimal volume) {}

    public record FetchedTrend(BigDecimal preClose, List<TrendPoint> points) {
        static FetchedTrend empty() {
            return new FetchedTrend(null, List.of());
        }
    }
}
