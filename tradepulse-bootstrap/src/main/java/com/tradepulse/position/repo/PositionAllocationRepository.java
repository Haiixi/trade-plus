package com.tradepulse.position.repo;

import java.util.Optional;

import org.springframework.data.jpa.repository.JpaRepository;

import com.tradepulse.position.domain.PositionAllocation;

public interface PositionAllocationRepository extends JpaRepository<PositionAllocation, Long> {

    Optional<PositionAllocation> findByAccountId(Long accountId);
}
