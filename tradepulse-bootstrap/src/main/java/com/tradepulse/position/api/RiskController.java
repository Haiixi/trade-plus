package com.tradepulse.position.api;

import java.math.BigDecimal;
import java.time.Instant;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.UUID;

import org.springframework.data.domain.PageRequest;
import org.springframework.http.HttpStatus;
import org.springframework.http.ResponseEntity;
import org.springframework.security.core.annotation.AuthenticationPrincipal;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.PathVariable;
import org.springframework.web.bind.annotation.PutMapping;
import org.springframework.web.bind.annotation.RequestBody;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RequestParam;
import org.springframework.web.bind.annotation.RestController;

import com.tradepulse.auth.security.AuthUserPrincipal;
import com.tradepulse.paper.domain.Account;
import com.tradepulse.paper.repo.AccountRepository;
import com.tradepulse.position.domain.AllocationConfig;
import com.tradepulse.position.domain.Decimals;
import com.tradepulse.position.domain.Layer;
import com.tradepulse.position.domain.RiskLevelEvaluator;
import com.tradepulse.position.domain.RiskLimits;
import com.tradepulse.position.domain.RiskState;
import com.tradepulse.position.domain.RiskTier;
import com.tradepulse.position.domain.TieredLimit;
import com.tradepulse.position.dto.request.KillSwitchRequest;
import com.tradepulse.position.dto.request.PrecheckRequest;
import com.tradepulse.position.dto.request.UpdateLimitsRequest;
import com.tradepulse.position.dto.response.PrecheckResponse;
import com.tradepulse.position.dto.response.RiskViews;
import com.tradepulse.position.repo.RiskSnapshotRepository;
import com.tradepulse.position.service.AccountValuationService;
import com.tradepulse.position.service.PositionAllocationService;
import com.tradepulse.position.service.RiskLimitService;
import com.tradepulse.position.service.RiskPrecheckService;
import com.tradepulse.position.service.RiskStateService;
import com.tradepulse.web.ApiException;
import com.tradepulse.web.ErrorCode;

import lombok.RequiredArgsConstructor;

/** 风控等级、限额、预检与熔断（设计 API §5）。 */
@RestController
@RequestMapping("/api/v1/risk")
@RequiredArgsConstructor
public class RiskController {

    private final AccountRepository accountRepository;
    private final AccountValuationService valuation;
    private final PositionAllocationService allocationService;
    private final RiskLimitService limitService;
    private final RiskStateService stateService;
    private final RiskPrecheckService precheckService;
    private final RiskSnapshotRepository snapshotRepository;
    private final com.tradepulse.position.service.InstrumentGateService gateService;

    /** 当前风险等级（保证金占用口径；生效等级 = 计算等级与账户分仓上限取严）。 */
    @GetMapping("/level")
    public ResponseEntity<RiskViews.Level> level(
            @AuthenticationPrincipal AuthUserPrincipal principal,
            @RequestParam String accountPublicId) {
        Account account = requireAccount(principal.getUserId(), accountPublicId);
        AllocationConfig config = allocationService.configFor(account);
        BigDecimal equity = valuation.equityOf(account);
        Map<Layer, BigDecimal> used = valuation.usedByLayer(account);
        BigDecimal usedTotal = used.values().stream().reduce(BigDecimal.ZERO, BigDecimal::add);
        BigDecimal exposure = equity.signum() == 0
                ? BigDecimal.ZERO
                : usedTotal.divide(equity, Decimals.MC);
        // 保证金占用口径：已用名义 /（配置杠杆 × 权益）× 100，与预检的成交后口径一致
        BigDecimal marginUsagePct = equity.signum() == 0
                ? BigDecimal.ZERO
                : usedTotal.divide(BigDecimal.valueOf(config.leverage()), Decimals.MC)
                        .divide(equity, Decimals.MC)
                        .multiply(Decimals.HUNDRED);
        RiskTier computedTier = RiskLevelEvaluator.evaluate(null, exposure, marginUsagePct);
        RiskTier tier = RiskTier.effective(computedTier, config.riskTier(), null);
        return ResponseEntity.ok(new RiskViews.Level(
                tier.name(),
                Decimals.money(equity),
                Decimals.pct(marginUsagePct),
                Decimals.multiple(exposure),
                computedTier.name()));
    }

