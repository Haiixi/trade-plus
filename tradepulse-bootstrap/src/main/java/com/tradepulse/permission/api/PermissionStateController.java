package com.tradepulse.permission.api;

import org.springframework.http.ResponseEntity;
import org.springframework.security.core.annotation.AuthenticationPrincipal;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RequestParam;
import org.springframework.web.bind.annotation.RestController;

import com.tradepulse.auth.security.AuthUserPrincipal;
import com.tradepulse.permission.dto.response.PermissionStateListResponse;
import com.tradepulse.permission.service.PermissionStateService;

import lombok.RequiredArgsConstructor;

/** 权限状态可观测 API（B30）：当前用户可见策略的当前权限与迁移计数。 */
@RestController
@RequestMapping("/api/v1/permission-states")
@RequiredArgsConstructor
public class PermissionStateController {

    private final PermissionStateService permissionStateService;

    @GetMapping
    public ResponseEntity<PermissionStateListResponse> list(
            @AuthenticationPrincipal AuthUserPrincipal principal,
            @RequestParam(required = false) String instrumentId,
            @RequestParam(required = false) String interval) {
        return ResponseEntity.ok(new PermissionStateListResponse(
                permissionStateService.list(principal.getUserId(), instrumentId, interval)));
    }
}
