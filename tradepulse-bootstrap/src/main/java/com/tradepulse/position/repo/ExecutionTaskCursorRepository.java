package com.tradepulse.position.repo;

import org.springframework.data.jpa.repository.JpaRepository;

import com.tradepulse.position.domain.ExecutionTaskCursor;

public interface ExecutionTaskCursorRepository extends JpaRepository<ExecutionTaskCursor, String> {
}
