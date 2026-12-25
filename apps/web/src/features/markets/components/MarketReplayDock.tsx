import {
  useCallback,
  useEffect,
  useLayoutEffect,
  useRef,
  useState,
  type CSSProperties,
  type PointerEvent as ReactPointerEvent,
  type ReactNode,
} from 'react';
import { createPortal } from 'react-dom';

import { REPLAY_SPEEDS, type ReplaySpeed } from '../marketReplay';
import {
  clampReplayDockPosition,
  formatReplayDockTime,
  replayDockProgress,
  replaySeekIso,
  type ReplayDockPosition,
} from '../marketReplayDock';
import '../marketReplay.css';

export type MarketReplayDockProps = {
  asOf: string | null;
  startAsOf: string | null;
  endAsOf: string | null;
  speed: ReplaySpeed;
  playing: boolean;
  busy: boolean;
  screenshotBusy: boolean;
  onStep: (steps: number) => void;
  onSeek: (asOf: string) => void;
  onTogglePlay: () => void;
  onSpeedChange: (speed: ReplaySpeed) => void;
  onScreenshot: () => void;
  onStop: () => void;
};

const POSITION_KEY = 'tradepulse.replayDock.position';
const SPEED_MENU_ID = 'market-replay-speed-menu';

function readStoredPosition(): ReplayDockPosition | null {
  try {
    const raw = window.localStorage.getItem(POSITION_KEY);
    if (!raw) return null;
    const parsed = JSON.parse(raw) as Partial<ReplayDockPosition>;
    if (typeof parsed.left !== 'number' || typeof parsed.top !== 'number') return null;
    if (!Number.isFinite(parsed.left) || !Number.isFinite(parsed.top)) return null;
    return { left: parsed.left, top: parsed.top };
  } catch {
    return null;
  }
}

function writeStoredPosition(position: ReplayDockPosition | null): void {
  try {
    if (position) window.localStorage.setItem(POSITION_KEY, JSON.stringify(position));
    else window.localStorage.removeItem(POSITION_KEY);
  } catch {
    /* 隐私模式/禁用存储时只影响位置记忆 */
  }
}

