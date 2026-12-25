package com.tradepulse.chart.dto.request;

/**
 * 编译图表产物请求（schemaVersion=2）。本构建仅支持 language=python；
 * Pine 及其它语言返回 422 COMPILER_UNAVAILABLE 诊断。
 */
public record CompileChartStudyRequest(Integer schemaVersion, String studyKind, String language, String sourceText) {}
