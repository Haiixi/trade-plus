package com.tradepulse.marketdata.repo;

import java.util.List;
import java.util.Optional;

import org.springframework.data.jpa.repository.JpaRepository;

import com.tradepulse.marketdata.domain.IndicatorRecomputeJob;

public interface IndicatorRecomputeJobRepository extends JpaRepository<IndicatorRecomputeJob, Long> {

    Optional<IndicatorRecomputeJob> findByJobId(String jobId);

    boolean existsByStatus(String status);

    boolean existsByStatusIn(List<String> statuses);

    Optional<IndicatorRecomputeJob> findFirstByStatusOrderByCreatedAtAsc(String status);

    List<IndicatorRecomputeJob> findByRequestedByOrderByCreatedAtDesc(Long requestedBy);
}
