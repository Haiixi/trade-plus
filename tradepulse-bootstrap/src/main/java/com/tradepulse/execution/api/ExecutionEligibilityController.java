package com.tradepulse.execution.api;

import org.springframework.http.HttpStatus;
import org.springframework.http.ResponseEntity;
import org.springframework.security.core.annotation.AuthenticationPrincipal;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.RequestParam;
import org.springframework.web.bind.annotation.RestController;

import com.tradepulse.auth.security.AuthUserPrincipal;
import com.tradepulse.web.ApiException;
import com.tradepulse.web.ErrorCode;

import lombok.RequiredArgsConstructor;

/**
 * 真实执行资格接口（R20，规格 §4.5）：参数二选一——tradeTaskPublicId，
 * 或 accountPublicId + instrumentId（+ 可选 connectionPublicId）。
 */
@RestController
@RequiredArgsConstructor
public class ExecutionEligibilityController {

    private final ExecutionEligibilityService eligibilityService;

    @GetMapping("/api/v1/execution/eligibility")
    public ResponseEntity<ExecutionEligibilityResponse> eligibility(
            @AuthenticationPrincipal AuthUserPrincipal principal,
            @RequestParam(required = false) String tradeTaskPublicId,
            @RequestParam(required = false) String accountPublicId,
            @RequestParam(required = false) String instrumentId,
            @RequestParam(required = false) String connectionPublicId) {
        boolean hasTask = tradeTaskPublicId != null && !tradeTaskPublicId.isBlank();
        boolean hasAccount = accountPublicId != null && !accountPublicId.isBlank();
        boolean hasInstrument = instrumentId != null && !instrumentId.isBlank();
        if (hasTask) {
            if (hasAccount || hasInstrument) {
                throw validation("tradeTaskPublicId 与 accountPublicId/instrumentId 只能二选一");
            }
            return ResponseEntity.ok(
                    eligibilityService.forTask(principal.getUserId(), tradeTaskPublicId));
        }
        if (!hasAccount || !hasInstrument) {
            throw validation("必须提供 tradeTaskPublicId，或同时提供 accountPublicId 与 instrumentId");
        }
        return ResponseEntity.ok(eligibilityService.forAccount(
                principal.getUserId(), accountPublicId, instrumentId, connectionPublicId));
    }

    private static ApiException validation(String messageZh) {
        return new ApiException(ErrorCode.VALIDATION_ERROR, HttpStatus.BAD_REQUEST, messageZh)
                .withMessageZh(messageZh);
    }
}
