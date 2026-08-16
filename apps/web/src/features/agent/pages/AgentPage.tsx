import { useEffect, useState, type FormEvent } from 'react';
import { Link } from 'react-router-dom';
import { ApiError } from '../../../shared/http';
import { AppShell } from '../../shell/AppShell';
import { chatCompletions, getSettings, listPresets, type AgentSettings, type PromptPreset } from '../api';

export function AgentPage() {
  const [agentPrompt, setAgentPrompt] = useState('列出我的策略');
  const [agentReply, setAgentReply] = useState<string | null>(null);
  const [agentMsg, setAgentMsg] = useState<string | null>(null);
  const [agentPending, setAgentPending] = useState(false);
  const [presets, setPresets] = useState<PromptPreset[]>([]);
  const [settings, setSettings] = useState<AgentSettings | null>(null);

  useEffect(() => {
    void listPresets()
      .then(setPresets)
      .catch(() => setPresets([]));
    void getSettings()
      .then(setSettings)
      .catch(() => setSettings(null));
  }, []);

  async function sendPrompt(raw: string) {
    setAgentMsg(null);
    setAgentReply(null);
    const prompt = raw.trim();
    if (!prompt) {
      setAgentMsg('请输入指令');
      return;
    }
    setAgentPending(true);
    try {
      setAgentReply(await chatCompletions(prompt));
    } catch (err) {
      if (err instanceof ApiError) setAgentMsg(`${err.code}: ${err.message}`);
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
    if (agentPrompt === preset.prompt) {
      void sendPrompt(preset.prompt);
      return;
    }
    setAgentPrompt(preset.prompt);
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
              只读查询：默认关键词路由。在账户页配置本人的 OpenAI 兼容 LLM 后可走补全与 tool-calling。
            </p>
          </div>
        </header>

        <section className="placeholder-panel" style={{ maxWidth: 560 }}>
          <p className="small" style={{ margin: '0 0 12px' }}>
            {llmReady ? '已启用账号 LLM。' : '未配置 LLM，当前为关键词路由。'}{' '}
            <Link to="/account#agent-llm">去账户配置 LLM</Link>
          </p>
          <form className="login-fields" onSubmit={onAgentChat}>
            {presets.length > 0 ? (
              <div className="toolbar-group" style={{ marginBottom: 4 }}>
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
            <div className="field">
              <label htmlFor="agent-prompt">指令</label>
              <textarea
                className="input"
                id="agent-prompt"
                rows={3}
                value={agentPrompt}
                onChange={(e) => setAgentPrompt(e.target.value)}
              />
            </div>
            {agentMsg ? <p className="small">{agentMsg}</p> : null}
            {agentReply ? (
              <pre className="small mono" style={{ whiteSpace: 'pre-wrap', margin: 0 }}>
                {agentReply}
              </pre>
            ) : null}
            <button className="btn btn-primary" type="submit" disabled={agentPending}>
              {agentPending ? '查询中…' : '发送'}
            </button>
          </form>
        </section>
      </div>
    </AppShell>
  );
}
