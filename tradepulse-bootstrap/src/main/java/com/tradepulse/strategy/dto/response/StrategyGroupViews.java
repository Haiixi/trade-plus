package com.tradepulse.strategy.dto.response;

import java.util.List;
import java.util.UUID;

/** B35：多周期策略组视图（执行 / MTF / HTF 三槽）。 */
public final class StrategyGroupViews {

    private StrategyGroupViews() {
    }

    public record Member(
            String timeframeRole,
            UUID strategyPublicId,
            String name,
            String strategyRole,
            String interval,
            String status) {
    }

    public record Group(
            String group,
            boolean complete,
            List<Member> members) {
    }

    public record GroupList(List<Group> items) {
    }
}
