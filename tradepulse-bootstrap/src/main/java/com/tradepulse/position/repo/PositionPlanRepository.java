package com.tradepulse.position.repo;

import java.time.Instant;
import java.util.Collection;
import java.util.List;
import java.util.Optional;
import java.util.UUID;

import org.springframework.data.domain.PageRequest;
import org.springframework.data.domain.Pageable;
import org.springframework.data.jpa.repository.JpaRepository;

import com.tradepulse.position.domain.PositionPlan;

public interface PositionPlanRepository extends JpaRepository<PositionPlan, Long> {

    Optional<PositionPlan> findByPublicIdAndUserId(UUID publicId, Long userId);

    List<PositionPlan> findByUserIdOrderByCreatedAtDesc(Long userId, Pageable pageable);

    List<PositionPlan> findByUserIdAndStatusOrderByCreatedAtDesc(Long userId, String status, Pageable pageable);

    /** 按交易归属取 EXECUTED 候选计划（V66 D3）：SQL 内先等值过滤 trade_task_id，再按创建时间倒序分页。 */
    List<PositionPlan> findByAccountIdAndInstrumentIdAndStatusAndTradeTaskIdOrderByCreatedAtDesc(
            Long accountId, String instrumentId, String status, Long tradeTaskId, Pageable pageable);

    /** 无交易归属（trade_task_id IS NULL）的 EXECUTED 候选计划：SQL 内先过滤 IS NULL，再倒序分页。 */
    List<PositionPlan> findByAccountIdAndInstrumentIdAndStatusAndTradeTaskIdIsNullOrderByCreatedAtDesc(
            Long accountId, String instrumentId, String status, Pageable pageable);

    /**
     * 风控监控 / 标签对账 / 持仓详情共用的计划候选查询：先在 SQL 内按交易归属过滤（NULL 安全），
     * 再按创建时间倒序取前 50 条；无归属持仓只取同样无归属的计划。
     */
    static List<PositionPlan> findExecutedCandidatesFor(
            PositionPlanRepository repository, Long accountId, String instrumentId, Long tradeTaskId) {
        Pageable pageable = PageRequest.of(0, 50);
        if (tradeTaskId == null) {
            return repository.findByAccountIdAndInstrumentIdAndStatusAndTradeTaskIdIsNullOrderByCreatedAtDesc(
                    accountId, instrumentId, PositionPlan.Status.EXECUTED.name(), pageable);
        }
        return repository.findByAccountIdAndInstrumentIdAndStatusAndTradeTaskIdOrderByCreatedAtDesc(
                accountId, instrumentId, PositionPlan.Status.EXECUTED.name(), tradeTaskId, pageable);
    }

    /** 已过期（expires_at 早于给定时间）的指定状态计划，供过期扫描分批处理。 */
    List<PositionPlan> findByStatusAndExpiresAtBefore(String status, java.time.Instant before, Pageable pageable);

    /** 最近一段时间内落库、id 大于游标的指定状态计划（id 升序），供订单回退核对键集分页。 */
    List<PositionPlan> findByStatusAndCreatedAtAfterAndIdGreaterThanOrderByIdAsc(
            String status, java.time.Instant after, Long idGreaterThan, Pageable pageable);

    /** 同一信号只允许一份计划（V43 partial unique）；轮询器幂等预检用。 */
    boolean existsBySignalId(Long signalId);

    /** 单订阅每日计划数（B23：每日最多 3 条，超限只记影子）。 */
    long countBySubscriptionIdAndCreatedAtBetween(Long subscriptionId, Instant from, Instant to);

    /**
     * R35-2：单订阅每日开仓计划数——排除「反向信号已平旧仓、等待人工确认开新仓」的草稿
     * （reversal_pending_confirmation = TRUE，V73 结构化标记），不按 execution_note 文案判断。
     */
    long countBySubscriptionIdAndCreatedAtBetweenAndReversalPendingConfirmationFalse(
            Long subscriptionId, Instant from, Instant to);

    /** 计划补派发扫描（D6）：未尝试过自动执行、创建晚于给定时间的 DRAFT 计划，不区分来源。 */
    List<PositionPlan> findByStatusAndAutoAttemptedAtIsNullAndCreatedAtAfterOrderByIdAsc(
            String status, java.time.Instant after, Pageable pageable);

    /** 信号计划 DRAFT TTL 扫描：创建早于给定时间的 SIGNAL DRAFT 计划。 */
    List<PositionPlan> findByOriginAndStatusAndCreatedAtBefore(
            String origin, String status, java.time.Instant before, Pageable pageable);

    @org.springframework.data.jpa.repository.Query(value = "select count(*) from position_plans where allocation_id = :allocationId and status in ('DRAFT', 'APPROVED')", nativeQuery = true)
    long countActiveByAllocation(@org.springframework.data.repository.query.Param("allocationId") Long allocationId);

    // —— 交易管理归因（V51）：计划按 trade_task_id 归到交易 ——

    /** 交易明细 · 计划页签：时间倒序分页。 */
    org.springframework.data.domain.Page<PositionPlan> findByTradeTaskId(
            Long tradeTaskId, org.springframework.data.domain.Pageable pageable);

    /** 运行诊断：最近一份计划。 */
    Optional<PositionPlan> findFirstByTradeTaskIdOrderByCreatedAtDescIdDesc(Long tradeTaskId);

    /** 交易明细「订单」页签：按订单 publicId 批量取计划，用于关联信号。 */
    List<PositionPlan> findByOrderPublicIdIn(Collection<UUID> orderPublicIds);

    /** 删除交易前的运行记录守卫（计划按订阅 / 交易归因都算）。 */
    boolean existsBySubscriptionId(Long subscriptionId);

    /** 删除交易前的运行记录守卫。 */
    boolean existsByTradeTaskId(Long tradeTaskId);
}
