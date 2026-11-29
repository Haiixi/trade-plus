package com.tradepulse.position.domain;

import java.math.BigDecimal;
import java.util.List;

/** 校验结论：是否允许 + 逐条明细 + 修改建议。 */
public record Verdict(boolean allowed, List<CheckResult> checks, List<String> suggestions) {

    public boolean hasBlockingFailure() {
        return checks.stream().anyMatch(c -> !c.pass() && c.blocking());
    }

    public static Verdict of(List<CheckResult> checks, List<String> suggestions) {
        boolean allowed = checks.stream().noneMatch(c -> !c.pass() && c.blocking());
        return new Verdict(allowed, List.copyOf(checks), List.copyOf(suggestions));
    }
}
