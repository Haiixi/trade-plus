package com.tradepulse.execution;

import java.math.BigDecimal;
import java.util.ArrayList;
import java.util.HashMap;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.Objects;

import com.tradepulse.exchange.domain.Connection;
import com.tradepulse.execution.domain.OrderSubmitIntent;
import com.tradepulse.paper.domain.Account;
import com.tradepulse.paper.domain.Position;
import com.tradepulse.position.domain.AllocationConfig;
import com.tradepulse.position.domain.ExecutionMode;
import com.tradepulse.position.domain.PositionAllocation;
import com.tradepulse.position.domain.RiskLimit;
import com.tradepulse.position.domain.RiskLimitItem;
import com.tradepulse.position.domain.RiskLimits;
import com.tradepulse.position.domain.RiskState;
import com.tradepulse.position.domain.StrategyAllocation;
import com.tradepulse.strategy.domain.Strategy;
import com.tradepulse.subscription.domain.StrategySubscription;
import com.tradepulse.trade.domain.TradeTask;

/**
 * F-29 两阶段准入上下文：
 * <ul>
 *   <li>阶段 A（{@link #recording()}）：evaluate 正常走交易所只读预检，同时把读到的交易所事实
 *       （凭据、规格、杠杆信息、风控快照、持仓、挂单）与执行模式解析链录制下来；行为不变；</li>
 *   <li>阶段 B（{@link #replayWith(LockedInputs)}）：issue 在锁内重评时不再发起任何 HTTP，
 *       交易所事实只回放阶段 A 录制（缺失即 fail-closed），数据库读取全部来自 {@link LockedInputs}。</li>
 * </ul>
 */
public final class AdmissionEvalContext {

    /** 阶段 B 在 issue/consume 锁序内取得的全部受保护实体（只读快照）。 */
    public record LockedInputs(
            TradeTask task,
            Account account,
            Connection connection,
            StrategySubscription subscription,
            Strategy strategy,
            RiskState riskState,
            List<RiskLimit> riskLimits,
            Map<Long, List<RiskLimitItem>> riskLimitItems,
            RiskLimits effectiveRiskLimits,
            Map<Long, StrategyAllocation> allocationsById,
            StrategyAllocation fallbackBucket,
            PositionAllocation positionAllocation,
            AllocationConfig positionConfig,
            ExecutionModeResolution executionModeResolution,
            List<Position> positions,
            List<OrderSubmitIntent> lockedIntents) {
    }

    /** 单层执行模式语义值（maxNotionalPerOrder 已归一化为去尾零 plain string）。 */
    public record ExecutionModeLayer(
            String scope,
            boolean present,
            String mode,
            String maxNotionalPerOrder,
            Integer maxAutoOrdersPerDay,
            Boolean acknowledgedRisk) {
    }

