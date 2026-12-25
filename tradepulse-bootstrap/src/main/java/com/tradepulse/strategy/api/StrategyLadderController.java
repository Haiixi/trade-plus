package com.tradepulse.strategy.api;

import org.springframework.http.ResponseEntity;
import org.springframework.security.core.annotation.AuthenticationPrincipal;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.PathVariable;
import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.RequestBody;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RestController;

import com.tradepulse.auth.security.AuthUserPrincipal;
import com.tradepulse.strategy.ladder.StrategyLadderService;
import com.tradepulse.strategy.ladder.dto.LadderConfirmRequest;
import com.tradepulse.strategy.ladder.dto.StrategyLadderResponse;

import lombok.RequiredArgsConstructor;

/**
 * 策略额度阶梯接口（需求 §6.2）：GET 状态 / POST 人工确认进入 L1。
 * 属主校验在 {@link StrategyLadderService}（非属主 / 平台策略 404）。
 */
@RestController
@RequestMapping("/api/v1/strategies/{publicId}/ladder")
@RequiredArgsConstructor
public class StrategyLadderController {

    private final StrategyLadderService ladderService;

    @GetMapping
    public ResponseEntity<StrategyLadderResponse> ladder(
            @AuthenticationPrincipal AuthUserPrincipal principal,
            @PathVariable String publicId) {
        return ResponseEntity.ok(ladderService.ladder(principal.getUserId(), publicId));
    }

    @PostMapping("/confirm")
    public ResponseEntity<StrategyLadderResponse> confirm(
            @AuthenticationPrincipal AuthUserPrincipal principal,
            @PathVariable String publicId,
            @RequestBody LadderConfirmRequest request) {
        return ResponseEntity.ok(ladderService.confirm(principal.getUserId(), publicId, request));
    }
}
