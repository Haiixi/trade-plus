package com.tradepulse.alert.service;

import java.math.BigDecimal;
import java.util.ArrayList;
import java.util.HashMap;
import java.util.List;
import java.util.Map;
import java.util.Optional;
import java.util.Set;
import java.util.UUID;

import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;

import com.tradepulse.alert.domain.AlertEvent;
import com.tradepulse.alert.dto.response.AlertViews;
import com.tradepulse.alert.support.AlertTexts;
import com.tradepulse.marketdata.domain.Instrument;
import com.tradepulse.marketdata.repo.InstrumentRepository;
import com.tradepulse.paper.domain.Account;
import com.tradepulse.paper.domain.Order;
import com.tradepulse.paper.repo.AccountRepository;
import com.tradepulse.paper.repo.OrderRepository;
import com.tradepulse.position.repo.PositionPlanRepository;
import com.tradepulse.strategy.domain.Signal;
import com.tradepulse.strategy.domain.Strategy;
import com.tradepulse.strategy.repo.SignalRepository;
import com.tradepulse.strategy.repo.StrategyRepository;
import com.tradepulse.trade.domain.TradeTask;
import com.tradepulse.trade.repo.TradeTaskRepository;

import lombok.RequiredArgsConstructor;
import tools.jackson.databind.json.JsonMapper;

/**
 * 提醒事件的「理由详情」（需求 §16.7，API §14.2）：触发条件、关键数值、来源、建议动作与语义化深链。
 *
 * <p>读取列表时按 payload + 关联实体现算，不落库、不改历史事件；页内对同一 id 的关联实体
 * 查询做缓存（{@link Cache}），200 条一页不产生 N×M 次重复查询。payload 已知键收录在
 * {@link #renderValue} 的字典里，未知键直接跳过——绝不把英文字段名输出给用户。
 */
@Service
@RequiredArgsConstructor
public class AlertEventDetailService {

    /** 风控类事件：payload 键统一走「键 → 中文标签」字典渲染。 */
    private static final Set<String> RISK_TYPES = Set.of(
            "RISK_LIMIT_BREACH",
            "DRAWDOWN_ALERT",
            "RISK_LEVEL_CHANGED",
            "SL_TP_TRIGGERED",
            "LIQUIDITY_GATE_TRIGGERED",
            "LADDER_PROMOTED",
            "LADDER_DEMOTED",
            "DAILY_REPORT",
            "POSITION_LIQUIDATED",
            "MARGIN_WARNING");

    /** 风控类的建议动作，按类型一句。 */
    private static final Map<String, String> RISK_ACTIONS = Map.of(
            "RISK_LIMIT_BREACH", "检查持仓与限额，必要时减仓",
            "DRAWDOWN_ALERT", "当日交易已被暂停，请评估是否继续",
            "RISK_LEVEL_CHANGED", "检查持仓与限额，必要时减仓",
            "SL_TP_TRIGGERED", "价格已触及止损 / 止盈位，请确认持仓",
            "LIQUIDITY_GATE_TRIGGERED", "该标的当前流动性不足或不在交易时段，信号未执行",
            "LADDER_PROMOTED", "到策略页查看额度变化",
            "LADDER_DEMOTED", "到策略页查看额度变化",
            "DAILY_REPORT", "查看当日交易汇总",
            "POSITION_LIQUIDATED", "该持仓已被强平了结，到模拟盘查看账户与剩余持仓",
            "MARGIN_WARNING", "到模拟盘持仓页减仓或追加保证金");

    private final OrderRepository orderRepository;
    private final AccountRepository accountRepository;
    private final InstrumentRepository instrumentRepository;
    private final SignalRepository signalRepository;
    private final StrategyRepository strategyRepository;
    private final TradeTaskRepository tradeTaskRepository;
    private final PositionPlanRepository planRepository;
    private final JsonMapper jsonMapper;

