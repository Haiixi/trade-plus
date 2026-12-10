package com.tradepulse.account.dto.request;

/**
 * 冻结账户请求（需求 §4.3）：cancelOpenOrders 缺省 true——撤销该账户全部 NEW 模拟挂单，
 * 实盘挂单不动（计入 liveOpenOrders，界面提示去交易所手动撤销）。
 */
public record FreezeAccountRequest(String reason, Boolean cancelOpenOrders) {}
