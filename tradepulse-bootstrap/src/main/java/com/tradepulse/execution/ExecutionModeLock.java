package com.tradepulse.execution;

import org.springframework.stereotype.Component;

import jakarta.persistence.EntityManager;
import jakarta.persistence.PersistenceContext;

/**
 * F-29：执行模式解析链的账户级事务咨询锁。
 *
 * <p>写者（{@code ExecutionModeService.upsert}、{@code ExecutionModeGuard.forceManualFor*}）
 * 在每个事务最前面取得排他锁；真实执行许可的签发/消费在取得 {@code trade_tasks FOR SHARE}
 * 之后、锁定意图/其它门禁行之前取得共享锁。写者与读者共用同一账户键空间，保证执行模式
 * 解析链（exact 与全部实际参与的回退层）与许可签发/消费基于同一份已提交事实。
 *
 * <p>锁序与既有队列保持一致：{@code trade_tasks -> 本咨询锁 -> 意图/其余门禁行}，写者若由
 * 交易停用/开启链路调用也先持有交易行锁再取本锁，不会形成反向等待。
 */
@Component
public class ExecutionModeLock {

    /** 独立命名空间：key = 固定命名空间 + accountId（64 位正数）。 */
    private static final long KEY_NAMESPACE = 0x5450_4558_4D4F_0000L;

    @PersistenceContext
    private EntityManager entityManager;

    /** 写者排他锁（事务提交/回滚自动释放）。 */
    public void lockExclusive(Long accountId) {
        if (accountId == null) {
            return;
        }
        entityManager
                .createNativeQuery("select pg_advisory_xact_lock(:key)")
                .setParameter("key", KEY_NAMESPACE + accountId)
                .getResultList();
    }

    /** 读者共享锁（与写者排他锁互斥，多个读者可同时持有）。 */
    public void lockShared(Long accountId) {
        if (accountId == null) {
            return;
        }
        entityManager
                .createNativeQuery("select pg_advisory_xact_lock_shared(:key)")
                .setParameter("key", KEY_NAMESPACE + accountId)
                .getResultList();
    }
}
