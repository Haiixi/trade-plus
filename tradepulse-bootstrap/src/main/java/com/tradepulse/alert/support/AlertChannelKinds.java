package com.tradepulse.alert.support;

import java.util.Set;

/**
 * 渠道类型单一事实来源（设计 §8）。
 *
 * <p>当前仅三种类型有投递实现；EMAIL / SMS 为存量类型：库里的历史行仍可读、
 * 可被规则选中时走兜底提示，但应用层不再允许新增或改为此类型
 * （数据库 CHECK 约束保持五类，收窄会在校验存量行时失败）。
 */
public final class AlertChannelKinds {

    /** 新增/改为不支持类型时的统一拒绝文案。 */
    public static final String UNSUPPORTED_KIND_MESSAGE =
            "渠道类型仅支持 FEISHU_WEBHOOK / FEISHU_APP / WECOM_GROUP"
                    + "（EMAIL / SMS 暂无投递实现，已停止新增）";

    /** 投递兜底提示（存量行仍可能被规则选中或被测试发送）。 */
    public static final String DELIVERY_UNSUPPORTED_MESSAGE =
            "暂无投递实现，请改用飞书或企业微信渠道";

    private static final Set<String> SUPPORTED =
            Set.of("FEISHU_WEBHOOK", "FEISHU_APP", "WECOM_GROUP");

    private AlertChannelKinds() {
    }

    /** 是否属于支持投递的类型（归一化：去首尾空格、转大写）。 */
    public static boolean isSupported(String kind) {
        return kind != null && SUPPORTED.contains(kind.trim().toUpperCase());
    }

    /** 支持投递的类型集合。 */
    public static Set<String> supported() {
        return SUPPORTED;
    }
}
