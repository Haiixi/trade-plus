package com.tradepulse.marketdata.repo;

import java.util.List;
import java.util.Optional;

import org.springframework.data.jpa.repository.JpaRepository;

import com.tradepulse.marketdata.domain.InstrumentCategory;

public interface InstrumentCategoryRepository extends JpaRepository<InstrumentCategory, Long> {

    List<InstrumentCategory> findByCategoryIdOrderByCreatedAtAsc(String categoryId);

    List<InstrumentCategory> findByInstrumentId(String instrumentId);

    Optional<InstrumentCategory> findByCategoryIdAndInstrumentId(
            String categoryId, String instrumentId);

    boolean existsByCategoryIdAndInstrumentId(String categoryId, String instrumentId);

    void deleteByCategoryIdAndInstrumentId(String categoryId, String instrumentId);

    void deleteByCategoryId(String categoryId);

    long countByCategoryId(String categoryId);
}
