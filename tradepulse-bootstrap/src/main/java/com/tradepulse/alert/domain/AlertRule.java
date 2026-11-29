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

/** 提醒规则：事件类型 → 级别 + 渠道 + 静默/聚合窗口（设计 §8）。 */
@Entity
@Table(name = "alert_rules")
@Getter
@Setter
@NoArgsConstructor(access = AccessLevel.PROTECTED)
public class AlertRule {

    @Id
    @GeneratedValue(strategy = GenerationType.IDENTITY)
    private Long id;

    @Column(name = "public_id", nullable = false, unique = true)
    private UUID publicId;

    @Column(name = "user_id", nullable = false)
    private Long userId;

    @Column(name = "event_type", nullable = false, length = 48)
    private String eventType;

    @Column(nullable = false, length = 16)
    private String level;

    /** 逗号分隔的渠道 publicId；空表示只发站内信。 */
    @Column(name = "channel_public_ids", nullable = false)
    private String channelPublicIds;

    @Column(name = "silence_seconds", nullable = false)
    private int silenceSeconds;

    @Column(name = "aggregate_seconds", nullable = false)
    private int aggregateSeconds;

    @Column(nullable = false)
    private boolean enabled;

    @Column(name = "created_at", nullable = false)
    private Instant createdAt;

    public static AlertRule of(Long userId, String eventType, AlertLevel level) {
        AlertRule rule = new AlertRule();
        rule.publicId = UUID.randomUUID();
        rule.userId = userId;
        rule.eventType = eventType;
        rule.level = level.name();
        rule.channelPublicIds = "";
        rule.silenceSeconds = 300;
        rule.aggregateSeconds = 0;
        rule.enabled = true;
        rule.createdAt = Instant.now();
        return rule;
    }

    public AlertLevel levelEnum() {
        return AlertLevel.parse(level);
    }
}
