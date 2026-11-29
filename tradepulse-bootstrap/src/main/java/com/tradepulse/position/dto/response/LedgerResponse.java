package com.tradepulse.position.dto.response;

import java.util.List;
import java.util.Map;

/** 分仓账本：逐笔持仓的层级、名义与风险归因（设计 §5.3 / §4.11.7）。 */
public record LedgerResponse(
        String accountPublicId,
        String equity,
        List<Row> rows,
        Map<String, String> totalsByLayer) {

    public record Row(
            String positionPublicId,
            String instrumentId,
            String layer,
            String quantity,
            String markPrice,
            String notional,
            String riskAmount,
            String riskPct,
            String period) {
    }
}
