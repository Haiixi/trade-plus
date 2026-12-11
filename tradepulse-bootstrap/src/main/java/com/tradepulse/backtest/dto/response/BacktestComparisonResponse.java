package com.tradepulse.backtest.dto.response;

import java.util.List;

/** B42：三组对照回测任务（纯趋势 / 纯 SMC / 趋势+SMC）。 */
public record BacktestComparisonResponse(List<BacktestJobResponse> items) {
}
