package com.tradepulse.protection.api;

import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;

import org.springframework.beans.factory.annotation.Value;
import org.springframework.http.HttpStatus;
import org.springframework.http.ResponseEntity;
import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.RequestBody;
import org.springframework.web.bind.annotation.RequestHeader;
import org.springframework.web.bind.annotation.RestController;

import com.tradepulse.protection.dto.InternalProtectionActionRequest;
import com.tradepulse.protection.dto.InternalProtectionActionResponse;
import com.tradepulse.protection.service.PositionProtectionService;
import com.tradepulse.web.ApiException;
import com.tradepulse.web.ErrorCode;

import lombok.RequiredArgsConstructor;

/**
 * 内部保护动作接口（R28）：供 Python 保护执行器自动兜底调用。
 * 鉴权与 {@code InternalExecutionAdmissionController} 一致：未配置 token 404，缺失/不符 401。
 */
@RestController
@RequiredArgsConstructor
public class InternalProtectionController {

    public static final String TOKEN_HEADER = "X-Internal-Token";

    private final PositionProtectionService protectionService;

    @Value("${tradepulse.internal-token:}")
    private String internalToken;

    @PostMapping("/internal/v1/execution/protections/actions")
    public ResponseEntity<InternalProtectionActionResponse> action(
            @RequestHeader(value = TOKEN_HEADER, required = false) String token,
            @RequestBody(required = false) InternalProtectionActionRequest request) {
        requireInternalToken(token);
        return ResponseEntity.ok(protectionService.actInternal(request));
    }

    private void requireInternalToken(String token) {
        if (internalToken == null || internalToken.isBlank()) {
            throw new ApiException(
                    ErrorCode.NOT_FOUND, HttpStatus.NOT_FOUND, "内部保护接口未启用")
                    .withMessageZh("内部保护接口未启用");
        }
        if (token == null || token.isBlank() || !MessageDigest.isEqual(
                internalToken.getBytes(StandardCharsets.UTF_8),
                token.getBytes(StandardCharsets.UTF_8))) {
            throw new ApiException(
                    ErrorCode.UNAUTHORIZED, HttpStatus.UNAUTHORIZED, "内部令牌缺失或不匹配")
                    .withMessageZh("内部令牌缺失或不匹配");
        }
    }
}
