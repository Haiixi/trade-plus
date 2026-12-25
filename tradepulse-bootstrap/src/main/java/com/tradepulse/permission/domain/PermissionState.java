package com.tradepulse.permission.domain;

import java.math.BigDecimal;
import java.time.Instant;
import java.util.List;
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

/** 入场权限当前状态（B30）：每个归属键 + 标的 + 周期一行，变化时保留上一状态与迁移次数。 */
@Entity
@Table(name = "permission_states")
@Getter
@Setter
@NoArgsConstructor(access = AccessLevel.PROTECTED)
public class PermissionState {

    @Id
    @GeneratedValue(strategy = GenerationType.IDENTITY)
    private Long id;

    @Column(name = "owner_key", nullable = false, length = 64)
    private String ownerKey;

    @Column(name = "strategy_id")
    private Long strategyId;

    @Column(name = "book_id")
    private Long bookId;

    @Column(name = "instrument_id", nullable = false, length = 64)
    private String instrumentId;

    @Column(name = "interval", nullable = false, length = 16)
    private String barInterval;

    @Column(nullable = false, length = 24)
    private String state;

    @Column(name = "allow_long", nullable = false)
    private boolean allowLong;

    @Column(name = "allow_short", nullable = false)
    private boolean allowShort;

    @Column(name = "size_multiplier", nullable = false, precision = 9, scale = 4)
    private BigDecimal sizeMultiplier;

    @Column(length = 500)
    private String reason;

    @JdbcTypeCode(SqlTypes.JSON)
    @Column(nullable = false, columnDefinition = "jsonb")
    private List<Map<String, Object>> checks;

    @Column(name = "previous_state", length = 24)
    private String previousState;

    @Column(name = "transition_count", nullable = false)
    private int transitionCount;

    @Column(name = "last_signal_id")
    private Long lastSignalId;

    @Column(name = "changed_at", nullable = false)
    private Instant changedAt;

    @Column(name = "created_at", nullable = false)
    private Instant createdAt;

    @Column(name = "updated_at", nullable = false)
    private Instant updatedAt;

    public static PermissionState create(
            String ownerKey,
            Long strategyId,
            Long bookId,
            String instrumentId,
            String barInterval,
            PermissionPayload payload,
            Long signalId,
            Instant now) {
        PermissionState state = new PermissionState();
        state.ownerKey = ownerKey;
        state.strategyId = strategyId;
        state.bookId = bookId;
        state.instrumentId = instrumentId;
        state.barInterval = barInterval;
        state.state = payload.state();
        state.allowLong = payload.allowLong();
        state.allowShort = payload.allowShort();
        state.sizeMultiplier = payload.sizeMultiplier();
        state.reason = payload.reason();
        state.checks = payload.checks();
        state.lastSignalId = signalId;
        state.changedAt = now;
        state.createdAt = now;
        state.updatedAt = now;
        return state;
    }

    /** 应用最新权限；返回 true 表示状态/方向/仓位建议发生变化（需要提醒）。 */
    public boolean apply(PermissionPayload payload, Long signalId, Instant now) {
        boolean changed = !state.equals(payload.state())
                || allowLong != payload.allowLong()
                || allowShort != payload.allowShort()
                || sizeMultiplier.compareTo(payload.sizeMultiplier()) != 0;
        this.lastSignalId = signalId;
        this.updatedAt = now;
        if (!changed) {
            return false;
        }
        this.previousState = this.state;
        this.state = payload.state();
        this.allowLong = payload.allowLong();
        this.allowShort = payload.allowShort();
        this.sizeMultiplier = payload.sizeMultiplier();
        this.reason = payload.reason();
        this.checks = payload.checks();
        this.transitionCount += 1;
        this.changedAt = now;
        return true;
    }

    public PermissionPayload payload() {
        return new PermissionPayload(
                state, allowLong, allowShort, sizeMultiplier, reason,
                checks == null ? List.of() : checks);
    }
}
