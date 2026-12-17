package com.tradepulse.position.service;

import java.time.Instant;
import java.time.temporal.ChronoUnit;
import java.util.ArrayList;
import java.util.List;
import java.util.Map;
import java.util.UUID;

import org.springframework.data.domain.PageRequest;
import org.springframework.scheduling.annotation.Scheduled;
import org.springframework.stereotype.Component;
import org.springframework.transaction.annotation.Propagation;
import org.springframework.transaction.annotation.Transactional;

import com.tradepulse.paper.domain.Order;
import com.tradepulse.paper.repo.OrderRepository;
import com.tradepulse.position.domain.PositionPlan;
import com.tradepulse.position.repo.PositionPlanRepository;

import lombok.RequiredArgsConstructor;
import lombok.extern.slf4j.Slf4j;

/**
 * 计划生命周期对账：
 * <ul>
 *   <li>过期扫描（每 5 分钟）：把 {@code expires_at} 已过期的 APPROVED 计划置为 EXPIRED；</li>
 *   <li>订单回退核对（默认 30 秒）：最近 7 天 EXECUTED 且有订单的计划，订单被拒时
 *   写 {@code execution_note} 并回退为 APPROVED（已过期则直接置 EXPIRED）；订单被撤销时
 *   不再回退，改为终态 REJECTED 并写「订单已撤销：…；计划不再执行，不会补单」（已过期则
 *   EXPIRED）。同时清理存量数据：最近 7 天 APPROVED 计划若仍指向 CANCELLED 订单，按同一
 *   规则置为终态 REJECTED/EXPIRED。两趟都按 id 键集分页翻全量（正常成交的计划会一直留在
 *   结果集，固定首页会漏掉后面批次），每页订单按 publicId 批量取出；幂等：计划离开对应
 *   状态后不再命中（被拒回退为 APPROVED 的计划指向 REJECTED 订单，不会被撤单清理误伤）。</li>
 * </ul>
 *
 * <p>{@link #expireImmediately}、{@link #noteImmediately}、{@link #rejectImmediately}
 * 供 {@code execute} 在拒绝执行时把状态 / 说明落库：独立事务（REQUIRES_NEW）——
 * 外层事务因 409 回滚，状态或说明必须先行提交。
 */
@Component
@RequiredArgsConstructor
@Slf4j
public class PositionPlanReconciler {

    private static final int BATCH = 200;
    private static final int RECENT_DAYS = 7;

    private final PositionPlanRepository planRepository;
    private final OrderRepository orderRepository;

    @Scheduled(fixedDelayString = "${tradepulse.position.plan-expire-scan-millis:300000}")
    @Transactional
    public void expirePlans() {
        List<PositionPlan> plans = planRepository.findByStatusAndExpiresAtBefore(
                PositionPlan.Status.APPROVED.name(), Instant.now(), PageRequest.of(0, BATCH));
        if (plans.isEmpty()) {
            return;
        }
        for (PositionPlan plan : plans) {
            plan.moveTo(PositionPlan.Status.EXPIRED);
        }
        planRepository.saveAll(plans);
        log.info("计划过期扫描：{} 个 APPROVED 计划已置为 EXPIRED", plans.size());
    }

    @Scheduled(fixedDelayString = "${tradepulse.position.plan-order-reconcile-millis:30000}")
    @Transactional
    public void reconcileOrders() {
        Instant since = Instant.now().minus(RECENT_DAYS, ChronoUnit.DAYS);
        List<PositionPlan> changed = new ArrayList<>();
        changed.addAll(reconcileExecutedOrders(since));
        changed.addAll(sweepLegacyApprovedCancelled(since));
        if (!changed.isEmpty()) {
            planRepository.saveAll(changed);
            log.info("订单回退核对：{} 个计划已按订单结果更新（被拒回退待执行 / 撤单终止）", changed.size());
        }
    }

    /** 最近 7 天 EXECUTED 计划：订单 REJECTED 回退 APPROVED（过期 EXPIRED），CANCELLED 终止为 REJECTED。 */
    private List<PositionPlan> reconcileExecutedOrders(Instant since) {
        List<PositionPlan> changed = new ArrayList<>();
        long lastId = 0;
        while (true) {
            // 键集分页：翻遍最近 7 天的 EXECUTED 计划（状态被改掉的行会离开结果集，不会漏行）
            List<PositionPlan> page = planRepository
                    .findByStatusAndCreatedAtAfterAndIdGreaterThanOrderByIdAsc(
                            PositionPlan.Status.EXECUTED.name(), since, lastId, PageRequest.of(0, BATCH));
            if (page.isEmpty()) {
                break;
            }
            Map<UUID, Order> orders = loadOrders(page);
            for (PositionPlan plan : page) {
                if (plan.getOrderPublicId() == null) {
                    continue;
                }
                Order order = orders.get(plan.getOrderPublicId());
                if (order == null || !isRevertedStatus(order.getStatus())) {
                    continue;
                }
                if ("CANCELLED".equalsIgnoreCase(order.getStatus())) {
                    terminateCancelled(plan, order);
                } else {
                    revert(plan, order);
                }
                changed.add(plan);
            }
            PositionPlan last = page.get(page.size() - 1);
            if (page.size() < BATCH || last.getId() == null) {
                break;
            }
            lastId = last.getId();
        }
        return changed;
    }

