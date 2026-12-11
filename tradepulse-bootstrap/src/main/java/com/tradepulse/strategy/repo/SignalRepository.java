package com.tradepulse.strategy.repo;

import java.util.Collection;
import java.util.List;
import java.util.Optional;

import org.springframework.data.domain.Page;
import org.springframework.data.domain.Pageable;
import org.springframework.data.jpa.repository.JpaRepository;

import com.tradepulse.strategy.domain.Signal;

public interface SignalRepository extends JpaRepository<Signal, Long> {

    List<Signal> findByStrategyIdOrderByBarTimeDesc(Long strategyId, Pageable pageable);

    /** 图表信号（B37）：当前用户可见策略集合内，按标的 + 周期取最近信号。 */
    List<Signal> findByStrategyIdInAndInstrumentIdAndBarIntervalOrderByBarTimeDesc(
            Collection<Long> strategyIds,
            String instrumentId,
            String barInterval,
            Pageable pageable);

    List<Signal> findByBookIdOrderByBarTimeDesc(Long bookId, Pageable pageable);

    List<Signal> findByIdGreaterThanOrderByIdAsc(Long id, Pageable pageable);

    /** id 最大的信号：信号计划轮询游标初始化为当前最大 id（不回放历史）。 */
    Optional<Signal> findFirstByOrderByIdDesc();

    long countByStrategyId(Long strategyId);
    void deleteByStrategyId(Long strategyId);

    // —— 交易管理归因（V51）：信号按订阅归到交易 ——

    /** 交易的最新信号时间。 */
    Optional<Signal> findFirstBySubscriptionIdOrderByCreatedAtDesc(Long subscriptionId);

    /** 删除交易前的运行记录守卫。 */
    boolean existsBySubscriptionId(Long subscriptionId);

    /** 交易明细 · 信号页签：按订阅归因，时间倒序。 */
    Page<Signal> findBySubscriptionId(Long subscriptionId, Pageable pageable);
}
