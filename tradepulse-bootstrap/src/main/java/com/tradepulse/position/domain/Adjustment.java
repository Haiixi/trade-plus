package com.tradepulse.position.domain;

/**
 * 结构化调整建议（需求 §16.5：生成结果不通过时指出卡点并给出可选调整）。
 *
 * <p>{@code kind}：{@code LEVERAGE}（value 为 1–10 的整数字符串，前端直接替换杠杆）/
 * {@code STOP}（value 为止损价格字符串）/ {@code TARGET}（value 为止盈价格字符串）；
 * {@code check} 为产生该建议的检查码。每种 kind 至多一条（前端只取第一条）。
 */
public record Adjustment(String kind, String check, String value) {

    public static final String KIND_LEVERAGE = "LEVERAGE";
    public static final String KIND_STOP = "STOP";
    public static final String KIND_TARGET = "TARGET";
}
