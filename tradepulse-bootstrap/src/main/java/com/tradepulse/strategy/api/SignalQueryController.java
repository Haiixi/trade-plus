package com.tradepulse.strategy.api;

import java.time.Instant;

import org.springframework.http.ResponseEntity;
import org.springframework.security.core.annotation.AuthenticationPrincipal;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RequestParam;
import org.springframework.web.bind.annotation.RestController;

import com.tradepulse.auth.security.AuthUserPrincipal;
import com.tradepulse.strategy.dto.response.UserSignalListResponse;
import com.tradepulse.strategy.service.SignalQueryService;

import lombok.RequiredArgsConstructor;

/**
 * 行情图表信号查询：当前用户自己的策略与策略组合产生的信号（按标的 + 周期 + 时间范围）。
 *
 * <p>与单策略 / 单组合信号接口互补，不返回其他用户与平台内置策略的信号。
 */
@RestController
@RequestMapping("/api/v1/signals")
@RequiredArgsConstructor
public class SignalQueryController {

    private final SignalQueryService signalQueryService;

    @GetMapping
    public ResponseEntity<UserSignalListResponse> list(
            @AuthenticationPrincipal AuthUserPrincipal principal,
            @RequestParam(required = false) String instrumentId,
            @RequestParam(required = false) String interval,
            @RequestParam(required = false) Instant from,
            @RequestParam(required = false) Instant to,
            @RequestParam(required = false) Integer limit) {
        return ResponseEntity.ok(
                signalQueryService.list(principal, instrumentId, interval, from, to, limit));
    }
}
