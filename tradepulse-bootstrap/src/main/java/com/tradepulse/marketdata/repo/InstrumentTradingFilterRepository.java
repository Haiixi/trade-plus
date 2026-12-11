package com.tradepulse.marketdata.repo;

import java.math.BigDecimal;
import java.time.Instant;
import java.util.Optional;

import org.springframework.data.jpa.repository.JpaRepository;
import org.springframework.data.jpa.repository.Modifying;
import org.springframework.data.jpa.repository.Query;
import org.springframework.data.repository.query.Param;

import com.tradepulse.marketdata.domain.InstrumentTradingFilter;

/**
 * 标的交易规则元数据（A08）：按标的查询 + 原生 upsert。
 *
 * <p>upsert 用 {@code INSERT … ON CONFLICT (instrument_id) DO UPDATE}：批量刷新与单标的兜底
 * 可能并发写入同一标的（两个请求同时触发刷新），数据库层去重比「先查再插」更稳。
 */
public interface InstrumentTradingFilterRepository extends JpaRepository<InstrumentTradingFilter, Long> {

    Optional<InstrumentTradingFilter> findByInstrumentId(String instrumentId);

    @Modifying
    @Query(
            value =
                    """
                    INSERT INTO instrument_trading_filters
                        (instrument_id, min_qty, qty_step, min_notional, source, synced_at)
                    VALUES (:instrumentId, :minQty, :qtyStep, :minNotional, :source, :syncedAt)
                    ON CONFLICT (instrument_id) DO UPDATE SET
                        min_qty = EXCLUDED.min_qty,
                        qty_step = EXCLUDED.qty_step,
                        min_notional = EXCLUDED.min_notional,
                        source = EXCLUDED.source,
                        synced_at = EXCLUDED.synced_at
                    """,
            nativeQuery = true)
    void upsert(
            @Param("instrumentId") String instrumentId,
            @Param("minQty") BigDecimal minQty,
            @Param("qtyStep") BigDecimal qtyStep,
            @Param("minNotional") BigDecimal minNotional,
            @Param("source") String source,
            @Param("syncedAt") Instant syncedAt);
}
