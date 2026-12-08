package com.tradepulse.position.domain;

import java.util.List;

/**
 * 校验结论：是否允许 + 逐条明细 + 修改建议 + 结构化调整建议。
 *
 * <p>约定（需求 §16.5）：每条未通过的检查要么有一条结构化 {@link Adjustment}、
 * 要么有一条文字建议，二者不重复；每种 kind 的结构化建议至多一条。
 */
public record Verdict(
        boolean allowed,
        List<CheckResult> checks,
        List<String> suggestions,
        List<Adjustment> adjustments) {

    public Verdict {
        adjustments = adjustments == null ? List.of() : adjustments;
    }

    /** 兼容既有调用方：无结构化调整建议的结论。 */
    public Verdict(boolean allowed, List<CheckResult> checks, List<String> suggestions) {
        this(allowed, checks, suggestions, List.of());
    }

    public boolean hasBlockingFailure() {
        return checks.stream().anyMatch(c -> !c.pass() && c.blocking());
    }

    public static Verdict of(List<CheckResult> checks, List<String> suggestions) {
        return of(checks, suggestions, List.of());
    }

    public static Verdict of(
            List<CheckResult> checks, List<String> suggestions, List<Adjustment> adjustments) {
        boolean allowed = checks.stream().noneMatch(c -> !c.pass() && c.blocking());
        return new Verdict(allowed, List.copyOf(checks), List.copyOf(suggestions), List.copyOf(adjustments));
    }
}