    /** 一页事件的详情：共享页内缓存，避免同 id 重复查询。 */
    @Transactional(readOnly = true)
    public List<AlertViews.Detail> details(List<AlertEvent> events) {
        Cache cache = new Cache();
        return events.stream().map(event -> detail(event, cache)).toList();
    }

    /** 单条事件的详情（每次独立缓存）。 */
    @Transactional(readOnly = true)
    public AlertViews.Detail detail(AlertEvent event) {
        return detail(event, new Cache());
    }

    private AlertViews.Detail detail(AlertEvent event, Cache cache) {
        Map<String, Object> payload = parsePayload(event.getPayload());
        AlertViews.Detail base = baseDetail(event, payload, cache);
        AlertViews.Link tradeLink = tradeLink(payload, cache);
        if (tradeLink == null
                || base.links().stream().anyMatch(link -> "trade".equals(link.kind()))) {
            return base;
        }
        List<AlertViews.Link> links = new ArrayList<>(base.links());
        links.add(tradeLink);
        return new AlertViews.Detail(
                base.trigger(), base.facts(), base.source(), base.suggestedAction(), links);
    }

    private AlertViews.Detail baseDetail(
            AlertEvent event, Map<String, Object> payload, Cache cache) {
        String type = event.getEventType() == null ? "" : event.getEventType();
        if ("SIGNAL_CREATED".equals(type)) {
            return signalDetail(event, payload, cache);
        }
        if ("ORDER_FILLED".equals(type) || "ORDER_REJECTED".equals(type)) {
            return orderDetail(event, payload, cache);
        }
        if (RISK_TYPES.contains(type) && payload != null) {
            return riskDetail(event, payload, cache);
        }
        return fallbackDetail(event, payload, cache);
    }

    /** 交易深链（需求 §5.8 / 提醒带交易深链）：payload 里的交易 publicId 或内部 id。 */
    private AlertViews.Link tradeLink(Map<String, Object> payload, Cache cache) {
        if (payload == null) {
            return null;
        }
        String publicId = textOf(payload, "tradeTaskPublicId");
        if (publicId == null) {
            TradeTask task = cache.task(longOf(payload.get("tradeTaskId")));
            publicId = task == null ? null : task.getPublicId().toString();
        }
        return publicId == null
                ? null
                : new AlertViews.Link("trade", "查看交易", null, null, null, null, publicId);
    }

    // —— SIGNAL_CREATED ——

    private AlertViews.Detail signalDetail(AlertEvent event, Map<String, Object> payload, Cache cache) {
        Signal signal = payload == null ? null : cache.signal(longOf(payload.get("signalId")));
        Strategy strategy = signal == null || signal.getStrategyId() == null
                ? null
                : cache.strategy(signal.getStrategyId());
        String instrumentId = firstNonBlank(
                textOf(payload, "instrumentId"),
                signal == null ? null : signal.getInstrumentId(),
                event.getInstrumentId());
        String interval = firstNonBlank(
                textOf(payload, "interval"),
                signal == null ? null : signal.getBarInterval());

        List<AlertViews.Fact> facts = new ArrayList<>();
        addFact(facts, "策略", strategy == null ? null : strategy.getName());
        addFact(facts, "标的", instrumentWithName(instrumentId, cache));
        addFact(facts, "周期", interval);
        addFact(facts, "方向", signal == null || signal.getSide() == null ? null : AlertTexts.sideZh(signal.getSide()));
        // 信号时间给 ISO-8601 时刻，前端按浏览器本地时区格式化（与列表「时间」列同口径）
        if (signal != null && signal.getBarTime() != null) {
            facts.add(new AlertViews.Fact("信号时间", null, signal.getBarTime().toString()));
        }

        return new AlertViews.Detail(
                "策略在 K 线收盘后给出交易信号",
                facts,
                strategy == null ? AlertTexts.eventTypeZh("SIGNAL_CREATED") : "策略「" + strategy.getName() + "」",
                "到行情图查看信号位置，或用「策略仓位」按它生成方案",
                instrumentId == null
                        ? List.of()
                        : List.of(new AlertViews.Link(
                                "market", "查看行情", instrumentId, interval, null, null, null)));
    }

