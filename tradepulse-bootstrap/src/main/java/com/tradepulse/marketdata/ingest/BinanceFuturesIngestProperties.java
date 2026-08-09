package com.tradepulse.marketdata.ingest;

import java.time.Duration;

import org.springframework.boot.context.properties.ConfigurationProperties;

@ConfigurationProperties(prefix = "tradepulse.binance-futures-ingest")
public record BinanceFuturesIngestProperties(String secret, Duration maxClockSkew) {

    public BinanceFuturesIngestProperties {
        if (secret == null) {
            secret = "";
        }
        if (maxClockSkew == null || maxClockSkew.isNegative() || maxClockSkew.isZero()) {
            maxClockSkew = Duration.ofMinutes(5);
        }
    }
}
