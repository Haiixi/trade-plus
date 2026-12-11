package com.tradepulse.position.repo;

import org.springframework.data.jpa.repository.JpaRepository;
import org.springframework.data.jpa.repository.Modifying;
import org.springframework.data.jpa.repository.Query;
import org.springframework.data.repository.query.Param;

import com.tradepulse.position.domain.RiskState;

public interface RiskStateRepository extends JpaRepository<RiskState, Long> {

    /** 并发初始化状态行：ON CONFLICT 避免两个请求同时首次触发时的主键冲突（F/C33）。 */
    @Modifying
    @Query(
            value = "INSERT INTO risk_states (account_id, updated_at) "
                    + "VALUES (:accountId, NOW()) ON CONFLICT (account_id) DO NOTHING",
            nativeQuery = true)
    int insertIfAbsent(@Param("accountId") Long accountId);
}
