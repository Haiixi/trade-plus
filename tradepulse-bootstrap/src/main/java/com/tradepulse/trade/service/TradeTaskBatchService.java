package com.tradepulse.trade.service;

import java.util.ArrayList;
import java.util.LinkedHashSet;
import java.util.List;
import java.util.Set;

import org.springframework.http.HttpStatus;
import org.springframework.stereotype.Service;

import com.tradepulse.auth.security.AuthUserPrincipal;
import com.tradepulse.trade.dto.request.BatchDisableTradeTasksRequest;
import com.tradepulse.trade.dto.request.BatchEnableTradeTasksRequest;
import com.tradepulse.trade.dto.request.EnableTradeTaskRequest;
import com.tradepulse.trade.dto.response.BatchDisableTradeTasksResponse;
import com.tradepulse.trade.dto.response.BatchDisableTradeTasksResponse.Failure;
import com.tradepulse.trade.dto.response.BatchEnableTradeTasksResponse;
import com.tradepulse.trade.dto.response.EnableTradeTaskResponse;
import com.tradepulse.web.ApiException;
import com.tradepulse.web.ErrorCode;

import lombok.RequiredArgsConstructor;

/**
 * 批量开启 / 关闭交易（需求 §5.4 / T10）：逐条调用单个开启 / 关闭逻辑，每条独立事务——
 * 一条失败（不存在 / 无权限 / 校验未通过 / 平仓失败等）不回滚其它交易，结果按条返回。
 *
 * <p>不做 {@code @Transactional}：外层事务会让内层方法加入同一事务，
 * 任一失败即把整批标记为 rollback-only，失去「部分成功」语义。
 */
@Service
@RequiredArgsConstructor
public class TradeTaskBatchService {

    /** 单次批量上限，避免误操作 / 滥用。 */
    static final int MAX_BATCH = 100;

    private final TradeTaskService tradeTaskService;

    public BatchDisableTradeTasksResponse disableBatch(
            AuthUserPrincipal principal, BatchDisableTradeTasksRequest request) {
        Set<String> ids = normalizeIds(
                request == null ? null : request.publicIds(), "请选择要关闭的交易", "关闭");
        boolean closePositions = request.closePositionsOrDefault();
        int disabled = 0;
        List<Failure> failures = new ArrayList<>();
        for (String publicId : ids) {
            try {
                tradeTaskService.disable(principal, publicId, closePositions);
                disabled++;
            } catch (ApiException ex) {
                failures.add(new Failure(publicId, messageOf(ex)));
            } catch (RuntimeException ex) {
                failures.add(new Failure(publicId, ex.getMessage() == null
                        ? "关闭失败，请稍后重试"
                        : ex.getMessage()));
            }
        }
        return new BatchDisableTradeTasksResponse(ids.size(), disabled, List.copyOf(failures));
    }

    /**
     * 批量开启：逐条走单个开启校验与编排；校验未通过的任务返回逐项原因，其它任务照常开启。
     */
    public BatchEnableTradeTasksResponse enableBatch(
            AuthUserPrincipal principal, BatchEnableTradeTasksRequest request) {
        Set<String> ids = normalizeIds(
                request == null ? null : request.publicIds(), "请选择要开启的交易", "开启");
        EnableTradeTaskRequest enableRequest =
                new EnableTradeTaskRequest(request.acknowledgedRiskOrDefault());
        int enabled = 0;
        List<BatchEnableTradeTasksResponse.Item> failed = new ArrayList<>();
        for (String publicId : ids) {
            try {
                EnableTradeTaskResponse response =
                        tradeTaskService.enable(principal, publicId, enableRequest);
                if (response.ok()) {
                    enabled++;
                } else {
                    failed.add(new BatchEnableTradeTasksResponse.Item(
                            publicId, response.failures()));
                }
            } catch (ApiException ex) {
                failed.add(new BatchEnableTradeTasksResponse.Item(
                        publicId,
                        List.of(new EnableTradeTaskResponse.Failure(
                                ex.getCode().name(), messageOf(ex), null))));
            } catch (RuntimeException ex) {
                failed.add(new BatchEnableTradeTasksResponse.Item(
                        publicId,
                        List.of(new EnableTradeTaskResponse.Failure(
                                ErrorCode.CONFLICT.name(),
                                ex.getMessage() == null ? "开启失败，请稍后重试" : ex.getMessage(),
                                null))));
            }
        }
        return new BatchEnableTradeTasksResponse(ids.size(), enabled, List.copyOf(failed));
    }

    /** 去重、去空、校验非空与上限。 */
    private static Set<String> normalizeIds(List<String> rawIds, String emptyMessage, String action) {
        Set<String> ids = new LinkedHashSet<>();
        if (rawIds != null) {
            for (String raw : rawIds) {
                if (raw != null && !raw.isBlank()) {
                    ids.add(raw.trim());
                }
            }
        }
        if (ids.isEmpty()) {
            throw new ApiException(
                    ErrorCode.VALIDATION_ERROR,
                    HttpStatus.BAD_REQUEST,
                    "publicIds is required")
                    .withMessageZh(emptyMessage);
        }
        if (ids.size() > MAX_BATCH) {
            throw new ApiException(
                    ErrorCode.VALIDATION_ERROR,
                    HttpStatus.BAD_REQUEST,
                    "too many trade tasks in one batch")
                    .withMessageZh("一次最多" + action + " " + MAX_BATCH + " 个交易");
        }
        return ids;
    }

    private static String messageOf(ApiException ex) {
        String zh = ex.getMessageZh();
        return zh == null || zh.isBlank() ? ex.getMessage() : zh;
    }
}
