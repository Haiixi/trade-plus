package com.tradepulse.strategy.service;

import java.time.Instant;
import java.util.List;
import java.util.Map;
import java.util.UUID;

import org.springframework.http.HttpStatus;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;

import com.tradepulse.auth.security.AuthUserPrincipal;
import com.tradepulse.marketdata.support.MoneyFormats;
import com.tradepulse.strategy.dto.response.UserSignalListResponse;
import com.tradepulse.strategy.dto.response.UserSignalResponse;
import com.tradepulse.web.ApiException;
import com.tradepulse.web.ErrorCode;

import lombok.RequiredArgsConstructor;
import tools.jackson.databind.json.JsonMapper;

/**
 * 当前用户的信号查询（行情图表）：只返回用户自己的策略或策略组合产生的信号。
 *
 * <p>归属过滤放在 SQL 里一次完成（strategies.user_id / strategy_books.user_id），
 * 平台内置策略 user_id 为 NULL，天然不会命中。原生 SQL 直接查 signals 并 LEFT JOIN
 * 两个来源表，是为了同时带出 sourceName 与来源 publicId，且 payload（jsonb）原样透传；
 * jsonb 列按 text 取出后由 JsonMapper 解析，避免 JDBC 驱动返回 PGobject。
 */
@Service
@RequiredArgsConstructor
public class SignalQueryService {

    private static final int DEFAULT_LIMIT = 200;
    private static final int MAX_LIMIT = 200;

    private static final String LIST_SQL =
            """
            SELECT s.id,
                   st.public_id AS strategy_public_id,
                   b.public_id  AS book_public_id,
                   COALESCE(st.name, b.name) AS source_name,
                   s.instrument_id,
                   s.interval,
                   s.side,
                   s.strength,
                   s.bar_time,
                   s.payload::text AS payload,
                   s.created_at
            FROM signals s
            LEFT JOIN strategies st ON st.id = s.strategy_id
            LEFT JOIN strategy_books b ON b.id = s.book_id
            WHERE (st.user_id = ? OR b.user_id = ?)
              AND s.instrument_id = ?
              AND s.interval = ?
              AND (CAST(? AS timestamptz) IS NULL OR s.bar_time >= CAST(? AS timestamptz))
              AND (CAST(? AS timestamptz) IS NULL OR s.bar_time <= CAST(? AS timestamptz))
            ORDER BY s.bar_time DESC, s.id DESC
            LIMIT ?
            """;

    private final JdbcTemplate jdbcTemplate;
    private final JsonMapper jsonMapper;

    @Transactional(readOnly = true)
    public UserSignalListResponse list(
            AuthUserPrincipal principal,
            String instrumentId,
            String interval,
            Instant from,
            Instant to,
            Integer limit) {
        String instrument = requireParam(instrumentId, "instrumentId");
        String barInterval = requireParam(interval, "interval");
        int pageSize = normalizeLimit(limit);
        // 时间参数用 ISO-8601 字符串传参并显式 CAST：可空参数在 PostgreSQL 下需要明确类型，
        // 且字符串自带时区偏移，不依赖数据库 / JVM 会话时区。
        String fromText = from == null ? null : from.toString();
        String toText = to == null ? null : to.toString();
        Long userId = principal.getUserId();

        List<UserSignalResponse> items =
                jdbcTemplate.query(
                        LIST_SQL,
                        (rs, rowNum) ->
                                new UserSignalResponse(
                                        rs.getLong("id"),
                                        rs.getObject("strategy_public_id", UUID.class),
                                        rs.getObject("book_public_id", UUID.class),
                                        rs.getString("source_name"),
                                        rs.getString("instrument_id"),
                                        rs.getString("interval"),
                                        rs.getString("side"),
                                        MoneyFormats.toPlain(rs.getBigDecimal("strength")),
                                        rs.getTimestamp("bar_time").toInstant(),
                                        readPayload(rs.getString("payload")),
                                        rs.getTimestamp("created_at").toInstant()),
                        userId,
                        userId,
                        instrument,
                        barInterval,
                        fromText,
                        fromText,
                        toText,
                        toText,
                        pageSize);
        return new UserSignalListResponse(items);
    }

    private static String requireParam(String value, String name) {
        if (value == null || value.isBlank()) {
            throw new ApiException(
                            ErrorCode.VALIDATION_ERROR,
                            HttpStatus.BAD_REQUEST,
                            name + " is required")
                    .withMessageZh(name + " 不能为空");
        }
        return value;
    }

    /** 契约：limit 夹在 1 到 200（缺省 200）。 */
    private static int normalizeLimit(Integer limit) {
        if (limit == null) {
            return DEFAULT_LIMIT;
        }
        return Math.max(1, Math.min(limit, MAX_LIMIT));
    }

    /** payload 为 null 或非法 JSON 时按 null 返回（信号事实不应阻断图表查询）。 */
    private Map<String, Object> readPayload(String json) {
        if (json == null || json.isBlank()) {
            return null;
        }
        try {
            return jsonMapper.readValue(json, Map.class);
        } catch (RuntimeException ex) {
            return null;
        }
    }
}