    /** 存量清理（F-08）：最近 7 天 APPROVED 计划仍指向 CANCELLED 订单的，按撤单终止规则收口。 */
    private List<PositionPlan> sweepLegacyApprovedCancelled(Instant since) {
        List<PositionPlan> changed = new ArrayList<>();
        long lastId = 0;
        while (true) {
            List<PositionPlan> page = planRepository
                    .findByStatusAndCreatedAtAfterAndIdGreaterThanOrderByIdAsc(
                            PositionPlan.Status.APPROVED.name(), since, lastId, PageRequest.of(0, BATCH));
            if (page.isEmpty()) {
                break;
            }
            Map<UUID, Order> orders = loadOrders(page);
            for (PositionPlan plan : page) {
                if (plan.getOrderPublicId() == null) {
                    continue;
                }
                Order order = orders.get(plan.getOrderPublicId());
                if (order != null && "CANCELLED".equalsIgnoreCase(order.getStatus())) {
                    terminateCancelled(plan, order);
                    changed.add(plan);
                }
            }
            PositionPlan last = page.get(page.size() - 1);
            if (page.size() < BATCH || last.getId() == null) {
                break;
            }
            lastId = last.getId();
        }
        return changed;
    }

    private Map<UUID, Order> loadOrders(List<PositionPlan> page) {
        List<UUID> orderPublicIds = page.stream()
                .map(PositionPlan::getOrderPublicId)
                .filter(java.util.Objects::nonNull)
                .toList();
        return orderPublicIds.isEmpty()
                ? Map.of()
                : orderRepository.findByPublicIdIn(orderPublicIds).stream()
                        .collect(java.util.stream.Collectors.toMap(Order::getPublicId, order -> order));
    }

    private static boolean isRevertedStatus(String status) {
        return "REJECTED".equalsIgnoreCase(status) || "CANCELLED".equalsIgnoreCase(status);
    }

    /** 订单被拒：保持既有行为，回退为 APPROVED（已过期则 EXPIRED）。 */
    private void revert(PositionPlan plan, Order order) {
        String reason = order.getRejectReason() == null || order.getRejectReason().isBlank()
                ? "未记录"
                : order.getRejectReason();
        plan.setExecutionNote("订单被拒：" + reason + "；已回退为待执行，需重新预检");
        if (isExpired(plan)) {
            plan.moveTo(PositionPlan.Status.EXPIRED);
        } else {
            plan.moveTo(PositionPlan.Status.APPROVED);
        }
    }

    /** 订单被撤销：终态 REJECTED（已过期则 EXPIRED），不再回退为待执行。 */
    private void terminateCancelled(PositionPlan plan, Order order) {
        String reason = order.getRejectReason() == null || order.getRejectReason().isBlank()
                ? "订单已取消"
                : order.getRejectReason();
        plan.setExecutionNote("订单已撤销：" + reason + "；计划不再执行，不会补单");
        if (isExpired(plan)) {
            plan.moveTo(PositionPlan.Status.EXPIRED);
        } else {
            plan.moveTo(PositionPlan.Status.REJECTED);
        }
    }

    private static boolean isExpired(PositionPlan plan) {
        return plan.getExpiresAt() != null && plan.getExpiresAt().isBefore(Instant.now());
    }

    /**
     * 立即把 APPROVED 计划置为 EXPIRED（独立事务）：execute 拒绝过期计划时调用，
     * 外层事务回滚不影响这次状态落库。
     */
    @Transactional(propagation = Propagation.REQUIRES_NEW)
    public void expireImmediately(Long planId) {
        planRepository.findById(planId).ifPresent(plan -> {
            if (plan.statusEnum() == PositionPlan.Status.APPROVED) {
                plan.moveTo(PositionPlan.Status.EXPIRED);
                planRepository.save(plan);
            }
        });
    }

    /**
     * 立即写 executionNote 并保持状态不变（独立事务）：开仓守卫拦截时调用，
     * 外层事务因 409 回滚，说明必须先行提交。
     */
    @Transactional(propagation = Propagation.REQUIRES_NEW)
    public void noteImmediately(Long planId, String note) {
        if (planId == null) {
            return;
        }
        planRepository.findById(planId).ifPresent(plan -> {
            plan.setExecutionNote(note);
            plan.touch();
            planRepository.save(plan);
        });
    }

    /**
     * 立即把计划置为终态 REJECTED 并写 executionNote（独立事务）：原订单已撤销 / 被拒时
     * 重执不会重复下单，计划不再执行。
     */
    @Transactional(propagation = Propagation.REQUIRES_NEW)
    public void rejectImmediately(Long planId, String note) {
        if (planId == null) {
            return;
        }
        planRepository.findById(planId).ifPresent(plan -> {
            plan.setExecutionNote(note);
            plan.moveTo(PositionPlan.Status.REJECTED);
            planRepository.save(plan);
        });
    }
}
