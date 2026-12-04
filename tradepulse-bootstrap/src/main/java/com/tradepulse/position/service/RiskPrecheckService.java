package com.tradepulse.position.service;

import java.math.BigDecimal;
import java.time.Instant;
import java.time.LocalDate;
import java.time.ZoneOffset;
import java.util.ArrayList;
import java.util.List;
import java.util.Map;
import java.util.UUID;

import org.springframework.http.HttpStatus;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;

import com.tradepulse.paper.domain.Account;
import com.tradepulse.paper.repo.AccountRepository;
import com.tradepulse.paper.repo.OrderRepository;
import com.tradepulse.position.domain.AllocationCalculator;
import com.tradepulse.position.domain.AllocationConfig;
import com.tradepulse.position.domain.AllocationSnapshot;
import com.tradepulse.position.domain.CheckResult;
import com.tradepulse.position.domain.Decimals;
import com.tradepulse.position.domain.Layer;
import com.tradepulse.position.domain.Period;
import com.tradepulse.position.domain.RiskLevelEvaluator;
import com.tradepulse.position.domain.RiskLimits;
import com.tradepulse.position.domain.RiskSnapshot;
import com.tradepulse.position.domain.RiskState;
import com.tradepulse.position.domain.RiskTier;
import com.tradepulse.position.dto.request.PrecheckRequest;
import com.tradepulse.position.dto.response.PrecheckResponse;
import com.tradepulse.position.dto.response.PrecheckResponse.CheckView;
import com.tradepulse.position.repo.RiskSnapshotRepository;
import com.tradepulse.web.ApiException;
import com.tradepulse.web.ErrorCode;

import lombok.RequiredArgsConstructor;

/** 下单前预检：限额、熔断、分仓硬顶与当日笔数（设计 §6）。 */
@Service
@RequiredArgsConstructor
public class RiskPrecheckService {

    private final AccountRepository accountRepository;
    private final AccountValuationService valuation;
    private final PositionAllocationService allocationService;
    private final RiskLimitService limitService;
    private final RiskStateService stateService;
    private final OrderRepository orderRepository;
    private final RiskSnapshotRepository snapshotRepository;
    private final OrderTokenStore tokenStore;
    private final InstrumentGateService gateService;

