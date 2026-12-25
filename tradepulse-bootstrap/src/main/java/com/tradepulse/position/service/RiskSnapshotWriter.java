package com.tradepulse.position.service;

import org.springframework.stereotype.Component;
import org.springframework.transaction.annotation.Propagation;
import org.springframework.transaction.annotation.Transactional;

import com.tradepulse.position.domain.RiskSnapshot;
import com.tradepulse.position.repo.RiskSnapshotRepository;

import lombok.RequiredArgsConstructor;

/**
 * 风控快照落库：独立事务（REQUIRES_NEW）写入。
 *
 * <p>直接下单在 {@code @Transactional} 事务里评估并被拒时，外层事务会回滚；
 * 快照必须用独立事务先行提交，「allowed=false 的拒绝留痕」才能在 422 之后仍然落库（设计 §6）。
 */
@Component
@RequiredArgsConstructor
public class RiskSnapshotWriter {

    private final RiskSnapshotRepository snapshotRepository;

    @Transactional(propagation = Propagation.REQUIRES_NEW)
    public RiskSnapshot write(RiskSnapshot snapshot) {
        return snapshotRepository.save(snapshot);
    }
}
