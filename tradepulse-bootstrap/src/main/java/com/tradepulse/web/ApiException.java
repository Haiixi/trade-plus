package com.tradepulse.web;

import org.springframework.http.HttpStatus;

import lombok.Getter;

@Getter
public class ApiException extends RuntimeException {

    private final ErrorCode code;
    private final HttpStatus httpStatus;

    /** 中文消息（可空）：中文模式下前端优先展示；为空时响应体不含 messageZh 字段。 */
    private String messageZh;

    public ApiException(ErrorCode code, HttpStatus httpStatus, String message) {
        super(message);
        this.code = code;
        this.httpStatus = httpStatus;
    }

    /** 链式设置中文消息。 */
    public ApiException withMessageZh(String messageZh) {
        this.messageZh = messageZh;
        return this;
    }
}
