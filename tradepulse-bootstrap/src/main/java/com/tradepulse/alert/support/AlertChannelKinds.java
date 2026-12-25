package com.tradepulse.alert.support;

import java.util.Set;

/**
 * 渠道类型单一事实来源（设计 §8）。
 *
 * <p>仅两种飞书类型可投递；EMAIL / SMS 为存量类型：库里的历史行仍可读、
 * 可被规则选中时走兜底提示，但应用层不再允许新增或改为此类型。
 * WECOM_GROUP 已下线：新增/修改直接 400，存量行投递时安全忽略（不计失败）。
 * 数据库 CHECK 约束保持五类——收窄会校验存量行导致迁移失败，停用后的存量行仍需合法。
 */
public final class AlertChannelKinds {

    /** 新增/改为不支持类型时的统一拒绝文案（EMAIL / SMS 走此兜底）。 */
    public static final String UNSUPPORTED_KIND_MESSAGE =
            "渠道类型仅支持 FEISHU_WEBHOOK / FEISHU_APP"
                    + "（EMAIL / SMS 暂无投递实现，已停止新增；企业微信已下线）";

    /** 投递兜底提示（EMAIL / SMS 存量行仍可能被规则选中或被测试发送）。 */
    public static final String DELIVERY_UNSUPPORTED_MESSAGE =
            "暂无投递实现，请改用飞书渠道";

    /** 企业微信已下线的统一拒绝文案。 */
    public static final String WECOM_RETIRED_MESSAGE =
            "企业微信已下线，请改用飞书自定义机器人或飞书自建应用";

    private static final Set<String> SUPPORTED =
            Set.of("FEISHU_WEBHOOK", "FEISHU_APP");

    private static final Set<String> RETIRED_KINDS = Set.of("WECOM_GROUP");

    private AlertChannelKinds() {
    }

    /** 是否属于支持投递的类型（归一化：去首尾空格、转大写）。 */
    public static boolean isSupported(String kind) {
        return kind != null && SUPPORTED.contains(kind.trim().toUpperCase());
    }

    /** 是否属于已下线的类型（归一化同上）。 */
    public static boolean isRetired(String kind) {
        return kind != null && RETIRED_KINDS.contains(kind.trim().toUpperCase());
    }

    /** 支持投递的类型集合。 */
    public static Set<String> supported() {
        return SUPPORTED;
    }
}
