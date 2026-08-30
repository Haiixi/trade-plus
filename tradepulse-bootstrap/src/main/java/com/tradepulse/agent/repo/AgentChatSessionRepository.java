package com.tradepulse.agent.repo;

import java.util.List;
import java.util.Optional;
import java.util.UUID;

import org.springframework.data.jpa.repository.JpaRepository;

import com.tradepulse.agent.domain.AgentChatSession;

public interface AgentChatSessionRepository extends JpaRepository<AgentChatSession, Long> {

    List<AgentChatSession> findByUserIdOrderByUpdatedAtDesc(Long userId);

    Optional<AgentChatSession> findByPublicIdAndUserId(UUID publicId, Long userId);
}
