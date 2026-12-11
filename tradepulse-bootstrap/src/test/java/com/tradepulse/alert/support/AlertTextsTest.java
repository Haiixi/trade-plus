package com.tradepulse.alert.support;

import static org.assertj.core.api.Assertions.assertThat;

import org.junit.jupiter.api.Test;

/**
 * 提醒文案工具纯单元测试（需求 §16.7）：标的短码、历史标题改写、事件类型中文名、
 * 中文句子里的原始记号人话化（与前端 humanizeDetail 规则一致）、倍数单位。
 */
class AlertTextsTest {

    // —— shortSymbol ——

    @Test
    void shortSymbol_takesLastSegmentWhenThreeOrMore() {
        assertThat(AlertTexts.shortSymbol("CN:SPOT:000019.SZ")).isEqualTo("000019.SZ");
        assertThat(AlertTexts.shortSymbol("BINANCE:SWAP:ETH-USDT")).isEqualTo("ETH-USDT");
    }

    @Test
    void shortSymbol_keepsRawWhenFewerThanThreeSegments() {
        assertThat(AlertTexts.shortSymbol("CN:SPOT")).isEqualTo("CN:SPOT");
        assertThat(AlertTexts.shortSymbol("000019.SZ")).isEqualTo("000019.SZ");
        assertThat(AlertTexts.shortSymbol(null)).isNull();
        assertThat(AlertTexts.shortSymbol("  ")).isEqualTo("  ");
    }

    // —— humanizeTitle（历史标题读取时改写；只认两种已知格式） ——

    @Test
    void humanizeTitle_rewritesHistoricSignalTitle() {
        // 生产样本：BUY · CN:SPOT:000768.SZ 1d
        assertThat(AlertTexts.humanizeTitle("BUY · CN:SPOT:000768.SZ 1d")).isEqualTo("买入 · 000768.SZ 1d");
        // 方向不分大小写；加密标的取短码
        assertThat(AlertTexts.humanizeTitle("sell · BINANCE:SWAP:ETH-USDT 4h")).isEqualTo("卖出 · ETH-USDT 4h");
    }

    @Test
    void humanizeTitle_rewritesHistoricOrderTitle() {
        // 生产样本：订单被拒 BUY CN:SPOT:000019.SZ
        assertThat(AlertTexts.humanizeTitle("订单被拒 BUY CN:SPOT:000019.SZ")).isEqualTo("订单被拒 买入 000019.SZ");
        assertThat(AlertTexts.humanizeTitle("已成交 sell BINANCE:SWAP:BTC-USDT")).isEqualTo("已成交 卖出 BTC-USDT");
    }

    @Test
    void humanizeTitle_keepsUnmatchedTitlesAsIs() {
        // 新格式（中文方向）不匹配历史格式 → 原样
        assertThat(AlertTexts.humanizeTitle("已成交 买入 000019.SZ")).isEqualTo("已成交 买入 000019.SZ");
        assertThat(AlertTexts.humanizeTitle("买入 · 000768.SZ 1d")).isEqualTo("买入 · 000768.SZ 1d");
        // 其它历史标题原样
        assertThat(AlertTexts.humanizeTitle("触发止损 CN:SPOT:000001.SZ")).isEqualTo("触发止损 CN:SPOT:000001.SZ");
        assertThat(AlertTexts.humanizeTitle("AlphaSignal 买入测试信号")).isEqualTo("AlphaSignal 买入测试信号");
        // 匹配历史格式但标的不足三段：方向仍改写，shortSymbol 原样返回
        assertThat(AlertTexts.humanizeTitle("BUY · BTCUSDT 1d")).isEqualTo("买入 · BTCUSDT 1d");
        assertThat(AlertTexts.humanizeTitle(null)).isNull();
        assertThat(AlertTexts.humanizeTitle("  ")).isEqualTo("  ");
    }

    // —— eventTypeZh（与前端 ALERT_EVENT_TYPE_LABELS zh 一致；未知「系统提醒」） ——

