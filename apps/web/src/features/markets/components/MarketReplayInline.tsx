import {
  useEffect,
  useId,
  useMemo,
  useRef,
  useState,
  type ReactNode,
} from 'react';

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
      width="14"
      height="14"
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

function daysInMonth(year: number, month: number): number {
  return new Date(year, month, 0).getDate();
}

function range(from: number, to: number, step = 1): number[] {
  const out: number[] = [];
  for (let value = from; value < to; value += step) out.push(value);
  return out;
}

type LocalParts = {
  year: number;
  month: number;
  day: number;
  hour: number;
  minute: number;
};

/** 把 datetime-local 文本拆成可直接渲染的数字，非法值退回当前时间。 */
function readParts(value: string): LocalParts {
  const now = new Date();
  const [datePart = '', timePart = ''] = value.split('T');
  const [yearText, monthText, dayText] = datePart.split('-');
  const [hourText, minuteText] = timePart.split(':');
  const year = Number(yearText);
  const month = Number(monthText);
  const day = Number(dayText);
  const hour = Number(hourText);
  const minute = Number(minuteText);
  return {
    year: Number.isFinite(year) && year > 0 ? year : now.getFullYear(),
    month: Number.isFinite(month) && month >= 1 && month <= 12 ? month : now.getMonth() + 1,
    day: Number.isFinite(day) && day >= 1 && day <= 31 ? day : now.getDate(),
    hour: Number.isFinite(hour) && hour >= 0 && hour <= 23 ? hour : 0,
    minute: Number.isFinite(minute) && minute >= 0 && minute <= 59 ? minute : 0,
  };
}

const WEEKDAYS = ['一', '二', '三', '四', '五', '六', '日'];

/**
 * 工具栏内的回放入口：图标 +「回放」+ 截止时间 + 开始/跳转。
 * 点击时间展开日期/时间面板：
 * - 年、月、日、时、分均可直接选择
 * - 分钟槽按当前 K 线周期生成，5m 只出现 00/05/10…，不使用超长下拉
 * - 回放开始后入口保留，按钮由「开始」变为「跳转」，可随时改时间重放
 */
