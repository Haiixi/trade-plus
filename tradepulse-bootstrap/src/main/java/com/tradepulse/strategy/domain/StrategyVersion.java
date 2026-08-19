package com.tradepulse.strategy.domain;

import java.time.Instant;

import jakarta.persistence.Column;
import jakarta.persistence.Entity;
import jakarta.persistence.FetchType;
import jakarta.persistence.GeneratedValue;
import jakarta.persistence.GenerationType;
import jakarta.persistence.Id;
import jakarta.persistence.JoinColumn;
import jakarta.persistence.ManyToOne;
import jakarta.persistence.Table;
import jakarta.persistence.UniqueConstraint;
import lombok.AccessLevel;
import lombok.Getter;
import lombok.NoArgsConstructor;
import lombok.Setter;

@Entity
@Table(
        name = "strategy_versions",
        uniqueConstraints = @UniqueConstraint(columnNames = {"strategy_id", "version_no"}))
@Getter
@Setter
@NoArgsConstructor(access = AccessLevel.PROTECTED)
public class StrategyVersion {

    @Id
    @GeneratedValue(strategy = GenerationType.IDENTITY)
    private Long id;

    @ManyToOne(fetch = FetchType.LAZY, optional = false)
    @JoinColumn(name = "strategy_id", nullable = false)
    private Strategy strategy;

    @Column(name = "version_no", nullable = false)
    private int versionNo;

    /** PYTHON | PINE_LIKE | … */
    @Column(nullable = false, length = 32)
    private String dialect;

    @Column(name = "source_text", nullable = false, columnDefinition = "text")
    private String sourceText;

    /** Transpiled or copy of source for PYTHON; runner prefers this. */
    @Column(name = "executable_source", columnDefinition = "text")
    private String executableSource;

    /** PENDING | OK | FAILED */
    @Column(name = "transpile_status", nullable = false, length = 32)
    private String transpileStatus;

    @Column(name = "transpile_error", columnDefinition = "text")
    private String transpileError;

    @Column(name = "created_at", nullable = false)
    private Instant createdAt;

    public StrategyVersion(
            Strategy strategy,
            int versionNo,
            String dialect,
            String sourceText,
            String executableSource,
            String transpileStatus,
            String transpileError,
            Instant createdAt) {
        this.strategy = strategy;
        this.versionNo = versionNo;
        this.dialect = dialect;
        this.sourceText = sourceText;
        this.executableSource = executableSource;
        this.transpileStatus = transpileStatus;
        this.transpileError = transpileError;
        this.createdAt = createdAt;
    }
}