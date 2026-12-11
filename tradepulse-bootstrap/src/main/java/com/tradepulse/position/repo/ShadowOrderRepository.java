package com.tradepulse.position.repo;

import java.util.Collection;
import java.util.List;
import java.util.Optional;
import java.util.UUID;

import org.springframework.data.domain.Page;
import org.springframework.data.domain.Pageable;
import org.springframework.data.jpa.repository.JpaRepository;

import com.tradepulse.position.domain.ShadowOrder;

public interface ShadowOrderRepository extends JpaRepository<ShadowOrder, Long> {

    Optional<ShadowOrder> findByPublicId(UUID publicId);

    Optional<ShadowOrder> findBySignalId(Long signalId);

    /** B25：止损离场冷却——最近一次以 STOP 关闭的影子单。 */
    Optional<ShadowOrder> findFirstByAccountIdAndInstrumentIdAndCloseReasonOrderByClosedAtDesc(
            Long accountId, String instrumentId, String closeReason);

    /** 用户维度分页：status 为空时查全部。 */
    Page<ShadowOrder> findByUserIdOrderByOpenedAtDesc(Long userId, Pageable pageable);

    Page<ShadowOrder> findByUserIdAndStatusOrderByOpenedAtDesc(Long userId, String status, Pageable pageable);

    /** 全部 OPEN 的影子订单，供结算轮询扫描。 */
    List<ShadowOrder> findByStatus(String status);

    /** 按用户统计汇总：OPEN / CLOSED 计数与 CLOSED 的假设盈亏列表。 */
    long countByUserIdAndStatus(Long userId, String status);

    List<ShadowOrder> findByUserIdAndStatus(Long userId, String status);

    // —— 交易管理归因（V51）：影子订单按 trade_task_id 归到交易 ——

    /** 交易明细 · 影子订单页签：时间倒序分页。 */
    Page<ShadowOrder> findByTradeTaskId(Long tradeTaskId, Pageable pageable);

    /** 影子运行的统计口径：CLOSED 影子 pnl 合计计入已实现盈亏。 */
    List<ShadowOrder> findByTradeTaskIdAndStatus(Long tradeTaskId, String status);

    List<ShadowOrder> findByTradeTaskId(Long tradeTaskId);

    /** 列表批量取影子订单，避免逐条交易查询。 */
    List<ShadowOrder> findByTradeTaskIdIn(Collection<Long> tradeTaskIds);

    /** 明细汇总：被风控 / 规则拦截的未执行次数。 */
    long countByTradeTaskIdAndReasonIn(Long tradeTaskId, Collection<String> reasons);

    /** 删除交易前的运行记录守卫。 */
    boolean existsByTradeTaskId(Long tradeTaskId);
}
