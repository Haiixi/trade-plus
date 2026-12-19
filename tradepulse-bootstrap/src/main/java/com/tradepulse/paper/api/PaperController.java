package com.tradepulse.paper.api;

import org.springframework.http.HttpStatus;
import org.springframework.http.ResponseEntity;
import org.springframework.security.core.annotation.AuthenticationPrincipal;
import org.springframework.web.bind.annotation.DeleteMapping;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.PatchMapping;
import org.springframework.web.bind.annotation.PathVariable;
import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.PutMapping;
import org.springframework.web.bind.annotation.RequestBody;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RequestParam;
import org.springframework.web.bind.annotation.RestController;

import com.tradepulse.auth.security.AuthUserPrincipal;
import com.tradepulse.paper.dto.request.ClosePositionRequest;
import com.tradepulse.paper.dto.request.CreateAccountRequest;
import com.tradepulse.paper.dto.request.CreateOrderRequest;
import com.tradepulse.paper.dto.request.MarkTestAccountRequest;
import com.tradepulse.paper.dto.request.UpdateAccountRequest;
import com.tradepulse.paper.dto.request.UpdateRiskRuleRequest;
import com.tradepulse.paper.dto.response.AccountDetailResponse;
import com.tradepulse.paper.dto.response.AccountListResponse;
import com.tradepulse.paper.dto.response.AccountStatsResponse;
import com.tradepulse.paper.dto.response.OrderListResponse;
import com.tradepulse.paper.dto.response.OrderResponse;
import com.tradepulse.paper.dto.response.PaperAuditListResponse;
import com.tradepulse.paper.dto.response.RiskRuleResponse;
import com.tradepulse.paper.service.PaperAuditService;
import com.tradepulse.paper.service.PaperPositionService;
import com.tradepulse.paper.service.PaperService;

import jakarta.validation.Valid;
import lombok.RequiredArgsConstructor;

@RestController
@RequestMapping("/api/v1/paper")
@RequiredArgsConstructor
public class PaperController {

    private final PaperService paperService;
    private final PaperPositionService paperPositionService;
    private final PaperAuditService paperAuditService;

    @PostMapping("/accounts")
    public ResponseEntity<AccountDetailResponse> createAccount(
            @AuthenticationPrincipal AuthUserPrincipal principal,
            @Valid @RequestBody CreateAccountRequest request) {
        return ResponseEntity.status(HttpStatus.CREATED)
                .body(paperService.createAccount(principal, request));
    }

    @GetMapping("/accounts")
    public ResponseEntity<AccountListResponse> listAccounts(
            @AuthenticationPrincipal AuthUserPrincipal principal) {
        return ResponseEntity.ok(paperService.listAccounts(principal));
    }

    @GetMapping("/accounts/{publicId}")
    public ResponseEntity<AccountDetailResponse> getAccount(
            @AuthenticationPrincipal AuthUserPrincipal principal, @PathVariable String publicId) {
        return ResponseEntity.ok(paperService.getAccount(principal, publicId));
    }

    @GetMapping("/accounts/{publicId}/stats")
    public ResponseEntity<AccountStatsResponse> getAccountStats(
            @AuthenticationPrincipal AuthUserPrincipal principal, @PathVariable String publicId) {
        return ResponseEntity.ok(paperService.accountStats(principal, publicId));
    }

    @PatchMapping("/accounts/{publicId}")
    public ResponseEntity<AccountDetailResponse> updateAccount(
            @AuthenticationPrincipal AuthUserPrincipal principal,
            @PathVariable String publicId,
            @Valid @RequestBody UpdateAccountRequest request) {
        return ResponseEntity.ok(paperService.updateAccount(principal, publicId, request));
    }

    /** 标记 / 取消测试账户（需求 §16.6）：仅标记本身，清理能力由此解锁。 */
    @PutMapping("/accounts/{publicId}/test-account")
    public ResponseEntity<AccountDetailResponse> markTestAccount(
            @AuthenticationPrincipal AuthUserPrincipal principal,
            @PathVariable String publicId,
            @Valid @RequestBody MarkTestAccountRequest request) {
        return ResponseEntity.ok(paperService.markTestAccount(principal, publicId, request.testAccount()));
    }

