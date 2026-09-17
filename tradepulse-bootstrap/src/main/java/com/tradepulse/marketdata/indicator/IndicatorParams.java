package com.tradepulse.marketdata.indicator;

public final class IndicatorParams {

    public static final String MA_5_10_20 = "MA_5_10_20";
    public static final String EMA_5_10_20 = "EMA_5_10_20";
    public static final String BOLL_20_2 = "BOLL_20_2";
    public static final String MACD_12_26_9 = "MACD_12_26_9";
    public static final String KDJ_9_3_3 = "KDJ_9_3_3";
    public static final String RSI_14 = "RSI_14";

    public static final int MA_FAST = 5;
    public static final int MA_MID = 10;
    public static final int MA_SLOW = 20;

    public static final int BOLL_PERIOD = 20;
    public static final int BOLL_MULT = 2;

    public static final int MACD_FAST = 12;
    public static final int MACD_SLOW = 26;
    public static final int MACD_SIGNAL = 9;

    public static final int KDJ_PERIOD = 9;
    public static final int KDJ_SIGNAL = 3;

    public static final int RSI_PERIOD = 14;

    private IndicatorParams() {}

    public static String paramsHash(IndicatorType type) {
        return switch (type) {
            case MA -> MA_5_10_20;
            case EMA -> EMA_5_10_20;
            case BOLL -> BOLL_20_2;
            case MACD -> MACD_12_26_9;
            case KDJ -> KDJ_9_3_3;
            case RSI -> RSI_14;
        };
    }
}
