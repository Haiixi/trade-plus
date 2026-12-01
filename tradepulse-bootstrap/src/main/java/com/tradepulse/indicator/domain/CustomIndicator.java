package com.tradepulse.indicator.domain;

import java.time.Instant;
import java.util.List;
import java.util.Map;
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

@Entity
@Table(name = "custom_indicators")
@Getter
@Setter
@NoArgsConstructor(access = AccessLevel.PROTECTED)
public class CustomIndicator {

    @Id
    @GeneratedValue(strategy = GenerationType.IDENTITY)
    private Long id;

    @Column(name = "public_id", nullable = false, unique = true)
    private UUID publicId;

    /** 属主用户 id；平台内置指标为 NULL（isPlatform=TRUE）。 */
    @Column(name = "user_id")
    private Long userId;

    /** TRUE = 平台内置指标（所有用户可读可算，只读）。 */
    @Column(name = "is_platform", nullable = false)
    private boolean platform;

    /** 平台内置指标稳定键（SMC），非平台指标为 NULL。 */
    @Column(name = "builtin_key", length = 64)
    private String builtinKey;

    /** 指标目录 schema 版本（平台指标 = 2，旧的自定义指标 = 1）。 */
    @Column(name = "schema_version", nullable = false)
    private int schemaVersion;

    /** 图表校验器输出的完整 META（params/series/fills/events…，与 chart_artifacts.meta 同源）。 */
    @JdbcTypeCode(SqlTypes.JSON)
    @Column(name = "chart_meta", columnDefinition = "jsonb")
    private JsonNode chartMeta;

    @Column(nullable = false, length = 128)
    private String name;

    @Column(nullable = false, length = 512)
    private String description;

    /** true = 主图叠加（共享价格轴），false = 副图独立窗格。派生自 META。 */
    @Column(nullable = false)
    private boolean overlay;

    /** 计算 warmup bar 数，派生自 META（默认 250）。 */
    @Column(nullable = false)
    private int warmup;

    /** [{key,type:int|float,default,min?,max?,step?}]，派生自 META。 */
    @JdbcTypeCode(SqlTypes.JSON)
    @Column(name = "params_schema", nullable = false, columnDefinition = "jsonb")
    private List<Map<String, Object>> paramsSchema;

    /** [{key,type:line|histogram,color?}]，派生自 META。 */
    @JdbcTypeCode(SqlTypes.JSON)
    @Column(nullable = false, columnDefinition = "jsonb")
    private List<Map<String, Object>> series;

    @Column(name = "source_text", nullable = false, columnDefinition = "text")
    private String sourceText;

    /** ACTIVE | ERROR（校验或试跑失败，实体仍保留）。 */
    @Column(nullable = false, length = 32)
    private String status;

    @Column(name = "last_error", columnDefinition = "text")
    private String lastError;

    /** PRIVATE | PUBLIC（MVP 仅 PRIVATE，为广场预留）。 */
    @Column(nullable = false, length = 32)
    private String visibility;

    @Column(name = "created_at", nullable = false)
    private Instant createdAt;

    @Column(name = "updated_at", nullable = false)
    private Instant updatedAt;

    public CustomIndicator(
            UUID publicId,
            Long userId,
            String name,
            String description,
            boolean overlay,
            int warmup,
            List<Map<String, Object>> paramsSchema,
            List<Map<String, Object>> series,
            String sourceText,
            String status,
            String lastError,
            String visibility,
            Instant createdAt,
            Instant updatedAt) {
        this.publicId = publicId;
        this.userId = userId;
        this.name = name;
        this.description = description;
        this.overlay = overlay;
        this.warmup = warmup;
        this.paramsSchema = paramsSchema;
        this.series = series;
        this.sourceText = sourceText;
        this.status = status;
        this.lastError = lastError;
        this.visibility = visibility;
        this.createdAt = createdAt;
        this.updatedAt = updatedAt;
    }

    /** 平台内置指标构造（user_id = NULL，isPlatform = TRUE，schemaVersion = 2）。 */
    public CustomIndicator(
            UUID publicId,
            String builtinKey,
            String name,
            String description,
            boolean overlay,
            int warmup,
            List<Map<String, Object>> paramsSchema,
            List<Map<String, Object>> series,
            String sourceText,
            String status,
            String visibility,
            int schemaVersion,
            JsonNode chartMeta,
            Instant createdAt,
            Instant updatedAt) {
        this.publicId = publicId;
        this.userId = null;
        this.platform = true;
        this.builtinKey = builtinKey;
        this.name = name;
        this.description = description;
        this.overlay = overlay;
        this.warmup = warmup;
        this.paramsSchema = paramsSchema;
        this.series = series;
        this.sourceText = sourceText;
        this.status = status;
        this.lastError = null;
        this.visibility = visibility;
        this.schemaVersion = schemaVersion;
        this.chartMeta = chartMeta;
        this.createdAt = createdAt;
        this.updatedAt = updatedAt;
    }
}
