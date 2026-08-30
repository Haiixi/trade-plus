package com.tradepulse.agent.repo;

import java.util.List;

import org.springframework.data.jpa.repository.JpaRepository;

import com.tradepulse.agent.domain.AgentChatMessage;

public interface AgentChatMessageRepository extends JpaRepository<AgentChatMessage, Long> {

    List<AgentChatMessage> findBySessionIdOrderByCreatedAtAsc(Long sessionId);

    void deleteBySessionId(Long sessionId);
}
