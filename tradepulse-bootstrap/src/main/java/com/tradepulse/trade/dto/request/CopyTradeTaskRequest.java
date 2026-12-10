package com.tradepulse.trade.dto.request;

import java.util.List;

/**
 * 复制交易（T11）：把源交易的账户 / 策略 / 执行方式 / 金额（可覆盖）复制到多个标的。
 * 目标标的与周期不能和源交易完全相同（同一订阅只能有一个交易）。
 */
public record CopyTradeTaskRequest(
        List<String> instrumentIds,
        String interval,
        String amount,
        String namePrefix) {
}
