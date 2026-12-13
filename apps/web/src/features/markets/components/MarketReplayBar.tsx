import { REPLAY_SPEEDS, type ReplaySpeed } from '../marketReplay';

export type MarketReplayBarProps = {
  active: boolean;
  asOf: string | null;
  input: string;
  speed: ReplaySpeed;
  playing: boolean;
  busy: boolean;
  screenshotBusy: boolean;
  canReplay: boolean;
  onInputChange: (value: string) => void;
  onStart: () => void;
  onStop: () => void;
  onStep: (steps: number) => void;
  onTogglePlay: () => void;
  onSpeedChange: (speed: ReplaySpeed) => void;
  onScreenshot: () => void;
};

/**
 * 行情回放工具条。
 *
 * 回放使用服务端历史 asOf 会话：只显示截止时间前已收盘的 K 线，
 * 实时 WS、基础指标、后端 zones/signals 在回放模式下均不参与绘图。
 */
export function MarketReplayBar({
  active,
  asOf,
  input,
  speed,
  playing,
  busy,
  screenshotBusy,
  canReplay,
  onInputChange,
  onStart,
  onStop,
  onStep,
  onTogglePlay,
  onSpeedChange,
  onScreenshot,
}: MarketReplayBarProps) {
  return (
    <section
      className="panel"
      data-testid="market-replay-bar"
      style={{
        display: 'flex',
        flexWrap: 'wrap',
        alignItems: 'center',
        gap: 10,
        padding: '10px 12px',
        margin: '8px 0',
        border: active ? '1px solid #c89b3c' : undefined,
        background: active ? '#fff9e8' : undefined,
      }}
    >
      <strong style={{ fontSize: 13 }}>行情回放</strong>
      {!active ? (
        <>
          <input
            type="datetime-local"
            value={input}
            onChange={(e) => onInputChange(e.target.value)}
            aria-label="回放截止时间"
            data-testid="market-replay-time"
            style={{ minWidth: 190 }}
          />
          <button
            type="button"
            className="btn btn-sm btn-primary"
            onClick={onStart}
            disabled={!canReplay || !input}
            data-testid="market-replay-start"
          >
            开始回放
          </button>
          <span className="muted small">
            {canReplay
              ? '回放会隐藏实时指标/信号，只显示截止时间之前的 K 线和研究层'
              : '请先选择至少一个趋势/SMC 研究图层'}
          </span>
        </>
      ) : (
        <>
          <span className="badge" data-testid="market-replay-asof">
            截止 {asOf ? new Date(asOf).toLocaleString() : '-'}
          </span>
          <button
            type="button"
            className="btn btn-sm"
            onClick={() => onStep(-1)}
            disabled={busy}
            data-testid="market-replay-prev"
            title="上一根"
          >
            ◀
          </button>
          <button
            type="button"
            className="btn btn-sm btn-primary"
            onClick={onTogglePlay}
            disabled={busy}
            data-testid="market-replay-play"
          >
            {playing ? '暂停' : '播放'}
          </button>
          <button
            type="button"
            className="btn btn-sm"
            onClick={() => onStep(1)}
            disabled={busy}
            data-testid="market-replay-next"
            title="下一根"
          >
            ▶
          </button>
          <label className="small" style={{ display: 'inline-flex', alignItems: 'center', gap: 4 }}>
            速度
            <select
              value={String(speed)}
              onChange={(e) => onSpeedChange(Number(e.target.value) as ReplaySpeed)}
              data-testid="market-replay-speed"
            >
              {REPLAY_SPEEDS.map((value) => (
                <option key={value} value={value}>
                  {value}x
                </option>
              ))}
            </select>
          </label>
          <button
            type="button"
            className="btn btn-sm"
            onClick={onScreenshot}
            disabled={screenshotBusy}
            data-testid="market-replay-screenshot"
          >
            {screenshotBusy ? '截图中…' : '截图'}
          </button>
          <button
            type="button"
            className="btn btn-sm"
            onClick={onStop}
            data-testid="market-replay-stop"
          >
            退出回放
          </button>
          {busy ? <span className="muted small">加载历史会话…</span> : null}
          <span className="muted small">
            回放模式只读：不显示实时信号/区域，不允许保存计划。
          </span>
        </>
      )}
    </section>
  );
}
