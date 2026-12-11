package com.tradepulse.paper.dto.request;

/**
 * 平仓请求（需求 §16.6）：字段都可省略——
 * {@code quantity} 缺省为全部持仓；{@code price} 缺省为现价（现价也取不到则 400）；
 * {@code direction} 缺省 LONG；{@code allocationPublicId} 缺省不限资金桶（需求 A12）。
 */
public record ClosePositionRequest(
        String price,
        String quantity,
        String direction,
        String allocationPublicId) {

    /** 兼容构造：旧调用方（未带方向与资金桶）。 */
    public ClosePositionRequest(String price, String quantity) {
        this(price, quantity, null, null);
    }
}
