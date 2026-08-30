import { useEffect, useRef, useState, type FormEvent } from 'react';
import { Link } from 'react-router-dom';
import { ApiError } from '../../../shared/http';
import { AppShell } from '../../shell/AppShell';
import {
  chatCompletions,
  createSession,
  deleteSession,
  getSettings,
  listMessages,
  listPresets,
  listSessions,
  type AgentSession,
  type AgentSettings,
  type PromptPreset,
} from '../api';
import { splitAssistantContent } from '../assistantContent';

type ChatRole = 'user' | 'assistant';

type ChatMessage = {
  id: string;
  role: ChatRole;
  content: string;
};

/** HTTP 非安全上下文（如 http://IP:5173）没有 crypto.randomUUID。 */
function newMessageId(): string {
  if (typeof crypto !== 'undefined' && typeof crypto.randomUUID === 'function') {
    return crypto.randomUUID();
  }
  return `m-${Date.now().toString(36)}-${Math.random().toString(16).slice(2)}`;
}

export function AgentPage() {
  const [agentPrompt, setAgentPrompt] = useState('列出我的策略');
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [sessions, setSessions] = useState<AgentSession[]>([]);
  const [activeSessionId, setActiveSessionId] = useState<string | null>(null);
  const [sessionsLoading, setSessionsLoading] = useState(true);
  const [agentMsg, setAgentMsg] = useState<string | null>(null);
  const [agentPending, setAgentPending] = useState(false);
  const [presets, setPresets] = useState<PromptPreset[]>([]);
  const [settings, setSettings] = useState<AgentSettings | null>(null);
  const streamRef = useRef<HTMLDivElement | null>(null);
  const activeSessionIdRef = useRef<string | null>(null);

  useEffect(() => {
    activeSessionIdRef.current = activeSessionId;
  }, [activeSessionId]);

  useEffect(() => {
    void listPresets()
      .then(setPresets)
      .catch(() => setPresets([]));
    void getSettings()
      .then(setSettings)
      .catch(() => setSettings(null));

    void (async () => {
      setSessionsLoading(true);
      try {
        const items = await listSessions();
        setSessions(items);
        if (items.length > 0) {
          await selectSession(items[0].publicId, false);
        }
      } catch {
        setSessions([]);
      } finally {
        setSessionsLoading(false);
      }
    })();
  }, []);

  useEffect(() => {
    streamRef.current?.scrollTo({ top: streamRef.current.scrollHeight, behavior: 'smooth' });
  }, [messages, agentPending]);

  async function refreshSessions(preferId?: string | null) {
    const items = await listSessions();
    setSessions(items);
    const keep = preferId ?? activeSessionIdRef.current;
    if (keep && items.some((s) => s.publicId === keep)) {
      setActiveSessionId(keep);
      return keep;
    }
    if (items.length > 0) {
      await selectSession(items[0].publicId, false);
      return items[0].publicId;
    }
    setActiveSessionId(null);
    setMessages([]);
    return null;
  }

  async function selectSession(publicId: string, showError = true) {
    setAgentMsg(null);
    setActiveSessionId(publicId);
    try {
      const items = await listMessages(publicId);
      setMessages(
        items.map((m) => ({
          id: m.publicId,
          role: m.role === 'user' ? 'user' : 'assistant',
          content: m.content,
        })),
      );
    } catch (err) {
      setMessages([]);
      if (showError) {
        if (err instanceof ApiError) setAgentMsg(`${err.code}: ${err.message}`);
        else setAgentMsg('加载会话失败');
      }
    }
  }

  async function onNewSession() {
    setAgentMsg(null);
    try {
      const session = await createSession();
      setSessions((prev) => [session, ...prev.filter((s) => s.publicId !== session.publicId)]);
      setActiveSessionId(session.publicId);
      setMessages([]);
    } catch (err) {
      if (err instanceof ApiError) setAgentMsg(`${err.code}: ${err.message}`);
      else setAgentMsg('新建会话失败');
    }
  }

  async function onDeleteSession(publicId: string) {
    setAgentMsg(null);
    try {
      await deleteSession(publicId);
      const next = sessions.filter((s) => s.publicId !== publicId);
      setSessions(next);
      if (activeSessionId === publicId) {
        if (next.length > 0) await selectSession(next[0].publicId);
        else {
          setActiveSessionId(null);
          setMessages([]);
        }
      }
    } catch (err) {
      if (err instanceof ApiError) setAgentMsg(`${err.code}: ${err.message}`);
      else setAgentMsg('删除会话失败');
    }
  }

  async function sendPrompt(raw: string) {
    setAgentMsg(null);
    const prompt = raw.trim();
    if (!prompt) {
      setAgentMsg('请输入指令');
      return;
    }
    if (!settings?.enabled || !settings.apiKeySet) {
      setAgentMsg('请先在账户页启用并配置 Agent LLM（baseUrl / API Key / model）');
      return;
    }
    const userMsg: ChatMessage = { id: newMessageId(), role: 'user', content: prompt };
    setMessages((prev) => [...prev, userMsg]);
    setAgentPending(true);
    try {
      const result = await chatCompletions(prompt, activeSessionIdRef.current);
      if (result.sessionPublicId) {
        setActiveSessionId(result.sessionPublicId);
      }
      setMessages((prev) => [
        ...prev,
        { id: newMessageId(), role: 'assistant', content: result.content },
      ]);
      await refreshSessions(result.sessionPublicId ?? activeSessionIdRef.current);
    } catch (err) {
      if (err instanceof ApiError) setAgentMsg(`${err.code}: ${err.message}`);
      else if (err instanceof Error) setAgentMsg(err.message);
      else setAgentMsg('Agent 请求失败');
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
              仅走账号 LLM + tool-calling；会话按账号持久化。写操作仅 PAPER，禁密钥。
            </p>
          </div>
        </header>

        <section className="placeholder-panel agent-workspace">
          <aside className="agent-session-rail">
            <div className="agent-session-rail-head">
              <span className="small">会话</span>
              <button className="btn btn-sm" type="button" onClick={() => void onNewSession()}>
                新建
              </button>
            </div>
            {sessionsLoading ? (
              <p className="small muted">加载中…</p>
            ) : sessions.length === 0 ? (
              <p className="small muted">暂无会话，发送或点新建开始。</p>
            ) : (
              <div className="conversation-list">
                {sessions.map((session) => (
                  <div
                    key={session.publicId}
                    className={`agent-session-row${activeSessionId === session.publicId ? ' is-active' : ''}`}
                  >
                    <button
                      type="button"
                      className="conversation-item"
                      onClick={() => void selectSession(session.publicId)}
                    >
                      <div className="agent-session-title">{session.title}</div>
                      <div className="small muted">
                        {new Date(session.updatedAt).toLocaleString()}
                      </div>
                    </button>
                    <button
                      type="button"
                      className="btn btn-sm agent-session-delete"
                      aria-label="删除会话"
                      onClick={() => void onDeleteSession(session.publicId)}
                    >
                      删
                    </button>
                  </div>
                ))}
              </div>
            )}
          </aside>

          <div className="agent-chat-main">
            <p className="small" style={{ margin: '0 0 8px' }}>
              {llmReady ? '已启用账号 LLM。' : '未配置 LLM，对话不可用。'}{' '}
              <Link to="/account#agent-llm">去账户配置 LLM</Link>
            </p>

            {presets.length > 0 ? (
              <div className="toolbar-group" style={{ marginBottom: 8 }}>
                {presets.map((preset) => (
                  <button
                    key={preset.id}
                    className={`btn btn-sm${agentPrompt === preset.prompt ? ' is-active' : ''}`}
                    type="button"
                    disabled={agentPending || !llmReady}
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
                    发送指令开始对话。助手在左，你在右。刷新后可从左侧打开历史。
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
                  <button
                    className="btn btn-primary"
                    type="submit"
                    disabled={agentPending || !llmReady}
                  >
                    {agentPending ? '…' : '发送'}
                  </button>
                </div>
              </form>
            </div>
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
