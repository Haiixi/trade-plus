package com.tradepulse.trade.service;

import java.util.List;

import org.springframework.stereotype.Component;

import com.tradepulse.trade.domain.TradeTask;

import jakarta.persistence.EntityManager;
import jakarta.persistence.EntityNotFoundException;
import jakarta.persistence.PersistenceContext;

/**
 * F-07 / F-12：交易行悲观锁（{@code SELECT ... FOR NO KEY UPDATE}，与原先
 * {@code PESSIMISTIC_WRITE} 的锁强度一致）。
 *
 * <p>计划开仓、交易关闭、交易开启与账户冻结都在各自事务的第一处争用资源上先锁定
 * {@code trade_tasks} 行，使同一交易上的状态变更与下单串行化。
 *
 * <p>F-12：不能对可能已被并发删除的实体直接执行
 * {@code entityManager.refresh(task, LockModeType.PESSIMISTIC_WRITE)}——行不存在时 Hibernate 抛
 * {@code UnresolvableObjectException}，经 {@code SessionImpl.fireRefresh} →
 * {@code ExceptionConverterImpl.convert(HibernateException, LockOptions)} 转成
 * {@code jakarta.persistence.EntityNotFoundException} 时调用 {@code rollbackIfNecessary}，该异常不在
 * 非回滚白名单内，会执行 {@code session.markForRollbackOnly()}；调用方即使 catch 了
 * {@code EntityNotFoundException} 并跳过该行，Spring 提交时仍会因
 * {@code EntityTransaction.getRollbackOnly()==true} 抛出 {@code UnexpectedRollbackException}，
 * 整笔事务（例如账户冻结）被回滚。因此先用允许结果为空的原生加锁查询确认行仍存在，行不存在时由本类
 * 自己抛出 {@code EntityNotFoundException}（不经过 Hibernate 异常转换，不会标记只回滚）；行存在时已
 * 持有行锁，事务结束前行不会消失，再刷新实体为最新已提交状态。
 */
@Component
public class TradeTaskLock {

    @PersistenceContext
    private EntityManager entityManager;

    /**
     * 锁定交易行并把实体刷新为数据库里的最新状态，锁保持到当前事务结束；
     * 计划开仓、交易关闭、开启和账户冻结都用它在同一笔交易上形成先后关系。
     * 行在锁定时已不存在则抛出 {@link EntityNotFoundException}（不污染事务的只回滚标记）。
     */
    public void lock(TradeTask task) {
        List<?> rows = entityManager
                .createNativeQuery("select id from trade_tasks where id = :id for no key update")
                .setParameter("id", task.getId())
                .getResultList();
        if (rows.isEmpty()) {
            // 行已被并发删除：由本类自己抛出，不再经过 Hibernate 的异常转换（那一步会把事务标成只能回滚）
            throw new EntityNotFoundException("trade_task " + task.getId() + " 不存在或已被删除");
        }
        // 已持有行锁，行在本事务结束前不会消失：刷新为最新已提交状态
        entityManager.refresh(task);
    }
}
