package com.tradepulse.protection.service;

import java.util.List;
import java.util.Map;

import com.tradepulse.execution.RealExecutionPreflightService;
import com.tradepulse.paper.domain.Position;
import com.tradepulse.web.ApiException;

/**
 * 保护兜底平仓的门外预检快照（R28）：锁前完成交易所只读 HTTP 录制，锁内只回放。
 * {@code failure} 非空表示门外预检阶段已失败（锁内仍按当前状态决定是否落失败记录）。
 */
public record ClosePreflightPrep(
        List<Position> snapshot,
        Map<Long, RealExecutionPreflightService.RealExecutionPreflight> preflights,
        ApiException failure) {

    public static ClosePreflightPrep failed(List<Position> snapshot, ApiException failure) {
        return new ClosePreflightPrep(snapshot, Map.of(), failure);
    }
}
