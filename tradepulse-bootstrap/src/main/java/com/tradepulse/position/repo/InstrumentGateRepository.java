package com.tradepulse.position.repo;

import org.springframework.data.jpa.repository.JpaRepository;

import com.tradepulse.position.domain.InstrumentGate;

public interface InstrumentGateRepository extends JpaRepository<InstrumentGate, String> {
}
