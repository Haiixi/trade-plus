package com.tradepulse.position.service;

import static org.assertj.core.api.Assertions.assertThat;

import java.math.BigDecimal;
import java.time.Instant;
import java.util.ArrayList;
import java.util.HashMap;
import java.util.List;
import java.util.Map;
import java.util.UUID;

import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.boot.webmvc.test.autoconfigure.AutoConfigureMockMvc;
import org.springframework.jdbc.core.JdbcTemplate;

import com.tradepulse.auth.repo.UserRepository;
import com.tradepulse.paper.domain.Account;
import com.tradepulse.paper.domain.Position;
import com.tradepulse.paper.repo.AccountRepository;
import com.tradepulse.paper.repo.PositionRepository;
import com.tradepulse.position.domain.Layer;
import com.tradepulse.position.domain.PositionPlan;
import com.tradepulse.position.domain.PositionTag;
import com.tradepulse.position.domain.StrategyAllocation;
import com.tradepulse.position.repo.PositionPlanRepository;
import com.tradepulse.position.repo.PositionTagRepository;
import com.tradepulse.position.repo.StrategyAllocationRepository;
import com.tradepulse.strategy.domain.Strategy;
import com.tradepulse.strategy.repo.StrategyRepository;
import com.tradepulse.strategy.support.ExecutionConfigFactory;
import com.tradepulse.subscription.domain.StrategySubscription;
import com.tradepulse.subscription.repo.StrategySubscriptionRepository;
import com.tradepulse.trade.domain.TradeTask;
import com.tradepulse.trade.repo.TradeTaskRepository;

/**
 * R19-1 / F-17、F-21 真实 PostgreSQL 持久化回归：候选持仓超过一页（200 行）时，
 * 第 201 行之后的有归属错标原地纠正（保留原行 id / createdAt）、有归属未打标补写一行；
 * 无归属旧持仓标签保留、未打标不借用计划；再次对账完全幂等。
 */
@SpringBootTest
@AutoConfigureMockMvc
class PositionTagReconcilePersistenceTest {

    private static final String SEED_EMAIL = "guojiawei@tradepulse.local";

    @Autowired
    private UserRepository userRepository;

    @Autowired
    private AccountRepository accountRepository;

    @Autowired
    private PositionRepository positionRepository;

    @Autowired
    private PositionPlanRepository planRepository;

    @Autowired
    private PositionTagRepository positionTagRepository;

    @Autowired
    private StrategyRepository strategyRepository;

    @Autowired
    private StrategySubscriptionRepository subscriptionRepository;

    @Autowired
    private StrategyAllocationRepository allocationRepository;

    @Autowired
    private TradeTaskRepository tradeTaskRepository;

    @Autowired
    private PositionTagReconciler reconciler;

    @Autowired
    private JdbcTemplate jdbcTemplate;

