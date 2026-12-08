package com.tradepulse.alert.service;

import java.time.Instant;
import java.util.ArrayList;
import java.util.Comparator;
import java.util.EnumSet;
import java.util.List;
import java.util.Map;
import java.util.Set;

import org.springframework.http.HttpStatus;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;

import com.tradepulse.alert.domain.AlertEvent;
import com.tradepulse.alert.dto.response.AlertViews;
import com.tradepulse.marketdata.repo.InstrumentRepository;
import com.tradepulse.web.ApiException;
import com.tradepulse.web.ErrorCode;

import jakarta.persistence.EntityManager;
import jakarta.persistence.PersistenceContext;
import jakarta.persistence.Tuple;
import jakarta.persistence.criteria.CriteriaBuilder;
import jakarta.persistence.criteria.CriteriaQuery;
import jakarta.persistence.criteria.Order;
import jakarta.persistence.criteria.Predicate;
import jakarta.persistence.criteria.Root;
import lombok.RequiredArgsConstructor;

/**
 * 提醒事件列表 / 总数 / 未读数 / 分面的统一查询（需求 §16.7，API §14）。
 *
 * <p>四个口径共用同一组 Criteria Predicate：
 * <ul>
 *   <li>分页列表与 {@code total}：全部筛选条件；</li>
 *   <li>{@code unreadCount}：除 {@code unread} 参数外的全部筛选 + 未读；</li>
 *   <li>分面：除该维度自身的筛选外其余全部生效（标准分面语义）。</li>
 * </ul>
 * 一律先按 {@code user_id} 过滤（越权不可见），列表按 created_at 倒序（id 兜底稳定排序）。
 */
@Service
@RequiredArgsConstructor
public class AlertEventQueryService {

    /** 分面维度：计算某维度的分组计数时要跳过该维度自身的筛选。 */
    enum FacetDimension {
        LEVEL,
        EVENT_TYPE,
        MARKET,
        INSTRUMENT
    }

    public static final int MAX_SIZE = 200;
    private static final int MAX_Q_LENGTH = 100;
    private static final int MAX_INSTRUMENT_FACETS = 50;
    private static final Set<String> LEVELS = Set.of("INFO", "WARN", "CRITICAL");
    private static final Set<String> MARKETS = Set.of("CN_STOCK", "CRYPTO");

    @PersistenceContext
    private EntityManager entityManager;

    private final InstrumentRepository instrumentRepository;

    /** 已解析、已校验的查询参数（controller 只做字符串转交，解析与 400 全在这里）。 */
    public record Filter(
            Long userId,
            boolean unreadOnly,
            String level,
            String eventType,
            String market,
            String instrumentId,
            Instant from,
            Instant to,
            String q,
            int page,
            int size) {
    }

    /** 一次查询的全部结果：页内事件 + total + unreadCount + 分面。 */
    public record ResultPage(
            List<AlertEvent> items,
            int page,
            int size,
            long total,
            long unreadCount,
            AlertViews.Facets facets) {
    }

    /** 把原始参数解析为 {@link Filter}；非法参数抛 400（message 中文）。 */
    public static Filter parse(
            Long userId,
            boolean unreadOnly,
            String level,
            String eventType,
            String market,
            String instrumentId,
            String from,
            String to,
            String q,
            int page,
            int size) {
        if (page < 0) {
            throw new ApiException(
                    ErrorCode.VALIDATION_ERROR, HttpStatus.BAD_REQUEST, "页码不能为负数")
                    .withMessageZh("页码不能为负数");
        }
        if (size < 0) {
            throw new ApiException(
                    ErrorCode.VALIDATION_ERROR, HttpStatus.BAD_REQUEST, "每页条数不能为负数")
                    .withMessageZh("每页条数不能为负数");
        }
        String normalizedLevel = normalizeEnum(level, LEVELS,
                "提醒级别", "只支持 INFO / WARN / CRITICAL");
        String normalizedMarket = normalizeEnum(market, MARKETS,
                "市场类型", "只支持 CN_STOCK / CRYPTO");
        Instant fromAt = parseInstant(from, "from");
        Instant toAt = parseInstant(to, "to");
        String keyword = normalizeKeyword(q);
        return new Filter(
                userId,
                unreadOnly,
                normalizedLevel,
                blankToNull(eventType),
                normalizedMarket,
                blankToNull(instrumentId),
                fromAt,
                toAt,
                keyword,
                page,
                size == 0 ? 1 : Math.min(size, MAX_SIZE));
    }

