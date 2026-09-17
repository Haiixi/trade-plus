package com.tradepulse.marketdata.repo;

import java.util.List;
import java.util.Optional;

import org.springframework.data.domain.Page;
import org.springframework.data.domain.Pageable;
import org.springframework.data.jpa.repository.JpaRepository;
import org.springframework.data.jpa.repository.Query;
import org.springframework.data.repository.query.Param;

import com.tradepulse.marketdata.domain.AssetClass;
import com.tradepulse.marketdata.domain.Instrument;

public interface InstrumentRepository extends JpaRepository<Instrument, Long> {

    Optional<Instrument> findByInstrumentId(String instrumentId);

    boolean existsByInstrumentId(String instrumentId);

    List<Instrument> findByAssetClassOrderBySymbolAsc(AssetClass assetClass);

    List<Instrument> findByAssetClassAndStatusOrderBySymbolAsc(AssetClass assetClass, String status);

    List<Instrument> findByStatusOrderBySymbolAsc(String status);

    List<Instrument> findByInstrumentIdInOrderBySymbolAsc(List<String> instrumentIds);

    @Query(
            """
            SELECT i FROM Instrument i
            WHERE i.assetClass = :assetClass
              AND i.status <> 'DELISTED'
              AND (
                :q IS NULL OR :q = ''
                OR LOWER(i.symbol) LIKE LOWER(CONCAT('%', CAST(:q AS string), '%'))
                OR LOWER(i.name) LIKE LOWER(CONCAT('%', CAST(:q AS string), '%'))
                OR LOWER(i.instrumentId) LIKE LOWER(CONCAT('%', CAST(:q AS string), '%'))
              )
              AND (
                :categoryId IS NULL OR :categoryId = ''
                OR EXISTS (
                  SELECT 1 FROM InstrumentCategory ic
                  WHERE ic.instrumentId = i.instrumentId
                    AND ic.categoryId = :categoryId
                )
              )
            ORDER BY i.symbol ASC
            """)
    Page<Instrument> search(
            @Param("assetClass") AssetClass assetClass,
            @Param("q") String q,
            @Param("categoryId") String categoryId,
            Pageable pageable);
}
