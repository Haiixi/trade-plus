package com.tradepulse.indicator.support;

import java.util.List;
import java.util.Map;

import com.tradepulse.marketdata.indicator.IndicatorParams;

import org.springframework.stereotype.Component;

/**
 * 基础指标目录（系统内置，只读）：指标工作台与选择器的「基础」类型数据源。
 * 参数与 {@link IndicatorParams} 保持一致；type 恒为 BASIC，overlay 由算法性质决定。
 */
@Component
public class BuiltinIndicatorCatalog {

    public record BuiltinIndicator(
            String key,
            String label,
            String type,
            boolean overlay,
            List<Map<String, Object>> params,
            List<Map<String, Object>> series) {}

    public List<BuiltinIndicator> list() {
        return List.of(
                builtin("MA", "MA 均线", true,
                        List.of(param("周期", "5/10/20")),
                        List.of(
                                seriesDef("ma5", "line", "#b46a46"),
                                seriesDef("ma10", "line", "#c88735"),
                                seriesDef("ma20", "line", "#5a4b43"))),
                builtin("EMA", "EMA 指数均线", true,
                        List.of(param("周期", "5/10/20")),
                        List.of(
                                seriesDef("ema5", "line", "#7c5cbf"),
                                seriesDef("ema10", "line", "#2f6fed"),
                                seriesDef("ema20", "line", "#b5496c"))),
                builtin("BOLL", "BOLL 布林带", true,
                        List.of(param("周期/倍数", "20 / 2")),
                        List.of(
                                seriesDef("upper", "line", "#8a7a70"),
                                seriesDef("mid", "line", "#b46a46"),
                                seriesDef("lower", "line", "#8a7a70"))),
                builtin("MACD", "MACD", false,
                        List.of(param("快/慢/信号", "12/26/9")),
                        List.of(
                                seriesDef("dif", "line", "#b46a46"),
                                seriesDef("dea", "line", "#c88735"),
                                seriesDef("hist", "histogram", "#4d8f5a"))),
                builtin("KDJ", "KDJ 随机指标", false,
                        List.of(param("周期/平滑", "9/3/3")),
                        List.of(
                                seriesDef("k", "line", "#b46a46"),
                                seriesDef("d", "line", "#c88735"),
                                seriesDef("j", "line", "#5a4b43"))),
                builtin("RSI", "RSI 相对强弱", false,
                        List.of(param("周期", "14")),
                        List.of(seriesDef("rsi", "line", "#7c5cbf"))));
    }

    private static BuiltinIndicator builtin(
            String key,
            String label,
            boolean overlay,
            List<Map<String, Object>> params,
            List<Map<String, Object>> series) {
        return new BuiltinIndicator(key, label, "BASIC", overlay, params, series);
    }

    private static Map<String, Object> param(String name, String value) {
        return Map.of("name", name, "value", value);
    }

    private static Map<String, Object> seriesDef(String key, String type, String color) {
        return Map.of("key", key, "type", type, "color", color);
    }
}
