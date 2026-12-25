package com.tradepulse.backtest.domain;

import java.math.BigDecimal;
import java.time.Instant;
import java.util.List;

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
import org.hibernate.annotations.JdbcTypeCode;
import org.hibernate.type.SqlTypes;

@Entity
@Table(name = "backtest_results")
@Getter
@Setter
@NoArgsConstructor(access = AccessLevel.PROTECTED)
public class BacktestResult {

    @Id
    @GeneratedValue(strategy = GenerationType.IDENTITY)
    private Long id;

    @Column(name = "job_id", nullable = false, unique = true)
    private Long jobId;

    @Column(nullable = false, precision = 36, scale = 18)
    private BigDecimal equity;

    @Column(nullable = false, precision = 36, scale = 18)
    private BigDecimal pnl;

    @Column(name = "max_drawdown", nullable = false, precision = 36, scale = 18)
    private BigDecimal maxDrawdown;

    @Column(name = "trade_count", nullable = false)
    private int tradeCount;

    @Column(name = "win_count", nullable = false)
    private int winCount;

    @Column(name = "closed_trades", nullable = false)
    private int closedTrades;

    @JdbcTypeCode(SqlTypes.JSON)
    @Column(columnDefinition = "jsonb")
    private List<String> gaps;

    @Column(name = "signal_count", nullable = false)
    private int signalCount;

    @Column(name = "skipped_signals", nullable = false)
    private int skippedSignals;

    @Column(name = "rejection_count", nullable = false)
    private int rejectionCount;

    @Column(name = "rejection_rate", precision = 9, scale = 6)
    private BigDecimal rejectionRate;

    @Column(name = "average_r", precision = 18, scale = 8)
    private BigDecimal averageR;

    @Column(name = "expectancy", precision = 18, scale = 8)
    private BigDecimal expectancy;

    @Column(name = "total_r", precision = 18, scale = 8)
    private BigDecimal totalR;

    @Column(name = "profit_factor", precision = 18, scale = 8)
    private BigDecimal profitFactor;

    @JdbcTypeCode(SqlTypes.JSON)
    @Column(name = "closed_pnls", columnDefinition = "jsonb")
    private List<String> closedPnls;

    @Column(name = "updated_at", nullable = false)
    private Instant updatedAt;
}
