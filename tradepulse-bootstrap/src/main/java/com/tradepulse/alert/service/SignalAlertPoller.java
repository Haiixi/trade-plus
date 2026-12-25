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
import com.tradepulse.alert.support.AlertTexts;
import com.tradepulse.strategy.domain.Signal;
import com.tradepulse.strategy.domain.Strategy;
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
            Strategy strategy = ownerOf(signal);
            if (strategy == null || strategy.getUserId() == null) {
                continue;
            }
            // 需求 §16.7：标题全中文——方向中文、标的用短码，不暴露内部编码
            String title = AlertTexts.sideZh(signal.getSide()) + " · " + AlertTexts.shortSymbol(signal.getInstrumentId())
                    + " " + signal.getBarInterval();
            // 需求 §16.7：正文给人话——策略名（无名兜底「未命名策略」）+ 中文方向
            String strategyName = strategy.getName() == null || strategy.getName().isBlank()
                    ? "未命名策略"
                    : strategy.getName();
            String body = "策略「" + strategyName + "」在 " + signal.getBarTime()
                    + " 发出 " + AlertTexts.sideZh(signal.getSide()) + "信号";
            AlertEvent event = eventService.publish(
                    strategy.getUserId(),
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

    private Strategy ownerOf(Signal signal) {
        if (signal.getStrategyId() == null) {
            return null;
        }
        return strategyRepository.findById(signal.getStrategyId()).orElse(null);
    }
}
