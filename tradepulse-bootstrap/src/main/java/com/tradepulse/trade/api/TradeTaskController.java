package com.tradepulse.trade.api;

import java.util.List;
import java.util.Map;

import org.springframework.http.HttpHeaders;
import org.springframework.http.HttpStatus;
import org.springframework.http.MediaType;
import org.springframework.http.ResponseEntity;
import org.springframework.security.core.annotation.AuthenticationPrincipal;
import org.springframework.web.bind.annotation.DeleteMapping;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.PatchMapping;
import org.springframework.web.bind.annotation.PathVariable;
import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.RequestBody;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RequestParam;
import org.springframework.web.bind.annotation.RestController;

import com.tradepulse.auth.security.AuthUserPrincipal;
import com.tradepulse.backtest.dto.response.BacktestJobResponse;
import com.tradepulse.execution.api.SubmitIntentQueryService;
import com.tradepulse.execution.api.SubmitIntentView;
import com.tradepulse.trade.dto.request.BatchDisableTradeTasksRequest;
import com.tradepulse.trade.dto.request.BatchEnableTradeTasksRequest;
import com.tradepulse.trade.dto.request.CopyTradeTaskRequest;
import com.tradepulse.trade.dto.request.CreateTradeTaskRequest;
import com.tradepulse.trade.dto.request.DisableTradeTaskRequest;
import com.tradepulse.trade.dto.request.EnableTradeTaskRequest;
import com.tradepulse.trade.dto.request.ResumeByReasonRequest;
import com.tradepulse.trade.dto.response.BatchDisableTradeTasksResponse;
import com.tradepulse.trade.dto.response.BatchEnableTradeTasksResponse;
import com.tradepulse.trade.dto.response.CopyTradeTaskResponse;
import com.tradepulse.trade.dto.response.EnableTradeTaskResponse;
import com.tradepulse.trade.dto.response.TradeTaskDetailPageResponse;
import com.tradepulse.trade.dto.response.TradeTaskDiagnosisResponse;
import com.tradepulse.trade.dto.response.TradeTaskListResponse;
import com.tradepulse.trade.dto.response.TradeTaskOptionsResponse;
import com.tradepulse.trade.dto.response.TradeTaskView;
import com.tradepulse.trade.service.TradeTaskBacktestService;
import com.tradepulse.trade.service.TradeTaskBatchService;
import com.tradepulse.trade.service.TradeTaskCopyService;
import com.tradepulse.trade.service.TradeTaskDiagnosisService;
import com.tradepulse.trade.service.TradeTaskExportService;
import com.tradepulse.trade.service.TradeTaskQueryService;
import com.tradepulse.trade.service.TradeTaskService;

import lombok.RequiredArgsConstructor;

/**
 * 交易管理接口（需求 §5，/api/v1/trade-tasks）：新建、列表筛选、编辑、开启（校验失败
 * 返回 422 响应体而非全局错误体）、关闭、归档删除、批量恢复、明细页签。
 */
@RestController
@RequestMapping("/api/v1/trade-tasks")
@RequiredArgsConstructor
public class TradeTaskController {

    private final TradeTaskService tradeTaskService;
    private final TradeTaskQueryService tradeTaskQueryService;
    private final TradeTaskDiagnosisService tradeTaskDiagnosisService;
    private final TradeTaskBacktestService tradeTaskBacktestService;
    private final TradeTaskBatchService tradeTaskBatchService;
    private final TradeTaskCopyService tradeTaskCopyService;
    private final TradeTaskExportService tradeTaskExportService;
    private final SubmitIntentQueryService submitIntentQueryService;

    /** 新建交易表单选项。 */
    @GetMapping("/options")
    public ResponseEntity<TradeTaskOptionsResponse> options() {
        return ResponseEntity.ok(tradeTaskQueryService.options());
    }

