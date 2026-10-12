package com.tradepulse.indicator.dto.request;

import jakarta.validation.constraints.Size;

/** 字段全部可选；sourceText 出现时重新校验并刷新 META 派生列。 */
public record UpdateCustomIndicatorRequest(
        @Size(max = 128) String name,
        @Size(max = 512) String description,
        @Size(max = 262144) String sourceText) {}
