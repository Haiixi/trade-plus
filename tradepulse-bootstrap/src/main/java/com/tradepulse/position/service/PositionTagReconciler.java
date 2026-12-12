package com.tradepulse.position.service;

import java.math.BigDecimal;
import java.util.List;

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
 * 用最近一次 EXECUTED 计划补齐 {@code position_tags}（设计 §5.3 账本）。
 *
 * <p>成交与下单在时间上是分离的：执行计划时只生成订单，持仓要等成交才出现，
 * 所以用对账补齐而不是在 execute 里同步写标签。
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
        List<Position> positions = positionRepository.findAll(PageRequest.of(0, BATCH)).getContent();
        int tagged = 0;
        for (Position position : positions) {
            if (positionTagRepository.findByPositionId(position.getId()).isPresent()) {
                continue;
            }
            // 多空并存 / 同向多桶：按持仓方向挑计划，优先同一资金桶
            List<PositionPlan> plans = planRepository
                    .findByAccountIdAndInstrumentIdAndStatusOrderByCreatedAtDesc(
                            position.getAccountId(),
                            position.getInstrumentId(),
                            PositionPlan.Status.EXECUTED.name(),
                            PageRequest.of(0, 50));
            PositionTag tag = PositionPlanMatcher.latestFor(plans, position)
                    .map(plan -> buildTag(position, plan))
                    .orElse(null);
            if (tag == null) {
                continue;
            }
            positionTagRepository.save(tag);
            tagged++;
        }
        if (tagged > 0) {
            log.info("持仓标签对账：补写 {} 笔", tagged);
        }
    }

    private PositionTag buildTag(Position position, PositionPlan plan) {
        Layer layer = layerFor(plan);
        PositionTag tag = PositionTag.of(position.getId(), layer);
        tag.setPeriod(periodOf(plan));
        tag.setRiskAmount(riskAmountOf(plan));
        return tag;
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
        String computed = plan.getComputed();
        int idx = computed == null ? -1 : computed.indexOf("\"riskBudget\"");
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
