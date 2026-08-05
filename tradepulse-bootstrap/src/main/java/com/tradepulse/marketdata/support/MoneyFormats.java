package com.tradepulse.marketdata.support;

import java.math.BigDecimal;

public final class MoneyFormats {

    private MoneyFormats() {}

    public static String toPlain(BigDecimal value) {
        if (value == null) {
            return null;
        }
        return value.stripTrailingZeros().toPlainString();
    }
}
