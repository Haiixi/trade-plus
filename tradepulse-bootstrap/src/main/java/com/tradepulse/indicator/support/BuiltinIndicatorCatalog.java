package com.tradepulse.indicator.support;

import java.util.List;

import com.tradepulse.marketdata.indicator.IndicatorParams;

import org.springframework.stereotype.Component;

/**
 * 基础指标目录（系统内置，只读）：指标工作台与选择器的「基础」类型数据源。
 *
 * <p>参数文本由 {@link IndicatorParams} 常量派生，防止与计算器实际参数漂移；series key
 * 与各 Calculator 输出一一对应（MaCalculator ma5/10/20、RsiCalculator rsi…）。颜色与前端
 * CandleChart 内置渲染调色互为镜像——改任一处需同步另一处（跨语言无法共享常量）。
 */
@Component
public class BuiltinIndicatorCatalog {

    public static final String TYPE_BASIC = "BASIC";

    public record ParamSpec(String name, String value) {}

    public record SeriesSpec(String key, String type, String color) {}

    /** 复制表单可编辑的数值参数（与模板 paramDefs 一一对应）。 */
    public record EditableParam(String key, String type, double def, double min, double max) {}

    public record BuiltinIndicator(
            String key,
            String label,
            String type,
            boolean overlay,
            List<ParamSpec> params,
            List<EditableParam> paramSpecs,
            List<SeriesSpec> series) {}

    private static final List<BuiltinIndicator> CATALOG = List.of(
            builtin("MA", "MA 均线", true,
                    List.of(new ParamSpec("周期",
                            IndicatorParams.MA_FAST + "/" + IndicatorParams.MA_MID + "/"
                                    + IndicatorParams.MA_SLOW)),
                    List.of(
                            new SeriesSpec("ma5", "line", "#b46a46"),
                            new SeriesSpec("ma10", "line", "#c88735"),
                            new SeriesSpec("ma20", "line", "#5a4b43"))),
            builtin("EMA", "EMA 指数均线", true,
                    List.of(new ParamSpec("周期",
                            IndicatorParams.MA_FAST + "/" + IndicatorParams.MA_MID + "/"
                                    + IndicatorParams.MA_SLOW)),
                    List.of(
                            new SeriesSpec("ema5", "line", "#7c5cbf"),
                            new SeriesSpec("ema10", "line", "#2f6fed"),
                            new SeriesSpec("ema20", "line", "#b5496c"))),
            builtin("BOLL", "BOLL 布林带", true,
                    List.of(new ParamSpec("周期/倍数",
                            IndicatorParams.BOLL_PERIOD + " / " + IndicatorParams.BOLL_MULT)),
                    List.of(
                            new SeriesSpec("upper", "line", "#8a7a70"),
                            new SeriesSpec("mid", "line", "#b46a46"),
                            new SeriesSpec("lower", "line", "#8a7a70"))),
            builtin("MACD", "MACD", false,
                    List.of(new ParamSpec("快/慢/信号",
                            IndicatorParams.MACD_FAST + "/" + IndicatorParams.MACD_SLOW + "/"
                                    + IndicatorParams.MACD_SIGNAL)),
                    List.of(
                            new SeriesSpec("dif", "line", "#b46a46"),
                            new SeriesSpec("dea", "line", "#c88735"),
                            new SeriesSpec("hist", "histogram", "#4d8f5a"))),
            builtin("KDJ", "KDJ 随机指标", false,
                    List.of(new ParamSpec("周期/平滑",
                            IndicatorParams.KDJ_PERIOD + "/" + IndicatorParams.KDJ_SIGNAL + "/"
                                    + IndicatorParams.KDJ_SIGNAL)),
                    List.of(
                            new SeriesSpec("k", "line", "#b46a46"),
                            new SeriesSpec("d", "line", "#c88735"),
                            new SeriesSpec("j", "line", "#5a4b43"))),
            builtin("RSI", "RSI 相对强弱", false,
                    List.of(new ParamSpec("周期", String.valueOf(IndicatorParams.RSI_PERIOD))),
                    List.of(new SeriesSpec("rsi", "line", "#7c5cbf"))));

    public List<BuiltinIndicator> list() {
        return CATALOG;
    }

    private static BuiltinIndicator builtin(
            String key,
            String label,
            boolean overlay,
            List<ParamSpec> params,
            List<SeriesSpec> series) {
        List<EditableParam> specs =
                BuiltinIndicatorTemplates.paramDefs(key).stream()
                        .map(d -> new EditableParam(d.key(), d.type(), d.def(), d.min(), d.max()))
                        .toList();
        return new BuiltinIndicator(key, label, TYPE_BASIC, overlay, params, specs, series);
    }
}
