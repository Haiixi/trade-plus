package com.tradepulse.indicator.api;

import java.util.List;
import java.util.Map;
import java.util.UUID;

import org.springframework.http.HttpStatus;
import org.springframework.http.ResponseEntity;
import org.springframework.security.core.annotation.AuthenticationPrincipal;
import org.springframework.web.bind.annotation.DeleteMapping;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.PathVariable;
import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.PutMapping;
import org.springframework.web.bind.annotation.RequestBody;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RequestParam;
import org.springframework.web.bind.annotation.RestController;

import com.tradepulse.auth.security.AuthUserPrincipal;
import com.tradepulse.indicator.dto.request.CreateCustomIndicatorRequest;
import com.tradepulse.indicator.dto.request.UpdateCustomIndicatorRequest;
import com.tradepulse.indicator.dto.response.CustomIndicatorResponse;
import com.tradepulse.indicator.dto.response.CustomIndicatorSeriesResponse;
import com.tradepulse.indicator.service.CustomIndicatorService;
import com.tradepulse.indicator.support.BuiltinIndicatorCatalog;
import com.tradepulse.web.ApiException;
import com.tradepulse.web.ErrorCode;

import jakarta.validation.Valid;
import lombok.RequiredArgsConstructor;

@RestController
@RequestMapping("/api/v1/custom-indicators")
@RequiredArgsConstructor
public class CustomIndicatorController {

    private final CustomIndicatorService service;
    private final BuiltinIndicatorCatalog builtinCatalog;

    /** 基础指标目录（只读）：type=BASIC + 主/副图 + 参数与序列描述。 */
    @GetMapping("/builtins")
    public ResponseEntity<List<BuiltinIndicatorCatalog.BuiltinIndicator>> builtins(
            @AuthenticationPrincipal AuthUserPrincipal principal) {
        return ResponseEntity.ok(builtinCatalog.list());
    }

    @PostMapping
    public ResponseEntity<CustomIndicatorResponse> create(
            @AuthenticationPrincipal AuthUserPrincipal principal,
            @Valid @RequestBody CreateCustomIndicatorRequest request) {
        return ResponseEntity.status(HttpStatus.CREATED).body(service.create(principal, request));
    }

    @GetMapping
    public ResponseEntity<List<CustomIndicatorResponse>> list(
            @AuthenticationPrincipal AuthUserPrincipal principal) {
        return ResponseEntity.ok(service.list(principal));
    }

    @GetMapping("/{publicId}")
    public ResponseEntity<CustomIndicatorResponse> get(
            @AuthenticationPrincipal AuthUserPrincipal principal,
            @PathVariable UUID publicId) {
        return ResponseEntity.ok(service.get(principal, publicId));
    }

    @PutMapping("/{publicId}")
    public ResponseEntity<CustomIndicatorResponse> update(
            @AuthenticationPrincipal AuthUserPrincipal principal,
            @PathVariable UUID publicId,
            @Valid @RequestBody UpdateCustomIndicatorRequest request) {
        return ResponseEntity.ok(service.update(principal, publicId, request));
    }

    @DeleteMapping("/{publicId}")
    public ResponseEntity<Void> delete(
            @AuthenticationPrincipal AuthUserPrincipal principal,
            @PathVariable UUID publicId) {
        service.delete(principal, publicId);
        return ResponseEntity.noContent().build();
    }

    /** 编辑器试跑（不落库）。 */
    @PostMapping("/validate")
    public ResponseEntity<Map<String, Object>> validate(
            @AuthenticationPrincipal AuthUserPrincipal principal,
            @RequestBody Map<String, String> body) {
        return ResponseEntity.ok(service.validateOnly(body.get("sourceText")));
    }

    /**
     * 计算序列。除 instrumentId/interval/limit 外，其余 query 参数按 META params schema 装配
     * （缺省用 default，int/float 类型化，min/max 校验）。
     */
    @GetMapping("/{publicId}/series")
    public ResponseEntity<CustomIndicatorSeriesResponse> series(
            @AuthenticationPrincipal AuthUserPrincipal principal,
            @PathVariable UUID publicId,
            @RequestParam Map<String, String> queryParams) {
        String instrumentId = queryParams.get("instrumentId");
        String interval = queryParams.get("interval");
        if (instrumentId == null || instrumentId.isBlank() || interval == null || interval.isBlank()) {
            throw new ApiException(
                    ErrorCode.VALIDATION_ERROR,
                    HttpStatus.BAD_REQUEST,
                    "instrumentId and interval are required");
        }
        Integer limit = null;
        if (queryParams.get("limit") != null && !queryParams.get("limit").isBlank()) {
            try {
                limit = Integer.parseInt(queryParams.get("limit"));
            } catch (NumberFormatException ex) {
                throw new ApiException(
                        ErrorCode.VALIDATION_ERROR, HttpStatus.BAD_REQUEST, "limit must be an int");
            }
        }
        Map<String, String> overrides = new java.util.HashMap<>(queryParams);
        overrides.remove("instrumentId");
        overrides.remove("interval");
        overrides.remove("limit");
        return ResponseEntity.ok(
                service.series(principal, publicId, instrumentId, interval, limit, overrides));
    }
}