export function MarketReplayInline({
  active,
  input,
  interval,
  canReplay,
  onInputChange,
  onStart,
}: MarketReplayInlineProps) {
  // 展示层先按当前周期取整，避免父级状态尚未更新时出现无效分钟。
  const aligned = alignDatetimeLocalToInterval(input, interval);
  const selected = readParts(aligned);
  const selectedDayCount = daysInMonth(selected.year, selected.month);
  const safeSelected = {
    ...selected,
    day: Math.min(selected.day, selectedDayCount),
  };

  const [open, setOpen] = useState(false);
  const [view, setView] = useState(() => ({
    year: safeSelected.year,
    month: safeSelected.month,
  }));
  const rootRef = useRef<HTMLDivElement>(null);
  const menuId = useId();

  useEffect(() => {
    if (!open) return;
    const onDocClick = (event: MouseEvent) => {
      if (rootRef.current && !rootRef.current.contains(event.target as Node)) {
        setOpen(false);
      }
    };
    const onKey = (event: KeyboardEvent) => {
      if (event.key === 'Escape') setOpen(false);
    };
    document.addEventListener('mousedown', onDocClick);
    window.addEventListener('keydown', onKey);
    return () => {
      document.removeEventListener('mousedown', onDocClick);
      window.removeEventListener('keydown', onKey);
    };
  }, [open]);

  const { years, hours, minutes } = useMemo(() => {
    const currentYear = new Date().getFullYear();
    const step = Math.max(1, Math.round(replayIntervalMs(interval) / 60_000));
    const isDailyOrLonger = step >= 1440;
    const isHourly = step >= 60 && !isDailyOrLonger;
    const hourStep = isHourly ? Math.max(1, Math.round(step / 60)) : 1;
    return {
      years: range(2000, currentYear + 2),
      // 日线及以上保留小时选择，方便对齐全天内的截止点。
      hours: range(0, 24, hourStep),
      minutes: step < 60 ? range(0, 60, step) : [0],
    };
  }, [interval]);

  const update = (next: {
    y?: number;
    m?: number;
    d?: number;
    h?: number;
    min?: number;
  }) => {
    const y = next.y ?? safeSelected.year;
    const m = next.m ?? safeSelected.month;
    const d = Math.min(daysInMonth(y, m), next.d ?? safeSelected.day);
    const h = next.h ?? safeSelected.hour;
    const min = next.min ?? safeSelected.minute;
    onInputChange(`${y}-${pad(m)}-${pad(d)}T${pad(h)}:${pad(min)}`);
  };

  const shiftMonth = (delta: number) => {
    const date = new Date(view.year, view.month - 1 + delta, 1);
    const next = { year: date.getFullYear(), month: date.getMonth() + 1 };
    setView(next);
    update({ y: next.year, m: next.month });
  };

  const changeYear = (year: number) => {
    setView((prev) => ({ ...prev, year }));
    update({ y: year, m: view.month });
  };

  const changeMonth = (month: number) => {
    setView((prev) => ({ ...prev, month }));
    update({ y: view.year, m: month });
  };

  const chooseDay = (day: number) => {
    update({ y: view.year, m: view.month, d: day });
  };

  const toggleOpen = () => {
    if (!open) setView({ year: safeSelected.year, month: safeSelected.month });
    setOpen((value) => !value);
  };

  const firstWeekday = (new Date(view.year, view.month - 1, 1).getDay() + 6) % 7;
  const viewDayCount = daysInMonth(view.year, view.month);
  const cells: Array<number | null> = Array.from(
    { length: firstWeekday + viewDayCount },
    (_, index) => (index < firstWeekday ? null : index - firstWeekday + 1),
  );
  while (cells.length % 7 !== 0) cells.push(null);

  const isSelectedDay = (day: number) =>
    view.year === safeSelected.year &&
    view.month === safeSelected.month &&
    day === safeSelected.day;

  const isToday = (day: number) => {
    const now = new Date();
    return (
      view.year === now.getFullYear() &&
      view.month === now.getMonth() + 1 &&
      day === now.getDate()
    );
  };

  return (
    <div
      className="market-replay-inline"
      ref={rootRef}
      data-testid="market-replay-bar"
    >
      <button
        type="button"
        className="market-replay-inline__entry"
        aria-haspopup="dialog"
        aria-expanded={open}
        aria-controls={menuId}
        title="回放：选择截止时间"
        data-testid="market-replay-entry"
        onClick={toggleOpen}
      >
        <span className="market-replay-inline__entry-icon" aria-hidden="true">
          <Icon>
            <circle cx="12" cy="12" r="8.5" />
            <path d="M10 8.6v6.8l5.4-3.4z" fill="currentColor" stroke="none" />
          </Icon>
        </span>
        <span className="market-replay-inline__entry-label">回放</span>
      </button>

      <div className="picker market-replay-inline__picker">
        <button
          type="button"
          className="btn btn-sm market-replay-inline__trigger"
          aria-haspopup="dialog"
          aria-expanded={open}
          aria-controls={menuId}
          title="选择回放截止时间"
          data-testid="market-replay-trigger"
          onClick={toggleOpen}
        >
          <span className="market-replay-inline__segment is-date">
            <span className="market-replay-inline__calendar" aria-hidden="true">
              <Icon>
                <rect x="3.5" y="5" width="17" height="15" rx="2" />
                <path d="M7.5 3.5v4M16.5 3.5v4M3.5 9.5h17" />
              </Icon>
            </span>
            <span className="market-replay-inline__part is-year">
              {safeSelected.year}
            </span>
            <span className="market-replay-inline__sep" aria-hidden="true">
              /
            </span>
            <span className="market-replay-inline__part is-month">
              {pad(safeSelected.month)}
            </span>
            <span className="market-replay-inline__sep" aria-hidden="true">
              /
            </span>
            <span className="market-replay-inline__part is-day">
              {pad(safeSelected.day)}
            </span>
          </span>
          <span className="market-replay-inline__divider" aria-hidden="true" />
          <span className="market-replay-inline__segment is-time">
            <span className="market-replay-inline__part is-hour">
              {pad(safeSelected.hour)}
            </span>
            <span className="market-replay-inline__sep" aria-hidden="true">
              :
            </span>
            <span className="market-replay-inline__part is-minute">
              {pad(safeSelected.minute)}
            </span>
          </span>
        </button>

        {open ? (
          <div
            className="picker-menu market-replay-picker"
            id={menuId}
            role="dialog"
            aria-label="选择回放截止时间"
            data-testid="market-replay-panel"
          >
            <div className="market-replay-picker__head">
              <button
                type="button"
                className="market-replay-picker__nav"
                aria-label="上个月"
                data-testid="market-replay-prev-month"
                onClick={() => shiftMonth(-1)}
              >
                ‹
              </button>
              <div className="market-replay-picker__ym">
                <select
                  value={view.year}
                  onChange={(event) => changeYear(Number(event.target.value))}
                  aria-label="回放年份"
                  title="回放年份"
                  data-testid="market-replay-year"
                >
                  {years.map((year) => (
                    <option key={year} value={year}>
                      {year}
                    </option>
                  ))}
                </select>
                <span>年</span>
                <select
                  value={view.month}
                  onChange={(event) => changeMonth(Number(event.target.value))}
                  aria-label="回放月份"
                  title="回放月份"
                  data-testid="market-replay-month"
                >
                  {range(1, 13).map((month) => (
                    <option key={month} value={month}>
                      {pad(month)}
                    </option>
                  ))}
                </select>
                <span>月</span>
              </div>
              <button
                type="button"
                className="market-replay-picker__nav"
                aria-label="下个月"
                data-testid="market-replay-next-month"
                onClick={() => shiftMonth(1)}
              >
                ›
              </button>
            </div>
  
            <div className="market-replay-picker__weekdays" aria-hidden="true">
              {WEEKDAYS.map((weekday) => (
                <span key={weekday}>{weekday}</span>
              ))}
            </div>
  
            <div className="market-replay-picker__days">
              {cells.map((day, index) =>
                day === null ? (
                  <span key={`blank-${index}`} className="market-replay-picker__blank" />
                ) : (
                  <button
                    key={day}
                    type="button"
                    className={[
                      'market-replay-picker__day',
                      isSelectedDay(day) ? 'is-selected' : '',
                      isToday(day) ? 'is-today' : '',
                    ]
                      .filter(Boolean)
                      .join(' ')}
                    aria-pressed={isSelectedDay(day)}
                    aria-label={`${view.year} 年 ${pad(view.month)} 月 ${pad(day)} 日`}
                    data-testid={`market-replay-day-${day}`}
                    onClick={() => chooseDay(day)}
                  >
                    {day}
                  </button>
                ),
              )}
            </div>
  
            <div className="market-replay-picker__time">
              <div className="market-replay-picker__time-head">
                <span className="market-replay-picker__section-label">时间</span>
                <span className="market-replay-picker__time-value">
                  {pad(safeSelected.hour)}:{pad(safeSelected.minute)}
                </span>
              </div>
  
              <span className="market-replay-picker__section-label">小时</span>
              <div className="market-replay-picker__chips" role="group" aria-label="回放小时">
                {hours.map((hour) => (
                  <button
                    key={hour}
                    type="button"
                    className={`market-replay-picker__chip${
                      hour === safeSelected.hour ? ' is-selected' : ''
                    }`}
                    aria-pressed={hour === safeSelected.hour}
                    data-testid={`market-replay-hour-${hour}`}
                    onClick={() => update({ h: hour })}
                  >
                    {pad(hour)}
                  </button>
                ))}
              </div>
  
              <span className="market-replay-picker__section-label">分钟</span>
              <div
                className={`market-replay-picker__chips is-minutes${
                  minutes.length <= 4 ? ' is-sparse' : ''
                }`}
                role="group"
                aria-label="回放分钟（按当前周期对齐）"
              >
                {minutes.map((minute) => (
                  <button
                    key={minute}
                    type="button"
                    className={`market-replay-picker__chip${
                      minute === safeSelected.minute ? ' is-selected' : ''
                    }`}
                    aria-pressed={minute === safeSelected.minute}
                    data-testid={`market-replay-minute-${minute}`}
                    onClick={() => update({ min: minute })}
                  >
                    {pad(minute)}
                  </button>
                ))}
              </div>
            </div>
  
            <div className="market-replay-picker__foot">
              <span className="market-replay-picker__hint">已按当前 K 线周期对齐</span>
              <button
                type="button"
                className="btn btn-sm"
                onClick={() => setOpen(false)}
              >
                完成
              </button>
            </div>
          </div>
        ) : null}
      </div>

      <button
        type="button"
        className="btn btn-sm btn-primary market-replay-inline__start"
        onClick={() => {
          setOpen(false);
          onStart();
        }}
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
