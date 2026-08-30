import { useEffect, useRef, useState, type FormEvent } from 'react';
import { Link } from 'react-router-dom';
import { ApiError } from '../../../shared/http';
import { AppShell } from '../../shell/AppShell';
import { chatCompletions, getSettings, listPresets, type AgentSettings, type PromptPreset } from '../api';
import { splitAssistantContent } from '../assistantContent';
import { McpSseClient } from '../mcpSseClient';
import {
  formatMcpToolResult,
  MCP_HELP,
  parseAccountPublicId,
  parseAssetClass,
  routeMcpTool,
} from '../mcpRoute';

type ChatRole = 'user' | 'assistant';

type ChatMessage = {
  id: string;
  role: ChatRole;
  content: string;
};

export function AgentPage() {
  const [agentPrompt, setAgentPrompt] = useState('列出我的策略');
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [agentMsg, setAgentMsg] = useState<string | null>(null);
  const [agentPending, setAgentPending] = useState(false);
  const [presets, setPresets] = useState<PromptPreset[]>([]);
  const [settings, setSettings] = useState<AgentSettings | null>(null);
  const [mcpStatus, setMcpStatus] = useState<'idle' | 'connecting' | 'ready' | 'error'>('idle');
  const [mcpError, setMcpError] = useState<string | null>(null);
  const mcpRef = useRef<McpSseClient | null>(null);
  const streamRef = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    void listPresets()
      .then(setPresets)
      .catch(() => setPresets([]));
    void getSettings()
      .then(setSettings)
      .catch(() => setSettings(null));

    const client = new McpSseClient();
    mcpRef.current = client;
    setMcpStatus('connecting');
    void client
      .connect()
      .then(() => {
        setMcpStatus('ready');
        setMcpError(null);
      })
      .catch((err) => {
        setMcpStatus('error');
        setMcpError(err instanceof Error ? err.message : 'MCP SSE 连接失败');
      });

    return () => {
      client.close();
      mcpRef.current = null;
    };
  }, []);

  useEffect(() => {
    streamRef.current?.scrollTo({ top: streamRef.current.scrollHeight, behavior: 'smooth' });
  }, [messages, agentPending]);

  async function sendViaMcp(prompt: string): Promise<string> {
    const client = mcpRef.current;
    if (!client) throw new Error('MCP 未初始化');
    if (mcpStatus !== 'ready') {
      setMcpStatus('connecting');
      await client.connect();
      setMcpStatus('ready');
    }
    const tool = routeMcpTool(prompt);
    if (!tool) return MCP_HELP;
    const args: Record<string, unknown> = {};
    if (tool === 'list_orders') {
      const accountPublicId = parseAccountPublicId(prompt);
      if (!accountPublicId) {
        return '查询订单需指定 accountPublicId=…（UUID）。也可先查「账户」拿到 publicId。';
      }
      args.accountPublicId = accountPublicId;
    }
    if (tool === 'list_categories' || tool === 'list_instruments') {
      const assetClass = parseAssetClass(prompt);
      if (assetClass) args.assetClass = assetClass;
      else if (tool === 'list_categories') args.assetClass = 'CN_STOCK';
    }
    const data = await client.callTool(tool, args);
    const body = formatMcpToolResult(tool, data);
    return `${body}\n\n<!--tp-process\n完成 ${tool}\n-->`;
  }

  async function sendPrompt(raw: string) {
    setAgentMsg(null);
    const prompt = raw.trim();
    if (!prompt) {
      setAgentMsg('请输入指令');
      return;
    }
    const userMsg: ChatMessage = { id: crypto.randomUUID(), role: 'user', content: prompt };
    setMessages((prev) => [...prev, userMsg]);
    setAgentPending(true);
    try {
      const llmReady = Boolean(settings?.enabled && settings.apiKeySet);
      const reply = llmReady ? await chatCompletions(prompt) : await sendViaMcp(prompt);
      setMessages((prev) => [
        ...prev,
        { id: crypto.randomUUID(), role: 'assistant', content: reply },
      ]);
    } catch (err) {
      if (err instanceof ApiError) setAgentMsg(`${err.code}: ${err.message}`);
      else if (err instanceof Error) setAgentMsg(err.message);
      else setAgentMsg('Agent 请求失败');
      if (mcpStatus !== 'ready') {
        setMcpStatus('error');
      }
    } finally {
      setAgentPending(false);
    }
  }

  async function onAgentChat(e: FormEvent) {
    e.preventDefault();
    await sendPrompt(agentPrompt);
  }

  function onPresetClick(preset: PromptPreset) {
    setAgentPrompt(preset.prompt);
    if (agentPrompt === preset.prompt) {
      void sendPrompt(preset.prompt);
    }
  }

  const llmReady = Boolean(settings?.enabled && settings.apiKeySet);

  return (
    <AppShell activeNav="agent" marketId="cn-stock">
      <div className="page">
        <header className="page-header">
          <div>
            <div className="eyebrow">研究</div>
            <h1 className="page-title">AI 工作台</h1>
            <p className="page-subtitle">
              左右对话；工具与思考过程默认折叠，可点开查看详情。写操作仅 PAPER，禁密钥。
            </p>
          </div>
        </header>

        <section className="placeholder-panel agent-chat-shell">
          <p className="small" style={{ margin: '0 0 8px' }}>
            MCP SSE：
            {mcpStatus === 'ready'
              ? '已连接'
              : mcpStatus === 'connecting'
                ? '连接中…'
                : mcpStatus === 'error'
                  ? `失败${mcpError ? `（${mcpError}）` : ''}`
                  : '未连接'}
            {' · '}
            {llmReady ? '已启用账号 LLM。' : '未配置 LLM，列表指令走 MCP。'}{' '}
            <Link to="/account#agent-llm">去账户配置 LLM</Link>
          </p>

          {presets.length > 0 ? (
            <div className="toolbar-group" style={{ marginBottom: 8 }}>
              {presets.map((preset) => (
                <button
                  key={preset.id}
                  className={`btn btn-sm${agentPrompt === preset.prompt ? ' is-active' : ''}`}
                  type="button"
                  disabled={agentPending}
                  onClick={() => onPresetClick(preset)}
                >
                  {preset.label}
                </button>
              ))}
            </div>
          ) : null}

          <div className="chat-panel agent-chat-panel">
            <div className="chat-stream" ref={streamRef}>
              {messages.length === 0 ? (
                <p className="small muted" style={{ margin: 0 }}>
                  发送指令开始对话。助手在左，你在右。
                </p>
              ) : null}
              {messages.map((m) => (
                <ChatBubble key={m.id} message={m} />
              ))}
              {agentPending ? (
                <div className="message assistant">
                  <div className="message-meta">助手</div>
                  <div className="message-bubble">
                    <span className="small muted">思考与调用工具中…</span>
                  </div>
                </div>
              ) : null}
            </div>

            <form className="chat-compose" onSubmit={onAgentChat}>
              {agentMsg ? <p className="small" style={{ margin: '0 0 8px' }}>{agentMsg}</p> : null}
              <div className="compose-row">
                <textarea
                  className="input"
                  id="agent-prompt"
                  rows={3}
                  value={agentPrompt}
                  onChange={(e) => setAgentPrompt(e.target.value)}
                  placeholder="输入指令…"
                  disabled={agentPending}
                />
                <button className="btn btn-primary" type="submit" disabled={agentPending}>
                  {agentPending ? '…' : '发送'}
                </button>
              </div>
            </form>
          </div>
        </section>
      </div>
    </AppShell>
  );
}

function ChatBubble({ message }: { message: ChatMessage }) {
  if (message.role === 'user') {
    return (
      <div className="message user">
        <div className="message-meta">你</div>
        <div className="message-bubble">{message.content}</div>
      </div>
    );
  }

  const parts = splitAssistantContent(message.content);
  return (
    <div className="message assistant">
      <div className="message-meta">助手</div>
      <div className="message-bubble">
        {parts.answer ? (
          <div className="agent-answer" style={{ whiteSpace: 'pre-wrap' }}>
            {parts.answer}
          </div>
        ) : null}
        {parts.process ? (
          <details className="agent-process">
            <summary>{parts.processLabel} · 查看详情</summary>
            <pre className="agent-process-body">{parts.process}</pre>
          </details>
        ) : null}
      </div>
    </div>
  );
}
