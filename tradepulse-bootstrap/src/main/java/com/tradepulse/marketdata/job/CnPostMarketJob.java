package com.tradepulse.marketdata.job;

import org.springframework.scheduling.annotation.Scheduled;
import org.springframework.stereotype.Component;

import com.tradepulse.config.TradePulseProperties;

import lombok.RequiredArgsConstructor;
import lombok.extern.slf4j.Slf4j;

@Slf4j
@Component
@RequiredArgsConstructor
public class CnPostMarketJob {

    private final TradePulseProperties properties;

    @Scheduled(cron = "${tradepulse.cn-post-market.cron:0 0 16 * * MON-FRI}")
    public void run() {
        if (!properties.cnPostMarket().enabled()) {
            return;
        }
        log.info("CnPostMarketJob: not implemented");
    }
}
