package com.tradepulse.chart.domain;

import java.time.Instant;
import java.util.UUID;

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
import tools.jackson.databind.JsonNode;

/**
 * 私有图表编译产物（schemaVersion=2 图表脚本）：校验通过后落库的不可变快照。
 * 会话通过 {@code sourceRef.kind=artifact} 挂载；同一属主 + kind + language + 摘要
 * 唯一（编译缓存）。
 */
@Entity
@Table(name = "chart_artifacts")
@Getter
@Setter
@NoArgsConstructor(access = AccessLevel.PROTECTED)
public class ChartArtifact {

    @Id
    @GeneratedValue(strategy = GenerationType.IDENTITY)
    private Long id;

    @Column(name = "public_id", nullable = false, unique = true)
    private UUID publicId;

    /** 属主用户 id；平台内置产物为 NULL（is_platform=TRUE）。 */
    @Column(name = "user_id")
    private Long userId;

    /** TRUE = 平台内置产物（所有用户可挂载，只读）。 */
    @Column(name = "is_platform", nullable = false)
    private boolean platform;

    /** 平台内置产物稳定键（SMC / SUPERTREND_SPECIAL_PATTERNS），非平台产物为 NULL。 */
    @Column(name = "builtin_key", length = 64)
    private String builtinKey;

    /** INDICATOR | STRATEGY（来自编译请求 studyKind）。 */
    @Column(nullable = false, length = 32)
    private String kind;

    @Column(nullable = false, length = 128)
    private String name;

    /** PYTHON（Pine 编译器接入后扩展）。 */
    @Column(nullable = false, length = 32)
    private String language;

    @Column(name = "source_text", nullable = false, columnDefinition = "text")
    private String sourceText;

    /** 源码 SHA-256 十六进制（64 字符，CHAR(64) 与 V29 迁移一致）。 */
    @JdbcTypeCode(SqlTypes.CHAR)
    @Column(name = "source_digest", nullable = false, length = 64)
    private String sourceDigest;

    /** true=主图叠加，false=副图独立窗格，来自 META.overlay。 */
    @Column(nullable = false)
    private boolean overlay;

    /** 计算 warmup bar 数，来自 META.warmup。 */
    @Column(nullable = false)
    private int warmup;

    /** 校验输出的完整 META（含 params/series/fills/events/requiredCapabilities）。 */
    @JdbcTypeCode(SqlTypes.JSON)
    @Column(nullable = false, columnDefinition = "jsonb")
    private JsonNode meta;

    @Column(name = "created_at", nullable = false)
    private Instant createdAt;

    public ChartArtifact(
            UUID publicId,
            Long userId,
            String kind,
            String name,
            String language,
            String sourceText,
            String sourceDigest,
            boolean overlay,
            int warmup,
            JsonNode meta,
            Instant createdAt) {
        this.publicId = publicId;
        this.userId = userId;
        this.kind = kind;
        this.name = name;
        this.language = language;
        this.sourceText = sourceText;
        this.sourceDigest = sourceDigest;
        this.overlay = overlay;
        this.warmup = warmup;
        this.meta = meta;
        this.createdAt = createdAt;
    }

    /** 平台内置产物构造（user_id = NULL，is_platform = TRUE）。 */
    public ChartArtifact(
            UUID publicId,
            String builtinKey,
            String kind,
            String name,
            String language,
            String sourceText,
            String sourceDigest,
            boolean overlay,
            int warmup,
            JsonNode meta,
            Instant createdAt) {
        this.publicId = publicId;
        this.userId = null;
        this.platform = true;
        this.builtinKey = builtinKey;
        this.kind = kind;
        this.name = name;
        this.language = language;
        this.sourceText = sourceText;
        this.sourceDigest = sourceDigest;
        this.overlay = overlay;
        this.warmup = warmup;
        this.meta = meta;
        this.createdAt = createdAt;
    }
}
