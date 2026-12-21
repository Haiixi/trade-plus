package com.tradepulse.position.service;

import java.math.BigDecimal;
import java.util.ArrayList;
import java.util.List;
import java.util.Map;
import java.util.UUID;

import org.springframework.http.HttpStatus;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;

import com.tradepulse.paper.domain.Account;
import com.tradepulse.paper.repo.AccountRepository;
import com.tradepulse.position.domain.AllocationCalculator;
import com.tradepulse.position.domain.AllocationConfig;
import com.tradepulse.position.domain.AllocationSnapshot;
import com.tradepulse.position.domain.Decimals;
import com.tradepulse.position.domain.Layer;
import com.tradepulse.position.domain.PositionAllocation;
import com.tradepulse.position.domain.RiskTier;
import com.tradepulse.position.dto.request.UpdateAllocationRequest;
import com.tradepulse.position.dto.response.AllocationResponse;
import com.tradepulse.position.dto.response.AllocationResponse.Capacity;
import com.tradepulse.position.dto.response.AllocationResponse.LayerView;
import com.tradepulse.position.repo.PositionAllocationRepository;
import com.tradepulse.web.ApiException;
import com.tradepulse.web.ErrorCode;

import lombok.RequiredArgsConstructor;

/** 分仓配置、容量与锁仓（设计 §5.3）。 */
@Service
@RequiredArgsConstructor
public class PositionAllocationService {

    private final AccountRepository accountRepository;
    private final AccountValuationService valuation;
    private final PositionAllocationRepository allocationRepository;
    private final com.tradepulse.paper.repo.PositionRepository positionRepository;
    private final com.tradepulse.position.repo.PositionTagRepository positionTagRepository;

    @Transactional(readOnly = true)
    public AllocationResponse snapshot(Long userId, String accountPublicId, Integer leverageOverride) {
        Account account = requireAccount(userId, accountPublicId);
        AllocationConfig config = configOf(account);
        if (leverageOverride != null) {
            config = new AllocationConfig(
                    config.corePct(), config.satellitePct(), config.reservePct(),
                    leverageOverride, config.riskTier());
        }
        AllocationSnapshot snapshot = AllocationCalculator.snapshot(
                valuation.equityOf(account), config, valuation.usedByLayer(account));
        return toResponse(account, config, snapshot);
    }

    @Transactional
    public AllocationResponse update(Long userId, String accountPublicId, UpdateAllocationRequest request) {
        Account account = requireAccount(userId, accountPublicId);
        // F-30：先对账户行加排他锁，再读写分仓配置；与 issue/consume 的锁序
        // 「accounts FOR SHARE → position_allocations FOR SHARE」一致，保证更新与签发/消费串行。
        Account lockedAccount = accountRepository.findByIdForUpdate(account.getId())
                .orElseThrow(() -> new ApiException(
                        ErrorCode.NOT_FOUND, HttpStatus.NOT_FOUND, "账户不存在或不属于当前用户"));
        AllocationConfig config;
        try {
            config = new AllocationConfig(
                    dec(request.corePct(), "corePct"),
                    dec(request.satellitePct(), "satellitePct"),
                    dec(request.reservePct(), "reservePct"),
                    request.leverage() == null ? 2 : request.leverage(),
                    parseTier(request.riskTier()));
        } catch (IllegalArgumentException ex) {
            // 底层消息本身是中文，中文透传
            throw new ApiException(ErrorCode.VALIDATION_ERROR, HttpStatus.BAD_REQUEST, ex.getMessage())
                    .withMessageZh(ex.getMessage());
        }
        PositionAllocation entity = allocationRepository.findByAccountIdForShare(lockedAccount.getId())
                .orElseGet(() -> PositionAllocation.defaults(lockedAccount.getId(), config));
        entity.apply(config);
        allocationRepository.save(entity);
        return snapshot(userId, accountPublicId, null);
    }

