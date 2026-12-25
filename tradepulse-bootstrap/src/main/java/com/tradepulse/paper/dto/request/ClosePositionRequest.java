package com.tradepulse.paper.dto.request;

/**
 * 平仓请求（需求 §16.6 / V66 D3）：字段都可省略——
 * {@code quantity} 缺省为全部持仓；{@code price} 缺省为现价（现价也取不到则 400）；
 * {@code direction} 缺省 LONG；{@code allocationPublicId} 缺省不限资金桶；
 * {@code positionId} 缺省按方向 + 可选资金桶定位候选，多候选时 409 要求显式指定持仓。
 */
public record ClosePositionRequest(
        String price,
        String quantity,
        String direction,
        String allocationPublicId,
        /** 目标持仓行 id（可空）；同标的同方向多候选（分属不同交易或归属未定）时必须显式指定。 */
        Long positionId) {

    /** 兼容构造：旧调用方（未带方向、资金桶与持仓 id）。 */
    public ClosePositionRequest(String price, String quantity) {
        this(price, quantity, null, null, null);
    }

    /** 兼容构造：带方向与资金桶、未指定持仓 id 的调用方。 */
    public ClosePositionRequest(String price, String quantity, String direction, String allocationPublicId) {
        this(price, quantity, direction, allocationPublicId, null);
    }
}
