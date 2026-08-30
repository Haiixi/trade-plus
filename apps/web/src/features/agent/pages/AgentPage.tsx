import { useEffect, useRef, useState, type FormEvent, type KeyboardEvent } from 'react';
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
  const [agentPrompt, setAgentPrompt] = useState('');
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
      setAgentPrompt('');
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
    if (agentPending) return;
    const userMsg: ChatMessage = { id: newMessageId(), role: 'user', content: prompt };
    setMessages((prev) => [...prev, userMsg]);
    setAgentPrompt('');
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

  function onComposeKeyDown(e: KeyboardEvent<HTMLTextAreaElement>) {
    if (e.key !== 'Enter' || e.shiftKey || e.nativeEvent.isComposing) return;
    e.preventDefault();
    void sendPrompt(agentPrompt);
  }

  function onPresetClick(preset: PromptPreset) {
    setAgentPrompt(preset.prompt);
  }

  const llmReady = Boolean(settings?.enabled && settings.apiKeySet);

  return (
    <AppShell activeNav="agent" marketId="cn-stock">
      <div className="page agent-page">
        <header className="page-header agent-page-header">
          <div>
            <div className="eyebrow">研究</div>
            <h1 className="page-title">AI 工作台</h1>
            <p className="page-subtitle">用自然语言问策略、回测与选股；会话自动保存。</p>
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
            <div className="agent-session-list">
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
            </div>
          </aside>

          <div className="agent-chat-main">
            {!llmReady ? (
              <p className="small agent-llm-hint">
                未配置 LLM，对话不可用。{' '}
                <Link to="/account#agent-llm">去账户配置</Link>
              </p>
            ) : null}

            {presets.length > 0 ? (
              <div className="agent-preset-row" aria-label="示例提问">
                {presets.map((preset) => (
                  <button
                    key={preset.id}
                    className="btn btn-sm"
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
                    说说你的本金、风格或想看的策略/标的。Enter 发送，Shift+Enter 换行。
                  </p>
                ) : null}
                {messages.map((m) => (
                  <ChatBubble key={m.id} message={m} />
                ))}
                {agentPending ? (
                  <div className="message assistant">
                    <div className="message-meta">助手</div>
                    <div className="message-bubble">
                      <span className="small muted">
                        多轮思考与工具调用中，可能需要几分钟，请稍候…
                      </span>
                    </div>
                  </div>
                ) : null}
              </div>

              <form className="chat-compose" onSubmit={onAgentChat}>
                {agentMsg ? <p className="small agent-compose-error">{agentMsg}</p> : null}
                <div className="compose-row">
                  <textarea
                    className="input"
                    id="agent-prompt"
                    rows={2}
                    value={agentPrompt}
                    onChange={(e) => setAgentPrompt(e.target.value)}
                    onKeyDown={onComposeKeyDown}
                    placeholder="输入问题… Enter 发送"
                    disabled={agentPending}
                  />
                  <button className="btn btn-primary" type="submit" disabled={agentPending}>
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
            <summary>{parts.processLabel}</summary>
            <pre className="agent-process-body">{parts.process}</pre>
          </details>
        ) : null}
      </div>
    </div>
  );
}
