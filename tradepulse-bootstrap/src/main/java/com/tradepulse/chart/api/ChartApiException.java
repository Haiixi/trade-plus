package com.tradepulse.chart.api;

import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;

import org.springframework.http.HttpStatus;

import lombok.Getter;

/**
 * 图表接口专用异常：沿用 {code, message} 错误体，可携带 instanceId、
 * missingCapabilities、retryable 及编译诊断 diagnostics（diagnostics 存在时
 * 错误体额外带 artifactId=null）。
 */
@Getter
public class ChartApiException extends RuntimeException {

    private final String code;
    private final HttpStatus status;
    private final String instanceId;
    private final List<String> missingCapabilities;
    private final List<Map<String, Object>> diagnostics;
    private final boolean retryable;

    /** 中文消息（可空）：中文模式下前端优先展示。 */
    private String messageZh;

    public ChartApiException(String code, HttpStatus status, String message) {
        this(code, status, message, null, null, false);
    }

    public ChartApiException(String code, HttpStatus status, String message, boolean retryable) {
        this(code, status, message, null, null, retryable);
    }

    public ChartApiException(
            String code,
            HttpStatus status,
            String message,
            String instanceId,
            List<String> missingCapabilities,
            boolean retryable) {
        this(code, status, message, instanceId, missingCapabilities, null, retryable);
    }

    public ChartApiException(
            String code,
            HttpStatus status,
            String message,
            String instanceId,
            List<String> missingCapabilities,
            List<Map<String, Object>> diagnostics,
            boolean retryable) {
        super(message);
        this.code = code;
        this.status = status;
        this.instanceId = instanceId;
        this.missingCapabilities = missingCapabilities;
        this.diagnostics = diagnostics;
        this.retryable = retryable;
    }

    /** 链式设置中文消息。 */
    public ChartApiException withMessageZh(String messageZh) {
        this.messageZh = messageZh;
        return this;
    }

    /** 编译诊断条目：{code, severity, message, line, column}。 */
    public static Map<String, Object> diagnostic(
            String code, String severity, String message, Integer line) {
        Map<String, Object> out = new LinkedHashMap<>();
        out.put("code", code);
        out.put("severity", severity);
        out.put("message", message);
        out.put("line", line);
        out.put("column", null);
        return out;
    }
}