    // —— ORDER_FILLED / ORDER_REJECTED ——

    private AlertViews.Detail orderDetail(AlertEvent event, Map<String, Object> payload, Cache cache) {
        Order order = payload == null ? null : cache.order(longOf(payload.get("orderId")));
        if (order == null) {
            return fallbackDetail(event, payload, cache);
        }
        Account account = cache.account(order.getAccountId());
        boolean filled = "ORDER_FILLED".equals(event.getEventType());
        String currency = account == null || account.getCurrency() == null ? "" : account.getCurrency();
        BigDecimal amount = order.getQuantity() == null || order.getPrice() == null
                ? null
                : order.getQuantity().multiply(order.getPrice());

        List<AlertViews.Fact> facts = new ArrayList<>();
        addFact(facts, "账户", accountName(account));
        addFact(facts, "标的", instrumentWithName(order.getInstrumentId(), cache));
        addFact(facts, "方向", AlertTexts.sideZh(order.getSide()));
        addFact(facts, filled ? "成交数量" : "委托数量", AlertTexts.number(order.getQuantity()));
        addFact(facts, filled ? "成交价" : "委托价", AlertTexts.money(order.getPrice(), currency));
        addFact(facts, "金额", AlertTexts.money(amount, currency));
        addFact(facts, "是否自动执行", order.isAutoExecuted() ? "是" : "否");
        if (!filled) {
            addFact(facts, "拒绝原因", AlertTexts.reasonZh(order.getRejectReason()));
        }
        // B20：订单 → 计划 → 信号 / 区域，提醒详情可完整追溯。
        String planPublicId = planPublicId(order);
        if (planPublicId != null) {
            addFact(facts, "计划", shortId(planPublicId));
            try {
                planRepository
                        .findByPublicIdAndUserId(UUID.fromString(planPublicId), event.getUserId())
                        .ifPresent(plan -> {
                            if (plan.getSignalId() != null) {
                                addFact(facts, "信号", "#" + plan.getSignalId());
                            }
                            if (plan.getZonePublicId() != null) {
                                addFact(facts, "区域", shortId(plan.getZonePublicId().toString()));
                            }
                        });
            } catch (IllegalArgumentException ignored) {
                // clientOrderId 不是合法计划 UUID 时只展示原始短 id
            }
        }

        return new AlertViews.Detail(
                filled ? "订单全部成交" : "订单被拒绝",
                facts,
                AlertTexts.accountSource(account),
                filled ? "到模拟盘查看持仓" : "检查现金与持仓后重试；仍失败请查看账户限额",
                orderLinks(order, account));
    }

    /** 从 `plan-<publicId>` 形式的 clientOrderId 提取计划 publicId。 */
    private static String planPublicId(Order order) {
        String clientOrderId = order.getClientOrderId();
        if (clientOrderId == null || !clientOrderId.startsWith("plan-")) {
            return null;
        }
        String value = clientOrderId.substring("plan-".length()).trim();
        return value.isEmpty() ? null : value;
    }

    private static String shortId(String value) {
        return value.length() <= 8 ? value : value.substring(0, 8);
    }

    /** 订单相关深链：模拟盘持仓 + 所属交易（有交易归因时）。 */
    private List<AlertViews.Link> orderLinks(Order order, Account account) {
        List<AlertViews.Link> links = new ArrayList<>();
        if (account != null) {
            links.add(new AlertViews.Link(
                    "paper", "查看持仓", null, null, account.getPublicId().toString(), null, null));
        }
        if (order.getTradeTaskId() != null) {
            tradeTaskRepository.findById(order.getTradeTaskId())
                    .ifPresent(task -> links.add(new AlertViews.Link(
                            "trade", "查看交易", null, null, null, null,
                            task.getPublicId().toString())));
        }
        return links;
    }

