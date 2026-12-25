package com.tradepulse.position.service;

import java.util.UUID;

import org.springframework.http.HttpStatus;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;

import com.tradepulse.paper.domain.Account;
import com.tradepulse.paper.repo.AccountRepository;
import com.tradepulse.position.domain.Decimals;
import com.tradepulse.position.domain.StrategyAllocation;
import com.tradepulse.position.repo.StrategyAllocationRepository;
import com.tradepulse.position.dto.request.PrecheckRequest;
import com.tradepulse.position.dto.response.PrecheckResponse;
import com.tradepulse.position.dto.response.PrecheckResponse.CheckView;
import com.tradepulse.web.ApiException;
import com.tradepulse.web.ErrorCode;

import lombok.RequiredArgsConstructor;

/**
 * 下单前预检：检查序列复用 {@link OrderRiskEvaluator}（唯一事实来源），
 * 通过则签发一次有效的 orderToken（设计 §6）。
 */
@Service
@RequiredArgsConstructor
public class RiskPrecheckService {

    private final AccountRepository accountRepository;
    private final OrderTokenStore tokenStore;
    private final OrderRiskEvaluator evaluator;
    private final StrategyAllocationRepository allocationRepository;

    @Transactional
    public PrecheckResponse precheck(Long userId, PrecheckRequest request) {
        Account account = requireAccount(userId, request.accountPublicId());
        Long allocationId = null;
        if (request.allocationPublicId() != null && !request.allocationPublicId().isBlank()) {
            StrategyAllocation allocation = allocationRepository
                    .findByPublicIdAndUserId(java.util.UUID.fromString(request.allocationPublicId().trim()), userId)
                    .orElseThrow(() -> new ApiException(
                            ErrorCode.NOT_FOUND, HttpStatus.NOT_FOUND, "资金桶不存在"));
            if (!allocation.getAccountId().equals(account.getId())) {
                throw new ApiException(ErrorCode.VALIDATION_ERROR, HttpStatus.BAD_REQUEST, "资金桶与账户不一致");
            }
            allocationId = allocation.getId();
        }
        OrderRiskEvaluator.EvaluationResult result = evaluator.evaluateCore(
                account,
                request.instrumentId(),
                request.qty(),
                request.entry(),
                request.stop(),
                request.leverage(),
                request.period(),
                request.riskLevel(),
                null,
                // precheck 无策略上下文：不做阶梯检查、不写阶梯状态
                null,
                null,
                allocationId);
        String token = null;
        if (result.allowed()) {
            token = tokenStore.issue(
                    userId,
                    account.getId(),
                    request.instrumentId(),
                    request.side(),
                    result.qty(),
                    result.entry());
        }
        return new PrecheckResponse(
                result.allowed(),
                token,
                result.tier().name(),
                Decimals.money(result.equity()),
                Decimals.money(result.notional()),
                Decimals.money(result.margin()),
                Decimals.pct(result.usagePct()),
                Decimals.multiple(result.exposure()),
                result.riskPct() == null ? null : Decimals.pct(result.riskPct()),
                result.checks().stream()
                        .map(c -> new CheckView(c.code(), c.pass(), c.blocking(), c.detail()))
                        .toList(),
                result.suggestions());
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
}
