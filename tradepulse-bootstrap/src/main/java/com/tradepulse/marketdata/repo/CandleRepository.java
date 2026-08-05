package com.tradepulse.marketdata.repo;

import java.time.Instant;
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

    List<Candle> findByInstrumentIdAndVenueAndBarIntervalOrderByOpenTimeDesc(
            String instrumentId, String venue, String barInterval, Pageable pageable);

    Optional<Candle> findByInstrumentIdAndVenueAndBarIntervalAndOpenTime(
            String instrumentId, String venue, String barInterval, Instant openTime);

    Optional<Candle> findFirstByInstrumentIdAndBarIntervalOrderByOpenTimeDesc(
            String instrumentId, String barInterval);

    @Query(
            """
            SELECT MAX(c.asOf) FROM Candle c
            WHERE c.instrumentId = :instrumentId AND c.barInterval = :barInterval
            """)
    Optional<Instant> findMaxAsOfByInstrumentIdAndBarInterval(
            @Param("instrumentId") String instrumentId, @Param("barInterval") String barInterval);
}
