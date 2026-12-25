package com.tradepulse.position.domain;

import java.math.BigDecimal;
import java.math.MathContext;
import java.math.RoundingMode;

/** 仓位与风控计算的统一精度约定：内部高精度，输出按用途收敛。 */
public final class Decimals {

    public static final MathContext MC = MathContext.DECIMAL64;
    public static final int SCALE_PRICE = 8;
    public static final int SCALE_QTY = 8;
    public static final int SCALE_MONEY = 2;
    public static final int SCALE_PCT = 2;
    public static final int SCALE_MULTIPLE = 4;

    public static final BigDecimal HUNDRED = new BigDecimal("100");

    private Decimals() {
    }

    public static BigDecimal of(String value) {
        return value == null || value.isBlank() ? null : new BigDecimal(value.trim());
    }

    public static BigDecimal of(BigDecimal value, int scale) {
        return value == null ? null : value.setScale(scale, RoundingMode.HALF_UP);
    }

    /** 输出用字符串：去掉尾随 0，但保留至少一位小数，避免 "2" 与 "2.0" 混淆。 */
    public static String text(BigDecimal value, int scale) {
        if (value == null) {
            return null;
        }
        BigDecimal scaled = value.setScale(scale, RoundingMode.HALF_UP).stripTrailingZeros();
        if (scaled.scale() < 1) {
            scaled = scaled.setScale(1, RoundingMode.UNNECESSARY);
        }
        return scaled.toPlainString();
    }

    public static String price(BigDecimal value) {
        return text(value, SCALE_PRICE);
    }

    public static String qty(BigDecimal value) {
        return text(value, SCALE_QTY);
    }

    /**
     * 用户可见句子里的数量：最多 4 位小数（HALF_UP）、去尾零、整数不带「.0」——
     * {@code 54.54545455 → 54.5455}、{@code 0.0 → 0}、{@code 100.0 → 100}、{@code 0.00000001 → 0}。
     * 只用于校验说明句等展示文本；程序消费的数值字段（computed 的 qty / theoreticalQty 等）
     * 保持 {@link #qty} 的格式不变。
     */
    public static String qtyText(BigDecimal value) {
        if (value == null) {
            return null;
        }
        return value.setScale(4, RoundingMode.HALF_UP).stripTrailingZeros().toPlainString();
    }

    public static String money(BigDecimal value) {
        return text(value, SCALE_MONEY);
    }

    public static String pct(BigDecimal value) {
        return text(value, SCALE_PCT);
    }

    public static String multiple(BigDecimal value) {
        return text(value, SCALE_MULTIPLE);
    }
}
