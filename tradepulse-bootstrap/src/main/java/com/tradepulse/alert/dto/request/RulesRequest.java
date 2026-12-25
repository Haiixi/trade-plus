package com.tradepulse.alert.dto.request;

import java.util.List;

/** 批量替换提醒规则。 */
public record RulesRequest(List<RuleItem> rules) {

    public record RuleItem(
            String eventType,
            String level,
            List<String> channelPublicIds,
            Integer silenceSeconds,
            Integer aggregateSeconds,
            Boolean enabled) {
    }
}