    /** 生效限额（系统 ← 用户 ← 账户）。 */
    @GetMapping("/limits")
    public ResponseEntity<RiskViews.Limits> limits(
            @AuthenticationPrincipal AuthUserPrincipal principal,
            @RequestParam String accountPublicId) {
        Account account = requireAccount(principal.getUserId(), accountPublicId);
        return ResponseEntity.ok(toView(limitService.effective(principal.getUserId(), account.getId())));
    }

    /** 更新用户级或账户级覆盖（只能写这两级；系统级不可改）。 */
    @PutMapping("/limits")
    public ResponseEntity<RiskViews.Limits> updateLimits(
            @AuthenticationPrincipal AuthUserPrincipal principal,
            @RequestParam String accountPublicId,
            @RequestBody UpdateLimitsRequest request) {
        Account account = requireAccount(principal.getUserId(), accountPublicId);
        String scope = request.scope() == null ? RiskLimitService.SCOPE_USER : request.scope().toUpperCase();
        Long ownerId = switch (scope) {
            case RiskLimitService.SCOPE_USER -> principal.getUserId();
            case RiskLimitService.SCOPE_ACCOUNT -> account.getId();
            default -> throw new ApiException(
                    ErrorCode.VALIDATION_ERROR, HttpStatus.BAD_REQUEST, "scope 仅支持 USER 或 ACCOUNT");
        };
        Map<String, TieredLimit> overrides = new LinkedHashMap<>();
        if (request.limits() != null) {
            request.limits().forEach((key, tier) -> {
                try {
                    overrides.put(
                            key,
                            new TieredLimit(
                                    new BigDecimal(tier.low()),
                                    new BigDecimal(tier.medium()),
                                    new BigDecimal(tier.high()),
                                    tier.action() == null ? "REJECT" : tier.action()));
                } catch (NumberFormatException | NullPointerException ex) {
                    throw new ApiException(ErrorCode.VALIDATION_ERROR, HttpStatus.BAD_REQUEST,
                            "限额 " + key + " 的阈值必须为合法十进制数");
                }
            });
        }
        // 覆盖只能比上级更严（USER 上级是系统默认；ACCOUNT 上级是「系统 ← 用户」合并结果）
        List<String> violations = limitService
                .parentOf(scope, principal.getUserId())
                .validateOverrides(overrides);
        if (!violations.isEmpty()) {
            throw new ApiException(ErrorCode.RISK_LIMIT_BREACH, HttpStatus.UNPROCESSABLE_ENTITY,
                    String.join("；", violations));
        }
        try {
            limitService.update(scope, ownerId, overrides);
        } catch (IllegalArgumentException ex) {
            // 底层消息本身是中文，中文透传
            throw new ApiException(ErrorCode.VALIDATION_ERROR, HttpStatus.BAD_REQUEST, ex.getMessage())
                    .withMessageZh(ex.getMessage());
        }
        return ResponseEntity.ok(toView(limitService.effective(principal.getUserId(), account.getId())));
    }

    /** 下单前预检：通过则返回一次有效的 orderToken。 */
    @PostMapping("/precheck")
    public ResponseEntity<PrecheckResponse> precheck(
            @AuthenticationPrincipal AuthUserPrincipal principal,
            @RequestBody PrecheckRequest request) {
        return ResponseEntity.ok(precheckService.precheck(principal.getUserId(), request));
    }

    /** 时段/流动性闸门状态。 */
    @GetMapping("/gates")
    public ResponseEntity<java.util.Map<String, Object>> gate(
            @RequestParam String instrumentId) {
        var result = gateService.evaluate(instrumentId);
        var gate = gateService.get(instrumentId);
        return ResponseEntity.ok(java.util.Map.of(
                "instrumentId", instrumentId,
                "configured", gate != null,
                "tradingWindows", gate == null ? "" : gate.getTradingWindows(),
                "liquidityEnforced", gate != null && gate.isLiquidityEnforced(),
                "open", result.open(),
                "reason", result.reason()));
    }

    /** 配置闸门：tradingWindows 为 UTC 的 HH:mm-HH:mm 逗号列表。 */
    @PutMapping("/gates/{instrumentId}")
    public ResponseEntity<java.util.Map<String, Object>> updateGate(
            @PathVariable String instrumentId,
            @RequestBody java.util.Map<String, Object> body) {
        String windows = body.get("tradingWindows") == null
                ? null
                : String.valueOf(body.get("tradingWindows"));
        Boolean enforced = body.get("liquidityEnforced") == null
                ? null
                : Boolean.valueOf(String.valueOf(body.get("liquidityEnforced")));
        gateService.upsert(instrumentId, windows, enforced);
        return gate(instrumentId);
    }

