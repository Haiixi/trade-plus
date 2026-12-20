package com.tradepulse.position.service;

import static org.assertj.core.api.Assertions.assertThat;
import static org.mockito.ArgumentMatchers.any;
import static org.mockito.ArgumentMatchers.eq;
import static org.mockito.Mockito.clearInvocations;
import static org.mockito.Mockito.mock;
import static org.mockito.Mockito.never;
import static org.mockito.Mockito.times;
import static org.mockito.Mockito.verify;
import static org.mockito.Mockito.verifyNoInteractions;
import static org.mockito.Mockito.when;

import java.math.BigDecimal;
import java.time.Instant;
import java.util.ArrayList;
import java.util.Collection;
import java.util.HashMap;
import java.util.List;
import java.util.Map;
import java.util.Objects;
import java.util.stream.Collectors;

import org.junit.jupiter.api.Test;
import org.mockito.ArgumentCaptor;
import org.springframework.data.domain.Pageable;

import com.tradepulse.paper.domain.Position;
import com.tradepulse.paper.repo.PositionRepository;
import com.tradepulse.position.domain.Layer;
import com.tradepulse.position.domain.PositionPlan;
import com.tradepulse.position.domain.PositionTag;
import com.tradepulse.position.repo.PositionPlanRepository;
import com.tradepulse.position.repo.PositionTagRepository;

/** 持仓标签对账：同交易归属内按方向 / 桶匹配计划；有归属错标原地重算，键集分页遍历全部候选。 */
class PositionTagReconcilerTest {

    private static final long USER_ID = 11L;
    private static final long ACCOUNT_ID = 21L;
    private static final long TRADE_A = 101L;
    private static final long TRADE_B = 202L;
    private static final String INSTRUMENT = "BINANCE:SPOT:ETHUSDT";

    private final PositionRepository positionRepository = mock(PositionRepository.class);
    private final PositionTagRepository positionTagRepository = mock(PositionTagRepository.class);
    private final PositionPlanRepository planRepository = mock(PositionPlanRepository.class);
    private final PositionTagReconciler reconciler =
            new PositionTagReconciler(positionRepository, positionTagRepository, planRepository);

    @Test
    void multiDirectionRowsUsePlanOfOwnDirection() {
        Position longRow = savedPosition(1L, "LONG", null);
        Position shortRow = savedPosition(2L, "SHORT", null);
        stubCandidates(0L, longRow, shortRow);
        stubNoExistingTags();
        PositionPlan longPlan = executedPlan(INSTRUMENT, "LONG", "POSITION", "10");
        PositionPlan shortPlan = executedPlan(INSTRUMENT, "SHORT", "SWING", "10");
        when(planRepository
                .findByAccountIdAndInstrumentIdAndStatusAndTradeTaskIdIsNullOrderByCreatedAtDesc(
                        eq(ACCOUNT_ID), eq(INSTRUMENT), eq("EXECUTED"), any(Pageable.class)))
                .thenReturn(List.of(longPlan, shortPlan));

        reconciler.reconcile();

        ArgumentCaptor<PositionTag> saved = ArgumentCaptor.forClass(PositionTag.class);
        verify(positionTagRepository, times(2)).save(saved.capture());
        PositionTag longTag = saved.getAllValues().get(0);
        PositionTag shortTag = saved.getAllValues().get(1);
        assertThat(longTag.getPositionId()).isEqualTo(1L);
        assertThat(longTag.getLayer()).isEqualTo(Layer.CORE.name());
        assertThat(longTag.getPeriod()).isEqualTo("POSITION");
        assertThat(shortTag.getPositionId()).isEqualTo(2L);
        assertThat(shortTag.getLayer()).isEqualTo(Layer.SATELLITE.name());
        assertThat(shortTag.getPeriod()).isEqualTo("SWING");
    }

    @Test
    void noMatchingDirectionSkipsTag() {
        Position shortRow = savedPosition(3L, "SHORT", null);
        stubCandidates(0L, shortRow);
        stubNoExistingTags();
        when(planRepository
                .findByAccountIdAndInstrumentIdAndStatusAndTradeTaskIdIsNullOrderByCreatedAtDesc(
                        eq(ACCOUNT_ID), eq(INSTRUMENT), eq("EXECUTED"), any(Pageable.class)))
                .thenReturn(List.of(executedPlan(INSTRUMENT, "LONG", "POSITION", "10")));

        reconciler.reconcile();

        verify(positionTagRepository, never()).save(any(PositionTag.class));
    }

