import { useEffect, useRef, useState, type FormEvent } from 'react';
import { Link } from 'react-router-dom';
import { ApiError } from '../../../shared/http';
import { AppShell } from '../../shell/AppShell';
import { chatCompletions, getSettings, listPresets, type AgentSettings, type PromptPreset } from '../api';
import { McpSseClient } from '../mcpSseClient';
import {
  formatMcpToolResult,
  MCP_HELP,
  parseAccountPublicId,
  parseAssetClass,
  routeMcpTool,
} from '../mcpRoute';

export function AgentPage() {
  const [agentPrompt, setAgentPrompt] = useState('列出我的策略');
  const [agentReply, setAgentReply] = useState<string | null>(null);
  const [agentMsg, setAgentMsg] = useState<string | null>(null);
  const [agentPending, setAgentPending] = useState(false);
  const [presets, setPresets] = useState<PromptPreset[]>([]);
  const [settings, setSettings] = useState<AgentSettings | null>(null);
  const [mcpStatus, setMcpStatus] = useState<'idle' | 'connecting' | 'ready' | 'error'>('idle');
  const [mcpError, setMcpError] = useState<string | null>(null);
  const mcpRef = useRef<McpSseClient | null>(null);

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
    return formatMcpToolResult(tool, data);
  }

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
      const llmReady = Boolean(settings?.enabled && settings.apiKeySet);
      if (llmReady) {
        setAgentReply(await chatCompletions(prompt));
      } else {
        setAgentReply(await sendViaMcp(prompt));
      }
    } catch (err) {
      if (err instanceof ApiError) setAgentMsg(`${err.code}: ${err.message}`);
      else if (err instanceof Error) setAgentMsg(err.message);
      else setAgentMsg('Agent 请求失败');
      if (mcpStatus === 'ready') {
        // keep ready
      } else {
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
              默认经 MCP SSE（/sse）调用全量工具；账号配置 LLM 后走服务端补全与 tool-calling。写操作仅 PAPER，禁密钥。
            </p>
          </div>
        </header>

        <section className="placeholder-panel" style={{ maxWidth: 560 }}>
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
              {llmReady ? '已启用账号 LLM。' : '未配置 LLM，列表指令走 MCP；写操作用 tools/call 或配置 LLM。'}{' '}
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
