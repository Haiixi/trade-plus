package com.tradepulse.alert.dto.request;

/** 新建/修改提醒渠道。 */
public record ChannelRequest(String kind, String name, String config, Boolean enabled) {
}
