package com.tradepulse.alert.support;

import static org.assertj.core.api.Assertions.assertThat;

import org.junit.jupiter.api.Test;

/** 渠道类型单一事实来源：三类支持投递；EMAIL / SMS 等存量类型只读不新增。 */
class AlertChannelKindsTest {

    @Test
    void supportedKinds_areExactlyTheThreeDeliveryKinds() {
        assertThat(AlertChannelKinds.supported())
                .containsExactlyInAnyOrder("FEISHU_WEBHOOK", "FEISHU_APP", "WECOM_GROUP");
        assertThat(AlertChannelKinds.isSupported("FEISHU_WEBHOOK")).isTrue();
        assertThat(AlertChannelKinds.isSupported("FEISHU_APP")).isTrue();
        assertThat(AlertChannelKinds.isSupported("WECOM_GROUP")).isTrue();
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
        assertThat(AlertChannelKinds.isSupported("wecom_group")).isTrue();
        assertThat(AlertChannelKinds.isSupported(" email ")).isFalse();
    }
}
