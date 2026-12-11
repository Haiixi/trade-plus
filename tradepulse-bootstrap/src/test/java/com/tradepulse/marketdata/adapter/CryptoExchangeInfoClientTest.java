package com.tradepulse.marketdata.adapter;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatThrownBy;

import java.math.BigDecimal;
import java.util.List;

import org.junit.jupiter.api.Test;
import org.springframework.web.client.RestClient;

import tools.jackson.databind.json.JsonMapper;

/**
 * 交易所交易规则解析（A08）：覆盖 Binance 的 NOTIONAL / MIN_NOTIONAL 两种过滤器、
 * applyMinToMarket / applyToMarket 开关、LOT_SIZE 最小量与步长，以及 OKX 的 lotSz / minSz。
 * 纯 JSON 夹具，不发网络请求。
 */
class CryptoExchangeInfoClientTest {

    private final CryptoExchangeInfoClient client = new CryptoExchangeInfoClient(
            RestClient.create(), RestClient.create(), JsonMapper.builder().build());

    private static final String BINANCE_FIXTURE =
            """
            {
              "symbols": [
                {
                  "symbol": "BTCUSDT",
                  "filters": [
                    {"filterType": "LOT_SIZE", "minQty": "0.00001000", "stepSize": "0.00001000"},
                    {"filterType": "PRICE_FILTER", "tickSize": "0.01000000"},
                    {"filterType": "NOTIONAL", "minNotional": "5.00000000", "applyMinToMarket": true}
                  ]
                },
                {
                  "symbol": "ETHUSDT",
                  "filters": [
                    {"filterType": "LOT_SIZE", "minQty": "0.00010000", "stepSize": "0.00010000"},
                    {"filterType": "MIN_NOTIONAL", "minNotional": "10.00000000", "applyToMarket": true}
                  ]
                },
                {
                  "symbol": "NOAPPLYUSDT",
                  "filters": [
                    {"filterType": "LOT_SIZE", "minQty": "1", "stepSize": "1"},
                    {"filterType": "NOTIONAL", "minNotional": "5", "applyMinToMarket": false},
                    {"filterType": "MIN_NOTIONAL", "minNotional": "7", "applyToMarket": false}
                  ]
                },
                {
                  "symbol": "NOLOTUSDT",
                  "filters": [
                    {"filterType": "NOTIONAL", "minNotional": "5", "applyMinToMarket": true}
                  ]
                }
              ]
            }
            """;

    @Test
    void parsesBinanceLotSizeAndBothNotionalFilters() {
        List<CryptoExchangeInfoClient.FetchedTradingFilter> rules =
                client.parseBinanceExchangeInfo(BINANCE_FIXTURE);

        // NOLOTUSDT 没有 LOT_SIZE：不产出规则行
        assertThat(rules).hasSize(3);

        CryptoExchangeInfoClient.FetchedTradingFilter btc = byId(rules, "BINANCE:SPOT:BTCUSDT");
        assertThat(btc.minQty()).isEqualByComparingTo("0.00001");
        assertThat(btc.qtyStep()).isEqualByComparingTo("0.00001");
        assertThat(btc.priceTick()).isEqualByComparingTo("0.01");
        // NOTIONAL + applyMinToMarket=true
        assertThat(btc.minNotional()).isEqualByComparingTo("5");

        CryptoExchangeInfoClient.FetchedTradingFilter eth = byId(rules, "BINANCE:SPOT:ETHUSDT");
        // 旧过滤器 MIN_NOTIONAL + applyToMarket=true
        assertThat(eth.minNotional()).isEqualByComparingTo("10");

        CryptoExchangeInfoClient.FetchedTradingFilter noApply = byId(rules, "BINANCE:SPOT:NOAPPLYUSDT");
        // 两个过滤器都没打开 apply 开关：不取名义下限，检查自动跳过
        assertThat(noApply.minNotional()).isNull();
    }

    @Test
    void parsesOkxLotAndMinSizeWithoutNotional() {
        String fixture =
                """
                {
                  "code": "0",
                  "msg": "",
                  "data": [
                    {"instId": "BTC-USDT", "minSz": "0.00001", "lotSz": "0.00000001", "tickSz": "0.1"},
                    {"instId": "ETH-USDT", "minSz": "0.001", "lotSz": "0.001"},
                    {"instId": "BROKEN-USDT", "minSz": "0", "lotSz": "0.1"}
                  ]
                }
                """;

        List<CryptoExchangeInfoClient.FetchedTradingFilter> rules = client.parseOkxInstruments(fixture);

        // minSz=0 的标的不产出规则行
        assertThat(rules).hasSize(2);
        CryptoExchangeInfoClient.FetchedTradingFilter btc = byId(rules, "OKX:SPOT:BTC-USDT");
        assertThat(btc.minQty()).isEqualByComparingTo("0.00001");
        assertThat(btc.qtyStep()).isEqualByComparingTo("0.00000001");
        assertThat(btc.priceTick()).isEqualByComparingTo("0.1");
        // OKX public instruments 不提供最小名义
        assertThat(btc.minNotional()).isNull();
    }

    @Test
    void okxErrorCodeRaisesForCallerToLog() {
        String fixture = "{\"code\":\"51001\",\"msg\":\"instrument not found\",\"data\":[]}";

        assertThatThrownBy(() -> client.parseOkxInstruments(fixture))
                .isInstanceOf(IllegalStateException.class)
                .hasMessageContaining("51001");
    }

    @Test
    void emptyPayloadReturnsNoRules() {
        assertThat(client.parseBinanceExchangeInfo("")).isEmpty();
        assertThat(client.parseBinanceExchangeInfo(null)).isEmpty();
        assertThat(client.parseOkxInstruments("")).isEmpty();
    }

    private static CryptoExchangeInfoClient.FetchedTradingFilter byId(
            List<CryptoExchangeInfoClient.FetchedTradingFilter> rules, String instrumentId) {
        return rules.stream()
                .filter(rule -> instrumentId.equals(rule.instrumentId()))
                .findFirst()
                .orElseThrow(() -> new AssertionError("missing rule for " + instrumentId + " in " + rules));
    }
}
