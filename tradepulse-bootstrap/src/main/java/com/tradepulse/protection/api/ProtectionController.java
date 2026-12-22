package com.tradepulse.protection.api;

import org.springframework.http.ResponseEntity;
import org.springframework.security.core.annotation.AuthenticationPrincipal;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.PathVariable;
import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.RequestBody;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RestController;

import com.tradepulse.auth.security.AuthUserPrincipal;
import com.tradepulse.protection.dto.ProtectionActionRequest;
import com.tradepulse.protection.dto.ProtectionActionResult;
import com.tradepulse.protection.dto.ProtectionListResponse;
import com.tradepulse.protection.service.PositionProtectionService;

import lombok.RequiredArgsConstructor;

/** 持仓保护读取与人工处置 REST（R28）：归属/鉴权沿用交易接口 requireOwned。 */
@RestController
@RequestMapping("/api/v1/trade-tasks")
@RequiredArgsConstructor
public class ProtectionController {

    private final PositionProtectionService protectionService;

    @GetMapping("/{publicId}/protections")
    public ResponseEntity<ProtectionListResponse> list(
            @AuthenticationPrincipal AuthUserPrincipal principal,
            @PathVariable String publicId) {
        return ResponseEntity.ok(protectionService.list(principal.getUserId(), publicId));
    }

    @PostMapping("/{publicId}/protections/{protectionPublicId}/actions")
    public ResponseEntity<ProtectionActionResult> action(
            @AuthenticationPrincipal AuthUserPrincipal principal,
            @PathVariable String publicId,
            @PathVariable String protectionPublicId,
            @RequestBody(required = false) ProtectionActionRequest request) {
        return ResponseEntity.ok(protectionService.act(
                principal, publicId, protectionPublicId, request));
    }
}
