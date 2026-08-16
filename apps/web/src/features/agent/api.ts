import { apiFetch } from '../../shared/http';

export type ChatCompletion = {
  id: string;
  object: string;
  choices: { index: number; message: { role: string; content: string } }[];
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

export async function chatCompletions(content: string): Promise<string> {
  const res = await apiFetch<ChatCompletion>('/api/v1/agent/chat/completions', {
    method: 'POST',
    body: JSON.stringify({
      model: 'tradepulse-tools',
      messages: [{ role: 'user', content }],
    }),
  });
  return res.choices[0]?.message?.content ?? '';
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
