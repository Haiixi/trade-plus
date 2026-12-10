package com.tradepulse.trade.service;

import java.util.ArrayList;
import java.util.LinkedHashSet;
import java.util.List;
import java.util.Set;

import org.springframework.http.HttpStatus;
import org.springframework.stereotype.Service;

import com.tradepulse.auth.security.AuthUserPrincipal;
import com.tradepulse.trade.dto.request.BatchDisableTradeTasksRequest;
import com.tradepulse.trade.dto.response.BatchDisableTradeTasksResponse;
import com.tradepulse.trade.dto.response.BatchDisableTradeTasksResponse.Failure;
import com.tradepulse.web.ApiException;
import com.tradepulse.web.ErrorCode;

import lombok.RequiredArgsConstructor;

/**
 * 批量关闭交易（需求 §5.4 / T10）：逐条调用单个关闭逻辑，每条独立事务——
 * 一条失败（不存在 / 无权限 / 平仓失败等）不回滚其它交易，结果按条返回。
 *
 * <p>不做 {@code @Transactional}：外层事务会让内层 {@code disable} 加入同一事务，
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
        Set<String> ids = new LinkedHashSet<>();
        if (request != null && request.publicIds() != null) {
            for (String raw : request.publicIds()) {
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
                    .withMessageZh("请选择要关闭的交易");
        }
        if (ids.size() > MAX_BATCH) {
            throw new ApiException(
                    ErrorCode.VALIDATION_ERROR,
                    HttpStatus.BAD_REQUEST,
                    "too many trade tasks in one batch")
                    .withMessageZh("一次最多关闭 " + MAX_BATCH + " 个交易");
        }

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

    private static String messageOf(ApiException ex) {
        String zh = ex.getMessageZh();
        return zh == null || zh.isBlank() ? ex.getMessage() : zh;
    }
}
