package com.tradepulse.execution;

import com.tradepulse.exchange.domain.Connection;

/**
 * 真实执行路由结果：可用时 connection 非空、code 为空；否则 code 为稳定 ROUTE_* 原因码。
 */
public record RouteOutcome(Connection connection, String code, String messageZh) {

    public boolean ok() {
        return code == null && connection != null;
    }

    public static RouteOutcome ok(Connection connection) {
        return new RouteOutcome(connection, null, null);
    }

    public static RouteOutcome fail(String code, String messageZh) {
        return new RouteOutcome(null, code, messageZh);
    }
}