    /**
     * 列表（需求 §5.7）：查询前先做一次幂等存量导入（独立事务，失败只记日志不阻断）。
     * archived：缺省 false 只看未归档；true 只看已归档；all 全部。
     */
    @GetMapping
    public ResponseEntity<TradeTaskListResponse> list(
            @AuthenticationPrincipal AuthUserPrincipal principal,
            @RequestParam(required = false) String status,
            @RequestParam(required = false) String accountPublicId,
            @RequestParam(required = false) String strategyPublicId,
            @RequestParam(required = false) String interval,
            @RequestParam(required = false) String instrumentId,
            @RequestParam(required = false) String mode,
            @RequestParam(required = false) String origin,
            @RequestParam(required = false, defaultValue = "false") String archived,
            @RequestParam(required = false) String q,
            @RequestParam(required = false) String from,
            @RequestParam(required = false) String to,
            @RequestParam(required = false) String sort,
            @RequestParam(required = false) String dir,
            @RequestParam(required = false, defaultValue = "0") int page,
            @RequestParam(required = false, defaultValue = "20") int size) {
        tradeTaskService.importExistingSafely(principal);
        return ResponseEntity.ok(tradeTaskQueryService.list(
                principal.getUserId(), status, accountPublicId, strategyPublicId,
                interval, instrumentId, mode, origin, archived, q, from, to, sort, dir, page, size));
    }

    /** 新建交易：201，默认未开启，不产生任何下单。 */
    @PostMapping
    public ResponseEntity<TradeTaskView> create(
            @AuthenticationPrincipal AuthUserPrincipal principal,
            @RequestBody CreateTradeTaskRequest request) {
        return ResponseEntity.status(HttpStatus.CREATED)
                .body(tradeTaskService.create(principal, request));
    }

    /** 明细头部（需求 §5.8）：五要素 + 状态 + 统计。 */
    @GetMapping("/{publicId}")
    public ResponseEntity<TradeTaskView> get(
            @AuthenticationPrincipal AuthUserPrincipal principal,
            @PathVariable String publicId) {
        return ResponseEntity.ok(tradeTaskQueryService.get(principal.getUserId(), publicId));
    }

    /** 运行诊断（需求 §5.8 / T9）：解释「为什么没下单」。 */
    @GetMapping("/{publicId}/diagnosis")
    public ResponseEntity<TradeTaskDiagnosisResponse> diagnosis(
            @AuthenticationPrincipal AuthUserPrincipal principal,
            @PathVariable String publicId) {
        return ResponseEntity.ok(
                tradeTaskDiagnosisService.diagnose(principal.getUserId(), publicId));
    }

    /** 批量开启（需求 §5.4 / T10）：逐条校验并开启，返回成功数与失败原因。 */
    @PostMapping("/enable-batch")
    public ResponseEntity<BatchEnableTradeTasksResponse> enableBatch(
            @AuthenticationPrincipal AuthUserPrincipal principal,
            @RequestBody(required = false) Map<String, Object> body) {
        return ResponseEntity.ok(tradeTaskBatchService.enableBatch(
                principal, BatchEnableTradeTasksRequest.from(body)));
    }

    /** 批量关闭（需求 §5.4 / T10）：逐条执行，返回成功数与失败原因。 */
    @PostMapping("/disable-batch")
    public ResponseEntity<BatchDisableTradeTasksResponse> disableBatch(
            @AuthenticationPrincipal AuthUserPrincipal principal,
            @RequestBody BatchDisableTradeTasksRequest request) {
        return ResponseEntity.ok(tradeTaskBatchService.disableBatch(principal, request));
    }

    /** 用交易参数创建回测（需求 §5.6 / T12）：策略、标的、周期、金额取自交易。 */
    @PostMapping("/{publicId}/backtest")
    public ResponseEntity<BacktestJobResponse> backtest(
            @AuthenticationPrincipal AuthUserPrincipal principal,
            @PathVariable String publicId) {
        return ResponseEntity.status(HttpStatus.CREATED)
                .body(tradeTaskBacktestService.createForTrade(principal, publicId));
    }

    /** 复制交易（T11）：源交易的账户 / 策略 / 执行方式 / 金额复制到多个标的。 */
    @PostMapping("/{publicId}/copy")
    public ResponseEntity<CopyTradeTaskResponse> copy(
            @AuthenticationPrincipal AuthUserPrincipal principal,
            @PathVariable String publicId,
            @RequestBody CopyTradeTaskRequest request) {
        return ResponseEntity.ok(tradeTaskCopyService.copy(principal, publicId, request));
    }

