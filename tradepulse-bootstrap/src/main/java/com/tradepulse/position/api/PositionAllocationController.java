package com.tradepulse.position.api;

import org.springframework.http.ResponseEntity;
import org.springframework.security.core.annotation.AuthenticationPrincipal;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.PutMapping;
import org.springframework.web.bind.annotation.RequestBody;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RequestParam;
import org.springframework.web.bind.annotation.RestController;

import com.tradepulse.auth.security.AuthUserPrincipal;
import com.tradepulse.position.dto.request.UpdateAllocationRequest;
import com.tradepulse.position.dto.response.AllocationResponse;
import com.tradepulse.position.service.PositionAllocationService;

import jakarta.validation.Valid;
import lombok.RequiredArgsConstructor;

/** 分仓配置与容量（设计 API §2）。 */
@RestController
@RequestMapping("/api/v1/positions")
@RequiredArgsConstructor
public class PositionAllocationController {

    private final PositionAllocationService service;
    private final com.tradepulse.position.service.PyramidService pyramidService;

    /** 当前分仓快照：容量、各层额度与已用、是否锁仓。 */
    @GetMapping("/allocation")
    public ResponseEntity<AllocationResponse> allocation(
            @AuthenticationPrincipal AuthUserPrincipal principal,
            @RequestParam String accountPublicId,
            @RequestParam(required = false) Integer leverage) {
        return ResponseEntity.ok(service.snapshot(principal.getUserId(), accountPublicId, leverage));
    }

    /** 加仓规则检查：浮盈 ≥1R、次数、减半、保本、硬顶。 */
    @PostMapping("/add-on-check")
    public ResponseEntity<com.tradepulse.position.service.PyramidService.Result> addOnCheck(
            @AuthenticationPrincipal AuthUserPrincipal principal,
            @RequestBody com.tradepulse.position.dto.request.PyramidCheckRequest request) {
        return ResponseEntity.ok(pyramidService.check(request));
    }

    /** 分仓账本：逐笔持仓的层级与风险归因。 */
    @GetMapping("/ledger")
    public ResponseEntity<com.tradepulse.position.dto.response.LedgerResponse> ledger(
            @AuthenticationPrincipal AuthUserPrincipal principal,
            @RequestParam String accountPublicId) {
        return ResponseEntity.ok(service.ledger(principal.getUserId(), accountPublicId));
    }

    /** 容量核算（与 allocation 同源，便于前端单独取上限）。 */
    @GetMapping("/capacity")
    public ResponseEntity<AllocationResponse> capacity(
            @AuthenticationPrincipal AuthUserPrincipal principal,
            @RequestParam String accountPublicId,
            @RequestParam(required = false) Integer leverage) {
        return ResponseEntity.ok(service.snapshot(principal.getUserId(), accountPublicId, leverage));
    }

    /** 更新分仓比例/杠杆/风险等级（比例之和 100，底仓 ≥50、卫星 ≤40）。 */
    @PutMapping("/allocation")
    public ResponseEntity<AllocationResponse> update(
            @AuthenticationPrincipal AuthUserPrincipal principal,
            @RequestParam String accountPublicId,
            @Valid @RequestBody UpdateAllocationRequest request) {
        return ResponseEntity.ok(service.update(principal.getUserId(), accountPublicId, request));
    }
}
