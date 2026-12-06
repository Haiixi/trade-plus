package com.tradepulse.marketdata.repo;

import java.time.Instant;
import java.util.Collection;
import java.util.List;
import java.util.Optional;

import org.springframework.data.domain.Pageable;
import org.springframework.data.jpa.repository.JpaRepository;
import org.springframework.data.jpa.repository.Query;
import org.springframework.data.repository.query.Param;

import com.tradepulse.marketdata.domain.Candle;

public interface CandleRepository extends JpaRepository<Candle, Long> {

    List<Candle> findByInstrumentIdAndBarIntervalOrderByOpenTimeAsc(
            String instrumentId, String barInterval);

    List<Candle> findByInstrumentIdAndBarIntervalAndOpenTimeBetweenOrderByOpenTimeAsc(
            String instrumentId, String barInterval, Instant from, Instant to);

    @Query(
            """
            SELECT c FROM Candle c
            WHERE c.instrumentId = :instrumentId
              AND c.venue = :venue
              AND c.barInterval = :barInterval
              AND c.openTime >= :from
              AND c.openTime < :to
            ORDER BY c.openTime ASC
            """)
    List<Candle> findRollupSourceBars(
            @Param("instrumentId") String instrumentId,
            @Param("venue") String venue,
            @Param("barInterval") String barInterval,
            @Param("from") Instant from,
            @Param("to") Instant to);

    /** Newest-first page; callers reverse when ascending order is required. */
    List<Candle> findByInstrumentIdAndBarIntervalOrderByOpenTimeDesc(
            String instrumentId, String barInterval, Pageable pageable);

    List<Candle> findByInstrumentIdAndVenueAndBarIntervalOrderByOpenTimeDesc(
            String instrumentId, String venue, String barInterval, Pageable pageable);

    Optional<Candle> findByInstrumentIdAndVenueAndBarIntervalAndOpenTime(
            String instrumentId, String venue, String barInterval, Instant openTime);

    Optional<Candle> findFirstByInstrumentIdAndBarIntervalOrderByOpenTimeDesc(
            String instrumentId, String barInterval);

    Optional<Candle> findFirstByInstrumentIdAndVenueAndBarIntervalOrderByOpenTimeDesc(
            String instrumentId, String venue, String barInterval);

    /** Newest-first bars strictly before {@code beforeOpenTime}. */
    List<Candle> findByInstrumentIdAndBarIntervalAndOpenTimeBeforeOrderByOpenTimeDesc(
            String instrumentId, String barInterval, Instant beforeOpenTime, Pageable pageable);

    /** Oldest-first bars strictly after {@code afterOpenTime}，供影子订单按入场后的 K 线结算。 */
    List<Candle> findByInstrumentIdAndBarIntervalAndOpenTimeAfterOrderByOpenTimeAsc(
            String instrumentId, String barInterval, Instant afterOpenTime, Pageable pageable);

    boolean existsByInstrumentIdAndBarInterval(String instrumentId, String barInterval);

    /**
     * Latest bar per instrument for a given interval (Postgres {@code DISTINCT ON}). Empty {@code
     * instrumentIds} must not be passed — callers should short-circuit.
     */
    @Query(
            value =
                    """
                    SELECT DISTINCT ON (instrument_id) *
                    FROM candles
                    WHERE interval = :barInterval
                      AND instrument_id IN (:instrumentIds)
                    ORDER BY instrument_id, open_time DESC
                    """,
            nativeQuery = true)
    List<Candle> findLatestByInstrumentIdInAndBarInterval(
            @Param("instrumentIds") Collection<String> instrumentIds,
            @Param("barInterval") String barInterval);

    @Query(
            """
            SELECT MAX(c.asOf) FROM Candle c
            WHERE c.instrumentId = :instrumentId AND c.barInterval = :barInterval
            """)
    Optional<Instant> findMaxAsOfByInstrumentIdAndBarInterval(
            @Param("instrumentId") String instrumentId, @Param("barInterval") String barInterval);
}
