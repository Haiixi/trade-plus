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

type Pending = {
  resolve: (value: JsonRpcResponse) => void;
  reject: (reason?: unknown) => void;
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
  private pending = new Map<number, Pending>();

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
    if (!result) {
      throw new Error('MCP 工具无返回');
    }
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
    for (const [, p] of this.pending) {
      p.reject(new Error('MCP 已断开'));
    }
    this.pending.clear();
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

    const endpoint = await readUntilEndpoint(res.body, this.abort.signal, (msg) => {
      this.onSseMessage(msg);
    });
    this.messageUrl = endpoint.startsWith('http') ? endpoint : apiUrl(endpoint);

    await this.rpc('initialize', {
      protocolVersion: '2024-11-05',
      capabilities: {},
      clientInfo: { name: 'tradepulse-web', version: '0.1.0' },
    });
    await this.notify('notifications/initialized');
  }

  private onSseMessage(data: string): void {
    let parsed: JsonRpcResponse;
    try {
      parsed = JSON.parse(data) as JsonRpcResponse;
    } catch {
      return;
    }
    if (parsed.id == null) return;
    const id = typeof parsed.id === 'number' ? parsed.id : Number(parsed.id);
    const pending = this.pending.get(id);
    if (!pending) return;
    this.pending.delete(id);
    pending.resolve(parsed);
  }

  private async rpc<T = unknown>(method: string, params?: unknown): Promise<T> {
    const id = this.nextId++;
    const body: JsonRpcRequest = { jsonrpc: '2.0', id, method, params };
    const response = await this.postAndWait(body);
    if (response.error) {
      throw new Error(response.error.message || `MCP error ${response.error.code}`);
    }
    return response.result as T;
  }

  private async notify(method: string, params?: unknown): Promise<void> {
    await this.postFireAndForget({ jsonrpc: '2.0', method, params });
  }

  private postAndWait(body: JsonRpcRequest): Promise<JsonRpcResponse> {
    if (body.id == null) {
      return Promise.reject(new Error('RPC 缺少 id'));
    }
    const id = body.id;
    return new Promise<JsonRpcResponse>((resolve, reject) => {
      const timer = window.setTimeout(() => {
        if (this.pending.has(id)) {
          this.pending.delete(id);
          reject(new Error(`MCP RPC 超时: ${body.method}`));
        }
      }, 30_000);
      this.pending.set(id, {
        resolve: (value) => {
          window.clearTimeout(timer);
          resolve(value);
        },
        reject: (reason) => {
          window.clearTimeout(timer);
          reject(reason);
        },
      });
      void this.postFireAndForget(body).catch((err) => {
        if (this.pending.has(id)) {
          this.pending.delete(id);
          window.clearTimeout(timer);
          reject(err);
        }
      });
    });
  }

  private async postFireAndForget(body: JsonRpcRequest): Promise<void> {
    if (!this.messageUrl) {
      throw new Error('MCP 未连接');
    }
    const res = await fetchWithAuth(this.messageUrl, {
      method: 'POST',
      headers: {
        'Content-Type': 'application/json',
        Accept: 'application/json, text/event-stream',
      },
      body: JSON.stringify(body),
    });
    if (res.status === 202 || res.status === 204) {
      return;
    }
    if (!res.ok) {
      throw new Error(`MCP message HTTP ${res.status}`);
    }
    const text = await res.text();
    if (!text || body.id == null) return;
    // Inline JSON-RPC response (non-202 transports).
    try {
      const parsed = JSON.parse(text) as JsonRpcResponse;
      const id = typeof parsed.id === 'number' ? parsed.id : Number(parsed.id);
      const pending = this.pending.get(id);
      if (pending) {
        this.pending.delete(id);
        pending.resolve(parsed);
      }
    } catch {
      // ignore; wait for SSE
    }
  }
}

/**
 * Read SSE until endpoint event, then keep pumping message events via onMessage.
 */
async function readUntilEndpoint(
  body: ReadableStream<Uint8Array>,
  signal: AbortSignal,
  onMessage: (data: string) => void,
): Promise<string> {
  const reader = body.getReader();
  const decoder = new TextDecoder();
  let buffer = '';
  let eventName = 'message';
  let dataLines: string[] = [];
  let endpoint: string | null = null;

  const flush = (): void => {
    if (dataLines.length === 0) {
      eventName = 'message';
      return;
    }
    const data = dataLines.join('\n');
    const name = eventName;
    eventName = 'message';
    dataLines = [];
    if (name === 'endpoint' && data.trim()) {
      endpoint = data.trim();
      return;
    }
    if (name === 'message' || name === '') {
      onMessage(data);
    }
  };

  const pump = async (): Promise<void> => {
    try {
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
            flush();
            continue;
          }
          if (line.startsWith(':')) continue;
          if (line.startsWith('event:')) {
            eventName = line.slice(6).trim();
          } else if (line.startsWith('data:')) {
            dataLines.push(line.slice(5).trimStart());
          }
        }
        if (endpoint) {
          // Continue pumping in background for RPC replies.
          void continuePump(reader, decoder, buffer, eventName, dataLines, signal, onMessage);
          return;
        }
      }
    } catch {
      // abort / network
    }
  };

  await pump();
  if (!endpoint) {
    throw new Error('MCP SSE 未收到 endpoint 事件');
  }
  return endpoint;
}

async function continuePump(
  reader: ReadableStreamDefaultReader<Uint8Array>,
  decoder: TextDecoder,
  initialBuffer: string,
  initialEvent: string,
  initialDataLines: string[],
  signal: AbortSignal,
  onMessage: (data: string) => void,
): Promise<void> {
  let buffer = initialBuffer;
  let eventName = initialEvent;
  let dataLines = initialDataLines;

  const flush = (): void => {
    if (dataLines.length === 0) {
      eventName = 'message';
      return;
    }
    const data = dataLines.join('\n');
    const name = eventName;
    eventName = 'message';
    dataLines = [];
    if (name === 'message' || name === '') {
      onMessage(data);
    }
  };

  try {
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
          flush();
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
  } catch {
    // abort / network close
  }
}
