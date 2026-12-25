package com.tradepulse.alert.domain;

import java.time.Instant;
import java.util.UUID;

import jakarta.persistence.Column;
import jakarta.persistence.Entity;
import jakarta.persistence.GeneratedValue;
import jakarta.persistence.GenerationType;
import jakarta.persistence.Id;
import jakarta.persistence.Table;
import lombok.AccessLevel;
import lombok.Getter;
import lombok.NoArgsConstructor;
import lombok.Setter;

/** 提醒事件：站内信与外部渠道共用的事实源（设计 §8）。 */
@Entity
@Table(name = "alert_events")
@Getter
@Setter
@NoArgsConstructor(access = AccessLevel.PROTECTED)
public class AlertEvent {

    @Id
    @GeneratedValue(strategy = GenerationType.IDENTITY)
    private Long id;

    @Column(name = "public_id", nullable = false, unique = true)
    private UUID publicId;

    @Column(name = "user_id", nullable = false)
    private Long userId;

    @Column(name = "event_key", nullable = false, length = 160)
    private String eventKey;

    @Column(name = "event_type", nullable = false, length = 48)
    private String eventType;

    @Column(nullable = false, length = 16)
    private String level;

    @Column(nullable = false, length = 200)
    private String title;

    @Column(nullable = false)
    private String body;

    private String payload;

    /** 事件关联的标的（需求 §16.7）：payload 的 instrumentId，或订单类事件经 orders 关联；历史行可为 null。 */
    @Column(name = "instrument_id", length = 64)
    private String instrumentId;

    /** 资产类别：CN_STOCK | CRYPTO（按标的关联 instruments，关联不到经 accounts 补）；历史行可为 null。 */
    @Column(name = "asset_class", length = 32)
    private String assetClass;

    @Column(nullable = false, length = 16)
    private String status;

    @Column(nullable = false)
    private int attempts;

    @Column(name = "delivery_note", length = 500)
    private String deliveryNote;

    @Column(name = "aggregated_count", nullable = false)
    private int aggregatedCount;

    @Column(name = "read_at")
    private Instant readAt;

    @Column(name = "created_at", nullable = false)
    private Instant createdAt;

    public static AlertEvent of(
            Long userId, String eventKey, String eventType, AlertLevel level, String title, String body, String payload) {
        AlertEvent event = new AlertEvent();
        event.publicId = UUID.randomUUID();
        event.userId = userId;
        event.eventKey = eventKey;
        event.eventType = eventType;
        event.level = level.name();
        event.title = title;
        event.body = body;
        event.payload = payload;
        event.status = "PENDING";
        event.attempts = 0;
        event.aggregatedCount = 1;
        event.createdAt = Instant.now();
        return event;
    }

    public AlertLevel levelEnum() {
        return AlertLevel.parse(level);
    }
}
