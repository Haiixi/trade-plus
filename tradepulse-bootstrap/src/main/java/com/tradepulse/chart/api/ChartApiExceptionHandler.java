package com.tradepulse.chart.api;

import java.util.LinkedHashMap;
import java.util.Map;

import org.springframework.http.HttpStatus;
import org.springframework.http.ResponseEntity;
import org.springframework.http.converter.HttpMessageNotReadableException;
import org.springframework.web.bind.annotation.ExceptionHandler;
import org.springframework.web.bind.annotation.RestControllerAdvice;

/**
 * 图表接口错误渲染：{code, message} 基础上按需追加 instanceId / missingCapabilities /
 * diagnostics（附带 artifactId=null）/ retryable。仅作用于 ChartStudyController，
 * 其余控制器继续走 web.GlobalExceptionHandler。
 */
@RestControllerAdvice(assignableTypes = ChartStudyController.class)
public class ChartApiExceptionHandler {

    @ExceptionHandler(ChartApiException.class)
    public ResponseEntity<Map<String, Object>> handleChartApiException(ChartApiException ex) {
        Map<String, Object> body = new LinkedHashMap<>();
        body.put("code", ex.getCode());
        body.put("message", ex.getMessage());
        if (ex.getMessageZh() != null) {
            body.put("messageZh", ex.getMessageZh());
        }
        if (ex.getInstanceId() != null) {
            body.put("instanceId", ex.getInstanceId());
        }
        if (ex.getMissingCapabilities() != null) {
            body.put("missingCapabilities", ex.getMissingCapabilities());
        }
        if (ex.getDiagnostics() != null) {
            body.put("artifactId", null);
            body.put("diagnostics", ex.getDiagnostics());
        }
        body.put("retryable", ex.isRetryable());
        return ResponseEntity.status(ex.getStatus()).body(body);
    }

    @ExceptionHandler(HttpMessageNotReadableException.class)
    public ResponseEntity<Map<String, Object>> handleUnreadable(HttpMessageNotReadableException ex) {
        Map<String, Object> body = new LinkedHashMap<>();
        body.put("code", "VALIDATION_ERROR");
        body.put("message", "malformed JSON request body");
        body.put("messageZh", "请求体不是合法的 JSON");
        body.put("retryable", false);
        return ResponseEntity.status(HttpStatus.BAD_REQUEST).body(body);
    }
}
