package com.tradepulse.chart.service;

/**
 * 会话移除回调：DELETE（SESSION_CLOSED）与空闲/到期回收（SESSION_EXPIRED）在移除会话之前
 * 触发，实现方（chart.ws 的 reset 通知器）借此向订阅者发送 {@code chart.reset} 并清理订阅。
 * 回调不得抛出异常阻塞移除流程；本接口不携带任何 WS 类型，保持 service 包与 WS 解耦。
 */
public interface ChartSessionRemovalListener {

    /** resetReason 取 ChartWsFrames 定义的 SESSION_CLOSED / SESSION_EXPIRED。 */
    void onSessionRemoved(ChartSession session, String resetReason);
}
