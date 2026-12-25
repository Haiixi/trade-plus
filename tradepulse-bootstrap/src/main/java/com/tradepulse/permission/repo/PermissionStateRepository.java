package com.tradepulse.permission.repo;

import java.util.Collection;
import java.util.List;
import java.util.Optional;

import org.springframework.data.jpa.repository.JpaRepository;

import com.tradepulse.permission.domain.PermissionState;

public interface PermissionStateRepository extends JpaRepository<PermissionState, Long> {

    Optional<PermissionState> findByOwnerKeyAndInstrumentIdAndBarInterval(
            String ownerKey, String instrumentId, String barInterval);

    List<PermissionState> findByStrategyIdInOrderByUpdatedAtDesc(Collection<Long> strategyIds);

    List<PermissionState> findByStrategyIdInAndInstrumentIdOrderByUpdatedAtDesc(
            Collection<Long> strategyIds, String instrumentId);

    List<PermissionState> findByStrategyIdInAndInstrumentIdAndBarIntervalOrderByUpdatedAtDesc(
            Collection<Long> strategyIds, String instrumentId, String barInterval);
}
