package com.tradepulse.position.domain;

import java.math.BigDecimal;

/**
 * 影子订单结算纯函数（需求 §15.3 Q7）：给定一根 K 线如何推进影子订单状态。
 * 与数据库 / 时钟无关，便于单测（用例见 ShadowOrderTest）。
 *
 * <p>口径：
 * <ul>
 *   <li>多头：K 线 low 触及止损价 → 按止损价收盘（STOP）；high 触及止盈价 → 按止盈价收盘（TARGET）；
 *   同一根 K 线两者都触发时<b>保守按止损</b>；空头镜像；</li>
 *   <li>持有到 {@code maxBars} 根仍未触发止损 / 止盈 → 按当根收盘价结算（MAX_HOLDING）；</li>
 *   <li>pnl = (close − entry) × quantity × 方向符号（quantity 未知时为空）；
 *   returnPct = (close − entry) / entry × 100 × 方向符号。</li>
 * </ul>
 */
public final class ShadowSettlement {

    private ShadowSettlement() {
    }

    /** 结算用的一根 K 线（只取高低收）。 */
    public record Bar(BigDecimal high, BigDecimal low, BigDecimal close) {
    }

    /** 一根 K 线推进后的状态；null = 继续持有。 */
    public record Outcome(
            String closeReason,
            BigDecimal closePrice,
            BigDecimal pnl,
            BigDecimal returnPct,
            int barsHeld) {
    }

    /**
     * @param side           方向（LONG / SHORT）
     * @param entry          入场价
     * @param stop           止损价（可空）
     * @param target         止盈价（可空）
     * @param quantity       数量（可空 → pnl 为空）
     * @param barsHeldBefore 本根之前的已持有 K 线数（从 0 计）
     * @param maxBars        最大持有 K 线数（>0 才启用到期结算）
     */
    public static Outcome applyBar(
            Side side,
            BigDecimal entry,
            BigDecimal stop,
            BigDecimal target,
            BigDecimal quantity,
            int barsHeldBefore,
            int maxBars,
            Bar bar) {
        int sign = side.sign();
        int barsHeld = barsHeldBefore + 1;
        BigDecimal closePrice;
        String reason;
        if (stop != null && stopHit(side, bar, stop)) {
            // 同一根 K 线止损与止盈都触发时保守按止损
            reason = ShadowOrder.CloseReason.STOP.name();
            closePrice = stop;
        } else if (target != null && targetHit(side, bar, target)) {
            reason = ShadowOrder.CloseReason.TARGET.name();
            closePrice = target;
        } else if (maxBars > 0 && barsHeld >= maxBars) {
            reason = ShadowOrder.CloseReason.MAX_HOLDING.name();
            closePrice = bar.close();
        } else {
            return null;
        }
        BigDecimal diff = closePrice.subtract(entry).multiply(BigDecimal.valueOf(sign));
        BigDecimal pnl = quantity == null ? null : diff.multiply(quantity);
        BigDecimal returnPct = diff
                .divide(entry, 8, java.math.RoundingMode.HALF_UP)
                .multiply(Decimals.HUNDRED);
        return new Outcome(reason, closePrice, pnl, returnPct, barsHeld);
    }

    private static boolean stopHit(Side side, Bar bar, BigDecimal stop) {
        return side == Side.LONG
                ? bar.low().compareTo(stop) <= 0
                : bar.high().compareTo(stop) >= 0;
    }

    private static boolean targetHit(Side side, Bar bar, BigDecimal target) {
        return side == Side.LONG
                ? bar.high().compareTo(target) >= 0
                : bar.low().compareTo(target) <= 0;
    }
}
