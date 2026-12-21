package com.tradepulse.position.repo;

import java.util.Collection;
import java.util.List;

import jakarta.persistence.LockModeType;

import org.springframework.data.jpa.repository.JpaRepository;
import org.springframework.data.jpa.repository.Lock;
import org.springframework.data.jpa.repository.Query;
import org.springframework.data.repository.query.Param;

import com.tradepulse.position.domain.RiskLimitItem;

public interface RiskLimitItemRepository extends JpaRepository<RiskLimitItem, Long> {

    List<RiskLimitItem> findByLimitId(Long limitId);

    @Lock(LockModeType.PESSIMISTIC_READ)
    @Query("select i from RiskLimitItem i where i.limitId in :limitIds order by i.id asc")
    List<RiskLimitItem> findByLimitIdsForShare(@Param("limitIds") Collection<Long> limitIds);

    void deleteByLimitId(Long limitId);
}