    /**
     * V66 D3：同账户、同标的、同桶、同方向两笔交易各自按自己的计划打标签。
     * T1 计划更早（POSITION / 100），T2 计划更晚（SWING / 500），不得互相串用。
     */
    @Test
    void twoTradesInSameBucketGetOwnPlanTag() {
        Position rowA = savedPosition(11L, "LONG", TRADE_A);
        Position rowB = savedPosition(12L, "LONG", TRADE_B);
        rowA.setAllocationId(7L);
        rowB.setAllocationId(7L);
        stubCandidates(0L, rowA, rowB);
        stubNoExistingTags();

        PositionPlan planA = executedPlan(INSTRUMENT, "LONG", "POSITION", "100");
        planA.setTradeTaskId(TRADE_A);
        planA.setAllocationId(7L);
        PositionPlan planB = executedPlan(INSTRUMENT, "LONG", "SWING", "500");
        planB.setTradeTaskId(TRADE_B);
        planB.setAllocationId(7L);
        planB.setCreatedAt(Instant.now().plusSeconds(60));
        // T2 的计划比 T1 晚：查询按各自交易归属分别返回，不能共用全局最新一条
        when(planRepository.findByAccountIdAndInstrumentIdAndStatusAndTradeTaskIdOrderByCreatedAtDesc(
                eq(ACCOUNT_ID), eq(INSTRUMENT), eq("EXECUTED"), eq(TRADE_A), any(Pageable.class)))
                .thenReturn(List.of(planA));
        when(planRepository.findByAccountIdAndInstrumentIdAndStatusAndTradeTaskIdOrderByCreatedAtDesc(
                eq(ACCOUNT_ID), eq(INSTRUMENT), eq("EXECUTED"), eq(TRADE_B), any(Pageable.class)))
                .thenReturn(List.of(planB));

        reconciler.reconcile();

        ArgumentCaptor<PositionTag> saved = ArgumentCaptor.forClass(PositionTag.class);
        verify(positionTagRepository, times(2)).save(saved.capture());
        PositionTag tagA = saved.getAllValues().get(0);
        PositionTag tagB = saved.getAllValues().get(1);
        assertThat(tagA.getPositionId()).isEqualTo(11L);
        assertThat(tagA.getLayer()).isEqualTo(Layer.CORE.name());
        assertThat(tagA.getPeriod()).isEqualTo("POSITION");
        assertThat(tagA.getRiskAmount()).isEqualByComparingTo("100");
        assertThat(tagB.getPositionId()).isEqualTo(12L);
        assertThat(tagB.getLayer()).isEqualTo(Layer.SATELLITE.name());
        assertThat(tagB.getPeriod()).isEqualTo("SWING");
        assertThat(tagB.getRiskAmount()).isEqualByComparingTo("500");
        verify(planRepository, never())
                .findByAccountIdAndInstrumentIdAndStatusAndTradeTaskIdIsNullOrderByCreatedAtDesc(
                        any(), any(), any(), any());
    }

    /** 重复对账幂等：已有标签与计划一致时不更新、不新增。 */
    @Test
    void repeatedReconcileIsIdempotentForTaggedPosition() {
        Position row = savedPosition(21L, "LONG", TRADE_A);
        row.setAllocationId(7L);
        stubCandidates(0L, row);
        PositionTag existing = PositionTag.of(21L, Layer.CORE);
        existing.setPeriod("POSITION");
        existing.setRiskAmount(new BigDecimal("100"));
        when(positionTagRepository.findByPositionIdIn(any())).thenReturn(List.of(existing));
        PositionPlan plan = executedPlan(INSTRUMENT, "LONG", "POSITION", "100");
        plan.setTradeTaskId(TRADE_A);
        plan.setAllocationId(7L);
        when(planRepository.findByAccountIdAndInstrumentIdAndStatusAndTradeTaskIdOrderByCreatedAtDesc(
                eq(ACCOUNT_ID), eq(INSTRUMENT), eq("EXECUTED"), eq(TRADE_A), any(Pageable.class)))
                .thenReturn(List.of(plan));

        reconciler.reconcile();
        reconciler.reconcile();

        verify(positionTagRepository, never()).save(any(PositionTag.class));
        verify(positionTagRepository, never()).findByPositionId(any());
        assertThat(existing.getLayer()).isEqualTo(Layer.CORE.name());
        assertThat(existing.getPeriod()).isEqualTo("POSITION");
        assertThat(existing.getRiskAmount()).isEqualByComparingTo("100");
    }

