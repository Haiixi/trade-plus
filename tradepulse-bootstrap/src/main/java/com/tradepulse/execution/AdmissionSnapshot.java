package com.tradepulse.execution;

/**
 * 订单口径准入通过（或已计算到规格/张数/保证金后失败）时的估算快照（R20，规格 §4.3）。
 * 数值以十进制字符串输出，供内部准入接口交给 Python 执行器。
 */
public record AdmissionSnapshot(
        String instId,
        String ctVal,
        String ctValCcy,
        String lotSz,
        String minSz,
        String tickSz,
        String maxMktSz,
        String maxLmtSz,
        String contracts,
        Integer leverage,
        String refPrice,
        String initialMargin,
        String feeBuffer,
        String safety,
        String required) {
}
