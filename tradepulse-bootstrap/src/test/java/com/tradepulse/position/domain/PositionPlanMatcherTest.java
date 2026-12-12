package com.tradepulse.position.domain;

import static org.assertj.core.api.Assertions.assertThat;

import java.math.BigDecimal;
import java.util.List;

import org.junit.jupiter.api.Test;

import com.tradepulse.paper.domain.Position;

/** 持仓计划匹配：方向一致，优先同一资金桶；方向缺失按多头；都不匹配返回空。 */
class PositionPlanMatcherTest {

    private static final long ACCOUNT_ID = 5L;
    private static final String INSTRUMENT = "BINANCE:SPOT:ETHUSDT";

    @Test
    void skipsPlanOfDifferentDirection() {
        Position longRow = position("LONG", null);
        PositionPlan shortPlan = plan("SHORT", null);

        assertThat(PositionPlanMatcher.latestFor(List.of(shortPlan), longRow)).isEmpty();
    }

    @Test
    void prefersPlanOfSameAllocation() {
        Position longRow = position("LONG", 2L);
        PositionPlan newestOtherBucket = plan("LONG", 1L);
        PositionPlan sameBucket = plan("LONG", 2L);

        assertThat(PositionPlanMatcher.latestFor(List.of(newestOtherBucket, sameBucket), longRow))
                .containsSame(sameBucket);
    }

    @Test
    void fallsBackToLatestOfSameDirectionWithoutSameBucket() {
        Position longRow = position("LONG", 2L);
        PositionPlan newestSameDirection = plan("LONG", null);
        PositionPlan olderSameDirection = plan("LONG", 3L);

        assertThat(PositionPlanMatcher.latestFor(List.of(newestSameDirection, olderSameDirection), longRow))
                .containsSame(newestSameDirection);
    }

    @Test
    void missingSideIsTreatedAsLong() {
        Position longRow = position("LONG", null);
        PositionPlan planWithoutSide = plan(null, null);

        assertThat(PositionPlanMatcher.latestFor(List.of(planWithoutSide), longRow))
                .containsSame(planWithoutSide);
    }

    @Test
    void returnsEmptyWhenNothingMatches() {
        Position shortRow = position("SHORT", 1L);
        PositionPlan longPlan = plan("LONG", 1L);
        PositionPlan longPlanOtherBucket = plan("LONG", 2L);

        assertThat(PositionPlanMatcher.latestFor(List.of(longPlan, longPlanOtherBucket), shortRow)).isEmpty();
        assertThat(PositionPlanMatcher.latestFor(List.of(), shortRow)).isEmpty();
    }

    private static Position position(String direction, Long allocationId) {
        Position position = new Position(
                ACCOUNT_ID, INSTRUMENT, new BigDecimal("1"), new BigDecimal("100"), null);
        position.setDirection(direction);
        position.setAllocationId(allocationId);
        return position;
    }

    private static PositionPlan plan(String side, Long allocationId) {
        String input = side == null
                ? "{\"period\":\"POSITION\"}"
                : "{\"side\":\"" + side + "\",\"period\":\"POSITION\"}";
        PositionPlan plan = PositionPlan.draft(
                ACCOUNT_ID, ACCOUNT_ID, INSTRUMENT, "PRICE", input, "{\"qty\":\"1\"}", "{\"allowed\":true}");
        plan.setAllocationId(allocationId);
        return plan;
    }
}
