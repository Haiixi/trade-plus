package com.tradepulse.position.domain;

import java.math.BigDecimal;
import java.time.Instant;
import java.util.ArrayDeque;
import java.util.ArrayList;
import java.util.Deque;
import java.util.HashMap;
import java.util.List;
import java.util.Map;

import com.tradepulse.paper.domain.Order;

/**
 * 平仓记录计算器（FIFO 配对，纯函数）：三项限额（连亏）、账户统计等共用的唯一盈亏口径。
 *
 * <p>需求 A12 起改为方向感知：按「标的 + 方向」各自维护 FIFO 手数队列；开仓（显式 OPEN，
 * 或旧订单的买入）入队，平仓（显式 CLOSE，或旧订单的卖出）只与同「标的 + 方向」的手数配对。
 * 多头盈亏 (平仓价 − 手数价) × 数量，空头 (手数价 − 平仓价) × 数量。
 * 旧订单（positionEffect 为空）按买入开多、卖出平多处理，direction 缺省 LONG，
 * 因此存量数据的配对结果与改动前完全一致。
 *
 * <p>平仓数量超过持有量时只计已匹配部分，未匹配任何手数的平仓不产生记录。
 * {@code pnl == 0} 也算一笔平仓记录（在连亏语义里视为打断连亏）。
 *
 * <p>输入必须是按 id 升序的 FILLED 订单（仓储层负责排序）。成交时间取订单
 * {@code updated_at}：Python 执行引擎落库成交时执行
 * {@code UPDATE orders SET status='FILLED' …, updated_at = NOW()}（execution_engine/db.py），
 * 因此它是成交时刻；为空时退回 {@code created_at}。
 */
public final class ClosedTradeCalculator {

    /** 一笔实际平仓：同方向平仓单匹配到的全部手数的汇总结果。 */
    public record ClosedTrade(
            Long orderId,
            String instrumentId,
            Long strategyId,
            String mode,
            BigDecimal quantity,
            BigDecimal notional,
            BigDecimal pnl,
            Instant closedAt) {
    }

    private ClosedTradeCalculator() {
    }

    /** 计算全部平仓记录，按平仓发生顺序（即输入顺序）返回。 */
    public static List<ClosedTrade> calculate(List<Order> filledOrdersAsc) {
        Map<String, Deque<BigDecimal[]>> lotsByKey = new HashMap<>();
        List<ClosedTrade> trades = new ArrayList<>();
        if (filledOrdersAsc == null) {
            return trades;
        }
        for (Order order : filledOrdersAsc) {
            String direction = directionOf(order);
            String positionEffect = positionEffectOf(order, direction);
            String key = order.getInstrumentId() + "|" + direction;
            Deque<BigDecimal[]> lots = lotsByKey.computeIfAbsent(key, k -> new ArrayDeque<>());
            if ("OPEN".equals(positionEffect)) {
                lots.addLast(new BigDecimal[] {order.getQuantity(), order.getPrice()});
            } else if ("CLOSE".equals(positionEffect)) {
                BigDecimal remaining = order.getQuantity();
                BigDecimal pnl = BigDecimal.ZERO;
                BigDecimal matchedQty = BigDecimal.ZERO;
                while (remaining.signum() > 0 && !lots.isEmpty()) {
                    BigDecimal[] lot = lots.peekFirst();
                    BigDecimal matched = lot[0].min(remaining);
                    // 多头 (平仓价 − 手数价)；空头 (手数价 − 平仓价)
                    BigDecimal diff = "LONG".equals(direction)
                            ? order.getPrice().subtract(lot[1])
                            : lot[1].subtract(order.getPrice());
                    pnl = pnl.add(diff.multiply(matched));
                    lot[0] = lot[0].subtract(matched);
                    remaining = remaining.subtract(matched);
                    matchedQty = matchedQty.add(matched);
                    if (lot[0].signum() == 0) {
                        lots.removeFirst();
                    }
                }
                if (matchedQty.signum() > 0) {
                    trades.add(new ClosedTrade(
                            order.getId(),
                            order.getInstrumentId(),
                            order.getStrategyId(),
                            order.getMode(),
                            matchedQty,
                            order.getPrice().multiply(matchedQty),
                            pnl,
                            closedAt(order)));
                }
            }
        }
        return List.copyOf(trades);
    }

    /** 订单方向：direction 列缺省 LONG（旧订单）。 */
    public static String directionOf(Order order) {
        String direction = order.getDirection();
        return direction != null && "SHORT".equalsIgnoreCase(direction.trim()) ? "SHORT" : "LONG";
    }

    /** 开平：显式 positionEffect 优先；旧订单按买入开多、卖出平多推断。 */
    public static String positionEffectOf(Order order, String direction) {
        String effect = order.getPositionEffect();
        if (effect != null && !effect.isBlank()) {
            String normalized = effect.trim().toUpperCase(java.util.Locale.ROOT);
            if ("OPEN".equals(normalized) || "CLOSE".equals(normalized)) {
                return normalized;
            }
        }
        // 旧订单：BUY 是开多 / 买回平空；SELL 是开空 / 平多。方向列缺省 LONG 时即旧口径。
        if ("SHORT".equals(direction)) {
            return "BUY".equals(order.getSide()) ? "CLOSE" : "OPEN";
        }
        return "BUY".equals(order.getSide()) ? "OPEN" : "CLOSE";
    }

    /** 成交时间：updated_at（成交落库时刻）；个别历史行为空时退回 created_at。 */
    private static Instant closedAt(Order order) {
        return order.getUpdatedAt() != null ? order.getUpdatedAt() : order.getCreatedAt();
    }
}
