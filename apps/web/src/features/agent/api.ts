import { apiFetch, apiFetchResponse, ApiError } from '../../shared/http';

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

export type ChatStreamHandlers = {
  onSession?: (sessionPublicId: string) => void;
  onProcess?: (text: string) => void;
  onAnswerDelta?: (delta: string) => void;
  onDone?: (payload: { id: string; sessionPublicId: string; content: string }) => void;
};

export async function chatCompletionsStream(
  content: string,
  sessionPublicId: string | null | undefined,
  handlers: ChatStreamHandlers,
  signal?: AbortSignal,
): Promise<{ content: string; sessionPublicId: string | null }> {
  const body: Record<string, unknown> = {
    model: 'tradepulse-tools',
    messages: [{ role: 'user', content }],
  };
  if (sessionPublicId) {
    body.sessionPublicId = sessionPublicId;
  }

  const res = await apiFetchResponse('/api/v1/agent/chat/completions/stream', {
    method: 'POST',
    body: JSON.stringify(body),
    headers: { Accept: 'text/event-stream' },
    signal: signal ?? AbortSignal.timeout(10 * 60 * 1000),
  });

  if (!res.body) {
    throw new ApiError(502, 'UPSTREAM_ERROR', '空的流式响应');
  }

  const reader = res.body.getReader();
  const decoder = new TextDecoder();
  let buffer = '';
  let finalContent = '';
  let finalSession: string | null = sessionPublicId ?? null;
  let eventName = '';

  const dispatch = (name: string, dataRaw: string) => {
    if (!dataRaw) return;
    let data: Record<string, unknown>;
    try {
      data = JSON.parse(dataRaw) as Record<string, unknown>;
    } catch {
      return;
    }
    if (name === 'session' && typeof data.sessionPublicId === 'string') {
      finalSession = data.sessionPublicId;
      handlers.onSession?.(data.sessionPublicId);
    } else if (name === 'process' && typeof data.text === 'string') {
      handlers.onProcess?.(data.text);
    } else if (name === 'answer_delta' && typeof data.delta === 'string') {
      handlers.onAnswerDelta?.(data.delta);
    } else if (name === 'done') {
      finalContent = typeof data.content === 'string' ? data.content : '';
      if (typeof data.sessionPublicId === 'string' && data.sessionPublicId) {
        finalSession = data.sessionPublicId;
      }
      handlers.onDone?.({
        id: typeof data.id === 'string' ? data.id : '',
        sessionPublicId: finalSession ?? '',
        content: finalContent,
      });
    } else if (name === 'error') {
      const msg = typeof data.message === 'string' ? data.message : 'Agent 流式失败';
      throw new ApiError(502, 'UPSTREAM_ERROR', msg);
    }
  };

  while (true) {
    const { done, value } = await reader.read();
    if (done) break;
    buffer += decoder.decode(value, { stream: true });
    const parts = buffer.split(/\r?\n/);
    buffer = parts.pop() ?? '';
    for (const line of parts) {
      if (line.startsWith('event:')) {
        eventName = line.slice(6).trim();
      } else if (line.startsWith('data:')) {
        dispatch(eventName || 'message', line.slice(5).trim());
        eventName = '';
      } else if (line.trim() === '') {
        eventName = '';
      }
    }
  }

  return { content: finalContent, sessionPublicId: finalSession };
}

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
