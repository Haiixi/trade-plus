package com.tradepulse.alert.service;

import java.util.List;

import org.springframework.data.domain.PageRequest;
import org.springframework.scheduling.annotation.Scheduled;
import org.springframework.stereotype.Component;
import org.springframework.transaction.annotation.Transactional;

import com.tradepulse.alert.domain.AlertCursor;
import com.tradepulse.alert.domain.AlertEvent;
import com.tradepulse.alert.domain.AlertLevel;
import com.tradepulse.alert.repo.AlertCursorRepository;
import com.tradepulse.strategy.domain.Signal;
import com.tradepulse.strategy.repo.SignalRepository;
import com.tradepulse.strategy.repo.StrategyRepository;

import lombok.RequiredArgsConstructor;
import lombok.extern.slf4j.Slf4j;

/**
 * 信号轮询器：按 id 游标增量扫描 {@code signals}，把新信号转成 {@code SIGNAL_CREATED} 提醒。
 *
 * <p>轮询而非监听 pg_notify：好处是不依赖写入方改造、可回放补发；代价是延迟（默认 30 秒）。
 * 游标持久化在 {@code alert_cursors}，进程重启不会重复推送。
 */
@Component
@RequiredArgsConstructor
@Slf4j
public class SignalAlertPoller {

    static final String CURSOR_NAME = "signals.last_id";
    private static final int BATCH = 100;

    private final SignalRepository signalRepository;
    private final StrategyRepository strategyRepository;
    private final AlertCursorRepository cursorRepository;
    private final AlertEventService eventService;

    @Scheduled(fixedDelayString = "${tradepulse.alerts.signal-poll-millis:30000}")
    @Transactional
    public void poll() {
        AlertCursor cursor = cursorRepository.findById(CURSOR_NAME)
                .orElseGet(() -> cursorRepository.save(AlertCursor.of(CURSOR_NAME)));
        List<Signal> signals = signalRepository.findByIdGreaterThanOrderByIdAsc(
                cursor.getLastId(), PageRequest.of(0, BATCH));
        if (signals.isEmpty()) {
            return;
        }
        for (Signal signal : signals) {
            cursor.advance(signal.getId());
            Long userId = ownerOf(signal);
            if (userId == null) {
                continue;
            }
            String title = signal.getSide() + " · " + signal.getInstrumentId()
                    + " " + signal.getBarInterval();
            String body = "策略 #" + signal.getStrategyId()
                    + " 在 " + signal.getBarTime() + " 发出 " + signal.getSide() + " 信号";
            AlertEvent event = eventService.publish(
                    userId,
                    "SIGNAL_CREATED",
                    AlertLevel.INFO,
                    title,
                    body,
                    "{\"signalId\":" + signal.getId()
                            + ",\"instrumentId\":\"" + signal.getInstrumentId() + "\""
                            + ",\"interval\":\"" + signal.getBarInterval() + "\"}",
                    "signal:" + signal.getStrategyId() + ":" + signal.getInstrumentId()
                            + ":" + signal.getBarInterval() + ":" + signal.getBarTime());
            log.debug("信号提醒 #{} → event {} ({})", signal.getId(), event.getId(), event.getStatus());
        }
        cursorRepository.save(cursor);
    }

    private Long ownerOf(Signal signal) {
        if (signal.getStrategyId() == null) {
            return null;
        }
        return strategyRepository.findById(signal.getStrategyId())
                .map(strategy -> strategy.getUserId())
                .orElse(null);
    }
}
