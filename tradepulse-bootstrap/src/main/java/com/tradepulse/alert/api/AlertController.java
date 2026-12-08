package com.tradepulse.alert.api;

import java.util.ArrayList;
import java.util.List;
import java.util.Map;

import org.springframework.http.HttpStatus;
import org.springframework.http.ResponseEntity;
import org.springframework.security.core.annotation.AuthenticationPrincipal;
import org.springframework.web.bind.annotation.DeleteMapping;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.PatchMapping;
import org.springframework.web.bind.annotation.PathVariable;
import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.PutMapping;
import org.springframework.web.bind.annotation.RequestBody;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RequestParam;
import org.springframework.web.bind.annotation.RestController;

import com.tradepulse.alert.domain.AlertChannel;
import com.tradepulse.alert.domain.AlertEvent;
import com.tradepulse.alert.domain.AlertLevel;
import com.tradepulse.alert.dto.request.ChannelRequest;
import com.tradepulse.alert.dto.request.RulesRequest;
import com.tradepulse.alert.dto.response.AlertViews;
import com.tradepulse.alert.service.AlertChannelCrypto;
import com.tradepulse.alert.service.AlertConfigService;
import com.tradepulse.alert.service.AlertEventDetailService;
import com.tradepulse.alert.service.AlertEventQueryService;
import com.tradepulse.alert.service.AlertEventService;
import com.tradepulse.alert.support.AlertChannelKinds;
import com.tradepulse.alert.support.AlertTexts;
import com.tradepulse.auth.security.AuthUserPrincipal;
import com.tradepulse.exchange.crypto.SecretCrypto;
import com.tradepulse.web.ApiException;
import com.tradepulse.web.ErrorCode;

import lombok.RequiredArgsConstructor;

/** 提醒渠道、规则与站内信（设计 API §6）。 */
@RestController
@RequestMapping("/api/v1")
@RequiredArgsConstructor
public class AlertController {

    private static final int MASK_HEAD = 8;
    private static final int MASK_TAIL = 4;

    private final AlertConfigService configService;
    private final AlertEventService eventService;
    private final AlertEventQueryService queryService;
    private final AlertEventDetailService detailService;
    private final AlertChannelCrypto channelCrypto;

    @GetMapping("/alert-channels")
    public ResponseEntity<List<AlertViews.Channel>> channels(
            @AuthenticationPrincipal AuthUserPrincipal principal) {
        return ResponseEntity.ok(configService.channels(principal.getUserId()).stream()
                .map(this::toView)
                .toList());
    }

    @PostMapping("/alert-channels")
    public ResponseEntity<AlertViews.Channel> createChannel(
            @AuthenticationPrincipal AuthUserPrincipal principal,
            @RequestBody ChannelRequest request) {
        return ResponseEntity.ok(toView(configService.createChannel(principal.getUserId(), request)));
    }

    @PatchMapping("/alert-channels/{publicId}")
    public ResponseEntity<AlertViews.Channel> updateChannel(
            @AuthenticationPrincipal AuthUserPrincipal principal,
            @PathVariable String publicId,
            @RequestBody ChannelRequest request) {
        return ResponseEntity.ok(toView(
                configService.updateChannel(principal.getUserId(), publicId, request)));
    }

    @DeleteMapping("/alert-channels/{publicId}")
    public ResponseEntity<Void> deleteChannel(
            @AuthenticationPrincipal AuthUserPrincipal principal,
            @PathVariable String publicId) {
        configService.deleteChannel(principal.getUserId(), publicId);
        return ResponseEntity.noContent().build();
    }

    @PostMapping("/alert-channels/{publicId}/test")
    public ResponseEntity<Map<String, String>> testChannel(
            @AuthenticationPrincipal AuthUserPrincipal principal,
            @PathVariable String publicId,
            @RequestBody(required = false) Map<String, String> body) {
        AlertChannel channel = configService.requireChannel(principal.getUserId(), publicId);
        // 已下线渠道（企业微信）不下发、不返回结果，直接 400 提示迁移
        if (AlertChannelKinds.isRetired(channel.getKind())) {
            throw new ApiException(
                    ErrorCode.VALIDATION_ERROR,
                    HttpStatus.BAD_REQUEST,
                    AlertChannelKinds.WECOM_RETIRED_MESSAGE)
                    .withMessageZh(AlertChannelKinds.WECOM_RETIRED_MESSAGE);
        }
        String status = eventService.testChannel(channel, body == null ? null : body.get("text"));
        return ResponseEntity.ok(Map.of("status", status));
    }

    @GetMapping("/alert-rules")
    public ResponseEntity<List<AlertViews.Rule>> rules(
            @AuthenticationPrincipal AuthUserPrincipal principal) {
        return ResponseEntity.ok(configService.rules(principal.getUserId()).stream()
                .map(AlertController::toView)
                .toList());
    }

    @PutMapping("/alert-rules")
    public ResponseEntity<List<AlertViews.Rule>> replaceRules(
            @AuthenticationPrincipal AuthUserPrincipal principal,
            @RequestBody RulesRequest request) {
        return ResponseEntity.ok(configService.replaceRules(principal.getUserId(), request).stream()
                .map(AlertController::toView)
                .toList());
    }

