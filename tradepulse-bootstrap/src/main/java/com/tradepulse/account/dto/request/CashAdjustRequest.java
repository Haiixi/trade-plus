package com.tradepulse.account.dto.request;

/**
 * 金额调整请求（需求 §4.4）：type = DEPOSIT 入金 / WITHDRAW 出金 / RESET 重置。
 * 实盘账户只允许 RESET。
 */
public record CashAdjustRequest(String type, String amount, String note) {}
