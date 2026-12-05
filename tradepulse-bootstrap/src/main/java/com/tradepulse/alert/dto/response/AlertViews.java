package com.tradepulse.alert.dto.response;

import java.util.List;

/** 提醒相关视图（设计 API §6）。 */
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
            String createdAt) {
    }

    public record EventList(List<Event> items, long unreadCount, long total) {
    }
}
