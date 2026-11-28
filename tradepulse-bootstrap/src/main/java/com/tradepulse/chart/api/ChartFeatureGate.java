package com.tradepulse.chart.api;

import org.springframework.beans.factory.annotation.Value;
import org.springframework.stereotype.Component;

/**
 * 图表研究的部署级开关（AC-11 回退演练用）。
 *
 * <p>取值：
 * <ul>
 *   <li>{@code off} —— 整体图表入口关闭：`/api/v1/chart-studies/**` 全部返回
 *       {@code 503 FEATURE_DISABLED}（不可重试），页面退回「只有蜡烛 + v1 指标」；</li>
 *   <li>{@code confirmed}（默认）—— 只提供收盘 bar；</li>
 *   <li>{@code preview} —— 额外允许盘中预览（AC-10 的 HTTP 通道接入后生效）。</li>
 * </ul>
 *
 * <p>回退是部署级而不是请求级：开关一变，所有环境里的同一入口一致回退，
 * 回退耗时就是下一次请求的耗时（没有缓存需要失效）。
 */
@Component
public class ChartFeatureGate {

    public enum Mode {
        OFF,
        CONFIRMED,
        PREVIEW
    }

    private final Mode mode;

    public ChartFeatureGate(@Value("${tradepulse.chart-studies.mode:confirmed}") String rawMode) {
        this.mode = parse(rawMode);
    }

    static Mode parse(String rawMode) {
        if (rawMode == null || rawMode.isBlank()) {
            return Mode.CONFIRMED;
        }
        String normalized = rawMode.trim().toUpperCase(java.util.Locale.ROOT);
        for (Mode candidate : Mode.values()) {
            if (candidate.name().equals(normalized)) {
                return candidate;
            }
        }
        throw new IllegalArgumentException(
                "tradepulse.chart-studies.mode must be one of off|confirmed|preview, got " + rawMode);
    }

    public Mode mode() {
        return mode;
    }

    public boolean enabled() {
        return mode != Mode.OFF;
    }

    public boolean previewEnabled() {
        return mode == Mode.PREVIEW;
    }
}