    /** 提醒事件列表（需求 §16.7）：组合筛选 + 分页 + total / unreadCount / 分面 + 理由详情（API §14）。 */
    @GetMapping("/alert-events")
    public ResponseEntity<AlertViews.EventList> events(
            @AuthenticationPrincipal AuthUserPrincipal principal,
            @RequestParam(defaultValue = "false") boolean unread,
            @RequestParam(required = false) String level,
            @RequestParam(required = false) String eventType,
            @RequestParam(required = false) String market,
            @RequestParam(required = false) String instrumentId,
            @RequestParam(required = false) String from,
            @RequestParam(required = false) String to,
            @RequestParam(required = false) String q,
            @RequestParam(defaultValue = "0") int page,
            @RequestParam(defaultValue = "20") int size) {
        AlertEventQueryService.Filter filter = AlertEventQueryService.parse(
                principal.getUserId(),
                unread,
                level,
                eventType,
                market,
                instrumentId,
                from,
                to,
                q,
                page,
                size);
        AlertEventQueryService.ResultPage result = queryService.search(filter);
        List<AlertViews.Detail> details = detailService.details(result.items());
        List<AlertViews.Event> items = new ArrayList<>(result.items().size());
        for (int i = 0; i < result.items().size(); i++) {
            items.add(toView(result.items().get(i), details.get(i)));
        }
        return ResponseEntity.ok(new AlertViews.EventList(
                items,
                result.page(),
                result.size(),
                result.total(),
                result.unreadCount(),
                result.facets()));
    }

    @GetMapping("/alert-events/unread-count")
    public ResponseEntity<Map<String, Long>> unreadCount(
            @AuthenticationPrincipal AuthUserPrincipal principal) {
        return ResponseEntity.ok(Map.of("unread", eventService.unreadCount(principal.getUserId())));
    }

    @PostMapping("/alert-events/{publicId}/read")
    public ResponseEntity<AlertViews.Event> markRead(
            @AuthenticationPrincipal AuthUserPrincipal principal,
            @PathVariable String publicId) {
        return ResponseEntity.ok(toView(eventService.markRead(principal.getUserId(), publicId)));
    }

    @PostMapping("/alert-events/read-all")
    public ResponseEntity<Map<String, Integer>> markAllRead(
            @AuthenticationPrincipal AuthUserPrincipal principal) {
        return ResponseEntity.ok(Map.of("updated", eventService.markAllRead(principal.getUserId())));
    }

    /** 手工触发一条事件（联调/演示用；生产由信号/成交/风控事件驱动）。 */
    @PostMapping("/alert-events/test-publish")
    public ResponseEntity<AlertViews.Event> testPublish(
            @AuthenticationPrincipal AuthUserPrincipal principal,
            @RequestBody Map<String, String> body) {
        AlertEvent event = eventService.publish(
                principal.getUserId(),
                body.getOrDefault("eventType", "SIGNAL_CREATED"),
                AlertLevel.parse(body.get("level")),
                body.getOrDefault("title", "测试提醒"),
                body.getOrDefault("body", "这是一条手工触发的提醒"),
                body.get("payload"),
                body.get("eventKey"));
        return ResponseEntity.ok(toView(event));
    }

    /** 列表/详情只返回脱敏后的配置：先解密再掩码；解密失败时该渠道降级显示，不影响整个列表。 */
    private AlertViews.Channel toView(AlertChannel channel) {
        String masked;
        try {
            masked = mask(channelCrypto.openForUse(channel.getConfig()));
        } catch (SecretCrypto.CryptoException ex) {
            masked = "***（配置无法解密）";
        }
        return new AlertViews.Channel(
                channel.getPublicId().toString(),
                channel.getKind(),
                channel.getName(),
                channel.isEnabled(),
                masked,
                AlertChannelKinds.isSupported(channel.getKind()));
    }

    private static AlertViews.Rule toView(com.tradepulse.alert.domain.AlertRule rule) {
        return new AlertViews.Rule(
                rule.getPublicId().toString(),
                rule.getEventType(),
                rule.getLevel(),
                rule.getChannelPublicIds(),
                rule.getSilenceSeconds(),
                rule.getAggregateSeconds(),
                rule.isEnabled());
    }

    private static AlertViews.Event toView(AlertEvent event) {
        return toView(event, null);
    }

    /**
     * 列表项带理由详情；详情读取时组装、不落库（API §14.2）。
     * 标题是落库文本，历史行不改——读取时按已知的历史格式改写为中文（需求 §16.7），其余原样。
     * 2026-12-08 再套一层 {@link AlertTexts#humanizeCodes}：历史标题 / 正文里残留的原始记号
     * （LOW/MEDIUM/HIGH、周期档、{@code R:R}、{@code 1.5x}）一并人话化——只改读取视图，
     * 落库文本不动。
     */
    private static AlertViews.Event toView(AlertEvent event, AlertViews.Detail detail) {
        return new AlertViews.Event(
                event.getPublicId().toString(),
                event.getEventType(),
                event.getLevel(),
                AlertTexts.humanizeCodes(AlertTexts.humanizeTitle(event.getTitle())),
                AlertTexts.humanizeCodes(event.getBody()),
                event.getStatus(),
                event.getAttempts(),
                event.getDeliveryNote(),
                event.getAggregatedCount(),
                event.getReadAt() == null ? null : event.getReadAt().toString(),
                event.getCreatedAt() == null ? null : event.getCreatedAt().toString(),
                event.getInstrumentId(),
                event.getAssetClass(),
                detail);
    }

    private static String mask(String config) {
        if (config == null || config.isBlank()) {
            return "";
        }
        if (config.length() <= MASK_HEAD + MASK_TAIL) {
            return "***";
        }
        return config.substring(0, MASK_HEAD) + "***" + config.substring(config.length() - MASK_TAIL);
    }
}
