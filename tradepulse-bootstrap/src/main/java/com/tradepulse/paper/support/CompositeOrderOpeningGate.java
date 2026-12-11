package com.tradepulse.paper.support;

import java.math.BigDecimal;
import java.util.List;

import org.springframework.context.annotation.Primary;
import org.springframework.stereotype.Component;

/**
 * 组合开仓闸门：依次调用全部 {@link OrderOpeningGate} 实现，返回第一个非空拦截原因。
 *
 * <p>{@code PaperService} 按 {@link OrderOpeningGate} 单实例注入，构造器签名不变；
 * 标注 {@code @Primary} 后单实例注入命中本类。Spring 注入集合时会自动排除 Bean 自身，
 * 因此不会递归包含自己。
 */
@Component
@Primary
public class CompositeOrderOpeningGate implements OrderOpeningGate {

    private final List<OrderOpeningGate> gates;

    public CompositeOrderOpeningGate(List<OrderOpeningGate> gates) {
        this.gates = gates;
    }

    @Override
    public String blockReason(
            Long accountId,
            String instrumentId,
            String side,
            BigDecimal quantity,
            String positionEffect,
            String direction) {
        for (OrderOpeningGate gate : gates) {
            String reason = gate.blockReason(
                    accountId, instrumentId, side, quantity, positionEffect, direction);
            if (reason != null) {
                return reason;
            }
        }
        return null;
    }
}
