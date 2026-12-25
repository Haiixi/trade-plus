package com.tradepulse.position.domain;

/** 一次完整计算的结果：输入、止损推导、仓位结果、校验结论。 */
public record Calculation(SizingInput input, ResolvedStop stop, SizingResult result, Verdict verdict) {
}