/** 统一的线性图标壳：默认描边，播放/暂停等实心图标自行覆盖 fill。 */
function Icon({
  children,
  size = 18,
  fill = 'none',
}: {
  children: ReactNode;
  size?: number;
  fill?: string;
}) {
  return (
    <svg
      width={size}
      height={size}
      viewBox="0 0 24 24"
      fill={fill}
      stroke={fill === 'none' ? 'currentColor' : 'none'}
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

const PlayGlyph = () => (
  <Icon size={19} fill="currentColor">
    <path d="M8 5.4v13.2L19 12z" />
  </Icon>
);
const PauseGlyph = () => (
  <Icon size={18} fill="currentColor">
    <rect x="6.5" y="5" width="4" height="14" rx="1.1" />
    <rect x="13.5" y="5" width="4" height="14" rx="1.1" />
  </Icon>
);
const ChevronLeftGlyph = () => (
  <Icon size={17}>
    <path d="M14.5 6 8.5 12l6 6" />
  </Icon>
);
const ChevronRightGlyph = () => (
  <Icon size={17}>
    <path d="m9.5 6 6 6-6 6" />
  </Icon>
);
const RewindGlyph = () => (
  <Icon size={15} fill="currentColor">
    <path d="M11.5 6.2v11.6L4 12z" />
    <path d="M21 6.2v11.6L13.5 12z" />
  </Icon>
);
const ForwardGlyph = () => (
  <Icon size={15} fill="currentColor">
    <path d="M12.5 6.2v11.6L20 12z" />
    <path d="M3 6.2v11.6L10.5 12z" />
  </Icon>
);
const CameraGlyph = () => (
  <Icon size={16}>
    <path d="M4 8.5h3l1.4-2h7.2L17 8.5h3v10H4z" />
    <circle cx="12" cy="13.2" r="3.1" />
  </Icon>
);
const CloseGlyph = () => (
  <Icon size={16}>
    <path d="m6 6 12 12M18 6 6 18" />
  </Icon>
);
const ChevronUpGlyph = () => (
  <Icon size={15}>
    <path d="m6 14.5 6-6 6 6" />
  </Icon>
);
const ChevronDownGlyph = () => (
  <Icon size={15}>
    <path d="m6 9.5 6 6 6-6" />
  </Icon>
);
const ClockGlyph = () => (
  <Icon size={13}>
    <circle cx="12" cy="12" r="8" />
    <path d="M12 7.5V12l3 2" />
  </Icon>
);
const GripGlyph = () => (
  <Icon size={12} fill="currentColor">
    <circle cx="8" cy="5" r="1.45" />
    <circle cx="16" cy="5" r="1.45" />
    <circle cx="8" cy="12" r="1.45" />
    <circle cx="16" cy="12" r="1.45" />
    <circle cx="8" cy="19" r="1.45" />
    <circle cx="16" cy="19" r="1.45" />
  </Icon>
);
const CheckGlyph = () => (
  <Icon size={14}>
    <path d="m5 12.5 4.5 4.5L19 6.5" />
  </Icon>
);
const ExitGlyph = () => (
  <Icon size={16}>
    <path d="M14 4h5v16h-5" />
    <path d="M4 12h11" />
    <path d="m11 8 4 4-4 4" />
  </Icon>
);

/**
 * 回放悬浮控制。
 *
 * 播放中只显示右下角的「回放」触发器；用户点击后才展开完整面板，
 * 面板可拖动、可关闭。快退/快进按 10 根 K 线跳转，进度条可拖到任意位置。
 */
export function MarketReplayDock({
  asOf,
  startAsOf,
  endAsOf,
  speed,
  playing,
  busy,
  screenshotBusy,
  onStep,
  onSeek,
  onTogglePlay,
  onSpeedChange,
  onScreenshot,
  onStop,
}: MarketReplayDockProps) {
  const [open, setOpen] = useState(false);
  const [position, setPosition] = useState<ReplayDockPosition | null>(readStoredPosition);
  const [dragging, setDragging] = useState(false);
  const [speedOpen, setSpeedOpen] = useState(false);
  const [speedBelow, setSpeedBelow] = useState(false);
  const dockRef = useRef<HTMLDivElement>(null);
  const triggerRef = useRef<HTMLButtonElement>(null);
  const playRef = useRef<HTMLButtonElement>(null);
  const dragRef = useRef<{ dx: number; dy: number } | null>(null);
  const wasOpenRef = useRef(false);

  const clock = formatReplayDockTime(asOf);
  const progress = replayDockProgress(startAsOf, endAsOf, asOf);
  const percent = progress == null ? 0 : Math.round(progress * 100);
  const startClock = formatReplayDockTime(startAsOf);
  const endClock = formatReplayDockTime(endAsOf);
  const rangeLabel =
    startClock.date === endClock.date
      ? `${startClock.date} ${startClock.time} – ${endClock.time}`
      : `${startClock.date} ${startClock.time} – ${endClock.date} ${endClock.time}`;

  const actionsRef = useRef({ onTogglePlay, onStep, busy });
  actionsRef.current = { onTogglePlay, onStep, busy };

  // 空格播放/暂停，←/→ 单步，Shift+←/→ 快退/快进 10 根。输入框/按钮聚焦时不抢键。
  useEffect(() => {
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.defaultPrevented || event.metaKey || event.ctrlKey || event.altKey) return;
      const target = event.target instanceof HTMLElement ? event.target : null;
      if (target?.closest('input, select, textarea, [contenteditable="true"]')) return;
      if (target?.closest('.market-replay-dock__speed-menu')) return;
      const insideDock = Boolean(target?.closest('[data-testid="market-replay-dock"]'));
      if (!insideDock && target?.closest('button, a')) return;
      if (document.querySelector('[aria-modal="true"]')) return;
      if (actionsRef.current.busy) return;
      if (event.code === 'Space') {
        // 聚焦在按钮上时交给浏览器原生点击，避免触发两次
        if (target?.closest('button, a')) return;
        event.preventDefault();
        actionsRef.current.onTogglePlay();
        return;
      }
      if (event.key === 'ArrowLeft' || event.key === 'ArrowRight') {
        event.preventDefault();
        const steps = (event.key === 'ArrowLeft' ? -1 : 1) * (event.shiftKey ? 10 : 1);
        actionsRef.current.onStep(steps);
      }
    };
    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  }, []);

  // 展开后把焦点交给播放键；关闭后回到触发器，键盘/读屏用户不会丢焦点。
  useEffect(() => {
    if (open) {
      wasOpenRef.current = true;
      playRef.current?.focus();
    } else if (wasOpenRef.current) {
      wasOpenRef.current = false;
      triggerRef.current?.focus();
    }
  }, [open]);

  // Esc 关闭速度菜单或面板。
  useEffect(() => {
    if (!open) return;
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key !== 'Escape') return;
      if (speedOpen) {
        setSpeedOpen(false);
        return;
      }
      setOpen(false);
    };
    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  }, [open, speedOpen]);

  // 点击速度菜单外部时收起。
  useEffect(() => {
    if (!speedOpen) return;
    const onPointerDown = (event: PointerEvent) => {
      const target = event.target as HTMLElement | null;
      if (!target?.closest('.market-replay-dock__speed-wrap')) setSpeedOpen(false);
    };
    window.addEventListener('pointerdown', onPointerDown);
    return () => window.removeEventListener('pointerdown', onPointerDown);
  }, [speedOpen]);

  const clampToViewport = useCallback((next: ReplayDockPosition) => {
    const rect = dockRef.current?.getBoundingClientRect();
    if (!rect) return next;
    return clampReplayDockPosition(
      next.left,
      next.top,
      rect.width,
      rect.height,
      document.documentElement.clientWidth,
      document.documentElement.clientHeight,
    );
  }, []);

  // 从存储位置恢复后先夹到当前视口；窗口尺寸变化时同样处理。
  useLayoutEffect(() => {
    if (!open || !position) return;
    const next = clampToViewport(position);
    if (next.left !== position.left || next.top !== position.top) setPosition(next);
  }, [open, position, clampToViewport]);

  useEffect(() => {
    if (!open) return;
    const onResize = () => {
      setPosition((current) => (current ? clampToViewport(current) : current));
    };
    window.addEventListener('resize', onResize);
    return () => window.removeEventListener('resize', onResize);
  }, [open, clampToViewport]);

  const onGripPointerDown = (event: ReactPointerEvent<HTMLButtonElement>) => {
    if (event.button !== 0) return;
    const rect = dockRef.current?.getBoundingClientRect();
    if (!rect) return;
    dragRef.current = { dx: event.clientX - rect.left, dy: event.clientY - rect.top };
    event.currentTarget.setPointerCapture(event.pointerId);
    setDragging(true);
    setSpeedOpen(false);
    event.preventDefault();
  };

  const onGripPointerMove = (event: ReactPointerEvent<HTMLButtonElement>) => {
    const drag = dragRef.current;
    if (!drag) return;
    const rect = dockRef.current?.getBoundingClientRect();
    if (!rect) return;
    setPosition(
      clampReplayDockPosition(
        event.clientX - drag.dx,
        event.clientY - drag.dy,
        rect.width,
        rect.height,
        document.documentElement.clientWidth,
        document.documentElement.clientHeight,
      ),
    );
  };

  const endDrag = (event: ReactPointerEvent<HTMLButtonElement>) => {
    if (!dragRef.current) return;
    dragRef.current = null;
    setDragging(false);
    if (event.currentTarget.hasPointerCapture(event.pointerId)) {
      event.currentTarget.releasePointerCapture(event.pointerId);
    }
    setPosition((current) => {
      writeStoredPosition(current);
      return current;
    });
  };

  const resetPosition = () => {
    setPosition(null);
    writeStoredPosition(null);
  };

  const toggleSpeedMenu = () => {
    const rect = dockRef.current?.getBoundingClientRect();
    setSpeedBelow(rect ? rect.top < 150 : false);
    setSpeedOpen((value) => !value);
  };

  const seek = (value: number) => {
    const iso = replaySeekIso(startAsOf, endAsOf, value / 1000);
    if (iso) onSeek(iso);
  };

  const panelStyle: CSSProperties | undefined = position
    ? { left: position.left, top: position.top }
    : undefined;

  const launcher = (
    <div
      className={`market-replay-launcher${playing ? ' is-playing' : ''}${busy ? ' is-busy' : ''}`}
      data-testid="market-replay-launcher-shell"
    >
      <button
        ref={triggerRef}
        type="button"
        className="market-replay-launcher__open"
        data-testid="market-replay-launcher"
        aria-label="打开回放控制"
        aria-expanded={false}
        aria-controls="market-replay-panel"
        onClick={() => setOpen(true)}
        title="打开回放控制（空格播放/暂停，←/→ 单步，Shift+←/→ 快进快退）"
      >
        <span className="market-replay-launcher__dot" />
        <span className="market-replay-launcher__label">{busy ? '加载回放' : '回放'}</span>
        <span className="market-replay-launcher__time">
          <span className="date">{clock.date}</span>
          <span className="clock">{clock.time}</span>
        </span>
        <ChevronUpGlyph />
      </button>
      <button
        type="button"
        className="market-replay-launcher__play"
        data-testid="market-replay-launcher-play"
        onClick={onTogglePlay}
        disabled={busy}
        aria-label={playing ? '暂停回放' : '播放回放'}
        title={playing ? '暂停（空格）' : '播放（空格）'}
      >
        {playing ? <PauseGlyph /> : <PlayGlyph />}
      </button>
      <span
        className="market-replay-launcher__progress"
        style={{ transform: `scaleX(${progress ?? 0})` }}
      />
    </div>
  );

  if (!open) return createPortal(launcher, document.body);

  const panel = (
    <div
      ref={dockRef}
      className={`market-replay-dock${dragging ? ' is-dragging' : ''}${position ? ' is-positioned' : ''}${busy ? ' is-busy' : ''}`}
      style={panelStyle}
      data-testid="market-replay-dock"
      id="market-replay-panel"
      role="toolbar"
      aria-label="行情回放控制"
    >
      <div className="market-replay-dock__row">
      <button
        type="button"
        className="market-replay-dock__grip"
        data-testid="market-replay-grip"
        aria-label="拖动回放控制条；双击复位"
        title="拖动调整位置，双击复位"
        onPointerDown={onGripPointerDown}
        onPointerMove={onGripPointerMove}
        onPointerUp={endDrag}
        onPointerCancel={endDrag}
        onDoubleClick={resetPosition}
      >
        <GripGlyph />
      </button>

      <div className="market-replay-dock__status">
        <span className={`market-replay-dock__dot${playing ? ' is-playing' : ''}`} />
        <span className="market-replay-dock__label">{busy ? '加载中' : '回放'}</span>
        <span
          className="market-replay-dock__readonly"
          title="回放模式只读：不显示实时信号/区域，不允许保存计划"
        >
          只读
        </span>
        <span
          className="market-replay-dock__time"
          data-testid="market-replay-asof"
          title={`回放截止 ${clock.full}`}
        >
          <ClockGlyph />
          <span className="date">{clock.date}</span>
          <span className="clock">{clock.time}</span>
        </span>
      </div>

      <span className="market-replay-dock__divider" />

      <div className="market-replay-dock__transport">
        <button
          type="button"
          className="market-replay-dock__jump"
          data-testid="market-replay-rewind"
          onClick={() => onStep(-10)}
          disabled={busy}
          title="快退 10 根（Shift+←）"
          aria-label="快退 10 根"
        >
          <RewindGlyph />
          <span>10</span>
        </button>
        <button
          type="button"
          className="market-replay-dock__step"
          data-testid="market-replay-prev"
          onClick={() => onStep(-1)}
          disabled={busy}
          title="上一根（←）"
          aria-label="上一根 K 线"
        >
          <ChevronLeftGlyph />
        </button>
        <button
          ref={playRef}
          type="button"
          className="market-replay-dock__play"
          data-testid="market-replay-play"
          onClick={onTogglePlay}
          disabled={busy}
          title={playing ? '暂停（空格）' : '播放（空格）'}
          aria-label={playing ? '暂停回放' : '播放回放'}
        >
          {playing ? <PauseGlyph /> : <PlayGlyph />}
        </button>
        <button
          type="button"
          className="market-replay-dock__step"
          data-testid="market-replay-next"
          onClick={() => onStep(1)}
          disabled={busy}
          title="下一根（→）"
          aria-label="下一根 K 线"
        >
          <ChevronRightGlyph />
        </button>
        <button
          type="button"
          className="market-replay-dock__jump"
          data-testid="market-replay-forward"
          onClick={() => onStep(10)}
          disabled={busy}
          title="快进 10 根（Shift+→）"
          aria-label="快进 10 根"
        >
          <span>10</span>
          <ForwardGlyph />
        </button>
      </div>

      <span className="market-replay-dock__divider" />

      <div className="market-replay-dock__speed-wrap">
        <button
          type="button"
          className={`market-replay-dock__speed${speedOpen ? ' is-open' : ''}`}
          data-testid="market-replay-speed"
          aria-haspopup="menu"
          aria-expanded={speedOpen}
          aria-controls={SPEED_MENU_ID}
          onClick={toggleSpeedMenu}
          title="播放速度"
        >
          <span>{speed}×</span>
          <ChevronDownGlyph />
        </button>
        {speedOpen ? (
          <div
            id={SPEED_MENU_ID}
            className={`market-replay-dock__speed-menu${speedBelow ? ' is-below' : ''}`}
            role="menu"
            aria-label="播放速度"
          >
            {REPLAY_SPEEDS.map((value) => (
              <button
                key={value}
                type="button"
                role="menuitemradio"
                aria-checked={value === speed}
                className={value === speed ? 'is-active' : undefined}
                onClick={() => {
                  onSpeedChange(value);
                  setSpeedOpen(false);
                }}
              >
                <span>{value}×</span>
                {value === speed ? <CheckGlyph /> : null}
              </button>
            ))}
          </div>
        ) : null}
      </div>

      <button
        type="button"
        className="market-replay-dock__text-btn market-replay-dock__screenshot"
        data-testid="market-replay-screenshot"
        onClick={onScreenshot}
        disabled={screenshotBusy || busy}
        title="截取图表 PNG"
        aria-label="截图"
      >
        <CameraGlyph />
        <span className="txt">{screenshotBusy ? '截图中' : '截图'}</span>
      </button>

      <button
        type="button"
        className="market-replay-dock__text-btn is-danger"
        data-testid="market-replay-stop"
        onClick={onStop}
        title="退出回放"
        aria-label="退出回放"
      >
        <ExitGlyph />
        <span className="txt">退出</span>
      </button>

      <button
        type="button"
        className="market-replay-dock__text-btn"
        data-testid="market-replay-close"
        onClick={() => setOpen(false)}
        title="收起回放控制"
        aria-label="收起回放控制"
      >
        <CloseGlyph />
        <span className="txt">收起</span>
      </button>
      </div>

      <div
        className="market-replay-dock__scrubber"
        style={{ '--replay-progress': `${percent}%` } as CSSProperties}
      >
        {startAsOf && endAsOf ? (
          <>
            <span className="market-replay-dock__scrubber-label">
              {startClock.date === endClock.date
                ? startClock.time
                : `${startClock.date} ${startClock.time}`}
            </span>
            <input
              type="range"
              min={0}
              max={1000}
              step={1}
              value={Math.round((progress ?? 0) * 1000)}
              onChange={(event) => seek(Number(event.target.value))}
              aria-label="回放进度"
              aria-valuetext={`${clock.full}（${percent}%）`}
              disabled={busy}
              title={`${rangeLabel} · 当前 ${percent}%`}
            />
            <span className="market-replay-dock__scrubber-label">
              {startClock.date === endClock.date
                ? endClock.time
                : `${endClock.date} ${endClock.time}`}
            </span>
          </>
        ) : null}
      </div>
    </div>
  );

  return createPortal(panel, document.body);
}
