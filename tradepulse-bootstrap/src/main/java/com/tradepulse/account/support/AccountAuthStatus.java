package com.tradepulse.account.support;

import com.tradepulse.exchange.domain.Connection;
import com.tradepulse.paper.domain.Account;

/**
 * 账户授权状态口径（需求 §3.7 / §3.8）：仅实盘币圈账户有授权状态，取绑定连接的
 * 状态（PENDING / ACTIVE / INVALID）；未绑定连接为 UNCONFIGURED；其余账户为 null。
 */
public final class AccountAuthStatus {

    public static final String UNCONFIGURED = "UNCONFIGURED";

    private AccountAuthStatus() {
    }

    /** 实盘币圈账户：mode=LIVE 且 category=CRYPTO。 */
    public static boolean isLiveCrypto(Account account) {
        return "LIVE".equals(account.getMode()) && Account.CATEGORY_CRYPTO.equals(account.getCategory());
    }

    /**
     * 授权状态：非实盘币圈账户为 null；未绑定连接为 UNCONFIGURED；
     * 已绑定为连接自身状态（PENDING / ACTIVE / INVALID）。
     */
    public static String statusOf(Account account, Connection connection) {
        if (!isLiveCrypto(account)) {
            return null;
        }
        return connection == null ? UNCONFIGURED : connection.getStatus();
    }
}