    /** 分仓账本：逐笔持仓的层级、标记价、名义与风险归因。 */
    @Transactional(readOnly = true)
    public com.tradepulse.position.dto.response.LedgerResponse ledger(
            Long userId, String accountPublicId) {
        Account account = requireAccount(userId, accountPublicId);
        BigDecimal equity = valuation.equityOf(account);
        var positions = positionRepository.findByAccountIdOrderByInstrumentIdAsc(account.getId());
        Map<Long, com.tradepulse.position.domain.PositionTag> tags =
                new java.util.HashMap<>();
        if (!positions.isEmpty()) {
            List<Long> ids = new ArrayList<>();
            for (var position : positions) {
                ids.add(position.getId());
            }
            for (var tag : positionTagRepository.findByPositionIdIn(ids)) {
                tags.put(tag.getPositionId(), tag);
            }
        }
        List<com.tradepulse.position.dto.response.LedgerResponse.Row> rows = new ArrayList<>();
        var totals = new java.util.LinkedHashMap<String, BigDecimal>();
        for (var position : positions) {
            BigDecimal mark = valuation.markPrice(position.getInstrumentId())
                    .orElse(position.getAvgPrice());
            BigDecimal notional = position.getQuantity().abs().multiply(mark);
            var tag = tags.get(position.getId());
            Layer layer = tag == null ? Layer.UNCLASSIFIED : tag.layerEnum();
            rows.add(new com.tradepulse.position.dto.response.LedgerResponse.Row(
                    position.getId().toString(),
                    position.getInstrumentId(),
                    layer.name(),
                    Decimals.qty(position.getQuantity()),
                    Decimals.price(mark),
                    Decimals.money(notional),
                    tag == null || tag.getRiskAmount() == null
                            ? null
                            : Decimals.money(tag.getRiskAmount()),
                    tag == null || tag.getRiskPct() == null ? null : Decimals.pct(tag.getRiskPct()),
                    tag == null ? null : tag.getPeriod()));
            totals.merge(layer.name(), notional, BigDecimal::add);
        }
        Map<String, String> totalsText = new java.util.LinkedHashMap<>();
        totals.forEach((key, value) -> totalsText.put(key, Decimals.money(value)));
        return new com.tradepulse.position.dto.response.LedgerResponse(
                account.getPublicId().toString(), Decimals.money(equity), rows, totalsText);
    }

    @Transactional(readOnly = true)
    public AllocationConfig configFor(Account account) {
        return configOf(account);
    }

    private AllocationConfig configOf(Account account) {
        return allocationRepository.findByAccountId(account.getId())
                .map(PositionAllocation::toConfig)
                .orElseGet(() -> AllocationConfig.defaults(2, RiskTier.MEDIUM));
    }

    private AllocationResponse toResponse(Account account, AllocationConfig config, AllocationSnapshot snapshot) {
        List<LayerView> layers = new ArrayList<>();
        for (Layer layer : List.of(Layer.CORE, Layer.SATELLITE, Layer.RESERVE, Layer.UNCLASSIFIED)) {
            layers.add(new LayerView(
                    layer.name(),
                    Decimals.pct(config.layerPct(layer)),
                    Decimals.money(snapshot.layerCapNotional().getOrDefault(layer, BigDecimal.ZERO)),
                    Decimals.money(snapshot.layerUsedNotional().getOrDefault(layer, BigDecimal.ZERO)),
                    Decimals.money(snapshot.remainingOf(layer))));
        }
        Capacity capacity = new Capacity(
                Decimals.pct(snapshot.uCapPct()),
                Decimals.multiple(snapshot.xCap()),
                Decimals.money(snapshot.absoluteCapNotional()),
                Decimals.money(snapshot.totalCapNotional()));
        return new AllocationResponse(
                account.getPublicId().toString(),
                Decimals.money(snapshot.equity()),
                snapshot.leverage(),
                config.riskTier().name(),
                capacity,
                layers,
                Decimals.money(snapshot.totalUsedNotional()),
                Decimals.money(snapshot.totalRemainingNotional()),
                snapshot.locked(),
                snapshot.lockReason());
    }

    private Account requireAccount(Long userId, String accountPublicId) {
        UUID publicId;
        try {
            publicId = UUID.fromString(accountPublicId);
        } catch (IllegalArgumentException | NullPointerException ex) {
            throw new ApiException(ErrorCode.VALIDATION_ERROR, HttpStatus.BAD_REQUEST, "accountPublicId 非法");
        }
        return accountRepository.findByPublicIdAndUserId(publicId, userId)
                .orElseThrow(() -> new ApiException(
                        ErrorCode.NOT_FOUND, HttpStatus.NOT_FOUND, "账户不存在或不属于当前用户"));
    }

    private static RiskTier parseTier(String raw) {
        if (raw == null || raw.isBlank()) {
            return RiskTier.MEDIUM;
        }
        try {
            return RiskTier.valueOf(raw.trim().toUpperCase());
        } catch (IllegalArgumentException ex) {
            throw new IllegalArgumentException("riskTier 取值非法：" + raw);
        }
    }

    private static BigDecimal dec(String raw, String field) {
        if (raw == null || raw.isBlank()) {
            throw new IllegalArgumentException(field + " 不能为空");
        }
        try {
            return new BigDecimal(raw.trim());
        } catch (NumberFormatException ex) {
            throw new IllegalArgumentException(field + " 不是合法十进制数：" + raw);
        }
    }
}