    /** 明细导出（T14）：订单 / 成交 / 运行日志 CSV（UTF-8 BOM）。 */
    @GetMapping("/{publicId}/export")
    public ResponseEntity<byte[]> export(
            @AuthenticationPrincipal AuthUserPrincipal principal,
            @PathVariable String publicId,
            @RequestParam(name = "type", defaultValue = "orders") String type) {
        TradeTaskExportService.ExportFile file =
                tradeTaskExportService.export(principal.getUserId(), publicId, type);
        return ResponseEntity.ok()
                .header(HttpHeaders.CONTENT_DISPOSITION,
                        "attachment; filename=\"" + file.filename() + "\"")
                .contentType(MediaType.parseMediaType("text/csv; charset=UTF-8"))
                .body(file.content());
    }

    /**
     * 编辑（需求 §5.6）：账户 / 策略 / 标的 / 周期只在未开启时可改；其余字段开启中也可改。
     * 用 Map 接收以区分「字段未出现」与「显式 null」。
     */
    @PatchMapping("/{publicId}")
    public ResponseEntity<TradeTaskView> patch(
            @AuthenticationPrincipal AuthUserPrincipal principal,
            @PathVariable String publicId,
            @RequestBody Map<String, Object> body) {
        return ResponseEntity.ok(tradeTaskService.patch(principal, publicId, body));
    }

    /**
     * 开启（需求 §5.4 / §5.5）：校验通过 200 {ok:true, task, noticeZh?}；
     * 不通过 422 {ok:false, task, failures:[...]}（普通响应体，不走全局错误体）。
     * 已开启且被暂停的交易调本方法即恢复。
     */
    @PostMapping("/{publicId}/enable")
    public ResponseEntity<EnableTradeTaskResponse> enable(
            @AuthenticationPrincipal AuthUserPrincipal principal,
            @PathVariable String publicId,
            @RequestBody(required = false) Map<String, Object> body) {
        EnableTradeTaskResponse response = tradeTaskService.enable(
                principal, publicId, EnableTradeTaskRequest.from(body));
        return ResponseEntity.status(response.ok() ? HttpStatus.OK : HttpStatus.UNPROCESSABLE_ENTITY)
                .body(response);
    }

    /** 关闭（需求 §5.4）：可传 closePositions 同时平仓（T10）；缺省只停自动交易。 */
    @PostMapping("/{publicId}/disable")
    public ResponseEntity<TradeTaskView> disable(
            @AuthenticationPrincipal AuthUserPrincipal principal,
            @PathVariable String publicId,
            @RequestBody(required = false) Map<String, Object> body) {
        Boolean raw = body != null && body.get("closePositions") instanceof Boolean b ? b : null;
        return ResponseEntity.ok(tradeTaskService.disable(
                principal, publicId, DisableTradeTaskRequest.of(raw).closePositions()));
    }

    /** 归档：开启中的要先关闭。 */
    @PostMapping("/{publicId}/archive")
    public ResponseEntity<TradeTaskView> archive(
            @AuthenticationPrincipal AuthUserPrincipal principal,
            @PathVariable String publicId) {
        return ResponseEntity.ok(tradeTaskService.archive(principal, publicId));
    }

    /** 取消归档。 */
    @PostMapping("/{publicId}/unarchive")
    public ResponseEntity<TradeTaskView> unarchive(
            @AuthenticationPrincipal AuthUserPrincipal principal,
            @PathVariable String publicId) {
        return ResponseEntity.ok(tradeTaskService.unarchive(principal, publicId));
    }

    /** 删除：有运行记录 409；releaseAllocation=true 时按条件释放资金桶。 */
    @DeleteMapping("/{publicId}")
    public ResponseEntity<Void> delete(
            @AuthenticationPrincipal AuthUserPrincipal principal,
            @PathVariable String publicId,
            @RequestParam(required = false, defaultValue = "false") boolean releaseAllocation) {
        tradeTaskService.delete(principal, publicId, releaseAllocation);
        return ResponseEntity.noContent().build();
    }

