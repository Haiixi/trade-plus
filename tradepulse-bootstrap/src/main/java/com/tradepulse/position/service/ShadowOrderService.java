package com.tradepulse.position.service;

import java.math.BigDecimal;
import java.math.RoundingMode;
import java.util.List;

import org.springframework.data.domain.PageRequest;
import org.springframework.data.domain.Pageable;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;

import com.tradepulse.position.domain.Decimals;
import com.tradepulse.position.domain.ShadowOrder;
import com.tradepulse.position.dto.response.ShadowOrderViews;
import com.tradepulse.position.repo.ShadowOrderRepository;

import lombok.RequiredArgsConstructor;

/** 影子订单查询：只返回当前用户的数据，并给出假设盈亏汇总（REPLACED 不计入胜负与盈亏）。 */
@Service
@RequiredArgsConstructor
public class ShadowOrderService {

    private final ShadowOrderRepository shadowOrderRepository;

    @Transactional(readOnly = true)
    public ShadowOrderViews.ShadowOrderList list(Long userId, String status, int page, int size) {
        Pageable pageable = PageRequest.of(Math.max(page, 0), Math.min(Math.max(size, 1), 100));
        String normalized = status == null || status.isBlank()
                ? null
                : status.trim().toUpperCase();
        var rows = normalized == null
                ? shadowOrderRepository.findByUserIdOrderByOpenedAtDesc(userId, pageable)
                : shadowOrderRepository.findByUserIdAndStatusOrderByOpenedAtDesc(userId, normalized, pageable);
        List<ShadowOrderViews.ShadowOrderItem> items = rows.getContent().stream()
                .map(ShadowOrderService::toItem)
                .toList();
        return new ShadowOrderViews.ShadowOrderList(
                items, pageable.getPageNumber(), pageable.getPageSize(), rows.getTotalElements(),
                summary(userId));
    }

    /** 汇总口径：open = OPEN 数；closed = CLOSED 数；胜负按 returnPct 符号判定（数量未知的影子也计入）；
     * totalPnl 只累加非空 pnl；均收益率只统计 returnPct 非空的行；REPLACED 不计入。 */
    private ShadowOrderViews.Summary summary(Long userId) {
        long open = shadowOrderRepository.countByUserIdAndStatus(userId, ShadowOrder.Status.OPEN.name());
        long closed = shadowOrderRepository.countByUserIdAndStatus(userId, ShadowOrder.Status.CLOSED.name());
        List<ShadowOrder> closedRows = shadowOrderRepository
                .findByUserIdAndStatus(userId, ShadowOrder.Status.CLOSED.name());
        long wins = 0;
        long losses = 0;
        BigDecimal totalPnl = BigDecimal.ZERO;
        BigDecimal returnSum = BigDecimal.ZERO;
        int returnCount = 0;
        for (ShadowOrder row : closedRows) {
            if (row.getPnl() != null) {
                totalPnl = totalPnl.add(row.getPnl());
            }
            if (row.getReturnPct() != null) {
                int cmp = row.getReturnPct().signum();
                if (cmp > 0) {
                    wins++;
                } else if (cmp < 0) {
                    losses++;
                }
                returnSum = returnSum.add(row.getReturnPct());
                returnCount++;
            }
        }
        String winRate = wins + losses == 0
                ? null
                : BigDecimal.valueOf(wins)
                        .divide(BigDecimal.valueOf(wins + losses), 4, RoundingMode.HALF_UP)
                        .stripTrailingZeros()
                        .toPlainString();
        String avgReturnPct = returnCount == 0
                ? null
                : Decimals.pct(returnSum.divide(BigDecimal.valueOf(returnCount), 8, RoundingMode.HALF_UP));
        return new ShadowOrderViews.Summary(
                open, closed, wins, losses, winRate,
                Decimals.money(totalPnl), avgReturnPct);
    }

    private static ShadowOrderViews.ShadowOrderItem toItem(ShadowOrder shadow) {
        return new ShadowOrderViews.ShadowOrderItem(
                shadow.getPublicId().toString(),
                shadow.getSignalId(),
                shadow.getPlanId(),
                shadow.getInstrumentId(),
                shadow.getBarInterval(),
                shadow.getPeriod(),
                shadow.getSide(),
                Decimals.price(shadow.getEntryPrice()),
                shadow.getStopPrice() == null ? null : Decimals.price(shadow.getStopPrice()),
                shadow.getTargetPrice() == null ? null : Decimals.price(shadow.getTargetPrice()),
                shadow.getQuantity() == null ? null : Decimals.qty(shadow.getQuantity()),
                shadow.getNotional() == null ? null : Decimals.money(shadow.getNotional()),
                shadow.getReason(),
                shadow.getReasonDetail(),
                shadow.getStatus(),
                shadow.getOpenedAt() == null ? null : shadow.getOpenedAt().toString(),
                shadow.getClosePrice() == null ? null : Decimals.price(shadow.getClosePrice()),
                shadow.getClosedAt() == null ? null : shadow.getClosedAt().toString(),
                shadow.getCloseReason(),
                shadow.getPnl() == null ? null : Decimals.money(shadow.getPnl()),
                shadow.getReturnPct() == null ? null : Decimals.pct(shadow.getReturnPct()));
    }
}
