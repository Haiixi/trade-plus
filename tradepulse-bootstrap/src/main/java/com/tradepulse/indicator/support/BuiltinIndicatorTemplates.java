package com.tradepulse.indicator.support;

import java.util.List;
import java.util.Map;

/**
 * 基础指标「复制为自定义指标」的参数化 Python 模板：复制基础指标 = 用所选默认参数渲染
 * 对应模板 → 走正常 create（三层校验）→ 落为自定义指标。
 *
 * <p>算法忠实复刻 Java 计算器（EMA SMA 种子、KDJ 1/平滑权重初值 50、RSI Wilder、
 * MACD hist=DIF−DEA），且必须通过受限沙箱（禁 import、白名单内置）。
 */
public final class BuiltinIndicatorTemplates {

    public record ParamDef(String key, String type, double def, double min, double max) {}

    private record Template(List<ParamDef> params, String source) {}

    private static final Map<String, Template> TEMPLATES = Map.of(
            "MA", new Template(
                    List.of(
                            new ParamDef("fast", "int", 5, 2, 500),
                            new ParamDef("mid", "int", 10, 2, 500),
                            new ParamDef("slow", "int", 20, 2, 500)),
                    """
                    META = {
                        "overlay": True,
                        "warmup": 250,
                        "params": [
                            {"key": "fast", "type": "int", "default": {{fast}}, "min": 2, "max": 500},
                            {"key": "mid", "type": "int", "default": {{mid}}, "min": 2, "max": 500},
                            {"key": "slow", "type": "int", "default": {{slow}}, "min": 2, "max": 500},
                        ],
                        "series": [
                            {"key": "fast", "type": "line", "color": "#b46a46"},
                            {"key": "mid", "type": "line", "color": "#c88735"},
                            {"key": "slow", "type": "line", "color": "#5a4b43"},
                        ],
                    }

                    def _sma(values, n):
                        out = []
                        total = 0.0
                        for i in range(len(values)):
                            total += values[i]
                            if i >= n:
                                total -= values[i - n]
                            out.append(total / n if i + 1 >= n else None)
                        return out

                    def compute(ctx):
                        bars = ctx["bars"]
                        p = ctx["params"]
                        closes = [float(b["close"]) for b in bars]
                        lines = {
                            "fast": _sma(closes, int(p["fast"])),
                            "mid": _sma(closes, int(p["mid"])),
                            "slow": _sma(closes, int(p["slow"])),
                        }
                        out = []
                        for i, b in enumerate(bars):
                            values = {}
                            for key in ("fast", "mid", "slow"):
                                v = lines[key][i]
                                if v is not None:
                                    values[key] = v
                            if values:
                                out.append({"openTime": b["openTime"], "values": values})
                        return out
                    """),
            "EMA", new Template(
                    List.of(
                            new ParamDef("fast", "int", 5, 2, 500),
                            new ParamDef("mid", "int", 10, 2, 500),
                            new ParamDef("slow", "int", 20, 2, 500)),
                    """
                    META = {
                        "overlay": True,
                        "warmup": 250,
                        "params": [
                            {"key": "fast", "type": "int", "default": {{fast}}, "min": 2, "max": 500},
                            {"key": "mid", "type": "int", "default": {{mid}}, "min": 2, "max": 500},
                            {"key": "slow", "type": "int", "default": {{slow}}, "min": 2, "max": 500},
                        ],
                        "series": [
                            {"key": "fast", "type": "line", "color": "#7c5cbf"},
                            {"key": "mid", "type": "line", "color": "#2f6fed"},
                            {"key": "slow", "type": "line", "color": "#b5496c"},
                        ],
                    }

                    def _ema(values, n):
                        out = [None] * len(values)
                        if len(values) < n:
                            return out
                        total = 0.0
                        for i in range(n):
                            total += values[i]
                        prev = total / n
                        out[n - 1] = prev
                        alpha = 2.0 / (n + 1)
                        for i in range(n, len(values)):
                            prev = prev + (values[i] - prev) * alpha
                            out[i] = prev
                        return out

                    def compute(ctx):
                        bars = ctx["bars"]
                        p = ctx["params"]
                        closes = [float(b["close"]) for b in bars]
                        lines = {
                            "fast": _ema(closes, int(p["fast"])),
                            "mid": _ema(closes, int(p["mid"])),
                            "slow": _ema(closes, int(p["slow"])),
                        }
                        out = []
                        for i, b in enumerate(bars):
                            values = {}
                            for key in ("fast", "mid", "slow"):
                                v = lines[key][i]
                                if v is not None:
                                    values[key] = v
                            if values:
                                out.append({"openTime": b["openTime"], "values": values})
                        return out
                    """),
            "BOLL", new Template(
                    List.of(
                            new ParamDef("period", "int", 20, 2, 500),
                            new ParamDef("mult", "float", 2, 0.5, 10)),
                    """
                    META = {
                        "overlay": True,
                        "warmup": 250,
                        "params": [
                            {"key": "period", "type": "int", "default": {{period}}, "min": 2, "max": 500},
                            {"key": "mult", "type": "float", "default": {{mult}}, "min": 0.5, "max": 10},
                        ],
                        "series": [
                            {"key": "upper", "type": "line", "color": "#8a7a70"},
                            {"key": "mid", "type": "line", "color": "#b46a46"},
                            {"key": "lower", "type": "line", "color": "#8a7a70"},
                        ],
                    }

                    def compute(ctx):
                        bars = ctx["bars"]
                        p = ctx["params"]
                        n = int(p["period"])
                        mult = float(p["mult"])
                        closes = [float(b["close"]) for b in bars]
                        out = []
                        for i in range(len(bars)):
                            if i + 1 < n:
                                continue
                            window = closes[i + 1 - n : i + 1]
                            m = sum(window) / n
                            var = sum((x - m) ** 2 for x in window) / n
                            sd = var ** 0.5
                            out.append({
                                "openTime": bars[i]["openTime"],
                                "values": {"upper": m + mult * sd, "mid": m, "lower": m - mult * sd},
                            })
                        return out
                    """),
            "MACD", new Template(
                    List.of(
                            new ParamDef("fast", "int", 12, 2, 500),
                            new ParamDef("slow", "int", 26, 2, 500),
                            new ParamDef("signal", "int", 9, 2, 500)),
                    """
                    META = {
                        "overlay": False,
                        "warmup": 250,
                        "params": [
                            {"key": "fast", "type": "int", "default": {{fast}}, "min": 2, "max": 500},
                            {"key": "slow", "type": "int", "default": {{slow}}, "min": 2, "max": 500},
                            {"key": "signal", "type": "int", "default": {{signal}}, "min": 2, "max": 500},
                        ],
                        "series": [
                            {"key": "dif", "type": "line", "color": "#b46a46"},
                            {"key": "dea", "type": "line", "color": "#c88735"},
                            {"key": "hist", "type": "histogram", "color": "#4d8f5a"},
                        ],
                    }

                    def _ema(values, n):
                        out = [None] * len(values)
                        if len(values) < n:
                            return out
                        total = 0.0
                        for i in range(n):
                            total += values[i]
                        prev = total / n
                        out[n - 1] = prev
                        alpha = 2.0 / (n + 1)
                        for i in range(n, len(values)):
                            prev = prev + (values[i] - prev) * alpha
                            out[i] = prev
                        return out

                    def compute(ctx):
                        bars = ctx["bars"]
                        p = ctx["params"]
                        closes = [float(b["close"]) for b in bars]
                        ema_fast = _ema(closes, int(p["fast"]))
                        ema_slow = _ema(closes, int(p["slow"]))
                        signal = int(p["signal"])
                        # DIF 从 slow-1 起有效；DEA = EMA(DIF, signal)，hist = DIF - DEA
                        dif = []
                        for i in range(len(closes)):
                            if ema_slow[i] is not None:
                                dif.append(ema_fast[i] - ema_slow[i])
                        dea = _ema(dif, signal)
                        out = []
                        for i in range(len(dea)):
                            if dea[i] is None:
                                continue
                            bar_index = i + int(p["slow"]) - 1
                            out.append({
                                "openTime": bars[bar_index]["openTime"],
                                "values": {"dif": dif[i], "dea": dea[i], "hist": dif[i] - dea[i]},
                            })
                        return out
                    """),
            "KDJ", new Template(
                    List.of(
                            new ParamDef("period", "int", 9, 2, 500),
                            new ParamDef("smooth", "int", 3, 2, 100)),
                    """
                    META = {
                        "overlay": False,
                        "warmup": 250,
                        "params": [
                            {"key": "period", "type": "int", "default": {{period}}, "min": 2, "max": 500},
                            {"key": "smooth", "type": "int", "default": {{smooth}}, "min": 2, "max": 100},
                        ],
                        "series": [
                            {"key": "k", "type": "line", "color": "#b46a46"},
                            {"key": "d", "type": "line", "color": "#c88735"},
                            {"key": "j", "type": "line", "color": "#5a4b43"},
                        ],
                    }

                    def compute(ctx):
                        bars = ctx["bars"]
                        p = ctx["params"]
                        n = int(p["period"])
                        w = 1.0 / int(p["smooth"])
                        k = 50.0
                        d = 50.0
                        out = []
                        for i in range(n - 1, len(bars)):
                            hi = max(float(bars[j]["high"]) for j in range(i - n + 1, i + 1))
                            lo = min(float(bars[j]["low"]) for j in range(i - n + 1, i + 1))
                            c = float(bars[i]["close"])
                            rsv = 50.0 if hi == lo else (c - lo) / (hi - lo) * 100.0
                            k = (1.0 - w) * k + w * rsv
                            d = (1.0 - w) * d + w * k
                            out.append({
                                "openTime": bars[i]["openTime"],
                                "values": {"k": k, "d": d, "j": 3.0 * k - 2.0 * d},
                            })
                        return out
                    """),
            "RSI", new Template(
                    List.of(new ParamDef("period", "int", 14, 2, 500)),
                    """
                    META = {
                        "overlay": False,
                        "warmup": 250,
                        "params": [
                            {"key": "period", "type": "int", "default": {{period}}, "min": 2, "max": 500},
                        ],
                        "series": [
                            {"key": "rsi", "type": "line", "color": "#7c5cbf"},
                        ],
                    }

                    def _rsi_value(avg_gain, avg_loss):
                        if avg_loss == 0:
                            return 100.0 if avg_gain > 0 else 50.0
                        rs = avg_gain / avg_loss
                        return 100.0 - 100.0 / (1.0 + rs)

                    def compute(ctx):
                        bars = ctx["bars"]
                        n = int(ctx["params"]["period"])
                        if len(bars) <= n:
                            return []
                        gains = []
                        losses = []
                        for i in range(1, len(bars)):
                            ch = float(bars[i]["close"]) - float(bars[i - 1]["close"])
                            gains.append(ch if ch > 0 else 0.0)
                            losses.append(-ch if ch < 0 else 0.0)
                        avg_gain = sum(gains[:n]) / n
                        avg_loss = sum(losses[:n]) / n
                        out = [{"openTime": bars[n]["openTime"], "values": {"rsi": _rsi_value(avg_gain, avg_loss)}}]
                        for i in range(n, len(gains)):
                            avg_gain = (avg_gain * (n - 1) + gains[i]) / n
                            avg_loss = (avg_loss * (n - 1) + losses[i]) / n
                            out.append({"openTime": bars[i + 1]["openTime"], "values": {"rsi": _rsi_value(avg_gain, avg_loss)}})
                        return out
                    """));

    private BuiltinIndicatorTemplates() {}

    public static boolean supports(String key) {
        return TEMPLATES.containsKey(key);
    }

    public static List<ParamDef> paramDefs(String key) {
        Template template = TEMPLATES.get(key);
        return template == null ? List.of() : template.params();
    }

    /** 用覆盖值渲染模板源码（未覆盖的参数用默认值；整数参数输出整数形式）。 */
    public static String render(String key, Map<String, Double> overrides) {
        Template template = TEMPLATES.get(key);
        if (template == null) {
            throw new IllegalArgumentException("unknown builtin key: " + key);
        }
        String source = template.source();
        for (ParamDef def : template.params()) {
            double value = overrides.getOrDefault(def.key(), def.def());
            String formatted =
                    "int".equals(def.type()) ? String.valueOf((long) value) : String.valueOf(value);
            source = source.replace("{{" + def.key() + "}}", formatted);
        }
        return source.stripTrailing();
    }
}