    @Transactional
    public PrecheckResponse precheck(Long userId, PrecheckRequest request) {
        Account account = requireAccount(userId, request.accountPublicId());
        BigDecimal equity = valuation.equityOf(account);
        AllocationConfig config = allocationService.configFor(account);
        int accountLeverage = config.leverage();
        int leverage = request.leverage() == null ? accountLeverage : request.leverage();
        // leverage 直接决定成交后占用、计算等级与分仓上限，必须与 AllocationConfig / V30 ck_alloc_leverage 一致
        if (leverage < 1 || leverage > 10) {
            throw new ApiException(
                    ErrorCode.VALIDATION_ERROR, HttpStatus.BAD_REQUEST, "leverage 必须在 1–10 之间");
        }
        AllocationConfig effectiveConfig = new AllocationConfig(
                config.corePct(), config.satellitePct(), config.reservePct(), leverage, config.riskTier());

        BigDecimal qty = dec(request.qty(), "qty");
        BigDecimal entry = dec(request.entry(), "entry");
        BigDecimal stop = dec(request.stop(), "stop");
        BigDecimal notional = qty.multiply(entry);
        BigDecimal margin = notional.divide(BigDecimal.valueOf(leverage), Decimals.MC);
        BigDecimal usagePct = equity.signum() == 0
                ? BigDecimal.ZERO
                : margin.divide(equity, Decimals.MC).multiply(Decimals.HUNDRED);
        BigDecimal exposure = notional.divide(equity, Decimals.MC);
        BigDecimal riskPct = stop == null
                ? null
                : qty.multiply(stop.subtract(entry).abs()).divide(equity, Decimals.MC)
                        .multiply(Decimals.HUNDRED);

        // 等级按「本单成交后」的账户状态计算，再与账户上限、请求等级取严（设计 §6）
        Map<Layer, BigDecimal> used = valuation.usedByLayer(account);
        BigDecimal usedTotal = used.values().stream().reduce(BigDecimal.ZERO, BigDecimal::add);
        RiskTier computedTier = RiskLevelEvaluator.evaluatePostTrade(
                riskPct, usedTotal, notional, equity, accountLeverage, leverage);
        RiskTier requested = parseRequested(request.riskLevel(), computedTier);
        RiskTier tier = RiskTier.effective(computedTier, config.riskTier(), requested);

        RiskLimits limits = limitService.effective(userId, account.getId());
        RiskState state = stateService.stateOf(account.getId());
        Map<String, BigDecimal> instrumentUsed = valuation.usedByInstrument(account);
        AllocationSnapshot snapshot = AllocationCalculator.snapshot(equity, effectiveConfig, used);

        List<CheckResult> checks = new ArrayList<>();
        List<String> suggestions = new ArrayList<>();

        checks.add(new CheckResult(
                "KILL_SWITCH",
                !state.killed(),
                true,
                state.killed()
                        ? "账户处于熔断状态：" + safe(state.getKillReason()) + "（只允许减仓）"
                        : "未熔断"));
        if (state.killed()) {
            suggestions.add("先平掉风险仓位，再由人工 RESET 熔断");
        }

        checks.add(new CheckResult(
                "COOLDOWN",
                !stateService.inCooldown(state),
                true,
                stateService.inCooldown(state)
                        ? "冷静期至 " + state.getCooldownUntil()
                        : "无冷静期"));

        BigDecimal maxRisk = limits.value(RiskLimits.MAX_RISK_PCT, tier);
        boolean riskOk = riskPct == null || riskPct.compareTo(maxRisk) <= 0;
        checks.add(new CheckResult(
                "RISK_LIMIT_BREACH",
                riskOk,
                true,
                riskPct == null
                        ? "未提供止损价，跳过单笔风险校验"
                        : "单笔风险 " + Decimals.pct(riskPct) + "% " + (riskOk ? "≤" : ">")
                                + " 上限 " + Decimals.pct(maxRisk) + "%（" + tier + "）"));

        BigDecimal maxOrderExposure = limits.value(RiskLimits.MAX_ORDER_NOTIONAL_MULTIPLE, tier);
        boolean orderExposureOk = exposure.compareTo(maxOrderExposure) <= 0;
        checks.add(new CheckResult(
                "EXPOSURE_LIMIT",
                orderExposureOk,
                true,
                "单笔敞口 " + Decimals.multiple(exposure) + "x " + (orderExposureOk ? "≤" : ">")
                        + " 上限 " + Decimals.multiple(maxOrderExposure) + "x（" + tier + "）"));

        BigDecimal maxInstrumentExposure = limits.value(RiskLimits.MAX_INSTRUMENT_EXPOSURE, tier);
        BigDecimal instrumentExposure = postRatio(
                instrumentUsed.getOrDefault(request.instrumentId(), BigDecimal.ZERO), notional, equity);
        boolean instrumentOk = instrumentExposure.compareTo(maxInstrumentExposure) <= 0;
        checks.add(new CheckResult(
                "INSTRUMENT_EXPOSURE_LIMIT",
                instrumentOk,
                true,
                "标的敞口 " + Decimals.multiple(instrumentExposure) + "x " + (instrumentOk ? "≤" : ">")
                        + " 上限 " + Decimals.multiple(maxInstrumentExposure) + "x（" + tier + "）"));

        BigDecimal maxTotalExposure = limits.value(RiskLimits.MAX_TOTAL_EXPOSURE, tier);
        BigDecimal totalExposure = postRatio(usedTotal, notional, equity);
        boolean totalOk = totalExposure.compareTo(maxTotalExposure) <= 0;
        checks.add(new CheckResult(
                "TOTAL_EXPOSURE_LIMIT",
                totalOk,
                true,
                "总敞口 " + Decimals.multiple(totalExposure) + "x " + (totalOk ? "≤" : ">")
                        + " 上限 " + Decimals.multiple(maxTotalExposure) + "x（" + tier + "）"));

        Period period = parsePeriod(request.period());
        Layer layer = period == null ? Layer.SATELLITE : period.layer();
        String capCode = AllocationCalculator.checkOpen(
                equity, effectiveConfig, used, layer, notional);
        checks.add(new CheckResult(
                "POSITION_CAP",
                capCode == null,
                true,
                positionCapDetail(capCode, layer, snapshot)));
        if (capCode != null) {
            suggestions.add("先减仓释放额度，或降低本单名义");
        }

        BigDecimal maxOrders = limits.value(RiskLimits.MAX_ORDERS_PER_DAY, tier);
        Instant dayStart = LocalDate.now(ZoneOffset.UTC).atStartOfDay().toInstant(ZoneOffset.UTC);
        long todayOrders = orderRepository.countByAccountIdAndCreatedAtAfter(account.getId(), dayStart);
        boolean ordersOk = BigDecimal.valueOf(todayOrders).compareTo(maxOrders) < 0;
        checks.add(new CheckResult(
                "ORDERS_PER_DAY",
                ordersOk,
                true,
                "今日已下单 " + todayOrders + " 笔，上限 " + maxOrders.intValue() + " 笔（" + tier + "）"));

        var gate = gateService.evaluate(request.instrumentId());
        checks.add(new CheckResult(
                "LIQUIDITY_GATE",
                gate.open(),
                true,
                gate.reason()));
        if (!gate.open()) {
            suggestions.add("当前不在允许交易的时段或流动性不足，稍后重试");
        }

        boolean allowed = checks.stream().noneMatch(c -> !c.pass() && c.blocking());
        String token = null;
        if (allowed) {
            token = tokenStore.issue(
                    userId, account.getId(), request.instrumentId(), request.side(), qty, entry);
        }

        // payload 列是 jsonb：手工拼一个合法 JSON 对象（值均为十进制/枚举，无需转义）
        String payloadJson = "{\"notional\":\"" + notional.toPlainString()
                + "\",\"margin\":\"" + margin.toPlainString()
                + "\",\"usagePct\":\"" + usagePct.toPlainString()
                + "\",\"exposure\":\"" + exposure.toPlainString()
                + "\",\"riskPct\":" + (riskPct == null ? "null" : "\"" + riskPct.toPlainString() + "\"")
                + ",\"tier\":\"" + tier.name()
                + "\",\"allowed\":" + allowed + "}";
        RiskSnapshot entity = RiskSnapshot.of(account.getId(), equity, payloadJson);
        entity.setMarginUsagePct(usagePct);
        entity.setExposureMultiple(exposure);
        entity.setRiskPct(riskPct);
        entity.setRiskTier(tier.name());
        snapshotRepository.save(entity);

        return new PrecheckResponse(
                allowed,
                token,
                tier.name(),
                Decimals.money(equity),
                Decimals.money(notional),
                Decimals.money(margin),
                Decimals.pct(usagePct),
                Decimals.multiple(exposure),
                riskPct == null ? null : Decimals.pct(riskPct),
                checks.stream()
                        .map(c -> new CheckView(c.code(), c.pass(), c.blocking(), c.detail()))
                        .toList(),
                suggestions);
    }

