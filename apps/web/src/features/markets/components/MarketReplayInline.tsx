import { useMemo, type ReactNode } from 'react';

import {
  alignDatetimeLocalToInterval,
  replayIntervalMs,
} from '../marketReplay';
import '../marketReplay.css';

export type MarketReplayInlineProps = {
  active: boolean;
  input: string;
  interval: string;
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

function pad(value: number): string {
  return String(value).padStart(2, '0');
}

/**
 * 工具栏内的回放入口：直接显示日期、周期对齐的时间槽与开始/跳转按钮。
 * 回放开始后入口仍保留，可以随时改时间并跳转；控制本身由悬浮面板负责。
 */
export function MarketReplayInline({
  active,
  input,
  interval,
  canReplay,
  onInputChange,
  onStart,
}: MarketReplayInlineProps) {
  // 即使父级还没把输入对齐，展示层也先按当前周期取整，避免出现 18:01。
  const aligned = alignDatetimeLocalToInterval(input, interval);
  const [datePart, rawTime = '00:00'] = aligned.split('T');
  const timePart = rawTime.slice(0, 5);

  const timeOptions = useMemo(() => {
    const step = Math.round(replayIntervalMs(interval) / 60_000);
    if (!Number.isFinite(step) || step <= 0 || step >= 1440) return [];
    const out: string[] = [];
    for (let minutes = 0; minutes < 1440; minutes += step) {
      out.push(`${pad(Math.floor(minutes / 60))}:${pad(minutes % 60)}`);
    }
    return out;
  }, [interval]);

  const updateDate = (date: string) => {
    if (!date) return;
    onInputChange(`${date}T${timePart}`);
  };

  const updateTime = (time: string) => {
    if (!time || !datePart) return;
    onInputChange(`${datePart}T${time}`);
  };

  return (
    <div className="market-replay-inline is-idle" data-testid="market-replay-bar">
      <span className="market-replay-inline__entry-icon" aria-hidden="true">
        <Icon>
          <circle cx="12" cy="12" r="8.5" />
          <path d="M10 8.6v6.8l5.4-3.4z" fill="currentColor" stroke="none" />
        </Icon>
      </span>
      <span className="market-replay-inline__entry-label">回放</span>
      <span className="market-replay-inline__time-field">
        <input
          type="date"
          className="market-replay-inline__date-input"
          value={datePart}
          onChange={(event) => updateDate(event.target.value)}
          aria-label="回放日期"
          data-testid="market-replay-time"
        />
        {timeOptions.length > 0 ? (
          <select
            className="market-replay-inline__time-select"
            value={timePart}
            onChange={(event) => updateTime(event.target.value)}
            aria-label="回放时间（按当前周期对齐）"
            data-testid="market-replay-time-select"
          >
            {timeOptions.map((time) => (
              <option key={time} value={time}>
                {time}
              </option>
            ))}
          </select>
        ) : null}
      </span>
      <button
        type="button"
        className="market-replay-inline__start"
        onClick={onStart}
        disabled={!canReplay || !input}
        data-testid="market-replay-start"
        title={
          !canReplay
            ? '请先选择至少一个趋势/SMC 研究图层'
            : active
              ? '按新的截止时间重新开始回放'
              : '按截止时间开始历史回放'
        }
      >
        {active ? '跳转' : '开始'}
      </button>
    </div>
  );
}
