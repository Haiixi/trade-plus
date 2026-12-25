package com.tradepulse.trade.dto.response;

import java.util.List;
import java.util.UUID;

/** 批量恢复（需求 §6 Q-7）：resumed 为成功恢复数；failed 带每个失败交易的开启校验失败项。 */
public record ResumeByReasonResponse(
        int resumed,
        List<FailedTask> failed) {

    /** 恢复失败的单个交易及其开启校验失败项。 */
    public record FailedTask(UUID publicId, List<EnableTradeTaskResponse.Failure> failures) {
    }
}