    /** 成交后占比：（既有 + 本单）/ 权益；权益非正时按 0 处理（由分仓计算另行拦截）。 */
    private static BigDecimal postRatio(BigDecimal existing, BigDecimal orderNotional, BigDecimal equity) {
        if (equity.signum() <= 0) {
            return BigDecimal.ZERO;
        }
        return existing.add(orderNotional).divide(equity, Decimals.MC);
    }

    private static String positionCapDetail(String capCode, Layer layer, AllocationSnapshot snapshot) {
        if (capCode == null) {
            return "分仓余量充足：剩余 " + Decimals.money(snapshot.totalRemainingNotional());
        }
        if ("LAYER_CAP_EXCEEDED".equals(capCode)) {
            return "分仓硬顶拦截：" + capCode + "（层级 " + layer.name() + " 额度不足）";
        }
        return "分仓硬顶拦截：" + capCode + "（已用 " + Decimals.money(snapshot.totalUsedNotional())
                + " / 上限 " + Decimals.money(snapshot.totalCapNotional()) + "）";
    }

    private Account requireAccount(Long userId, String publicId) {
        UUID id;
        try {
            id = UUID.fromString(publicId);
        } catch (IllegalArgumentException | NullPointerException ex) {
            throw new ApiException(ErrorCode.VALIDATION_ERROR, HttpStatus.BAD_REQUEST, "accountPublicId 非法");
        }
        return accountRepository.findByPublicIdAndUserId(id, userId)
                .orElseThrow(() -> new ApiException(
                        ErrorCode.NOT_FOUND, HttpStatus.NOT_FOUND, "账户不存在或不属于当前用户"));
    }

    /** 请求里的等级：允许省略；给了必须不比计算等级更宽（IllegalArgumentException → 400）。 */
    private static RiskTier parseRequested(String raw, RiskTier computedTier) {
        try {
            return RiskTier.parseRequested(raw, computedTier);
        } catch (IllegalArgumentException ex) {
            throw new ApiException(ErrorCode.VALIDATION_ERROR, HttpStatus.BAD_REQUEST, ex.getMessage());
        }
    }

    private static Period parsePeriod(String raw) {
        if (raw == null || raw.isBlank()) {
            return null;
        }
        try {
            return Period.valueOf(raw.trim().toUpperCase());
        } catch (IllegalArgumentException ex) {
            throw new ApiException(ErrorCode.VALIDATION_ERROR, HttpStatus.BAD_REQUEST, "period 取值非法");
        }
    }

    private static BigDecimal dec(String raw, String field) {
        if (raw == null || raw.isBlank()) {
            if ("stop".equals(field)) {
                return null;
            }
            throw new ApiException(ErrorCode.VALIDATION_ERROR, HttpStatus.BAD_REQUEST, field + " 不能为空");
        }
        try {
            return new BigDecimal(raw.trim());
        } catch (NumberFormatException ex) {
            throw new ApiException(ErrorCode.VALIDATION_ERROR, HttpStatus.BAD_REQUEST, field + " 不是合法十进制数");
        }
    }

    private static String safe(String value) {
        return value == null ? "" : value;
    }
}
