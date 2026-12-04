package com.tradepulse.paper.support;

import java.math.BigDecimal;

/**
 * 下单开仓闸门：账户熔断 / 冷静期时拦截会增加持仓的订单，减仓放行（设计 §6）。
 *
 * <p>实现方只做只读判断，不得产生副作用。
 */
public interface OrderOpeningGate {

    /** 返回拦截原因；null 表示放行。 */
    String blockReason(Long accountId, String instrumentId, String side, BigDecimal quantity);
}
