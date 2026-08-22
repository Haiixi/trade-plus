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
}
