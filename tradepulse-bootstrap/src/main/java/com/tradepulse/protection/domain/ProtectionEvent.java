package com.tradepulse.protection.domain;

import java.time.Instant;

import jakarta.persistence.Column;
import jakarta.persistence.Entity;
import jakarta.persistence.GeneratedValue;
import jakarta.persistence.GenerationType;
import jakarta.persistence.Id;
import jakarta.persistence.Table;

import org.hibernate.annotations.JdbcTypeCode;
import org.hibernate.type.SqlTypes;
import lombok.AccessLevel;
import lombok.Getter;
import lombok.NoArgsConstructor;
import lombok.Setter;

/** 保护审计事件（R28）：状态迁移、重试、兜底、人工动作至少一条。 */
@Entity
@Table(name = "protection_events")
@Getter
@Setter
@NoArgsConstructor(access = AccessLevel.PUBLIC)
public class ProtectionEvent {

    public static final String ACTOR_SYSTEM = "SYSTEM";

    public static final String TYPE_REGISTERED = "registered";
    public static final String TYPE_FALLBACK_SUBMITTED = "fallback_submitted";
    public static final String TYPE_FALLBACK_EXISTING_CLOSE = "fallback_existing_close";
    public static final String TYPE_FALLBACK_FAILED = "fallback_failed";
    public static final String TYPE_FALLBACK_NO_POSITION = "fallback_no_position";
    public static final String TYPE_FALLBACK_ALREADY_CLOSED = "fallback_already_closed";
    public static final String TYPE_LEG_MANUAL_RESOLVED = "leg_manual_resolved";
    public static final String TYPE_ALERT_ONLY_ACCEPTED = "alert_only_accepted";
    public static final String TYPE_CLOSED = "closed";
    public static final String TYPE_MANUAL_ACTION_APPLIED = "manual_action_applied";
    public static final String TYPE_MANUAL_ACTION_REJECTED = "manual_action_rejected";
    public static final String TYPE_MANUAL_ACTION_FAILED = "manual_action_failed";

    @Id
    @GeneratedValue(strategy = GenerationType.IDENTITY)
    private Long id;

    @Column(name = "protection_id", nullable = false)
    private Long protectionId;

    @Column(name = "leg_id")
    private Long legId;

    @Column(name = "event_type", nullable = false, length = 48)
    private String eventType;

    @JdbcTypeCode(SqlTypes.JSON)
    @Column(nullable = false, columnDefinition = "jsonb")
    private String detail = "{}";

    @Column(nullable = false, length = 64)
    private String actor = ACTOR_SYSTEM;

    @Column(length = 500)
    private String reason;

    @Column(name = "created_at", nullable = false)
    private Instant createdAt;
}
