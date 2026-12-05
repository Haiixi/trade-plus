package com.tradepulse.strategy.ladder.dto;

/**
 * 人工确认进入 L1 的请求体：必须显式勾选风险声明（{@code acknowledgedRisk = true}），
 * 缺失或不为 true 一律 400（审计要求，与 execution_modes.acknowledged_risk 同语义）。
 */
public record LadderConfirmRequest(Boolean acknowledgedRisk) {

    /** 缺失 / false 一律视为未勾选（记录为基本类型的坑：Jackson 对 `{}` 的 null 装箱会直接抛解析异常）。 */
    public boolean acknowledged() {
        return Boolean.TRUE.equals(acknowledgedRisk);
    }
}