    /** 无归属旧持仓不得借用交易计划：只查 NULL 归属计划，查不到就不写标签。 */
    @Test
    void unownedPositionDoesNotUseTradePlan() {
        Position unowned = savedPosition(31L, "LONG", null);
        unowned.setAllocationId(7L);
        stubCandidates(0L, unowned);
        stubNoExistingTags();
        PositionPlan tradePlan = executedPlan(INSTRUMENT, "LONG", "POSITION", "100");
        tradePlan.setTradeTaskId(TRADE_A);
        tradePlan.setAllocationId(7L);
        when(planRepository
                .findByAccountIdAndInstrumentIdAndStatusAndTradeTaskIdIsNullOrderByCreatedAtDesc(
                        eq(ACCOUNT_ID), eq(INSTRUMENT), eq("EXECUTED"), any(Pageable.class)))
                .thenReturn(List.of());
        when(planRepository.findByAccountIdAndInstrumentIdAndStatusAndTradeTaskIdOrderByCreatedAtDesc(
                any(), any(), any(), any(), any())).thenReturn(List.of(tradePlan));

        reconciler.reconcile();

        verify(positionTagRepository, never()).save(any(PositionTag.class));
        verify(planRepository, never())
                .findByAccountIdAndInstrumentIdAndStatusAndTradeTaskIdOrderByCreatedAtDesc(
                        any(), any(), any(), any(), any());
    }

    /**
     * R19-1 a / F-17：同账户/标的/同桶/同方向两笔有归属交易各自已有上一轮错标，
     * 对账后原地改正为本交易计划字段（同 id、同 createdAt），互不影响；再次对账零写入。
     */
    @Test
    void ownedMistaggedTagsAreCorrectedInPlacePerTrade() {
        Position rowA = savedPosition(41L, "LONG", TRADE_A);
        Position rowB = savedPosition(42L, "LONG", TRADE_B);
        rowA.setAllocationId(7L);
        rowB.setAllocationId(7L);
        stubCandidates(0L, rowA, rowB);

        Instant createdA = Instant.parse("2026-12-01T00:00:00Z");
        Instant createdB = Instant.parse("2026-12-01T00:01:00Z");
        PositionTag tagA = PositionTag.of(41L, Layer.SATELLITE);
        tagA.setId(901L);
        tagA.setCreatedAt(createdA);
        tagA.setPeriod("SWING");
        tagA.setRiskAmount(new BigDecimal("500"));
        tagA.setRiskPct(new BigDecimal("5.0"));
        PositionTag tagB = PositionTag.of(42L, Layer.CORE);
        tagB.setId(902L);
        tagB.setCreatedAt(createdB);
        tagB.setPeriod("POSITION");
        tagB.setRiskAmount(new BigDecimal("100"));
        tagB.setRiskPct(new BigDecimal("1.0"));
        List<PositionTag> stored = new ArrayList<>(List.of(tagA, tagB));
        when(positionTagRepository.findByPositionIdIn(any())).thenReturn(stored);

        PositionPlan planA = executedPlan(INSTRUMENT, "LONG", "POSITION", "100", "1.25");
        planA.setTradeTaskId(TRADE_A);
        planA.setAllocationId(7L);
        PositionPlan planB = executedPlan(INSTRUMENT, "LONG", "SWING", "500", "5.00");
        planB.setTradeTaskId(TRADE_B);
        planB.setAllocationId(7L);
        stubTradePlans(TRADE_A, planA);
        stubTradePlans(TRADE_B, planB);

        reconciler.reconcile();

        ArgumentCaptor<PositionTag> saved = ArgumentCaptor.forClass(PositionTag.class);
        verify(positionTagRepository, times(2)).save(saved.capture());
        assertThat(saved.getAllValues()).containsExactly(tagA, tagB);
        assertThat(stored).hasSize(2).containsExactly(tagA, tagB);
        assertThat(tagA.getId()).isEqualTo(901L);
        assertThat(tagA.getCreatedAt()).isEqualTo(createdA);
        assertThat(tagA.getLayer()).isEqualTo(Layer.CORE.name());
        assertThat(tagA.getPeriod()).isEqualTo("POSITION");
        assertThat(tagA.getRiskAmount()).isEqualByComparingTo("100");
        assertThat(tagA.getRiskPct()).isEqualByComparingTo("1.25");
        assertThat(tagB.getId()).isEqualTo(902L);
        assertThat(tagB.getCreatedAt()).isEqualTo(createdB);
        assertThat(tagB.getLayer()).isEqualTo(Layer.SATELLITE.name());
        assertThat(tagB.getPeriod()).isEqualTo("SWING");
        assertThat(tagB.getRiskAmount()).isEqualByComparingTo("500");
        assertThat(tagB.getRiskPct()).isEqualByComparingTo("5.00");

        clearInvocations(positionTagRepository);
        reconciler.reconcile();
        verify(positionTagRepository, never()).save(any(PositionTag.class));
        assertThat(stored).hasSize(2);
    }

