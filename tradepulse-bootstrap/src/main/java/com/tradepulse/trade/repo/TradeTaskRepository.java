package com.tradepulse.trade.repo;

import java.util.List;
import java.util.Optional;
import java.util.UUID;

import jakarta.persistence.LockModeType;

import org.springframework.data.jpa.repository.JpaRepository;
import org.springframework.data.jpa.repository.Lock;
import org.springframework.data.jpa.repository.Query;
import org.springframework.data.repository.query.Param;

import com.tradepulse.trade.domain.TradeTask;

public interface TradeTaskRepository extends JpaRepository<TradeTask, Long> {

    /** consume 第一步：交易行 FOR SHARE（PESSIMISTIC_READ），与停用/关闭的交易行写锁串行。 */
    @Lock(LockModeType.PESSIMISTIC_READ)
    @Query("select t from TradeTask t where t.id = :id")
    Optional<TradeTask> findByIdForShare(@Param("id") Long id);

    Optional<TradeTask> findByPublicId(UUID publicId);

    List<TradeTask> findByUserIdOrderByCreatedAtDesc(Long userId);

    Optional<TradeTask> findBySubscriptionId(Long subscriptionId);

    boolean existsBySubscriptionId(Long subscriptionId);

    List<TradeTask> findByAccountId(Long accountId);

    List<TradeTask> findByAccountIdAndEnabledTrue(Long accountId);

    List<TradeTask> findByUserIdAndArchivedFalse(Long userId);

    /** 列表 / summary 用：一次取出当前用户全部交易（数量小，状态与过滤在内存推导）。 */
    List<TradeTask> findByUserId(Long userId);

    /** 桶剩余额度与删除释放判断：同桶其它未归档交易。 */
    List<TradeTask> findByAllocationIdAndArchivedFalse(Long allocationId);

    long countByAllocationId(Long allocationId);

    /** 定时开启扫描：未开启、未归档、到达计划时间且尚未尝试过。 */
    List<TradeTask> findByEnabledFalseAndArchivedFalseAndScheduledStartAtLessThanEqualAndAutoStartAttemptedAtIsNull(
            java.time.Instant now);

    /** 到期扫描：开启中、未归档、到达有效期。 */
    List<TradeTask> findByEnabledTrueAndArchivedFalseAndExpiresAtLessThanEqual(
            java.time.Instant now);
}
