package com.tradepulse.paper.service;

import java.math.BigDecimal;
import java.math.RoundingMode;
import java.time.Instant;
import java.util.ArrayList;
import java.util.List;
import java.util.HashMap;
import java.util.Map;
import java.util.Objects;
import java.util.Optional;

import org.springframework.data.domain.PageRequest;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;

import com.tradepulse.marketdata.repo.InstrumentRepository;
import com.tradepulse.paper.domain.Account;
import com.tradepulse.paper.domain.Position;
import com.tradepulse.paper.dto.response.PositionResponse;
import com.tradepulse.paper.repo.FillRepository;
import com.tradepulse.paper.repo.PositionRepository;
import com.tradepulse.position.domain.PositionPlan;
import com.tradepulse.position.domain.PositionPlanMatcher;
import com.tradepulse.position.repo.PositionPlanRepository;
import com.tradepulse.position.repo.StrategyAllocationRepository;
import com.tradepulse.position.service.AccountValuationService;
import com.tradepulse.trade.domain.TradeTask;
import com.tradepulse.trade.repo.TradeTaskRepository;

import lombok.RequiredArgsConstructor;
import lombok.extern.slf4j.Slf4j;
import tools.jackson.databind.json.JsonMapper;

/**
 * 持仓实时视图（需求 §16.4 下单后实时持仓）：在存储持仓（quantity / avgPrice，由执行引擎
 * 在成交时 upsert）之上补充展示字段——现价、市值、浮动盈亏、止损 / 止盈、成交来源统计。
 *
 * <ul>
 *   <li>现价（2026-12-08 起，需求 §16.4 随行情刷新）：{@link AccountValuationService#latestClose}
 *       ——5m / 15m / 1h / 4h / 1d 里 open_time 最新的一根收盘价（同一 open_time 取更细周期）；
 *       取不到再退估值口径 markPrice（1d → 1h），仍取不到回退建仓均价并标记
 *       markPriceSource = AVG_PRICE。来源标记只有 CANDLE / AVG_PRICE 两档，
 *       取价规则由前端在悬停说明里解释；</li>
 *   <li>止损 / 止盈（需求 A12）：同账户同标的、<b>方向一致</b>、最近一次 EXECUTED 计划 input 的
 *       stop / target；计划方向取计划 input 的 side；找不到为 null；</li>
 *   <li>来源：该账户该标的存在同方向成交记录为 FILLS，否则 LEGACY（历史或导入数据）。</li>
 * </ul>
 *
 * <p>只读视图，不落库；只用于 getAccount / updateAccount / 标记测试账户等账户详情接口
 * （listAccounts 不增强，行情图账户下拉会频繁调用）。paper → position 单向依赖：
 * 只复用 position 包的只读能力，不引入 Bean 循环。
 */
@Service
@RequiredArgsConstructor
@Slf4j
public class PaperPositionViewService {

    static final String MARK_SOURCE_CANDLE = "CANDLE";
    static final String MARK_SOURCE_AVG_PRICE = "AVG_PRICE";
    static final String SOURCE_FILLS = "FILLS";
    static final String SOURCE_LEGACY = "LEGACY";
    static final String DIRECTION_LONG = "LONG";
    static final String DIRECTION_SHORT = "SHORT";

    private static final BigDecimal HUNDRED = BigDecimal.valueOf(100);
    /** 浮动盈亏百分比的小数位（百分点，4 位小数）。 */
    private static final int PCT_SCALE = 4;

    private final PositionRepository positionRepository;
    private final InstrumentRepository instrumentRepository;
    private final FillRepository fillRepository;
    private final PositionPlanRepository planRepository;
    private final StrategyAllocationRepository allocationRepository;
    private final AccountValuationService valuationService;
    private final TradeTaskRepository tradeTaskRepository;
    private final JsonMapper jsonMapper;