    /** R19-1 b：有归属且标签已正确，不调用 setter、不 save。 */
    @Test
    void ownedPositionWithCorrectTagDoesNotCallSettersOrSave() {
        Position row = savedPosition(43L, "LONG", TRADE_A);
        row.setAllocationId(7L);
        stubCandidates(0L, row);
        RecordingTag existing = new RecordingTag(
                43L, Layer.CORE, "POSITION", new BigDecimal("100.000000000"), new BigDecimal("1.2500"));
        when(positionTagRepository.findByPositionIdIn(any())).thenReturn(List.of(existing));
        PositionPlan plan = executedPlan(INSTRUMENT, "LONG", "POSITION", "100", "1.25");
        plan.setTradeTaskId(TRADE_A);
        plan.setAllocationId(7L);
        stubTradePlans(TRADE_A, plan);

        reconciler.reconcile();

        assertThat(existing.setterCalls()).isZero();
        verify(positionTagRepository, never()).save(any(PositionTag.class));
    }

    /** R19-1 c：有归属但只有 NULL 归属候选计划：不改写、不借用。 */
    @Test
    void ownedPositionDoesNotBorrowNullOwnedPlan() {
        Position row = savedPosition(44L, "LONG", TRADE_A);
        row.setAllocationId(7L);
        stubCandidates(0L, row);
        PositionTag existing = PositionTag.of(44L, Layer.SATELLITE);
        existing.setPeriod("SWING");
        existing.setRiskAmount(new BigDecimal("500"));
        existing.setRiskPct(new BigDecimal("5.0"));
        when(positionTagRepository.findByPositionIdIn(any())).thenReturn(List.of(existing));
        when(planRepository.findByAccountIdAndInstrumentIdAndStatusAndTradeTaskIdOrderByCreatedAtDesc(
                eq(ACCOUNT_ID), eq(INSTRUMENT), eq("EXECUTED"), eq(TRADE_A), any(Pageable.class)))
                .thenReturn(List.of());
        PositionPlan nullOwnedPlan = executedPlan(INSTRUMENT, "LONG", "POSITION", "100", "1.0");
        nullOwnedPlan.setAllocationId(7L);
        when(planRepository
                .findByAccountIdAndInstrumentIdAndStatusAndTradeTaskIdIsNullOrderByCreatedAtDesc(
                        eq(ACCOUNT_ID), eq(INSTRUMENT), eq("EXECUTED"), any(Pageable.class)))
                .thenReturn(List.of(nullOwnedPlan));

        reconciler.reconcile();

        verify(positionTagRepository, never()).save(any(PositionTag.class));
        verify(planRepository, never())
                .findByAccountIdAndInstrumentIdAndStatusAndTradeTaskIdIsNullOrderByCreatedAtDesc(
                        any(), any(), any(), any());
        assertThat(existing.getLayer()).isEqualTo(Layer.SATELLITE.name());
        assertThat(existing.getPeriod()).isEqualTo("SWING");
        assertThat(existing.getRiskAmount()).isEqualByComparingTo("500");
        assertThat(existing.getRiskPct()).isEqualByComparingTo("5.0");
    }

