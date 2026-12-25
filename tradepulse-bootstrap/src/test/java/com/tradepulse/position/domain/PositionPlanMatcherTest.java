package com.tradepulse.position.domain;

import static org.assertj.core.api.Assertions.assertThat;

import java.math.BigDecimal;
import java.util.List;

import org.junit.jupiter.api.Test;

import com.tradepulse.paper.domain.Position;

/** 持仓计划匹配：交易归属一致、方向一致，优先同一资金桶；方向缺失按多头；都不匹配返回空。 */
class PositionPlanMatcherTest {

    private static final long ACCOUNT_ID = 5L;
    private static final long TRADE_A = 101L;
    private static final long TRADE_B = 202L;
    private static final String INSTRUMENT = "BINANCE:SPOT:ETHUSDT";

    @Test
    void skipsPlanOfDifferentDirection() {
        Position longRow = position("LONG", null, null);
        PositionPlan shortPlan = plan("SHORT", null, null);

        assertThat(PositionPlanMatcher.latestFor(List.of(shortPlan), longRow)).isEmpty();
    }

    @Test
    void prefersPlanOfSameAllocation() {
        Position longRow = position("LONG", 2L, null);
        PositionPlan newestOtherBucket = plan("LONG", 1L, null);
        PositionPlan sameBucket = plan("LONG", 2L, null);

        assertThat(PositionPlanMatcher.latestFor(List.of(newestOtherBucket, sameBucket), longRow))
                .containsSame(sameBucket);
    }

    @Test
    void fallsBackToLatestOfSameDirectionWithoutSameBucket() {
        Position longRow = position("LONG", 2L, null);
        PositionPlan newestSameDirection = plan("LONG", null, null);
        PositionPlan olderSameDirection = plan("LONG", 3L, null);

        assertThat(PositionPlanMatcher.latestFor(List.of(newestSameDirection, olderSameDirection), longRow))
                .containsSame(newestSameDirection);
    }

    @Test
    void missingSideIsTreatedAsLong() {
        Position longRow = position("LONG", null, null);
        PositionPlan planWithoutSide = plan(null, null, null);

        assertThat(PositionPlanMatcher.latestFor(List.of(planWithoutSide), longRow))
                .containsSame(planWithoutSide);
    }

    @Test
    void returnsEmptyWhenNothingMatches() {
        Position shortRow = position("SHORT", 1L, null);
        PositionPlan longPlan = plan("LONG", 1L, null);
        PositionPlan longPlanOtherBucket = plan("LONG", 2L, null);

        assertThat(PositionPlanMatcher.latestFor(List.of(longPlan, longPlanOtherBucket), shortRow)).isEmpty();
        assertThat(PositionPlanMatcher.latestFor(List.of(), shortRow)).isEmpty();
    }

    // —— V66 D3：交易归属必须一致（NULL 安全） ——

    /** 持仓 T1 只匹配 T1 的计划：T2 的计划同桶同方向且更晚也不得借用。 */
    @Test
    void ownedPositionOnlyMatchesPlanOfSameTradeTask() {
        Position positionT1 = position("LONG", 1L, TRADE_A);
        PositionPlan planT1 = plan("LONG", 1L, TRADE_A);
        PositionPlan newerPlanT2 = plan("LONG", 1L, TRADE_B);

        assertThat(PositionPlanMatcher.latestFor(List.of(newerPlanT2, planT1), positionT1))
                .containsSame(planT1);
        assertThat(PositionPlanMatcher.latestFor(List.of(newerPlanT2), positionT1)).isEmpty();
    }

    /** 无归属持仓不匹配任何属于交易的计划，即使方向与桶一致。 */
    @Test
    void unownedPositionDoesNotMatchTradePlan() {
        Position unowned = position("LONG", 1L, null);
        PositionPlan ownedPlan = plan("LONG", 1L, TRADE_A);

        assertThat(PositionPlanMatcher.latestFor(List.of(ownedPlan), unowned)).isEmpty();
    }

    /** 无归属持仓可以匹配同样无交易归属的计划。 */
    @Test
    void unownedPositionMatchesUnownedPlan() {
        Position unowned = position("LONG", 1L, null);
        PositionPlan unownedPlan = plan("LONG", 1L, null);
        PositionPlan ownedNewer = plan("LONG", 1L, TRADE_A);

        assertThat(PositionPlanMatcher.latestFor(List.of(ownedNewer, unownedPlan), unowned))
                .containsSame(unownedPlan);
    }

    /** 同交易同方向多桶：同桶优先规则保持不变。 */
    @Test
    void sameTradeStillPrefersSameAllocation() {
        Position positionT1 = position("LONG", 2L, TRADE_A);
        PositionPlan newerOtherBucket = plan("LONG", 1L, TRADE_A);
        PositionPlan sameBucket = plan("LONG", 2L, TRADE_A);

        assertThat(PositionPlanMatcher.latestFor(List.of(newerOtherBucket, sameBucket), positionT1))
                .containsSame(sameBucket);
    }

    private static Position position(String direction, Long allocationId, Long tradeTaskId) {
        Position position = new Position(
                ACCOUNT_ID, INSTRUMENT, new BigDecimal("1"), new BigDecimal("100"), null);
        position.setDirection(direction);
        position.setAllocationId(allocationId);
        position.setTradeTaskId(tradeTaskId);
        return position;
    }

    private static PositionPlan plan(String side, Long allocationId, Long tradeTaskId) {
        String input = side == null
                ? "{\"period\":\"POSITION\"}"
                : "{\"side\":\"" + side + "\",\"period\":\"POSITION\"}";
        PositionPlan plan = PositionPlan.draft(
                ACCOUNT_ID, ACCOUNT_ID, INSTRUMENT, "PRICE", input, "{\"qty\":\"1\"}", "{\"allowed\":true}");
        plan.setAllocationId(allocationId);
        plan.setTradeTaskId(tradeTaskId);
        return plan;
    }
}
