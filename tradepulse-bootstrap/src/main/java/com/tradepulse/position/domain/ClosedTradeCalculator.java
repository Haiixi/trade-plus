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
 * <p>口径与原 {@code PaperService.computeStats} 完全一致：按标的维护 FIFO 手数队列，
 * BUY 入队，SELL 依次平掉最早的手数；SELL 数量超过持有量时只计已匹配部分，
 * 未匹配任何手数的 SELL 不产生记录。{@code pnl == 0} 也算一笔平仓记录
 * （在连亏语义里视为打断连亏）。
 *
 * <p>输入必须是按 id 升序的 FILLED 订单（仓储层负责排序）。成交时间取订单
 * {@code updated_at}：Python 执行引擎落库成交时执行
 * {@code UPDATE orders SET status='FILLED' …, updated_at = NOW()}（execution_engine/db.py），
 * 因此它是成交时刻；为空时退回 {@code created_at}。
 */
public final class ClosedTradeCalculator {

    /** 一笔实际平仓：SELL 匹配到的全部手数的汇总结果。 */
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
        Map<String, Deque<BigDecimal[]>> lotsByInstrument = new HashMap<>();
        List<ClosedTrade> trades = new ArrayList<>();
        if (filledOrdersAsc == null) {
            return trades;
        }
        for (Order order : filledOrdersAsc) {
            Deque<BigDecimal[]> lots =
                    lotsByInstrument.computeIfAbsent(order.getInstrumentId(), k -> new ArrayDeque<>());
            if ("BUY".equals(order.getSide())) {
                lots.addLast(new BigDecimal[] {order.getQuantity(), order.getPrice()});
            } else if ("SELL".equals(order.getSide())) {
                BigDecimal remaining = order.getQuantity();
                BigDecimal pnl = BigDecimal.ZERO;
                BigDecimal matchedQty = BigDecimal.ZERO;
                while (remaining.signum() > 0 && !lots.isEmpty()) {
                    BigDecimal[] lot = lots.peekFirst();
                    BigDecimal matched = lot[0].min(remaining);
                    pnl = pnl.add(order.getPrice().subtract(lot[1]).multiply(matched));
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

    /** 成交时间：updated_at（成交落库时刻）；个别历史行为空时退回 created_at。 */
    private static Instant closedAt(Order order) {
        return order.getUpdatedAt() != null ? order.getUpdatedAt() : order.getCreatedAt();
    }
}