    /** R19-1 d：有归属错标但本交易没有任何 EXECUTED 计划：保持原值，不改写成猜测值。 */
    @Test
    void ownedMistaggedPositionWithoutExecutedPlanKeepsExistingTag() {
        Position row = savedPosition(45L, "LONG", TRADE_A);
        row.setAllocationId(7L);
        stubCandidates(0L, row);
        PositionTag existing = PositionTag.of(45L, Layer.SATELLITE);
        existing.setPeriod("SWING");
        existing.setRiskAmount(new BigDecimal("500"));
        existing.setRiskPct(new BigDecimal("5.0"));
        when(positionTagRepository.findByPositionIdIn(any())).thenReturn(List.of(existing));
        when(planRepository.findByAccountIdAndInstrumentIdAndStatusAndTradeTaskIdOrderByCreatedAtDesc(
                eq(ACCOUNT_ID), eq(INSTRUMENT), eq("EXECUTED"), eq(TRADE_A), any(Pageable.class)))
                .thenReturn(List.of());

        reconciler.reconcile();

        verify(positionTagRepository, never()).save(any(PositionTag.class));
        assertThat(existing.getLayer()).isEqualTo(Layer.SATELLITE.name());
        assertThat(existing.getPeriod()).isEqualTo("SWING");
        assertThat(existing.getRiskAmount()).isEqualByComparingTo("500");
        assertThat(existing.getRiskPct()).isEqualByComparingTo("5.0");
    }

    /** R19-1 e：无归属旧持仓已有标签：不查计划、不写、保留原标签。 */
    @Test
    void unownedTaggedPositionIsSkippedWithoutPlanLookup() {
        Position row = savedPosition(46L, "LONG", null);
        row.setAllocationId(7L);
        stubCandidates(0L, row);
        PositionTag existing = PositionTag.of(46L, Layer.CORE);
        existing.setPeriod("POSITION");
        existing.setRiskAmount(new BigDecimal("100"));
        when(positionTagRepository.findByPositionIdIn(any())).thenReturn(List.of(existing));
        PositionPlan nullPlan = executedPlan(INSTRUMENT, "LONG", "SWING", "500", "5.0");
        nullPlan.setAllocationId(7L);
        when(planRepository
                .findByAccountIdAndInstrumentIdAndStatusAndTradeTaskIdIsNullOrderByCreatedAtDesc(
                        eq(ACCOUNT_ID), eq(INSTRUMENT), eq("EXECUTED"), any(Pageable.class)))
                .thenReturn(List.of(nullPlan));

        reconciler.reconcile();

        verifyNoInteractions(planRepository);
        verify(positionTagRepository, never()).save(any(PositionTag.class));
        assertThat(existing.getLayer()).isEqualTo(Layer.CORE.name());
        assertThat(existing.getPeriod()).isEqualTo("POSITION");
        assertThat(existing.getRiskAmount()).isEqualByComparingTo("100");
    }