    @Test
    void eventTypeZh_coversAllKnownTypes_mapsUnknownToSystemReminder() {
        assertThat(AlertTexts.eventTypeZh("SIGNAL_CREATED")).isEqualTo("信号创建");
        assertThat(AlertTexts.eventTypeZh("ORDER_FILLED")).isEqualTo("订单成交");
        assertThat(AlertTexts.eventTypeZh("ORDER_REJECTED")).isEqualTo("订单被拒");
        assertThat(AlertTexts.eventTypeZh("RISK_LIMIT_BREACH")).isEqualTo("风控限额触发");
        assertThat(AlertTexts.eventTypeZh("DRAWDOWN_ALERT")).isEqualTo("日亏损/回撤告警");
        assertThat(AlertTexts.eventTypeZh("RISK_LEVEL_CHANGED")).isEqualTo("风险等级变化");
        assertThat(AlertTexts.eventTypeZh("SL_TP_TRIGGERED")).isEqualTo("止损/止盈触发");
        assertThat(AlertTexts.eventTypeZh("DAILY_REPORT")).isEqualTo("每日报告");
        assertThat(AlertTexts.eventTypeZh("LIQUIDITY_GATE_TRIGGERED")).isEqualTo("流动性闸门触发");
        assertThat(AlertTexts.eventTypeZh("LADDER_PROMOTED")).isEqualTo("策略阶梯晋级");
        assertThat(AlertTexts.eventTypeZh("LADDER_DEMOTED")).isEqualTo("策略阶梯降级");
        assertThat(AlertTexts.eventTypeZh("POSITION_LIQUIDATED")).isEqualTo("已强平");
        assertThat(AlertTexts.eventTypeZh("MARGIN_WARNING")).isEqualTo("逼近强平");
        assertThat(AlertTexts.eventTypeZh("TOTALLY_UNKNOWN")).isEqualTo("系统提醒");
        assertThat(AlertTexts.eventTypeZh(null)).isEqualTo("系统提醒");
        assertThat(AlertTexts.eventTypeZh("  ")).isEqualTo("系统提醒");
    }

    // —— directionZh（持仓方向中文，需求 A12） ——

    @Test
    void directionZh_mapsLongShortAndKeepsUnknown() {
        assertThat(AlertTexts.directionZh("LONG")).isEqualTo("做多");
        assertThat(AlertTexts.directionZh("short")).isEqualTo("做空");
        assertThat(AlertTexts.directionZh(" SHORT ")).isEqualTo("做空");
        assertThat(AlertTexts.directionZh(null)).isEmpty();
        assertThat(AlertTexts.directionZh("SIDEWAYS")).isEqualTo("SIDEWAYS");
    }

    // —— humanizeCodes（中文句子里的原始记号 → 中文标签） ——

    @Test
    void humanizeCodes_replacesRiskTierPeriodTierRrAndMultiple() {
        assertThat(AlertTexts.humanizeCodes("连亏 2 笔，达到上限 3%（MEDIUM）"))
                .isEqualTo("连亏 2 笔，达到上限 3%（中风险）");
        assertThat(AlertTexts.humanizeCodes("R:R 1.2 < 2.0（INTRADAY）"))
                .isEqualTo("盈亏比 1.2 < 2.0（短线）");
        assertThat(AlertTexts.humanizeCodes("当前敞口 1.5x，风险等级 HIGH"))
                .isEqualTo("当前敞口 1.5 倍，风险等级 高风险");
        assertThat(AlertTexts.humanizeCodes("阶段 SCALP → SWING"))
                .isEqualTo("阶段 剥头皮 → 波段");
    }

    @Test
    void humanizeCodes_keepsUnmatchedText() {
        // x 后紧跟字母 / 点号不替换（与前端 (?![\w.]) 一致）
        assertThat(AlertTexts.humanizeCodes("订单 1.5xabc 与 2x.")).isEqualTo("订单 1.5xabc 与 2x.");
        // 无记号的中文原样
        assertThat(AlertTexts.humanizeCodes("现金不足")).isEqualTo("现金不足");
        assertThat(AlertTexts.humanizeCodes(null)).isNull();
    }

    // —— reasonZh（执行引擎拒单原因中文映射，需求 A12） ——

    @Test
    void reasonZh_mapsNewMarginShortLeverageReasons() {
        assertThat(AlertTexts.reasonZh("insufficient margin")).isEqualTo("保证金不足");
        assertThat(AlertTexts.reasonZh("position leverage mismatch")).isEqualTo("持仓杠杆不一致");
        assertThat(AlertTexts.reasonZh("short not supported")).isEqualTo("不支持做空");
        assertThat(AlertTexts.reasonZh("invalid leverage")).isEqualTo("杠杆无效");
        assertThat(AlertTexts.reasonZh("side does not match direction")).isEqualTo("方向与买卖方向不一致");
        // 既有映射不变；未知原因原样返回
        assertThat(AlertTexts.reasonZh("insufficient cash")).isEqualTo("现金不足");
        assertThat(AlertTexts.reasonZh("insufficient position")).isEqualTo("持仓不足");
        assertThat(AlertTexts.reasonZh("SOME_FUTURE_REASON")).isEqualTo("SOME_FUTURE_REASON");
        assertThat(AlertTexts.reasonZh(null)).isEqualTo("未记录原因");
    }

    // —— multiple（单位统一「倍」） ——

    @Test
    void multiple_usesChineseUnit() {
        assertThat(AlertTexts.multiple("1.5000000000")).isEqualTo("1.5 倍");
        assertThat(AlertTexts.multiple(2)).isEqualTo("2 倍");
        assertThat(AlertTexts.multiple(null)).isEmpty();
    }
}
