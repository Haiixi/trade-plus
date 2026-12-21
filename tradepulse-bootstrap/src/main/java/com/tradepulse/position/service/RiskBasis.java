package com.tradepulse.position.service;

import java.math.BigDecimal;
import java.util.Map;

import com.tradepulse.position.domain.Layer;

/**
 * 风控评估外部基准（F-23）：真实执行使用交易所权益与交易所暴露，替代本地账户估值与
 * 静态资金桶金额。PAPER / DIRECT / SIGNAL 评估仍传入 {@code null}，保持既有语义。
 */
public record RiskBasis(
        BigDecimal equity,
        Map<Layer, BigDecimal> usedByLayer,
        Map<String, BigDecimal> usedByInstrument) {
}