    /** 批量恢复（需求 §6 Q-7）：解冻后按原因恢复该账户下暂停的交易。 */
    @PostMapping("/resume-by-reason")
    public ResponseEntity<?> resumeByReason(
            @AuthenticationPrincipal AuthUserPrincipal principal,
            @RequestBody ResumeByReasonRequest request) {
        return ResponseEntity.ok(tradeTaskService.resumeByReason(principal, request));
    }

    // —— 明细页签（需求 §5.8） ——

    @GetMapping("/{publicId}/signals")
    public ResponseEntity<TradeTaskDetailPageResponse> signals(
            @AuthenticationPrincipal AuthUserPrincipal principal,
            @PathVariable String publicId,
            @RequestParam(required = false, defaultValue = "0") int page,
            @RequestParam(required = false, defaultValue = "20") int size) {
        return ResponseEntity.ok(tradeTaskQueryService.signals(principal.getUserId(), publicId, page, size));
    }

    @GetMapping("/{publicId}/plans")
    public ResponseEntity<TradeTaskDetailPageResponse> plans(
            @AuthenticationPrincipal AuthUserPrincipal principal,
            @PathVariable String publicId,
            @RequestParam(required = false, defaultValue = "0") int page,
            @RequestParam(required = false, defaultValue = "20") int size) {
        return ResponseEntity.ok(tradeTaskQueryService.plans(principal.getUserId(), publicId, page, size));
    }

    @GetMapping("/{publicId}/orders")
    public ResponseEntity<TradeTaskDetailPageResponse> orders(
            @AuthenticationPrincipal AuthUserPrincipal principal,
            @PathVariable String publicId,
            @RequestParam(required = false, defaultValue = "0") int page,
            @RequestParam(required = false, defaultValue = "20") int size) {
        return ResponseEntity.ok(tradeTaskQueryService.orders(principal.getUserId(), publicId, page, size));
    }

    @GetMapping("/{publicId}/fills")
    public ResponseEntity<TradeTaskDetailPageResponse> fills(
            @AuthenticationPrincipal AuthUserPrincipal principal,
            @PathVariable String publicId,
            @RequestParam(required = false, defaultValue = "0") int page,
            @RequestParam(required = false, defaultValue = "20") int size) {
        return ResponseEntity.ok(tradeTaskQueryService.fills(principal.getUserId(), publicId, page, size));
    }

    @GetMapping("/{publicId}/positions")
    public ResponseEntity<TradeTaskDetailPageResponse> positions(
            @AuthenticationPrincipal AuthUserPrincipal principal,
            @PathVariable String publicId,
            @RequestParam(required = false, defaultValue = "0") int page,
            @RequestParam(required = false, defaultValue = "20") int size) {
        return ResponseEntity.ok(tradeTaskQueryService.positions(principal.getUserId(), publicId, page, size));
    }

    @GetMapping("/{publicId}/shadow-orders")
    public ResponseEntity<TradeTaskDetailPageResponse> shadowOrders(
            @AuthenticationPrincipal AuthUserPrincipal principal,
            @PathVariable String publicId,
            @RequestParam(required = false, defaultValue = "0") int page,
            @RequestParam(required = false, defaultValue = "20") int size) {
        return ResponseEntity.ok(tradeTaskQueryService.shadowOrders(principal.getUserId(), publicId, page, size));
    }

    @GetMapping("/{publicId}/logs")
    public ResponseEntity<TradeTaskDetailPageResponse> logs(
            @AuthenticationPrincipal AuthUserPrincipal principal,
            @PathVariable String publicId,
            @RequestParam(required = false, defaultValue = "0") int page,
            @RequestParam(required = false, defaultValue = "20") int size) {
        return ResponseEntity.ok(tradeTaskQueryService.logs(principal.getUserId(), publicId, page, size));
    }

    /** 真实执行提交意图列表（R20，规格 §4.5）：按 id 倒序，不返回 raw_last_response。 */
    @GetMapping("/{publicId}/submit-intents")
    public ResponseEntity<List<SubmitIntentView>> submitIntents(
            @AuthenticationPrincipal AuthUserPrincipal principal,
            @PathVariable String publicId) {
        return ResponseEntity.ok(submitIntentQueryService.list(principal.getUserId(), publicId));
    }
}
