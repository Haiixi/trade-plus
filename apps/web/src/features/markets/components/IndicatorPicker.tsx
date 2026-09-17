import { useEffect, useId, useRef, useState, type ReactNode } from 'react';
import type { MainIndicatorKind, SubIndicatorKind } from '../types';

function PickerShell({
  label,
  summary,
  children,
}: {
  label: string;
  summary: string;
  children: (close: () => void) => ReactNode;
}) {
  const [open, setOpen] = useState(false);
  const rootRef = useRef<HTMLDivElement>(null);
  const menuId = useId();

  useEffect(() => {
    if (!open) return;
    const onDocClick = (e: MouseEvent) => {
      if (rootRef.current && !rootRef.current.contains(e.target as Node)) setOpen(false);
    };
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') setOpen(false);
    };
    document.addEventListener('mousedown', onDocClick);
    window.addEventListener('keydown', onKey);
    return () => {
      document.removeEventListener('mousedown', onDocClick);
      window.removeEventListener('keydown', onKey);
    };
  }, [open]);

  return (
    <div className="picker" ref={rootRef}>
      <button
        type="button"
        className="btn btn-sm picker-toggle"
        aria-haspopup="true"
        aria-expanded={open}
        aria-controls={menuId}
        onClick={() => setOpen((v) => !v)}
      >
        <span className="muted">{label}</span>
        <span>{summary}</span>
        <span aria-hidden="true">▾</span>
      </button>
      {open ? (
        <div className="picker-menu" id={menuId} role="menu">
          {children(() => setOpen(false))}
        </div>
      ) : null}
    </div>
  );
}

const MAIN_LABELS: Record<MainIndicatorKind, string> = {
  MA: 'MA 均线',
  EMA: 'EMA 指数均线',
  BOLL: 'BOLL 布林带',
};

export function MainIndicatorPicker({
  value,
  onChange,
}: {
  value: MainIndicatorKind[];
  onChange: (next: MainIndicatorKind[]) => void;
}) {
  const summary = value.length === 0 ? '无' : value.join('+');
  return (
    <PickerShell label="主图" summary={summary}>
      {(close) => (
        <>
          {(Object.keys(MAIN_LABELS) as MainIndicatorKind[]).map((kind) => {
            const checked = value.includes(kind);
            return (
              <label key={kind} className="picker-option">
                <input
                  type="checkbox"
                  checked={checked}
                  onChange={() => {
                    onChange(
                      checked ? value.filter((v) => v !== kind) : [...value, kind],
                    );
                  }}
                />
                {MAIN_LABELS[kind]}
              </label>
            );
          })}
          <div className="picker-foot">
            <button
              type="button"
              className="btn btn-sm btn-ghost"
              onClick={() => onChange(['MA', 'EMA', 'BOLL'])}
            >
              全选
            </button>
            <button
              type="button"
              className="btn btn-sm btn-ghost"
              onClick={() => onChange([])}
            >
              清空
            </button>
            <button type="button" className="btn btn-sm" onClick={close}>
              完成
            </button>
          </div>
        </>
      )}
    </PickerShell>
  );
}

export function SubIndicatorPicker({
  value,
  onChange,
  allowKdj,
}: {
  value: SubIndicatorKind;
  onChange: (next: SubIndicatorKind) => void;
  /** 分时序列无高低价，KDJ 不适用。 */
  allowKdj: boolean;
}) {
  const options: { key: SubIndicatorKind; label: string }[] = [
    { key: 'MACD', label: 'MACD' },
    ...(allowKdj ? [{ key: 'KDJ' as SubIndicatorKind, label: 'KDJ' }] : []),
    { key: 'off', label: '关闭' },
  ];
  const summary = value === 'off' ? '关闭' : value;
  return (
    <PickerShell label="副图" summary={summary}>
      {(close) =>
        options.map((opt) => (
          <label key={opt.key} className="picker-option">
            <input
              type="radio"
              name="sub-indicator"
              checked={value === opt.key}
              onChange={() => {
                onChange(opt.key);
                close();
              }}
            />
            {opt.label}
          </label>
        ))
      }
    </PickerShell>
  );
}
