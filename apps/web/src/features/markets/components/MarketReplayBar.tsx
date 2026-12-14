import { useId } from 'react';

export type MarketReplayBarProps = {
  input: string;
  canReplay: boolean;
  onInputChange: (value: string) => void;
  onStart: () => void;
};

/**
 * 行情回放开始卡片。
 *
 * 回放使用服务端历史 asOf 会话：只显示截止时间前已收盘的 K 线，
 * 实时 WS、基础指标、后端 zones/signals 在回放模式下均不参与绘图。
 * 播放中的控制由屏幕右下角的悬浮控制条承载，不再占用页面高度。
 */
export function MarketReplayBar({
  input,
  canReplay,
  onInputChange,
  onStart,
}: MarketReplayBarProps) {
  const inputId = useId();
  return (
    <section className="market-replay-setup" data-testid="market-replay-bar">
      <div className="market-replay-setup__intro">
        <span className="market-replay-setup__icon" aria-hidden="true">
          <svg
            width="17"
            height="17"
            viewBox="0 0 24 24"
            fill="none"
            stroke="currentColor"
            strokeWidth="1.8"
            strokeLinecap="round"
            strokeLinejoin="round"
          >
            <circle cx="12" cy="12" r="8.5" />
            <path d="M10 8.6v6.8l5.4-3.4z" fill="currentColor" stroke="none" />
          </svg>
        </span>
        <div>
          <div className="market-replay-setup__title">行情回放</div>
          <p className="market-replay-setup__hint">
            {canReplay
              ? '选择截止时间，回放会隐藏实时指标/信号，只显示当时的 K 线和研究层。'
              : '请先在「信号策略」中选择至少一个趋势/SMC 研究图层。'}
          </p>
        </div>
      </div>

      <form
        className="market-replay-setup__form"
        onSubmit={(event) => {
          event.preventDefault();
          if (canReplay && input) onStart();
        }}
      >
        <label className="market-replay-setup__field" htmlFor={inputId}>
          截止时间
          <input
            id={inputId}
            type="datetime-local"
            value={input}
            onChange={(event) => onInputChange(event.target.value)}
            aria-label="回放截止时间"
            data-testid="market-replay-time"
          />
        </label>
        <button
          type="submit"
          className="btn btn-primary"
          disabled={!canReplay || !input}
          data-testid="market-replay-start"
        >
          开始回放
        </button>
      </form>
    </section>
  );
}