    // —— 风控类：payload 键 → 中文标签字典 ——

    private AlertViews.Detail riskDetail(AlertEvent event, Map<String, Object> payload, Cache cache) {
        Account account = payload.containsKey("accountId")
                ? cache.account(longOf(payload.get("accountId")))
                : null;
        return new AlertViews.Detail(
                triggerTitle(event),
                renderPayload(payload, cache),
                sourceOf(event, payload, cache, account),
                RISK_ACTIONS.getOrDefault(event.getEventType(), "查看相关页面了解详情"),
                account == null
                        ? List.of()
                        : List.of(new AlertViews.Link(
                                "position", "查看持仓", null, null,
                                account.getPublicId().toString(), null, null)));
    }

    // —— 兜底：类型未知或数据查不到 ——

    private AlertViews.Detail fallbackDetail(AlertEvent event, Map<String, Object> payload, Cache cache) {
        return new AlertViews.Detail(
                triggerTitle(event),
                payload == null ? List.of() : renderPayload(payload, cache),
                AlertTexts.eventTypeZh(event.getEventType()),
                "查看相关页面了解详情",
                List.of());
    }

    /**
     * 触发条件取事件标题，且与列表标题同一套读取时人话化（先按已知历史格式改写，
     * 再把残留记号 LOW/MEDIUM/HIGH、周期档、{@code R:R}、{@code 1.5x} 转中文）——
     * 同一页面上列表标题与理由详情的触发条件口径一致；落库文本不改。
     */
    private static String triggerTitle(AlertEvent event) {
        return AlertTexts.humanizeCodes(AlertTexts.humanizeTitle(event.getTitle()));
    }

