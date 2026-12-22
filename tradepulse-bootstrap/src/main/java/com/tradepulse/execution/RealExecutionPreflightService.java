package com.tradepulse.execution;

import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Propagation;
import org.springframework.transaction.annotation.Transactional;

import com.tradepulse.paper.domain.Order;
import com.tradepulse.trade.domain.TradeTask;
import com.tradepulse.trade.repo.TradeTaskRepository;

import lombok.RequiredArgsConstructor;

/**
 * F-34（第 25 轮）：真实执行只读预检（独立事务，录制交易所事实）。
 *
 * <p>真实执行准入的交易所只读请求（凭据/合约规格/杠杆/持仓/挂单/风控快照）只能在这里的独立
 * {@code REQUIRES_NEW} 事务中执行；外层事务此时尚未取得资金桶门、也未持有任何业务行锁。
 * 预检结果只作为可丢弃的前置检查（失败可提前返回），成功结果不得作为最终放行依据；最终放行
 * 必须由锁门事务内用 {@link AdmissionEvalContext#replayWith} 基于门后重读的权威数据库状态重评。
 */
@Service
@RequiredArgsConstructor
public class RealExecutionPreflightService {

    /** 预检结果与录制的交易所事实（供锁门后 replay）。 */
    public record RealExecutionPreflight(
            AdmissionResult result,
            AdmissionEvalContext context) {
    }

    private final RealExecutionAdmissionService admissionService;
    private final TradeTaskRepository taskRepository;

    /** 订单口径预检：返回录制了交易所事实的上下文；不写任何数据库状态。 */
    @Transactional(propagation = Propagation.REQUIRES_NEW)
    public RealExecutionPreflight preflightOrder(Long taskId, Order order) {
        TradeTask task = taskId == null
                ? null
                : taskRepository.findById(taskId).orElse(null);
        AdmissionEvalContext context = AdmissionEvalContext.recording();
        AdmissionRequest request = admissionService.orderRequest(order, task);
        AdmissionResult result = admissionService.evaluate(request, context);
        return new RealExecutionPreflight(result, context);
    }

    /** 资格/开启口径预检（eligibilityMode=true，skipTaskDisabled=enableMode）。 */
    @Transactional(propagation = Propagation.REQUIRES_NEW)
    public RealExecutionPreflight preflightTaskEligibility(
            Long taskId, String direction, boolean enableMode) {
        TradeTask task = taskId == null
                ? null
                : taskRepository.findById(taskId).orElse(null);
        AdmissionEvalContext context = AdmissionEvalContext.recording();
        AdmissionRequest request;
        if (task == null) {
            request = new AdmissionRequest(
                    null, null, null, null, null, null, null,
                    direction, "OPEN", "MARKET", null, null, null, null,
                    true, false, false, false);
        } else {
            request = new AdmissionRequest(
                    task.getId(),
                    task.getAccountId(),
                    task.getStrategyId(),
                    task.getUserId(),
                    task.getExecutionConnectionId(),
                    task.getInstrumentId(),
                    task.getAllocationId(),
                    direction,
                    "OPEN",
                    "MARKET",
                    null,
                    null,
                    null,
                    null,
                    true,
                    false,
                    enableMode,
                    false);
        }
        AdmissionResult result = admissionService.evaluate(request, context);
        return new RealExecutionPreflight(result, context);
    }
}
