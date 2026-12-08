package com.tradepulse.alert.service;

import java.time.Instant;
import java.time.temporal.ChronoUnit;
import java.util.ArrayList;
import java.util.List;
import java.util.UUID;

import org.springframework.http.HttpStatus;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;

import com.tradepulse.alert.domain.AlertChannel;
import com.tradepulse.alert.domain.AlertEvent;
import com.tradepulse.alert.domain.AlertLevel;
import com.tradepulse.alert.domain.AlertRule;
import com.tradepulse.alert.repo.AlertChannelRepository;
import com.tradepulse.alert.repo.AlertEventRepository;
import com.tradepulse.alert.repo.AlertRuleRepository;
import com.tradepulse.web.ApiException;
import com.tradepulse.web.ErrorCode;

import lombok.RequiredArgsConstructor;

/**
 * 提醒事件事实源：去重、静默、规则匹配与分发（设计 §8）。
 *
 * <p>站内信一定落库；外部渠道按规则匹配，失败保留状态供重试与排查。
 */
@Service
@RequiredArgsConstructor
public class AlertEventService {

    public static final int DEFAULT_SILENCE_SECONDS = 300;

    private final AlertEventRepository eventRepository;
    private final AlertRuleRepository ruleRepository;
    private final AlertChannelRepository channelRepository;
    private final AlertDispatcher dispatcher;
    private final AlertEventEnricher enricher;

    @Transactional
    public AlertEvent publish(
            Long userId,
            String eventType,
            AlertLevel level,
            String title,
            String body,
            String payload,
            String eventKey) {
        AlertRule rule = ruleRepository.findByUserIdAndEventType(userId, eventType).orElse(null);
        AlertLevel effectiveLevel = stricter(level, rule == null ? null : rule.levelEnum());
        int silence = rule == null ? DEFAULT_SILENCE_SECONDS : rule.getSilenceSeconds();

        if (eventKey != null && !eventKey.isBlank() && silence > 0) {
            Instant after = Instant.now().minus(silence, ChronoUnit.SECONDS);
            List<AlertEvent> recent = eventRepository
                    .findByUserIdAndEventKeyAndCreatedAtAfterOrderByCreatedAtDesc(userId, eventKey, after);
            if (!recent.isEmpty()) {
                AlertEvent existing = recent.get(0);
                existing.setAggregatedCount(existing.getAggregatedCount() + 1);
                return eventRepository.save(existing);
            }
        }

        AlertEvent event = AlertEvent.of(
                userId,
                eventKey == null ? "" : eventKey,
                eventType,
                effectiveLevel,
                title,
                body,
                payload);
        // 需求 §16.7：所有生产者共用这一落库入口，集中补全标的 / 市场两列（失败不影响写入）
        enricher.enrich(event);
        event = eventRepository.save(event);

        AlertDispatcher.Result result = dispatcher.dispatch(event, channelsFor(userId, rule));
        event.setStatus(result.status());
        event.setAttempts(result.attempts());
        event.setDeliveryNote(result.note());
        return eventRepository.save(event);
    }

    /** 站内信列表：unread 优先过滤，level 可选。 */
    @Transactional(readOnly = true)
    public List<AlertEvent> list(Long userId, boolean unreadOnly, String level, int page, int size) {
        var pageable = org.springframework.data.domain.PageRequest.of(
                Math.max(page, 0), Math.min(Math.max(size, 1), 200));
        if (unreadOnly) {
            return eventRepository.findByUserIdAndReadAtIsNullOrderByCreatedAtDesc(userId, pageable);
        }
        if (level != null && !level.isBlank()) {
            return eventRepository.findByUserIdAndLevelOrderByCreatedAtDesc(
                    userId, level.trim().toUpperCase(), pageable);
        }
        return eventRepository.findByUserIdOrderByCreatedAtDesc(userId, pageable);
    }

    /** 与 list 相同过滤条件下的总数，用于前端分页。 */
    @Transactional(readOnly = true)
    public long total(Long userId, boolean unreadOnly, String level) {
        if (unreadOnly) {
            return eventRepository.countByUserIdAndReadAtIsNull(userId);
        }
        if (level != null && !level.isBlank()) {
            return eventRepository.countByUserIdAndLevel(userId, level.trim().toUpperCase());
        }
        return eventRepository.countByUserId(userId);
    }

    @Transactional(readOnly = true)
    public long unreadCount(Long userId) {
        return eventRepository.countByUserIdAndReadAtIsNull(userId);
    }

    @Transactional
    public AlertEvent markRead(Long userId, String publicId) {
        AlertEvent event = eventRepository
                .findByPublicIdAndUserId(parseUuid(publicId), userId)
                .orElseThrow(() -> new ApiException(
                        ErrorCode.NOT_FOUND, HttpStatus.NOT_FOUND, "提醒事件不存在"));
        if (event.getReadAt() == null) {
            event.setReadAt(Instant.now());
        }
        return eventRepository.save(event);
    }

    @Transactional
    public int markAllRead(Long userId) {
        List<AlertEvent> unread = eventRepository
                .findByUserIdAndReadAtIsNullOrderByCreatedAtDesc(
                        userId, org.springframework.data.domain.PageRequest.of(0, 500));
        Instant now = Instant.now();
        for (AlertEvent event : unread) {
            event.setReadAt(now);
        }
        eventRepository.saveAll(unread);
        return unread.size();
    }

    /** 渠道测试发送：不落事件，直接返回结果。 */
    public String testChannel(AlertChannel channel, String text) {
        return dispatcher.dispatch(
                        AlertEvent.of(
                                channel.getUserId(),
                                "",
                                "CHANNEL_TEST",
                                AlertLevel.INFO,
                                "渠道测试",
                                text == null ? "这是一条测试消息" : text,
                                null),
                        List.of(channel))
                .status();
    }

    private List<AlertChannel> channelsFor(Long userId, AlertRule rule) {
        List<AlertChannel> all = channelRepository.findByUserIdOrderByCreatedAtDesc(userId);
        if (rule == null || rule.getChannelPublicIds() == null || rule.getChannelPublicIds().isBlank()) {
            return all.stream().filter(AlertChannel::isEnabled).toList();
        }
        List<AlertChannel> selected = new ArrayList<>();
        for (String id : rule.getChannelPublicIds().split(",")) {
            if (id.isBlank()) {
                continue;
            }
            channelRepository.findByPublicIdAndUserId(parseUuid(id.trim()), userId)
                    .ifPresent(selected::add);
        }
        return selected;
    }

    private static AlertLevel stricter(AlertLevel requested, AlertLevel ruleLevel) {
        if (ruleLevel == null) {
            return requested == null ? AlertLevel.INFO : requested;
        }
        if (requested == null) {
            return ruleLevel;
        }
        return requested.ordinal() >= ruleLevel.ordinal() ? requested : ruleLevel;
    }

    private static UUID parseUuid(String raw) {
        try {
            return UUID.fromString(raw);
        } catch (IllegalArgumentException | NullPointerException ex) {
            throw new ApiException(ErrorCode.VALIDATION_ERROR, HttpStatus.BAD_REQUEST, "publicId 非法");
        }
    }
}
