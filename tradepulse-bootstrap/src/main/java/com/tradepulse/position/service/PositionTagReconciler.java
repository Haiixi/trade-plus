package com.tradepulse.position.service;

import java.math.BigDecimal;
import java.util.HashMap;
import java.util.List;
import java.util.Map;
import java.util.Objects;
import java.util.Optional;

import org.springframework.data.domain.PageRequest;
import org.springframework.scheduling.annotation.Scheduled;
import org.springframework.stereotype.Component;
import org.springframework.transaction.annotation.Transactional;

import com.tradepulse.paper.domain.Position;
import com.tradepulse.paper.repo.PositionRepository;
import com.tradepulse.position.domain.Layer;
import com.tradepulse.position.domain.PositionPlan;
import com.tradepulse.position.domain.PositionPlanMatcher;
import com.tradepulse.position.domain.PositionTag;
import com.tradepulse.position.repo.PositionPlanRepository;
import com.tradepulse.position.repo.PositionTagRepository;

import lombok.RequiredArgsConstructor;
import lombok.extern.slf4j.Slf4j;

/**
 * 持仓标签对账：PAPER 成交后（或任何外部成交链路）出现持仓时，
 * 用同一交易归属下最近一次 EXECUTED 计划补齐 {@code position_tags}（设计 §5.3 账本）。
 * 有归属持仓已有标签时按本交易计划原地重算（字段不一致才更新，保留原行 id/createdAt）；
 * 无归属旧持仓只匹配无交易归属的计划（V66 D3），已有标签保留、不会借用其他交易的计划。
 *
 * <p>成交与下单在时间上是分离的：执行计划时只生成订单，持仓要等成交才出现，
 * 所以用对账补齐而不是在 execute 里同步写标签。对账按键集游标分页遍历全部候选持仓。
 */
@Component
@RequiredArgsConstructor
@Slf4j
public class PositionTagReconciler {

    private static final int BATCH = 200;

    private final PositionRepository positionRepository;
    private final PositionTagRepository positionTagRepository;
    private final PositionPlanRepository planRepository;

    @Scheduled(fixedDelayString = "${tradepulse.position.tag-reconcile-millis:60000}")
    @Transactional
    public void reconcile() {
        long lastId = 0L;
        int checked = 0;
        int tagged = 0;
        int corrected = 0;
        while (true) {
            List<Position> positions = positionRepository.findTagReconcileCandidatesAfter(
                    lastId, PageRequest.of(0, BATCH));
            if (positions == null || positions.isEmpty()) {
                break;
            }
            List<Long> positionIds = positions.stream().map(Position::getId).toList();
            Map<Long, PositionTag> tagsByPositionId = new HashMap<>();
            for (PositionTag tag : positionTagRepository.findByPositionIdIn(positionIds)) {
                tagsByPositionId.put(tag.getPositionId(), tag);
            }
            for (Position position : positions) {
                checked++;
                PositionTag existing = tagsByPositionId.get(position.getId());
                if (existing != null && position.getTradeTaskId() == null) {
                    // 无归属旧持仓无法判定归属：保留原标签，不猜测、不借用交易计划
                    continue;
                }
                // 多空并存 / 同向多桶：先按交易归属在仓库查询内过滤，再按持仓方向挑计划，优先同一资金桶
                List<PositionPlan> plans = PositionPlanRepository.findExecutedCandidatesFor(
                        planRepository,
                        position.getAccountId(),
                        position.getInstrumentId(),
                        position.getTradeTaskId());
                Optional<PositionPlan> matched = PositionPlanMatcher.latestFor(plans, position);
                if (matched.isEmpty()) {
                    continue;
                }
                PositionPlan plan = matched.get();
                Layer layer = layerFor(plan);
                String period = periodOf(plan);
                BigDecimal riskAmount = riskAmountOf(plan);
                BigDecimal riskPct = riskPctOf(plan);
                if (existing == null) {
                    PositionTag tag = PositionTag.of(position.getId(), layer);
                    tag.setPeriod(period);
                    tag.setRiskAmount(riskAmount);
                    tag.setRiskPct(riskPct);
                    positionTagRepository.save(tag);
                    tagged++;
                    continue;
                }
                if (!sameTag(existing, layer, period, riskAmount, riskPct)) {
                    // 原地纠正同一行，保留 id / createdAt，只改不一致字段
                    if (!Objects.equals(existing.getLayer(), layer.name())) {
                        existing.setLayer(layer.name());
                    }
                    if (!Objects.equals(existing.getPeriod(), period)) {
                        existing.setPeriod(period);
                    }
                    if (!decimalEquals(existing.getRiskAmount(), riskAmount)) {
                        existing.setRiskAmount(riskAmount);
                    }
                    if (!decimalEquals(existing.getRiskPct(), riskPct)) {
                        existing.setRiskPct(riskPct);
                    }
                    positionTagRepository.save(existing);
                    corrected++;
                }
            }
            long nextLastId = positions.get(positions.size() - 1).getId();
            if (nextLastId <= lastId) {
                break;
            }
            lastId = nextLastId;
            if (positions.size() < BATCH) {
                break;
            }
        }
        if (tagged > 0 || corrected > 0) {
            log.info("持仓标签对账：核对 {} 行，补写 {} 笔，纠正 {} 笔", checked, tagged, corrected);
        }
    }

    private static boolean sameTag(
            PositionTag tag, Layer layer, String period, BigDecimal riskAmount, BigDecimal riskPct) {
        return Objects.equals(tag.getLayer(), layer.name())
                && Objects.equals(tag.getPeriod(), period)
                && decimalEquals(tag.getRiskAmount(), riskAmount)
                && decimalEquals(tag.getRiskPct(), riskPct);
    }

    private static boolean decimalEquals(BigDecimal left, BigDecimal right) {
        if (left == null || right == null) {
            return left == null && right == null;
        }
        return left.compareTo(right) == 0;
    }

    static Layer layerFor(PositionPlan plan) {
        return "POSITION".equalsIgnoreCase(periodOf(plan)) ? Layer.CORE : Layer.SATELLITE;
    }

    static String periodOf(PositionPlan plan) {
        String input = plan.getInput();
        int idx = input == null ? -1 : input.indexOf("\"period\"");
        if (idx < 0) {
            return null;
        }
        int colon = input.indexOf(':', idx);
        int quoteStart = input.indexOf('"', colon + 1);
        int quoteEnd = quoteStart < 0 ? -1 : input.indexOf('"', quoteStart + 1);
        if (quoteStart < 0 || quoteEnd < 0) {
            return null;
        }
        return input.substring(quoteStart + 1, quoteEnd);
    }

    static BigDecimal riskAmountOf(PositionPlan plan) {
        return computedDecimalOf(plan, "riskBudget");
    }

    static BigDecimal riskPctOf(PositionPlan plan) {
        return computedDecimalOf(plan, "riskPct");
    }

    private static BigDecimal computedDecimalOf(PositionPlan plan, String key) {
        String computed = plan.getComputed();
        int idx = computed == null ? -1 : computed.indexOf("\"" + key + "\"");
        if (idx < 0) {
            return null;
        }
        int colon = computed.indexOf(':', idx);
        int quoteStart = computed.indexOf('"', colon + 1);
        int quoteEnd = quoteStart < 0 ? -1 : computed.indexOf('"', quoteStart + 1);
        if (quoteStart < 0 || quoteEnd < 0) {
            return null;
        }
        try {
            return new BigDecimal(computed.substring(quoteStart + 1, quoteEnd));
        } catch (NumberFormatException ex) {
            return null;
        }
    }
}
