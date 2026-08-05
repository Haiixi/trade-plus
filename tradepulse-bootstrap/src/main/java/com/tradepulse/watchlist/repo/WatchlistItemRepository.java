package com.tradepulse.watchlist.repo;

import java.util.List;
import java.util.Optional;

import org.springframework.data.jpa.repository.JpaRepository;

import com.tradepulse.watchlist.domain.WatchlistItem;

public interface WatchlistItemRepository extends JpaRepository<WatchlistItem, Long> {

    List<WatchlistItem> findByGroupIdOrderByAddedAtDesc(Long groupId);

    Optional<WatchlistItem> findByGroupIdAndInstrumentId(Long groupId, String instrumentId);

    boolean existsByGroupIdAndInstrumentId(Long groupId, String instrumentId);

    void deleteByGroupIdAndInstrumentId(Long groupId, String instrumentId);

    long countByGroupId(Long groupId);
}
