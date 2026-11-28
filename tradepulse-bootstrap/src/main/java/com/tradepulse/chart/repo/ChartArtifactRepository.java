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
}
