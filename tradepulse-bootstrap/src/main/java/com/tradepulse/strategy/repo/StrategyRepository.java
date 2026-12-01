package com.tradepulse.strategy.repo;

import java.util.List;
import java.util.Optional;
import java.util.UUID;

import org.springframework.data.jpa.repository.JpaRepository;

import com.tradepulse.strategy.domain.Strategy;

public interface StrategyRepository extends JpaRepository<Strategy, Long> {

    Optional<Strategy> findByPublicId(UUID publicId);

    Optional<Strategy> findByPublicIdAndUserId(UUID publicId, Long userId);

    List<Strategy> findByUserIdOrderByUpdatedAtDesc(Long userId);

    /** 平台内置策略按稳定键查询（幂等 seed 与只读守卫用）。 */
    Optional<Strategy> findByBuiltinKey(String builtinKey);

    /** 平台内置策略按 publicId 查询（所有登录用户可读、可挂图表）。 */
    Optional<Strategy> findByPublicIdAndPlatformTrue(UUID publicId);

    /** 策略列表：用户策略在前（新→旧），平台内置策略在后。 */
    List<Strategy> findByUserIdOrPlatformTrueOrderByPlatformAscUpdatedAtDesc(Long userId);
}
