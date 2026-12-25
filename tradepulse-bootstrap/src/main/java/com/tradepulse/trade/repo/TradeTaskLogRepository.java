package com.tradepulse.trade.repo;

import java.time.Instant;
import java.util.Collection;
import java.util.List;
import java.util.Optional;

import org.springframework.data.domain.Pageable;
import org.springframework.data.jpa.repository.JpaRepository;
import org.springframework.data.jpa.repository.Query;
import org.springframework.data.repository.query.Param;

import com.tradepulse.trade.domain.TradeTaskLog;

public interface TradeTaskLogRepository extends JpaRepository<TradeTaskLog, Long> {

    /** 明细页运行日志：时间倒序。 */
    List<TradeTaskLog> findByTradeTaskIdOrderByCreatedAtDescIdDesc(Long tradeTaskId, Pageable pageable);

    List<TradeTaskLog> findByTradeTaskIdOrderByCreatedAtDesc(Long tradeTaskId);

    /** 时间线合并用：一次取该交易全部日志，内存与影子记录归并。 */
    List<TradeTaskLog> findByTradeTaskIdIn(Collection<Long> tradeTaskIds);

    /**
     * 交易生效时间：最近一次 ENABLED / RESUMED 日志的 created_at（所有开启路径——
     * 手动开启、resumeByReason、定时开启——都经 TradeTaskService.doEnable 写这两类日志）。
     * 空 = 没有开启日志（如 importSubscription 导入的存量交易），调用方回退交易创建时间。
     */
    @Query("""
            SELECT MAX(l.createdAt) FROM TradeTaskLog l
            WHERE l.tradeTaskId = :tradeTaskId AND l.event IN ('ENABLED', 'RESUMED')
            """)
    Optional<Instant> findLatestEnabledAt(@Param("tradeTaskId") Long tradeTaskId);
}
