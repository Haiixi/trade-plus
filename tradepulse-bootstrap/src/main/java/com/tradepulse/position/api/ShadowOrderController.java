package com.tradepulse.position.api;

import org.springframework.http.ResponseEntity;
import org.springframework.security.core.annotation.AuthenticationPrincipal;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RequestParam;
import org.springframework.web.bind.annotation.RestController;

import com.tradepulse.auth.security.AuthUserPrincipal;
import com.tradepulse.position.dto.response.ShadowOrderViews;
import com.tradepulse.position.service.ShadowOrderService;

import lombok.RequiredArgsConstructor;

/** 影子订单查询（需求 §15.3 Q7）：未自动执行信号的假设仓位记录与统计；鉴权沿用 /api/v1/** 规则。 */
@RestController
@RequestMapping("/api/v1/shadow-orders")
@RequiredArgsConstructor
public class ShadowOrderController {

    private final ShadowOrderService service;

    @GetMapping
    public ResponseEntity<ShadowOrderViews.ShadowOrderList> list(
            @AuthenticationPrincipal AuthUserPrincipal principal,
            @RequestParam(required = false) String status,
            @RequestParam(defaultValue = "0") int page,
            @RequestParam(defaultValue = "20") int size) {
        return ResponseEntity.ok(service.list(principal.getUserId(), status, page, size));
    }
}
