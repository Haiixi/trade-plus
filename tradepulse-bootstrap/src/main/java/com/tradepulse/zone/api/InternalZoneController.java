package com.tradepulse.zone.api;

import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;

import org.springframework.beans.factory.annotation.Value;
import org.springframework.http.HttpStatus;
import org.springframework.http.ResponseEntity;
import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.RequestBody;
import org.springframework.web.bind.annotation.RequestHeader;
import org.springframework.web.bind.annotation.RestController;

import com.tradepulse.web.ApiException;
import com.tradepulse.web.ErrorCode;
import com.tradepulse.zone.dto.request.ZoneIngestRequest;
import com.tradepulse.zone.dto.response.ZoneIngestResponse;
import com.tradepulse.zone.service.ZoneService;

import lombok.RequiredArgsConstructor;

/**
 * 内部区域落库接口（B10）：Python SMC 计算 → Java 幂等 upsert。
 *
 * <p>路径在 SecurityConfig permitAll，由控制器校验 {@code tradepulse.internal-token}：
 * 未配置 → 404；缺失/不符 → 401（常量时间比较），与内部风控评估接口一致。
 */
@RestController
@RequiredArgsConstructor
public class InternalZoneController {

    public static final String TOKEN_HEADER = "X-Internal-Token";

    private final ZoneService zoneService;

    @Value("${tradepulse.internal-token:}")
    private String internalToken;

    @PostMapping("/internal/v1/zones/ingest")
    public ResponseEntity<ZoneIngestResponse> ingest(
            @RequestHeader(value = TOKEN_HEADER, required = false) String token,
            @RequestBody ZoneIngestRequest request) {
        if (internalToken == null || internalToken.isBlank()) {
            throw new ApiException(ErrorCode.NOT_FOUND, HttpStatus.NOT_FOUND, "内部区域落库未启用");
        }
        if (token == null || token.isBlank() || !MessageDigest.isEqual(
                internalToken.getBytes(StandardCharsets.UTF_8),
                token.getBytes(StandardCharsets.UTF_8))) {
            throw new ApiException(ErrorCode.UNAUTHORIZED, HttpStatus.UNAUTHORIZED, "内部令牌缺失或不匹配");
        }
        return ResponseEntity.ok(zoneService.ingest(request));
    }
}
