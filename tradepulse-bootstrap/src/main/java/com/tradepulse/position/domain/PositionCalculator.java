package com.tradepulse.position.domain;

/** 计算入口：止损推导 → 仓位 → 校验。无状态，可被 API 与回测共用。 */
public final class PositionCalculator {

    private PositionCalculator() {
    }

    public static Calculation calculate(SizingInput input) {
        ResolvedStop resolved = ZoneStopResolver.resolve(input);
        SizingResult result = PositionSizer.compute(input, resolved);
        Verdict verdict = PositionChecks.evaluate(input, resolved, result);
        return new Calculation(input, resolved, result, verdict);
    }
}
