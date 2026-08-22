package com.tradepulse.marketdata.domain;

import java.time.Instant;
import java.util.Map;

import org.hibernate.annotations.JdbcTypeCode;
import org.hibernate.type.SqlTypes;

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

@Entity
@Table(name = "indicator_recompute_jobs")
@Getter
@Setter
@NoArgsConstructor(access = AccessLevel.PROTECTED)
public class IndicatorRecomputeJob {

    @Id
    @GeneratedValue(strategy = GenerationType.IDENTITY)
    private Long id;

    @Column(name = "job_id", nullable = false, unique = true, length = 64)
    private String jobId;

    @Column(name = "requested_by", nullable = false)
    private Long requestedBy;

    @JdbcTypeCode(SqlTypes.JSON)
    @Column(name = "scope_json", nullable = false, columnDefinition = "jsonb")
    private Map<String, Object> scopeJson;

    /** PENDING | RUNNING | SUCCEEDED | FAILED | CANCELLED */
    @Column(nullable = false, length = 32)
    private String status;

    @Column(name = "progress_done", nullable = false)
    private int progressDone;

    @Column(name = "progress_total", nullable = false)
    private int progressTotal;

    @Column(name = "error_message", columnDefinition = "text")
    private String errorMessage;

    @Column(name = "created_at", nullable = false)
    private Instant createdAt;

    @Column(name = "started_at")
    private Instant startedAt;

    @Column(name = "heartbeat_at")
    private Instant heartbeatAt;

    @Column(name = "finished_at")
    private Instant finishedAt;

    public IndicatorRecomputeJob(
            String jobId,
            Long requestedBy,
            Map<String, Object> scopeJson,
            String status,
            int progressDone,
            int progressTotal,
            Instant createdAt) {
        this.jobId = jobId;
        this.requestedBy = requestedBy;
        this.scopeJson = scopeJson;
        this.status = status;
        this.progressDone = progressDone;
        this.progressTotal = progressTotal;
        this.createdAt = createdAt;
    }
}
