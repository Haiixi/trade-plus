package com.tradepulse.trade.repo;

import java.util.Collection;
import java.util.List;

import org.springframework.data.domain.Pageable;
import org.springframework.data.jpa.repository.JpaRepository;

import com.tradepulse.trade.domain.TradeTaskLog;

public interface TradeTaskLogRepository extends JpaRepository<TradeTaskLog, Long> {

    /** 明细页运行日志：时间倒序。 */
    List<TradeTaskLog> findByTradeTaskIdOrderByCreatedAtDescIdDesc(Long tradeTaskId, Pageable pageable);

    List<TradeTaskLog> findByTradeTaskIdOrderByCreatedAtDesc(Long tradeTaskId);

    /** 时间线合并用：一次取该交易全部日志，内存与影子记录归并。 */
    List<TradeTaskLog> findByTradeTaskIdIn(Collection<Long> tradeTaskIds);
}