    /**
     * R19-1 f / F-21：230 行候选分两页（200 + 30），目标在第 201 行之后：
     * 201 有归属错标、202 有归属未打标；第 1 页每行恰好处理一次，游标为 0 → 200，第 2 页不足一页后结束。
     */
    @Test
    @SuppressWarnings("unchecked")
    void reconcileTraversesAllCandidatesByKeysetAcrossPages() {
        List<Position> firstPage = new ArrayList<>();
        Map<Long, PositionTag> existingTags = new HashMap<>();
        Position page1Target = savedPosition(1L, "LONG", TRADE_A);
        page1Target.setAllocationId(7L);
        firstPage.add(page1Target);
        for (long id = 2; id <= 200; id++) {
            Position filler = savedPosition(id, "LONG", null);
            filler.setAllocationId(7L);
            firstPage.add(filler);
            existingTags.put(id, PositionTag.of(id, Layer.CORE));
        }

        List<Position> secondPage = new ArrayList<>();
        Position wrongOwned = savedPosition(201L, "LONG", TRADE_B);
        wrongOwned.setAllocationId(7L);
        secondPage.add(wrongOwned);
        PositionTag wrongTag = PositionTag.of(201L, Layer.CORE);
        wrongTag.setPeriod("POSITION");
        wrongTag.setRiskAmount(new BigDecimal("100"));
        wrongTag.setRiskPct(new BigDecimal("1.0"));
        existingTags.put(201L, wrongTag);
        Position untaggedOwned = savedPosition(202L, "LONG", TRADE_A);
        untaggedOwned.setAllocationId(7L);
        secondPage.add(untaggedOwned);
        for (long id = 203; id <= 230; id++) {
            Position filler = savedPosition(id, "LONG", null);
            filler.setAllocationId(7L);
            secondPage.add(filler);
            existingTags.put(id, PositionTag.of(id, Layer.CORE));
        }

        when(positionRepository.findTagReconcileCandidatesAfter(eq(0L), any(Pageable.class)))
                .thenReturn(firstPage);
        when(positionRepository.findTagReconcileCandidatesAfter(eq(200L), any(Pageable.class)))
                .thenReturn(secondPage);
        when(positionTagRepository.findByPositionIdIn(any())).thenAnswer(invocation -> {
            Collection<Long> ids = invocation.getArgument(0);
            return ids.stream().map(existingTags::get).filter(Objects::nonNull).toList();
        });

        PositionPlan planA = executedPlan(INSTRUMENT, "LONG", "POSITION", "100", "1.00");
        planA.setTradeTaskId(TRADE_A);
        planA.setAllocationId(7L);
        PositionPlan planB = executedPlan(INSTRUMENT, "LONG", "SWING", "500", "5.00");
        planB.setTradeTaskId(TRADE_B);
        planB.setAllocationId(7L);
        stubTradePlans(TRADE_A, planA);
        stubTradePlans(TRADE_B, planB);

        reconciler.reconcile();

        ArgumentCaptor<Long> cursors = ArgumentCaptor.forClass(Long.class);
        ArgumentCaptor<Pageable> pageables = ArgumentCaptor.forClass(Pageable.class);
        verify(positionRepository, times(2))
                .findTagReconcileCandidatesAfter(cursors.capture(), pageables.capture());
        assertThat(cursors.getAllValues()).containsExactly(0L, 200L);
        assertThat(pageables.getAllValues()).allSatisfy(page -> {
            assertThat(page.getPageNumber()).isZero();
            assertThat(page.getPageSize()).isEqualTo(200);
        });

        ArgumentCaptor<Collection<Long>> batchIds = ArgumentCaptor.forClass(Collection.class);
        verify(positionTagRepository, times(2)).findByPositionIdIn(batchIds.capture());
        List<Collection<Long>> batches = batchIds.getAllValues();
        assertThat(batches.get(0)).hasSize(200)
                .containsExactlyElementsOf(firstPage.stream().map(Position::getId).toList());
        assertThat(batches.get(1)).hasSize(30)
                .containsExactlyElementsOf(secondPage.stream().map(Position::getId).toList());
        assertThat(batches.stream().flatMap(Collection::stream).collect(Collectors.toSet())).hasSize(230);

        ArgumentCaptor<PositionTag> saved = ArgumentCaptor.forClass(PositionTag.class);
        verify(positionTagRepository, times(3)).save(saved.capture());
        assertThat(saved.getAllValues()).extracting(PositionTag::getPositionId)
                .containsExactly(1L, 201L, 202L);
        assertThat(saved.getAllValues().get(1)).isSameAs(wrongTag);
        assertThat(wrongTag.getLayer()).isEqualTo(Layer.SATELLITE.name());
        assertThat(wrongTag.getPeriod()).isEqualTo("SWING");
        assertThat(wrongTag.getRiskAmount()).isEqualByComparingTo("500");
        assertThat(wrongTag.getRiskPct()).isEqualByComparingTo("5.00");
        PositionTag newTag202 = saved.getAllValues().get(2);
        assertThat(newTag202.getLayer()).isEqualTo(Layer.CORE.name());
        assertThat(newTag202.getPeriod()).isEqualTo("POSITION");
        assertThat(newTag202.getRiskAmount()).isEqualByComparingTo("100");
        assertThat(newTag202.getRiskPct()).isEqualByComparingTo("1.00");
    }

