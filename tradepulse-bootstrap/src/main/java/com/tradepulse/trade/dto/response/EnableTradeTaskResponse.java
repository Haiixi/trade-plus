package com.tradepulse.trade.dto.response;

import java.util.List;

/**
 * 开启交易响应（需求 §5.4 / §5.5）：校验不通过是普通响应体（422），不走全局错误体。
 * 全部失败项一次返回，failures 的 messageZh / hintZh 供前端直接展示。
 */
public record EnableTradeTaskResponse(
        boolean ok,
        TradeTaskView task,
        String noticeZh,
        String realNoticeZh,
        List<Failure> failures) {

    /** 校验失败项：code 供程序判断，messageZh / hintZh 供展示。 */
    public record Failure(String code, String messageZh, String hintZh) {
    }

    public static EnableTradeTaskResponse success(TradeTaskView task, String noticeZh) {
        return new EnableTradeTaskResponse(true, task, noticeZh, null, List.of());
    }

    /** REAL 交易开启成功：noticeZh 为 null，真实执行提示放在 realNoticeZh。 */
    public static EnableTradeTaskResponse realSuccess(TradeTaskView task, String realNoticeZh) {
        return new EnableTradeTaskResponse(true, task, null, realNoticeZh, List.of());
    }

    public static EnableTradeTaskResponse failure(TradeTaskView task, List<Failure> failures) {
        return new EnableTradeTaskResponse(false, task, null, null, failures);
    }
}
