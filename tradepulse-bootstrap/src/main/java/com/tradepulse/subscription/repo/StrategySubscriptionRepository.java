package com.tradepulse.subscription.repo;

import java.util.List;
import java.util.Optional;
import java.util.UUID;

import jakarta.persistence.LockModeType;

import org.springframework.data.jpa.repository.JpaRepository;
import org.springframework.data.jpa.repository.Lock;
import org.springframework.data.jpa.repository.Query;
import org.springframework.data.repository.query.Param;

import com.tradepulse.subscription.domain.StrategySubscription;

public interface StrategySubscriptionRepository extends JpaRepository<StrategySubscription, Long> {

    @Lock(LockModeType.PESSIMISTIC_READ)
    @Query("select s from StrategySubscription s where s.id = :id")
    Optional<StrategySubscription> findByIdForShare(@Param("id") Long id);

    Optional<StrategySubscription> findByPublicId(UUID publicId);

    List<StrategySubscription> findByUserIdOrderByUpdatedAtDesc(Long userId);

    List<StrategySubscription> findByUserIdAndStrategyIdOrderByUpdatedAtDesc(
            Long userId, Long strategyId);

    List<StrategySubscription> findByStrategyIdOrderByCreatedAtAsc(Long strategyId);

    boolean existsByStrategyIdAndInstrumentIdAndBarInterval(
            Long strategyId, String instrumentId, String barInterval);

    /** 按绑定键取订阅（信号缺少 subscription_id 时的回退查询）。 */
    Optional<StrategySubscription> findFirstByStrategyIdAndInstrumentIdAndBarInterval(
            Long strategyId, String instrumentId, String barInterval);

    void deleteByStrategyId(Long strategyId);

    /**
     * execution_json 里指向指定连接的订阅 id（JSONB 软引用，JPQL 无法表达；连接删除时重置为 OFF）。
     * jsonb_exists 函数形式避免与 JDBC 参数占位符 ？ 冲突。
     */
    @Query(
            value = "SELECT id FROM strategy_subscriptions WHERE jsonb_exists(execution_json, 'connectionPublicId') "
                    + "AND execution_json ->> 'connectionPublicId' = :connectionPublicId",
            nativeQuery = true)
    List<Long> findIdsByExecutionConnectionPublicId(
            @Param("connectionPublicId") String connectionPublicId);

    /** execution_json 里指向指定模拟账户的订阅 id（PAPER 软引用；账户删除时重置为 OFF）。 */
    @Query(
            value = "SELECT id FROM strategy_subscriptions WHERE jsonb_exists(execution_json, 'accountPublicId') "
                    + "AND execution_json ->> 'accountPublicId' = :accountPublicId",
            nativeQuery = true)
    List<Long> findIdsByExecutionAccountPublicId(@Param("accountPublicId") String accountPublicId);
}
