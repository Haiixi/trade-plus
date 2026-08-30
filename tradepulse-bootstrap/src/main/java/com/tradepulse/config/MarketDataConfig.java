package com.tradepulse.config;

import org.springframework.context.annotation.Bean;
import org.springframework.context.annotation.Configuration;
import org.springframework.scheduling.annotation.EnableAsync;
import org.springframework.scheduling.annotation.EnableScheduling;
import org.springframework.web.client.RestClient;

@Configuration
@EnableAsync
@EnableScheduling
public class MarketDataConfig {

    @Bean
    RestClient binanceRestClient(TradePulseProperties properties) {
        return RestClient.builder().baseUrl(properties.marketdata().binanceRestBaseUrl()).build();
    }

    @Bean
    RestClient binanceFuturesRestClient(TradePulseProperties properties) {
        return RestClient.builder()
                .baseUrl(properties.marketdata().binanceFuturesRestBaseUrl())
                .build();
    }

    @Bean
    RestClient okxRestClient(TradePulseProperties properties) {
        return RestClient.builder().baseUrl(properties.marketdata().okxRestBaseUrl()).build();
    }

    @Bean
    RestClient sinaKlineRestClient(TradePulseProperties properties) {
        return RestClient.builder()
                .baseUrl(properties.marketdata().sinaKlineBaseUrl())
                .defaultHeader(
                        "User-Agent",
                        "Mozilla/5.0 (compatible; TradePulse/1.0; +https://tradepulse.local)")
                .build();
    }

    @Bean
    RestClient eastMoneyKlineRestClient(TradePulseProperties properties) {
        return RestClient.builder()
                .baseUrl(properties.marketdata().eastMoneyKlineBaseUrl())
                .defaultHeader(
                        "User-Agent",
                        "Mozilla/5.0 (compatible; TradePulse/1.0; +https://tradepulse.local)")
                .defaultHeader("Referer", "https://quote.eastmoney.com/")
                .build();
    }
}
