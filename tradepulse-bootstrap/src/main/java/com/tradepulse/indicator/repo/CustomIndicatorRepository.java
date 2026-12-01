package com.tradepulse.indicator.repo;

import java.util.List;
import java.util.Optional;
import java.util.UUID;

import org.springframework.data.jpa.repository.JpaRepository;

import com.tradepulse.indicator.domain.CustomIndicator;

public interface CustomIndicatorRepository extends JpaRepository<CustomIndicator, Long> {

    List<CustomIndicator> findByUserIdOrderByUpdatedAtDesc(Long userId);

    Optional<CustomIndicator> findByUserIdAndPublicId(Long userId, UUID publicId);

    /** 平台内置指标按稳定键查询（幂等 seed 与只读守卫用）。 */
    Optional<CustomIndicator> findByBuiltinKey(String builtinKey);

    /** 平台内置指标按 publicId 查询（所有登录用户可读可算）。 */
    Optional<CustomIndicator> findByPublicIdAndPlatformTrue(UUID publicId);

    /** 指标列表：用户自定义在前（新→旧），平台内置在后。 */
    List<CustomIndicator> findByUserIdOrPlatformTrueOrderByPlatformAscUpdatedAtDesc(Long userId);
}
