package com.tradepulse.protection.service;

import java.math.BigDecimal;
import java.time.Instant;
import java.util.LinkedHashMap;
import java.util.Locale;
import java.util.Map;
import java.util.Optional;
import java.util.UUID;

import org.springframework.beans.factory.annotation.Value;
import org.springframework.http.HttpStatus;
import org.springframework.stereotype.Service;

import com.tradepulse.execution.domain.OrderSubmitIntent;
import com.tradepulse.execution.repo.OrderSubmitIntentRepository;
import com.tradepulse.paper.domain.Order;
import com.tradepulse.position.domain.PositionPlan;
import com.tradepulse.protection.domain.PositionProtection;
import com.tradepulse.protection.domain.ProtectionEvent;
import com.tradepulse.protection.repo.PositionProtectionRepository;
import com.tradepulse.protection.repo.ProtectionEventRepository;
import com.tradepulse.trade.domain.TradeTask;
import com.tradepulse.web.ApiException;
import com.tradepulse.web.ErrorCode;

import lombok.RequiredArgsConstructor;
import tools.jackson.databind.json.JsonMapper;

/**
 * 持仓保护登记（R28-1）：仅 REAL 任务的真实开仓路径。
 *
 * <p>登记/校验与开仓在同一事务（REQUIRED，禁止 REQUIRES_NEW）：开仓被拒或回滚时不残留。
 * 不登记路径：反向信号只平仓分支、手动下单、PAPER/SHADOW 任务。
 */
@Service
@RequiredArgsConstructor
public class PositionProtectionRegistrar {

    private static final String DIRECTION_LONG = PositionProtection.DIRECTION_LONG;
    private static final String DIRECTION_SHORT = PositionProtection.DIRECTION_SHORT;

    private final PositionProtectionRepository protectionRepository;
    private final ProtectionEventRepository eventRepository;
    private final OrderSubmitIntentRepository intentRepository;
    private final JsonMapper jsonMapper;

    @Value("${tradepulse.protection.default-fallback-mode:FULL_CLOSE}")
    private String defaultFallbackMode = PositionProtection.FALLBACK_MODE_FULL_CLOSE;

    @Value("${tradepulse.protection.max-retries:3}")
    private int maxRetries = 3;

    /**
     * 开仓前校验（零写入即失败）：仅 REAL 任务；stop/target 两者皆空不登记、保持既有行为。
     *
     * <p>方向语义沿用现有计划：LONG 的 stop 必须在入场价下方、target 在上方；SHORT 相反
     * （严格不等号，仅校验非空的那一个；entry 为空或非正数同样非法）。
     *
     * <p>说明：这里对派工「方向非法…拒绝登记…不得静默」采取强解释——不是仅置可诊断状态后
     * 继续开仓，而是直接以 422 拒绝真实开仓（fail-closed）；真实持仓不允许带着方向非法的保护
     * 开仓。未提供 stop/target 的既有 REAL 计划不受影响。
     */
    public void validatePlanProtection(TradeTask task, Map<?, ?> input) {
        if (!isRealTask(task) || input == null) {
            return;
        }
        BigDecimal stop = parseOptionalDecimal(input.get("stop"), "stop");
        BigDecimal target = parseOptionalDecimal(input.get("target"), "target");
        if (stop == null && target == null) {
            return;
        }
        // R29 F-60：严格白名单 LONG/SHORT（去空白、大小写不敏感），不隐式映射 BUY/SELL/null/其它。
        String direction = directionOf(input.get("side"));
        BigDecimal entry = parseOptionalDecimal(input.get("entry"), "entry");
        if (entry == null || entry.signum() <= 0) {
            throw invalid("入场价缺失或非正数");
        }
        if (stop != null) {
            if (stop.signum() <= 0) {
                throw invalid("止损价必须为正数");
            }
            if (DIRECTION_LONG.equals(direction)) {
                if (stop.compareTo(entry) >= 0) {
                    throw invalid("LONG 止损价必须低于入场价");
                }
            } else if (stop.compareTo(entry) <= 0) {
                throw invalid("SHORT 止损价必须高于入场价");
            }
        }
        if (target != null) {
            if (target.signum() <= 0) {
                throw invalid("止盈价必须为正数");
            }
            if (DIRECTION_LONG.equals(direction)) {
                if (target.compareTo(entry) <= 0) {
                    throw invalid("LONG 止盈价必须高于入场价");
                }
            } else if (target.compareTo(entry) >= 0) {
                throw invalid("SHORT 止盈价必须低于入场价");
            }
        }
    }

