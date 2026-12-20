package com.tradepulse.execution;

import java.math.BigDecimal;

/**
 * 统一准入输入（R20，规格 §4.3）。两种口径：
 * <ul>
 *   <li>订单口径（eligibilityMode=false）：使用订单真实方向/开平/类型/杠杆/数量/限价；</li>
 *   <li>资格/开启口径（eligibilityMode=true）：没有具体订单，杠杆不参与数值比较，
 *       baseQty 为 null 时按合约 minSz×ctVal 的最小可下单量执行，杠杆按 1 估算保证金。</li>
 * </ul>
 */
public record AdmissionRequest(
        Long taskId,
        Long accountId,
        Long strategyId,
        Long ownerUserId,
        Long connectionId,
        String instrumentId,
        Long allocationId,
        String direction,
        String positionEffect,
        String orderType,
        Integer leverage,
        BigDecimal baseQty,
        BigDecimal limitPrice,
        Long orderId,
        boolean eligibilityMode,
        boolean skipTaskChecks,
        boolean skipTaskDisabled,
        boolean skipStrategyAndSubscription) {
}
