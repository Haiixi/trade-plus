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
import com.tradepulse.indicator.dto.request.TranspileIndicatorRequest;
import com.tradepulse.indicator.dto.request.UpdateCustomIndicatorRequest;
import com.tradepulse.indicator.dto.response.CustomIndicatorResponse;
import com.tradepulse.indicator.dto.response.CustomIndicatorSeriesResponse;
import com.tradepulse.indicator.service.CustomIndicatorService;
import com.tradepulse.indicator.service.IndicatorRuntimeClient;
import com.tradepulse.indicator.support.BuiltinIndicatorCatalog;
import com.tradepulse.indicator.support.BuiltinIndicatorTemplates;
import com.tradepulse.web.ApiException;
import com.tradepulse.web.ErrorCode;

import jakarta.validation.Valid;
import lombok.RequiredArgsConstructor;

@RestController
@RequestMapping("/api/v1/custom-indicators")
@RequiredArgsConstructor
public class CustomIndicatorController {

    private final CustomIndicatorService service;
    private final IndicatorRuntimeClient runtimeClient;
    private final BuiltinIndicatorCatalog builtinCatalog;

    /** 基础指标目录（只读，全局静态）：type=BASIC + 主/副图 + 参数与序列描述。 */
    @GetMapping("/builtins")
    public ResponseEntity<List<BuiltinIndicatorCatalog.BuiltinIndicator>> builtins() {
        return ResponseEntity.ok(builtinCatalog.list());
    }

    /**
     * 基础指标复制模板：按参数覆盖值渲染参数化 Python 源码（用于「复制为自定义指标」）。
     * query 参数名即模板参数名（如 fast/mid/slow、period/mult），缺省用默认值。
     */
    @GetMapping("/builtins/{key}/template")
    public ResponseEntity<Map<String, Object>> cloneTemplate(
            @PathVariable String key, @RequestParam Map<String, String> queryParams) {
        if (!BuiltinIndicatorTemplates.supports(key)) {
            throw new ApiException(
                    ErrorCode.VALIDATION_ERROR, HttpStatus.BAD_REQUEST,
                    "unknown builtin key: " + key)
                    .withMessageZh("未知的内置指标 key：" + key);
        }
        Map<String, Double> overrides = new java.util.LinkedHashMap<>();
        for (BuiltinIndicatorTemplates.ParamDef def : BuiltinIndicatorTemplates.paramDefs(key)) {
            String raw = queryParams.get(def.key());
            if (raw == null || raw.isBlank()) {
                continue;
            }
            try {
                double value = Double.parseDouble(raw.trim());
                if (!Double.isFinite(value) || value < def.min() || value > def.max()) {
                    throw new NumberFormatException("out of range");
                }
                if ("int".equals(def.type()) && value != Math.floor(value)) {
                    throw new NumberFormatException("not an integer");
                }
                overrides.put(def.key(), value);
            } catch (NumberFormatException ex) {
                throw new ApiException(
                        ErrorCode.VALIDATION_ERROR,
                        HttpStatus.BAD_REQUEST,
                        "invalid template param " + def.key() + "=" + raw)
                        .withMessageZh("无效的模板参数 " + def.key() + "=" + raw);
            }
        }
        Map<String, Object> response = new java.util.LinkedHashMap<>();
        response.put("key", key);
        response.put("suggestedName", key + " 副本");
        response.put("sourceText", BuiltinIndicatorTemplates.render(key, overrides));
        return ResponseEntity.ok(response);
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

    /**
     * 方言指标源码 → 自定义指标 Python 源码（不落库；预览后走 create 保存）。
     */
    @PostMapping("/transpile")
    public ResponseEntity<Map<String, Object>> transpile(
            @AuthenticationPrincipal AuthUserPrincipal principal,
            @Valid @RequestBody TranspileIndicatorRequest request) {
        String dialect = request.dialect() == null ? "AUTO" : request.dialect();
        if (!dialect.equals("AUTO") && !dialect.equals("PINE_V5")) {
            throw new ApiException(
                    ErrorCode.VALIDATION_ERROR,
                    HttpStatus.BAD_REQUEST,
                    "unsupported dialect: " + dialect + " (supported: PINE_V5, AUTO)")
                    .withMessageZh("不支持的 dialect：" + dialect + "（支持：PINE_V5、AUTO）");
        }
        IndicatorRuntimeClient.TranspileOutcome outcome =
                runtimeClient.transpile(dialect, request.sourceText());
        Map<String, Object> response = new java.util.LinkedHashMap<>();
        response.put("status", outcome.ok() ? "OK" : "FAILED");
        response.put("error", outcome.error());
        if (outcome.ok()) {
            response.put("sourceText", outcome.sourceText());
            response.put("warnings", outcome.warnings());
        }
        return ResponseEntity.ok(response);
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
                    "instrumentId and interval are required")
                    .withMessageZh("必须提供 instrumentId 与 interval");
        }
        Integer limit = null;
        if (queryParams.get("limit") != null && !queryParams.get("limit").isBlank()) {
            try {
                limit = Integer.parseInt(queryParams.get("limit"));
            } catch (NumberFormatException ex) {
                throw new ApiException(
                        ErrorCode.VALIDATION_ERROR, HttpStatus.BAD_REQUEST, "limit must be an int")
                        .withMessageZh("limit 必须是整数");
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