    /**
     * 真实开仓订单与意图落库后、计划置 EXECUTED 前登记保护（与开仓同一物理事务）。
     * 同一 entry_order_id 幂等：已存在则直接返回，不重复写事件。
     */
    public PositionProtection registerRealEntry(
            TradeTask task, PositionPlan plan, Order entryOrder, Map<?, ?> input) {
        if (!isRealTask(task) || entryOrder == null) {
            return null;
        }
        BigDecimal entry = parseOptionalDecimal(input == null ? null : input.get("entry"), "entry");
        BigDecimal stop = parseOptionalDecimal(input == null ? null : input.get("stop"), "stop");
        BigDecimal target = parseOptionalDecimal(input == null ? null : input.get("target"), "target");
        if (stop == null && target == null) {
            return null;
        }
        validatePlanProtection(task, input);

        Optional<PositionProtection> existing = protectionRepository.findByEntryOrderId(entryOrder.getId());
        if (existing.isPresent()) {
            return existing.get();
        }
        OrderSubmitIntent intent = intentRepository.findByOrderId(entryOrder.getId())
                .orElseThrow(() -> new IllegalStateException(
                        "REAL entry order " + entryOrder.getId() + " 缺少 order_submit_intents 记录，拒绝登记保护"));
        if (intent.getInstId() == null || intent.getInstId().isBlank() || intent.getContractValue() == null) {
            throw new IllegalStateException(
                    "REAL entry order " + entryOrder.getId() + " 的提交意图缺少 instId/contract_value");
        }
        // R29 F-60：contracts/contractValue 必须合法正值且 contracts 为整数，否则整笔 REAL 开仓回滚（fail-closed）。
        if (intent.getContracts() == null
                || intent.getContracts().signum() <= 0
                || intent.getContracts().stripTrailingZeros().scale() > 0) {
            throw new IllegalStateException(
                    "REAL entry order " + entryOrder.getId()
                            + " 的提交意图 contracts 必须为正整数，当前：" + intent.getContracts());
        }
        if (intent.getContractValue().signum() <= 0) {
            throw new IllegalStateException(
                    "REAL entry order " + entryOrder.getId()
                            + " 的提交意图 contract_value 必须为正数，当前：" + intent.getContractValue());
        }
        Instant now = Instant.now();
        PositionProtection protection = new PositionProtection();
        protection.setPublicId(UUID.randomUUID());
        protection.setAccountId(entryOrder.getAccountId());
        protection.setTradeTaskId(task.getId());
        protection.setAllocationId(entryOrder.getAllocationId());
        protection.setEntryOrderId(entryOrder.getId());
        protection.setConnectionId(entryOrder.getConnectionId() != null
                ? entryOrder.getConnectionId()
                : task.getExecutionConnectionId());
        protection.setInstrumentId(entryOrder.getInstrumentId());
        protection.setInstId(intent.getInstId());
        protection.setVenue(entryOrder.getVenue() == null || entryOrder.getVenue().isBlank()
                ? "DEEPCOIN"
                : entryOrder.getVenue());
        protection.setDirection(directionOf(input.get("side")));
        protection.setEntryPrice(entry);
        protection.setStopPrice(stop);
        protection.setTakeProfitPrice(target);
        protection.setPlannedQuantity(entryOrder.getQuantity());
        protection.setContracts(intent.getContracts());
        protection.setContractValue(intent.getContractValue());
        protection.setLeverage(entryOrder.getLeverage() == null ? 1 : entryOrder.getLeverage());
        protection.setStatus(PositionProtection.STATUS_PENDING);
        String fallbackMode = resolvedFallbackMode();
        protection.setFallbackMode(fallbackMode);
        protection.setRetryCount(0);
        protection.setMaxRetries(resolvedMaxRetries());
        protection.setCreatedAt(now);
        protection.setUpdatedAt(now);
        PositionProtection saved = protectionRepository.saveAndFlush(protection);

        Map<String, Object> detail = new LinkedHashMap<>();
        detail.put("planPublicId", plan == null ? null : plan.getPublicId().toString());
        detail.put("entryOrderId", entryOrder.getId());
        detail.put("entryOrderPublicId", entryOrder.getPublicId().toString());
        detail.put("direction", saved.getDirection());
        detail.put("entryPrice", plain(entry));
        detail.put("stop", plain(stop));
        detail.put("target", plain(target));
        detail.put("plannedQuantity", plain(saved.getPlannedQuantity()));
        detail.put("fallbackMode", fallbackMode);
        detail.put("maxRetries", saved.getMaxRetries());

        ProtectionEvent event = new ProtectionEvent();
        event.setProtectionId(saved.getId());
        event.setEventType(ProtectionEvent.TYPE_REGISTERED);
        event.setDetail(jsonMapper.writeValueAsString(detail));
        event.setActor(ProtectionEvent.ACTOR_SYSTEM);
        event.setCreatedAt(now);
        eventRepository.save(event);
        return saved;
    }

