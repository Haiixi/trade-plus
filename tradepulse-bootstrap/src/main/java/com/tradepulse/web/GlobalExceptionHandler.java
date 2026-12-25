package com.tradepulse.web;

import java.util.Locale;

import jakarta.validation.ConstraintViolation;
import jakarta.validation.MessageInterpolator;
import jakarta.validation.metadata.ConstraintDescriptor;

import org.springframework.http.HttpStatus;
import org.springframework.http.ResponseEntity;
import org.springframework.http.converter.HttpMessageNotReadableException;
import org.springframework.validation.FieldError;
import org.springframework.validation.beanvalidation.LocalValidatorFactoryBean;
import org.springframework.web.bind.MethodArgumentNotValidException;
import org.springframework.web.bind.annotation.ExceptionHandler;
import org.springframework.web.bind.annotation.RestControllerAdvice;
import org.springframework.web.method.annotation.MethodArgumentTypeMismatchException;

@RestControllerAdvice
public class GlobalExceptionHandler {

    private static final String VALIDATION_FAILED_ZH = "请求参数校验失败";

    private final LocalValidatorFactoryBean validatorFactory;

    public GlobalExceptionHandler(LocalValidatorFactoryBean validatorFactory) {
        this.validatorFactory = validatorFactory;
    }

    @ExceptionHandler(ApiException.class)
    public ResponseEntity<ErrorResponse> handleApiException(ApiException ex) {
        return ResponseEntity.status(ex.getHttpStatus())
                .body(new ErrorResponse(ex.getCode().name(), ex.getMessage(), ex.getMessageZh()));
    }

    @ExceptionHandler(HttpMessageNotReadableException.class)
    public ResponseEntity<ErrorResponse> handleUnreadable(HttpMessageNotReadableException ex) {
        return ResponseEntity.status(HttpStatus.BAD_REQUEST)
                .body(new ErrorResponse(
                        ErrorCode.VALIDATION_ERROR.name(),
                        "malformed JSON request body",
                        "请求体不是合法的 JSON"));
    }

    @ExceptionHandler(MethodArgumentTypeMismatchException.class)
    public ResponseEntity<ErrorResponse> handleTypeMismatch(MethodArgumentTypeMismatchException ex) {
        String name = ex.getName();
        return ResponseEntity.status(HttpStatus.BAD_REQUEST)
                .body(new ErrorResponse(
                        ErrorCode.VALIDATION_ERROR.name(),
                        "parameter '" + name + "' has an invalid value",
                        "参数「" + name + "」的取值无效"));
    }

    @ExceptionHandler(MethodArgumentNotValidException.class)
    public ResponseEntity<ErrorResponse> handleValidation(MethodArgumentNotValidException ex) {
        FieldError error = ex.getBindingResult().getFieldErrors().stream().findFirst().orElse(null);
        // 英文 message 保持既有格式与文案不变（既有测试与英文模式依赖它）
        String message = error == null
                ? "Validation failed"
                : error.getField() + " " + error.getDefaultMessage();
        // 中文 message：字段名 + 以简体中文 Locale 插值校验注解默认消息模板
        String messageZh = error == null
                ? VALIDATION_FAILED_ZH
                : "参数「" + error.getField() + "」" + chineseDefaultMessage(error);
        return ResponseEntity.status(HttpStatus.BAD_REQUEST)
                .body(new ErrorResponse(ErrorCode.VALIDATION_ERROR.name(), message, messageZh));
    }

    /** 以简体中文 Locale 插值校验注解的默认消息模板；任何异常回退为 defaultMessage。 */
    private String chineseDefaultMessage(FieldError error) {
        try {
            ConstraintViolation<?> violation = error.unwrap(ConstraintViolation.class);
            MessageInterpolator.Context context = new MessageInterpolator.Context() {
                @Override
                public ConstraintDescriptor<?> getConstraintDescriptor() {
                    return violation.getConstraintDescriptor();
                }

                @Override
                public Object getValidatedValue() {
                    return violation.getInvalidValue();
                }

                @Override
                public <T> T unwrap(Class<T> type) {
                    return type.cast(violation);
                }
            };
            return validatorFactory
                    .getMessageInterpolator()
                    .interpolate(violation.getMessageTemplate(), context, Locale.SIMPLIFIED_CHINESE);
        } catch (RuntimeException e) {
            return error.getDefaultMessage();
        }
    }
}
