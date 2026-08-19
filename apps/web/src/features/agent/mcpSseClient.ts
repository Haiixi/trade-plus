import { getAccessToken } from '../auth/session';
import { tryRefreshSession } from '../auth/api';

const API_BASE = import.meta.env.VITE_API_BASE_URL ?? '';

export type McpTool = {
  name: string;
  description?: string;
};

type JsonRpcRequest = {
  jsonrpc: '2.0';
  id?: number;
  method: string;
  params?: unknown;
};

type JsonRpcResponse = {
  jsonrpc: '2.0';
  id?: number | string;
  result?: unknown;
  error?: { code: number; message: string };
};

function apiUrl(path: string): string {
  if (path.startsWith('http')) return path;
  return `${API_BASE}${path.startsWith('/') ? path : `/${path}`}`;
}

async function authHeaders(extra?: HeadersInit): Promise<Headers> {
  const h = new Headers(extra);
  const token = getAccessToken();
  if (token) h.set('Authorization', `Bearer ${token}`);
  return h;
}

async function fetchWithAuth(url: string, init: RequestInit): Promise<Response> {
  let res = await fetch(url, {
    ...init,
    headers: await authHeaders(init.headers),
  });
  if (res.status === 401) {
    const refreshed = await tryRefreshSession();
    if (refreshed) {
      res = await fetch(url, {
        ...init,
        headers: await authHeaders(init.headers),
      });
    }
  }
  return res;
}

/** Browser MCP client over HTTP+SSE (GET /sse + POST /message). */
export class McpSseClient {
  private abort: AbortController | null = null;
  private messageUrl: string | null = null;
  private nextId = 1;
  private connectPromise: Promise<void> | null = null;

  async connect(): Promise<void> {
    if (this.messageUrl) return;
    if (this.connectPromise) return this.connectPromise;
    this.connectPromise = this.openSse();
    try {
      await this.connectPromise;
    } finally {
      this.connectPromise = null;
    }
  }

  async listTools(): Promise<McpTool[]> {
    await this.connect();
    const res = await this.rpc<{ tools: McpTool[] }>('tools/list');
    return res.tools ?? [];
  }

  async callTool(name: string, args: Record<string, unknown> = {}): Promise<unknown> {
    await this.connect();
    const result = await this.rpc<{
      content?: { type: string; text?: string }[];
      isError?: boolean;
    }>('tools/call', { name, arguments: args });
    if (result.isError) {
      const msg = result.content?.map((c) => c.text).filter(Boolean).join('\n') || '工具调用失败';
      throw new Error(msg);
    }
    const text = result.content?.find((c) => c.type === 'text')?.text;
    if (text == null) return result;
    try {
      return JSON.parse(text) as unknown;
    } catch {
      return text;
    }
  }

  close(): void {
    this.abort?.abort();
    this.abort = null;
    this.messageUrl = null;
  }

  private async openSse(): Promise<void> {
    this.abort?.abort();
    this.abort = new AbortController();
    const res = await fetchWithAuth(apiUrl('/sse'), {
      method: 'GET',
      headers: { Accept: 'text/event-stream' },
      signal: this.abort.signal,
    });
    if (!res.ok) {
      throw new Error(`MCP SSE 连接失败 HTTP ${res.status}`);
    }
    if (!res.body) {
      throw new Error('MCP SSE 无响应流');
    }

    const endpoint = await readEndpointEvent(res.body, this.abort.signal);
    this.messageUrl = endpoint.startsWith('http') ? endpoint : apiUrl(endpoint);

    await this.rpc('initialize', {
      protocolVersion: '2024-11-05',
      capabilities: {},
      clientInfo: { name: 'tradepulse-web', version: '0.1.0' },
    });
    await this.notify('notifications/initialized');
  }

  private async rpc<T = unknown>(method: string, params?: unknown): Promise<T> {
    const id = this.nextId++;
    const body: JsonRpcRequest = { jsonrpc: '2.0', id, method, params };
    const raw = await this.post(body);
    if (raw.error) {
      throw new Error(raw.error.message || `MCP error ${raw.error.code}`);
    }
    return raw.result as T;
  }

  private async notify(method: string, params?: unknown): Promise<void> {
    await this.post({ jsonrpc: '2.0', method, params });
  }

  private async post(body: JsonRpcRequest): Promise<JsonRpcResponse> {
    if (!this.messageUrl) {
      throw new Error('MCP 未连接');
    }
    const res = await fetchWithAuth(this.messageUrl, {
      method: 'POST',
      headers: {
        'Content-Type': 'application/json',
        Accept: 'application/json',
      },
      body: JSON.stringify(body),
    });
    if (res.status === 202 || res.status === 204) {
      return { jsonrpc: '2.0', id: body.id };
    }
    if (!res.ok) {
      throw new Error(`MCP message HTTP ${res.status}`);
    }
    const text = await res.text();
    if (!text) return { jsonrpc: '2.0', id: body.id };
    return JSON.parse(text) as JsonRpcResponse;
  }
}

async function readEndpointEvent(body: ReadableStream<Uint8Array>, signal: AbortSignal): Promise<string> {
  const reader = body.getReader();
  const decoder = new TextDecoder();
  let buffer = '';
  let eventName = 'message';
  let dataLines: string[] = [];

  const flush = (): string | null => {
    if (dataLines.length === 0) {
      eventName = 'message';
      return null;
    }
    const data = dataLines.join('\n');
    const name = eventName;
    eventName = 'message';
    dataLines = [];
    if (name === 'endpoint' && data.trim()) return data.trim();
    return null;
  };

  while (!signal.aborted) {
    const { done, value } = await reader.read();
    if (done) break;
    buffer += decoder.decode(value, { stream: true });
    let idx: number;
    while ((idx = buffer.indexOf('\n')) >= 0) {
      let line = buffer.slice(0, idx);
      buffer = buffer.slice(idx + 1);
      if (line.endsWith('\r')) line = line.slice(0, -1);
      if (line === '') {
        const endpoint = flush();
        if (endpoint) {
          // Keep SSE alive (server may tear down session if GET closes).
          void pumpSse(reader, signal);
          return endpoint;
        }
        continue;
      }
      if (line.startsWith(':')) continue;
      if (line.startsWith('event:')) {
        eventName = line.slice(6).trim();
      } else if (line.startsWith('data:')) {
        dataLines.push(line.slice(5).trimStart());
      }
    }
  }
  throw new Error('MCP SSE 未收到 endpoint 事件');
}

async function pumpSse(
  reader: ReadableStreamDefaultReader<Uint8Array>,
  signal: AbortSignal,
): Promise<void> {
  try {
    while (!signal.aborted) {
      const { done } = await reader.read();
      if (done) break;
    }
  } catch {
    // abort / network close
  }
}
