package com.tradepulse.marketdata.repo;

import java.time.Instant;
import java.util.List;
import java.util.Optional;

import org.springframework.data.jpa.repository.JpaRepository;
import org.springframework.data.jpa.repository.Modifying;
import org.springframework.data.jpa.repository.Query;
import org.springframework.data.repository.query.Param;
import org.springframework.transaction.annotation.Transactional;

import com.tradepulse.marketdata.domain.IndicatorRecomputeJob;

public interface IndicatorRecomputeJobRepository extends JpaRepository<IndicatorRecomputeJob, Long> {

    Optional<IndicatorRecomputeJob> findByJobId(String jobId);

    boolean existsByStatus(String status);

    boolean existsByStatusIn(List<String> statuses);

    Optional<IndicatorRecomputeJob> findFirstByStatusOrderByCreatedAtAsc(String status);

    List<IndicatorRecomputeJob> findByRequestedByOrderByCreatedAtDesc(Long requestedBy);

    /**
     * Fails RUNNING jobs whose heartbeat (claim or last finished unit) is older than {@code
     * cutoff}. Recovers the global RUNNING slot after a worker crash; without this a crashed
     * job would 409 every subsequent recompute forever.
     */
    @Modifying
    @Transactional
    @Query(
            """
            UPDATE IndicatorRecomputeJob j
            SET j.status = 'FAILED', j.errorMessage = :reason, j.finishedAt = CURRENT_TIMESTAMP
            WHERE j.status = 'RUNNING'
              AND COALESCE(j.heartbeatAt, j.startedAt, j.createdAt) < :cutoff
            """)
    int reapStaleRunning(@Param("cutoff") Instant cutoff, @Param("reason") String reason);
}
