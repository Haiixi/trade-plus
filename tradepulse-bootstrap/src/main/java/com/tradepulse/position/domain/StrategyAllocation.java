package com.tradepulse.position.domain;

import java.math.BigDecimal;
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

/**
 * 策略资金桶（设计：strategy-capital-allocation-design §6）：
 * 一个账户 = 资金池；每个桶 = 该账户下分配给某个策略的预算。
 *
 * <p>{@code allocatedAmount} 是预算上限而不是冻结现金；现金仍记在账户上，
 * 桶的「可用」= 分配额 − 桶内已用（持仓成本 / 保证金占用）。
 */
@Entity
@Table(name = "strategy_allocations")
@Getter
@Setter
@NoArgsConstructor(access = AccessLevel.PROTECTED)
public class StrategyAllocation {

    public static final String STATUS_ACTIVE = "ACTIVE";
    public static final String STATUS_PAUSED = "PAUSED";
    public static final String STATUS_CLOSED = "CLOSED";

    public static final String ORIGIN_MANUAL = "MANUAL";
    public static final String ORIGIN_DEFAULT = "DEFAULT";

    @Id
    @GeneratedValue(strategy = GenerationType.IDENTITY)
    private Long id;

    @Column(name = "public_id", nullable = false, unique = true)
    private UUID publicId;

    @Column(name = "user_id", nullable = false)
    private Long userId;

    @Column(name = "account_id", nullable = false)
    private Long accountId;

    @Column(name = "strategy_id", nullable = false)
    private Long strategyId;

    @Column(name = "allocated_amount", nullable = false, precision = 36, scale = 18)
    private BigDecimal allocatedAmount;

    @Column(name = "risk_pct", precision = 10, scale = 4)
    private BigDecimal riskPct;

    @Column(name = "max_position_notional", precision = 36, scale = 18)
    private BigDecimal maxPositionNotional;

    @Column(nullable = false, length = 16)
    private String status;

    @Column(nullable = false, length = 16)
    private String origin;

    @Column(name = "created_at", nullable = false)
    private Instant createdAt;

    @Column(name = "updated_at", nullable = false)
    private Instant updatedAt;

    public static StrategyAllocation of(
            Long userId,
            Long accountId,
            Long strategyId,
            BigDecimal allocatedAmount,
            String origin) {
        StrategyAllocation allocation = new StrategyAllocation();
        allocation.publicId = UUID.randomUUID();
        allocation.userId = userId;
        allocation.accountId = accountId;
        allocation.strategyId = strategyId;
        allocation.allocatedAmount = allocatedAmount;
        allocation.status = STATUS_ACTIVE;
        allocation.origin = origin == null ? ORIGIN_MANUAL : origin;
        allocation.createdAt = Instant.now();
        allocation.updatedAt = allocation.createdAt;
        return allocation;
    }

    public void touch() {
        this.updatedAt = Instant.now();
    }

    public boolean active() {
        return STATUS_ACTIVE.equals(status);
    }

    public static String normalizeStatus(String raw) {
        String value = raw == null ? "" : raw.trim().toUpperCase();
        if (STATUS_ACTIVE.equals(value) || STATUS_PAUSED.equals(value) || STATUS_CLOSED.equals(value)) {
            return value;
        }
        throw new IllegalArgumentException("status 仅支持 ACTIVE / PAUSED / CLOSED");
    }
}