    @Transactional(readOnly = true)
    public ResultPage search(Filter filter) {
        CriteriaBuilder cb = entityManager.getCriteriaBuilder();

        // —— 页内事件（全部筛选条件，created_at 倒序、id 兜底稳定排序）——
        CriteriaQuery<AlertEvent> listQuery = cb.createQuery(AlertEvent.class);
        Root<AlertEvent> listRoot = listQuery.from(AlertEvent.class);
        listQuery.select(listRoot)
                .where(predicates(cb, listRoot, filter, EnumSet.noneOf(FacetDimension.class)))
                .orderBy(cb.desc(listRoot.get("createdAt")), cb.desc(listRoot.get("id")));
        List<AlertEvent> items = entityManager
                .createQuery(listQuery)
                .setFirstResult(filter.page() * filter.size())
                .setMaxResults(filter.size())
                .getResultList();

        // —— total：与列表分页完全同口径（全部筛选条件，含 unread，不含分页），保证总页数正确 ——
        long total = count(cb, filter, EnumSet.noneOf(FacetDimension.class));

        // —— unreadCount：除 unread 外其它筛选 + 未读（不受 unread 参数影响）——
        long unreadCount = count(cb, asUnread(filter), EnumSet.noneOf(FacetDimension.class));

        // —— 分面：除该维度自身外其余筛选生效 ——
        AlertViews.Facets facets = new AlertViews.Facets(
                facetCounts(cb, filter, FacetDimension.LEVEL, "level"),
                facetCounts(cb, filter, FacetDimension.EVENT_TYPE, "eventType"),
                facetCounts(cb, filter, FacetDimension.MARKET, "assetClass"),
                instrumentFacets(cb, filter));

        return new ResultPage(items, filter.page(), filter.size(), total, unreadCount, facets);
    }

    // —— 谓词构造（四个口径共用） ——

    private Predicate[] predicates(
            CriteriaBuilder cb, Root<AlertEvent> root, Filter filter, EnumSet<FacetDimension> skip) {
        List<Predicate> list = new ArrayList<>();
        list.add(cb.equal(root.get("userId"), filter.userId()));
        if (filter.unreadOnly()) {
            list.add(cb.isNull(root.get("readAt")));
        }
        if (!skip.contains(FacetDimension.LEVEL) && filter.level() != null) {
            list.add(cb.equal(root.get("level"), filter.level()));
        }
        if (!skip.contains(FacetDimension.EVENT_TYPE) && filter.eventType() != null) {
            list.add(cb.equal(root.get("eventType"), filter.eventType()));
        }
        if (!skip.contains(FacetDimension.MARKET) && filter.market() != null) {
            list.add(cb.equal(root.get("assetClass"), filter.market()));
        }
        if (!skip.contains(FacetDimension.INSTRUMENT) && filter.instrumentId() != null) {
            list.add(cb.equal(root.get("instrumentId"), filter.instrumentId()));
        }
        if (filter.from() != null) {
            list.add(cb.greaterThanOrEqualTo(root.get("createdAt"), filter.from()));
        }
        if (filter.to() != null) {
            list.add(cb.lessThan(root.get("createdAt"), filter.to()));
        }
        if (filter.q() != null) {
            String like = "%" + escapeLike(filter.q().toLowerCase()) + "%";
            list.add(cb.or(
                    cb.like(cb.lower(root.get("title")), like, '\\'),
                    cb.like(cb.lower(root.get("body")), like, '\\')));
        }
        return list.toArray(Predicate[]::new);
    }

    private long count(CriteriaBuilder cb, Filter filter, EnumSet<FacetDimension> skip) {
        CriteriaQuery<Long> query = cb.createQuery(Long.class);
        Root<AlertEvent> root = query.from(AlertEvent.class);
        query.select(cb.count(root))
                .where(predicates(cb, root, filter, skip));
        Long result = entityManager.createQuery(query).getSingleResult();
        return result == null ? 0 : result;
    }

    /** unreadCount 口径：其余筛选不变，强制加「未读」条件（已是未读口径时原样返回）。 */
    private Filter asUnread(Filter filter) {
        if (filter.unreadOnly()) {
            return filter;
        }
        return new Filter(filter.userId(), true, filter.level(), filter.eventType(),
                filter.market(), filter.instrumentId(), filter.from(), filter.to(),
                filter.q(), filter.page(), filter.size());
    }

