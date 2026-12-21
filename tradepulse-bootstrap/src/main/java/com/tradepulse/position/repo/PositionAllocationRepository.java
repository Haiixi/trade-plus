package com.tradepulse.position.repo;

import java.util.Optional;

import jakarta.persistence.LockModeType;

import org.springframework.data.jpa.repository.JpaRepository;
import org.springframework.data.jpa.repository.Lock;
import org.springframework.data.jpa.repository.Query;
import org.springframework.data.repository.query.Param;

import com.tradepulse.position.domain.PositionAllocation;

public interface PositionAllocationRepository extends JpaRepository<PositionAllocation, Long> {

    Optional<PositionAllocation> findByAccountId(Long accountId);

    /** issue/consume 门禁：账户级分仓配置行 FOR SHARE（锁序在 accounts 之后、positions 之前）。 */
    @Lock(LockModeType.PESSIMISTIC_READ)
    @Query("select a from PositionAllocation a where a.accountId = :accountId")
    Optional<PositionAllocation> findByAccountIdForShare(@Param("accountId") Long accountId);
}