    /** R19-1 g：某页恰好 200 行且下一页为空时循环正常结束，不死循环。 */
    @Test
    void reconcileStopsAfterFullPageFollowedByEmptyPage() {
        List<Position> fullPage = new ArrayList<>();
        Map<Long, PositionTag> existingTags = new HashMap<>();
        for (long id = 1; id <= 200; id++) {
            Position filler = savedPosition(id, "LONG", null);
            filler.setAllocationId(7L);
            fullPage.add(filler);
            existingTags.put(id, PositionTag.of(id, Layer.CORE));
        }
        when(positionRepository.findTagReconcileCandidatesAfter(eq(0L), any(Pageable.class)))
                .thenReturn(fullPage);
        when(positionRepository.findTagReconcileCandidatesAfter(eq(200L), any(Pageable.class)))
                .thenReturn(List.of());
        when(positionTagRepository.findByPositionIdIn(any())).thenAnswer(invocation -> {
            Collection<Long> ids = invocation.getArgument(0);
            return ids.stream().map(existingTags::get).filter(Objects::nonNull).toList();
        });

        reconciler.reconcile();

        ArgumentCaptor<Long> cursors = ArgumentCaptor.forClass(Long.class);
        verify(positionRepository, times(2))
                .findTagReconcileCandidatesAfter(cursors.capture(), any(Pageable.class));
        assertThat(cursors.getAllValues()).containsExactly(0L, 200L);
        verify(positionTagRepository, never()).save(any(PositionTag.class));
    }

    /** R19-1 h：BigDecimal 标度差异不算不一致，不触发更新。 */
    @Test
    void decimalScaleOnlyDifferenceIsNotTreatedAsMismatch() {
        Position row = savedPosition(51L, "LONG", TRADE_A);
        row.setAllocationId(7L);
        stubCandidates(0L, row);
        RecordingTag existing = new RecordingTag(
                51L, Layer.CORE, "POSITION", new BigDecimal("5.000000000"), new BigDecimal("1.2500"));
        when(positionTagRepository.findByPositionIdIn(any())).thenReturn(List.of(existing));
        PositionPlan plan = executedPlan(INSTRUMENT, "LONG", "POSITION", "5.0", "1.25");
        plan.setTradeTaskId(TRADE_A);
        plan.setAllocationId(7L);
        stubTradePlans(TRADE_A, plan);

        reconciler.reconcile();

        assertThat(existing.setterCalls()).isZero();
        verify(positionTagRepository, never()).save(any(PositionTag.class));
    }

    /** R19-1 h：riskPct 不一致只改 riskPct，其余一致字段不调用 setter。 */
    @Test
    void riskPctMismatchIsCorrectedWithoutTouchingOtherFields() {
        Position row = savedPosition(52L, "LONG", TRADE_A);
        row.setAllocationId(7L);
        stubCandidates(0L, row);
        RecordingTag existing = new RecordingTag(
                52L, Layer.CORE, "POSITION", new BigDecimal("100"), new BigDecimal("1.0"));
        when(positionTagRepository.findByPositionIdIn(any())).thenReturn(List.of(existing));
        PositionPlan plan = executedPlan(INSTRUMENT, "LONG", "POSITION", "100", "2.50");
        plan.setTradeTaskId(TRADE_A);
        plan.setAllocationId(7L);
        stubTradePlans(TRADE_A, plan);

        reconciler.reconcile();

        assertThat(existing.getRiskPct()).isEqualByComparingTo("2.5");
        assertThat(existing.layerSetCalls()).isZero();
        assertThat(existing.periodSetCalls()).isZero();
        assertThat(existing.riskAmountSetCalls()).isZero();
        assertThat(existing.riskPctSetCalls()).isEqualTo(1);
        verify(positionTagRepository).save(existing);
    }

