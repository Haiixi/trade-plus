import { apiFetch } from '../../shared/http';

export type ChatCompletion = {
  id: string;
  object: string;
  choices: { index: number; message: { role: string; content: string } }[];
  sessionPublicId?: string | null;
};

export type AgentSettings = {
  enabled: boolean;
  baseUrl: string;
  model: string;
  path: string;
  apiKeySet: boolean;
};

export type PromptPreset = {
  id: string;
  label: string;
  prompt: string;
};

export type UpdateAgentSettingsBody = {
  enabled: boolean;
  baseUrl: string;
  apiKey?: string;
  model: string;
  path: string;
};

export type AgentSession = {
  publicId: string;
  title: string;
  createdAt: string;
  updatedAt: string;
};

export type AgentMessage = {
  publicId: string;
  role: 'user' | 'assistant' | string;
  content: string;
  createdAt: string;
};

export async function chatCompletions(
  content: string,
  sessionPublicId?: string | null,
): Promise<{ content: string; sessionPublicId: string | null }> {
  const body: Record<string, unknown> = {
    model: 'tradepulse-tools',
    messages: [{ role: 'user', content }],
  };
  if (sessionPublicId) {
    body.sessionPublicId = sessionPublicId;
  }
  const res = await apiFetch<ChatCompletion>('/api/v1/agent/chat/completions', {
    method: 'POST',
    body: JSON.stringify(body),
    // Multi-round tool loop can take several minutes; default fetch has no timeout,
    // but proxies / AbortController consumers need an explicit long budget.
    signal: AbortSignal.timeout(10 * 60 * 1000),
  });
  return {
    content: res.choices[0]?.message?.content ?? '',
    sessionPublicId: res.sessionPublicId ?? null,
  };
}

export async function listSessions(): Promise<AgentSession[]> {
  const res = await apiFetch<{ items: AgentSession[] }>('/api/v1/agent/sessions');
  return res.items;
}

export async function createSession(title?: string): Promise<AgentSession> {
  return apiFetch('/api/v1/agent/sessions', {
    method: 'POST',
    body: JSON.stringify(title ? { title } : {}),
  });
}

export async function deleteSession(publicId: string): Promise<void> {
  await apiFetch(`/api/v1/agent/sessions/${publicId}`, { method: 'DELETE' });
}

export async function listMessages(sessionPublicId: string): Promise<AgentMessage[]> {
  const res = await apiFetch<{ items: AgentMessage[] }>(
    `/api/v1/agent/sessions/${sessionPublicId}/messages`,
  );
  return res.items;
}

export async function appendMessage(
  sessionPublicId: string,
  role: 'user' | 'assistant',
  content: string,
): Promise<AgentMessage> {
  return apiFetch(`/api/v1/agent/sessions/${sessionPublicId}/messages`, {
    method: 'POST',
    body: JSON.stringify({ role, content }),
  });
}

export async function getSettings(): Promise<AgentSettings> {
  return apiFetch('/api/v1/agent/settings');
}

export async function putSettings(body: UpdateAgentSettingsBody): Promise<AgentSettings> {
  const payload: UpdateAgentSettingsBody = {
    enabled: body.enabled,
    baseUrl: body.baseUrl,
    model: body.model,
    path: body.path,
  };
  if (body.apiKey) {
    payload.apiKey = body.apiKey;
  }
  return apiFetch('/api/v1/agent/settings', {
    method: 'PUT',
    body: JSON.stringify(payload),
  });
}

export async function listPresets(): Promise<PromptPreset[]> {
  const res = await apiFetch<{ items: PromptPreset[] }>('/api/v1/agent/prompt-presets');
  return res.items;
}
