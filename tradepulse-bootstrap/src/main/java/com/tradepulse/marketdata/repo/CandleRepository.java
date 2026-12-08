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

    /**
     * 「最新价」查询（持仓视图 / 平仓缺省价用，持仓接口前端每 3 秒轮询）：
     * 5m / 15m / 1h / 4h / 1d 里 open_time 最新的一根 K 线；open_time 相同时取周期更细的。
     *
     * <p><b>为什么不能写成 {@code interval IN (...) ORDER BY open_time DESC LIMIT 1}</b>：
     * 跨周期集合的排序条件用不上 {@code (instrument_id, interval, open_time DESC)} 索引的
     * 有序性，执行计划是「取出该标的命中周期的<b>全部</b> K 线再排序取 1」——生产上两年级
     * 别的 5 分钟数据一次要扫几十万行（实测单标的 8517 行 / 119 ms）。改写成每个周期各取
     * 最新 1 行（各自走索引）、外层只在 5 行里挑选后，同一标的实测 0.315 ms。周期固定为这
     * 五个，不做参数；子查询必须用括号包住，内层 {@code LIMIT 1} 才会保留。
     */
    @Query(
            value =
                    """
                    SELECT * FROM (
                      (SELECT * FROM candles WHERE instrument_id = :instrumentId AND interval = '5m'  ORDER BY open_time DESC LIMIT 1)
                      UNION ALL
                      (SELECT * FROM candles WHERE instrument_id = :instrumentId AND interval = '15m' ORDER BY open_time DESC LIMIT 1)
                      UNION ALL
                      (SELECT * FROM candles WHERE instrument_id = :instrumentId AND interval = '1h'  ORDER BY open_time DESC LIMIT 1)
                      UNION ALL
                      (SELECT * FROM candles WHERE instrument_id = :instrumentId AND interval = '4h'  ORDER BY open_time DESC LIMIT 1)
                      UNION ALL
                      (SELECT * FROM candles WHERE instrument_id = :instrumentId AND interval = '1d'  ORDER BY open_time DESC LIMIT 1)
                    ) c
                    ORDER BY open_time DESC,
                      CASE interval WHEN '5m' THEN 1 WHEN '15m' THEN 2 WHEN '1h' THEN 3 WHEN '4h' THEN 4 ELSE 5 END
                    LIMIT 1
                    """,
            nativeQuery = true)
    Optional<Candle> findLatestCloseByInstrumentIdAndBarIntervalIn(
            @Param("instrumentId") String instrumentId);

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
