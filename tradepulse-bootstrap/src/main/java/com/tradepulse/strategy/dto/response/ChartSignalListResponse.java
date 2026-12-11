package com.tradepulse.strategy.dto.response;

import java.util.List;

/** B37：图表信号列表（按 barTime 倒序，前端绘制时自行按时间升序排序）。 */
public record ChartSignalListResponse(List<ChartSignalResponse> items) {
}
