package com.tradepulse.trade.dto.request;

import jakarta.validation.constraints.NotBlank;

/**
 * 批量恢复（需求 §6 冻结联动 Q-7）：恢复某账户下因指定原因暂停的全部交易。
 * reason 目前只支持 ACCOUNT_FROZEN。
 */
public record ResumeByReasonRequest(
        @NotBlank String accountPublicId,
        @NotBlank String reason) {
}
