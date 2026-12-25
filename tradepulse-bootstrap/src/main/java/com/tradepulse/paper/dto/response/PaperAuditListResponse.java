package com.tradepulse.paper.dto.response;

import java.util.List;

/** 模拟盘清理审计分页（需求 §16.6）：按创建时间倒序，只含当前用户。 */
public record PaperAuditListResponse(
        java.util.List<PaperAuditResponse> items, int page, int size, long total) {}
