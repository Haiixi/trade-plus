package com.tradepulse.paper.repo;

import java.util.Collection;

import org.springframework.data.jpa.repository.JpaRepository;
import org.springframework.data.jpa.repository.Modifying;
import org.springframework.data.jpa.repository.Query;
import org.springframework.data.repository.query.Param;

import com.tradepulse.paper.domain.Fill;

public interface FillRepository extends JpaRepository<Fill, Long> {

    @Modifying(clearAutomatically = true)
    @Query("delete from Fill f where f.orderId in :orderIds")
    void deleteByOrderIdIn(@Param("orderIds") Collection<Long> orderIds);
}
