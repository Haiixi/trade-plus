package com.tradepulse.marketdata.ws;

import static org.mockito.ArgumentMatchers.argThat;
import static org.mockito.Mockito.timeout;
import static org.mockito.Mockito.verify;
import static org.mockito.Mockito.when;

import java.math.BigDecimal;
import java.time.Instant;
import java.util.UUID;

import org.junit.jupiter.api.AfterEach;
import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.transaction.PlatformTransactionManager;
import org.springframework.transaction.support.TransactionTemplate;
import org.springframework.web.socket.TextMessage;
import org.springframework.web.socket.WebSocketSession;

import com.tradepulse.marketdata.domain.Candle;
import com.tradepulse.marketdata.repo.CandleRepository;
import com.tradepulse.marketdata.support.CandleNotifyPublisher;

import org.mockito.Mockito;

/**
 * End-to-end check of the notify chain: committed candle write → pg_notify(candle_updated) →
 * {@link CandleNotifyListener} → {@link CandlePushService} → subscribed WS session.
 */
@SpringBootTest(properties = "tradepulse.marketdata.candle-notify-listener.enabled=true")
class CandleNotifyListenerApiTest {

    @Autowired
    private CandleNotifyListener listener;

    @Autowired
    private CandlePushService candlePushService;

    @Autowired
    private CandleNotifyPublisher publisher;

    @Autowired
    private CandleRepository candleRepository;

    @Autowired
    private PlatformTransactionManager transactionManager;

    private WebSocketSession session;
    private String instrumentId;

    @AfterEach
    void cleanup() {
        if (session != null) {
            candlePushService.removeSession(session);
        }
        if (instrumentId != null) {
            candleRepository
                    .findByInstrumentIdAndBarIntervalOrderByOpenTimeAsc(instrumentId, "1d")
                    .forEach(candleRepository::delete);
        }
    }

    @Test
    void committedCandleWriteIsPushedToSubscribedSession() throws Exception {
        awaitListenerReady();
        instrumentId = "TEST:SPOT:WSNOTIFY" + UUID.randomUUID().toString().substring(0, 8);
        session = Mockito.mock(WebSocketSession.class);
        when(session.getId()).thenReturn("notify-test-session");
        when(session.isOpen()).thenReturn(true);
        candlePushService.subscribe(session, new SubscriptionKey(instrumentId, "1d"));

        TransactionTemplate transactionTemplate = new TransactionTemplate(transactionManager);
        Instant openTime = Instant.parse("2026-08-22T00:00:00Z");
        transactionTemplate.executeWithoutResult(
                status -> {
                    Candle candle =
                            new Candle(
                                    instrumentId,
                                    "TEST",
                                    "1d",
                                    openTime,
                                    new BigDecimal("100"),
                                    new BigDecimal("110"),
                                    new BigDecimal("90"),
                                    new BigDecimal("105"),
                                    new BigDecimal("42"),
                                    "CSV_IMPORT",
                                    Instant.now(),
                                    Instant.now());
                    candleRepository.save(candle);
                    publisher.publishAfterCommit(instrumentId, "1d", openTime);
                });

        verify(session, timeout(20_000))
                .sendMessage(
                        argThat(
                                (TextMessage message) ->
                                        message != null
                                                && message.getPayload().contains(instrumentId)
                                                && message.getPayload().contains("\"type\":\"candle\"")));
    }

    private void awaitListenerReady() throws InterruptedException {
        for (int i = 0; i < 100 && !listener.isListening(); i++) {
            Thread.sleep(100L);
        }
        if (!listener.isListening()) {
            throw new IllegalStateException("candle_updated listener did not become ready");
        }
    }
}