    /** 账户详情用增强持仓（按标的 id 升序，与既有排序一致）。 */
    @Transactional(readOnly = true)
    public List<PositionResponse> enhancedPositions(Account account) {
        List<Position> positions =
                positionRepository.findByAccountIdOrderByInstrumentIdAsc(account.getId());
        // V66 D3：批量解析归属交易 publicId / 名称，避免逐行查询
        List<Long> tradeTaskIds = positions.stream()
                .map(Position::getTradeTaskId)
                .filter(Objects::nonNull)
                .distinct()
                .toList();
        Map<Long, TradeTask> tradeTasks = new HashMap<>();
        if (!tradeTaskIds.isEmpty()) {
            for (TradeTask task : tradeTaskRepository.findAllById(tradeTaskIds)) {
                tradeTasks.put(task.getId(), task);
            }
        }
        List<PositionResponse> items = new ArrayList<>(positions.size());
        for (Position position : positions) {
            items.add(toEnhancedResponse(account, position, tradeTasks));
        }
        return items;
    }

    private PositionResponse toEnhancedResponse(
            Account account, Position position, Map<Long, TradeTask> tradeTasks) {
        // 现价：最新价（5m/15m/1h/4h/1d 中 open_time 最新，需求 §16.4 随行情刷新）；
        // 取不到退估值口径 markPrice（1d → 1h），都取不到回退均价
        Optional<BigDecimal> mark = valuationService.latestClose(position.getInstrumentId())
                .or(() -> valuationService.markPrice(position.getInstrumentId()));
        BigDecimal markPrice = mark.orElse(position.getAvgPrice());
        String markPriceSource = mark.isPresent() ? MARK_SOURCE_CANDLE : MARK_SOURCE_AVG_PRICE;

        BigDecimal quantity = position.getQuantity();
        String direction = directionOf(position);
        boolean isLong = DIRECTION_LONG.equals(direction);
        BigDecimal marketValue = quantity.multiply(markPrice);
        // 需求 A12：多头 (现价 − 均价) × 数量；空头 (均价 − 现价) × 数量
        BigDecimal unrealizedPnl = isLong
                ? markPrice.subtract(position.getAvgPrice()).multiply(quantity)
                : position.getAvgPrice().subtract(markPrice).multiply(quantity);
        BigDecimal cost = position.getAvgPrice().multiply(quantity);
        String unrealizedPnlPct = cost.signum() == 0
                ? "0"
                : unrealizedPnl.multiply(HUNDRED).divide(cost, PCT_SCALE, RoundingMode.HALF_UP)
                        .stripTrailingZeros().toPlainString();

        // 有效保证金：持仓 margin 大于 0 取它，否则取数量 × 均价（旧引擎建的存量行 margin = 0）
        BigDecimal effectiveMargin = position.getMargin() != null && position.getMargin().signum() > 0
                ? position.getMargin()
                : quantity.multiply(position.getAvgPrice());
        String marginReturnPct = effectiveMargin.signum() == 0
                ? null
                : unrealizedPnl.multiply(HUNDRED)
                        .divide(effectiveMargin, PCT_SCALE, RoundingMode.HALF_UP)
                        .stripTrailingZeros().toPlainString();

        // 止损 / 止盈：同账户同标的、方向一致、优先同一资金桶的最近一次 EXECUTED 计划
        BigDecimal stopPrice = null;
        BigDecimal targetPrice = null;
        PositionPlan plan = latestExecutedPlanOfDirection(
                account.getId(), position.getInstrumentId(), position)
                .orElse(null);
        if (plan != null) {
            BigDecimal[] stopTarget = parseStopTarget(plan);
            stopPrice = stopTarget[0];
            targetPrice = stopTarget[1];
        }

        // 成交来源统计：fills 经 orders 关联；只统计同方向的成交（orders.direction 缺省 LONG）。
        // V66 D3：有交易归属的行只统计同一交易的订单成交；无归属保持现有取法。
        FillRepository.FillSummary fills = position.getTradeTaskId() == null
                ? fillRepository.summarizeByAccountAndInstrumentAndDirection(
                        account.getId(), position.getInstrumentId(), direction)
                : fillRepository.summarizeByAccountAndInstrumentAndDirectionAndTradeTask(
                        account.getId(), position.getInstrumentId(), direction, position.getTradeTaskId());
        long fillCount = fills == null ? 0 : fills.getFillCount();
        Instant firstFillAt = fills == null ? null : fills.getFirstAt();
        Instant lastFillAt = fills == null ? null : fills.getLastAt();

        String allocationPublicId = position.getAllocationId() == null
                ? null
                : allocationRepository.findById(position.getAllocationId())
                        .map(allocation -> allocation.getPublicId().toString())
                        .orElse(null);

        TradeTask owner = position.getTradeTaskId() == null
                ? null
                : tradeTasks.get(position.getTradeTaskId());
        return new PositionResponse(
                position.getInstrumentId(),
                decimalString(quantity),
                decimalString(position.getAvgPrice()),
                instrumentRepository.findByInstrumentId(position.getInstrumentId())
                        .map(instrument -> instrument.getName())
                        .orElse(null),
                direction,
                decimalString(markPrice),
                markPriceSource,
                decimalString(marketValue),
                decimalString(unrealizedPnl),
                unrealizedPnlPct,
                account.getCurrency(),
                decimalString(stopPrice),
                decimalString(targetPrice),
                fillCount,
                firstFillAt,
                lastFillAt,
                fillCount > 0 ? SOURCE_FILLS : SOURCE_LEGACY,
                position.getLeverage() == null ? 1 : position.getLeverage(),
                decimalString(position.getMargin()),
                // 1 倍多头不参与强平：不展示强平价
                isLong && intValue(position.getLeverage()) == 1
                        ? null
                        : decimalString(position.getLiquidationPrice()),
                marginReturnPct,
                allocationPublicId,
                position.getId(),
                owner == null ? null : owner.getPublicId().toString(),
                owner == null ? null : owner.getName());
    }

