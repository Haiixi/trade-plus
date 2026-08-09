package com.tradepulse.backtest.support;

import java.sql.Connection;
import java.util.UUID;

import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.stereotype.Component;
import org.springframework.transaction.support.TransactionSynchronization;
import org.springframework.transaction.support.TransactionSynchronizationManager;

import lombok.RequiredArgsConstructor;
import lombok.extern.slf4j.Slf4j;

@Component
@RequiredArgsConstructor
@Slf4j
public class BacktestNotifyPublisher {

    private final JdbcTemplate jdbcTemplate;

    public void publishCreated(UUID publicId) {
        String payload = "{\"publicId\":\"" + publicId + "\"}";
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
                                conn.prepareStatement(
                                        "SELECT pg_notify('backtest_job_created', ?)")) {
                            ps.setString(1, payload);
                            ps.execute();
                        }
                        return null;
                    });
        } catch (Exception ex) {
            log.warn("Failed to pg_notify backtest_job_created: {}", ex.getMessage());
        }
    }
}
