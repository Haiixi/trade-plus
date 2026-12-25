package com.tradepulse.chart.repo;

import java.util.List;
import java.util.Optional;
import java.util.UUID;

import org.springframework.data.jpa.repository.JpaRepository;

import com.tradepulse.chart.domain.ChartArtifact;

public interface ChartArtifactRepository extends JpaRepository<ChartArtifact, Long> {

    List<ChartArtifact> findByUserIdOrderByCreatedAtDesc(Long userId);

    Optional<ChartArtifact> findByUserIdAndPublicId(Long userId, UUID publicId);

    /** 编译缓存键：同属主 + 同类别 + 同语言 + 同源码摘要 → 复用既有产物。 */
    Optional<ChartArtifact> findByUserIdAndKindAndLanguageAndSourceDigest(
            Long userId, String kind, String language, String sourceDigest);

    /** 平台内置产物按稳定键查询（幂等 seed 与只读守卫用）。 */
    Optional<ChartArtifact> findByBuiltinKey(String builtinKey);

    /** 平台内置产物按 publicId 查询（所有登录用户可挂载）。 */
    Optional<ChartArtifact> findByPublicIdAndPlatformTrue(UUID publicId);

    /** 产物列表：用户私有产物在前（新→旧），平台内置产物在后。 */
    List<ChartArtifact> findByUserIdOrPlatformTrueOrderByPlatformAscCreatedAtDesc(Long userId);
}