    /**
     * 熔断开关：TRIGGER 禁止开新仓；RESET 确认恢复（同时把权益峰值 / 当日基线 / 连亏起点
     * 对齐当前权益）；COOLDOWN 人工设置冷静期（minutes：1–10080，缺省 240）。
     */
    @PostMapping("/kill-switch")
    public ResponseEntity<RiskViews.KillSwitch> killSwitch(
            @AuthenticationPrincipal AuthUserPrincipal principal,
            @RequestParam String accountPublicId,
            @RequestBody KillSwitchRequest request) {
        Account account = requireAccount(principal.getUserId(), accountPublicId);
        String action = request.action() == null ? "" : request.action().trim().toUpperCase();
        RiskState state = switch (action) {
            case "TRIGGER" -> stateService.trigger(account.getId(), request.reason());
            case "RESET" -> stateService.reset(account.getId(), valuation.equityOf(account));
            case "COOLDOWN" -> stateService.cooldown(
                    account.getId(), Instant.now().plusSeconds(cooldownMinutes(request) * 60L), reasonOf(request));
            default -> throw new ApiException(
                    ErrorCode.VALIDATION_ERROR,
                    HttpStatus.BAD_REQUEST,
                    "action 仅支持 TRIGGER / RESET / COOLDOWN");
        };
        return ResponseEntity.ok(toView(state));
    }

    /** 冷静时长：minutes 取值 1–10080，缺省 240；非法取值 → 400。 */
    private static int cooldownMinutes(KillSwitchRequest request) {
        Integer minutes = request.minutes();
        if (minutes == null) {
            return 240;
        }
        if (minutes < 1 || minutes > 10080) {
            throw new ApiException(
                    ErrorCode.VALIDATION_ERROR,
                    HttpStatus.BAD_REQUEST,
                    "minutes 必须在 1–10080 之间（缺省 240）");
        }
        return minutes;
    }

    private static String reasonOf(KillSwitchRequest request) {
        return request.reason() == null || request.reason().isBlank() ? "人工设置冷静期" : request.reason();
    }

    /** 风控快照（预检/下单留痕）。 */
    @GetMapping("/snapshots")
    public ResponseEntity<RiskViews.SnapshotList> snapshots(
            @AuthenticationPrincipal AuthUserPrincipal principal,
            @RequestParam String accountPublicId,
            @RequestParam(defaultValue = "0") int page,
            @RequestParam(defaultValue = "20") int size) {
        Account account = requireAccount(principal.getUserId(), accountPublicId);
        int safeSize = Math.min(Math.max(size, 1), 200);
        var list = snapshotRepository.findByAccountIdOrderByCreatedAtDesc(
                account.getId(), PageRequest.of(Math.max(page, 0), safeSize));
        long total = snapshotRepository.countByAccountId(account.getId());
        return ResponseEntity.ok(new RiskViews.SnapshotList(
                list.stream()
                        .map(s -> new RiskViews.Snapshot(
                                s.getId(),
                                s.getCreatedAt() == null ? null : s.getCreatedAt().toString(),
                                Decimals.money(s.getEquity()),
                                s.getMarginUsagePct() == null ? null : Decimals.pct(s.getMarginUsagePct()),
                                s.getExposureMultiple() == null ? null : Decimals.multiple(s.getExposureMultiple()),
                                s.getRiskPct() == null ? null : Decimals.pct(s.getRiskPct()),
                                s.getRiskTier(),
                                s.getPayload()))
                        .toList(),
                Math.max(page, 0),
                safeSize,
                total));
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

    private static RiskViews.Limits toView(RiskLimits limits) {
        Map<String, RiskViews.Tier> map = new LinkedHashMap<>();
        limits.limits().forEach((key, tier) -> map.put(
                key,
                new RiskViews.Tier(
                        Decimals.text(tier.low(), 4),
                        Decimals.text(tier.medium(), 4),
                        Decimals.text(tier.high(), 4),
                        tier.action())));
        return new RiskViews.Limits(map);
    }

    private static RiskViews.KillSwitch toView(RiskState state) {
        return new RiskViews.KillSwitch(
                state.killed(),
                state.getKillReason(),
                state.getKillTriggeredAt() == null ? null : state.getKillTriggeredAt().toString(),
                state.getCooldownUntil() == null ? null : state.getCooldownUntil().toString());
    }
}
