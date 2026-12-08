package com.tradepulse.paper.dto.request;

/**
 * 平仓请求（需求 §16.6）：两字段都可省略——
 * {@code quantity} 缺省为全部持仓；{@code price} 缺省为现价（现价也取不到则 400）。
 */
public record ClosePositionRequest(String price, String quantity) {}
