package com.tradepulse.account.dto.response;

import java.util.List;

/**
 * GET /api/v1/accounts/options 响应（需求 §3.6 / §4.1）：新建账户表单所需的
 * 交易所选项、平台出口 IP 与默认虚拟资金。
 */
public record AccountOptionsResponse(
        List<VenueOption> venues,
        List<String> egressIps,
        String defaultPaperCash,
        boolean aShareOpen,
        boolean liveTradingReady) {

    /** 单个交易所选项：动态出字段（是否要 passphrase）、是否支持平台内校验、指引链接。 */
    public record VenueOption(
            String venue,
            String nameZh,
            String nameEn,
            boolean requiresPassphrase,
            boolean verifySupported,
            String docUrl,
            String helpUrl) {}
}
