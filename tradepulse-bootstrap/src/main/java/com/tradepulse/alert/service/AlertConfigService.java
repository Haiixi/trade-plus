package com.tradepulse.alert.service;

import java.util.ArrayList;
import java.util.List;
import java.util.UUID;

import org.springframework.http.HttpStatus;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;

import com.tradepulse.alert.domain.AlertChannel;
import com.tradepulse.alert.domain.AlertRule;
import com.tradepulse.alert.dto.request.ChannelRequest;
import com.tradepulse.alert.dto.request.RulesRequest;
import com.tradepulse.alert.repo.AlertChannelRepository;
import com.tradepulse.alert.repo.AlertRuleRepository;
import com.tradepulse.alert.support.AlertChannelKinds;
import com.tradepulse.web.ApiException;
import com.tradepulse.web.ErrorCode;

import lombok.RequiredArgsConstructor;

/** 渠道与规则的读写（设计 §8）。 */
@Service
@RequiredArgsConstructor
public class AlertConfigService {

    private final AlertChannelRepository channelRepository;
    private final AlertRuleRepository ruleRepository;
    private final AlertChannelCrypto channelCrypto;

    @Transactional(readOnly = true)
    public List<AlertChannel> channels(Long userId) {
        return channelRepository.findByUserIdOrderByCreatedAtDesc(userId);
    }

    @Transactional
    public AlertChannel createChannel(Long userId, ChannelRequest request) {
        String kind = normalizeKind(request.kind());
        if (request.name() == null || request.name().isBlank()) {
            throw bad("渠道名称不能为空");
        }
        if (request.config() == null || request.config().isBlank()) {
            throw bad("渠道配置不能为空");
        }
        // 配置入库即密文（webhook 地址 / appSecret 不落明文）
        AlertChannel channel =
                AlertChannel.of(userId, kind, request.name().trim(), channelCrypto.seal(request.config().trim()));
        if (request.enabled() != null) {
            channel.setEnabled(request.enabled());
        }
        return channelRepository.save(channel);
    }

    @Transactional
    public AlertChannel updateChannel(Long userId, String publicId, ChannelRequest request) {
        AlertChannel channel = requireChannel(userId, publicId);
        // kind 不支持修改；带了非空值时仍校验，拒绝把渠道改成无投递实现的类型（EMAIL / SMS 等）
        if (request.kind() != null && !request.kind().isBlank()) {
            normalizeKind(request.kind());
        }
        if (request.name() != null && !request.name().isBlank()) {
            channel.setName(request.name().trim());
        }
        if (request.config() != null && !request.config().isBlank()) {
            channel.setConfig(channelCrypto.seal(request.config().trim()));
        }
        if (request.enabled() != null) {
            channel.setEnabled(request.enabled());
        }
        channel.touch();
        return channelRepository.save(channel);
    }

    @Transactional
    public void deleteChannel(Long userId, String publicId) {
        channelRepository.delete(requireChannel(userId, publicId));
    }

    @Transactional(readOnly = true)
    public AlertChannel requireChannel(Long userId, String publicId) {
        UUID id;
        try {
            id = UUID.fromString(publicId);
        } catch (IllegalArgumentException | NullPointerException ex) {
            throw bad("publicId 非法");
        }
        return channelRepository.findByPublicIdAndUserId(id, userId)
                .orElseThrow(() -> new ApiException(
                        ErrorCode.NOT_FOUND, HttpStatus.NOT_FOUND, "渠道不存在"));
    }

    @Transactional(readOnly = true)
    public List<AlertRule> rules(Long userId) {
        return ruleRepository.findByUserIdOrderByEventTypeAsc(userId);
    }

    @Transactional
    public List<AlertRule> replaceRules(Long userId, RulesRequest request) {
        if (request == null || request.rules() == null) {
            throw bad("rules 不能为空");
        }
        List<AlertRule> result = new ArrayList<>();
        for (RulesRequest.RuleItem item : request.rules()) {
            if (item.eventType() == null || item.eventType().isBlank()) {
                throw bad("eventType 不能为空");
            }
            String eventType = item.eventType().trim().toUpperCase();
            AlertRule rule = ruleRepository.findByUserIdAndEventType(userId, eventType)
                    .orElseGet(() -> AlertRule.of(
                            userId, eventType, com.tradepulse.alert.domain.AlertLevel.parse(item.level())));
            if (item.level() != null) {
                rule.setLevel(com.tradepulse.alert.domain.AlertLevel.parse(item.level()).name());
            }
            if (item.channelPublicIds() != null) {
                rule.setChannelPublicIds(String.join(",", item.channelPublicIds()));
            }
            if (item.silenceSeconds() != null) {
                rule.setSilenceSeconds(Math.max(0, item.silenceSeconds()));
            }
            if (item.aggregateSeconds() != null) {
                rule.setAggregateSeconds(Math.max(0, item.aggregateSeconds()));
            }
            if (item.enabled() != null) {
                rule.setEnabled(item.enabled());
            }
            result.add(ruleRepository.save(rule));
        }
        return result;
    }

    private static String normalizeKind(String kind) {
        String value = kind == null ? "" : kind.trim().toUpperCase();
        // 已下线类型（企业微信）单独拒绝并给出迁移提示；EMAIL / SMS 走通用兜底
        if (AlertChannelKinds.isRetired(value)) {
            throw bad(AlertChannelKinds.WECOM_RETIRED_MESSAGE);
        }
        if (!AlertChannelKinds.isSupported(value)) {
            throw bad(AlertChannelKinds.UNSUPPORTED_KIND_MESSAGE);
        }
        return value;
    }

    private static ApiException bad(String message) {
        // 调用点传入的 message 均为中文文案，直接透传为中文消息
        return new ApiException(ErrorCode.VALIDATION_ERROR, HttpStatus.BAD_REQUEST, message)
                .withMessageZh(message);
    }
}
