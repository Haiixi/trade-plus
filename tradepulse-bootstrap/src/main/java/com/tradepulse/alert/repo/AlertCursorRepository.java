package com.tradepulse.alert.repo;

import org.springframework.data.jpa.repository.JpaRepository;

import com.tradepulse.alert.domain.AlertCursor;

public interface AlertCursorRepository extends JpaRepository<AlertCursor, String> {
}
