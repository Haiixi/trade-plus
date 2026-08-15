package com.tradepulse.exchange.okx;

import static org.assertj.core.api.Assertions.assertThat;

import java.time.Instant;

import org.junit.jupiter.api.Test;

class OkxSignerTest {

    @Test
    void signsGetBalanceWithKnownVector() {
        String sign =
                OkxSigner.sign(
                        "2020-12-08T09:08:57.715Z",
                        "GET",
                        "/api/v5/account/balance",
                        "",
                        "secretKey");

        assertThat(sign).isEqualTo("7LUfwTZVITlRERwHAoltpL5+YJn3IpYhdbNotYSCpdw=");
    }

    @Test
    void isoTimestampUsesMillisUtc() {
        Instant instant = Instant.parse("2020-12-08T09:08:57.715Z");
        assertThat(OkxSigner.isoTimestamp(instant)).isEqualTo("2020-12-08T09:08:57.715Z");
    }
}