    /**
     * payload → facts 的「键 → 中文标签」字典：只渲染已知键，未知键直接跳过
     * （不把英文字段名输出给用户）。按 payload 原有顺序输出。
     */
    private List<AlertViews.Fact> renderPayload(Map<String, Object> payload, Cache cache) {
        List<AlertViews.Fact> facts = new ArrayList<>();
        Account account = payload.containsKey("accountId")
                ? cache.account(longOf(payload.get("accountId")))
                : null;
        String currency = account == null || account.getCurrency() == null ? "" : account.getCurrency();
        for (Map.Entry<String, Object> entry : payload.entrySet()) {
            String key = entry.getKey();
            Object value = entry.getValue();
            if (value == null || (value instanceof String text && text.isBlank())) {
                continue;
            }
            switch (key) {
                case "accountId" -> addFact(facts, "账户", accountName(account));
                case "instrumentId" -> addFact(facts, "标的", instrumentWithName(String.valueOf(value), cache));
                // planPublicId / signalId 对用户没有意义（一串内部 ID），不输出；账户入口由 accountId 深链提供
                case "interval" -> addFact(facts, "周期", String.valueOf(value));
                case "strategyId" -> addFact(facts, "策略", strategyName(longOf(value), cache));
                case "side" -> addFact(facts, "方向", AlertTexts.sideZh(value));
                case "qty" -> addFact(facts, "数量", AlertTexts.number(value));
                case "price" -> addFact(facts, "价格", AlertTexts.number(value));
                case "ruleCode" -> addFact(facts, "触发规则", AlertTexts.checkCodeZh(String.valueOf(value)));
                case "failedChecks", "checks" -> addFact(facts, "触发规则", renderChecks(value));
                case "usagePct" -> addFact(facts, "保证金占用", AlertTexts.pct(value));
                case "exposure" -> addFact(facts, "敞口", AlertTexts.multiple(value));
                case "riskPct" -> addFact(facts, "单笔风险", AlertTexts.pct(value));
                case "drawdownPct" -> addFact(facts, "回撤", AlertTexts.pct(value));
                case "lossPct" -> addFact(facts, "日亏损", AlertTexts.pct(value));
                case "consecutiveRejections" -> addFact(facts, "连续被拒次数", AlertTexts.number(value));
                case "consecutiveLosses" -> addFact(facts, "连续亏损笔数", AlertTexts.number(value));
                case "lastReason" -> addFact(facts, "最近原因", AlertTexts.reasonZh(String.valueOf(value)));
                case "fromLevel" -> addFact(facts, "变化前等级", AlertTexts.riskLevelZh(value));
                case "toLevel" -> addFact(facts, "变化后等级", AlertTexts.riskLevelZh(value));
                case "kind" -> addFact(facts, "类型", AlertTexts.slTpKindZh(value));
                case "date" -> addFact(facts, "日期", String.valueOf(value));
                case "closedTrades" -> addFact(facts, "平仓笔数", AlertTexts.number(value));
                case "wins" -> addFact(facts, "盈利笔数", AlertTexts.number(value));
                case "realizedPnl" -> addFact(facts, "已实现盈亏", AlertTexts.money(value, currency));
                case "orderCount" -> addFact(facts, "订单数", AlertTexts.number(value));
                case "openPositions" -> addFact(facts, "持仓数", AlertTexts.number(value));
                // 强平 / 逼近强平（需求 A12）
                case "direction" -> addFact(facts, "方向", AlertTexts.directionZh(String.valueOf(value)));
                case "leverage" -> addFact(facts, "杠杆", AlertTexts.multiple(value));
                case "liquidationPrice" -> addFact(facts, "强平价", AlertTexts.number(value));
                case "fillPrice" -> addFact(facts, "成交价", AlertTexts.number(value));
                case "quantity" -> addFact(facts, "数量", AlertTexts.number(value));
                case "returnedMargin" -> addFact(facts, "退回保证金", AlertTexts.money(value, currency));
                case "markPrice" -> addFact(facts, "现价", AlertTexts.number(value));
                case "adversePct" -> addFact(facts, "不利变动", AlertTexts.pct(value));
                case "thresholdPct" -> addFact(facts, "告警阈值", AlertTexts.pct(value));
                default -> {
                    // 未知键：跳过，不输出英文字段名
                }
            }
        }
        return facts;
    }

    /** failedChecks / checks：{@code [{code, detail}]} → 「中文名 + 明细；…」。 */
    private String renderChecks(Object raw) {
        if (!(raw instanceof List<?> checks)) {
            return String.valueOf(raw);
        }
        StringBuilder sb = new StringBuilder();
        for (Object item : checks) {
            if (!(item instanceof Map<?, ?> check)) {
                continue;
            }
            if (!sb.isEmpty()) {
                sb.append("；");
            }
            Object code = check.get("code");
            Object detail = check.get("detail");
            sb.append(code == null ? "" : AlertTexts.checkCodeZh(String.valueOf(code)));
            if (detail != null && !String.valueOf(detail).isBlank()) {
                if (!sb.isEmpty()) {
                    sb.append("：");
                }
                // 句子里残留的原始记号（LOW / INTRADAY / R:R / 1.5x）一并人话化
                sb.append(AlertTexts.humanizeCodes(String.valueOf(detail)));
            }
        }
        return sb.isEmpty() ? null : sb.toString();
    }

    private String sourceOf(AlertEvent event, Map<String, Object> payload, Cache cache, Account account) {
        if (account != null) {
            return AlertTexts.accountSource(account);
        }
        String strategy = strategyName(longOf(payload.get("strategyId")), cache);
        if (strategy != null) {
            return "策略「" + strategy + "」";
        }
        return AlertTexts.eventTypeZh(event.getEventType());
    }

    // —— 小工具 ——

    /** value 为 null 或空白时跳过，不输出空标签。 */
    private static void addFact(List<AlertViews.Fact> facts, String label, String value) {
        if (value != null && !value.isBlank()) {
            facts.add(new AlertViews.Fact(label, value, null));
        }
    }