    /** 单维度分面计数：按该维度分组 count，计数倒序、值正序，剔除空值维度。 */
    private List<AlertViews.FacetValue> facetCounts(
            CriteriaBuilder cb, Filter filter, FacetDimension dimension, String attribute) {
        CriteriaQuery<Tuple> query = cb.createTupleQuery();
        Root<AlertEvent> root = query.from(AlertEvent.class);
        query.multiselect(root.get(attribute), cb.count(root))
                .where(predicates(cb, root, filter, EnumSet.of(dimension)))
                .groupBy(root.get(attribute));
        List<Tuple> rows = entityManager.createQuery(query).getResultList();
        return rows.stream()
                .filter(row -> row.get(0) != null)
                .map(row -> new AlertViews.FacetValue(
                        String.valueOf(row.get(0)), (Long) row.get(1)))
                .sorted(Comparator
                        .comparingLong(AlertViews.FacetValue::count).reversed()
                        .thenComparing(AlertViews.FacetValue::value))
                .toList();
    }

    /** 标的分面：计数倒序取前 50，label 取 instruments.name（查不到用代码本身）。 */
    private List<AlertViews.InstrumentFacetValue> instrumentFacets(CriteriaBuilder cb, Filter filter) {
        CriteriaQuery<Tuple> query = cb.createTupleQuery();
        Root<AlertEvent> root = query.from(AlertEvent.class);
        query.multiselect(root.get("instrumentId"), cb.count(root))
                .where(predicates(cb, root, filter, EnumSet.of(FacetDimension.INSTRUMENT)))
                .groupBy(root.get("instrumentId"));
        List<Tuple> rows = entityManager.createQuery(query).getResultList();
        List<AlertViews.FacetValue> counted = rows.stream()
                .filter(row -> row.get(0) != null)
                .map(row -> new AlertViews.FacetValue(
                        String.valueOf(row.get(0)), (Long) row.get(1)))
                .sorted(Comparator
                        .comparingLong(AlertViews.FacetValue::count).reversed()
                        .thenComparing(AlertViews.FacetValue::value))
                .limit(MAX_INSTRUMENT_FACETS)
                .toList();
        if (counted.isEmpty()) {
            return List.of();
        }
        Map<String, String> labels = new java.util.HashMap<>();
        instrumentRepository
                .findByInstrumentIdInOrderBySymbolAsc(counted.stream().map(AlertViews.FacetValue::value).toList())
                .forEach(instrument -> {
                    if (instrument.getName() != null && !instrument.getName().isBlank()) {
                        labels.put(instrument.getInstrumentId(), instrument.getName());
                    }
                });
        return counted.stream()
                .map(facet -> new AlertViews.InstrumentFacetValue(
                        facet.value(), labels.getOrDefault(facet.value(), facet.value()), facet.count()))
                .toList();
    }

    // —— 参数解析 ——

    private static String normalizeEnum(String raw, Set<String> allowed, String label, String allowedText) {
        if (raw == null || raw.isBlank()) {
            return null;
        }
        String value = raw.trim().toUpperCase();
        if (!allowed.contains(value)) {
            String message = label + "不合法：" + raw.trim() + "，" + allowedText;
            throw new ApiException(ErrorCode.VALIDATION_ERROR, HttpStatus.BAD_REQUEST, message)
                    .withMessageZh(message);
        }
        return value;
    }

    private static Instant parseInstant(String raw, String name) {
        if (raw == null || raw.isBlank()) {
            return null;
        }
        String value = raw.trim();
        try {
            return java.time.OffsetDateTime.parse(value).toInstant();
        } catch (java.time.format.DateTimeParseException ignored) {
            // 落到 Instant.parse 再试一次（纯 Z 后缀）
        }
        try {
            return Instant.parse(value);
        } catch (java.time.format.DateTimeParseException ex) {
            String message = name + " 时间格式不合法：" + value + "，请使用 ISO-8601 格式（如 2026-12-01T00:00:00Z）";
            throw new ApiException(ErrorCode.VALIDATION_ERROR, HttpStatus.BAD_REQUEST, message)
                    .withMessageZh(message);
        }
    }

    /** 搜索词：去首尾空白后为空视为不过滤；超长截断到 100。 */
    private static String normalizeKeyword(String raw) {
        if (raw == null) {
            return null;
        }
        String trimmed = raw.trim();
        if (trimmed.isEmpty()) {
            return null;
        }
        return trimmed.length() <= MAX_Q_LENGTH ? trimmed : trimmed.substring(0, MAX_Q_LENGTH);
    }

    private static String blankToNull(String raw) {
        return raw == null || raw.isBlank() ? null : raw.trim();
    }

    /** LIKE 通配符转义（配 {@code cb.like(..., '\\')}）。 */
    private static String escapeLike(String raw) {
        StringBuilder sb = new StringBuilder(raw.length() + 8);
        for (int i = 0; i < raw.length(); i++) {
            char c = raw.charAt(i);
            if (c == '%' || c == '_' || c == '\\') {
                sb.append('\\');
            }
            sb.append(c);
        }
        return sb.toString();
    }
}
