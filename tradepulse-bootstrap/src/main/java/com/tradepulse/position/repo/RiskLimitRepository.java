package com.tradepulse.position.repo;

import java.util.List;
import java.util.Optional;

import jakarta.persistence.LockModeType;

import org.springframework.data.jpa.repository.JpaRepository;
import org.springframework.data.jpa.repository.Lock;
import org.springframework.data.jpa.repository.Query;
import org.springframework.data.repository.query.Param;

import com.tradepulse.position.domain.RiskLimit;

public interface RiskLimitRepository extends JpaRepository<RiskLimit, Long> {

    Optional<RiskLimit> findByScopeAndOwnerId(String scope, Long ownerId);

    List<RiskLimit> findByScope(String scope);

    List<RiskLimit> findByScopeAndOwnerIdIsNull(String scope);

    /** F-26：gate 快照所需适用限额头行（SYSTEM + 本用户 USER + 本账户 ACCOUNT）。 */
    @Query("""
            select l from RiskLimit l
            where l.scope = 'SYSTEM'
               or (l.scope = 'USER' and l.ownerId = :userId)
               or (l.scope = 'ACCOUNT' and l.ownerId = :accountId)
            order by l.id asc
            """)
    List<RiskLimit> findApplicable(@Param("userId") Long userId, @Param("accountId") Long accountId);

    /** consume 门禁：适用限额头行 FOR SHARE（按 id 升序）。 */
    @Lock(LockModeType.PESSIMISTIC_READ)
    @Query("""
            select l from RiskLimit l
            where l.scope = 'SYSTEM'
               or (l.scope = 'USER' and l.ownerId = :userId)
               or (l.scope = 'ACCOUNT' and l.ownerId = :accountId)
            order by l.id asc
            """)
    List<RiskLimit> findApplicableForShare(
            @Param("userId") Long userId, @Param("accountId") Long accountId);
}
