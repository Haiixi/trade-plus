package com.tradepulse.paper.repo;

import org.springframework.data.jpa.repository.JpaRepository;

import com.tradepulse.paper.domain.Fill;

public interface FillRepository extends JpaRepository<Fill, Long> {}
