package com.tradepulse.account.dto.response;

import java.time.Instant;
import java.util.UUID;

/**
 * 冻结账户响应（需求 §4.3）：字段与 {@link AccountView} 一致，另附本次冻结撤销的
 * 模拟挂单数（cancelledOrders）与未动的实盘挂单数（liveOpenOrders）。
 */
public record FreezeAccountResponse(
        UUID publicId,
        String name,
        String category,
        String mode,
        String status,
        String assetClass,
        String currency,
        String cash,
        String venue,
        String balanceSource,
        String notes,
        boolean testAccount,
        Instant frozenAt,
        String frozenReason,
        String authStatus,
        Instant authVerifiedAt,
        String authError,
        String allocatedAmount,
        Instant createdAt,
        Instant updatedAt,
        int cancelledOrders,
        int liveOpenOrders) {

    public static FreezeAccountResponse of(AccountView view, int cancelledOrders, int liveOpenOrders) {
        return new FreezeAccountResponse(
                view.publicId(),
                view.name(),
                view.category(),
                view.mode(),
                view.status(),
                view.assetClass(),
                view.currency(),
                view.cash(),
                view.venue(),
                view.balanceSource(),
                view.notes(),
                view.testAccount(),
                view.frozenAt(),
                view.frozenReason(),
                view.authStatus(),
                view.authVerifiedAt(),
                view.authError(),
                view.allocatedAmount(),
                view.createdAt(),
                view.updatedAt(),
                cancelledOrders,
                liveOpenOrders);
    }
}
