package com.tradepulse.strategy.api;

import org.springframework.http.ResponseEntity;
import org.springframework.security.core.annotation.AuthenticationPrincipal;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RestController;

import com.tradepulse.auth.security.AuthUserPrincipal;
import com.tradepulse.strategy.dto.response.StrategyGroupViews;
import com.tradepulse.strategy.service.StrategyGroupService;

import lombok.RequiredArgsConstructor;

/** B35：多周期策略组可观测 API。 */
@RestController
@RequestMapping("/api/v1/strategy-groups")
@RequiredArgsConstructor
public class StrategyGroupController {

    private final StrategyGroupService strategyGroupService;

    @GetMapping
    public ResponseEntity<StrategyGroupViews.GroupList> list(
            @AuthenticationPrincipal AuthUserPrincipal principal) {
        return ResponseEntity.ok(strategyGroupService.list(principal.getUserId()));
    }
}
