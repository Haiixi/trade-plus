package com.tradepulse.alert.dto.response;

import java.util.List;

/** 提醒相关视图（设计 API §6、§14）。 */
public final class AlertViews {

    private AlertViews() {
    }

    public record Channel(
            String publicId,
            String kind,
            String name,
            boolean enabled,
            String configMasked,
            boolean supported) {
    }

    public record Rule(
            String publicId,
            String eventType,
            String level,
            String channelPublicIds,
            int silenceSeconds,
            int aggregateSeconds,
            boolean enabled) {
    }

    /** 站内信事件视图（需求 §16.7）：在既有字段上追加 instrumentId / assetClass / detail（均可为 null）。 */
    public record Event(
            String publicId,
            String eventType,
            String level,
            String title,
            String body,
            String status,
            int attempts,
            String deliveryNote,
            int aggregatedCount,
            String readAt,
            String createdAt,
            String instrumentId,
            String assetClass,
            Detail detail) {
    }

    public record EventList(
            List<Event> items,
            int page,
            int size,
            long total,
            long unreadCount,
            Facets facets) {
    }

    /** 分面：每个维度的计数 = 除该维度自身的筛选外、其余筛选条件都生效时的分组计数。 */
    public record Facets(
            List<FacetValue> levels,
            List<FacetValue> eventTypes,
            List<FacetValue> markets,
            List<InstrumentFacetValue> instruments) {
    }

    public record FacetValue(String value, long count) {
    }

    public record InstrumentFacetValue(String value, String label, long count) {
    }

    /** 理由详情（读取时组装，不落库）：触发条件 / 关键数值 / 来源 / 建议动作 / 语义化深链。 */
    public record Detail(
            String trigger,
            List<Fact> facts,
            String source,
            String suggestedAction,
            List<Link> links) {
    }

    /**
     * 关键数值条目：{@code value} 已格式化的字符串（可空）；{@code time} 为 ISO-8601 时刻
     * （可空），前端有 time 时按浏览器本地时区格式化、value 为 null（需求 §16.7）。
     */
    public record Fact(String label, String value, String time) {
    }

    /** 深链只给语义元素，前端自行拼路由（后端不拼 URL）。 */
    public record Link(
            String kind,
            String label,
            String instrumentId,
            String interval,
            String accountPublicId,
            String strategyPublicId,
            String tradeTaskPublicId) {
    }
}