    private String resolvedFallbackMode() {
        String mode = defaultFallbackMode == null
                ? PositionProtection.FALLBACK_MODE_FULL_CLOSE
                : defaultFallbackMode.trim().toUpperCase(Locale.ROOT);
        if (!PositionProtection.FALLBACK_MODE_FULL_CLOSE.equals(mode)
                && !PositionProtection.FALLBACK_MODE_ALERT_ONLY.equals(mode)) {
            throw new IllegalStateException(
                    "tradepulse.protection.default-fallback-mode 仅允许 FULL_CLOSE 或 ALERT_ONLY，当前："
                            + defaultFallbackMode);
        }
        return mode;
    }

    private int resolvedMaxRetries() {
        if (maxRetries < 0) {
            throw new IllegalStateException("tradepulse.protection.max-retries 必须 >= 0");
        }
        return maxRetries;
    }

    private static boolean isRealTask(TradeTask task) {
        return task != null && TradeTask.EXECUTION_CHANNEL_REAL.equals(task.getExecutionChannel());
    }

    private static String directionOf(Object sideRaw) {
        if (sideRaw == null) {
            throw sideInvalid(sideRaw);
        }
        String side = String.valueOf(sideRaw).trim().toUpperCase(Locale.ROOT);
        if (DIRECTION_LONG.equals(side)) {
            return DIRECTION_LONG;
        }
        if (DIRECTION_SHORT.equals(side)) {
            return DIRECTION_SHORT;
        }
        throw sideInvalid(sideRaw);
    }

    private static BigDecimal parseOptionalDecimal(Object raw, String field) {
        if (raw == null) {
            return null;
        }
        String text = String.valueOf(raw).trim();
        if (text.isEmpty()) {
            return null;
        }
        try {
            return new BigDecimal(text);
        } catch (NumberFormatException ex) {
            throw invalid(field + " 不是合法十进制数");
        }
    }

    private static String plain(BigDecimal value) {
        return value == null ? null : value.stripTrailingZeros().toPlainString();
    }

    private static ApiException invalid(String reason) {
        return new ApiException(
                        ErrorCode.VALIDATION_ERROR,
                        HttpStatus.UNPROCESSABLE_ENTITY,
                        "PROTECTION_PRICE_INVALID: " + reason)
                .withMessageZh("保护价格方向非法：" + reason);
    }

    private static ApiException sideInvalid(Object raw) {
        return new ApiException(
                        ErrorCode.VALIDATION_ERROR,
                        HttpStatus.UNPROCESSABLE_ENTITY,
                        "PROTECTION_SIDE_INVALID")
                .withMessageZh("保护方向非法：" + raw + "（仅支持 LONG/SHORT）");
    }
}