    /** R19-1 h：计划缺 riskPct 时，原有的陈旧 riskPct 被置空。 */
    @Test
    void staleRiskPctIsClearedWhenPlanHasNoRiskPct() {
        Position row = savedPosition(53L, "LONG", TRADE_A);
        row.setAllocationId(7L);
        stubCandidates(0L, row);
        RecordingTag existing = new RecordingTag(
                53L, Layer.CORE, "POSITION", new BigDecimal("100"), new BigDecimal("3.5"));
        when(positionTagRepository.findByPositionIdIn(any())).thenReturn(List.of(existing));
        PositionPlan plan = executedPlan(INSTRUMENT, "LONG", "POSITION", "100");
        plan.setTradeTaskId(TRADE_A);
        plan.setAllocationId(7L);
        stubTradePlans(TRADE_A, plan);

        reconciler.reconcile();

        assertThat(existing.getRiskPct()).isNull();
        assertThat(existing.layerSetCalls()).isZero();
        assertThat(existing.periodSetCalls()).isZero();
        assertThat(existing.riskAmountSetCalls()).isZero();
        assertThat(existing.riskPctSetCalls()).isEqualTo(1);
        verify(positionTagRepository).save(existing);
    }

    private void stubCandidates(long lastId, Position... positions) {
        when(positionRepository.findTagReconcileCandidatesAfter(eq(lastId), any(Pageable.class)))
                .thenReturn(List.of(positions));
    }

    private void stubNoExistingTags() {
        when(positionTagRepository.findByPositionIdIn(any())).thenReturn(List.of());
    }

    private void stubTradePlans(long tradeTaskId, PositionPlan... plans) {
        when(planRepository.findByAccountIdAndInstrumentIdAndStatusAndTradeTaskIdOrderByCreatedAtDesc(
                eq(ACCOUNT_ID), eq(INSTRUMENT), eq("EXECUTED"), eq(tradeTaskId), any(Pageable.class)))
                .thenReturn(List.of(plans));
    }

    private static Position savedPosition(Long id, String direction, Long tradeTaskId) {
        Position position = new Position(
                ACCOUNT_ID, INSTRUMENT, new BigDecimal("1"), new BigDecimal("100"), null);
        position.setId(id);
        position.setDirection(direction);
        position.setTradeTaskId(tradeTaskId);
        return position;
    }

    private static PositionPlan executedPlan(
            String instrument, String side, String period, String riskBudget) {
        return executedPlan(instrument, side, period, riskBudget, null);
    }

    private static PositionPlan executedPlan(
            String instrument, String side, String period, String riskBudget, String riskPct) {
        String input = "{\"side\":\"" + side + "\",\"period\":\"" + period + "\",\"stop\":\"90\"}";
        String computed = riskPct == null
                ? "{\"riskBudget\":\"" + riskBudget + "\"}"
                : "{\"riskBudget\":\"" + riskBudget + "\",\"riskPct\":\"" + riskPct + "\"}";
        PositionPlan plan = PositionPlan.draft(
                USER_ID, ACCOUNT_ID, instrument, "PRICE", input, computed, "{\"allowed\":true}");
        plan.moveTo(PositionPlan.Status.EXECUTED);
        plan.setCreatedAt(Instant.now());
        return plan;
    }

    /** 记录 setter 调用次数，验证一致标签不被无谓改写。 */
    private static final class RecordingTag extends PositionTag {

        private int layerSets;
        private int periodSets;
        private int riskAmountSets;
        private int riskPctSets;

        private RecordingTag(
                Long positionId, Layer layer, String period, BigDecimal riskAmount, BigDecimal riskPct) {
            super();
            super.setPositionId(positionId);
            super.setLayer(layer.name());
            super.setPeriod(period);
            super.setRiskAmount(riskAmount);
            super.setRiskPct(riskPct);
        }

        @Override
        public void setLayer(String layer) {
            layerSets++;
            super.setLayer(layer);
        }

        @Override
        public void setPeriod(String period) {
            periodSets++;
            super.setPeriod(period);
        }

        @Override
        public void setRiskAmount(BigDecimal riskAmount) {
            riskAmountSets++;
            super.setRiskAmount(riskAmount);
        }

        @Override
        public void setRiskPct(BigDecimal riskPct) {
            riskPctSets++;
            super.setRiskPct(riskPct);
        }

        int layerSetCalls() {
            return layerSets;
        }

        int periodSetCalls() {
            return periodSets;
        }

        int riskAmountSetCalls() {
            return riskAmountSets;
        }

        int riskPctSetCalls() {
            return riskPctSets;
        }

        int setterCalls() {
            return layerSets + periodSets + riskAmountSets + riskPctSets;
        }
    }
}
