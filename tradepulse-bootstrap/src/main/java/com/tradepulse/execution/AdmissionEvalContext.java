package com.tradepulse.execution;

import java.math.BigDecimal;
import java.util.HashMap;
import java.util.List;
import java.util.Map;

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
 *       （凭据、规格、杠杆信息、风控快照、持仓、挂单）与执行模式录制下来；行为不变；</li>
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
            ExecutionMode executionMode,
            List<Position> positions,
            List<OrderSubmitIntent> lockedIntents) {
    }

    /** 阶段 A 录制的执行模式语义快照（evaluate 本身不校验执行模式，但签发必须基于同一事实）。 */
    public record ExecutionModeSnapshot(
            Long id,
            String mode,
            BigDecimal maxNotionalPerOrder,
            Integer maxAutoOrdersPerDay,
            boolean acknowledgedRisk,
            Long accountId,
            Long strategyId,
            String instrumentId) {

        public static ExecutionModeSnapshot of(ExecutionMode mode) {
            if (mode == null) {
                return null;
            }
            return new ExecutionModeSnapshot(
                    mode.getId(),
                    mode.getMode(),
                    mode.getMaxNotionalPerOrder(),
                    mode.getMaxAutoOrdersPerDay(),
                    mode.isAcknowledgedRisk(),
                    mode.getAccountId(),
                    mode.getStrategyId(),
                    mode.getInstrumentId());
        }
    }

    private final Map<String, Object> venueFacts;
    private final LockedInputs locked;
    private ExecutionModeSnapshot executionModeSnapshot;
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

    public void recordExecutionMode(ExecutionModeSnapshot snapshot) {
        this.executionModeSnapshot = snapshot;
        this.executionModeRecorded = true;
    }

    public boolean executionModeRecorded() {
        return executionModeRecorded;
    }

    public ExecutionModeSnapshot executionModeSnapshot() {
        return executionModeSnapshot;
    }

    /** 记录本次评估解析到的最新行情（issue 用同一价格构建 gate 与新鲜截止）。 */
    public void recordPrice(PriceInfo price) {
        this.resolvedPrice = price;
    }

    public PriceInfo resolvedPrice() {
        return resolvedPrice;
    }
}