    /**
     * F-29 不可变执行模式解析结果：与 {@code ExecutionModeService.resolve} 相同优先级
     * EXACT(strategy+instrument) → STRATEGY(strategy) → INSTRUMENT(instrument) →
     * ACCOUNT_DEFAULT(account) → DEFAULT(无行时的隐式 MANUAL 默认)。
     *
     * <p>{@code chain} 只记录实际参与解析的层：从最高优先适用层起，逐个记录未命中层，
     * 直到第一个命中层（含）；更高层命中后，未参与的下层不进入 chain，因此修改无影响层
     * 不会使旧许可失效。四层都不命中时，适用层均记为 absent，末尾追加一条 {@code DEFAULT}
     * present=true（mode=MANUAL、maxAutoOrdersPerDay=3、acknowledgedRisk=false）。
     */
    public record ExecutionModeResolution(
            String scope,
            String mode,
            String maxNotionalPerOrder,
            Integer maxAutoOrdersPerDay,
            boolean acknowledgedRisk,
            List<ExecutionModeLayer> chain) {

        public static final String SCOPE_EXACT = "EXACT";
        public static final String SCOPE_STRATEGY = "STRATEGY";
        public static final String SCOPE_INSTRUMENT = "INSTRUMENT";
        public static final String SCOPE_ACCOUNT_DEFAULT = "ACCOUNT_DEFAULT";
        public static final String SCOPE_DEFAULT = "DEFAULT";

        public static final String DEFAULT_MODE = "MANUAL";
        public static final int DEFAULT_MAX_AUTO_ORDERS_PER_DAY = 3;
        public static final boolean DEFAULT_ACKNOWLEDGED_RISK = false;

        public ExecutionModeResolution {
            chain = chain == null ? List.of() : List.copyOf(chain);
        }

        /** 按账户全部 execution_modes 行解析实际生效层与参与解析链。 */
        public static ExecutionModeResolution resolve(
                Long accountId,
                Long strategyId,
                String instrumentId,
                List<ExecutionMode> rows) {
            List<ExecutionMode> safeRows = rows == null
                    ? List.of()
                    : rows.stream().filter(Objects::nonNull).toList();
            String normalizedInstrument = instrumentId == null || instrumentId.isBlank()
                    ? null
                    : instrumentId.trim();
            List<ExecutionModeLayer> chain = new ArrayList<>();
            String scope = null;
            ExecutionMode hit = null;
            if (strategyId != null && normalizedInstrument != null) {
                hit = matchExact(safeRows, strategyId, normalizedInstrument);
                if (hit != null) {
                    scope = SCOPE_EXACT;
                } else {
                    chain.add(absent(SCOPE_EXACT));
                }
            }
            if (hit == null && strategyId != null) {
                hit = matchStrategy(safeRows, strategyId);
                if (hit != null) {
                    scope = SCOPE_STRATEGY;
                } else {
                    chain.add(absent(SCOPE_STRATEGY));
                }
            }
            if (hit == null && normalizedInstrument != null) {
                hit = matchInstrument(safeRows, normalizedInstrument);
                if (hit != null) {
                    scope = SCOPE_INSTRUMENT;
                } else {
                    chain.add(absent(SCOPE_INSTRUMENT));
                }
            }
            if (hit == null && accountId != null) {
                hit = matchDefault(safeRows);
                if (hit != null) {
                    scope = SCOPE_ACCOUNT_DEFAULT;
                } else {
                    chain.add(absent(SCOPE_ACCOUNT_DEFAULT));
                }
            }
            if (hit != null) {
                ExecutionModeLayer layer = present(scope, hit);
                chain.add(layer);
                return new ExecutionModeResolution(
                        scope,
                        layer.mode(),
                        layer.maxNotionalPerOrder(),
                        layer.maxAutoOrdersPerDay(),
                        Boolean.TRUE.equals(layer.acknowledgedRisk()),
                        chain);
            }
            ExecutionModeLayer defaultLayer = new ExecutionModeLayer(
                    SCOPE_DEFAULT,
                    true,
                    DEFAULT_MODE,
                    null,
                    DEFAULT_MAX_AUTO_ORDERS_PER_DAY,
                    DEFAULT_ACKNOWLEDGED_RISK);
            chain.add(defaultLayer);
            return new ExecutionModeResolution(
                    SCOPE_DEFAULT,
                    DEFAULT_MODE,
                    null,
                    DEFAULT_MAX_AUTO_ORDERS_PER_DAY,
                    DEFAULT_ACKNOWLEDGED_RISK,
                    chain);
        }

        private static ExecutionMode matchExact(
                List<ExecutionMode> rows, Long strategyId, String instrumentId) {
            for (ExecutionMode row : rows) {
                if (Objects.equals(row.getStrategyId(), strategyId)
                        && Objects.equals(row.getInstrumentId(), instrumentId)) {
                    return row;
                }
            }
            return null;
        }

        private static ExecutionMode matchStrategy(List<ExecutionMode> rows, Long strategyId) {
            for (ExecutionMode row : rows) {
                if (Objects.equals(row.getStrategyId(), strategyId)
                        && row.getInstrumentId() == null) {
                    return row;
                }
            }
            return null;
        }

        private static ExecutionMode matchInstrument(
                List<ExecutionMode> rows, String instrumentId) {
            for (ExecutionMode row : rows) {
                if (row.getStrategyId() == null
                        && Objects.equals(row.getInstrumentId(), instrumentId)) {
                    return row;
                }
            }
            return null;
        }

        private static ExecutionMode matchDefault(List<ExecutionMode> rows) {
            for (ExecutionMode row : rows) {
                if (row.getStrategyId() == null && row.getInstrumentId() == null) {
                    return row;
                }
            }
            return null;
        }

        private static ExecutionModeLayer absent(String scope) {
            return new ExecutionModeLayer(scope, false, null, null, null, null);
        }

        private static ExecutionModeLayer present(String scope, ExecutionMode row) {
            String mode = row.getMode() == null
                    ? null
                    : row.getMode().trim().toUpperCase(Locale.ROOT);
            return new ExecutionModeLayer(
                    scope,
                    true,
                    mode,
                    normalizeDecimal(row.getMaxNotionalPerOrder()),
                    row.getMaxAutoOrdersPerDay(),
                    row.isAcknowledgedRisk());
        }

        private static String normalizeDecimal(BigDecimal value) {
            return value == null ? null : value.stripTrailingZeros().toPlainString();
        }
    }

    private final Map<String, Object> venueFacts;
    private final LockedInputs locked;
    private ExecutionModeResolution executionModeResolution;
    private boolean executionModeRecorded;
    private PriceInfo resolvedPrice;

    private AdmissionEvalContext(LockedInputs locked, Map<String, Object> venueFacts) {
        this.locked = locked;
        this.venueFacts = venueFacts;
    }

    /** 阶段 A：录制交易所只读事实。 */
    public static AdmissionEvalContext recording() {
        return new AdmissionEvalContext(null, new HashMap<>());
    }

    /** 阶段 B：共享阶段 A 的录制事实，并给出加锁读取的实体。 */
    public AdmissionEvalContext replayWith(LockedInputs inputs) {
        return new AdmissionEvalContext(inputs, venueFacts);
    }

    public boolean replayMode() {
        return locked != null;
    }

    public LockedInputs locked() {
        return locked;
    }

    // ---- 交易所事实录制/回放（按「方法 + instId」键） ----

    static String factKey(String method, String instId) {
        return method + "|" + (instId == null ? "" : instId);
    }

    public void recordVenueFact(String method, String instId, Object value) {
        if (value != null) {
            venueFacts.put(factKey(method, instId), value);
        }
    }

    public Object recordedVenueFact(String method, String instId) {
        return venueFacts.get(factKey(method, instId));
    }

    // ---- 阶段 A 评估事实 ----

    public void recordExecutionMode(ExecutionModeResolution resolution) {
        this.executionModeResolution = resolution;
        this.executionModeRecorded = true;
    }

    public boolean executionModeRecorded() {
        return executionModeRecorded;
    }

    public ExecutionModeResolution executionModeResolution() {
        return executionModeResolution;
    }

    /** 记录本次评估解析到的最新行情（issue 用同一价格构建 gate 与新鲜截止）。 */
    public void recordPrice(PriceInfo price) {
        this.resolvedPrice = price;
    }

    public PriceInfo resolvedPrice() {
        return resolvedPrice;
    }
}