    @Test
    void reconcileCorrectsAndBackfillsBeyondFirstPageWithoutDuplicatingRows() {
        Long userId = userRepository.findByEmailIgnoreCase(SEED_EMAIL).orElseThrow().getId();
        Account account = accountRepository.save(new Account(
                UUID.randomUUID(), userId, "PAPER", "CRYPTO", "USDT",
                new BigDecimal("10000"), "r19-tag-it-" + UUID.randomUUID(), Instant.now()));
        String suffix = UUID.randomUUID().toString().substring(0, 8);
        String instrumentId = "TEST:R19:" + suffix;
        String fillerInstrumentId = "TEST:R19F:" + suffix;
        StrategyAllocation bucket = saveBucket(userId, account.getId());
        TradeTask task1 = saveTradeTask(userId, account.getId(), instrumentId, bucket.getId(), "R19-A");
        TradeTask task2 = saveTradeTask(userId, account.getId(), instrumentId, bucket.getId(), "R19-B");

        Instant base = Instant.now().minusSeconds(7200);
        saveExecutedPlan(userId, account.getId(), instrumentId,
                "{\"side\":\"LONG\",\"stop\":\"90\",\"target\":\"110\",\"period\":\"POSITION\"}",
                "{\"riskBudget\":\"100\",\"riskPct\":\"1.25\"}",
                base.minusSeconds(3600), bucket.getId(), task1.getId());
        saveExecutedPlan(userId, account.getId(), instrumentId,
                "{\"side\":\"LONG\",\"stop\":\"80\",\"target\":\"120\",\"period\":\"SWING\"}",
                "{\"riskBudget\":\"500\",\"riskPct\":\"5.00\"}",
                base, bucket.getId(), task2.getId());

        // 205 条无归属未打标候选排在前面，保证两个目标位于候选查询第 201 行之后
        List<Long> fillerUntaggedIds = new ArrayList<>();
        for (int i = 0; i < 205; i++) {
            Position filler = savePosition(account, fillerInstrumentId, null, null);
            fillerUntaggedIds.add(filler.getId());
        }
        // 若干无归属已有标签行：不属于候选，标签必须原样保留
        List<Long> fillerTaggedIds = new ArrayList<>();
        for (int i = 0; i < 5; i++) {
            Position filler = savePosition(account, fillerInstrumentId, null, null);
            fillerTaggedIds.add(filler.getId());
            saveTag(filler.getId(), Layer.CORE, "POSITION", "10", "0.10");
        }

        // 目标 1：有归属（task1 / POSITION），被上一轮错写成 task2 的 SWING / 500 / 5.00
        Position mistagged = savePosition(account, instrumentId, bucket.getId(), task1.getId());
        PositionTag originalTag = saveTag(mistagged.getId(), Layer.SATELLITE, "SWING", "500", "5.00");
        // 目标 2：有归属（task2 / SWING），尚未打标
        Position untagged = savePosition(account, instrumentId, bucket.getId(), task2.getId());

        assertThat(mistagged.getId()).isGreaterThan(fillerTaggedIds.get(fillerTaggedIds.size() - 1));

        PositionTag before = positionTagRepository.findById(originalTag.getId()).orElseThrow();
        Long originalTagId = before.getId();
        Instant originalCreatedAt = before.getCreatedAt();

        List<Long> allOurPositionIds = new ArrayList<>();
        allOurPositionIds.addAll(fillerUntaggedIds);
        allOurPositionIds.addAll(fillerTaggedIds);
        allOurPositionIds.add(mistagged.getId());
        allOurPositionIds.add(untagged.getId());
        Long tagsBefore = countTagsOfAccount(account.getId());
        assertThat(tagsBefore).isEqualTo(6L);

        reconciler.reconcile();

        // 错标原地纠正：同一行 id / createdAt 不变，字段改为本交易 task1 计划
        PositionTag corrected = positionTagRepository.findById(originalTagId).orElseThrow();
        assertThat(corrected.getId()).isEqualTo(originalTagId);
        assertThat(corrected.getPositionId()).isEqualTo(mistagged.getId());
        assertThat(corrected.getCreatedAt()).isEqualTo(originalCreatedAt);
        assertThat(corrected.getLayer()).isEqualTo(Layer.CORE.name());
        assertThat(corrected.getPeriod()).isEqualTo("POSITION");
        assertThat(corrected.getRiskAmount()).isEqualByComparingTo("100");
        assertThat(corrected.getRiskPct()).isEqualByComparingTo("1.25");
        assertThat(positionTagRepository.findByPositionIdIn(List.of(mistagged.getId()))).hasSize(1);

        // 未打标目标补写恰好一行，字段来自本交易 task2 计划
        List<PositionTag> untaggedTags =
                positionTagRepository.findByPositionIdIn(List.of(untagged.getId()));
        assertThat(untaggedTags).hasSize(1);
        PositionTag newTag = untaggedTags.get(0);
        assertThat(newTag.getId()).isNotNull();
        assertThat(newTag.getLayer()).isEqualTo(Layer.SATELLITE.name());
        assertThat(newTag.getPeriod()).isEqualTo("SWING");
        assertThat(newTag.getRiskAmount()).isEqualByComparingTo("500");
        assertThat(newTag.getRiskPct()).isEqualByComparingTo("5.00");

        // 无归属旧持仓：未打标行仍不写标签（不借用交易计划），已有标签行保持原样
        assertThat(positionTagRepository.findByPositionIdIn(fillerUntaggedIds)).isEmpty();
        List<PositionTag> fillerTagsAfter =
                positionTagRepository.findByPositionIdIn(fillerTaggedIds);
        assertThat(fillerTagsAfter).hasSize(5);
        assertThat(fillerTagsAfter).extracting(PositionTag::getLayer)
                .containsOnly(Layer.CORE.name());
        assertThat(fillerTagsAfter).extracting(PositionTag::getPeriod)
                .containsOnly("POSITION");

        assertThat(countTagsOfAccount(account.getId())).isEqualTo(7L);
        Map<String, Object> dbRow = jdbcTemplate.queryForMap(
                "select id, layer, period, risk_amount::text as risk_amount, risk_pct::text as risk_pct"
                        + " from position_tags where position_id = ?",
                mistagged.getId());
        assertThat(((Number) dbRow.get("id")).longValue()).isEqualTo(originalTagId);
        assertThat(dbRow.get("layer")).isEqualTo(Layer.CORE.name());
        assertThat(dbRow.get("period")).isEqualTo("POSITION");
        assertThat(new BigDecimal(String.valueOf(dbRow.get("risk_amount"))))
                .isEqualByComparingTo("100");
        assertThat(new BigDecimal(String.valueOf(dbRow.get("risk_pct"))))
                .isEqualByComparingTo("1.25");

        // 第二次对账：所有行 id / 字段不变，标签总行数不变
        List<PositionTag> tagsAfterFirst =
                positionTagRepository.findByPositionIdIn(allOurPositionIds);
        Map<Long, String> fingerprintAfterFirst = fingerprint(tagsAfterFirst);
        assertThat(fingerprintAfterFirst).hasSize(7);

        reconciler.reconcile();

        List<PositionTag> tagsAfterSecond =
                positionTagRepository.findByPositionIdIn(allOurPositionIds);
        assertThat(fingerprint(tagsAfterSecond)).isEqualTo(fingerprintAfterFirst);
        assertThat(countTagsOfAccount(account.getId())).isEqualTo(7L);
        PositionTag unchanged = positionTagRepository.findById(originalTagId).orElseThrow();
        assertThat(unchanged.getId()).isEqualTo(originalTagId);
        assertThat(unchanged.getCreatedAt()).isEqualTo(originalCreatedAt);
        assertThat(positionTagRepository.findByPositionIdIn(List.of(untagged.getId())))
                .extracting(PositionTag::getId)
                .containsExactly(newTag.getId());
    }

