package com.tradepulse.execution;

/**
 * 统一准入的单项检查结果（R20，AC-5）：code 为稳定原因码，passed=false 时 messageZh 可读。
 */
public record AdmissionCheck(String code, boolean passed, String messageZh) {
}
