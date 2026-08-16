package com.tradepulse.agent.repo;

import org.springframework.data.jpa.repository.JpaRepository;

import com.tradepulse.agent.domain.UserAgentSettings;

public interface UserAgentSettingsRepository extends JpaRepository<UserAgentSettings, Long> {}
