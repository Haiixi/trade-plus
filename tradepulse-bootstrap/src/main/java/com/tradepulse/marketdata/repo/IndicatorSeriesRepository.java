package com.tradepulse.marketdata.repo;

import java.time.Instant;
import java.util.List;
import java.util.Optional;

import org.springframework.data.domain.Pageable;
import org.springframework.data.jpa.repository.JpaRepository;
import org.springframework.data.jpa.repository.Modifying;
import org.springframework.data.jpa.repository.Query;
import org.springframework.data.repository.query.Param;

import com.tradepulse.marketdata.domain.IndicatorSeries;

public interface IndicatorSeriesRepository extends JpaRepository<IndicatorSeries, Long> {

    List<IndicatorSeries> findByInstrumentIdAndBarIntervalAndIndicatorAndParamsHashOrderByOpenTimeAsc(
            String instrumentId, String barInterval, String indicator, String paramsHash);

    List<IndicatorSeries>
            findByInstrumentIdAndBarIntervalAndIndicatorAndParamsHashOrderByOpenTimeDesc(
                    String instrumentId,
                    String barInterval,
                    String indicator,
                    String paramsHash,
                    Pageable pageable);

    List<IndicatorSeries>
            findByInstrumentIdAndBarIntervalAndIndicatorAndParamsHashAndOpenTimeBetweenOrderByOpenTimeAsc(
                    String instrumentId,
                    String barInterval,
                    String indicator,
                    String paramsHash,
                    Instant from,
                    Instant to);

    Optional<IndicatorSeries>
            findByInstrumentIdAndBarIntervalAndIndicatorAndParamsHashAndOpenTime(
                    String instrumentId,
                    String barInterval,
                    String indicator,
                    String paramsHash,
                    Instant openTime);

    @Query(
            """
            SELECT MAX(s.asOf) FROM IndicatorSeries s
            WHERE s.instrumentId = :instrumentId
              AND s.barInterval = :barInterval
              AND s.indicator = :indicator
              AND s.paramsHash = :paramsHash
            """)
    Optional<Instant> findMaxAsOf(
            @Param("instrumentId") String instrumentId,
            @Param("barInterval") String barInterval,
            @Param("indicator") String indicator,
            @Param("paramsHash") String paramsHash);

    @Modifying(clearAutomatically = true, flushAutomatically = true)
    @Query(
            """
            DELETE FROM IndicatorSeries s
            WHERE s.instrumentId = :instrumentId
              AND s.barInterval = :barInterval
              AND s.indicator = :indicator
              AND s.paramsHash = :paramsHash
            """)
    void deleteByInstrumentIdAndBarIntervalAndIndicatorAndParamsHash(
            @Param("instrumentId") String instrumentId,
            @Param("barInterval") String barInterval,
            @Param("indicator") String indicator,
            @Param("paramsHash") String paramsHash);
}
