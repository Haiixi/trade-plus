package com.tradepulse.strategy.repo;

import java.util.List;
import java.util.Optional;
import java.util.UUID;

import jakarta.persistence.LockModeType;

import org.springframework.data.jpa.repository.JpaRepository;
import org.springframework.data.jpa.repository.Lock;
import org.springframework.data.jpa.repository.Query;
import org.springframework.data.repository.query.Param;

import com.tradepulse.strategy.domain.Strategy;

public interface StrategyRepository extends JpaRepository<Strategy, Long> {

    @Lock(LockModeType.PESSIMISTIC_READ)
    @Query("select s from Strategy s where s.id = :id")
    Optional<Strategy> findByIdForShare(@Param("id") Long id);

    Optional<Strategy> findByPublicId(UUID publicId);

    Optional<Strategy> findByPublicIdAndUserId(UUID publicId, Long userId);

    List<Strategy> findByUserIdOrderByUpdatedAtDesc(Long userId);

    /** B35：同一用户的策略组内，一个周期角色只能绑定一个策略。 */
    boolean existsByUserIdAndStrategyGroupAndTimeframeRole(
            Long userId, String strategyGroup, String timeframeRole);

    List<Strategy> findByUserIdAndStrategyGroupOrderByTimeframeRoleAsc(
            Long userId, String strategyGroup);

    /** 平台内置策略按稳定键查询（幂等 seed 与只读守卫用）。 */
    Optional<Strategy> findByBuiltinKey(String builtinKey);

    /** 平台内置策略按 publicId 查询（所有登录用户可读、可挂图表）。 */
    Optional<Strategy> findByPublicIdAndPlatformTrue(UUID publicId);

    /** 策略列表：用户策略在前（新→旧），平台内置策略在后。 */
    List<Strategy> findByUserIdOrPlatformTrueOrderByPlatformAscUpdatedAtDesc(Long userId);

    /**
     * 遗留 execution_json 里指向指定连接的策略 id（Python 回退读取的 JSONB 软引用；
     * 连接删除时重置为 OFF。jsonb_exists 函数形式避免与 JDBC 参数占位符 ？ 冲突）。
     */
    @org.springframework.data.jpa.repository.Query(
            value = "SELECT id FROM strategies WHERE jsonb_exists(execution_json, 'connectionPublicId') "
                    + "AND execution_json ->> 'connectionPublicId' = :connectionPublicId",
            nativeQuery = true)
    List<Long> findIdsByLegacyExecutionConnectionPublicId(
            @org.springframework.data.repository.query.Param("connectionPublicId") String connectionPublicId);

    /** 遗留 execution_json 里指向指定模拟账户的策略 id（PAPER 软引用；账户删除时重置为 OFF）。 */
    @org.springframework.data.jpa.repository.Query(
            value = "SELECT id FROM strategies WHERE jsonb_exists(execution_json, 'accountPublicId') "
                    + "AND execution_json ->> 'accountPublicId' = :accountPublicId",
            nativeQuery = true)
    List<Long> findIdsByLegacyExecutionAccountPublicId(
            @org.springframework.data.repository.query.Param("accountPublicId") String accountPublicId);
}
