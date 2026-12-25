package com.tradepulse.alert.support;

import static org.assertj.core.api.Assertions.assertThat;

import org.junit.jupiter.api.Test;

/** 渠道类型单一事实来源：两类飞书可投递；EMAIL / SMS 只读不新增；WECOM_GROUP 已下线。 */
class AlertChannelKindsTest {

    @Test
    void supportedKinds_areExactlyTheTwoFeishuKinds() {
        assertThat(AlertChannelKinds.supported())
                .containsExactlyInAnyOrder("FEISHU_WEBHOOK", "FEISHU_APP");
        assertThat(AlertChannelKinds.isSupported("FEISHU_WEBHOOK")).isTrue();
        assertThat(AlertChannelKinds.isSupported("FEISHU_APP")).isTrue();
        assertThat(AlertChannelKinds.isSupported("WECOM_GROUP")).isFalse();
    }

    @Test
    void legacyAndUnknownKinds_areNotSupported() {
        assertThat(AlertChannelKinds.isSupported("EMAIL")).isFalse();
        assertThat(AlertChannelKinds.isSupported("SMS")).isFalse();
        assertThat(AlertChannelKinds.isSupported("WECHAT_MP")).isFalse();
        assertThat(AlertChannelKinds.isSupported(null)).isFalse();
        assertThat(AlertChannelKinds.isSupported("")).isFalse();
        assertThat(AlertChannelKinds.isSupported("   ")).isFalse();
    }

    /** 大小写与首尾空格归一化后再判断。 */
    @Test
    void isSupported_normalizesCaseAndWhitespace() {
        assertThat(AlertChannelKinds.isSupported(" feishu_webhook ")).isTrue();
        assertThat(AlertChannelKinds.isSupported("Feishu_App")).isTrue();
        assertThat(AlertChannelKinds.isSupported("wecom_group")).isFalse();
        assertThat(AlertChannelKinds.isSupported(" email ")).isFalse();
    }

    /** 仅 WECOM_GROUP 属于已下线类型，归一化规则与 isSupported 一致。 */
    @Test
    void isRetired_onlyWecomGroup() {
        assertThat(AlertChannelKinds.isRetired(" wecom_group ")).isTrue();
        assertThat(AlertChannelKinds.isRetired("Wecom_Group")).isTrue();
        assertThat(AlertChannelKinds.isRetired("FEISHU_WEBHOOK")).isFalse();
        assertThat(AlertChannelKinds.isRetired("FEISHU_APP")).isFalse();
        assertThat(AlertChannelKinds.isRetired("EMAIL")).isFalse();
        assertThat(AlertChannelKinds.isRetired(null)).isFalse();
    }
}
