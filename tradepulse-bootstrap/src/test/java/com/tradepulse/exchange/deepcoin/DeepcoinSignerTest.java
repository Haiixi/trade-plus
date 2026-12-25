package com.tradepulse.exchange.deepcoin;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatThrownBy;

import java.time.Instant;
import java.util.LinkedHashMap;
import java.util.Map;

import org.junit.jupiter.api.Test;

class DeepcoinSignerTest {

    private static final String SECRET = "r20-test-secret-key";
    private static final String TIMESTAMP = "2026-12-20T12:00:00.123Z";

    @Test
    void signGetUidVector() {
        assertThat(DeepcoinSigner.sign(SECRET, TIMESTAMP, "GET", "/deepcoin/account/uid", ""))
                .isEqualTo("gfewUSG3mMPAJxb7pGAuKAfh27E7ESPRCN70w+DlpC4=");
    }

    @Test
    void signGetPositionsVectorWithSortedQuery() {
        assertThat(DeepcoinSigner.sign(
                        SECRET,
                        TIMESTAMP,
                        "GET",
                        "/deepcoin/account/positions?instId=BTC-USDT-SWAP&instType=SWAP",
                        ""))
                .isEqualTo("opoj3qtfqvd8q3wGxOJAH+6OubaPSoip6N9k9m6ZhxU=");
    }

    @Test
    void signPostOrderVectorWithRawBody() {
        String body = "{\"clOrdId\":\"TP000000123ABC000000456\",\"instId\":\"BTC-USDT-SWAP\","
                + "\"mrgPosition\":\"merge\",\"ordType\":\"market\",\"posSide\":\"long\","
                + "\"side\":\"buy\",\"sz\":\"3\",\"tdMode\":\"cross\"}";
        assertThat(DeepcoinSigner.sign(SECRET, TIMESTAMP, "POST", "/deepcoin/trade/order", body))
                .isEqualTo("QaKyJThLECTdvHYevV52hR2qP7F7IoxK4gMoFqnVxMo=");
    }

    @Test
    void timestampIsUtcIso8601WithMilliseconds() {
        assertThat(DeepcoinSigner.timestamp(Instant.parse("2026-12-20T12:00:00.123Z")))
                .isEqualTo("2026-12-20T12:00:00.123Z");
        assertThat(DeepcoinSigner.timestamp(Instant.parse("2026-12-20T12:00:00.123987Z")))
                .isEqualTo("2026-12-20T12:00:00.123Z");
        assertThat(DeepcoinSigner.timestamp(Instant.parse("2026-12-20T20:00:00.005+08:00")))
                .isEqualTo("2026-12-20T12:00:00.005Z");
        assertThatThrownBy(() -> DeepcoinSigner.timestamp(null))
                .isInstanceOf(IllegalArgumentException.class);
    }

    @Test
    void canonicalQuerySortsKeysByByteOrder() {
        Map<String, String> params = new LinkedHashMap<>();
        params.put("instType", "SWAP");
        params.put("instId", "BTC-USDT-SWAP");
        assertThat(DeepcoinSigner.canonicalQuery(params))
                .isEqualTo("instId=BTC-USDT-SWAP&instType=SWAP");

        assertThat(DeepcoinSigner.canonicalQuery(Map.of()))
                .as("空参数不带问号、返回空串")
                .isEqualTo("");
    }

    @Test
    void canonicalQueryAllowsEmptyValueAndAllowedCharacters() {
        Map<String, String> params = new LinkedHashMap<>();
        params.put("z", "");
        params.put("a", "A.b_c-d~09");
        assertThat(DeepcoinSigner.canonicalQuery(params))
                .isEqualTo("a=A.b_c-d~09&z=");
    }

    @Test
    void canonicalQueryRejectsValuesOutsideWhitelist() {
        for (String bad : new String[] {"US DT", "a&b", "a=b", "a/b", "a%20b", "USDT币", "a+b"}) {
            assertThatThrownBy(() -> DeepcoinSigner.canonicalQuery(Map.of("ccy", bad)))
                    .as("非法查询值 %s 必须拒绝而非转义猜测", bad)
                    .isInstanceOf(IllegalArgumentException.class)
                    .hasMessageContaining("UNSUPPORTED_QUERY_VALUE");
        }
        Map<String, String> nullValue = new LinkedHashMap<>();
        nullValue.put("ccy", null);
        assertThatThrownBy(() -> DeepcoinSigner.canonicalQuery(nullValue))
                .isInstanceOf(IllegalArgumentException.class)
                .hasMessageContaining("UNSUPPORTED_QUERY_VALUE");
    }
}
