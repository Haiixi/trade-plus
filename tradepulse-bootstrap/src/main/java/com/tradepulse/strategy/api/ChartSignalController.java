package com.tradepulse.strategy.api;

import org.springframework.http.ResponseEntity;
import org.springframework.security.core.annotation.AuthenticationPrincipal;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RequestParam;
import org.springframework.web.bind.annotation.RestController;

import com.tradepulse.auth.security.AuthUserPrincipal;
import com.tradepulse.strategy.dto.response.ChartSignalListResponse;
import com.tradepulse.strategy.service.StrategyService;

import lombok.RequiredArgsConstructor;

/**
 * 图表信号 API（B37）。按标的 + 周期跨策略读取当前用户可见（自有 + 平台）的信号，
 * 供 K 线图绘制后端信号箭头；策略详情页仍走 /api/v1/strategies/{publicId}/signals。
 */
@RestController
@RequestMapping("/api/v1/signals")
@RequiredArgsConstructor
public class ChartSignalController {

    private final StrategyService strategyService;

    @GetMapping
    public ResponseEntity<ChartSignalListResponse> list(
            @AuthenticationPrincipal AuthUserPrincipal principal,
            @RequestParam String instrumentId,
            @RequestParam String interval,
            @RequestParam(required = false) Integer limit) {
        return ResponseEntity.ok(
                strategyService.listChartSignals(principal, instrumentId, interval, limit));
    }
}
