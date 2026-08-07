package com.tradepulse.marketdata.support;

import java.sql.Connection;
import java.time.Instant;

import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.stereotype.Component;
import org.springframework.transaction.support.TransactionSynchronization;
import org.springframework.transaction.support.TransactionSynchronizationManager;

import lombok.RequiredArgsConstructor;
import lombok.extern.slf4j.Slf4j;

@Component
@RequiredArgsConstructor
@Slf4j
public class CandleNotifyPublisher {

    private final JdbcTemplate jdbcTemplate;

    public void publishAfterCommit(String instrumentId, String interval, Instant openTime) {
        String payload =
                "{\"instrumentId\":\""
                        + instrumentId
                        + "\",\"interval\":\""
                        + interval
                        + "\",\"openTime\":\""
                        + openTime
                        + "\"}";
        if (TransactionSynchronizationManager.isSynchronizationActive()) {
            TransactionSynchronizationManager.registerSynchronization(
                    new TransactionSynchronization() {
                        @Override
                        public void afterCommit() {
                            notifyChannel(payload);
                        }
                    });
        } else {
            notifyChannel(payload);
        }
    }

    private void notifyChannel(String payload) {
        try {
            jdbcTemplate.execute(
                    (Connection conn) -> {
                        try (var ps =
                                conn.prepareStatement("SELECT pg_notify('candle_updated', ?)")) {
                            ps.setString(1, payload);
                            ps.execute();
                        }
                        return null;
                    });
        } catch (Exception ex) {
            log.warn("Failed to pg_notify candle_updated: {}", ex.getMessage());
        }
    }
}
