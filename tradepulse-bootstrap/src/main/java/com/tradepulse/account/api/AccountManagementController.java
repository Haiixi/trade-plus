package com.tradepulse.account.api;

import java.util.Map;

import org.springframework.http.HttpStatus;
import org.springframework.http.ResponseEntity;
import org.springframework.security.core.annotation.AuthenticationPrincipal;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.PatchMapping;
import org.springframework.web.bind.annotation.PathVariable;
import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.PutMapping;
import org.springframework.web.bind.annotation.RequestBody;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RequestParam;
import org.springframework.web.bind.annotation.RestController;

import com.tradepulse.account.dto.request.AuthorizationUpdateRequest;
import com.tradepulse.account.dto.request.CashAdjustRequest;
import com.tradepulse.account.dto.request.CreateManagedAccountRequest;
import com.tradepulse.account.dto.request.FreezeAccountRequest;
import com.tradepulse.account.dto.request.UpdateAccountMetaCommand;
import com.tradepulse.account.dto.response.AccountOptionsResponse;
import com.tradepulse.account.dto.response.AccountView;
import com.tradepulse.account.dto.response.CashLedgerPageResponse;
import com.tradepulse.account.dto.response.FreezeAccountResponse;
import com.tradepulse.account.service.AccountManagementService;
import com.tradepulse.auth.security.AuthUserPrincipal;

import lombok.RequiredArgsConstructor;

/**
 * 账户管理接口（需求 §4，新包 /api/v1/accounts）：三类账户 × 两种模式的创建与查询、
 * 名称备注、冻结解冻、入金出金重置与资金流水、交易所授权录入与校验。
 *
 * <p>旧的 /api/v1/paper/accounts 行为不变；本组接口与它共存。
 */
@RestController
@RequestMapping("/api/v1/accounts")
@RequiredArgsConstructor
public class AccountManagementController {

    private final AccountManagementService accountManagementService;

    /** 新建账户表单选项：交易所列表（动态出字段）、平台出口 IP、默认虚拟资金。 */
    @GetMapping("/options")
    public ResponseEntity<AccountOptionsResponse> options() {
        return ResponseEntity.ok(accountManagementService.options());
    }

    @PostMapping
    public ResponseEntity<AccountView> create(
            @AuthenticationPrincipal AuthUserPrincipal principal,
            @RequestBody CreateManagedAccountRequest request) {
        return ResponseEntity.status(HttpStatus.CREATED)
                .body(accountManagementService.create(principal, request));
    }

    @GetMapping("/{publicId}")
    public ResponseEntity<AccountView> get(
            @AuthenticationPrincipal AuthUserPrincipal principal,
            @PathVariable String publicId) {
        return ResponseEntity.ok(accountManagementService.get(principal, publicId));
    }

    /**
     * 改名称 / 备注 / 手续费率。请求体 {@code {name?, notes?, feeRate?}}：至少一项；
     * notes 与 feeRate 显式传 null 清空（feeRate 也允许空串清空）。
     * 用 Map 接收以区分「字段未出现」与「显式 null」。
     */
    @PatchMapping("/{publicId}")
    public ResponseEntity<AccountView> patch(
            @AuthenticationPrincipal AuthUserPrincipal principal,
            @PathVariable String publicId,
            @RequestBody Map<String, Object> body) {
        String name = body.get("name") instanceof String s ? s : null;
        String notes = body.get("notes") instanceof String s ? s : null;
        Object rawFeeRate = body.get("feeRate");
        // 字符串按原样校验；数字等其它类型转成文本后再走十进制校验（非法类型会得到 400）
        String feeRate = rawFeeRate == null
                ? null
                : rawFeeRate instanceof String s ? s : String.valueOf(rawFeeRate);
        UpdateAccountMetaCommand command = new UpdateAccountMetaCommand(
                name,
                body.containsKey("name"),
                notes,
                body.containsKey("notes"),
                feeRate,
                body.containsKey("feeRate"));
        return ResponseEntity.ok(accountManagementService.patch(principal, publicId, command));
    }

    /** 冻结：默认撤销 NEW 模拟挂单；实盘挂单不动，界面提示去交易所手动撤。 */
    @PostMapping("/{publicId}/freeze")
    public ResponseEntity<FreezeAccountResponse> freeze(
            @AuthenticationPrincipal AuthUserPrincipal principal,
            @PathVariable String publicId,
            @RequestBody(required = false) FreezeAccountRequest request) {
        FreezeAccountRequest safe = request == null
                ? new FreezeAccountRequest(null, null)
                : request;
        return ResponseEntity.ok(accountManagementService.freeze(principal, publicId, safe));
    }

    /** 解冻：实盘账户要求授权校验通过。 */
    @PostMapping("/{publicId}/unfreeze")
    public ResponseEntity<AccountView> unfreeze(
            @AuthenticationPrincipal AuthUserPrincipal principal,
            @PathVariable String publicId) {
        return ResponseEntity.ok(accountManagementService.unfreeze(principal, publicId));
    }

    /** 入金 / 出金 / 重置（实盘只允许 RESET）。 */
    @PostMapping("/{publicId}/cash")
    public ResponseEntity<AccountView> cash(
            @AuthenticationPrincipal AuthUserPrincipal principal,
            @PathVariable String publicId,
            @RequestBody CashAdjustRequest request) {
        return ResponseEntity.ok(accountManagementService.cash(principal, publicId, request));
    }

    /** 资金流水（时间倒序）。 */
    @GetMapping("/{publicId}/cash-ledger")
    public ResponseEntity<CashLedgerPageResponse> cashLedger(
            @AuthenticationPrincipal AuthUserPrincipal principal,
            @PathVariable String publicId,
            @RequestParam(name = "page", defaultValue = "0") int page,
            @RequestParam(name = "size", defaultValue = "20") int size) {
        return ResponseEntity.ok(accountManagementService.cashLedger(principal, publicId, page, size));
    }

    /** 录入 / 更新交易所授权（AES-GCM 加密存储，响应永不回显密钥）。 */
    @PutMapping("/{publicId}/authorization")
    public ResponseEntity<AccountView> updateAuthorization(
            @AuthenticationPrincipal AuthUserPrincipal principal,
            @PathVariable String publicId,
            @RequestBody AuthorizationUpdateRequest request) {
        return ResponseEntity.ok(accountManagementService.updateAuthorization(principal, publicId, request));
    }

    /** 校验授权：按交易所适配器连通性校验；深币暂不支持（状态保持待校验）。 */
    @PostMapping("/{publicId}/authorization/verify")
    public ResponseEntity<AccountView> verifyAuthorization(
            @AuthenticationPrincipal AuthUserPrincipal principal,
            @PathVariable String publicId) {
        return ResponseEntity.ok(accountManagementService.verifyAuthorization(principal, publicId));
    }
}
