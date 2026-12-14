import type { ReactNode } from 'react';

import '../marketReplay.css';

export type MarketReplayInlineProps = {
  input: string;
  canReplay: boolean;
  onInputChange: (value: string) => void;
  onStart: () => void;
};

function Icon({ children }: { children: ReactNode }) {
  return (
    <svg
      width="16"
      height="16"
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth="1.9"
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden="true"
      focusable="false"
    >
      {children}
    </svg>
  );
}

/**
 * 工具栏内的回放入口：直接显示截止时间与开始按钮，不做下拉层。
 * 开始回放后由悬浮的 MarketReplayDock 接管控制。
 */
export function MarketReplayInline({
  input,
  canReplay,
  onInputChange,
  onStart,
}: MarketReplayInlineProps) {
  return (
    <div className="market-replay-inline is-idle" data-testid="market-replay-bar">
      <span className="market-replay-inline__entry-icon" aria-hidden="true">
        <Icon>
          <circle cx="12" cy="12" r="8.5" />
          <path d="M10 8.6v6.8l5.4-3.4z" fill="currentColor" stroke="none" />
        </Icon>
      </span>
      <span className="market-replay-inline__entry-label">回放</span>
      <input
        type="datetime-local"
        className="market-replay-inline__input"
        value={input}
        onChange={(event) => onInputChange(event.target.value)}
        aria-label="回放截止时间"
        data-testid="market-replay-time"
      />
      <button
        type="button"
        className="market-replay-inline__start"
        onClick={onStart}
        disabled={!canReplay || !input}
        data-testid="market-replay-start"
        title={canReplay ? '按截止时间开始历史回放' : '请先选择至少一个趋势/SMC 研究图层'}
      >
        开始
      </button>
    </div>
  );
}