    @PutMapping("/accounts/{publicId}/risk")
    public ResponseEntity<RiskRuleResponse> updateRisk(
            @AuthenticationPrincipal AuthUserPrincipal principal,
            @PathVariable String publicId,
            @RequestBody UpdateRiskRuleRequest request) {
        return ResponseEntity.ok(paperService.updateRiskRule(principal, publicId, request));
    }

    /**
     * 删除模拟账户。force=true 时连同持仓删除，仅测试账户（需求 §16.6）；
     * instrumentId 含冒号（如 CN:SPOT:000019.SZ），前端会做 URL 编码。
     */
    @DeleteMapping("/accounts/{publicId}")
    public ResponseEntity<Void> deleteAccount(
            @AuthenticationPrincipal AuthUserPrincipal principal,
            @PathVariable String publicId,
            @RequestParam(name = "force", required = false, defaultValue = "false") boolean force) {
        paperService.deleteAccount(principal, publicId, force);
        return ResponseEntity.noContent().build();
    }

    /** 平仓（需求 §16.6 / A12）：创建一笔平仓订单（多头 SELL、空头 BUY），由执行引擎撮合成交后持仓消失。 */
    @PostMapping("/accounts/{publicId}/positions/{instrumentId}/close")
    public ResponseEntity<OrderResponse> closePosition(
            @AuthenticationPrincipal AuthUserPrincipal principal,
            @PathVariable String publicId,
            @PathVariable String instrumentId,
            @RequestBody(required = false) ClosePositionRequest request) {
        return ResponseEntity.status(HttpStatus.CREATED)
                .body(paperPositionService.closePosition(principal, publicId, instrumentId, request));
    }

    /** 强制删除持仓（仅测试账户，需求 §16.6 / A12）：按方向 + 可选资金桶定位，直接删行、不调整现金、写审计。 */
    @DeleteMapping("/accounts/{publicId}/positions/{instrumentId}")
    public ResponseEntity<Void> forceDeletePosition(
            @AuthenticationPrincipal AuthUserPrincipal principal,
            @PathVariable String publicId,
            @PathVariable String instrumentId,
            @RequestParam(name = "direction", required = false) String direction,
            @RequestParam(name = "allocationPublicId", required = false) String allocationPublicId,
            @RequestParam(name = "positionId", required = false) Long positionId) {
        paperPositionService.forceDeletePosition(
                principal, publicId, instrumentId, direction, allocationPublicId, positionId);
        return ResponseEntity.noContent().build();
    }

    /** 模拟盘清理审计查询（需求 §16.6）：只返回当前用户的，按时间倒序。 */
    @GetMapping("/audits")
    public ResponseEntity<PaperAuditListResponse> listAudits(
            @AuthenticationPrincipal AuthUserPrincipal principal,
            @RequestParam(name = "accountPublicId", required = false) String accountPublicId,
            @RequestParam(name = "page", defaultValue = "0") int page,
            @RequestParam(name = "size", defaultValue = "20") int size) {
        return ResponseEntity.ok(paperAuditService.list(principal, accountPublicId, page, size));
    }

    @PostMapping("/orders")
    public ResponseEntity<OrderResponse> createOrder(
            @AuthenticationPrincipal AuthUserPrincipal principal,
            @Valid @RequestBody CreateOrderRequest request) {
        return ResponseEntity.status(HttpStatus.CREATED)
                .body(paperService.createOrder(principal, request));
    }

    @GetMapping("/orders")
    public ResponseEntity<OrderListResponse> listOrders(
            @AuthenticationPrincipal AuthUserPrincipal principal,
            @RequestParam String accountPublicId) {
        return ResponseEntity.ok(paperService.listOrders(principal, accountPublicId));
    }

    @PostMapping("/orders/{publicId}/cancel")
    public ResponseEntity<OrderResponse> cancelOrder(
            @AuthenticationPrincipal AuthUserPrincipal principal, @PathVariable String publicId) {
        return ResponseEntity.ok(paperService.cancelOrder(principal, publicId));
    }
}
