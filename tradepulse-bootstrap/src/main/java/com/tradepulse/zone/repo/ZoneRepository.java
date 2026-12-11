package com.tradepulse.zone.repo;

import java.time.Instant;
import java.util.Optional;
import java.util.UUID;

import org.springframework.data.domain.Page;
import org.springframework.data.domain.Pageable;
import org.springframework.data.jpa.repository.JpaRepository;
import org.springframework.data.jpa.repository.Query;
import org.springframework.data.repository.query.Param;

import com.tradepulse.zone.domain.Zone;

public interface ZoneRepository extends JpaRepository<Zone, Long> {

    Optional<Zone> findByPublicId(UUID publicId);

    Optional<Zone> findByInstrumentIdAndBarIntervalAndZoneTypeAndAnchorTimeAndSource(
            String instrumentId,
            String interval,
            String zoneType,
            Instant anchorTime,
            String source);

    @Query(
            """
            SELECT z FROM Zone z
            WHERE (:instrumentId IS NULL OR z.instrumentId = :instrumentId)
              AND (:interval IS NULL OR z.barInterval = :interval)
              AND (:status IS NULL OR z.status = :status)
              AND (:direction IS NULL OR z.direction = :direction)
              AND (:zoneType IS NULL OR z.zoneType = :zoneType)
            ORDER BY z.confirmedAt DESC, z.id DESC
            """)
    Page<Zone> search(
            @Param("instrumentId") String instrumentId,
            @Param("interval") String interval,
            @Param("status") String status,
            @Param("direction") String direction,
            @Param("zoneType") String zoneType,
            Pageable pageable);
}
