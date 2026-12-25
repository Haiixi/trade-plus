package com.tradepulse.indicator.support;

import java.util.List;
import java.util.Map;

import com.tradepulse.marketdata.indicator.IndicatorParams;

import org.springframework.stereotype.Component;

/**
 * 基础指标目录（系统内置，只读）：指标工作台与选择器的「基础」类型数据源。
 *
 * <p>参数文本由 {@link IndicatorParams} 常量派生，防止与计算器实际参数漂移；series key
 * 与各 Calculator 输出一一对应（MaCalculator ma5/10/20、RsiCalculator rsi…）。颜色与前端
 * CandleChart 内置渲染调色互为镜像——改任一处需同步另一处（跨语言无法共享常量）。
 *
 * <p>双语元数据（需求 #8）：{@code labelEn} 与 {@code EditableParam.labels(zh/en)}、
 * {@code step} 供前端渲染双语改参表单，不得与现有 key/type/def/min/max 字段冲突。
 */
@Component
public class BuiltinIndicatorCatalog {

    public static final String TYPE_BASIC = "BASIC";

    public record ParamSpec(String name, String value) {}

    public record SeriesSpec(String key, String type, String color) {}

    /** 复制表单可编辑的数值参数（与模板 paramDefs 一一对应）。 */
    public record EditableParam(
            String key,
            String type,
            double def,
            double min,
            double max,
            double step,
            Map<String, String> labels) {}

    public record BuiltinIndicator(
            String key,
            String label,
            String labelEn,
            String type,
            boolean overlay,
            List<ParamSpec> params,
            List<EditableParam> paramSpecs,
            List<SeriesSpec> series) {}

    private static final List<BuiltinIndicator> CATALOG = List.of(
            builtin("MA", "MA 均线", "MA Moving Averages", true,
                    List.of(new ParamSpec("周期",
                            IndicatorParams.MA_FAST + "/" + IndicatorParams.MA_MID + "/"
                                    + IndicatorParams.MA_SLOW)),
                    List.of(
                            new SeriesSpec("ma5", "line", "#b46a46"),
                            new SeriesSpec("ma10", "line", "#c88735"),
                            new SeriesSpec("ma20", "line", "#5a4b43"))),
            builtin("EMA", "EMA 指数均线", "EMA Exponential Moving Averages", true,
                    List.of(new ParamSpec("周期",
                            IndicatorParams.MA_FAST + "/" + IndicatorParams.MA_MID + "/"
                                    + IndicatorParams.MA_SLOW)),
                    List.of(
                            new SeriesSpec("ema5", "line", "#7c5cbf"),
                            new SeriesSpec("ema10", "line", "#2f6fed"),
                            new SeriesSpec("ema20", "line", "#b5496c"))),
            builtin("BOLL", "BOLL 布林带", "BOLL Bollinger Bands", true,
                    List.of(new ParamSpec("周期/倍数",
                            IndicatorParams.BOLL_PERIOD + " / " + IndicatorParams.BOLL_MULT)),
                    List.of(
                            new SeriesSpec("upper", "line", "#8a7a70"),
                            new SeriesSpec("mid", "line", "#b46a46"),
                            new SeriesSpec("lower", "line", "#8a7a70"))),
            builtin("MACD", "MACD", "MACD Moving Average Convergence Divergence", false,
                    List.of(new ParamSpec("快/慢/信号",
                            IndicatorParams.MACD_FAST + "/" + IndicatorParams.MACD_SLOW + "/"
                                    + IndicatorParams.MACD_SIGNAL)),
                    List.of(
                            new SeriesSpec("dif", "line", "#b46a46"),
                            new SeriesSpec("dea", "line", "#c88735"),
                            new SeriesSpec("hist", "histogram", "#4d8f5a"))),
            builtin("KDJ", "KDJ 随机指标", "KDJ Stochastic Oscillator", false,
                    List.of(new ParamSpec("周期/平滑",
                            IndicatorParams.KDJ_PERIOD + "/" + IndicatorParams.KDJ_SIGNAL + "/"
                                    + IndicatorParams.KDJ_SIGNAL)),
                    List.of(
                            new SeriesSpec("k", "line", "#b46a46"),
                            new SeriesSpec("d", "line", "#c88735"),
                            new SeriesSpec("j", "line", "#5a4b43"))),
            builtin("RSI", "RSI 相对强弱", "RSI Relative Strength Index", false,
                    List.of(new ParamSpec("周期", String.valueOf(IndicatorParams.RSI_PERIOD))),
                    List.of(new SeriesSpec("rsi", "line", "#7c5cbf"))));

    public List<BuiltinIndicator> list() {
        return CATALOG;
    }

    private static BuiltinIndicator builtin(
            String key,
            String label,
            String labelEn,
            boolean overlay,
            List<ParamSpec> params,
            List<SeriesSpec> series) {
        List<EditableParam> specs =
                BuiltinIndicatorTemplates.paramDefs(key).stream()
                        .map(d -> new EditableParam(
                                d.key(), d.type(), d.def(), d.min(), d.max(),
                                stepOf(d.type()), labelsOf(key, d.key())))
                        .toList();
        return new BuiltinIndicator(key, label, labelEn, TYPE_BASIC, overlay, params, specs, series);
    }

    /** 整数参数步长 1，浮点参数步长 0.1（BOLL mult 与模板 paramDefs 的粒度一致）。 */
    private static double stepOf(String type) {
        return "int".equals(type) ? 1 : 0.1;
    }

    /** 参数双语标签（zh/en）；模板新增参数键时必须在此补充。 */
    private static Map<String, String> labelsOf(String indicatorKey, String paramKey) {
        return switch (indicatorKey + ":" + paramKey) {
            case "MA:fast", "EMA:fast" -> Map.of("zh", "快线周期", "en", "Fast Length");
            case "MA:mid", "EMA:mid" -> Map.of("zh", "中线周期", "en", "Mid Length");
            case "MA:slow", "EMA:slow" -> Map.of("zh", "慢线周期", "en", "Slow Length");
            case "BOLL:period" -> Map.of("zh", "周期", "en", "Length");
            case "BOLL:mult" -> Map.of("zh", "标准差倍数", "en", "StdDev Multiplier");
            case "MACD:fast" -> Map.of("zh", "快线周期", "en", "Fast Length");
            case "MACD:slow" -> Map.of("zh", "慢线周期", "en", "Slow Length");
            case "MACD:signal" -> Map.of("zh", "信号周期", "en", "Signal Length");
            case "KDJ:period" -> Map.of("zh", "周期", "en", "Length");
            // 复制模板的 KDJ 是单平滑参数（与计算器 kSmooth=dSmooth=smooth 对应）
            case "KDJ:smooth", "KDJ:kSmooth", "KDJ:dSmooth" -> Map.of("zh", "K/D 平滑", "en", "K/D Smoothing");
            case "RSI:period" -> Map.of("zh", "周期", "en", "Length");
            default -> Map.of("zh", paramKey, "en", paramKey);
        };
    }
}
