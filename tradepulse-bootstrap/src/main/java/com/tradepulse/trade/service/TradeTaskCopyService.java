package com.tradepulse.trade.service;

import java.util.ArrayList;
import java.util.LinkedHashSet;
import java.util.List;
import java.util.Set;

import org.springframework.http.HttpStatus;
import org.springframework.stereotype.Service;

import com.tradepulse.auth.security.AuthUserPrincipal;
import com.tradepulse.trade.dto.request.CopyTradeTaskRequest;
import com.tradepulse.trade.dto.request.CreateTradeTaskRequest;
import com.tradepulse.trade.dto.response.CopyTradeTaskResponse;
import com.tradepulse.trade.dto.response.TradeTaskView;
import com.tradepulse.web.ApiException;
import com.tradepulse.web.ErrorCode;

import lombok.RequiredArgsConstructor;

/**
 * 复制交易（T11）：沿用源交易的账户 / 策略 / 执行方式 / 风险参数，复制到多个标的。
 * 每个目标独立创建（独立事务），一个失败不影响其它；目标与原交易同标的同周期时直接拒绝。
 */
@Service
@RequiredArgsConstructor
public class TradeTaskCopyService {

    private static final int MAX_TARGETS = 20;

    private final TradeTaskQueryService queryService;
    private final TradeTaskService tradeTaskService;

    public CopyTradeTaskResponse copy(
            AuthUserPrincipal principal, String publicId, CopyTradeTaskRequest request) {
        TradeTaskView source = queryService.get(principal.getUserId(), publicId);
        Set<String> instruments = new LinkedHashSet<>();
        if (request != null && request.instrumentIds() != null) {
            for (String raw : request.instrumentIds()) {
                if (raw != null && !raw.isBlank()) {
                    instruments.add(raw.trim());
                }
            }
        }
        if (instruments.isEmpty()) {
            throw new ApiException(
                    ErrorCode.VALIDATION_ERROR, HttpStatus.BAD_REQUEST, "instrumentIds is required")
                    .withMessageZh("请填写要复制到的标的");
        }
        if (instruments.size() > MAX_TARGETS) {
            throw new ApiException(
                    ErrorCode.VALIDATION_ERROR, HttpStatus.BAD_REQUEST, "too many targets")
                    .withMessageZh("一次最多复制到 " + MAX_TARGETS + " 个标的");
        }

        String interval = request.interval() == null || request.interval().isBlank()
                ? source.interval() : request.interval().trim();
        String amount = request.amount() == null || request.amount().isBlank()
                ? source.amount() : request.amount().trim();
        String namePrefix = request.namePrefix() == null || request.namePrefix().isBlank()
                ? source.name() : request.namePrefix().trim();

        List<CopyTradeTaskResponse.Item> items = new ArrayList<>();
        for (String instrumentId : instruments) {
            if (instrumentId.equals(source.instrumentId()) && interval.equals(source.interval())) {
                items.add(new CopyTradeTaskResponse.Item(
                        instrumentId, null, "目标与原交易的标的、周期相同，请改标的或周期"));
                continue;
            }
            String name = copyName(namePrefix, instrumentId, interval);
            try {
                TradeTaskView created = tradeTaskService.create(principal, new CreateTradeTaskRequest(
                        source.accountPublicId().toString(),
                        source.strategyPublicId().toString(),
                        instrumentId,
                        interval,
                        amount,
                        source.executionMode(),
                        source.riskPct(),
                        source.maxNotionalPerOrder(),
                        source.maxAutoOrdersPerDay(),
                        name,
                        source.notes(),
                        null,
                        null,
                        null,
                        null));
                items.add(new CopyTradeTaskResponse.Item(instrumentId, created, null));
            } catch (ApiException ex) {
                items.add(new CopyTradeTaskResponse.Item(
                        instrumentId, null,
                        ex.getMessageZh() == null || ex.getMessageZh().isBlank()
                                ? ex.getMessage() : ex.getMessageZh()));
            } catch (RuntimeException ex) {
                items.add(new CopyTradeTaskResponse.Item(
                        instrumentId, null,
                        ex.getMessage() == null ? "复制失败，请稍后重试" : ex.getMessage()));
            }
        }
        return new CopyTradeTaskResponse(List.copyOf(items));
    }

    /** 名称：前缀 · 标的代码 · 周期，最长 64（后端会再次截断）。 */
    private static String copyName(String prefix, String instrumentId, String interval) {
        String symbol = instrumentId == null ? "" : instrumentId.substring(instrumentId.lastIndexOf(':') + 1);
        String name = (prefix == null ? "" : prefix) + " · " + symbol + " · " + interval;
        return name.length() <= 64 ? name : name.substring(0, 64);
    }
}
