package com.tradepulse.trade.dto.response;

import java.time.Instant;
import java.util.UUID;

/**
 * 交易视图（需求 §5.7 列表 / §5.4 详情）：金额与时间用字符串传输。
 * 状态读取时推导（TradeTaskStatusResolver）；统计口径见 TradeTaskService.viewOf。
 *
 * @param publicId            交易 publicId
 * @param name                交易名称
 * @param origin              MANUAL 手动创建 | IMPORTED 存量导入
 * @param archived            已归档
 * @param accountPublicId     账户 publicId
 * @param accountName         账户名称
 * @param accountCategory     账户类别 OWN / CRYPTO / A_SHARE
 * @param accountMode         PAPER 模拟 | LIVE 实盘
 * @param accountStatus       ACTIVE / FROZEN
 * @param strategyPublicId    策略 publicId
 * @param strategyName        策略名称
 * @param strategyStatus      策略状态 ACTIVE / PAUSED / ERROR / DRAFT
 * @param instrumentId        标的
 * @param interval            周期（1m…1y）
 * @param executionMode       AUTO 自动执行 | MANUAL 人工确认
 * @param executionChannel    真实执行意图：SHADOW 影子（存量 NULL 归一为 SHADOW）| REAL 真实执行
 * @param executionConnection REAL 交易绑定的执行连接摘要；影子交易为 null
 * @param realSubmitArmed     部署级真实提交武装开关（tradepulse.deepcoin.real-submit-armed）
 * @param amount              该交易的资金上限
 * @param usedAmount          该交易（桶 × 标的）的持仓成本合计
 * @param allocatedAmount     所在资金桶的金额（未建桶为 null）
 * @param sharedBucket        占额方式：true 整桶型（上限=整个桶，开启不写 maxNotional）；false 子额度型（占 amount 子额度）
 * @param allocationPublicId  所在资金桶 publicId（未建桶为 null）
 * @param riskPct             单笔风险比例（可空）
 * @param maxNotionalPerOrder 单笔名义上限（可空）
 * @param maxAutoOrdersPerDay 每日自动下单笔数上限（可空）
 * @param enabled             开关（用户意图）
 * @param status              OFF / RUNNING / PAUSED / SHADOW（读取时推导）
 * @param pauseReason         暂停原因代码（仅 PAUSED）
 * @param authStatus          实盘账户的连接状态；其余 null
 * @param lastSignalAt        该订阅最新信号时间
 * @param lastOrderAt         本交易最新订单时间（影子运行为 null）
 * @param ordersCount         本交易订单数（影子运行计影子订单数）
 * @param realizedPnl         已实现盈亏（影子运行取 CLOSED 影子 pnl 合计）
 * @param unrealizedPnl       浮动盈亏
 * @param todayRealizedPnl    今日已实现盈亏（按平仓时间落在今日统计）
 * @param fees                成交手续费合计
 * @param closedTrades        平仓次数（FIFO）
 * @param winCount            盈利平仓次数
 * @param notes               备注
 */
public record TradeTaskView(
        UUID publicId,
        String name,
        String origin,
        boolean archived,
        UUID accountPublicId,
        String accountName,
        String accountCategory,
        String accountMode,
        String accountStatus,
        UUID strategyPublicId,
        String strategyName,
        String strategyStatus,
        String instrumentId,
        String interval,
        String executionMode,
        String executionChannel,
        ExecutionConnection executionConnection,
        boolean realSubmitArmed,
        String amount,
        String usedAmount,
        String allocatedAmount,
        boolean sharedBucket,
        UUID allocationPublicId,
        String riskPct,
        String maxNotionalPerOrder,
        Integer maxAutoOrdersPerDay,
        boolean enabled,
        String status,
        String pauseReason,
        String authStatus,
        Instant lastSignalAt,
        Instant lastOrderAt,
        long ordersCount,
        String realizedPnl,
        String unrealizedPnl,
        String todayRealizedPnl,
        String fees,
        int closedTrades,
        int winCount,
        /** 按已实现盈亏（平仓顺序）峰值回撤的最大值，非负金额。 */
        String maxDrawdown,
        /** 被风控 / 规则拦截的未执行次数（AUTO_REJECTED / PLAN_REJECTED / POSITION_PERIOD）。 */
        long blockedCount,
        /** 盈亏比 = 盈利总额 ÷ 亏损总额；无亏损为 INF，无平仓为 null。 */
        String profitFactor,
        /** 单笔期望 = 已实现盈亏 ÷ 平仓笔数；无平仓为 null。 */
        String expectancy,
        String notes,
        Instant scheduledStartAt,
        Instant expiresAt,
        Instant autoStartAttemptedAt,
        Instant createdAt,
        Instant updatedAt) {

    /** 真实执行连接摘要（不返回任何密钥/密文）。 */
    public record ExecutionConnection(
            UUID publicId,
            String venue,
            String network,
            String label,
            String status,
            String statusReason) {}
}
