package com.tradepulse.position.domain;

import static org.assertj.core.api.Assertions.assertThat;

import java.math.BigDecimal;

import org.junit.jupiter.api.Test;

/**
 * {@link Decimals#qtyText}：用户可见句子里的数量显示格式——
 * 最多 4 位小数（HALF_UP）、去尾零、整数不带「.0」；程序消费的字段格式（{@link Decimals#qty}）
 * 不受影响。
 */
class DecimalsTest {

    private static BigDecimal d(String value) {
        return new BigDecimal(value);
    }

    @Test
    void qtyTextKeepsAtMostFourDecimals() {
        assertThat(Decimals.qtyText(d("54.54545455"))).isEqualTo("54.5455");
        assertThat(Decimals.qtyText(d("1.23446"))).isEqualTo("1.2345");
        assertThat(Decimals.qtyText(d("0.12345"))).isEqualTo("0.1235");
    }

    @Test
    void qtyTextStripsTrailingZerosAndDotForIntegers() {
        assertThat(Decimals.qtyText(d("0.0"))).isEqualTo("0");
        assertThat(Decimals.qtyText(d("100.0"))).isEqualTo("100");
        assertThat(Decimals.qtyText(d("100.00000000"))).isEqualTo("100");
        assertThat(Decimals.qtyText(d("2.5000"))).isEqualTo("2.5");
    }

    @Test
    void qtyTextRoundsTinyQuantitiesToZero() {
        assertThat(Decimals.qtyText(d("0.00000001"))).isEqualTo("0");
        assertThat(Decimals.qtyText(d("0.00004"))).isEqualTo("0");
        assertThat(Decimals.qtyText(d("0.00005"))).isEqualTo("0.0001");
    }

    @Test
    void qtyTextHandlesNullAndNegative() {
        assertThat(Decimals.qtyText(null)).isNull();
        assertThat(Decimals.qtyText(d("-0.00000001"))).isEqualTo("0");
        assertThat(Decimals.qtyText(d("-3.1500"))).isEqualTo("-3.15");
    }

    /** 程序消费的 qty 格式不受影响：固定 8 位、保留至少一位小数。 */
    @Test
    void qtyFieldFormatUnchanged() {
        assertThat(Decimals.qty(d("54.54545455"))).isEqualTo("54.54545455");
        assertThat(Decimals.qty(d("0"))).isEqualTo("0.0");
        assertThat(Decimals.qty(d("100"))).isEqualTo("100.0");
    }
}
