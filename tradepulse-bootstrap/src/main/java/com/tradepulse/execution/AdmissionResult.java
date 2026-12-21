package com.tradepulse.execution;

import java.util.List;

/**
 * 统一准入结果（R20，规格 §4.3）：固定顺序短路，specJson 为内部建单规格快照（不直接对外输出）。
 * riskSnapshot 为 F-23 交易所只读风控基准（仅非平仓风控分支计算成功后填充，失败时可能为 null）。
 */
public record AdmissionResult(
        boolean allowed,
        List<AdmissionCheck> checks,
        AdmissionSnapshot snapshot,
        String specJson,
        RealRiskSnapshot riskSnapshot) {

    /** 首个未通过检查的原因码；全部通过返回 null。 */
    public String firstFailedCode() {
        for (AdmissionCheck check : checks) {
            if (!check.passed()) {
                return check.code();
            }
        }
        return null;
    }

    /** 首个未通过检查；全部通过返回 null。 */
    public AdmissionCheck firstFailedCheck() {
        for (AdmissionCheck check : checks) {
            if (!check.passed()) {
                return check;
            }
        }
        return null;
    }
}