    private Long countTagsOfAccount(Long accountId) {
        return jdbcTemplate.queryForObject(
                "select count(*) from position_tags t join positions p on p.id = t.position_id"
                        + " where p.account_id = ?",
                Long.class, accountId);
    }

    private static Map<Long, String> fingerprint(List<PositionTag> tags) {
        Map<Long, String> result = new HashMap<>();
        for (PositionTag tag : tags) {
            result.put(tag.getId(), tag.getPositionId() + "|" + tag.getLayer() + "|"
                    + tag.getPeriod() + "|" + tag.getRiskAmount() + "|" + tag.getRiskPct()
                    + "|" + tag.getCreatedAt());
        }
        return result;
    }

    private Position savePosition(
            Account account, String instrumentId, Long allocationId, Long tradeTaskId) {
        Position position = new Position(
                account.getId(), instrumentId, new BigDecimal("1"), new BigDecimal("100"), null);
        position.setDirection("LONG");
        position.setAllocationId(allocationId);
        position.setTradeTaskId(tradeTaskId);
        return positionRepository.save(position);
    }

    private PositionTag saveTag(
            Long positionId, Layer layer, String period, String riskAmount, String riskPct) {
        PositionTag tag = PositionTag.of(positionId, layer);
        tag.setPeriod(period);
        tag.setRiskAmount(new BigDecimal(riskAmount));
        tag.setRiskPct(new BigDecimal(riskPct));
        return positionTagRepository.save(tag);
    }

    private StrategyAllocation saveBucket(Long userId, Long accountId) {
        Instant now = Instant.now();
        Strategy strategy = new Strategy(
                UUID.randomUUID(), userId, "r19-bucket-" + UUID.randomUUID(), "CRYPTO",
                "BINANCE:SPOT:ETHUSDT", "1h", "ACTIVE", 0, null, now, now);
        strategy.setExecutionJson(ExecutionConfigFactory.defaultOff());
        strategy = strategyRepository.save(strategy);
        return allocationRepository.save(StrategyAllocation.of(
                userId, accountId, strategy.getId(), new BigDecimal("5000"), null));
    }

    private TradeTask saveTradeTask(
            Long userId, Long accountId, String instrumentId, Long allocationId, String name) {
        Instant now = Instant.now();
        Strategy strategy = new Strategy(
                UUID.randomUUID(), userId, "r19-task-" + UUID.randomUUID(), "CRYPTO",
                instrumentId, "1h", "ACTIVE", 0, null, now, now);
        strategy.setExecutionJson(ExecutionConfigFactory.defaultOff());
        strategy = strategyRepository.save(strategy);
        StrategySubscription subscription = subscriptionRepository.save(new StrategySubscription(
                UUID.randomUUID(), strategy.getId(), userId, instrumentId, "1h", "PAUSED",
                Map.of("mode", "OFF"), now, now));
        TradeTask task = TradeTask.of(
                UUID.randomUUID(), userId, name, accountId, strategy.getId(), subscription.getId(),
                instrumentId, "1h", new BigDecimal("5000"), TradeTask.MODE_AUTO, TradeTask.ORIGIN_MANUAL);
        task.setAllocationId(allocationId);
        return tradeTaskRepository.save(task);
    }

    private PositionPlan saveExecutedPlan(
            Long userId, Long accountId, String instrumentId, String input, String computed,
            Instant createdAt, Long allocationId, Long tradeTaskId) {
        PositionPlan plan = PositionPlan.draft(
                userId, accountId, instrumentId, "PRICE", input, computed, "{\"allowed\":true}");
        plan.moveTo(PositionPlan.Status.EXECUTED);
        plan.setCreatedAt(createdAt);
        plan.setUpdatedAt(createdAt);
        plan.setAllocationId(allocationId);
        plan.setTradeTaskId(tradeTaskId);
        return planRepository.save(plan);
    }
}