    private static String accountName(Account account) {
        if (account == null) {
            return null;
        }
        return account.getName() == null || account.getName().isBlank() ? "未命名账户" : account.getName();
    }

    /** 标的展示：代码（中文名）；标的库查不到时只有代码。 */
    private String instrumentWithName(String instrumentId, Cache cache) {
        if (instrumentId == null || instrumentId.isBlank()) {
            return null;
        }
        Instrument instrument = cache.instrument(instrumentId);
        if (instrument != null && instrument.getName() != null && !instrument.getName().isBlank()) {
            return instrumentId + "（" + instrument.getName() + "）";
        }
        return instrumentId;
    }

    private String strategyName(Long strategyId, Cache cache) {
        if (strategyId == null) {
            return null;
        }
        Strategy strategy = cache.strategy(strategyId);
        if (strategy != null && strategy.getName() != null && !strategy.getName().isBlank()) {
            return strategy.getName();
        }
        return null;
    }

    private static String textOf(Map<String, Object> payload, String key) {
        if (payload == null) {
            return null;
        }
        Object value = payload.get(key);
        return value == null || String.valueOf(value).isBlank() ? null : String.valueOf(value).trim();
    }

    private static String firstNonBlank(String... values) {
        for (String value : values) {
            if (value != null && !value.isBlank()) {
                return value;
            }
        }
        return null;
    }

    private static Long longOf(Object raw) {
        if (raw == null) {
            return null;
        }
        try {
            return Long.valueOf(String.valueOf(raw).trim());
        } catch (NumberFormatException ex) {
            return null;
        }
    }

    /** payload 是 JSON 对象时返回保序 Map；空 / 非法 / 非对象返回 null。 */
    private Map<String, Object> parsePayload(String payload) {
        if (payload == null || payload.isBlank()) {
            return null;
        }
        try {
            Map<String, Object> map = jsonMapper.readValue(payload, Map.class);
            return map == null || map.isEmpty() ? null : map;
        } catch (RuntimeException ex) {
            return null;
        }
    }

    /** 页内缓存：同一 id 的关联实体只查一次（Optional 包装以缓存「查不到」）。 */
    private final class Cache {

        private final Map<Long, Optional<Account>> accounts = new HashMap<>();
        private final Map<Long, Optional<Order>> orders = new HashMap<>();
        private final Map<Long, Optional<Signal>> signals = new HashMap<>();
        private final Map<Long, Optional<Strategy>> strategies = new HashMap<>();
        private final Map<Long, Optional<TradeTask>> tasks = new HashMap<>();
        private final Map<String, Optional<Instrument>> instruments = new HashMap<>();

        Account account(Long id) {
            if (id == null) {
                return null;
            }
            return accounts.computeIfAbsent(id, key -> accountRepository.findById(key))
                    .orElse(null);
        }

        Order order(Long id) {
            if (id == null) {
                return null;
            }
            return orders.computeIfAbsent(id, key -> orderRepository.findById(key))
                    .orElse(null);
        }

        Signal signal(Long id) {
            if (id == null) {
                return null;
            }
            return signals.computeIfAbsent(id, key -> signalRepository.findById(key))
                    .orElse(null);
        }

        Strategy strategy(Long id) {
            if (id == null) {
                return null;
            }
            return strategies.computeIfAbsent(id, key -> strategyRepository.findById(key))
                    .orElse(null);
        }

        TradeTask task(Long id) {
            if (id == null) {
                return null;
            }
            return tasks.computeIfAbsent(id, key -> tradeTaskRepository.findById(key))
                    .orElse(null);
        }

        Instrument instrument(String instrumentId) {
            if (instrumentId == null || instrumentId.isBlank()) {
                return null;
            }
            return instruments.computeIfAbsent(instrumentId, key ->
                    instrumentRepository.findByInstrumentId(key))
                    .orElse(null);
        }
    }
}
