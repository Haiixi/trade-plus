package com.tradepulse.trade.service;

import org.springframework.stereotype.Component;

import com.tradepulse.paper.domain.Account;

import jakarta.persistence.EntityManager;
import jakarta.persistence.PersistenceContext;

/**
 * F-10：账户成员协调锁（PostgreSQL 事务级咨询锁）。
 *
 * <p>冻结与开启 / 恢复按账户串行：同一账户上的冻结清单查询、开启与恢复以同一把咨询锁互斥，
 * 锁保持到当前事务结束。它只与同键的咨询锁互斥、不改变任何行锁顺序，因此不会与撮合引擎
 * 「先 orders 后 accounts」的行锁顺序形成反向等待（冻结若先锁 accounts 行再撤单会与之冲突）。
 * 咨询锁永远是事务里的第一把锁，行锁顺序仍保持「交易行优先」。
 */
@Component
public class AccountMembershipLock {

    /** 该键空间仅用于账户成员协调：key = 固定命名空间 + accountId（64 位有符号整数，正值）。 */
    private static final long KEY_NAMESPACE = 0x5450_4D45_4D42_0000L;

    @PersistenceContext
    private EntityManager entityManager;

    /** 取得该账户的事务级咨询锁；事务提交或回滚时自动释放。 */
    public void lock(Long accountId) {
        entityManager
                .createNativeQuery("select pg_advisory_xact_lock(:key)")
                .setParameter("key", KEY_NAMESPACE + accountId)
                .getResultList();
    }

    /** 取锁后把账户实体刷新为数据库里的最新已提交状态（避免读到持久化上下文里的旧副本）。 */
    public void refresh(Account account) {
        entityManager.refresh(account);
    }
}
