package com.tradepulse.protection.domain;

import java.time.Instant;
import java.util.UUID;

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

/** 保护处置动作（R28）：REST 人工动作与 Python 自动兜底共用持久化幂等表。 */
@Entity
@Table(name = "protection_actions")
@Getter
@Setter
@NoArgsConstructor(access = AccessLevel.PUBLIC)
public class ProtectionAction {

    public static final String ACTION_REARM = "REARM";
    public static final String ACTION_FALLBACK_CLOSE = "FALLBACK_CLOSE";
    public static final String ACTION_ACCEPT_ALERT_ONLY = "ACCEPT_ALERT_ONLY";
    public static final String ACTION_MARK_RESOLVED = "MARK_RESOLVED";

    public static final String STATUS_PENDING = "PENDING";
    public static final String STATUS_APPLIED = "APPLIED";
    public static final String STATUS_REJECTED = "REJECTED";
    public static final String STATUS_FAILED = "FAILED";

    @Id
    @GeneratedValue(strategy = GenerationType.IDENTITY)
    private Long id;

    @Column(name = "public_id", nullable = false, unique = true)
    private UUID publicId;

    @Column(name = "protection_id", nullable = false)
    private Long protectionId;

    @Column(nullable = false, length = 24)
    private String action;

    @Column(nullable = false, length = 64)
    private String actor;

    @Column(length = 500)
    private String reason;

    @Column(name = "idempotency_key", length = 80)
    private String idempotencyKey;

    @Column(nullable = false, length = 16)
    private String status;

    @Column(name = "status_before", length = 24)
    private String statusBefore;

    @Column(name = "status_after", length = 24)
    private String statusAfter;

    @Column(name = "error_code", length = 64)
    private String errorCode;

    @JdbcTypeCode(SqlTypes.JSON)
    @Column(columnDefinition = "jsonb")
    private String result;

    @Column(name = "created_at", nullable = false)
    private Instant createdAt;

    @Column(name = "applied_at")
    private Instant appliedAt;
}
