import { useState, type FormEvent } from 'react';
import { ApiError } from '../../../shared/http';
import { AppShell } from '../../shell/AppShell';
import { chatCompletions } from '../api';

export function AgentPage() {
  const [agentPrompt, setAgentPrompt] = useState('列出我的策略');
  const [agentReply, setAgentReply] = useState<string | null>(null);
  const [agentMsg, setAgentMsg] = useState<string | null>(null);
  const [agentPending, setAgentPending] = useState(false);

  async function onAgentChat(e: FormEvent) {
    e.preventDefault();
    setAgentMsg(null);
    setAgentReply(null);
    const prompt = agentPrompt.trim();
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

  return (
    <AppShell activeNav="agent" marketId="cn-stock">
      <div className="page">
        <header className="page-header">
          <div>
            <div className="eyebrow">研究</div>
            <h1 className="page-title">AI 工作台</h1>
            <p className="page-subtitle">
              只读查询：关键词路由；若配置了 LLM，可走 OpenAI 兼容补全与 tool-calling。
            </p>
          </div>
        </header>

        <section className="placeholder-panel" style={{ maxWidth: 560 }}>
          <form className="login-fields" onSubmit={onAgentChat}>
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
