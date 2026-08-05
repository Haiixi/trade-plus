package com.tradepulse.config;

import java.time.Duration;
import java.util.List;

import org.springframework.boot.context.properties.ConfigurationProperties;

@ConfigurationProperties(prefix = "tradepulse")
public record TradePulseProperties(
        String contractVersion,
        PythonRuntime pythonRuntime,
        Jwt jwt,
        Cors cors,
        Marketdata marketdata,
        CnPostMarket cnPostMarket
) {
    public TradePulseProperties {
        if (marketdata == null) {
            marketdata = new Marketdata(null, null);
        }
        if (cnPostMarket == null) {
            cnPostMarket = new CnPostMarket(false, null);
        }
    }

    public record PythonRuntime(String baseUrl) {}
    public record Jwt(String secret, Duration accessTtl, Duration refreshTtl) {}
    public record Cors(List<String> allowedOrigins) {}

    public record Marketdata(String binanceRestBaseUrl, String okxRestBaseUrl) {
        public Marketdata {
            if (binanceRestBaseUrl == null || binanceRestBaseUrl.isBlank()) {
                binanceRestBaseUrl = "https://api.binance.com";
            }
            if (okxRestBaseUrl == null || okxRestBaseUrl.isBlank()) {
                okxRestBaseUrl = "https://www.okx.com";
            }
        }
    }

    public record CnPostMarket(boolean enabled, String cron) {
        public CnPostMarket {
            if (cron == null || cron.isBlank()) {
                cron = "0 0 16 * * MON-FRI";
            }
        }
    }
}
