package com.tradepulse.position.repo;

import java.util.List;
import java.util.Optional;

import jakarta.persistence.LockModeType;

import org.springframework.data.jpa.repository.JpaRepository;
import org.springframework.data.jpa.repository.Lock;
import org.springframework.data.jpa.repository.Query;
import org.springframework.data.repository.query.Param;

import com.tradepulse.position.domain.ExecutionMode;

public interface ExecutionModeRepository extends JpaRepository<ExecutionMode, Long> {

    @Lock(LockModeType.PESSIMISTIC_READ)
    @Query("select e from ExecutionMode e where e.accountId = :accountId "
            + "and e.strategyId = :strategyId and e.instrumentId = :instrumentId")
    Optional<ExecutionMode> findForShare(
            @Param("accountId") Long accountId,
            @Param("strategyId") Long strategyId,
            @Param("instrumentId") String instrumentId);

    List<ExecutionMode> findByAccountId(Long accountId);

    /** F-29：锁定账户全部执行模式行（按 id 升序），供签发/消费在同一共享咨询锁域内重建解析链。 */
    @Lock(LockModeType.PESSIMISTIC_READ)
    @Query("select e from ExecutionMode e where e.accountId = :accountId order by e.id asc")
    List<ExecutionMode> findByAccountIdForShare(@Param("accountId") Long accountId);

    Optional<ExecutionMode> findByAccountIdAndStrategyIdAndInstrumentId(
            Long accountId, Long strategyId, String instrumentId);

    Optional<ExecutionMode> findByAccountIdAndStrategyIdIsNullAndInstrumentIdIsNull(Long accountId);

    Optional<ExecutionMode> findByAccountIdAndStrategyIdAndInstrumentIdIsNull(
            Long accountId, Long strategyId);

    Optional<ExecutionMode> findByAccountIdAndStrategyIdIsNullAndInstrumentId(
            Long accountId, String instrumentId);
}
