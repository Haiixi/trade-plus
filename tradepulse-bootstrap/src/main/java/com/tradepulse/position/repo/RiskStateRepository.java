package com.tradepulse.position.repo;

import java.util.Optional;

import jakarta.persistence.LockModeType;

import org.springframework.data.jpa.repository.JpaRepository;
import org.springframework.data.jpa.repository.Lock;
import org.springframework.data.jpa.repository.Modifying;
import org.springframework.data.jpa.repository.Query;
import org.springframework.data.repository.query.Param;

import com.tradepulse.position.domain.RiskState;

public interface RiskStateRepository extends JpaRepository<RiskState, Long> {

    @Lock(LockModeType.PESSIMISTIC_READ)
    @Query("select r from RiskState r where r.accountId = :accountId")
    Optional<RiskState> findByIdForShare(@Param("accountId") Long accountId);

    /**
     * 幂等建行（A09）：风控状态行的两个「先查再插」入口可能并发创建同一账户的行，
     * 后提交者会命中 {@code risk_states_pkey}。用 {@code ON CONFLICT DO NOTHING}
     * 在数据库层去重，随后重新读取即可拿到已提交的行。
     *
     * <p>插入列与 {@link RiskState#initial(Long)} 语义一致：只写 account_id 与 updated_at，
     * 其余列依赖表默认值 / 可空。注意不能用「捕获主键冲突异常后继续查询」：PostgreSQL
     * 中冲突会让当前事务中止，后续语句必然失败。
     */
    @Modifying
    @Query(
            value =
                    """
                    INSERT INTO risk_states (account_id, updated_at)
                    VALUES (:accountId, NOW())
                    ON CONFLICT (account_id) DO NOTHING
                    """,
            nativeQuery = true)
    int insertIfAbsent(@Param("accountId") Long accountId);
}
