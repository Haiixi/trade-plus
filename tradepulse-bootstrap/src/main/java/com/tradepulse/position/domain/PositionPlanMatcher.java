package com.tradepulse.position.domain;

import java.util.List;
import java.util.Objects;
import java.util.Optional;

import com.tradepulse.paper.domain.Position;

/**
 * 持仓与计划的匹配（需求 A12）：positions 一行是「账户 × 标的 × 方向 × 资金桶」，
 * 同一账户同一标的多空并存、同向多桶时，最近一条已执行计划不能直接套到每一行。
 *
 * <p>匹配规则：交易归属一致（{@code trade_task_id} 相等，NULL 仅匹配 NULL，D3「仅本交易」）、
 * 方向一致（持仓 direction 或计划 input.side，空白按 LONG），
 * 优先同一资金桶；没有同桶的计划再退回方向一致的最新一条。
 */
public final class PositionPlanMatcher {

    private static final String DIRECTION_LONG = "LONG";
    private static final String DIRECTION_SHORT = "SHORT";

    private PositionPlanMatcher() {
    }

    /** 按持仓挑计划：交易归属一致、方向一致，优先同一资金桶。plans 须已按创建时间倒序；没有合适的返回空。 */
    public static Optional<PositionPlan> latestFor(List<PositionPlan> plans, Position position) {
        if (plans == null || plans.isEmpty() || position == null) {
            return Optional.empty();
        }
        String direction = directionOf(position);
        PositionPlan latestSameDirection = null;
        for (PositionPlan plan : plans) {
            // V66 D3 运行时防御：交易归属必须相等（NULL 仅匹配 NULL），不得跨交易借计划
            if (plan == null || !Objects.equals(plan.getTradeTaskId(), position.getTradeTaskId())) {
                continue;
            }
            String planDirection = planDirectionOf(plan);
            if (planDirection == null || !planDirection.equals(direction)) {
                continue;
            }
            if (Objects.equals(plan.getAllocationId(), position.getAllocationId())) {
                return Optional.of(plan);
            }
            if (latestSameDirection == null) {
                latestSameDirection = plan;
            }
        }
        return Optional.ofNullable(latestSameDirection);
    }

    /** 持仓方向：direction 列为准；空白按 LONG（旧持仓）。 */
    private static String directionOf(Position position) {
        String direction = position.getDirection();
        if (direction == null || direction.isBlank()) {
            return DIRECTION_LONG;
        }
        String normalized = direction.trim().toUpperCase(java.util.Locale.ROOT);
        return DIRECTION_SHORT.equals(normalized) ? DIRECTION_SHORT : DIRECTION_LONG;
    }

    /**
     * 计划 input.side：空白按 LONG（旧计划都是多头）；解析不出来返回 null（跳过该计划）。
     * 用字符串定位取值，与 {@code PositionTagReconciler.periodOf} 同一风格，不引入 JSON 依赖。
     */
    private static String planDirectionOf(PositionPlan plan) {
        String input = plan == null ? null : plan.getInput();
        int idx = input == null ? -1 : input.indexOf("\"side\"");
        if (idx < 0) {
            return DIRECTION_LONG;
        }
        int colon = input.indexOf(':', idx);
        int quoteStart = colon < 0 ? -1 : input.indexOf('"', colon + 1);
        int quoteEnd = quoteStart < 0 ? -1 : input.indexOf('"', quoteStart + 1);
        if (quoteStart < 0 || quoteEnd < 0) {
            return null;
        }
        String side = input.substring(quoteStart + 1, quoteEnd).trim();
        if (side.isEmpty()) {
            return DIRECTION_LONG;
        }
        String normalized = side.toUpperCase(java.util.Locale.ROOT);
        if (DIRECTION_LONG.equals(normalized)) {
            return DIRECTION_LONG;
        }
        return DIRECTION_SHORT.equals(normalized) ? DIRECTION_SHORT : null;
    }
}
