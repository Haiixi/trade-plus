import { useEffect, useId, useRef, useState, type ReactNode } from 'react';
import type { MainIndicatorKind, SubIndicatorKind } from '../types';
import { useI18n } from '../../../shared/i18n';
import type { Bilingual } from '../../../shared/i18n';

/** 下拉选择器外壳（主图/副图/信号策略共用）。 */
export function PickerShell({
  label,
  summary,
  menuClassName,
  children,
}: {
  label: string;
  summary: string;
  menuClassName?: string;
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
        <div
          className={menuClassName ? `picker-menu ${menuClassName}` : 'picker-menu'}
          id={menuId}
          role="menu"
        >
          {children(() => setOpen(false))}
        </div>
      ) : null}
    </div>
  );
}

const MAIN_LABELS: Record<MainIndicatorKind, Bilingual> = {
  MA: { zh: 'MA 均线', en: 'MA' },
  EMA: { zh: 'EMA 指数均线', en: 'EMA' },
  BOLL: { zh: 'BOLL 布林带', en: 'BOLL' },
};

export type CustomPickerOption = { key: string; label: string };

export function MainIndicatorPicker({
  value,
  onChange,
  customOptions = [],
  customValue = [],
  onCustomChange,
}: {
  value: MainIndicatorKind[];
  onChange: (next: MainIndicatorKind[]) => void;
  /** 「我的指标」中 overlay=true 的主图叠加项。 */
  customOptions?: CustomPickerOption[];
  customValue?: string[];
  onCustomChange?: (next: string[]) => void;
}) {
  const { t, lang } = useI18n();
  const summary =
    value.length === 0 && customValue.length === 0
      ? t('none')
      : [...value, ...customValue.map((id) => customOptions.find((o) => o.key === id)?.label ?? id)].join('+');
  return (
    <PickerShell label={t('pane_main')} summary={summary}>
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
                {MAIN_LABELS[kind][lang]}
              </label>
            );
          })}
          {customOptions.length > 0 && onCustomChange ? (
            <>
              <div className="picker-section">{t('custom')}</div>
              {customOptions.map((opt) => {
                const checked = customValue.includes(opt.key);
                return (
                  <label key={opt.key} className="picker-option">
                    <input
                      type="checkbox"
                      checked={checked}
                      onChange={() => {
                        onCustomChange(
                          checked ? customValue.filter((v) => v !== opt.key) : [...customValue, opt.key],
                        );
                      }}
                    />
                    {opt.label}
                  </label>
                );
              })}
            </>
          ) : null}
          <div className="picker-foot">
            <button
              type="button"
              className="btn btn-sm btn-ghost"
              onClick={() => onChange(['MA', 'EMA', 'BOLL'])}
            >
              {t('select_all_builtin')}
            </button>
            <button
              type="button"
              className="btn btn-sm btn-ghost"
              onClick={() => {
                onChange([]);
                onCustomChange?.([]);
              }}
            >
              {t('clear')}
            </button>
            <button type="button" className="btn btn-sm" onClick={close}>
              {t('done')}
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
  allowOscillators,
  customOptions = [],
}: {
  value: SubIndicatorKind;
  onChange: (next: SubIndicatorKind) => void;
  /** 分时序列只有价格（无 candles 上下文），KDJ/RSI 与自定义指标不适用。 */
  allowOscillators: boolean;
  /** 「自定义」分组中 overlay=false 的副图项（key 形如 custom:${publicId}）。 */
  customOptions?: CustomPickerOption[];
}) {
  const { t } = useI18n();
  const basicOptions: { key: SubIndicatorKind; label: string }[] = [
    { key: 'MACD', label: 'MACD' },
    ...(allowOscillators
      ? [
          { key: 'KDJ' as SubIndicatorKind, label: 'KDJ' },
          { key: 'RSI' as SubIndicatorKind, label: 'RSI' },
        ]
      : []),
  ];
  const summary =
    value === 'off'
      ? t('off')
      : value.startsWith('custom:')
        ? customOptions.find((o) => o.key === value)?.label ?? t('custom')
        : value;
  return (
    <PickerShell label={t('pane_sub')} summary={summary}>
      {(close) => (
        <>
          <div className="picker-section">{t('basic')}</div>
          {basicOptions.map((opt) => (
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
          ))}
          {customOptions.length > 0 ? (
            <>
              <div className="picker-section">{t('custom')}</div>
              {customOptions.map((opt) => (
                <label key={opt.key} className="picker-option">
                  <input
                    type="radio"
                    name="sub-indicator"
                    checked={value === opt.key}
                    onChange={() => {
                      onChange(opt.key as SubIndicatorKind);
                      close();
                    }}
                  />
                  {opt.label}
                </label>
              ))}
            </>
          ) : null}
          <label className="picker-option">
            <input
              type="radio"
              name="sub-indicator"
              checked={value === 'off'}
              onChange={() => {
                onChange('off');
                close();
              }}
            />
            {t('off')}
          </label>
        </>
      )}
    </PickerShell>
  );
}
