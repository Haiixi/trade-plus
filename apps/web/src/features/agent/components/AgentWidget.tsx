import { useEffect, useState } from 'react';
import { AgentChat } from './AgentChat';

/**
 * 全局 AI 悬浮窗：任意页面右下角悬浮球唤起对话。
 * 移动端悬浮球避开底栏（--agent-widget-offset）。
 */
export function AgentWidget() {
  const [open, setOpen] = useState(false);

  useEffect(() => {
    if (!open) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') setOpen(false);
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [open]);

  return (
    <>
      <button
        type="button"
        className={`agent-fab${open ? ' is-open' : ''}`}
        aria-label={open ? '收起 AI 助手' : '打开 AI 助手'}
        aria-expanded={open}
        onClick={() => setOpen((v) => !v)}
      >
        <span aria-hidden="true">›_</span>
        <span className="agent-fab-label">AI</span>
      </button>

      {open ? (
        <section
          className="agent-widget"
          role="dialog"
          aria-label="AI 助手"
          aria-modal={false}
        >
          <header className="agent-widget-head">
            <strong>AI 助手</strong>
            <span className="small muted">策略 · 回测 · 行情问答</span>
            <button
              type="button"
              className="btn btn-sm"
              aria-label="收起"
              onClick={() => setOpen(false)}
            >
              ✕
            </button>
          </header>
          <div className="agent-widget-body">
            <AgentChat />
          </div>
        </section>
      ) : null}
    </>
  );
}
