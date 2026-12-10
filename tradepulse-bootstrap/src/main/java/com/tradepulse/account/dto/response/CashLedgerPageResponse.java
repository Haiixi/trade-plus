package com.tradepulse.account.dto.response;

import java.time.Instant;
import java.util.List;

/**
 * 账户资金流水分页（需求 §4.4）：时间倒序。amount 为带符号变动额，
 * balanceAfter 为变动后余额。
 */
public record CashLedgerPageResponse(
        List<CashLedgerItem> items,
        int page,
        int size,
        long total) {

    public record CashLedgerItem(
            long id,
            String type,
            String amount,
            String balanceAfter,
            String note,
            Instant createdAt) {}
}
