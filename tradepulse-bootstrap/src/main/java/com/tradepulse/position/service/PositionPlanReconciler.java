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
 *   <li>订单回退核对（默认 30 秒）：最近 7 天 EXECUTED 且有订单的计划，订单被拒 / 取消时
 *   写 {@code execution_note} 并回退为 APPROVED（已过期则直接置 EXPIRED）。
 *   按 id 键集分页翻遍全量（正常成交的计划会一直留在结果集，固定首页会漏掉后面批次），
 *   每页订单按 publicId 批量取出；幂等：计划离开 EXECUTED 后不再命中。</li>
 * </ul>
 *
 * <p>{@link #expireImmediately} 供 {@code execute} 在拒绝执行过期计划时把状态落库：
 * 独立事务（REQUIRES_NEW）——外层事务因 409 回滚，EXPIRED 状态必须先行提交。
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
        List<PositionPlan> reverted = new ArrayList<>();
        long lastId = 0;
        while (true) {
            // 键集分页：翻遍最近 7 天的 EXECUTED 计划（状态被改掉的行会离开结果集，不会漏行）
            List<PositionPlan> page = planRepository
                    .findByStatusAndCreatedAtAfterAndIdGreaterThanOrderByIdAsc(
                            PositionPlan.Status.EXECUTED.name(), since, lastId, PageRequest.of(0, BATCH));
            if (page.isEmpty()) {
                break;
            }
            List<UUID> orderPublicIds = page.stream()
                    .map(PositionPlan::getOrderPublicId)
                    .filter(java.util.Objects::nonNull)
                    .toList();
            Map<UUID, Order> orders = orderPublicIds.isEmpty()
                    ? Map.of()
                    : orderRepository.findByPublicIdIn(orderPublicIds).stream()
                            .collect(java.util.stream.Collectors.toMap(Order::getPublicId, order -> order));
            for (PositionPlan plan : page) {
                if (plan.getOrderPublicId() == null) {
                    continue;
                }
                Order order = orders.get(plan.getOrderPublicId());
                if (order != null && isRevertedStatus(order.getStatus())) {
                    revert(plan, order);
                    reverted.add(plan);
                }
            }
            PositionPlan last = page.get(page.size() - 1);
            if (page.size() < BATCH || last.getId() == null) {
                break;
            }
            lastId = last.getId();
        }
        if (!reverted.isEmpty()) {
            planRepository.saveAll(reverted);
            log.info("订单回退核对：{} 个 EXECUTED 计划因订单被拒/取消回退", reverted.size());
        }
    }

    private static boolean isRevertedStatus(String status) {
        return "REJECTED".equalsIgnoreCase(status) || "CANCELLED".equalsIgnoreCase(status);
    }

    private void revert(PositionPlan plan, Order order) {
        String status = order.getStatus();
        String reason = order.getRejectReason() == null || order.getRejectReason().isBlank()
                ? ("CANCELLED".equalsIgnoreCase(status) ? "订单已取消" : "未记录")
                : order.getRejectReason();
        plan.setExecutionNote("订单被拒：" + reason + "；已回退为待执行，需重新预检");
        if (plan.getExpiresAt() != null && plan.getExpiresAt().isBefore(Instant.now())) {
            plan.moveTo(PositionPlan.Status.EXPIRED);
        } else {
            plan.moveTo(PositionPlan.Status.APPROVED);
        }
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
}
