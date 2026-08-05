package com.tradepulse.watchlist.repo;

import java.util.List;
import java.util.Optional;

import org.springframework.data.jpa.repository.JpaRepository;

import com.tradepulse.watchlist.domain.WatchlistGroup;

public interface WatchlistGroupRepository extends JpaRepository<WatchlistGroup, Long> {

    List<WatchlistGroup> findByUserIdOrderBySortOrderAscNameAsc(Long userId);

    Optional<WatchlistGroup> findByUserIdAndName(Long userId, String name);

    Optional<WatchlistGroup> findByIdAndUserId(Long id, Long userId);

    boolean existsByUserIdAndName(Long userId, String name);
}