    /** 持仓方向：取自 direction 列；为空按 LONG（旧持仓）。 */
    private static String directionOf(Position position) {
        String direction = position.getDirection();
        return direction == null || direction.isBlank() || DIRECTION_LONG.equalsIgnoreCase(direction.trim())
                ? DIRECTION_LONG
                : DIRECTION_SHORT;
    }

    private static int intValue(Integer leverage) {
        return leverage == null ? 1 : leverage;
    }

    /**
     * 同账户同标的、方向一致、优先同一资金桶的最近一次 EXECUTED 计划：取最近 50 条交给
     * {@link PositionPlanMatcher}，避免多空并存 / 同向多桶时套用别的计划。
     */
    private Optional<PositionPlan> latestExecutedPlanOfDirection(
            Long accountId, String instrumentId, Position position) {
        List<PositionPlan> plans = planRepository
                .findByAccountIdAndInstrumentIdAndStatusOrderByCreatedAtDesc(
                        accountId, instrumentId, PositionPlan.Status.EXECUTED.name(), PageRequest.of(0, 50));
        // V66 D3：有交易归属的行只取同一交易的计划；无归属保持现有取法
        List<PositionPlan> scoped = position.getTradeTaskId() == null
                ? plans
                : plans.stream()
                        .filter(plan -> Objects.equals(position.getTradeTaskId(), plan.getTradeTaskId()))
                        .toList();
        return PositionPlanMatcher.latestFor(scoped, position);
    }

    /** 计划 input JSON 的 stop / target；JSON 非法或字段缺失 / 非数字时为 null（不阻断视图）。 */
    private BigDecimal[] parseStopTarget(PositionPlan plan) {
        BigDecimal stop = null;
        BigDecimal target = null;
        try {
            Map<?, ?> input = jsonMapper.readValue(plan.getInput(), Map.class);
            stop = decimalOf(input == null ? null : input.get("stop"));
            target = decimalOf(input == null ? null : input.get("target"));
        } catch (RuntimeException ex) {
            log.warn("计划 {} 的 input 解析失败，止损止盈置空：{}", plan.getPublicId(), ex.getMessage());
        }
        return new BigDecimal[] {stop, target};
    }

    private static BigDecimal decimalOf(Object raw) {
        if (raw == null) {
            return null;
        }
        try {
            return new BigDecimal(String.valueOf(raw).trim());
        } catch (NumberFormatException ex) {
            return null;
        }
    }

    private static String decimalString(BigDecimal value) {
        return value == null ? null : value.stripTrailingZeros().toPlainString();
    }
}
