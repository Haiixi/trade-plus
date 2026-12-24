package com.tradepulse.position.api;

import java.util.List;
import java.util.Map;

import org.springframework.http.ResponseEntity;
import org.springframework.security.core.annotation.AuthenticationPrincipal;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.PutMapping;
import org.springframework.web.bind.annotation.RequestBody;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RequestParam;
import org.springframework.web.bind.annotation.RestController;

import com.tradepulse.auth.security.AuthUserPrincipal;
import com.tradepulse.paper.domain.Account;
import com.tradepulse.position.domain.ExecutionMode;
import com.tradepulse.position.service.ExecutionModeService;

import lombok.RequiredArgsConstructor;

/** 执行模式：MANUAL / AUTO / AUTO_LIMITED（设计 API §7）。 */
@RestController
@RequestMapping("/api/v1/execution-modes")
@RequiredArgsConstructor
public class ExecutionModeController {

    private final ExecutionModeService service;

    /** 解析当前生效模式（账户 > 策略 > 标的 > 默认 MANUAL）。 */
    @GetMapping
    public ResponseEntity<Map<String, Object>> resolve(
            @AuthenticationPrincipal AuthUserPrincipal principal,
            @RequestParam String accountPublicId,
            @RequestParam(required = false) String instrumentId,
            @RequestParam(required = false) Long strategyId) {
        Account account = service.requireAccount(principal.getUserId(), accountPublicId);
        ExecutionMode mode = service.resolve(account.getId(), strategyId, instrumentId);
        return ResponseEntity.ok(view(account, mode));
    }

    @GetMapping("/list")
    public ResponseEntity<List<Map<String, Object>>> list(
            @AuthenticationPrincipal AuthUserPrincipal principal,
            @RequestParam String accountPublicId) {
        Account account = service.requireAccount(principal.getUserId(), accountPublicId);
        return ResponseEntity.ok(service.list(account).stream()
                .map(mode -> view(account, mode))
                .toList());
    }

    /** 切换模式：AUTO/AUTO_LIMITED 必须带 acknowledgedRisk=true。 */
    @PutMapping
    public ResponseEntity<Map<String, Object>> upsert(
            @AuthenticationPrincipal AuthUserPrincipal principal,
            @RequestBody Map<String, Object> body) {
        Account account = service.requireAccount(
                principal.getUserId(), String.valueOf(body.get("accountPublicId")));
        Long strategyId = body.get("strategyId") == null
                ? null
                : Long.valueOf(String.valueOf(body.get("strategyId")));
        String instrumentId = body.get("instrumentId") == null
                ? null
                : String.valueOf(body.get("instrumentId"));
        Integer maxAutoOrders = body.get("maxAutoOrdersPerDay") == null
                ? null
                : Integer.valueOf(String.valueOf(body.get("maxAutoOrdersPerDay")));
        Boolean ack = body.get("acknowledgedRisk") == null
                ? null
                : Boolean.valueOf(String.valueOf(body.get("acknowledgedRisk")));
        // R36-3 / F-105：区分「未提供」（key 缺省，保持旧值）与「显式 null/空串」（清空旧值）。
        Object rawMaxNotional = body.get("maxNotionalPerOrder");
        boolean maxNotionalProvidedBlank = body.containsKey("maxNotionalPerOrder")
                && (rawMaxNotional == null || String.valueOf(rawMaxNotional).isBlank());
        ExecutionMode saved = service.upsert(
                account,
                strategyId,
                instrumentId,
                body.get("mode") == null ? "MANUAL" : String.valueOf(body.get("mode")),
                rawMaxNotional == null ? null : String.valueOf(rawMaxNotional),
                maxNotionalProvidedBlank,
                maxAutoOrders,
                ack);
        return ResponseEntity.ok(view(account, saved));
    }

    private static Map<String, Object> view(Account account, ExecutionMode mode) {
        java.util.LinkedHashMap<String, Object> map = new java.util.LinkedHashMap<>();
        map.put("accountPublicId", account.getPublicId().toString());
        map.put("strategyId", mode.getStrategyId());
        map.put("instrumentId", mode.getInstrumentId());
        map.put("mode", mode.getMode());
        map.put("maxNotionalPerOrder", mode.getMaxNotionalPerOrder());
        map.put("maxAutoOrdersPerDay", mode.getMaxAutoOrdersPerDay());
        map.put("acknowledgedRisk", mode.isAcknowledgedRisk());
        map.put("updatedAt", mode.getUpdatedAt() == null ? null : mode.getUpdatedAt().toString());
        return map;
    }
}
