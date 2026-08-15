import { apiFetch } from '../../shared/http';

export type ChatCompletion = {
  id: string;
  object: string;
  choices: { index: number; message: { role: string; content: string } }[];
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
