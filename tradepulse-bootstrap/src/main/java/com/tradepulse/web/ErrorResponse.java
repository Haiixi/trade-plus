package com.tradepulse.web;

import com.fasterxml.jackson.annotation.JsonInclude;

/**
 * 统一错误体。messageZh 为中文消息（可空）：为空时该字段从 JSON 中省略，
 * 序列化结果与仅有 {code, message} 的旧格式逐字节一致。
 */
public record ErrorResponse(
        String code,
        String message,
        @JsonInclude(JsonInclude.Include.NON_NULL) String messageZh) {

    public ErrorResponse(String code, String message) {
        this(code, message, null);
    }
}
